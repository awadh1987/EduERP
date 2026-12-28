"use client";

export const OFFLINE_LEASE_MAX_DAYS = 14;
export const OFFLINE_LEASE_MAX_MS = OFFLINE_LEASE_MAX_DAYS * 24 * 60 * 60 * 1000;
const OFFLINE_LEASE_KEY_PREFIX = "eduerp_offline_lease_v1:";
export const OFFLINE_LEASE_EVENT = "eduerp:offline-lease-changed";

export type OfflineLeaseHaltReason =
  | "NONE"
  | "UNAUTHORIZED_401"
  | "PAYMENT_REQUIRED_402"
  | "LEASE_EXPIRED"
  | "UNAUTHENTICATED";

export interface OfflineClientLease {
  tenant_slug: string;
  authenticatedAt: string;
  expiresAt: string;
  haltedReason: OfflineLeaseHaltReason;
  haltedMessage: string | null;
}

export interface OfflineLeaseEvaluation {
  allowed: boolean;
  reason: OfflineLeaseHaltReason;
  message_ar: string | null;
  message_en: string | null;
  remainingMs: number;
  remainingDays: number;
  lease: OfflineClientLease | null;
}

export function resolveOfflineTenantSlug(raw?: string | null): string {
  const cleaned = (raw || "").trim().toLowerCase();
  if (cleaned) return cleaned;
  if (typeof window !== "undefined") {
    const host = window.location.hostname.toLowerCase();
    const parts = host.split(".");
    if (parts.length >= 3 && parts[0] !== "www") {
      return parts[0];
    }
  }
  return "platform";
}

function leaseKey(slug: string): string {
  return `${OFFLINE_LEASE_KEY_PREFIX}${slug}`;
}

function dispatchLeaseChanged(slug: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(OFFLINE_LEASE_EVENT, {
      detail: { tenant_slug: slug },
    }),
  );
}

export function readOfflineLease(tenantSlug?: string | null): OfflineClientLease | null {
  if (typeof window === "undefined") return null;
  const slug = resolveOfflineTenantSlug(tenantSlug);
  try {
    const raw = window.localStorage.getItem(leaseKey(slug));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<OfflineClientLease>;
    if (!parsed || typeof parsed.expiresAt !== "string") return null;
    return {
      tenant_slug: slug,
      authenticatedAt: parsed.authenticatedAt || new Date().toISOString(),
      expiresAt: parsed.expiresAt,
      haltedReason: (parsed.haltedReason as OfflineLeaseHaltReason) || "NONE",
      haltedMessage: parsed.haltedMessage ?? null,
    };
  } catch {
    return null;
  }
}

/**
 * Grants or refreshes a 14-day authenticated offline lease after a successful online
 * authenticated response with an active subscription.
 */
export function recordAuthenticatedOfflineLease(tenantSlug?: string | null): OfflineClientLease | null {
  if (typeof window === "undefined") return null;
  const slug = resolveOfflineTenantSlug(tenantSlug);
  const nowMs = Date.now();
  const lease: OfflineClientLease = {
    tenant_slug: slug,
    authenticatedAt: new Date(nowMs).toISOString(),
    expiresAt: new Date(nowMs + OFFLINE_LEASE_MAX_MS).toISOString(),
    haltedReason: "NONE",
    haltedMessage: null,
  };
  try {
    window.localStorage.setItem(leaseKey(slug), JSON.stringify(lease));
    dispatchLeaseChanged(slug);
  } catch {
    // ignore storage quota errors
  }
  return lease;
}

/**
 * Halts offline queuing immediately upon HTTP 401 (Unauthorized) or HTTP 402 (Payment Required)
 * until the user re-authenticates with an active subscription.
 */
