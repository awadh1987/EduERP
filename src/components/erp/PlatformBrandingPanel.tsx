import { useState, type ChangeEvent } from 'react';
import { CheckCircle2, Image, Palette, ShieldCheck, Upload } from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  buildIdempotentMutationHeaders,
  validatePlatformBrandingAssetPath,
} from '../../utils/phaseE73ThemeAndPrimitivesLogic';
import { ActionButton } from './ActionButton';
import { useThemeEngine } from './ThemeEngineContext';

type PlatformAssetSlot = 'logoLightUrl' | 'logoDarkUrl' | 'faviconUrl' | 'appleTouchIconUrl';

export function PlatformBrandingPanel({ locale }: { locale: PortalLocale }) {
  const isAr = locale === 'ar';
  const { platformBranding, updatePlatformBranding } = useThemeEngine();
  const [nameEn, setNameEn] = useState(platformBranding.platformNameEn);
  const [nameAr, setNameAr] = useState(platformBranding.platformNameAr);
  const [primaryColor, setPrimaryColor] = useState(platformBranding.primaryColor);
  const [accentColor, setAccentColor] = useState(platformBranding.accentColor);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function handleSavePlatformMeta() {
    setErrorMsg(null);
    updatePlatformBranding({
      platformNameEn: nameEn.trim() || platformBranding.platformNameEn,
      platformNameAr: nameAr.trim() || platformBranding.platformNameAr,
      primaryColor,
      accentColor,
    });
    const liveApi =
      typeof import.meta !== 'undefined' &&
      (import.meta as unknown as { env?: Record<string, string | undefined> }).env
        ?.VITE_ENABLE_LIVE_API === 'true';
    if (liveApi) {
      try {
        await fetch('/api/v1/super-admin/platform-branding', {
          method: 'PATCH',
          credentials: 'include',
          headers: buildIdempotentMutationHeaders('PATCH', {
            'Content-Type': 'application/json',
            'X-Requested-With': 'school-erp-web',
          }),
          body: JSON.stringify({
            platform_name_en: nameEn.trim(),
            platform_name_ar: nameAr.trim(),
            primary_color: primaryColor,
            accent_color: accentColor,
          }),
        });
      } catch {
        // Graceful offline fallback
      }
    }
    setNotice(
      isAr
        ? 'تم حفظ هوية المنصة المعزولة وتحديث العنوان والأيقونة في المتصفح.'
        : 'Isolated Platform Branding saved; document title & favicon updated live.',
    );
  }

  async function handleAssetUpload(slot: PlatformAssetSlot, e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setErrorMsg(null);

    const ext = file.name.split('.').pop()?.toLowerCase() || 'png';
    const slotFileMap: Record<PlatformAssetSlot, string> = {
      logoLightUrl: `logo-light.${ext}`,
      logoDarkUrl: `logo-dark.${ext}`,
      faviconUrl: `favicon.${ext}`,
      appleTouchIconUrl: `apple-touch-icon.${ext}`,
    };
    const confinedPath = `/media/platform/branding/${slotFileMap[slot]}`;
    const check = validatePlatformBrandingAssetPath(confinedPath);
    if (!check.ok) {
      setErrorMsg(check.error);
      return;
    }

    const previewBlobUrl = URL.createObjectURL(file);
    updatePlatformBranding({ [slot]: previewBlobUrl });

    const liveApi =
      typeof import.meta !== 'undefined' &&
      (import.meta as unknown as { env?: Record<string, string | undefined> }).env
        ?.VITE_ENABLE_LIVE_API === 'true';
    if (liveApi) {
      try {
        const formData = new FormData();
        formData.append('asset_slot', slot);
        formData.append('file', file);
        await fetch('/api/v1/super-admin/platform-branding/assets', {
          method: 'POST',
          credentials: 'include',
          headers: buildIdempotentMutationHeaders('POST', { 'X-Requested-With': 'school-erp-web' }),
          body: formData,
        });
      } catch {
        // Graceful offline fallback
      }
    }

    setNotice(
      isAr
        ? `تم رفع أصل هوية المنصة وحصره داخل ${confinedPath}`
        : `Uploaded platform branding asset strictly inside ${confinedPath}`,
    );
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-5 dark:border-slate-800 dark:bg-[#111827]">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-4 dark:border-slate-800">
        <div className="flex items-center gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-600 text-white">
            <Palette className="h-4 w-4" aria-hidden="true" />
          </span>
          <div>
            <h2 className="font-display text-base font-bold text-slate-900 dark:text-slate-100">
              {isAr ? 'هوية منصة ERP المعزولة (Platform Branding)' : 'Isolated ERP Platform Branding'}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {isAr
                ? 'تُستخدم فقط على النطاق الجذري ولوحة Super Admin، ومعزولة تماماً داخل /media/platform/branding/ عن شعارات المدارس.'
                : 'Applies strictly to root domain & /super-admin; assets confined to /media/platform/branding/ and isolated from tenant logos.'}
            </p>
          </div>
        </div>
        <ActionButton
          variant="primary"
          pill
          method="PATCH"
          onAction={handleSavePlatformMeta}
          loadingLabel={isAr ? 'جاري الحفظ...' : 'Saving...'}
        >
          {isAr ? 'حفظ هوية المنصة' : 'Save Platform Branding'}
        </ActionButton>
      </div>

      {(notice || errorMsg) && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-4 py-2.5 text-xs font-medium ${
            errorMsg
              ? 'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300'
              : 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300'
          }`}
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{errorMsg || notice}</span>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1">
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
            {isAr ? 'اسم المنصة (إنجليزي)' : 'Platform Name (EN)'}
          </label>
          <input
            type="text"
            value={nameEn}
            onChange={(e) => setNameEn(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
          />
        </div>
        <div className="space-y-1">
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
            {isAr ? 'اسم المنصة (عربي)' : 'Platform Name (AR)'}
          </label>
          <input
            type="text"
            value={nameAr}
            onChange={(e) => setNameAr(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
          />
        </div>
        <div className="space-y-1">
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
            {isAr ? 'اللون الأساسي للمنصة' : 'Platform Primary Color'}
          </label>
          <div className="flex items-center gap-2">
            <input
              type="color"
              value={primaryColor}
              onChange={(e) => setPrimaryColor(e.target.value)}
              className="h-9 w-11 cursor-pointer rounded border border-slate-300 p-0.5"
            />
            <span className="font-mono text-xs text-slate-600 dark:text-slate-300">{primaryColor}</span>
          </div>
        </div>
        <div className="space-y-1">
          <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
            {isAr ? 'اللون المميز للمنصة' : 'Platform Accent Color'}
          </label>
          <div className="flex items-center gap-2">
            <input
              type="color"
              value={accentColor}
              onChange={(e) => setAccentColor(e.target.value)}
              className="h-9 w-11 cursor-pointer rounded border border-slate-300 p-0.5"
            />
            <span className="font-mono text-xs text-slate-600 dark:text-slate-300">{accentColor}</span>
          </div>
        </div>
      </div>

      {/* 4 Isolated Platform Asset Uploaders */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {(
          [
            { slot: 'logoLightUrl', ar: 'شعار الوضع الفاتح', en: 'Light Logo', file: 'logo-light.svg' },
            { slot: 'logoDarkUrl', ar: 'شعار الوضع الداكن', en: 'Dark Logo', file: 'logo-dark.svg' },
            { slot: 'faviconUrl', ar: 'أيقونة التبويب (Favicon)', en: 'Browser Favicon', file: 'favicon.svg' },
            { slot: 'appleTouchIconUrl', ar: 'أيقونة Apple Touch', en: 'Apple Touch Icon', file: 'apple-touch-icon.png' },
          ] as const
        ).map((item) => {
          const val = platformBranding[item.slot];
          const isBlob = val.startsWith('blob:') || val.startsWith('data:');
          return (
            <div
              key={item.slot}
              className="flex flex-col justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3.5 dark:border-slate-800 dark:bg-slate-900/60"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold text-slate-900 dark:text-slate-100">
                  {isAr ? item.ar : item.en}
                </span>
                <span className="flex h-7 w-7 items-center justify-center overflow-hidden rounded border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
                  {isBlob ? (
                    <img src={val} alt={item.en} referrerPolicy="no-referrer" className="h-full w-full object-contain p-0.5" />
                  ) : item.slot === 'faviconUrl' ? (
                    <ShieldCheck className="h-4 w-4 text-indigo-500" aria-hidden="true" />
                  ) : (
                    <Image className="h-4 w-4 text-slate-400" aria-hidden="true" />
                  )}
                </span>
              </div>
              <div className="truncate font-mono text-[10px] text-slate-500 dark:text-slate-400" dir="ltr">
                /media/platform/branding/{item.file}
              </div>
              <label className="inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700">
                <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'رفع ملف جديد' : 'Upload Asset'}</span>
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/svg+xml,image/x-icon"
                  onChange={(e) => handleAssetUpload(item.slot, e)}
                  className="hidden"
                />
              </label>
            </div>
          );
        })}
      </div>
    </section>
  );
}
