import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { Check, Moon, Palette, Sun } from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  buildBrandFaviconDataUri,
  buildIdempotentMutationHeaders,
  DEFAULT_PLATFORM_BRANDING,
  DEFAULT_THEME_ID,
  isDarkTheme,
  normalizeThemeId,
  resolveHostBrandingContext,
  resolveThemeTokens,
  THEME_PRESET_LIST,
  THEME_PRESETS,
  THEME_STORAGE_KEY,
  type PlatformBrandingConfig,
  type ResolvedHostBranding,
  type TenantBrandingSummary,
  type ThemePresetId,
} from '../../utils/phaseE73ThemeAndPrimitivesLogic';

interface ThemeEngineContextValue {
  theme: ThemePresetId;
  isDark: boolean;
  setTheme: (next: ThemePresetId) => void;
  platformBranding: PlatformBrandingConfig;
  updatePlatformBranding: (patch: Partial<PlatformBrandingConfig>) => void;
  resolvedHostBranding: ResolvedHostBranding;
}

const ThemeEngineContext = createContext<ThemeEngineContextValue | null>(null);

function readInitialTheme(): ThemePresetId {
  if (typeof window === 'undefined') return DEFAULT_THEME_ID;
  try {
    const attr = document.documentElement.getAttribute('data-theme');
    if (attr) return normalizeThemeId(attr);
    return normalizeThemeId(window.localStorage.getItem(THEME_STORAGE_KEY));
  } catch {
    return DEFAULT_THEME_ID;
  }
}

function upsertHeadLink(rel: string, href: string) {
  if (typeof document === 'undefined') return;
  let link = document.querySelector(`link[rel="${rel}"]`) as HTMLLinkElement | null;
  if (!link) {
    link = document.createElement('link');
    link.rel = rel;
    document.head.appendChild(link);
  }
  link.href = href;
}

export function ThemeEngineProvider({
  routePath,
  locale,
  tenantBranding,
  scopeOverride,
  children,
}: {
  routePath: string;
  locale: PortalLocale;
  tenantBranding: TenantBrandingSummary;
  scopeOverride?: 'platform' | 'tenant';
  children: ReactNode;
}) {
  const [theme, setThemeState] = useState<ThemePresetId>(readInitialTheme);
  const [platformBranding, setPlatformBranding] = useState<PlatformBrandingConfig>(
    DEFAULT_PLATFORM_BRANDING,
  );

  const dark = isDarkTheme(theme);

  const resolvedHostBranding = useMemo(
    () =>
      resolveHostBrandingContext({
        hostname:
          scopeOverride === 'platform'
            ? 'edu-ye.online'
            : typeof window !== 'undefined'
              ? window.location.hostname
              : 'localhost',
        pathname: routePath,
        isDark: dark,
        platform: platformBranding,
        tenant: tenantBranding,
      }),
    [routePath, dark, platformBranding, tenantBranding, scopeOverride],
  );

  // Sync data-theme, .dark class, and CSS variables cleanly onto <html>
  useEffect(() => {
    const el = document.documentElement;
    el.setAttribute('data-theme', theme);
    if (dark) {
      el.classList.add('dark');
    } else {
      el.classList.remove('dark');
    }

    const tokens = resolveThemeTokens(theme, {
      primaryColor: resolvedHostBranding.primaryColor,
      accentColor: resolvedHostBranding.accentColor,
    });
    for (const [k, v] of Object.entries(tokens)) {
      el.style.setProperty(k, v);
    }

    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage restrictions
    }
  }, [theme, dark, resolvedHostBranding.primaryColor, resolvedHostBranding.accentColor]);

  // Dynamic <title>, <link rel="icon">, <link rel="apple-touch-icon">, and manifest injection per host/route
  useEffect(() => {
    const isSuperAdminRoute = routePath.startsWith('/super-admin');
    const titleLabel =
      resolvedHostBranding.scope === 'PLATFORM'
        ? locale === 'ar'
          ? isSuperAdminRoute
            ? `${resolvedHostBranding.titleAr} — إدارة المنصة`
            : `${resolvedHostBranding.titleAr}`
          : isSuperAdminRoute
            ? `${resolvedHostBranding.titleEn} — Super Admin`
            : `${resolvedHostBranding.titleEn}`
        : locale === 'ar'
          ? `${resolvedHostBranding.titleAr} — بوابة المدرسة`
          : `${resolvedHostBranding.titleEn} — School ERP`;
    document.title = titleLabel;

    const iconHref =
      resolvedHostBranding.faviconUrl.startsWith('blob:') ||
      resolvedHostBranding.faviconUrl.startsWith('data:')
        ? resolvedHostBranding.faviconUrl
        : buildBrandFaviconDataUri(
            resolvedHostBranding.monogram,
            resolvedHostBranding.primaryColor,
            resolvedHostBranding.accentColor,
          );
    upsertHeadLink('icon', iconHref);
    upsertHeadLink('apple-touch-icon', iconHref);
    upsertHeadLink('manifest', resolvedHostBranding.manifestUrl);
  }, [locale, resolvedHostBranding]);

  const setTheme = useCallback((next: ThemePresetId) => {
    const normalized = normalizeThemeId(next);
    setThemeState(normalized);
    // Persist asynchronously to Phase E7.1 user profile endpoint when live API is configured
    const liveApiEnabled =
      typeof import.meta !== 'undefined' &&
      (import.meta as unknown as { env?: Record<string, string | undefined> }).env
        ?.VITE_ENABLE_LIVE_API === 'true';
    if (liveApiEnabled && typeof fetch === 'function') {
      fetch('/api/v1/auth/me/profile', {
        method: 'PATCH',
        credentials: 'include',
        headers: buildIdempotentMutationHeaders('PATCH', {
          'Content-Type': 'application/json',
          'X-Requested-With': 'school-erp-web',
        }),
        body: JSON.stringify({ theme_preference: normalized }),
      }).catch(() => {
        // Offline fallback keeps localStorage preference intact
      });
    }
  }, []);

  const updatePlatformBranding = useCallback((patch: Partial<PlatformBrandingConfig>) => {
    setPlatformBranding((prev) => ({ ...prev, ...patch }));
  }, []);

  const value = useMemo<ThemeEngineContextValue>(
    () => ({
      theme,
      isDark: dark,
      setTheme,
      platformBranding,
      updatePlatformBranding,
      resolvedHostBranding,
    }),
    [theme, dark, setTheme, platformBranding, updatePlatformBranding, resolvedHostBranding],
  );

  return <ThemeEngineContext.Provider value={value}>{children}</ThemeEngineContext.Provider>;
}

