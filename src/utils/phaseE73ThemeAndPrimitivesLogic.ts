export type ThemePresetId =
  | 'obsidian-glass'
  | 'crystal-light-glass'
  | 'aurora-slate-glass'
  | 'pearl-sand-glass';

export interface ThemePresetDefinition {
  id: ThemePresetId;
  nameEn: string;
  nameAr: string;
  subtitleEn: string;
  subtitleAr: string;
  isDark: boolean;
  canvasBg: string;
  canvasMesh: string;
  glassBg: string;
  glassBgElevated: string;
  glassBgMuted: string;
  glassBgHover: string;
  glassBorder: string;
  glassBorderHover: string;
  glassSpecular: string;
  glassShadow: string;
  glassGlow: string;
  surfaceBg: string;
  surfaceMutedBg: string;
  surfaceHoverBg: string;
  borderColor: string;
  textPrimary: string;
  textMuted: string;
  primaryCta: string;
  accentCta: string;
  statusEmerald: string;
  statusCrimson: string;
  statusIndigo: string;
  swatchColors: [string, string, string];
}

export const DEFAULT_THEME_ID: ThemePresetId = 'obsidian-glass';
export const THEME_STORAGE_KEY = 'eduerp_theme';

export const THEME_PRESETS: Record<ThemePresetId, ThemePresetDefinition> = {
  'obsidian-glass': {
    id: 'obsidian-glass',
    nameEn: 'Obsidian Glass',
    nameAr: 'زجاج أوبسيديان الداكن',
    subtitleEn: 'Dark Enterprise Glass',
    subtitleAr: 'زجاجي داكن مؤسسي',
    isDark: true,
    canvasBg: '#070B14',
    canvasMesh:
      'radial-gradient(64% 58% at 12% 8%, rgba(99, 102, 241, 0.20) 0%, transparent 62%), radial-gradient(56% 52% at 88% 88%, rgba(16, 185, 129, 0.14) 0%, transparent 60%), radial-gradient(48% 45% at 82% 16%, rgba(249, 115, 22, 0.08) 0%, transparent 55%)',
    glassBg: 'rgba(15, 23, 42, 0.62)',
    glassBgElevated: 'rgba(17, 24, 39, 0.78)',
    glassBgMuted: 'rgba(30, 41, 59, 0.48)',
    glassBgHover: 'rgba(30, 41, 59, 0.72)',
    glassBorder: 'rgba(255, 255, 255, 0.09)',
    glassBorderHover: 'rgba(129, 140, 248, 0.36)',
    glassSpecular: 'inset 0 1px 0 0 rgba(255, 255, 255, 0.11)',
    glassShadow: '0 10px 30px -12px rgba(2, 6, 23, 0.65)',
    glassGlow: '0 12px 32px -10px rgba(99, 102, 241, 0.30)',
    surfaceBg: 'rgba(15, 23, 42, 0.62)',
    surfaceMutedBg: 'rgba(30, 41, 59, 0.50)',
    surfaceHoverBg: 'rgba(30, 41, 59, 0.72)',
    borderColor: 'rgba(255, 255, 255, 0.09)',
    textPrimary: '#F8FAFC',
    textMuted: '#94A3B8',
    primaryCta: '#6366F1',
    accentCta: '#F97316',
    statusEmerald: '#10B981',
    statusCrimson: '#F43F5E',
    statusIndigo: '#818CF8',
    swatchColors: ['#070B14', 'rgba(15, 23, 42, 0.85)', '#6366F1'],
  },
  'crystal-light-glass': {
    id: 'crystal-light-glass',
    nameEn: 'Crystal Light Glass',
    nameAr: 'زجاج كريستال الفاتح',
    subtitleEn: 'Modern Light Glass',
    subtitleAr: 'زجاجي فاتح نقي',
    isDark: false,
    canvasBg: '#F1F5F9',
    canvasMesh:
      'radial-gradient(62% 54% at 10% 6%, rgba(199, 210, 254, 0.62) 0%, transparent 62%), radial-gradient(56% 52% at 90% 12%, rgba(224, 231, 255, 0.72) 0%, transparent 60%), radial-gradient(54% 48% at 78% 92%, rgba(209, 250, 229, 0.48) 0%, transparent 58%)',
    glassBg: 'rgba(255, 255, 255, 0.72)',
    glassBgElevated: 'rgba(255, 255, 255, 0.86)',
    glassBgMuted: 'rgba(241, 245, 249, 0.65)',
    glassBgHover: 'rgba(255, 255, 255, 0.88)',
    glassBorder: 'rgba(15, 23, 42, 0.08)',
    glassBorderHover: 'rgba(79, 70, 229, 0.28)',
    glassSpecular: 'inset 0 1px 0 0 rgba(255, 255, 255, 0.90)',
    glassShadow: '0 8px 28px -12px rgba(15, 23, 42, 0.10)',
    glassGlow: '0 12px 28px -10px rgba(79, 70, 229, 0.18)',
    surfaceBg: 'rgba(255, 255, 255, 0.72)',
    surfaceMutedBg: 'rgba(241, 245, 249, 0.65)',
    surfaceHoverBg: 'rgba(255, 255, 255, 0.88)',
    borderColor: 'rgba(15, 23, 42, 0.08)',
    textPrimary: '#0F172A',
    textMuted: '#475569',
    primaryCta: '#1E3A8A',
    accentCta: '#D97706',
    statusEmerald: '#059669',
    statusCrimson: '#E11D48',
    statusIndigo: '#4F46E5',
    swatchColors: ['#E0E7FF', '#FFFFFF', '#1E3A8A'],
  },
  'aurora-slate-glass': {
    id: 'aurora-slate-glass',
    nameEn: 'Aurora Slate Glass',
    nameAr: 'زجاج أورورا الفولاذي',
    subtitleEn: 'Cool Translucent Dark',
    subtitleAr: 'داكن فولاذي بشفق فيروزي',
    isDark: true,
    canvasBg: '#0B1320',
    canvasMesh:
      'radial-gradient(60% 54% at 14% 10%, rgba(6, 182, 212, 0.19) 0%, transparent 62%), radial-gradient(54% 52% at 86% 82%, rgba(139, 92, 246, 0.18) 0%, transparent 60%), radial-gradient(45% 40% at 80% 18%, rgba(20, 184, 166, 0.12) 0%, transparent 55%)',
    glassBg: 'rgba(22, 34, 54, 0.64)',
    glassBgElevated: 'rgba(30, 41, 59, 0.78)',
    glassBgMuted: 'rgba(36, 50, 71, 0.52)',
    glassBgHover: 'rgba(51, 65, 85, 0.72)',
    glassBorder: 'rgba(148, 163, 184, 0.14)',
    glassBorderHover: 'rgba(56, 189, 248, 0.38)',
    glassSpecular: 'inset 0 1px 0 0 rgba(224, 242, 254, 0.12)',
    glassShadow: '0 10px 30px -12px rgba(2, 6, 23, 0.60)',
    glassGlow: '0 12px 32px -10px rgba(34, 211, 238, 0.28)',
    surfaceBg: 'rgba(22, 34, 54, 0.64)',
    surfaceMutedBg: 'rgba(36, 50, 71, 0.52)',
    surfaceHoverBg: 'rgba(51, 65, 85, 0.72)',
    borderColor: 'rgba(148, 163, 184, 0.14)',
    textPrimary: '#F8FAFC',
    textMuted: '#CBD5E1',
    primaryCta: '#38BDF8',
    accentCta: '#F59E0B',
    statusEmerald: '#34D399',
    statusCrimson: '#FB7185',
    statusIndigo: '#A78BFA',
    swatchColors: ['#0B1320', '#162236', '#22D3EE'],
  },
  'pearl-sand-glass': {
    id: 'pearl-sand-glass',
    nameEn: 'Pearl Sand Glass',
    nameAr: 'زجاج اللؤلؤ الرملي',
    subtitleEn: 'Warm Translucent Light',
    subtitleAr: 'عاجي دافئ للقراءة والاختبارات',
    isDark: false,
    canvasBg: '#F9F5EE',
    canvasMesh:
      'radial-gradient(60% 52% at 12% 8%, rgba(254, 243, 199, 0.68) 0%, transparent 62%), radial-gradient(56% 52% at 88% 84%, rgba(254, 215, 170, 0.44) 0%, transparent 60%), radial-gradient(48% 45% at 82% 16%, rgba(231, 229, 228, 0.58) 0%, transparent 55%)',
    glassBg: 'rgba(255, 252, 245, 0.76)',
    glassBgElevated: 'rgba(255, 253, 249, 0.90)',
    glassBgMuted: 'rgba(243, 237, 226, 0.68)',
    glassBgHover: 'rgba(255, 253, 249, 0.92)',
    glassBorder: 'rgba(120, 113, 108, 0.13)',
    glassBorderHover: 'rgba(194, 65, 12, 0.28)',
    glassSpecular: 'inset 0 1px 0 0 rgba(255, 255, 255, 0.92)',
    glassShadow: '0 8px 28px -12px rgba(41, 37, 36, 0.09)',
    glassGlow: '0 12px 28px -10px rgba(194, 65, 12, 0.16)',
    surfaceBg: 'rgba(255, 252, 245, 0.76)',
    surfaceMutedBg: 'rgba(243, 237, 226, 0.68)',
    surfaceHoverBg: 'rgba(255, 253, 249, 0.92)',
    borderColor: 'rgba(120, 113, 108, 0.13)',
    textPrimary: '#1C1917',
    textMuted: '#57534E',
    primaryCta: '#1E3A8A',
    accentCta: '#C2410C',
    statusEmerald: '#047857',
    statusCrimson: '#BE123C',
    statusIndigo: '#4338CA',
    swatchColors: ['#FEF3C7', '#FFFCF5', '#C2410C'],
  },
};

