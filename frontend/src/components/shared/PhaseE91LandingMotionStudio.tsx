"use client";

import React, { useEffect, useState } from "react";
import { useLocale } from "@/lib/i18n";
import {
  buildDefaultNextPlatformDeck,
  buildDefaultNextTenantDeck,
  isConfinedNextLandingMediaUrl,
  patchPlatformLandingMotionApi,
  patchTenantLandingMotionApi,
  uploadPlatformLandingMediaApi,
  uploadTenantLandingMediaApi,
  validateNextSafeCtaHref,
  type NextLandingMotionConfig,
  type NextLandingSlideItem,
  type NextPanoramicMotionMode,
  type NextPresentationMode,
  type NextTransitionPreset,
} from "@/lib/phaseE91LandingMotionApi";
import PanoramicDeckLanding from "@/components/shared/PanoramicDeckLanding";
import {
  NextActionButton,
  useNextThemeEngine,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";

interface PhaseE91StudioProps {
  scope: "platform" | "tenant";
  tenantSlug?: string;
  initialConfig?: NextLandingMotionConfig;
}

function resolveClientSubdomainSlug(): string {
  if (typeof window === "undefined") return "";
  const host = window.location.hostname.toLowerCase();
  const base = (process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online").toLowerCase();
  if (host.endsWith(`.${base}`)) {
    const sub = host.slice(0, -(base.length + 1));
    if (sub && !sub.includes(".") && sub !== "www") {
      return sub;
    }
  }
  return "";
}

export default function PhaseE91LandingMotionStudio({
  scope,
  tenantSlug,
  initialConfig,
}: PhaseE91StudioProps) {
  const { isAr, locale, brand } = useLocale();
  const { runWithOverlay } = useNextThemeEngine();

  const effectiveSlug =
    scope === "platform"
      ? "platform"
      : (
          tenantSlug ||
          (brand.slug && brand.slug !== "alnoor-academy" ? brand.slug : "") ||
          resolveClientSubdomainSlug() ||
          brand.slug ||
          ""
        )
          .trim()
          .toLowerCase();

  const [draft, setDraft] = useState<NextLandingMotionConfig>(
    () =>
      initialConfig ??
      (scope === "platform"
        ? buildDefaultNextPlatformDeck()
        : buildDefaultNextTenantDeck(
            effectiveSlug || "school",
            brand.brand_name_en,
            brand.brand_name_ar,
          )),
  );
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [dragIdx, setDragIdx] = useState<number | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Hydrate live landing motion deck from the active tenant/platform backend API
  useEffect(() => {
    if (initialConfig) {
      setDraft(initialConfig);
      return;
    }
    let cancelled = false;
    const endpoint =
      scope === "platform"
        ? "/api/v1/platform/landing-motion"
        : "/api/v1/public/cms/landing-motion";
    fetch(endpoint, { cache: "no-store", credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (cancelled) return;
        const liveCfg = data?.landing_motion_config as NextLandingMotionConfig | undefined;
        if (liveCfg?.slides?.length) {
          setDraft(liveCfg);
        }
      })
      .catch(() => {
        // Keep current draft on transient network error
      });
    return () => {
      cancelled = true;
    };
  }, [scope, effectiveSlug, initialConfig]);

  const safeIdx = Math.max(0, Math.min(selectedIdx, draft.slides.length - 1));
  const activeSlide = draft.slides[safeIdx];
  const mediaPrefix =
    scope === "platform"
      ? "/media/platform/landing/"
      : `/media/${effectiveSlug}/landing/`;

  function updateSlide(idx: number, patch: Partial<NextLandingSlideItem>) {
    setErrorMsg(null);
    setNotice(null);
    setDraft((prev) => ({
      ...prev,
      slides: prev.slides.map((s, i) => (i === idx ? { ...s, ...patch } : s)),
    }));
  }

  function moveSlide(from: number, to: number) {
    if (to < 0 || to >= draft.slides.length || from === to) return;
    setDraft((prev) => {
      const next = [...prev.slides];
      const [moved] = next.splice(from, 1);
      next.splice(to, 0, moved);
      return { ...prev, slides: next.map((s, i) => ({ ...s, order: i })) };
    });
    setSelectedIdx(to);
  }

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !activeSlide) return;
    setErrorMsg(null);
    try {
      const res =
        scope === "platform"
          ? await uploadPlatformLandingMediaApi(file)
          : await uploadTenantLandingMediaApi(file);
      updateSlide(safeIdx, { media_url: res.public_url, media_type: res.media_type });
      setNotice(`Uploaded confined asset: ${res.public_url}`);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : isAr
            ? "فشل رفع الوسائط إلى المسار المعزول. تأكد من تسجيل الدخول بصلاحية CMS."
            : "Failed to upload media asset. Ensure you are signed in with CMS permissions.",
      );
    }
  }

  async function handlePublish() {
    setErrorMsg(null);
    for (const slide of draft.slides) {
      if (slide.cta_href && !validateNextSafeCtaHref(slide.cta_href)) {
        setErrorMsg(`Unsafe cta_href blocked on slide "${slide.title_en}".`);
        return;
      }
      if (!isConfinedNextLandingMediaUrl(slide.media_url, scope, effectiveSlug)) {
        setErrorMsg(`Media URL must stay strictly inside ${mediaPrefix}.`);
        return;
      }
    }

    const idempotencyKey = `e91-${scope}-${Date.now()}`;
    await runWithOverlay(
      async () => {
        try {
          if (scope === "platform") {
            await patchPlatformLandingMotionApi(draft, idempotencyKey);
          } else {
            await patchTenantLandingMotionApi(draft, idempotencyKey);
          }
          setNotice(
            isAr
              ? "تم حفظ ونشر إعدادات الشرائح والحركة البانورامية بنجاح."
              : "Saved and published landing slide deck & panoramic motion config.",
          );
        } catch (err) {
          setErrorMsg(
            err instanceof Error
              ? err.message
              : isAr
                ? "فشل حفظ إعدادات الشرائح. تأكد من تسجيل الدخول بصلاحية admin.cms.write."
                : "Failed to publish slide deck. Ensure you are signed in with admin.cms.write permission.",
          );
        }
      },
      {
        messageEn: "Publishing panoramic landing deck...",
        messageAr: "جاري نشر شرائح العرض البانورامي...",
      },
    );
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <h2 className="text-base font-bold text-slate-900">
            {scope === "platform"
              ? isAr
                ? "استوديو واجهة سحابة التعليم المدرسي والشرائح البانورامية (Platform Landing Studio)"
                : "Platform Landing Studio — School Education Cloud Slide Deck & Panoramic Motion"
              : isAr
                ? "استوديو الشرائح والحركة البانورامية للمدرسة (CMS Landing Studio)"
                : "CMS Landing Studio — PowerPoint Slide Deck & Panoramic Motion"}
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            {isAr
              ? `الوسائط معزولة حصرياً داخل ${mediaPrefix}`
              : `Confined media storage: ${mediaPrefix}`}
          </p>
        </div>
        <NextActionButton variant="primary" pill onAction={handlePublish}>
          {isAr ? "حفظ ونشر العرض" : "Save & Publish Deck"}
        </NextActionButton>
      </div>

      {errorMsg && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
          {notice}
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-3 text-xs">
        <div>
          <label htmlFor={`cms-${scope}-presentation-mode`} className="font-semibold text-slate-700">
            {isAr ? "نمط العرض" : "Presentation Mode"}
          </label>
          <select
            id={`cms-${scope}-presentation-mode`}
            name={`cms_${scope}_presentation_mode`}
            value={draft.presentation_mode}
            onChange={(e) =>
              setDraft({ ...draft, presentation_mode: e.target.value as NextPresentationMode })
            }
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
          >
            <option value="HYBRID_SCROLL_DECK">HYBRID_SCROLL_DECK</option>
            <option value="POWERPOINT_DECK">POWERPOINT_DECK</option>
            <option value="PANORAMIC_SHOWCASE">PANORAMIC_SHOWCASE</option>
          </select>
        </div>

        <div>
          <label htmlFor={`cms-${scope}-transition-preset`} className="font-semibold text-slate-700">
            {isAr ? "نمط الانتقال" : "Transition Preset"}
          </label>
          <select
            id={`cms-${scope}-transition-preset`}
            name={`cms_${scope}_transition_preset`}
            value={draft.transition_preset}
            onChange={(e) =>
              setDraft({ ...draft, transition_preset: e.target.value as NextTransitionPreset })
            }
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
          >
            <option value="MORPH_FADE">MORPH_FADE</option>
            <option value="SLIDE_PUSH">SLIDE_PUSH</option>
            <option value="CUBE_3D">CUBE_3D</option>
            <option value="CURTAIN_WIPE">CURTAIN_WIPE</option>
            <option value="ZOOM_PANORAMA">ZOOM_PANORAMA</option>
          </select>
        </div>

        <div>
          <label htmlFor={`cms-${scope}-panoramic-motion`} className="font-semibold text-slate-700">
            {isAr ? "الحركة البانورامية" : "Panoramic Motion"}
          </label>
          <select
            id={`cms-${scope}-panoramic-motion`}
            name={`cms_${scope}_panoramic_motion`}
            value={draft.panoramic_motion.mode}
            onChange={(e) =>
              setDraft({
                ...draft,
                panoramic_motion: {
                  ...draft.panoramic_motion,
                  mode: e.target.value as NextPanoramicMotionMode,
                },
              })
            }
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
          >
            <option value="KEN_BURNS">KEN_BURNS</option>
            <option value="HORIZONTAL_PAN">HORIZONTAL_PAN</option>
            <option value="PARALLAX_DEPTH">PARALLAX_DEPTH</option>
          </select>
        </div>
      </div>

      <PanoramicDeckLanding
        config={draft}
        locale={locale}
        scope={scope}
        compact
        controlledIndex={safeIdx}
        onActiveSlideChange={setSelectedIdx}
      />

      <div className="grid gap-5 lg:grid-cols-12 text-xs">
        <div className="space-y-2 lg:col-span-5">
          {draft.slides.map((slide, idx) => (
            <div
              key={slide.id}
              draggable
              onDragStart={() => setDragIdx(idx)}
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => {
                if (dragIdx !== null) moveSlide(dragIdx, idx);
                setDragIdx(null);
              }}
              className={`flex items-center justify-between gap-2 rounded-lg border p-2.5 ${
                idx === safeIdx ? "border-indigo-500 bg-indigo-50/70" : "border-slate-200 bg-slate-50"
              }`}
            >
              <button
                type="button"
                onClick={() => setSelectedIdx(idx)}
                className="min-w-0 flex-1 truncate text-start font-semibold text-slate-900"
              >
                #{idx + 1} · {isAr ? slide.title_ar : slide.title_en}
              </button>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  disabled={idx === 0}
                  onClick={() => moveSlide(idx, idx - 1)}
                  className="rounded border border-slate-300 px-1.5 py-0.5 disabled:opacity-30"
                >
                  ↑
                </button>
                <button
                  type="button"
                  disabled={idx === draft.slides.length - 1}
                  onClick={() => moveSlide(idx, idx + 1)}
                  className="rounded border border-slate-300 px-1.5 py-0.5 disabled:opacity-30"
                >
                  ↓
                </button>
              </div>
            </div>
          ))}
        </div>

        {activeSlide && (
          <div className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2 lg:col-span-7">
            <div>
              <label htmlFor={`cms-${scope}-slide-title-en`} className="font-semibold text-slate-700">Title (EN)</label>
              <input
                id={`cms-${scope}-slide-title-en`}
                name={`cms_${scope}_slide_title_en`}
                value={activeSlide.title_en}
                onChange={(e) => updateSlide(safeIdx, { title_en: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
              />
            </div>
            <div>
              <label htmlFor={`cms-${scope}-slide-title-ar`} className="font-semibold text-slate-700">Title (AR)</label>
              <input
                id={`cms-${scope}-slide-title-ar`}
                name={`cms_${scope}_slide_title_ar`}
                dir="rtl"
                value={activeSlide.title_ar}
                onChange={(e) => updateSlide(safeIdx, { title_ar: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
              />
            </div>
            <div>
              <label htmlFor={`cms-${scope}-slide-cta-href`} className="font-semibold text-slate-700">CTA Target (cta_href)</label>
              <input
                id={`cms-${scope}-slide-cta-href`}
                name={`cms_${scope}_slide_cta_href`}
                dir="ltr"
                value={activeSlide.cta_href || ""}
                onChange={(e) => updateSlide(safeIdx, { cta_href: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono"
              />
            </div>
            <div>
              <label htmlFor={`cms-${scope}-slide-media-upload`} className="font-semibold text-slate-700">Upload Panorama / MP4</label>
              <input
                id={`cms-${scope}-slide-media-upload`}
                name={`cms_${scope}_slide_media_upload`}
                type="file"
                accept="image/png,image/jpeg,image/webp,video/mp4,video/webm"
                onChange={handleUpload}
                className="mt-1 block w-full text-xs"
              />
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
