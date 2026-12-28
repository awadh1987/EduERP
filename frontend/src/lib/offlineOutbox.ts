"use client";

import { clientApiFetch } from "@/lib/api";
import {
  clearOfflineLease,
  evaluateOfflineLease,
  haltOfflineLease,
  OFFLINE_LEASE_EVENT,
  OFFLINE_LEASE_MAX_DAYS,
  recordAuthenticatedOfflineLease,
  type OfflineLeaseEvaluation,
} from "@/lib/offlineLease";

export {
  clearOfflineLease,
  evaluateOfflineLease,
  haltOfflineLease,
  OFFLINE_LEASE_EVENT,
  OFFLINE_LEASE_MAX_DAYS,
  recordAuthenticatedOfflineLease,
  type OfflineLeaseEvaluation,
};

export const OFFLINE_OUTBOX_DB_NAME = "eduerp_offline_outbox";
export const OFFLINE_OUTBOX_STORE = "mutations";
const OFFLINE_OUTBOX_DB_VERSION = 1;
export const OFFLINE_OUTBOX_EVENT = "eduerp:offline-outbox-changed";

export type OfflineMutationCategory = "attendance" | "pos_receipt" | "sync_push" | "mutation";
export type OfflineMutationStatus = "PENDING" | "SYNCING" | "FAILED";

export interface OfflineOutboxItem {
  id: string;
  idempotencyKey: string;
  tenant_slug: string;
  category: OfflineMutationCategory;
  label_ar: string;
  label_en: string;
  endpoint: string;
  method: "POST" | "PUT" | "PATCH" | "DELETE";
  body: string;
  locale: "ar" | "en";
  createdAt: string;
  attempts: number;
  status: OfflineMutationStatus;
  lastError: string | null;
}

export interface EnqueueOfflineMutationInput {
  tenant_slug: string;
  category?: OfflineMutationCategory;
  label_ar: string;
  label_en: string;
  endpoint: string;
  method: "POST" | "PUT" | "PATCH" | "DELETE";
  payload: unknown;
  locale?: "ar" | "en";
  idempotencyKey?: string;
}

/**
 * Generates an RFC 9562 UUIDv7 (48-bit Unix millisecond timestamp + 74 random bits)
 * guaranteeing chronological FIFO ordering and global idempotency across offline devices.
 */
export function generateUuidV7(): string {
  const bytes = new Uint8Array(16);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 16; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  const nowMs = BigInt(Date.now());
  bytes[0] = Number((nowMs >> BigInt(40)) & BigInt(0xff));
  bytes[1] = Number((nowMs >> BigInt(32)) & BigInt(0xff));
  bytes[2] = Number((nowMs >> BigInt(24)) & BigInt(0xff));
  bytes[3] = Number((nowMs >> BigInt(16)) & BigInt(0xff));
  bytes[4] = Number((nowMs >> BigInt(8)) & BigInt(0xff));
  bytes[5] = Number(nowMs & BigInt(0xff));
  // Version 7 (0111)
  bytes[6] = (bytes[6] & 0x0f) | 0x70;
  // Variant RFC 4122 (10xx)
  bytes[8] = (bytes[8] & 0x3f) | 0x80;

  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function normalizeTenantSlug(raw?: string | null): string {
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

function dispatchOutboxChanged(tenantSlug: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(OFFLINE_OUTBOX_EVENT, {
      detail: { tenant_slug: tenantSlug },
    }),
  );
}

function openOutboxDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (typeof window === "undefined" || typeof window.indexedDB === "undefined") {
      reject(new Error("IndexedDB is unavailable in this environment."));
      return;
    }
    const req = window.indexedDB.open(OFFLINE_OUTBOX_DB_NAME, OFFLINE_OUTBOX_DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(OFFLINE_OUTBOX_STORE)) {
        const store = db.createObjectStore(OFFLINE_OUTBOX_STORE, { keyPath: "id" });
        store.createIndex("by_tenant", "tenant_slug", { unique: false });
        store.createIndex("by_tenant_created", ["tenant_slug", "createdAt"], { unique: false });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error || new Error("Failed to open IndexedDB outbox."));
  });
}