export const THEME_PRESET_LIST: ThemePresetDefinition[] = [
  THEME_PRESETS['obsidian-glass'],
  THEME_PRESETS['crystal-light-glass'],
  THEME_PRESETS['aurora-slate-glass'],
  THEME_PRESETS['pearl-sand-glass'],
];

const VALID_THEME_IDS = new Set<string>(Object.keys(THEME_PRESETS));
const LEGACY_THEME_ALIASES: Record<string, ThemePresetId> = {
  'obsidian-midnight': 'obsidian-glass',
  'classic-light': 'crystal-light-glass',
  'executive-slate': 'aurora-slate-glass',
  'warm-sand': 'pearl-sand-glass',
};
const HEX_COLOR_RE = /^#[0-9A-Fa-f]{6}$/;

export function normalizeThemeId(raw: string | null | undefined): ThemePresetId {
  const cleaned = (raw || '').trim().toLowerCase();
  if (VALID_THEME_IDS.has(cleaned)) {
    return cleaned as ThemePresetId;
  }
  if (cleaned in LEGACY_THEME_ALIASES) {
    return LEGACY_THEME_ALIASES[cleaned];
  }
  return DEFAULT_THEME_ID;
}

export function isDarkTheme(themeId: ThemePresetId): boolean {
  return THEME_PRESETS[normalizeThemeId(themeId)].isDark;
}

