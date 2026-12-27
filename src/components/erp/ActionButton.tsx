import { useCallback, useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import {
  createSingleFlightController,
  type SingleFlightContext,
} from '../../utils/phaseE73ThemeAndPrimitivesLogic';

export interface UseSingleFlightOptions {
  cooldownMs?: number;
  method?: 'POST' | 'PUT' | 'PATCH' | 'DELETE' | 'GET';
}

/**
 * Shared single-flight hook that immediately locks on first click, ignores
 * duplicate clicks while in-flight + during a 350ms post-settle cooldown, and
 * supplies a fresh UUIDv4 `Idempotency-Key` header for safe API mutations.
 */
export function useSingleFlightAction(options?: UseSingleFlightOptions) {
  const cooldownMs = options?.cooldownMs ?? 350;
  const method = options?.method ?? 'POST';
  const controllerRef = useRef(createSingleFlightController({ cooldownMs }));
  const timerRef = useRef<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [lastIdempotencyKey, setLastIdempotencyKey] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const execute = useCallback(
    async <T,>(action: (ctx: SingleFlightContext) => Promise<T> | T): Promise<T | undefined> => {
      if (controllerRef.current.isBusy()) {
        return undefined;
      }
      setBusy(true);
      try {
        const res = await controllerRef.current.run(action, { method });
        if (res.executed) {
          setLastIdempotencyKey(res.idempotencyKey);
          return res.value;
        }
        return undefined;
      } finally {
        if (timerRef.current !== null) {
          window.clearTimeout(timerRef.current);
        }
        timerRef.current = window.setTimeout(() => {
          setBusy(false);
        }, cooldownMs);
      }
    },
    [cooldownMs, method],
  );

  return {
    busy,
    lastIdempotencyKey,
    execute,
  };
}

export type ActionButtonVariant = 'primary' | 'accent' | 'secondary' | 'danger' | 'ghost';

export interface ActionButtonProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onClick'> {
  onAction?: (ctx: SingleFlightContext) => Promise<unknown> | unknown;
  variant?: ActionButtonVariant;
  method?: 'POST' | 'PUT' | 'PATCH' | 'DELETE' | 'GET';
  cooldownMs?: number;
  loadingLabel?: string;
  pill?: boolean;
  icon?: ReactNode;
}

export function ActionButton({
  onAction,
  variant = 'primary',
  method = 'POST',
  cooldownMs = 350,
  loadingLabel,
  pill = false,
  icon,
  disabled,
  className = '',
  children,
  type = 'button',
  style,
  ...rest
}: ActionButtonProps) {
  const { busy, execute } = useSingleFlightAction({ cooldownMs, method });

  async function handleClick() {
    if (!onAction || disabled || busy) return;
    await execute(onAction);
  }

  const radiusClass = pill ? 'rounded-full' : 'rounded-lg';

  const variantClasses: Record<ActionButtonVariant, string> = {
    primary:
      'text-white shadow-sm hover:brightness-110 focus-visible:ring-2 focus-visible:ring-indigo-500/50',
    accent:
      'text-white shadow-sm hover:brightness-110 focus-visible:ring-2 focus-visible:ring-amber-500/50',
    secondary:
      'border border-slate-300 bg-white text-slate-800 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-900/60 dark:text-slate-100 dark:hover:bg-slate-800/80',
    danger:
      'border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300',
    ghost:
      'text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800/70',
  };

  const inlineStyle =
    variant === 'primary'
      ? {
          backgroundColor: 'var(--theme-cta-primary, var(--brand-primary, #1E3A8A))',
          boxShadow: 'inset 0 1px 0 0 rgba(255, 255, 255, 0.24)',
          ...style,
        }
      : variant === 'accent'
        ? {
            backgroundColor: 'var(--theme-cta-accent, var(--brand-accent, #F97316))',
            boxShadow: 'inset 0 1px 0 0 rgba(255, 255, 255, 0.24)',
            ...style,
          }
        : style;

  const isLocked = Boolean(disabled || busy);

  return (
    <button
      type={type}
      disabled={isLocked}
      aria-busy={busy ? 'true' : undefined}
      onClick={onAction ? handleClick : undefined}
      style={inlineStyle}
      className={`inline-flex items-center justify-center gap-1.5 ${radiusClass} px-3.5 py-2 text-xs font-semibold transition-all duration-200 whitespace-nowrap shrink-0 focus:outline-none disabled:cursor-not-allowed disabled:opacity-65 ${variantClasses[variant]} ${className}`}
      {...rest}
    >
      {busy ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" aria-hidden="true" />
      ) : (
        icon
      )}
      <span>{busy && loadingLabel ? loadingLabel : children}</span>
    </button>
  );
}