export async function enqueueOfflineMutation(
  input: EnqueueOfflineMutationInput,
): Promise<OfflineOutboxItem> {
  const tenantSlug = normalizeTenantSlug(input.tenant_slug);
  const leaseEval = evaluateOfflineLease(tenantSlug);
  if (!leaseEval.allowed) {
    const errMsg =
      (input.locale === "en" ? leaseEval.message_en : leaseEval.message_ar) ||
      leaseEval.message_en ||
      "Offline queuing is halted until you re-authenticate with an active subscription.";
    throw new Error(errMsg);
  }

  const uuid = input.idempotencyKey || generateUuidV7();
  const item: OfflineOutboxItem = {
    id: uuid,
    idempotencyKey: uuid,
    tenant_slug: tenantSlug,
    category: input.category || "mutation",
    label_ar: input.label_ar,
    label_en: input.label_en,
    endpoint: input.endpoint,
    method: input.method,
    body: typeof input.payload === "string" ? input.payload : JSON.stringify(input.payload),
    locale: input.locale || "ar",
    createdAt: new Date().toISOString(),
    attempts: 0,
    status: "PENDING",
    lastError: null,
  };

  const db = await openOutboxDb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(OFFLINE_OUTBOX_STORE, "readwrite");
    tx.objectStore(OFFLINE_OUTBOX_STORE).put(item);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error || new Error("Failed to enqueue offline mutation."));
  });
  db.close();
  dispatchOutboxChanged(tenantSlug);
  return item;
}

export async function listOfflineMutations(tenantSlug?: string): Promise<OfflineOutboxItem[]> {
  const slug = normalizeTenantSlug(tenantSlug);
  try {
    const db = await openOutboxDb();
    const items = await new Promise<OfflineOutboxItem[]>((resolve, reject) => {
      const tx = db.transaction(OFFLINE_OUTBOX_STORE, "readonly");
      const store = tx.objectStore(OFFLINE_OUTBOX_STORE);
      const index = store.index("by_tenant");
      const req = index.getAll(IDBKeyRange.only(slug));
      req.onsuccess = () => resolve((req.result as OfflineOutboxItem[]) || []);
      req.onerror = () => reject(req.error || new Error("Failed to read offline outbox."));
    });
    db.close();
    return items.sort((a, b) => a.createdAt.localeCompare(b.createdAt));
  } catch {
    return [];
  }
}

export async function removeOfflineMutation(id: string, tenantSlug?: string): Promise<void> {
  const slug = normalizeTenantSlug(tenantSlug);
  const db = await openOutboxDb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(OFFLINE_OUTBOX_STORE, "readwrite");
    tx.objectStore(OFFLINE_OUTBOX_STORE).delete(id);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error || new Error("Failed to delete offline mutation."));
  });
  db.close();
  dispatchOutboxChanged(slug);
}

export async function clearOfflineMutations(tenantSlug?: string): Promise<void> {
  const slug = normalizeTenantSlug(tenantSlug);
  const items = await listOfflineMutations(slug);
  if (items.length === 0) return;
  const db = await openOutboxDb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(OFFLINE_OUTBOX_STORE, "readwrite");
    const store = tx.objectStore(OFFLINE_OUTBOX_STORE);
    for (const item of items) {
      store.delete(item.id);
    }
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error || new Error("Failed to clear offline outbox."));
  });
  db.close();
  dispatchOutboxChanged(slug);
}

async function updateOutboxItem(item: OfflineOutboxItem): Promise<void> {
  const db = await openOutboxDb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(OFFLINE_OUTBOX_STORE, "readwrite");
    tx.objectStore(OFFLINE_OUTBOX_STORE).put(item);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error || new Error("Failed to update offline mutation."));
  });
  db.close();
}