export function resolveThemeTokens(
  themeId: ThemePresetId,
  brand?: { primaryColor?: string; secondaryColor?: string; accentColor?: string },
): Record<string, string> {
  const preset = THEME_PRESETS[normalizeThemeId(themeId)];
  const safeHex = (val: string | undefined, fallback: string) =>
    val && HEX_COLOR_RE.test(val.trim()) ? val.trim() : fallback;

  const brandPrimary = safeHex(brand?.primaryColor, preset.primaryCta);
  const brandSecondary = safeHex(brand?.secondaryColor, '#0D9488');
  const brandAccent = safeHex(brand?.accentColor, preset.accentCta);

  return {
    '--theme-canvas': preset.canvasBg,
    '--theme-mesh': preset.canvasMesh,
    '--glass-bg': preset.glassBg,
    '--glass-bg-elevated': preset.glassBgElevated,
    '--glass-bg-muted': preset.glassBgMuted,
    '--glass-bg-hover': preset.glassBgHover,
    '--glass-border': preset.glassBorder,
    '--glass-border-hover': preset.glassBorderHover,
    '--glass-specular': preset.glassSpecular,
    '--glass-shadow': preset.glassShadow,
    '--glass-glow': preset.glassGlow,
    '--theme-glass-bg': preset.glassBgElevated,
    '--theme-glass-border': preset.glassBorderHover,
    '--theme-surface': preset.surfaceBg,
    '--theme-surface-muted': preset.surfaceMutedBg,
    '--theme-surface-hover': preset.surfaceHoverBg,
    '--theme-border': preset.borderColor,
    '--theme-text': preset.textPrimary,
    '--theme-text-muted': preset.textMuted,
    '--theme-cta-primary': preset.id === 'obsidian-glass' ? preset.primaryCta : brandPrimary,
    '--theme-cta-accent': preset.id === 'obsidian-glass' ? preset.accentCta : brandAccent,
    '--theme-status-emerald': preset.statusEmerald,
    '--theme-status-crimson': preset.statusCrimson,
    '--theme-status-indigo': preset.statusIndigo,
    '--brand-primary': brandPrimary,
    '--brand-secondary': brandSecondary,
    '--brand-accent': brandAccent,
  };
}

