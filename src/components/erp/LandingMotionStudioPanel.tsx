import { useState, type ChangeEvent, type DragEvent } from 'react';
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Film,
  GripVertical,
  Image as ImageIcon,
  Layers,
  Plus,
  Save,
  Trash2,
  Upload,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  PANORAMIC_MOTION_OPTIONS,
  PRESENTATION_MODE_OPTIONS,
  TRANSITION_PRESET_OPTIONS,
  reorderLandingSlides,
  validateConfinedLandingMediaUrl,
  validateSafeCtaHref,
  type LandingMotionConfig,
  type LandingSlideItem,
  type PanoramicMotionMode,
  type PresentationMode,
  type TransitionPreset,
} from '../../utils/phaseE91LandingMotionLogic';
import { ActionButton } from './ActionButton';
import { useProcessingOverlay } from './BrandedProcessingOverlay';
import { PanoramicDeckLanding } from './PanoramicDeckLanding';

interface LandingMotionStudioPanelProps {
  scope: 'platform' | 'tenant';
  tenantSlug?: string;
  locale: PortalLocale;
  config: LandingMotionConfig;
  onSaveConfig: (next: LandingMotionConfig) => void;
  localMediaPreviews?: Record<string, string>;
  onRegisterLocalMediaPreview?: (logicalUrl: string, objectUrl: string) => void;
  onOpenLandingPreview?: () => void;
}

