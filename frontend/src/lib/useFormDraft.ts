"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

export { DraftStatusBar, DraftStatusPill } from "@/components/shared/DraftStatusBar";
export type { DraftStatusBarProps } from "@/components/shared/DraftStatusBar";

export const DRAFT_STORAGE_PREFIX = "eduerp_draft:";
const DRAFT_USER_ID_KEY = "eduerp_draft_uid";
const DRAFT_TENANT_SLUG_KEY = "eduerp_draft_tenant";
const DRAFT_SCOPE_EVENT = "eduerp:draft-scope-changed";

/**
 * Default sensitive key matcher: NEVER persist passwords, secrets, tokens,
 * API keys, PINs, OTPs, CVVs, or recovery codes into Web Storage.
 */
export const SENSITIVE_DRAFT_KEY_REGEX =
  /password|passwd|secret|token|api_key|apikey|pin|recovery|cvv|cvc|otp|credential/i;

export interface UsePersistedFormDraftOptions<T> {
  /** Additional explicit field names to never persist. */
  excludeKeys?: Array<keyof T | string>;
  /** Web Storage backend (`local` survives refreshes/tab closures; `session` is tab-scoped). */
  storage?: "local" | "session";
  /** Disable persistence while editing an existing database record. */
  enabled?: boolean;
  /** Optional explicit tenant slug override. */
  tenantSlug?: string;
  /** Optional explicit user ID override. */
  userId?: string;
  /** Debounce interval in milliseconds (default 250ms). */
  debounceMs?: number;
}

export interface UsePersistedFormDraftResult<T> {
  values: T;
  setValues: React.Dispatch<React.SetStateAction<T>>;
  patchValues: (patch: Partial<T>) => void;
  hasRestoredDraft: boolean;
  isDirty: boolean;
  lastSavedAt: number | null;
  clearDraft: (resetTo?: T) => void;
  hydrateDraft: (fallback?: T) => void;
  storageKey: string;
}

interface StoredDraftEnvelope {
  v: 1;
  updatedAt: number;
  data: Record<string, unknown>;
}

function getStorageBackend(kind: "local" | "session"): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return kind === "session" ? window.sessionStorage : window.localStorage;
  } catch {
    return null;
  }
}

export function resolveDraftTenantSlug(explicit?: string): string {
  if (explicit && explicit.trim()) {
    return explicit.trim().toLowerCase().replace(/[^a-z0-9_-]/g, "");
  }
  if (typeof window === "undefined") return "platform";
  try {
    const cached = window.sessionStorage.getItem(DRAFT_TENANT_SLUG_KEY);
    if (cached && cached.trim()) return cached.trim().toLowerCase();
  } catch {
    // ignore storage access errors
  }
  const host = (window.location.hostname || "").toLowerCase();
  const base = (process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online")
    .trim()
    .toLowerCase()
    .replace(/^\.+/, "");
  if (!host || host === base || host === `www.${base}` || host === "localhost" || host === "127.0.0.1") {
    return "platform";
  }
  if (host.endsWith(`.${base}`)) {
    const sub = host.slice(0, -(base.length + 1));
    if (sub) return sub.replace(/[^a-z0-9_-]/g, "");
  }
  return host.replace(/[^a-z0-9._-]/g, "_");
}

export function resolveDraftUserId(explicit?: string): string {
  if (explicit && explicit.trim()) {
    return explicit.trim().replace(/[^a-zA-Z0-9_.@-]/g, "");
  }
  if (typeof window === "undefined") return "anon";
  try {
    const uid = window.sessionStorage.getItem(DRAFT_USER_ID_KEY);
    if (uid && uid.trim()) return uid.trim();
  } catch {
    // ignore
  }
  return "anon";
}

export function setDraftSessionUserId(userId: string | null | undefined): void {
  if (typeof window === "undefined") return;
  try {
    const clean = (userId || "").trim().replace(/[^a-zA-Z0-9_.@-]/g, "");
    const prev = window.sessionStorage.getItem(DRAFT_USER_ID_KEY) || "";
    if (!clean) {
      window.sessionStorage.removeItem(DRAFT_USER_ID_KEY);
    } else {
      window.sessionStorage.setItem(DRAFT_USER_ID_KEY, clean);
    }
    if (prev !== clean) {
      window.dispatchEvent(new Event(DRAFT_SCOPE_EVENT));
    }
  } catch {
    // ignore
  }
}

export function setDraftTenantSlug(slug: string | null | undefined): void {
  if (typeof window === "undefined") return;
  try {
    const clean = (slug || "").trim().toLowerCase().replace(/[^a-z0-9_-]/g, "");
    const prev = window.sessionStorage.getItem(DRAFT_TENANT_SLUG_KEY) || "";
    if (clean) {
      window.sessionStorage.setItem(DRAFT_TENANT_SLUG_KEY, clean);
    }
    if (prev !== clean) {
      window.dispatchEvent(new Event(DRAFT_SCOPE_EVENT));
    }
  } catch {
    // ignore
  }
}

export function buildDraftStorageKey(
  formKey: string,
  options?: { tenantSlug?: string; userId?: string },
): string {
  const tenant = resolveDraftTenantSlug(options?.tenantSlug);
  const uid = resolveDraftUserId(options?.userId);
  const cleanFormKey = formKey.trim().replace(/[^a-zA-Z0-9_.:-]/g, "_");
  return `${DRAFT_STORAGE_PREFIX}${tenant}:${uid}:${cleanFormKey}`;
}

export function stripSensitiveDraftData<T>(
  input: T,
  excludeSet: ReadonlySet<string>,
): Record<string, unknown> {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    return {};
  }
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(input as Record<string, unknown>)) {
    if (excludeSet.has(k) || SENSITIVE_DRAFT_KEY_REGEX.test(k)) {
      continue;
    }
    if (v instanceof File || v instanceof Blob) {
      continue;
    }
    if (v && typeof v === "object" && !Array.isArray(v)) {
      out[k] = stripSensitiveDraftData(v, excludeSet);
    } else {
      out[k] = v;
    }
  }
  return out;
}