export function haltOfflineLease(
  tenantSlug: string | null | undefined,
  reason: "UNAUTHORIZED_401" | "PAYMENT_REQUIRED_402",
  message?: string | null,
): void {
  if (typeof window === "undefined") return;
  const slug = resolveOfflineTenantSlug(tenantSlug);
  const existing = readOfflineLease(slug);
  const nowIso = new Date().toISOString();
  const halted: OfflineClientLease = {
    tenant_slug: slug,
    authenticatedAt: existing?.authenticatedAt || nowIso,
    expiresAt: existing?.expiresAt || nowIso,
    haltedReason: reason,
    haltedMessage: message || null,
  };
  try {
    window.localStorage.setItem(leaseKey(slug), JSON.stringify(halted));
    dispatchLeaseChanged(slug);
  } catch {
    // ignore storage errors
  }
}

export function clearOfflineLease(tenantSlug?: string | null): void {
  if (typeof window === "undefined") return;
  const slug = resolveOfflineTenantSlug(tenantSlug);
  try {
    window.localStorage.removeItem(leaseKey(slug));
    dispatchLeaseChanged(slug);
  } catch {
    // ignore storage errors
  }
}

export function evaluateOfflineLease(tenantSlug?: string | null): OfflineLeaseEvaluation {
  const slug = resolveOfflineTenantSlug(tenantSlug);
  const lease = readOfflineLease(slug);
  if (!lease) {
    return {
      allowed: false,
      reason: "UNAUTHENTICATED",
      message_ar:
        "تم إيقاف الحفظ دون اتصال: يرجى تسجيل الدخول عبر الإنترنت أولاً لتفعيل رخصة العمل المحلي (14 يوماً).",
      message_en:
        "Offline queuing requires an authenticated online session to activate your 14-day offline lease.",
      remainingMs: 0,
      remainingDays: 0,
      lease: null,
    };
  }

  if (lease.haltedReason === "UNAUTHORIZED_401") {
    return {
      allowed: false,
      reason: "UNAUTHORIZED_401",
      message_ar:
        "تم إيقاف طابور عدم الاتصال (401): انتهت جلسة الدخول. يرجى إعادة تسجيل الدخول بحساب مفعّل.",
      message_en:
        "Offline queuing halted (HTTP 401): Session expired. Please re-authenticate online.",
      remainingMs: 0,
      remainingDays: 0,
      lease,
    };
  }

  if (lease.haltedReason === "PAYMENT_REQUIRED_402") {
    return {
      allowed: false,
      reason: "PAYMENT_REQUIRED_402",
      message_ar:
        "تم إيقاف طابور عدم الاتصال (402): يتطلب اشتراك منشأة سارٍ ومدفوع. يرجى تجديد الاشتراك وإعادة تسجيل الدخول.",
      message_en:
        "Offline queuing halted (HTTP 402): Active paid subscription required. Renew in /billing and re-authenticate.",
      remainingMs: 0,
      remainingDays: 0,
      lease,
    };
  }

  const nowMs = Date.now();
  const authMs = Date.parse(lease.authenticatedAt);
  const rawExpMs = Date.parse(lease.expiresAt);
  // Strictly cap offline lease at 14 days even if localStorage was tampered with
  const maxCappedExpMs = Number.isFinite(authMs)
    ? Math.min(rawExpMs, authMs + OFFLINE_LEASE_MAX_MS)
    : rawExpMs;

  if (!Number.isFinite(maxCappedExpMs) || nowMs >= maxCappedExpMs) {
    return {
      allowed: false,
      reason: "LEASE_EXPIRED",
      message_ar:
        "انتهت رخصة العمل دون اتصال (14 يوماً). يرجى الاتصال بالإنترنت وإعادة تسجيل الدخول لتجديد الرخصة.",
      message_en:
        "Your 14-day offline lease has expired. Connect online and re-authenticate with an active subscription.",
      remainingMs: 0,
      remainingDays: 0,
      lease: { ...lease, haltedReason: "LEASE_EXPIRED" },
    };
  }

  const remainingMs = Math.max(0, maxCappedExpMs - nowMs);
  return {
    allowed: true,
    reason: "NONE",
    message_ar: null,
    message_en: null,
    remainingMs,
    remainingDays: Math.ceil(remainingMs / (24 * 60 * 60 * 1000)),
    lease,
  };
}