function isConnectivityError(err: unknown): boolean {
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    return true;
  }
  if (err instanceof TypeError) {
    return true;
  }
  if (err instanceof Error) {
    const msg = err.message.toLowerCase();
    return (
      msg.includes("failed to fetch") ||
      msg.includes("networkerror") ||
      msg.includes("load failed") ||
      msg.includes("request failed (502)") ||
      msg.includes("request failed (503)") ||
      msg.includes("request failed (504)")
    );
  }
  return false;
}

export interface ReplayOutboxResult {
  syncedCount: number;
  failedCount: number;
  remainingCount: number;
}

let activeReplayLock: Promise<ReplayOutboxResult> | null = null;

/**
 * Replays queued mutations for a tenant sequentially in FIFO order using
 * idempotent `X-Idempotency-Key` & `Idempotency-Key` headers.
 */
export async function replayOfflineOutbox(tenantSlug?: string): Promise<ReplayOutboxResult> {
  const slug = normalizeTenantSlug(tenantSlug);
  if (activeReplayLock) {
    return activeReplayLock;
  }

  const run = async (): Promise<ReplayOutboxResult> => {
    const items = await listOfflineMutations(slug);
    if (items.length === 0) {
      return { syncedCount: 0, failedCount: 0, remainingCount: 0 };
    }
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      return { syncedCount: 0, failedCount: 0, remainingCount: items.length };
    }

    let syncedCount = 0;
    let failedCount = 0;

    for (const item of items) {
      if (typeof navigator !== "undefined" && navigator.onLine === false) {
        break;
      }
      const nextAttempt: OfflineOutboxItem = {
        ...item,
        status: "SYNCING",
        attempts: item.attempts + 1,
        lastError: null,
      };
      await updateOutboxItem(nextAttempt);
      dispatchOutboxChanged(slug);

      try {
        const res = await fetch(item.endpoint, {
          method: item.method,
          credentials: "include",
          headers: {
            "Content-Type": "application/json",
            "Accept-Language": item.locale,
            "X-Requested-With": "school-erp-web",
            "X-Idempotency-Key": item.idempotencyKey,
            "Idempotency-Key": item.idempotencyKey,
          },
          body: item.body,
        });

        // 2xx or 409 idempotent replay duplicate -> remove from outbox and refresh 14-day lease
        if (res.ok || res.status === 409) {
          recordAuthenticatedOfflineLease(slug);
          await removeOfflineMutation(item.id, slug);
          syncedCount += 1;
          continue;
        }

        // 401 Unauthorized or 402 Payment Required -> halt offline queuing & replay immediately
        if (res.status === 401 || res.status === 402) {
          let errMsg =
            res.status === 401
              ? "Session expired (401). Re-authenticate online."
              : "Active paid subscription required (402). Renew in /billing.";
          try {
            const parsed = await res.json();
            if (typeof parsed?.detail === "string") {
              errMsg = parsed.detail;
            } else if (parsed?.detail && typeof parsed.detail === "object") {
              errMsg =
                (item.locale === "ar" ? parsed.detail.message_ar : parsed.detail.message_en) ||
                parsed.detail.message_en ||
                errMsg;
            }
          } catch {
            // ignore parse errors
          }
          haltOfflineLease(
            slug,
            res.status === 401 ? "UNAUTHORIZED_401" : "PAYMENT_REQUIRED_402",
            errMsg,
          );
          await updateOutboxItem({
            ...nextAttempt,
            status: "FAILED",
            lastError: errMsg,
          });
          failedCount += 1;
          dispatchOutboxChanged(slug);
          break;
        }

        // Transient gateway/service outage -> stop replay and retry on next reconnect
        if (res.status === 502 || res.status === 503 || res.status === 504) {
          await updateOutboxItem({
            ...nextAttempt,
            status: "PENDING",
            lastError: `Temporary server unavailable (${res.status})`,
          });
          dispatchOutboxChanged(slug);
          break;
        }

        let errMsg = `HTTP ${res.status}`;
        try {
          const parsed = await res.json();
          if (typeof parsed?.detail === "string") errMsg = parsed.detail;
        } catch {
          // ignore parse errors
        }
        await updateOutboxItem({
          ...nextAttempt,
          status: "FAILED",
          lastError: errMsg,
        });
        failedCount += 1;
        dispatchOutboxChanged(slug);
      } catch (err: unknown) {
        await updateOutboxItem({
          ...nextAttempt,
          status: isConnectivityError(err) ? "PENDING" : "FAILED",
          lastError: err instanceof Error ? err.message : "Network error",
        });
        dispatchOutboxChanged(slug);
        if (isConnectivityError(err)) {
          break;
        }
        failedCount += 1;
      }
    }

    const remaining = await listOfflineMutations(slug);
    return {
      syncedCount,
      failedCount,
      remainingCount: remaining.length,
    };
  };

  activeReplayLock = run().finally(() => {
    activeReplayLock = null;
  });
  return activeReplayLock;
}

