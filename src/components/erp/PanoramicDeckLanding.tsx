import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type TouchEvent,
} from 'react';
import {
  ArrowLeft,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Maximize2,
  Minimize2,
  Pause,
  Play,
} from 'lucide-react';
import type { PortalLocale, PortalRoute } from '../../utils/frontendPortalsLogic';
import {
  evaluateAutoplayState,
  resolveDirectionalTransition,
  resolveEffectiveTransition,
  shouldEagerLoadSlideMedia,
  validateSafeCtaHref,
  wrapSlideIndex,
  type LandingMotionConfig,
} from '../../utils/phaseE91LandingMotionLogic';
import { resolvePreviewLandingMediaUrl } from './landingMediaAssets';

export interface PanoramicDeckLandingProps {
  config: LandingMotionConfig;
  locale: PortalLocale;
  scope: 'platform' | 'tenant';
  secondaryCta?: {
    labelEn: string;
    labelAr: string;
    href: PortalRoute;
  };
  localMediaPreviews?: Record<string, string>;
  onNavigate?: (route: PortalRoute) => void;
  /** Compact mode for Admin Slide & Motion Studio live mini preview */
  compact?: boolean;
  /** Optional controlled slide index (useful for Studio live preview sync) */
  controlledIndex?: number;
  onActiveSlideChange?: (index: number) => void;
}

const KNOWN_ROUTES: ReadonlySet<string> = new Set([
  '/',
  '/apply',
  '/login',
  '/dashboard',
  '/portal',
  '/super-admin',
]);

