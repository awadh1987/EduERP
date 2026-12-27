import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  type ReactNode,
} from 'react';
import { GraduationCap, ShieldCheck } from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  INITIAL_PROCESSING_OVERLAY_STATE,
  reduceProcessingOverlayState,
} from '../../utils/phaseE73ThemeAndPrimitivesLogic';
import { useThemeEngine } from './ThemeEngineContext';

interface ProcessingOverlayContextValue {
  isProcessing: boolean;
  startProcessing: (opts?: { messageEn?: string; messageAr?: string }) => () => void;
  runWithOverlay: <T>(
    task: () => Promise<T> | T,
    opts?: { messageEn?: string; messageAr?: string; minDisplayMs?: number },
  ) => Promise<T>;
  flashTransitionOverlay: (opts?: { messageEn?: string; messageAr?: string; durationMs?: number }) => void;
}

const ProcessingOverlayContext = createContext<ProcessingOverlayContextValue | null>(null);

const SEGMENTS_12 = Array.from({ length: 12 }, (_, idx) => idx);

export function BrandedProcessingOverlayProvider({
  locale,
  children,
}: {
  locale: PortalLocale;
  children: ReactNode;
}) {
  const [state, dispatch] = useReducer(
    reduceProcessingOverlayState,
    INITIAL_PROCESSING_OVERLAY_STATE,
  );
  const { resolvedHostBranding, isDark } = useThemeEngine();
  const isAr = locale === 'ar';

  // Escape key & safety timeout non-blocking dismissal
  useEffect(() => {
    if (!state.visible) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        dispatch({ type: 'DISMISS_ESCAPE' });
      }
    }
    const timeoutId = window.setTimeout(() => {
      dispatch({ type: 'TIMEOUT_FALLBACK' });
    }, 12000);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.clearTimeout(timeoutId);
    };
  }, [state.visible]);

  const startProcessing = useCallback((opts?: { messageEn?: string; messageAr?: string }) => {
    dispatch({
      type: 'START',
      messageEn: opts?.messageEn,
      messageAr: opts?.messageAr,
      nowMs: Date.now(),
    });
    let closed = false;
    return () => {
      if (!closed) {
        closed = true;
        dispatch({ type: 'END' });
      }
    };
  }, []);

  const runWithOverlay = useCallback(
    async <T,>(
      task: () => Promise<T> | T,
      opts?: { messageEn?: string; messageAr?: string; minDisplayMs?: number },
    ): Promise<T> => {
      const stop = startProcessing(opts);
      const started = Date.now();
      const minMs = opts?.minDisplayMs ?? 320;
      try {
        const result = await task();
        const elapsed = Date.now() - started;
        if (elapsed < minMs) {
          await new Promise((resolve) => window.setTimeout(resolve, minMs - elapsed));
        }
        return result;
      } finally {
        stop();
      }
    },
    [startProcessing],
  );

  const flashTransitionOverlay = useCallback(
    (opts?: { messageEn?: string; messageAr?: string; durationMs?: number }) => {
      const stop = startProcessing(opts);
      window.setTimeout(stop, opts?.durationMs ?? 240);
    },
    [startProcessing],
  );

  const value = useMemo<ProcessingOverlayContextValue>(
    () => ({
      isProcessing: state.visible,
      startProcessing,
      runWithOverlay,
      flashTransitionOverlay,
    }),
    [state.visible, startProcessing, runWithOverlay, flashTransitionOverlay],
  );

  const hasCustomLogoImage =
    resolvedHostBranding.logoUrl.startsWith('blob:') ||
    resolvedHostBranding.logoUrl.startsWith('data:');

  return (
    <ProcessingOverlayContext.Provider value={value}>
      {children}

      {state.visible && (
        <div
          role="status"
          aria-live="polite"
          data-testid="branded-processing-overlay"
          className="fixed inset-0 z-[90] flex items-center justify-center bg-slate-950/45 backdrop-blur-xs p-4"
        >
          <div
            className="flex w-full max-w-xs flex-col items-center gap-4 rounded-2xl border px-7 py-6 text-center transition-all duration-200"
            style={{
              backgroundColor: 'var(--glass-bg-elevated, var(--theme-glass-bg))',
              borderColor: 'var(--glass-border-hover, var(--theme-glass-border))',
              backdropFilter: 'blur(20px) saturate(180%)',
              WebkitBackdropFilter: 'blur(20px) saturate(180%)',
              boxShadow: 'var(--glass-specular), var(--glass-glow), 0 24px 48px -16px rgba(2, 6, 23, 0.45)',
            }}
          >
            {/* 12-Segment Radial Cycle Spinner + Context-Isolated Brand Mark */}
            <div className="relative flex h-20 w-20 items-center justify-center">
              <svg
                viewBox="0 0 80 80"
                className="h-20 w-20"
                aria-hidden="true"
              >
                {SEGMENTS_12.map((i) => {
                  const angle = i * 30;
                  const useAccent = i % 3 === 0;
                  return (
                    <rect
                      key={i}
                      x="37.5"
                      y="4"
                      width="5"
                      height="13"
                      rx="2.5"
                      className="erp-cycle-segment"
                      style={{
                        fill: useAccent
                          ? 'var(--theme-cta-accent, var(--brand-accent, #F97316))'
                          : 'var(--theme-cta-primary, var(--brand-primary, #6366F1))',
                        transformOrigin: '40px 40px',
                        transform: `rotate(${angle}deg)`,
                        animationDelay: `${-(1.08 - i * 0.09).toFixed(2)}s`,
                      }}
                    />
                  );
                })}
              </svg>

              <div
                className="absolute flex h-10 w-10 items-center justify-center overflow-hidden rounded-xl text-white shadow-sm"
                style={{
                  backgroundColor:
                    resolvedHostBranding.scope === 'PLATFORM'
                      ? isDark
                        ? '#6366F1'
                        : '#0F172A'
                      : 'var(--brand-primary, #1E3A8A)',
                }}
              >
                {hasCustomLogoImage ? (
                  <img
                    src={resolvedHostBranding.logoUrl}
                    alt={isAr ? resolvedHostBranding.titleAr : resolvedHostBranding.titleEn}
                    referrerPolicy="no-referrer"
                    className="h-full w-full object-contain p-1"
                  />
                ) : resolvedHostBranding.scope === 'PLATFORM' ? (
                  <ShieldCheck className="h-5 w-5" aria-hidden="true" />
                ) : (
                  <GraduationCap className="h-5 w-5" aria-hidden="true" />
                )}
              </div>
            </div>

            <div className="space-y-1">
              <div className="text-sm font-bold text-slate-900 dark:text-slate-100">
                {isAr ? state.messageAr : state.messageEn}
              </div>
              <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                {isAr ? resolvedHostBranding.titleAr : resolvedHostBranding.titleEn}
              </div>
            </div>

            <button
              type="button"
              onClick={() => dispatch({ type: 'DISMISS_ESCAPE' })}
              className="text-[11px] font-medium text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200 underline-offset-2 hover:underline"
            >
              {isAr ? 'متابعة بالخلفية (ESC)' : 'Dismiss to background (ESC)'}
            </button>
          </div>
        </div>
      )}
    </ProcessingOverlayContext.Provider>
  );
}

export function useProcessingOverlay(): ProcessingOverlayContextValue {
  const ctx = useContext(ProcessingOverlayContext);
  if (!ctx) {
    throw new Error('useProcessingOverlay must be used inside BrandedProcessingOverlayProvider.');
  }
  return ctx;
}