export type OfflineAwareResult<T> =
  | { queued: false; data: T }
  | { queued: true; queueItem: OfflineOutboxItem };

/**
 * Executes an idempotent API mutation when online; automatically queues into IndexedDB
 * (`eduerp_offline_outbox`) if offline or when a network connectivity failure occurs.
 */
export async function executeOrQueueOfflineMutation<T>(opts: {
  tenantSlug?: string | null;
  category: OfflineMutationCategory;
  label_ar: string;
  label_en: string;
  endpoint: string;
  method: "POST" | "PUT" | "PATCH" | "DELETE";
  payload: unknown;
  locale?: "ar" | "en";
}): Promise<OfflineAwareResult<T>> {
  const idempotencyKey = generateUuidV7();
  const slug = normalizeTenantSlug(opts.tenantSlug);
  const body = JSON.stringify(opts.payload);

  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    const queueItem = await enqueueOfflineMutation({
      tenant_slug: slug,
      category: opts.category,
      label_ar: opts.label_ar,
      label_en: opts.label_en,
      endpoint: opts.endpoint,
      method: opts.method,
      payload: body,
      locale: opts.locale,
      idempotencyKey,
    });
    return { queued: true, queueItem };
  }

  try {
    const data = await clientApiFetch<T>(opts.endpoint, {
      method: opts.method,
      locale: opts.locale || "ar",
      headers: {
        "X-Idempotency-Key": idempotencyKey,
        "Idempotency-Key": idempotencyKey,
      },
      body,
    });
    return { queued: false, data };
  } catch (err: unknown) {
    if (isConnectivityError(err)) {
      const queueItem = await enqueueOfflineMutation({
        tenant_slug: slug,
        category: opts.category,
        label_ar: opts.label_ar,
        label_en: opts.label_en,
        endpoint: opts.endpoint,
        method: opts.method,
        payload: body,
        locale: opts.locale,
        idempotencyKey,
      });
      return { queued: true, queueItem };
    }
    throw err;
  }
}

/**
 * Convenience helper to enqueue a Campus Edge sync push batch (`/api/v1/sync/push`)
 * directly into the tenant's IndexedDB offline outbox.
 */
export async function enqueueSyncPushEvent(params: {
  tenantSlug?: string | null;
  edgeNodeId: string;
  events: Array<Record<string, unknown>>;
  lastPulledSeq?: number;
  locale?: "ar" | "en";
}): Promise<OfflineOutboxItem> {
  return enqueueOfflineMutation({
    tenant_slug: normalizeTenantSlug(params.tenantSlug),
    category: "sync_push",
    label_ar: `دفع مزامنة (${params.events.length} حدث)`,
    label_en: `Sync push (${params.events.length} events)`,
    endpoint: "/api/v1/sync/push",
    method: "POST",
    payload: {
      edge_node_id: params.edgeNodeId,
      last_pulled_seq: params.lastPulledSeq ?? 0,
      software_version: "pwa-2.8.0",
      events: params.events,
    },
    locale: params.locale || "ar",
  });
}