/** Generates a standard RFC-4122 UUIDv4 string for Idempotency-Key headers. */
export function generateUuidV4(): string {
  const cryptoObj = typeof globalThis !== 'undefined' ? globalThis.crypto : undefined;
  if (cryptoObj && typeof cryptoObj.randomUUID === 'function') {
    return cryptoObj.randomUUID();
  }
  const bytes = new Uint8Array(16);
  if (cryptoObj && typeof cryptoObj.getRandomValues === 'function') {
    cryptoObj.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 16; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export const UUID_V4_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export const MUTATION_HTTP_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

export function buildIdempotentMutationHeaders(
  method: string,
  existingHeaders?: Record<string, string>,
  explicitKey?: string,
): Record<string, string> {
  const upper = (method || 'GET').trim().toUpperCase();
  const headers: Record<string, string> = { ...(existingHeaders ?? {}) };
  if (MUTATION_HTTP_METHODS.has(upper)) {
    const hasKey = Object.keys(headers).some((k) => k.toLowerCase() === 'idempotency-key');
    if (!hasKey) {
      headers['Idempotency-Key'] =
        explicitKey && UUID_V4_RE.test(explicitKey) ? explicitKey : generateUuidV4();
    }
  }
  return headers;
}

export interface SingleFlightContext {
  idempotencyKey: string;
  headers: Record<string, string>;
}

export interface SingleFlightController {
  isBusy: () => boolean;
  isCoolingDown: () => boolean;
  getLastIdempotencyKey: () => string | null;
  run: <T>(
    action: (ctx: SingleFlightContext) => Promise<T> | T,
    options?: { method?: string },
  ) => Promise<{ executed: true; value: T; idempotencyKey: string } | { executed: false; reason: 'IN_FLIGHT' | 'COOLDOWN' }>;
  reset: () => void;
}

/**
 * Pure single-flight controller that blocks double-clicks immediately on first click,
 * enforces a post-settle cooldown (default 350ms), and provides a fresh UUIDv4
 * Idempotency-Key per accepted execution.
 */
export function createSingleFlightController(options?: {
  cooldownMs?: number;
  nowFn?: () => number;
}): SingleFlightController {
  const cooldownMs = options?.cooldownMs ?? 350;
  const nowFn = options?.nowFn ?? (() => Date.now());

  let inFlight = false;
  let cooldownUntil = 0;
  let lastKey: string | null = null;

  return {
    isBusy: () => inFlight || nowFn() < cooldownUntil,
    isCoolingDown: () => !inFlight && nowFn() < cooldownUntil,
    getLastIdempotencyKey: () => lastKey,
    async run(action, runOpts) {
      const now = nowFn();
      if (inFlight) {
        return { executed: false, reason: 'IN_FLIGHT' };
      }
      if (now < cooldownUntil) {
        return { executed: false, reason: 'COOLDOWN' };
      }

      inFlight = true;
      const key = generateUuidV4();
      lastKey = key;
      const method = (runOpts?.method ?? 'POST').toUpperCase();
      const headers = buildIdempotentMutationHeaders(method, {}, key);

      try {
        const value = await action({ idempotencyKey: key, headers });
        return { executed: true, value, idempotencyKey: key };
      } finally {
        inFlight = false;
        cooldownUntil = nowFn() + cooldownMs;
      }
    },
    reset() {
      inFlight = false;
      cooldownUntil = 0;
    },
  };
}

export interface ProcessingOverlayState {
  visible: boolean;
  activeCount: number;
  messageEn: string;
  messageAr: string;
  dismissedByUser: boolean;
  startedAtMs: number | null;
}

export type ProcessingOverlayAction =
  | { type: 'START'; messageEn?: string; messageAr?: string; nowMs?: number }
  | { type: 'END' }
  | { type: 'DISMISS_ESCAPE' }
  | { type: 'TIMEOUT_FALLBACK' };

export const INITIAL_PROCESSING_OVERLAY_STATE: ProcessingOverlayState = {
  visible: false,
  activeCount: 0,
  messageEn: 'Processing...',
  messageAr: 'جاري المعالجة...',
  dismissedByUser: false,
  startedAtMs: null,
};

/** Pure state reducer for the Branded 12-Cycle Processing Overlay. */
export function reduceProcessingOverlayState(
  state: ProcessingOverlayState,
  action: ProcessingOverlayAction,
): ProcessingOverlayState {
  switch (action.type) {
    case 'START': {
      const nextCount = state.activeCount + 1;
      return {
        visible: true,
        activeCount: nextCount,
        messageEn: action.messageEn || 'Processing...',
        messageAr: action.messageAr || 'جاري المعالجة...',
        dismissedByUser: false,
        startedAtMs: state.startedAtMs ?? (action.nowMs ?? Date.now()),
      };
    }
    case 'END': {
      const nextCount = Math.max(0, state.activeCount - 1);
      if (nextCount === 0) {
        return {
          ...INITIAL_PROCESSING_OVERLAY_STATE,
        };
      }
      return {
        ...state,
        activeCount: nextCount,
      };
    }
    case 'DISMISS_ESCAPE':
    case 'TIMEOUT_FALLBACK': {
      return {
        ...state,
        visible: false,
        dismissedByUser: true,
      };
    }
    default:
      return state;
  }
}

export interface PlatformBrandingConfig {
  platformNameEn: string;
  platformNameAr: string;
  logoLightUrl: string;
  logoDarkUrl: string;
  faviconUrl: string;
  appleTouchIconUrl: string;
  primaryColor: string;
  accentColor: string;
}

export const DEFAULT_PLATFORM_BRANDING: PlatformBrandingConfig = {
  platformNameEn: 'School Education Cloud',
  platformNameAr: 'سحابة التعليم المدرسي',
  logoLightUrl: '/media/platform/branding/logo-light.svg',
  logoDarkUrl: '/media/platform/branding/logo-dark.svg',
  faviconUrl: '/media/platform/branding/favicon.svg',
  appleTouchIconUrl: '/media/platform/branding/apple-touch-icon.png',
  primaryColor: '#6366F1',
  accentColor: '#F97316',
};

export interface TenantBrandingSummary {
  slug: string;
  nameEn: string;
  nameAr: string;
  logoLightUrl?: string;
  logoDarkUrl?: string;
  faviconUrl?: string;
  appleTouchIconUrl?: string;
  primaryColor: string;
  accentColor: string;
}

export interface ResolvedHostBranding {
  scope: 'PLATFORM' | 'TENANT';
  titleEn: string;
  titleAr: string;
  logoUrl: string;
  faviconUrl: string;
  appleTouchIconUrl: string;
  manifestUrl: string;
  monogram: string;
  primaryColor: string;
  accentColor: string;
}

const ROOT_PLATFORM_HOSTS = new Set([
  'edu-ye.online',
  'www.edu-ye.online',
  'admin.edu-ye.online',
  'super-admin.edu-ye.online',
]);

/**
 * Resolves strict context-isolated Platform vs. Tenant branding for `<title>`,
 * `<link rel="icon">`, `<link rel="apple-touch-icon">`, manifest, and overlay logos.
 * Platform routes (`/super-admin`) and root platform hosts NEVER leak school logos;
 * Tenant routes/subdomains NEVER leak platform logos into school identity slots.
 */
export function resolveHostBrandingContext(params: {
  hostname: string;
  pathname: string;
  isDark: boolean;
  platform: PlatformBrandingConfig;
  tenant: TenantBrandingSummary;
}): ResolvedHostBranding {
  const host = (params.hostname || '').trim().toLowerCase().split(':')[0];
  const path = (params.pathname || '/').trim().toLowerCase();

  const isPlatformScope =
    path.startsWith('/super-admin') ||
    (ROOT_PLATFORM_HOSTS.has(host) && (path === '/' || path.startsWith('/super-admin')));

  if (isPlatformScope) {
    const logoUrl = params.isDark
      ? params.platform.logoDarkUrl || params.platform.logoLightUrl
      : params.platform.logoLightUrl;
    return {
      scope: 'PLATFORM',
      titleEn: params.platform.platformNameEn,
      titleAr: params.platform.platformNameAr,
      logoUrl,
      faviconUrl: params.platform.faviconUrl,
      appleTouchIconUrl: params.platform.appleTouchIconUrl || params.platform.faviconUrl,
      manifestUrl: '/api/v1/platform/manifest.webmanifest',
      monogram: 'EP',
      primaryColor: params.platform.primaryColor,
      accentColor: params.platform.accentColor,
    };
  }

  const slug = (params.tenant.slug || 'school').trim().toLowerCase();
  const tenantLight =
    params.tenant.logoLightUrl || `/media/${slug}/branding/logo-light.svg`;
  const tenantDark =
    params.tenant.logoDarkUrl || tenantLight;
  const tenantFavicon =
    params.tenant.faviconUrl || `/media/${slug}/branding/favicon.svg`;
  const tenantAppleIcon =
    params.tenant.appleTouchIconUrl || tenantFavicon;
  const monogram =
    params.tenant.nameEn
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0]?.toUpperCase() ?? '')
      .join('') || 'SC';

  return {
    scope: 'TENANT',
    titleEn: params.tenant.nameEn,
    titleAr: params.tenant.nameAr,
    logoUrl: params.isDark ? tenantDark : tenantLight,
    faviconUrl: tenantFavicon,
    appleTouchIconUrl: tenantAppleIcon,
    manifestUrl: '/api/v1/branding/manifest.webmanifest',
    monogram,
    primaryColor: params.tenant.primaryColor,
    accentColor: params.tenant.accentColor,
  };
}