function stableEqual(a: unknown, b: unknown): boolean {
  try {
    return JSON.stringify(a) === JSON.stringify(b);
  } catch {
    return a === b;
  }
}

function readEnvelope(storage: Storage | null, key: string): StoredDraftEnvelope | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredDraftEnvelope>;
    if (!parsed || typeof parsed !== "object" || !parsed.data || typeof parsed.data !== "object") {
      return null;
    }
    return {
      v: 1,
      updatedAt: typeof parsed.updatedAt === "number" ? parsed.updatedAt : Date.now(),
      data: parsed.data as Record<string, unknown>,
    };
  } catch {
    return null;
  }
}

/**
 * Purges ALL `eduerp_draft:*` keys across both `localStorage` and `sessionStorage`
 * plus the cached user scope ID. Invoked automatically on logout for shared-computer hygiene.
 */
export function clearAllFormDrafts(): void {
  if (typeof window === "undefined") return;
  for (const store of [window.localStorage, window.sessionStorage]) {
    try {
      const toRemove: string[] = [];
      for (let i = 0; i < store.length; i += 1) {
        const k = store.key(i);
        if (k && k.startsWith(DRAFT_STORAGE_PREFIX)) {
          toRemove.push(k);
        }
      }
      for (const k of toRemove) {
        store.removeItem(k);
      }
    } catch {
      // ignore storage quota/security errors
    }
  }
  try {
    window.sessionStorage.removeItem(DRAFT_USER_ID_KEY);
  } catch {
    // ignore
  }
}