export function PanoramicDeckLanding({
  config,
  locale,
  scope,
  secondaryCta,
  localMediaPreviews,
  onNavigate,
  compact = false,
  controlledIndex,
  onActiveSlideChange,
}: PanoramicDeckLandingProps) {
  const isAr = locale === 'ar';
  const slides = config.slides;
  const totalSlides = slides.length;

  const [internalIndex, setInternalIndex] = useState(0);
  const [previousIndex, setPreviousIndex] = useState<number | null>(null);
  const [stepDirection, setStepDirection] = useState<1 | -1>(1);
  const [userPaused, setUserPaused] = useState(false);
  const [tabHidden, setTabHidden] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [failedMediaIds, setFailedMediaIds] = useState<Record<string, boolean>>({});
  const [parallaxOffset, setParallaxOffset] = useState({ x: 0, y: 0 });
  const [transitionEpoch, setTransitionEpoch] = useState(0);

  const deckContainerRef = useRef<HTMLElement | null>(null);
  const touchStartXRef = useRef<number | null>(null);

  const activeIndex = useMemo(() => {
    const raw = controlledIndex !== undefined ? controlledIndex : internalIndex;
    if (totalSlides <= 0) return 0;
    return Math.max(0, Math.min(raw, totalSlides - 1));
  }, [controlledIndex, internalIndex, totalSlides]);

  // Respect prefers-reduced-motion media query live
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    setReducedMotion(mq.matches);
    const handler = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
    mq.addEventListener?.('change', handler);
    return () => mq.removeEventListener?.('change', handler);
  }, []);

  // Pause autoplay whenever browser tab is hidden
  useEffect(() => {
    if (typeof document === 'undefined') return;
    const onVisibilityChange = () => {
      setTabHidden(document.visibilityState === 'hidden');
    };
    onVisibilityChange();
    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => document.removeEventListener('visibilitychange', onVisibilityChange);
  }, []);

  // Track Fullscreen API state
  useEffect(() => {
    if (typeof document === 'undefined') return;
    const onFsChange = () => {
      setIsFullscreen(Boolean(document.fullscreenElement));
    };
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  const goToSlide = useCallback(
    (nextIdx: number, direction: 1 | -1) => {
      if (totalSlides <= 0) return;
      const wrapped = wrapSlideIndex(nextIdx, 0, totalSlides);
      setPreviousIndex(activeIndex);
      setStepDirection(direction);
      setTransitionEpoch((e) => e + 1);
      setInternalIndex(wrapped);
      onActiveSlideChange?.(wrapped);
    },
    [activeIndex, totalSlides, onActiveSlideChange],
  );

  const stepSlide = useCallback(
    (delta: 1 | -1) => {
      if (totalSlides <= 1) return;
      const next = wrapSlideIndex(activeIndex, delta, totalSlides);
      setPreviousIndex(activeIndex);
      setStepDirection(delta);
      setTransitionEpoch((e) => e + 1);
      setInternalIndex(next);
      onActiveSlideChange?.(next);
    },
    [activeIndex, totalSlides, onActiveSlideChange],
  );

  const autoplayState = useMemo(
    () =>
      evaluateAutoplayState({
        configAutoPlay: config.panoramic_motion.auto_play,
        userPaused,
        tabHidden,
        reducedMotion,
        slideCount: totalSlides,
      }),
    [config.panoramic_motion.auto_play, userPaused, tabHidden, reducedMotion, totalSlides],
  );

  // Autoplay interval timer
  useEffect(() => {
    if (!autoplayState.isPlaying) return;
    const intervalMs = Math.max(2000, Math.min(30000, config.panoramic_motion.interval_ms || 6500));
    const timer = window.setInterval(() => {
      stepSlide(1);
    }, intervalMs);
    return () => window.clearInterval(timer);
  }, [autoplayState.isPlaying, config.panoramic_motion.interval_ms, stepSlide]);

  // Keyboard navigation (ArrowLeft, ArrowRight, Space) when not in compact preview and no input focused
  useEffect(() => {
    if (compact || typeof window === 'undefined') return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.key === 'ArrowRight') {
        e.preventDefault();
        stepSlide(isAr ? -1 : 1);
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        stepSlide(isAr ? 1 : -1);
      } else if (e.key === ' ' && e.target === document.body) {
        e.preventDefault();
        setUserPaused((p) => !p);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [compact, isAr, stepSlide]);

  // Subtle GPU-only pointer/scroll parallax when PARALLAX_DEPTH is active
  const parallaxActive =
    !reducedMotion &&
    config.panoramic_motion.enabled &&
    config.panoramic_motion.mode === 'PARALLAX_DEPTH';

  function handlePointerMove(e: React.PointerEvent<HTMLElement>) {
    if (!parallaxActive || !deckContainerRef.current) return;
    const rect = deckContainerRef.current.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const nx = (e.clientX - rect.left) / rect.width - 0.5;
    const ny = (e.clientY - rect.top) / rect.height - 0.5;
    setParallaxOffset({
      x: Math.max(-18, Math.min(18, -nx * 28)),
      y: Math.max(-12, Math.min(12, -ny * 18)),
    });
  }

  function handleTouchStart(e: TouchEvent<HTMLElement>) {
    touchStartXRef.current = e.touches[0]?.clientX ?? null;
  }

  function handleTouchEnd(e: TouchEvent<HTMLElement>) {
    const startX = touchStartXRef.current;
    touchStartXRef.current = null;
    if (startX === null) return;
    const endX = e.changedTouches[0]?.clientX ?? startX;
    const dx = endX - startX;
    if (Math.abs(dx) < 42) return;
    const swipeNext = isAr ? dx > 0 : dx < 0;
    stepSlide(swipeNext ? 1 : -1);
  }

  function handleToggleFullscreen() {
    if (typeof document === 'undefined' || !deckContainerRef.current) return;
    if (document.fullscreenElement) {
      void document.exitFullscreen?.();
    } else {
      void deckContainerRef.current.requestFullscreen?.();
    }
  }

  function handleCtaClick(href: string | null) {
    const check = validateSafeCtaHref(href);
    if (!check.valid || !check.normalized) return;
    if (KNOWN_ROUTES.has(check.normalized) && onNavigate) {
      onNavigate(check.normalized as PortalRoute);
      return;
    }
    if (check.normalized.startsWith('#')) {
      const target = document.getElementById(check.normalized.slice(1));
      target?.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth' });
      return;
    }
    if (typeof window !== 'undefined' && (check.normalized.startsWith('http://') || check.normalized.startsWith('https://'))) {
      window.location.assign(check.normalized);
    }
  }

  if (totalSlides === 0) {
    return null;
  }

  const activeSlide = slides[activeIndex];
  const effectiveTransition = resolveEffectiveTransition(activeSlide, config, reducedMotion);
  const vector = resolveDirectionalTransition(effectiveTransition, stepDirection, isAr);

  const motionClass =
    !reducedMotion && config.panoramic_motion.enabled
      ? config.panoramic_motion.mode === 'KEN_BURNS'
        ? 'erp-pano-ken-burns'
        : config.panoramic_motion.mode === 'HORIZONTAL_PAN'
          ? 'erp-pano-horizontal-pan'
          : ''
      : '';

  const heightClass = compact
    ? 'min-h-[340px] rounded-2xl'
    : config.presentation_mode === 'POWERPOINT_DECK'
      ? 'min-h-[calc(100vh-4rem)]'
      : config.presentation_mode === 'PANORAMIC_SHOWCASE'
        ? 'min-h-[600px] lg:min-h-[680px]'
        : 'min-h-[560px] lg:min-h-[640px]';

  const CtaArrow = isAr ? ArrowLeft : ArrowRight;
  const PrevIcon = isAr ? ChevronRight : ChevronLeft;
  const NextIcon = isAr ? ChevronLeft : ChevronRight;

  return (
    <section
      ref={deckContainerRef}
      data-testid={compact ? 'panoramic-deck-mini-preview' : 'panoramic-deck-hero'}
      data-scope={scope}
      data-presentation-mode={config.presentation_mode}
      data-transition={effectiveTransition}
      data-active-slide={activeSlide.id}
      aria-roledescription="carousel"
      aria-label={isAr ? 'العرض التقديمي البانورامي' : 'Panoramic presentation deck'}
      onPointerMove={handlePointerMove}
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
      className={`relative w-full overflow-hidden bg-slate-950 text-white select-none ${heightClass} ${
        isFullscreen ? 'min-h-screen flex flex-col justify-between' : 'flex flex-col justify-between'
      }`}
    >
      {/* Hidden preloader for adjacent slides (lazy-loads off-screen slides cleanly) */}
      <div className="sr-only" aria-hidden="true">
        {slides.map((s, idx) => {
          if (idx === activeIndex || !shouldEagerLoadSlideMedia(idx, activeIndex, totalSlides)) {
            return null;
          }
          const resolved = resolvePreviewLandingMediaUrl(s.media_url, localMediaPreviews);
          if (!resolved || s.media_type === 'VIDEO_LOOP') return null;
          return <img key={s.id} src={resolved} alt="" loading="lazy" referrerPolicy="no-referrer" />;
        })}
      </div>

      {/* Previous Slide Underlay (prevents black frame between slide transitions) */}
      {previousIndex !== null && previousIndex !== activeIndex && slides[previousIndex] && (() => {
        const prevSlide = slides[previousIndex];
        const prevMedia = resolvePreviewLandingMediaUrl(prevSlide.media_url, localMediaPreviews);
        if (!prevMedia || failedMediaIds[prevSlide.id] || prevSlide.media_type === 'VIDEO_LOOP') {
          return null;
        }
        return (
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
            <img
              src={prevMedia}
              alt=""
              referrerPolicy="no-referrer"
              style={{ objectPosition: prevSlide.focal_point || '50% 50%' }}
              className="h-full w-full object-cover"
            />
          </div>
        );
      })()}

      {/* Active Slide Panoramic Media Layer (GPU-composited transitions) */}
      <div
        key={`${activeSlide.id}-${transitionEpoch}`}
        className={`absolute inset-0 overflow-hidden ${
          transitionEpoch > 0 ? `erp-deck-transition-${effectiveTransition}` : ''
        }`}
        style={
          {
            '--deck-enter-x': vector.enterTranslateX,
            '--deck-cube-rot': vector.cubeEnterRotateY,
            '--deck-clip-from': vector.curtainClipFrom,
          } as CSSProperties
        }
      >
        {(() => {
          const resolvedMedia = resolvePreviewLandingMediaUrl(
            activeSlide.media_url,
            localMediaPreviews,
          );
          const hasFailed = failedMediaIds[activeSlide.id];
          const mediaStyle: CSSProperties = {
            objectPosition: activeSlide.focal_point || '50% 50%',
            ['--pano-speed' as string]: `${Math.max(4, config.panoramic_motion.speed_seconds || 18)}s`,
            ...(parallaxActive
              ? {
                  transform: `scale(1.1) translate3d(${parallaxOffset.x}px, ${parallaxOffset.y}px, 0)`,
                  transition: 'transform 180ms ease-out',
                }
              : {}),
          };

          if (resolvedMedia && !hasFailed && activeSlide.media_type === 'VIDEO_LOOP') {
            return (
              <video
                src={resolvedMedia}
                autoPlay={!reducedMotion}
                muted
                loop
                playsInline
                onError={() =>
                  setFailedMediaIds((prev) => ({ ...prev, [activeSlide.id]: true }))
                }
                style={mediaStyle}
                className={`h-full w-full object-cover ${motionClass}`}
              />
            );
          }

          if (resolvedMedia && !hasFailed) {
            return (
              <img
                src={resolvedMedia}
                alt={isAr ? activeSlide.title_ar : activeSlide.title_en}
                referrerPolicy="no-referrer"
                loading={shouldEagerLoadSlideMedia(activeIndex, activeIndex, totalSlides) ? 'eager' : 'lazy'}
                onError={() =>
                  setFailedMediaIds((prev) => ({ ...prev, [activeSlide.id]: true }))
                }
                style={mediaStyle}
                className={`h-full w-full object-cover ${motionClass}`}
              />
            );
          }

          return (
            <div
              className={`h-full w-full ${motionClass}`}
              style={{
                background:
                  scope === 'platform'
                    ? 'radial-gradient(circle at 20% 20%, rgba(99, 102, 241, 0.55), transparent 55%), radial-gradient(circle at 80% 78%, rgba(249, 115, 22, 0.35), transparent 55%), linear-gradient(135deg, #070b14 0%, #111c36 55%, #0b1324 100%)'
                    : 'linear-gradient(135deg, var(--brand-primary, #1e3a8a) 0%, #0f172a 60%, var(--brand-secondary, #0d9488) 100%)',
              }}
            />
          );
        })()}

        {/* Measured Contrast Scrim for WCAG AA 4.5:1 Text Legibility across every frame */}
        <div
          aria-hidden="true"
          className="absolute inset-0"
          style={{
            background: `linear-gradient(180deg, rgba(7, 11, 20, ${Math.min(0.82, (activeSlide.overlay_opacity ?? 0.52) * 0.72)}) 0%, rgba(7, 11, 20, ${Math.min(0.88, (activeSlide.overlay_opacity ?? 0.52) + 0.14)}) 62%, rgba(7, 11, 20, ${Math.min(0.92, (activeSlide.overlay_opacity ?? 0.52) + 0.28)}) 100%)`,
          }}
        />
      </div>

      {/* Foreground Frosted-Glass Headline Card */}
      <div
        className={`relative z-10 mx-auto flex w-full max-w-7xl flex-1 items-center ${
          compact ? 'px-5 py-6' : 'px-4 pt-12 pb-8 sm:px-6 lg:px-8 lg:pt-16'
        }`}
      >
        <div
          key={`content-${activeSlide.id}-${transitionEpoch}`}
          className={`${transitionEpoch > 0 ? 'erp-deck-text-enter ' : ''}w-full rounded-2xl border border-white/15 backdrop-blur-xl ${
            compact ? 'max-w-xl p-5' : 'max-w-3xl p-6 sm:p-9'
          }`}
          style={{
            backgroundColor: 'rgba(9, 13, 22, 0.56)',
            boxShadow:
              'inset 0 1px 0 0 rgba(255, 255, 255, 0.16), 0 24px 60px -20px rgba(2, 6, 23, 0.75)',
          }}
        >
          {(isAr ? activeSlide.badge_ar : activeSlide.badge_en) && (
            <p className="text-xs font-semibold tracking-wide text-amber-300">
              {isAr ? activeSlide.badge_ar : activeSlide.badge_en}
            </p>
          )}

          <h1
            className={`mt-2.5 font-display font-extrabold leading-[1.14] tracking-tight text-white [text-wrap:balance] ${
              compact ? 'text-xl sm:text-2xl' : 'text-3xl sm:text-5xl'
            }`}
          >
            {isAr ? activeSlide.title_ar : activeSlide.title_en}
          </h1>

          {(isAr ? activeSlide.subtitle_ar : activeSlide.subtitle_en) && (
            <p
              className={`mt-3.5 max-w-2xl leading-relaxed text-slate-200 ${
                compact ? 'text-xs sm:text-sm line-clamp-2' : 'text-sm sm:text-lg'
              }`}
            >
              {isAr ? activeSlide.subtitle_ar : activeSlide.subtitle_en}
            </p>
          )}

          {!compact && (
            <div className="mt-6 flex flex-wrap items-center gap-3">
              {(isAr ? activeSlide.cta_label_ar : activeSlide.cta_label_en) &&
                activeSlide.cta_href && (
                  <button
                    type="button"
                    onClick={() => handleCtaClick(activeSlide.cta_href)}
                    className="inline-flex items-center gap-2 rounded-full px-6 py-3 text-sm font-semibold text-white shadow-lg transition-all duration-200 hover:opacity-95 whitespace-nowrap"
                    style={{
                      backgroundColor:
                        scope === 'platform'
                          ? 'var(--theme-cta-primary, #6366f1)'
                          : 'var(--brand-primary, #1e3a8a)',
                    }}
                  >
                    <span>{isAr ? activeSlide.cta_label_ar : activeSlide.cta_label_en}</span>
                    <CtaArrow className="h-4 w-4" aria-hidden="true" />
                  </button>
                )}

              {secondaryCta && (
                <button
                  type="button"
                  onClick={() => handleCtaClick(secondaryCta.href)}
                  className="inline-flex items-center gap-2 rounded-full border border-white/25 bg-white/10 px-6 py-3 text-sm font-semibold text-white backdrop-blur-md transition-all duration-200 hover:bg-white/20 whitespace-nowrap"
                >
                  <span>{isAr ? secondaryCta.labelAr : secondaryCta.labelEn}</span>
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Frosted-Glass PowerPoint Presentation Bottom Dock */}
      <div
        className={`relative z-10 mx-auto w-full max-w-7xl ${
          compact ? 'px-5 pb-4' : 'px-4 pb-6 sm:px-6 lg:px-8'
        }`}
      >
        <div
          className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/15 px-4 py-2.5 backdrop-blur-xl"
          style={{
            backgroundColor: 'rgba(9, 13, 22, 0.62)',
            boxShadow: 'inset 0 1px 0 0 rgba(255, 255, 255, 0.14)',
          }}
        >
          {/* Slide Progress Pills with Animated Countdown Timer Bar */}
          <div
            role="tablist"
            aria-label={isAr ? 'شرائح العرض' : 'Presentation slides'}
            className="flex flex-1 items-center gap-2 min-w-[140px]"
          >
            {slides.map((slide, idx) => {
              const isCurrent = idx === activeIndex;
              const slideTitle = isAr ? slide.title_ar : slide.title_en;
              return (
                <button
                  key={slide.id}
                  type="button"
                  role="tab"
                  aria-selected={isCurrent}
                  aria-label={
                    isAr
                      ? `الشريحة ${idx + 1}: ${slideTitle}`
                      : `Slide ${idx + 1}: ${slideTitle}`
                  }
                  onClick={() => goToSlide(idx, idx >= activeIndex ? 1 : -1)}
                  className={`relative h-2 overflow-hidden rounded-full transition-all duration-200 ${
                    isCurrent ? 'flex-[2.2] bg-white/25' : 'flex-1 bg-white/15 hover:bg-white/30'
                  }`}
                >
                  {isCurrent && (
                    <span
                      key={`bar-${activeSlide.id}-${transitionEpoch}-${autoplayState.isPlaying ? 'play' : 'pause'}`}
                      className={
                        autoplayState.isPlaying
                          ? 'erp-deck-progress-bar absolute inset-0 rounded-full'
                          : 'absolute inset-0 rounded-full'
                      }
                      style={
                        {
                          backgroundColor:
                            scope === 'platform'
                              ? '#818cf8'
                              : 'var(--brand-accent, #f59e0b)',
                          ['--deck-interval' as string]: `${Math.max(2000, config.panoramic_motion.interval_ms || 6500)}ms`,
                        } as CSSProperties
                      }
                    />
                  )}
                </button>
              );
            })}
          </div>

          {/* PowerPoint Controls: Counter, Prev/Next, Play/Pause, Fullscreen */}
          <div className="flex items-center gap-1.5 shrink-0">
            <span dir="ltr" className="px-2 text-xs font-mono font-semibold text-slate-200 tabular-nums whitespace-nowrap">
              {String(activeIndex + 1).padStart(2, '0')} / {String(totalSlides).padStart(2, '0')}
            </span>

            <button
              type="button"
              onClick={() => stepSlide(-1)}
              aria-label={isAr ? 'الشريحة السابقة' : 'Previous slide'}
              className="flex h-8 w-8 items-center justify-center rounded-full border border-white/15 bg-white/10 text-white transition-colors hover:bg-white/20"
            >
              <PrevIcon className="h-4 w-4" aria-hidden="true" />
            </button>

            <button
              type="button"
              onClick={() => setUserPaused((p) => !p)}
              aria-pressed={!autoplayState.isPlaying}
              aria-label={
                autoplayState.isPlaying
                  ? isAr
                    ? 'إيقاف التشغيل التلقائي'
                    : 'Pause autoplay'
                  : isAr
                    ? 'تشغيل العرض التلقائي'
                    : 'Play slideshow'
              }
              className="flex h-8 w-8 items-center justify-center rounded-full border border-white/15 bg-white/10 text-white transition-colors hover:bg-white/20"
            >
              {autoplayState.isPlaying ? (
                <Pause className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
              )}
            </button>

            <button
              type="button"
              onClick={() => stepSlide(1)}
              aria-label={isAr ? 'الشريحة التالية' : 'Next slide'}
              className="flex h-8 w-8 items-center justify-center rounded-full border border-white/15 bg-white/10 text-white transition-colors hover:bg-white/20"
            >
              <NextIcon className="h-4 w-4" aria-hidden="true" />
            </button>

            {!compact && (
              <button
                type="button"
                onClick={handleToggleFullscreen}
                aria-label={
                  isFullscreen
                    ? isAr
                      ? 'إنهاء وضع العرض الكامل'
                      : 'Exit fullscreen presentation'
                    : isAr
                      ? 'وضع العرض التقديمي بملء الشاشة'
                      : 'Enter fullscreen presentation mode'
                }
                className="flex h-8 w-8 items-center justify-center rounded-full border border-white/15 bg-white/10 text-white transition-colors hover:bg-white/20"
              >
                {isFullscreen ? (
                  <Minimize2 className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />
                )}
              </button>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
