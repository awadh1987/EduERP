"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  resolveNextDirectionalTransition,
  validateNextSafeCtaHref,
  wrapNextSlideIndex,
  type NextLandingMotionConfig,
} from "@/lib/phaseE91LandingMotionApi";

export interface NextPanoramicDeckProps {
  config: NextLandingMotionConfig;
  locale: "ar" | "en";
  scope: "platform" | "tenant";
  brandLogoUrl?: string | null;
  brandName?: string;
  secondaryCta?: {
    labelEn: string;
    labelAr: string;
    href: string;
  };
  compact?: boolean;
  controlledIndex?: number;
  onActiveSlideChange?: (index: number) => void;
}

export default function PanoramicDeckLanding({
  config,
  locale,
  scope,
  brandLogoUrl,
  brandName,
  secondaryCta,
  compact = false,
  controlledIndex,
  onActiveSlideChange,
}: NextPanoramicDeckProps) {
  const isAr = locale === "ar";
  const slides = config.slides || [];
  const totalSlides = slides.length;

  const [internalIndex, setInternalIndex] = useState(0);
  const [stepDirection, setStepDirection] = useState<1 | -1>(1);
  const [userPaused, setUserPaused] = useState(false);
  const [tabHidden, setTabHidden] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [failedSlides, setFailedSlides] = useState<Record<string, boolean>>({});
  const [prevIndex, setPrevIndex] = useState<number | null>(null);
  const [parallax, setParallax] = useState({ x: 0, y: 0 });
  const [epoch, setEpoch] = useState(0);

  const containerRef = useRef<HTMLElement | null>(null);
  const touchStartXRef = useRef<number | null>(null);

  const activeIndex = useMemo(() => {
    const raw = controlledIndex !== undefined ? controlledIndex : internalIndex;
    if (totalSlides <= 0) return 0;
    return Math.max(0, Math.min(raw, totalSlides - 1));
  }, [controlledIndex, internalIndex, totalSlides]);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReducedMotion(mq.matches);
    const onChange = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, []);

  useEffect(() => {
    if (typeof document === "undefined") return;
    const onVis = () => setTabHidden(document.visibilityState === "hidden");
    onVis();
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  useEffect(() => {
    if (typeof document === "undefined") return;
    const onFs = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);

  const stepSlide = useCallback(
    (delta: 1 | -1) => {
      if (totalSlides <= 1) return;
      const next = wrapNextSlideIndex(activeIndex, delta, totalSlides);
      setPrevIndex(activeIndex);
      setStepDirection(delta);
      setEpoch((e) => e + 1);
      setInternalIndex(next);
      onActiveSlideChange?.(next);
    },
    [activeIndex, totalSlides, onActiveSlideChange],
  );

  const isPlaying =
    totalSlides > 1 &&
    !reducedMotion &&
    config.panoramic_motion.auto_play &&
    !userPaused &&
    !tabHidden;

  useEffect(() => {
    if (!isPlaying) return;
    const ms = Math.max(2000, Math.min(30000, config.panoramic_motion.interval_ms || 6500));
    const timer = window.setInterval(() => stepSlide(1), ms);
    return () => window.clearInterval(timer);
  }, [isPlaying, config.panoramic_motion.interval_ms, stepSlide]);

  useEffect(() => {
    if (compact || typeof window === "undefined") return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      if (e.key === "ArrowRight") {
        e.preventDefault();
        stepSlide(isAr ? -1 : 1);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        stepSlide(isAr ? 1 : -1);
      } else if (e.key === " " && e.target === document.body) {
        e.preventDefault();
        setUserPaused((p) => !p);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [compact, isAr, stepSlide]);

  if (totalSlides === 0) return null;

  const activeSlide = slides[activeIndex];
  const effectiveTransition = reducedMotion
    ? "REDUCED_FADE"
    : activeSlide.transition_override || config.transition_preset;
  const vector = resolveNextDirectionalTransition(effectiveTransition, stepDirection, isAr);

  const parallaxActive =
    !reducedMotion &&
    config.panoramic_motion.enabled &&
    config.panoramic_motion.mode === "PARALLAX_DEPTH";

  const motionClass =
    !reducedMotion && config.panoramic_motion.enabled
      ? config.panoramic_motion.mode === "KEN_BURNS"
        ? "erp-pano-ken-burns"
        : config.panoramic_motion.mode === "HORIZONTAL_PAN"
          ? "erp-pano-horizontal-pan"
          : ""
      : "";

  const safePrimaryHref = validateNextSafeCtaHref(activeSlide.cta_href);
  const safeSecondaryHref = validateNextSafeCtaHref(secondaryCta?.href);

  const heightClass = compact
    ? "min-h-[320px] rounded-2xl"
    : config.presentation_mode === "POWERPOINT_DECK"
      ? "min-h-[calc(100vh-4.25rem)]"
      : "min-h-[560px] lg:min-h-[640px]";

  return (
    <section
      ref={containerRef}
      data-scope={scope}
      data-presentation-mode={config.presentation_mode}
      data-transition={effectiveTransition}
      aria-roledescription="carousel"
      aria-label={isAr ? "العرض التقديمي البانورامي" : "Panoramic presentation deck"}
      onPointerMove={(e) => {
        if (!parallaxActive || !containerRef.current) return;
        const rect = containerRef.current.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const nx = (e.clientX - rect.left) / rect.width - 0.5;
        const ny = (e.clientY - rect.top) / rect.height - 0.5;
        setParallax({ x: -nx * 24, y: -ny * 16 });
      }}
      onTouchStart={(e) => {
        touchStartXRef.current = e.touches[0]?.clientX ?? null;
      }}
      onTouchEnd={(e) => {
        const startX = touchStartXRef.current;
        touchStartXRef.current = null;
        if (startX === null) return;
        const dx = (e.changedTouches[0]?.clientX ?? startX) - startX;
        if (Math.abs(dx) < 42) return;
        stepSlide((isAr ? dx > 0 : dx < 0) ? 1 : -1);
      }}
      className={`relative flex w-full flex-col justify-between overflow-hidden bg-slate-950 text-white ${heightClass}`}
    >
      {/* Previous Slide Underlay (prevents black frame during transitions) */}
      {prevIndex !== null && prevIndex !== activeIndex && slides[prevIndex] && slides[prevIndex].media_url && slides[prevIndex].media_type !== "VIDEO_LOOP" && !failedSlides[slides[prevIndex].id] && (
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={slides[prevIndex].media_url}
            alt=""
            referrerPolicy="no-referrer"
            style={{ objectPosition: slides[prevIndex].focal_point || "50% 50%" }}
            className="h-full w-full object-cover"
          />
        </div>
      )}

      {/* Active Slide Backdrop */}
      <div
        key={`${activeSlide.id}-${epoch}`}
        className={`absolute inset-0 overflow-hidden ${
          epoch > 0 ? `erp-deck-transition-${effectiveTransition}` : ""
        }`}
        style={
          {
            "--deck-enter-x": vector.enterTranslateX,
            "--deck-cube-rot": vector.cubeEnterRotateY,
            "--deck-clip-from": vector.curtainClipFrom,
          } as React.CSSProperties
        }
      >
        {activeSlide.media_url && !failedSlides[activeSlide.id] ? (
          activeSlide.media_type === "VIDEO_LOOP" ? (
            <video
              src={activeSlide.media_url}
              autoPlay={!reducedMotion}
              muted
              loop
              playsInline
              onError={() => setFailedSlides((p) => ({ ...p, [activeSlide.id]: true }))}
              style={
                {
                  objectPosition: activeSlide.focal_point || "50% 50%",
                  "--pano-speed": `${Math.max(4, config.panoramic_motion.speed_seconds || 18)}s`,
                  ...(parallaxActive
                    ? {
                        transform: `scale(1.1) translate3d(${parallax.x}px, ${parallax.y}px, 0)`,
                        transition: "transform 180ms ease-out",
                      }
                    : {}),
                } as React.CSSProperties
              }
              className={`h-full w-full object-cover ${motionClass}`}
            />
          ) : (
            <img
              src={activeSlide.media_url}
              alt={isAr ? activeSlide.title_ar : activeSlide.title_en}
              referrerPolicy="no-referrer"
              loading="eager"
              onError={() => setFailedSlides((p) => ({ ...p, [activeSlide.id]: true }))}
              style={
                {
                  objectPosition: activeSlide.focal_point || "50% 50%",
                  "--pano-speed": `${Math.max(4, config.panoramic_motion.speed_seconds || 18)}s`,
                  ...(parallaxActive
                    ? {
                        transform: `scale(1.1) translate3d(${parallax.x}px, ${parallax.y}px, 0)`,
                        transition: "transform 180ms ease-out",
                      }
                    : {}),
                } as React.CSSProperties
              }
              className={`h-full w-full object-cover ${motionClass}`}
            />
          )
        ) : (
          <div
            className={`h-full w-full ${motionClass}`}
            style={{
              background:
                scope === "platform"
                  ? "radial-gradient(circle at 20% 20%, rgba(99,102,241,0.55), transparent 55%), radial-gradient(circle at 80% 80%, rgba(249,115,22,0.35), transparent 55%), linear-gradient(135deg, #070b14, #111c36)"
                  : "linear-gradient(135deg, var(--brand-primary, #1e3a8a), #0f172a, var(--brand-secondary, #0d9488))",
            }}
          />
        )}

        <div
          aria-hidden="true"
          className="absolute inset-0"
          style={{
            background: `linear-gradient(180deg, rgba(7,11,20,${Math.min(0.82, (activeSlide.overlay_opacity ?? 0.52) * 0.75)}) 0%, rgba(7,11,20,${Math.min(0.92, (activeSlide.overlay_opacity ?? 0.52) + 0.22)}) 100%)`,
          }}
        />
      </div>

      {/* Frosted-Glass Headline Card */}
      <div className={`relative z-10 mx-auto flex w-full max-w-7xl flex-1 items-center ${compact ? "px-5 py-6" : "px-6 pt-14 pb-8"}`}>
        <div
          key={`copy-${activeSlide.id}-${epoch}`}
          className={`${epoch > 0 ? "erp-deck-text-enter " : ""}w-full rounded-2xl border border-white/15 backdrop-blur-xl ${compact ? "max-w-xl p-5" : "max-w-3xl p-7 sm:p-9"}`}
          style={{
            backgroundColor: "rgba(9, 13, 22, 0.56)",
            boxShadow: "inset 0 1px 0 0 rgba(255,255,255,0.16), 0 24px 60px -20px rgba(2,6,23,0.75)",
          }}
        >
          {brandLogoUrl && (
            <div className="mb-3 flex items-center gap-3">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-white/25 bg-white/95 p-1.5 shadow-md">
                <img
                  src={brandLogoUrl}
                  alt={brandName || "Institution Emblem"}
                  referrerPolicy="no-referrer"
                  onError={(e) => {
                    const img = e.currentTarget;
                    if (!img.dataset.fallback) {
                      img.dataset.fallback = "1";
                      img.src = "/brand/eduerp-logo-128.png";
                    }
                  }}
                  className="h-full w-full object-contain"
                />
              </div>
              {brandName && (
                <span className="text-xs font-extrabold tracking-wide text-white/95 sm:text-sm">
                  {brandName}
                </span>
              )}
            </div>
          )}
          {(isAr ? activeSlide.badge_ar : activeSlide.badge_en) && (
            <p className="text-xs font-semibold tracking-wide text-amber-300">
              {isAr ? activeSlide.badge_ar : activeSlide.badge_en}
            </p>
          )}
          <h1 className={`mt-2.5 font-extrabold leading-[1.14] tracking-tight text-white [text-wrap:balance] ${compact ? "text-xl sm:text-2xl" : "text-3xl sm:text-5xl"}`}>
            {isAr ? activeSlide.title_ar : activeSlide.title_en}
          </h1>
          {(isAr ? activeSlide.subtitle_ar : activeSlide.subtitle_en) && (
            <p className={`mt-3.5 max-w-2xl leading-relaxed text-slate-200 ${compact ? "text-xs sm:text-sm" : "text-sm sm:text-lg"}`}>
              {isAr ? activeSlide.subtitle_ar : activeSlide.subtitle_en}
            </p>
          )}

          {!compact && (
            <div className="mt-6 flex flex-wrap items-center gap-3">
              {safePrimaryHref && (isAr ? activeSlide.cta_label_ar : activeSlide.cta_label_en) && (
                <Link
                  href={safePrimaryHref}
                  style={{
                    backgroundColor:
                      scope === "platform"
                        ? "var(--theme-cta-primary, #6366f1)"
                        : "var(--brand-primary, #1e3a8a)",
                  }}
                  className="rounded-full px-6 py-3 text-sm font-semibold text-white shadow-lg transition hover:opacity-95 whitespace-nowrap"
                >
                  {isAr ? activeSlide.cta_label_ar : activeSlide.cta_label_en}
                </Link>
              )}
              {secondaryCta && safeSecondaryHref && (
                <Link
                  href={safeSecondaryHref}
                  className="rounded-full border border-white/25 bg-white/10 px-6 py-3 text-sm font-semibold text-white backdrop-blur transition hover:bg-white/20 whitespace-nowrap"
                >
                  {isAr ? secondaryCta.labelAr : secondaryCta.labelEn}
                </Link>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Frosted-Glass PowerPoint Presentation Dock */}
      <div className={`relative z-10 mx-auto w-full max-w-7xl ${compact ? "px-5 pb-4" : "px-6 pb-6"}`}>
        <div
          className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/15 px-4 py-2.5 backdrop-blur-xl"
          style={{ backgroundColor: "rgba(9, 13, 22, 0.62)" }}
        >
          <div role="tablist" className="flex flex-1 items-center gap-2 min-w-[140px]">
            {slides.map((slide, idx) => {
              const isCurrent = idx === activeIndex;
              return (
                <button
                  key={slide.id}
                  type="button"
                  role="tab"
                  aria-selected={isCurrent}
                  aria-label={`${isAr ? "الشريحة" : "Slide"} ${idx + 1}`}
                  onClick={() => {
                    setStepDirection(idx >= activeIndex ? 1 : -1);
                    setEpoch((e) => e + 1);
                    setInternalIndex(idx);
                    onActiveSlideChange?.(idx);
                  }}
                  className={`relative h-2 overflow-hidden rounded-full transition-all duration-200 ${
                    isCurrent ? "flex-[2.2] bg-white/25" : "flex-1 bg-white/15 hover:bg-white/30"
                  }`}
                >
                  {isCurrent && (
                    <span
                      key={`bar-${activeSlide.id}-${epoch}-${isPlaying ? "play" : "pause"}`}
                      className={isPlaying ? "erp-deck-progress-bar absolute inset-0 rounded-full" : "absolute inset-0 rounded-full"}
                      style={
                        {
                          backgroundColor: scope === "platform" ? "#818cf8" : "var(--brand-accent, #f59e0b)",
                          "--deck-interval": `${Math.max(2000, config.panoramic_motion.interval_ms || 6500)}ms`,
                        } as React.CSSProperties
                      }
                    />
                  )}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <span dir="ltr" className="px-2 font-mono text-xs font-semibold text-slate-200 tabular-nums">
              {String(activeIndex + 1).padStart(2, "0")} / {String(totalSlides).padStart(2, "0")}
            </span>
            <button
              type="button"
              onClick={() => stepSlide(-1)}
              aria-label={isAr ? "الشريحة السابقة" : "Previous slide"}
              className="flex h-8 w-8 items-center justify-center rounded-full border border-white/15 bg-white/10 text-xs font-bold text-white hover:bg-white/20"
            >
              {isAr ? "›" : "‹"}
            </button>
            <button
              type="button"
              onClick={() => setUserPaused((p) => !p)}
              aria-pressed={!isPlaying}
              aria-label={isPlaying ? (isAr ? "إيقاف" : "Pause") : isAr ? "تشغيل" : "Play"}
              className="flex h-8 w-8 items-center justify-center rounded-full border border-white/15 bg-white/10 text-xs font-bold text-white hover:bg-white/20"
            >
              {isPlaying ? "❚❚" : "▶"}
            </button>
            <button
              type="button"
              onClick={() => stepSlide(1)}
              aria-label={isAr ? "الشريحة التالية" : "Next slide"}
              className="flex h-8 w-8 items-center justify-center rounded-full border border-white/15 bg-white/10 text-xs font-bold text-white hover:bg-white/20"
            >
              {isAr ? "‹" : "›"}
            </button>
            {!compact && (
              <button
                type="button"
                onClick={() => {
                  if (typeof document === "undefined" || !containerRef.current) return;
                  if (document.fullscreenElement) {
                    void document.exitFullscreen?.();
                  } else {
                    void containerRef.current.requestFullscreen?.();
                  }
                }}
                aria-label={isFullscreen ? "Exit fullscreen" : "Fullscreen presentation"}
                className="flex h-8 w-8 items-center justify-center rounded-full border border-white/15 bg-white/10 text-xs font-bold text-white hover:bg-white/20"
              >
                {isFullscreen ? "⤡" : "⤢"}
              </button>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