export function usePersistedFormDraft<T extends Record<string, unknown>>(
  formKey: string,
  initialValues: T,
  options?: UsePersistedFormDraftOptions<T>,
): UsePersistedFormDraftResult<T> {
  const storageKind = options?.storage ?? "local";
  const enabled = options?.enabled ?? true;
  const debounceMs = options?.debounceMs ?? 250;

  const excludeKeySignature = (options?.excludeKeys || []).map(String).sort().join("|");
  const excludeSet = useMemo(
    () => new Set<string>(excludeKeySignature ? excludeKeySignature.split("|") : []),
    [excludeKeySignature],
  );

  const initialRef = useRef<T>(initialValues);
  const [scopeVersion, setScopeVersion] = useState(0);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onScope = () => setScopeVersion((v) => v + 1);
    window.addEventListener(DRAFT_SCOPE_EVENT, onScope);
    return () => window.removeEventListener(DRAFT_SCOPE_EVENT, onScope);
  }, []);

  const storageKey = useMemo(
    () =>
      buildDraftStorageKey(formKey, {
        tenantSlug: options?.tenantSlug,
        userId: options?.userId,
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [formKey, options?.tenantSlug, options?.userId, scopeVersion],
  );

  const [values, setValues] = useState<T>(initialValues);
  const [hasRestoredDraft, setHasRestoredDraft] = useState(false);
  const [lastSavedAt, setLastSavedAt] = useState<number | null>(null);
  const hydratedKeyRef = useRef<string | null>(null);
  const timerRef = useRef<number | null>(null);

  const sanitizedInitial = useMemo(
    () => stripSensitiveDraftData(initialRef.current, excludeSet),
    [excludeSet],
  );

  const sanitizedCurrent = useMemo(
    () => stripSensitiveDraftData(values, excludeSet),
    [values, excludeSet],
  );

  const isDirty = useMemo(
    () => enabled && !stableEqual(sanitizedCurrent, sanitizedInitial),
    [enabled, sanitizedCurrent, sanitizedInitial],
  );

  const hydrateDraft = useCallback(
    (fallback?: T) => {
      const base = fallback ?? initialRef.current;
      const store = getStorageBackend(storageKind);
      const env = readEnvelope(store, storageKey);
      hydratedKeyRef.current = storageKey;
      if (env) {
        const safeData = stripSensitiveDraftData(env.data, excludeSet);
        const merged = { ...base, ...safeData } as T;
        setValues(merged);
        setHasRestoredDraft(true);
        setLastSavedAt(env.updatedAt);
      } else {
        setValues(base);
        setHasRestoredDraft(false);
        setLastSavedAt(null);
      }
    },
    [storageKind, storageKey, excludeSet],
  );

  // Hydrate cleanly on mount, scope change, or re-enabling
  useEffect(() => {
    if (!enabled) return;
    if (hydratedKeyRef.current === storageKey) return;
    const isInitialHydration = hydratedKeyRef.current === null;
    const store = getStorageBackend(storageKind);
    const env = readEnvelope(store, storageKey);
    hydratedKeyRef.current = storageKey;
    if (env) {
      const safeData = stripSensitiveDraftData(env.data, excludeSet);
      setValues({ ...initialRef.current, ...safeData } as T);
      setHasRestoredDraft(true);
      setLastSavedAt(env.updatedAt);
    } else if (isInitialHydration) {
      setHasRestoredDraft(false);
      setLastSavedAt(null);
    }
  }, [enabled, storageKind, storageKey, excludeSet]);

  // Debounced write to Web Storage whenever non-sensitive values change
  useEffect(() => {
    if (!enabled) return;
    if (hydratedKeyRef.current !== storageKey) return;
    const store = getStorageBackend(storageKind);
    if (!store) return;

    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }

    timerRef.current = window.setTimeout(() => {
      try {
        if (!stableEqual(sanitizedCurrent, sanitizedInitial)) {
          const now = Date.now();
          const envelope: StoredDraftEnvelope = {
            v: 1,
            updatedAt: now,
            data: sanitizedCurrent,
          };
          store.setItem(storageKey, JSON.stringify(envelope));
          setLastSavedAt(now);
        } else {
          store.removeItem(storageKey);
          setLastSavedAt(null);
        }
      } catch {
        // Ignore QuotaExceededError or private-mode restrictions
      }
    }, debounceMs);

    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [enabled, storageKind, storageKey, sanitizedCurrent, sanitizedInitial, debounceMs]);

  const patchValues = useCallback((patch: Partial<T>) => {
    setValues((prev) => ({ ...prev, ...patch }));
  }, []);

  const clearDraft = useCallback(
    (resetTo?: T) => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      const store = getStorageBackend(storageKind);
      try {
        store?.removeItem(storageKey);
      } catch {
        // ignore
      }
      setHasRestoredDraft(false);
      setLastSavedAt(null);
      setValues(resetTo ?? initialRef.current);
    },
    [storageKind, storageKey],
  );

  return {
    values,
    setValues,
    patchValues,
    hasRestoredDraft,
    isDirty,
    lastSavedAt,
    clearDraft,
    hydrateDraft,
    storageKey,
  };
}