export function useThemeEngine(): ThemeEngineContextValue {
  const ctx = useContext(ThemeEngineContext);
  if (!ctx) {
    throw new Error('useThemeEngine must be used inside ThemeEngineProvider.');
  }
  return ctx;
}

export function ThemeSwitcher({
  locale,
  compact = true,
}: {
  locale: PortalLocale;
  compact?: boolean;
}) {
  const { theme, isDark, setTheme } = useThemeEngine();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const isAr = locale === 'ar';
  const activePreset = THEME_PRESETS[theme];

  useEffect(() => {
    if (!open) return;
    function onDocClick(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    function onEsc(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false);
    }
    document.addEventListener('mousedown', onDocClick);
    window.addEventListener('keydown', onEsc);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      window.removeEventListener('keydown', onEsc);
    };
  }, [open]);

  if (!compact) {
    return (
      <div className="grid gap-2.5 sm:grid-cols-2" role="radiogroup" aria-label={isAr ? 'اختر السمة الزجاجية' : 'Select glass visual theme'}>
        {THEME_PRESET_LIST.map((preset) => {
          const selected = preset.id === theme;
          return (
            <button
              key={preset.id}
              type="button"
              role="radio"
              aria-checked={selected}
              onClick={() => setTheme(preset.id)}
              className={`flex items-center justify-between gap-3 rounded-xl border p-3 text-start transition-all duration-200 ${
                selected
                  ? 'border-indigo-500 bg-indigo-50/70 dark:bg-indigo-500/15'
                  : 'border-slate-200 bg-white hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800'
              }`}
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <span
                  className="relative flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-white/25 shadow-xs"
                  style={{
                    backgroundColor: preset.canvasBg,
                    backgroundImage: preset.canvasMesh,
                  }}
                >
                  <span
                    className="h-5 w-6 rounded-sm border"
                    style={{
                      backgroundColor: preset.glassBg,
                      borderColor: preset.glassBorderHover,
                      boxShadow: preset.glassSpecular,
                    }}
                  />
                  <span
                    className="absolute bottom-1 end-1 h-2 w-2 rounded-full"
                    style={{ backgroundColor: preset.primaryCta }}
                  />
                </span>
                <div className="min-w-0">
                  <div className="truncate text-xs font-bold text-slate-900 dark:text-slate-100">
                    {isAr ? preset.nameAr : preset.nameEn}
                  </div>
                  <div className="truncate text-[11px] text-slate-500 dark:text-slate-400">
                    {isAr ? preset.subtitleAr : preset.subtitleEn}
                  </div>
                </div>
              </div>
              {selected && <Check className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />}
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={isAr ? 'تبديل السمة اللونية' : 'Switch Theme'}
        data-testid="topbar-theme-switcher-btn"
        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700 whitespace-nowrap transition-all duration-200"
      >
        {isDark ? (
          <Moon className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
        ) : (
          <Sun className="h-3.5 w-3.5 text-amber-500" aria-hidden="true" />
        )}
        <span className="hidden 2xl:inline">
          {isAr ? activePreset.nameAr : activePreset.nameEn}
        </span>
      </button>

      {open && (
        <div
          role="menu"
          className="absolute end-0 top-full z-50 mt-2 w-64 rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl dark:border-slate-700 dark:bg-[#111827]"
        >
          <div className="flex items-center gap-1.5 px-2.5 py-1.5 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
            <Palette className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'السمات الزجاجية' : 'Glass Appearance Themes'}</span>
          </div>
          {THEME_PRESET_LIST.map((preset) => {
            const active = preset.id === theme;
            return (
              <button
                key={preset.id}
                type="button"
                role="menuitemradio"
                aria-checked={active}
                onClick={() => {
                  setTheme(preset.id);
                  setOpen(false);
                }}
                className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-start text-xs transition-all duration-200 ${
                  active
                    ? 'bg-indigo-50 font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-300'
                    : 'text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800'
                }`}
              >
                <span className="flex items-center gap-2.5 min-w-0">
                  <span
                    className="relative flex h-6 w-6 shrink-0 items-center justify-center overflow-hidden rounded-md border border-white/25"
                    style={{
                      backgroundColor: preset.canvasBg,
                      backgroundImage: preset.canvasMesh,
                    }}
                  >
                    <span
                      className="h-3.5 w-4 rounded-[3px] border"
                      style={{
                        backgroundColor: preset.glassBg,
                        borderColor: preset.glassBorderHover,
                      }}
                    />
                    <span
                      className="absolute bottom-0.5 end-0.5 h-1.5 w-1.5 rounded-full"
                      style={{ backgroundColor: preset.primaryCta }}
                    />
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate">{isAr ? preset.nameAr : preset.nameEn}</span>
                    <span className="block truncate text-[10px] font-normal opacity-75">
                      {isAr ? preset.subtitleAr : preset.subtitleEn}
                    </span>
                  </span>
                </span>
                {active && <Check className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