export function LandingMotionStudioPanel({
  scope,
  tenantSlug,
  locale,
  config,
  onSaveConfig,
  localMediaPreviews,
  onRegisterLocalMediaPreview,
  onOpenLandingPreview,
}: LandingMotionStudioPanelProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();

  const [draft, setDraft] = useState<LandingMotionConfig>(config);
  const [selectedSlideIdx, setSelectedSlideIdx] = useState(0);
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [saveNotice, setSaveNotice] = useState<string | null>(null);

  const safeIdx = Math.max(0, Math.min(selectedSlideIdx, draft.slides.length - 1));
  const activeSlide = draft.slides[safeIdx];
  const mediaPrefix =
    scope === 'platform'
      ? '/media/platform/landing/'
      : `/media/${(tenantSlug || 'future-academy-ye').toLowerCase()}/landing/`;

  function updateSlide(idx: number, patch: Partial<LandingSlideItem>) {
    setValidationError(null);
    setSaveNotice(null);
    setDraft((prev) => ({
      ...prev,
      slides: prev.slides.map((s, i) => (i === idx ? { ...s, ...patch } : s)),
    }));
  }

  function handleMoveSlide(fromIdx: number, toIdx: number) {
    if (toIdx < 0 || toIdx >= draft.slides.length || fromIdx === toIdx) return;
    setDraft((prev) => ({
      ...prev,
      slides: reorderLandingSlides(prev.slides, fromIdx, toIdx),
    }));
    setSelectedSlideIdx(toIdx);
  }

  function handleDrop(targetIdx: number, e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    if (dragIndex !== null && dragIndex !== targetIdx) {
      handleMoveSlide(dragIndex, targetIdx);
    }
    setDragIndex(null);
  }

  function handleAddSlide() {
    if (draft.slides.length >= 12) return;
    const nextNum = draft.slides.length + 1;
    const newSlide: LandingSlideItem = {
      id: `${scope}-slide-${Date.now().toString(36)}`,
      order: draft.slides.length,
      badge_en: scope === 'platform' ? 'Platform Highlight' : 'Campus Highlight',
      badge_ar: scope === 'platform' ? 'ميزة المنصة' : 'إبراز الحرم المدرسي',
      title_en: `Slide ${nextNum} — Modern Education Showcase`,
      title_ar: `الشريحة ${nextNum} — استعراض تعليمي حديث`,
      subtitle_en: 'Configure bilingual copy, panoramic drift, and a safe CTA route.',
      subtitle_ar: 'خصص النص الثنائي وحركة البانوراما ورابط الإجراء الآمن.',
      cta_label_en: scope === 'platform' ? 'Portal Login' : 'Apply Now',
      cta_label_ar: scope === 'platform' ? 'دخول البوابات' : 'سجل الآن',
      cta_href: scope === 'platform' ? '/login' : '/apply',
      media_url: `${mediaPrefix}campus-panorama.jpg`,
      media_type: 'PANORAMA_IMAGE',
      focal_point: '50% 50%',
      overlay_opacity: 0.52,
      transition_override: null,
    };
    setDraft((prev) => ({
      ...prev,
      slides: [...prev.slides, newSlide],
    }));
    setSelectedSlideIdx(draft.slides.length);
  }

  function handleRemoveSlide(idx: number) {
    if (draft.slides.length <= 1) return;
    const nextSlides = draft.slides
      .filter((_, i) => i !== idx)
      .map((s, i) => ({ ...s, order: i }));
    setDraft((prev) => ({ ...prev, slides: nextSlides }));
    setSelectedSlideIdx(Math.max(0, Math.min(idx, nextSlides.length - 1)));
  }

  function handleUploadSlideMedia(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !activeSlide) return;

    const cleanName = file.name.toLowerCase().replace(/[^a-z0-9._-]/g, '-');
    const dotIdx = cleanName.lastIndexOf('.');
    const ext = dotIdx >= 0 ? cleanName.slice(dotIdx) : '';
    const isVideo = ext === '.mp4' || ext === '.webm';
    const isImage = ext === '.png' || ext === '.jpg' || ext === '.jpeg' || ext === '.webp';

    if (!isImage && !isVideo) {
      setValidationError(
        isAr
          ? 'يُسمح فقط بصور PNG/JPG/WebP أو مقاطع MP4/WebM القصيرة.'
          : 'Only PNG/JPG/WebP panoramic images or short MP4/WebM loops are allowed.',
      );
      return;
    }

    const logicalUrl = `${mediaPrefix}slide-${Date.now().toString(36)}${ext}`;
    const check = validateConfinedLandingMediaUrl(logicalUrl, scope, tenantSlug);
    if (!check.valid) {
      setValidationError(check.error || 'Invalid media path.');
      return;
    }

    const previewUrl = URL.createObjectURL(file);
    onRegisterLocalMediaPreview?.(logicalUrl, previewUrl);
    updateSlide(safeIdx, {
      media_url: logicalUrl,
      media_type: isVideo ? 'VIDEO_LOOP' : 'PANORAMA_IMAGE',
    });
    setSaveNotice(
      isAr
        ? `تم تجهيز الوسيط داخل المسار المعزول: ${logicalUrl}`
        : `Staged isolated media asset at ${logicalUrl}`,
    );
  }

  async function handlePublishDeck() {
    setValidationError(null);
    for (const slide of draft.slides) {
      const ctaCheck = validateSafeCtaHref(slide.cta_href);
      if (!ctaCheck.valid) {
        setValidationError(
          isAr
            ? `رابط الإجراء غير آمن في الشريحة "${slide.title_ar}": ${ctaCheck.error}`
            : `Unsafe CTA link on "${slide.title_en}": ${ctaCheck.error}`,
        );
        return;
      }
      const mediaCheck = validateConfinedLandingMediaUrl(slide.media_url, scope, tenantSlug);
      if (!mediaCheck.valid) {
        setValidationError(
          isAr
            ? `مسار الوسيط يخالف العزل في الشريحة "${slide.title_ar}": ${mediaCheck.error}`
            : `Confined path violation on "${slide.title_en}": ${mediaCheck.error}`,
        );
        return;
      }
    }

    await runWithOverlay(
      () => {
        onSaveConfig(draft);
        setSaveNotice(
          isAr
            ? scope === 'platform'
              ? 'تم حفظ ونشر شرائح وحركة واجهة سحابة التعليم المدرسي بنجاح.'
              : 'تم حفظ ونشر شرائح وحركة الصفحة الرئيسية للمدرسة بنجاح.'
            : scope === 'platform'
              ? 'Saved and published School Education Cloud platform landing slide deck & motion config.'
              : 'Saved and published school CMS landing slide deck & motion config.',
        );
      },
      {
        messageEn:
          scope === 'platform'
            ? 'Publishing School Education Cloud Landing Motion Config...'
            : 'Publishing School CMS Landing Motion Config...',
        messageAr:
          scope === 'platform'
            ? 'جاري نشر إعدادات العرض البانورامي لسحابة التعليم المدرسي...'
            : 'جاري نشر شرائح العرض البانورامي للمدرسة...',
        minDisplayMs: 420,
      },
    );
  }

  return (
    <section
      data-testid={scope === 'platform' ? 'platform-landing-studio' : 'cms-landing-studio'}
      className="rounded-2xl border border-slate-200 bg-white p-6 space-y-6"
    >
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-indigo-500" aria-hidden="true" />
            <h2 className="font-display text-base font-bold text-slate-900">
              {scope === 'platform'
                ? isAr
                  ? 'استوديو واجهة سحابة التعليم المدرسي والشرائح البانورامية (Platform Landing Studio)'
                  : 'Platform Landing Studio — School Education Cloud Slide Deck & Panoramic Motion'
                : isAr
                  ? 'استوديو الشرائح والحركة البانورامية للمدرسة (CMS Landing Studio)'
                  : 'CMS Landing Studio — PowerPoint Slide Deck & Panoramic Motion'}
            </h2>
          </div>
          <p className="text-xs text-slate-500">
            {isAr
              ? `الوسائط معزولة حصرياً داخل المسار ${mediaPrefix} مع دعم صور البانوراما ومقاطع MP4/WebM القصيرة.`
              : `Assets are strictly confined to ${mediaPrefix} with PNG/JPG/WebP panoramas and short MP4/WebM loops.`}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {onOpenLandingPreview && (
            <button
              type="button"
              onClick={onOpenLandingPreview}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              {isAr ? 'معاينة الصفحة الكاملة' : 'Open Full Landing'}
            </button>
          )}
          <ActionButton
            variant="primary"
            pill
            method="PATCH"
            onAction={handlePublishDeck}
            loadingLabel={isAr ? 'جاري النشر...' : 'Publishing...'}
            icon={<Save className="h-3.5 w-3.5" aria-hidden="true" />}
          >
            {isAr ? 'حفظ ونشر العرض' : 'Save & Publish Deck'}
          </ActionButton>
        </div>
      </div>

      {validationError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800"
        >
          {validationError}
        </div>
      )}

      {saveNotice && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{saveNotice}</span>
        </div>
      )}

      {/* Global Presentation Mode, Transition Preset & Panoramic Motion Controls */}
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-1.5">
          <label className="block text-xs font-semibold text-slate-700">
            {isAr ? 'نمط العرض التقديمي (Presentation Mode)' : 'Presentation Mode'}
          </label>
          <select
            aria-label={isAr ? 'نمط العرض التقديمي' : 'Presentation Mode'}
            value={draft.presentation_mode}
            onChange={(e) =>
              setDraft((prev) => ({
                ...prev,
                presentation_mode: e.target.value as PresentationMode,
              }))
            }
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium"
          >
            {PRESENTATION_MODE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {isAr ? opt.labelAr : opt.labelEn}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label className="block text-xs font-semibold text-slate-700">
            {isAr ? 'انتقال الشرائح الافتراضي (Transition Preset)' : 'Default Transition Preset'}
          </label>
          <select
            aria-label={isAr ? 'انتقال الشرائح الافتراضي' : 'Default Transition Preset'}
            value={draft.transition_preset}
            onChange={(e) =>
              setDraft((prev) => ({
                ...prev,
                transition_preset: e.target.value as TransitionPreset,
              }))
            }
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium"
          >
            {TRANSITION_PRESET_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {isAr ? opt.labelAr : opt.labelEn}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label className="block text-xs font-semibold text-slate-700">
            {isAr ? 'الحركة البانورامية (Panoramic Motion)' : 'Panoramic Motion Style'}
          </label>
          <select
            aria-label={isAr ? 'الحركة البانورامية' : 'Panoramic Motion Style'}
            value={draft.panoramic_motion.mode}
            onChange={(e) =>
              setDraft((prev) => ({
                ...prev,
                panoramic_motion: {
                  ...prev.panoramic_motion,
                  mode: e.target.value as PanoramicMotionMode,
                },
              }))
            }
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium"
          >
            {PANORAMIC_MOTION_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {isAr ? opt.labelAr : opt.labelEn}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Motion Speed, Autoplay & Interval Controls */}
      <div className="grid gap-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
          <input
            type="checkbox"
            checked={draft.panoramic_motion.enabled}
            onChange={(e) =>
              setDraft((prev) => ({
                ...prev,
                panoramic_motion: { ...prev.panoramic_motion, enabled: e.target.checked },
              }))
            }
          />
          <span>{isAr ? 'تفعيل الحركة البانورامية' : 'Enable Panoramic Motion'}</span>
        </label>

        <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
          <input
            type="checkbox"
            checked={draft.panoramic_motion.auto_play}
            onChange={(e) =>
              setDraft((prev) => ({
                ...prev,
                panoramic_motion: { ...prev.panoramic_motion, auto_play: e.target.checked },
              }))
            }
          />
          <span>{isAr ? 'تشغيل تلقائي للشرائح' : 'Autoplay Slides'}</span>
        </label>

        <div className="space-y-1">
          <div className="flex items-center justify-between text-xs text-slate-600">
            <span>{isAr ? 'سرعة البانوراما (ثانية)' : 'Pan Speed (sec)'}</span>
            <span className="font-mono font-semibold tabular-nums">
              {draft.panoramic_motion.speed_seconds}s
            </span>
          </div>
          <input
            type="range"
            min={6}
            max={40}
            step={2}
            value={draft.panoramic_motion.speed_seconds}
            onChange={(e) =>
              setDraft((prev) => ({
                ...prev,
                panoramic_motion: {
                  ...prev.panoramic_motion,
                  speed_seconds: Number(e.target.value),
                },
              }))
            }
            className="w-full"
          />
        </div>

        <div className="space-y-1">
          <div className="flex items-center justify-between text-xs text-slate-600">
            <span>{isAr ? 'مدة الشريحة (مللي ثانية)' : 'Slide Interval (ms)'}</span>
            <span className="font-mono font-semibold tabular-nums">
              {(draft.panoramic_motion.interval_ms / 1000).toFixed(1)}s
            </span>
          </div>
          <input
            type="range"
            min={3000}
            max={15000}
            step={500}
            value={draft.panoramic_motion.interval_ms}
            onChange={(e) =>
              setDraft((prev) => ({
                ...prev,
                panoramic_motion: {
                  ...prev.panoramic_motion,
                  interval_ms: Number(e.target.value),
                },
              }))
            }
            className="w-full"
          />
        </div>
      </div>

      {/* Live Mini Preview */}
      <div className="space-y-2">
        <div className="flex items-center justify-between text-xs text-slate-500">
          <span className="font-semibold text-slate-700">
            {isAr ? 'معاينة حية للعرض التقديمي والحركة' : 'Live Interactive Deck & Motion Preview'}
          </span>
          <span className="font-mono">
            {draft.presentation_mode} · {draft.transition_preset} · {draft.panoramic_motion.mode}
          </span>
        </div>
        <PanoramicDeckLanding
          config={draft}
          locale={locale}
          scope={scope}
          compact
          localMediaPreviews={localMediaPreviews}
          controlledIndex={safeIdx}
          onActiveSlideChange={setSelectedSlideIdx}
        />
      </div>

      {/* Two-Column Slide Deck Organizer + Bilingual Slide Inspector */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Slide List with Drag & Drop + Reorder Arrows */}
        <div className="space-y-3 lg:col-span-5">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold text-slate-700">
              {isAr
                ? `ترتيب الشرائح (${draft.slides.length}/12)`
                : `Slide Sequence (${draft.slides.length}/12)`}
            </h3>
            <button
              type="button"
              onClick={handleAddSlide}
              disabled={draft.slides.length >= 12}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'إضافة شريحة' : 'Add Slide'}</span>
            </button>
          </div>

          <div className="space-y-2">
            {draft.slides.map((slide, idx) => {
              const isSelected = idx === safeIdx;
              return (
                <div
                  key={slide.id}
                  draggable
                  onDragStart={() => setDragIndex(idx)}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => handleDrop(idx, e)}
                  className={`flex items-center gap-2 rounded-xl border p-3 transition-colors ${
                    isSelected
                      ? 'border-indigo-500 bg-indigo-50/70'
                      : 'border-slate-200 bg-slate-50/50 hover:bg-slate-100/70'
                  }`}
                >
                  <GripVertical className="h-4 w-4 shrink-0 text-slate-400 cursor-grab" aria-hidden="true" />
                  <button
                    type="button"
                    onClick={() => setSelectedSlideIdx(idx)}
                    className="min-w-0 flex-1 text-start"
                  >
                    <div className="flex items-center gap-1.5 text-[11px] font-mono text-slate-500">
                      <span>#{idx + 1}</span>
                      <span>·</span>
                      {slide.media_type === 'VIDEO_LOOP' ? (
                        <Film className="h-3 w-3" aria-hidden="true" />
                      ) : (
                        <ImageIcon className="h-3 w-3" aria-hidden="true" />
                      )}
                      <span>{slide.transition_override || draft.transition_preset}</span>
                    </div>
                    <div className="mt-0.5 truncate text-xs font-semibold text-slate-900">
                      {isAr ? slide.title_ar : slide.title_en}
                    </div>
                  </button>

                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      disabled={idx === 0}
                      onClick={() => handleMoveSlide(idx, idx - 1)}
                      aria-label={isAr ? `تحريك الشريحة ${idx + 1} لأعلى` : `Move slide ${idx + 1} up`}
                      className="rounded p-1 text-slate-500 hover:bg-white disabled:opacity-30"
                    >
                      <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      disabled={idx === draft.slides.length - 1}
                      onClick={() => handleMoveSlide(idx, idx + 1)}
                      aria-label={isAr ? `تحريك الشريحة ${idx + 1} لأسفل` : `Move slide ${idx + 1} down`}
                      className="rounded p-1 text-slate-500 hover:bg-white disabled:opacity-30"
                    >
                      <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      disabled={draft.slides.length <= 1}
                      onClick={() => handleRemoveSlide(idx)}
                      aria-label={isAr ? `حذف الشريحة ${idx + 1}` : `Delete slide ${idx + 1}`}
                      className="rounded p-1 text-rose-600 hover:bg-rose-50 disabled:opacity-30"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Active Slide Bilingual Inspector */}
        {activeSlide && (
          <div className="space-y-4 rounded-xl border border-slate-200 bg-slate-50/60 p-4 lg:col-span-7">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
              <div className="text-xs font-bold text-slate-900">
                {isAr
                  ? `تحرير الشريحة #${safeIdx + 1}`
                  : `Editing Slide #${safeIdx + 1}`}
              </div>
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">
                <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'رفع صورة بانورامية / MP4' : 'Upload Panorama / MP4'}</span>
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp,video/mp4,video/webm"
                  onChange={handleUploadSlideMedia}
                  className="sr-only"
                />
              </label>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'العنوان الرئيسي (إنجليزي)' : 'Title (English)'}
                </label>
                <input
                  type="text"
                  value={activeSlide.title_en}
                  onChange={(e) => updateSlide(safeIdx, { title_en: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'العنوان الرئيسي (عربي)' : 'Title (Arabic)'}
                </label>
                <input
                  type="text"
                  dir="rtl"
                  value={activeSlide.title_ar}
                  onChange={(e) => updateSlide(safeIdx, { title_ar: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'الوصف الفرعي (إنجليزي)' : 'Subtitle (English)'}
                </label>
                <textarea
                  rows={2}
                  value={activeSlide.subtitle_en}
                  onChange={(e) => updateSlide(safeIdx, { subtitle_en: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'الوصف الفرعي (عربي)' : 'Subtitle (Arabic)'}
                </label>
                <textarea
                  rows={2}
                  dir="rtl"
                  value={activeSlide.subtitle_ar}
                  onChange={(e) => updateSlide(safeIdx, { subtitle_ar: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'عنوان الزر (إنجليزي)' : 'CTA Label (English)'}
                </label>
                <input
                  type="text"
                  value={activeSlide.cta_label_en}
                  onChange={(e) => updateSlide(safeIdx, { cta_label_en: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'عنوان الزر (عربي)' : 'CTA Label (Arabic)'}
                </label>
                <input
                  type="text"
                  dir="rtl"
                  value={activeSlide.cta_label_ar}
                  onChange={(e) => updateSlide(safeIdx, { cta_label_ar: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'رابط الزر (CTA Route / URL)' : 'CTA Target (cta_href)'}
                </label>
                <input
                  type="text"
                  dir="ltr"
                  value={activeSlide.cta_href || ''}
                  onChange={(e) => updateSlide(safeIdx, { cta_href: e.target.value })}
                  placeholder="/apply"
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-mono"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'تخصيص الانتقال لهذه الشريحة' : 'Slide Transition Override'}
                </label>
                <select
                  value={activeSlide.transition_override || ''}
                  onChange={(e) =>
                    updateSlide(safeIdx, {
                      transition_override: (e.target.value || null) as TransitionPreset | null,
                    })
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                >
                  <option value="">
                    {isAr ? 'استخدام الافتراضي للعرض' : 'Use Deck Default'}
                  </option>
                  {TRANSITION_PRESET_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {isAr ? opt.labelAr : opt.labelEn}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  {isAr ? 'مسار الوسيط المعزول' : 'Confined Media Path'}
                </label>
                <input
                  type="text"
                  dir="ltr"
                  value={activeSlide.media_url || ''}
                  onChange={(e) => updateSlide(safeIdx, { media_url: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-mono"
                />
              </div>
              <div className="space-y-1">
                <div className="flex items-center justify-between text-[11px] font-semibold text-slate-600">
                  <span>{isAr ? 'تعتيم الخلفية للوضوح (Scrim)' : 'Overlay Scrim Opacity'}</span>
                  <span className="font-mono tabular-nums">
                    {Math.round((activeSlide.overlay_opacity ?? 0.52) * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  min={0.2}
                  max={0.85}
                  step={0.02}
                  value={activeSlide.overlay_opacity ?? 0.52}
                  onChange={(e) =>
                    updateSlide(safeIdx, { overlay_opacity: Number(e.target.value) })
                  }
                  className="w-full"
                />
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