/** Validates platform branding asset paths remain strictly inside `/media/platform/branding/`. */
export function validatePlatformBrandingAssetPath(
  path: string,
): { ok: true; path: string } | { ok: false; error: string } {
  const cleaned = (path || '').trim();
  const prefix = '/media/platform/branding/';
  if (!cleaned.startsWith(prefix)) {
    return { ok: false, error: `Platform branding assets must stay strictly inside ${prefix}` };
  }
  const rel = cleaned.slice(prefix.length);
  if (!rel || rel.includes('/') || rel.includes('\\') || rel.includes('..') || rel.startsWith('.')) {
    return { ok: false, error: 'Invalid or traversal filename in platform branding asset path.' };
  }
  return { ok: true, path: cleaned };
}

/** Validates strong password rules matching Phase E7.1 backend policy (>=10 chars, upper, lower, digit, symbol). */
export function validatePasswordChangePolicy(input: {
  currentPassword: string;
  newPassword: string;
  confirmPassword: string;
}): { ok: true } | { ok: false; errorEn: string; errorAr: string } {
  if (!input.currentPassword) {
    return {
      ok: false,
      errorEn: 'Current password is required.',
      errorAr: 'يرجى إدخال كلمة المرور الحالية.',
    };
  }
  if (input.newPassword.length < 10) {
    return {
      ok: false,
      errorEn: 'New password must be at least 10 characters.',
      errorAr: 'يجب أن لا تقل كلمة المرور الجديدة عن 10 أحرف.',
    };
  }
  if (
    !/[A-Z]/.test(input.newPassword) ||
    !/[a-z]/.test(input.newPassword) ||
    !/[0-9]/.test(input.newPassword) ||
    !/[^A-Za-z0-9]/.test(input.newPassword)
  ) {
    return {
      ok: false,
      errorEn: 'Password must include uppercase, lowercase, number, and symbol.',
      errorAr: 'يجب أن تتضمن كلمة المرور حرفاً كبيراً وصغيراً ورقماً ورمزاً خاصاً.',
    };
  }
  if (input.newPassword !== input.confirmPassword) {
    return {
      ok: false,
      errorEn: 'New password and confirmation do not match.',
      errorAr: 'كلمة المرور الجديدة وتأكيدها غير متطابقين.',
    };
  }
  if (input.newPassword === input.currentPassword) {
    return {
      ok: false,
      errorEn: 'New password must differ from current password.',
      errorAr: 'يجب أن تختلف كلمة المرور الجديدة عن الحالية.',
    };
  }
  return { ok: true };
}

/** Builds a clean inline SVG data URI favicon harmonized with active brand colors for instant tab icon updates. */
export function buildBrandFaviconDataUri(monogram: string, bgHex: string, accentHex: string): string {
  const safeMono = (monogram || 'ER').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() || 'ER';
  const safeBg = HEX_COLOR_RE.test(bgHex) ? bgHex : '#1E3A8A';
  const safeAccent = HEX_COLOR_RE.test(accentHex) ? accentHex : '#6366F1';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="${safeBg}"/><rect x="4" y="4" width="56" height="56" rx="11" fill="none" stroke="${safeAccent}" stroke-width="2.5" opacity="0.75"/><text x="32" y="40" text-anchor="middle" font-family="system-ui,sans-serif" font-size="24" font-weight="800" fill="#ffffff">${safeMono}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}
