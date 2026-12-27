/**
 * Phase E6 — Offline Standalone Client Core Logic (Shared Flutter Android & Windows Desktop Spec).
 * Pure, deterministic TypeScript module verified via `node:test`:
 * - Dual-endpoint auto-switch (`https://{tenant_slug}.edu-ye.online/api/v1` / custom_domain <-> `http://edge.school.local/api/v1`)
 * - Encrypted SQLCipher/Drift vault configuration validation (AES-256, OS Keystore / Windows DPAPI)
 * - UUIDv4 `Idempotency-Key` & `event_id` queue serialization + `DUPLICATE_IGNORED` retry reconciliation
 * - `GREATEST()` attendance conflict resolution
 * - Clamped `stock_delta` inventory adjustments
 * - Collision-free `EDGE*-RCP-...` cashier desk receipts
 * - Library barcode loans, downloadable LMS packet verification, and pre-authorized Remote Exam offline windows
 */

export const DEFAULT_PRODUCTION_BASE_DOMAIN = 'edu-ye.online';
export const DEFAULT_PRODUCTION_VPS_IP = '199.247.0.53';
export const DEFAULT_EDGE_LAN_API_URL = 'http://edge.school.local/api/v1';
export const MAX_ABS_STOCK_DELTA = 10000;

export type OfflineSyncEntityTable =
  | 'payment_receipts'
  | 'student_attendance'
  | 'exam_results'
  | 'remote_exam_submissions'
  | 'transport_boarding_logs'
  | 'behavior_logs'
  | 'library_loans'
  | 'inventory_transactions';

export type OfflineEventStatus = 'PENDING' | 'SYNCED' | 'DUPLICATE_IGNORED' | 'FAILED';

export interface WhiteLabelClientFlavor {
  tenantSlug: string;
  schoolNameAr: string;
  schoolNameEn: string;
  baseDomain: string;
  customDomain?: string;
  edgeLanUrl: string;
  edgeNodeId: string;
  receiptPrefix: string;
  brandPrimary: string;
  brandSecondary: string;
  brandAccent: string;
  defaultLocale: 'ar' | 'en';
  hidePlatformBranding: boolean;
}

export interface LocalEncryptionConfig {
  engine: 'SQLCIPHER_AES256';
  cipherPageSize: number;
  kdfIterations: number;
  keyLengthBits: number;
  hmacAlgorithm: 'HMAC_SHA512';
  kdfAlgorithm: 'PBKDF2_HMAC_SHA512';
  keyStorageBackend: 'ANDROID_KEYSTORE' | 'WINDOWS_DPAPI';
  hardcodedFallbackAllowed: boolean;
}

export interface OfflineOutboxEvent {
  eventId: string;
  idempotencyKey: string;
  seqNo: number;
  entityTable: OfflineSyncEntityTable;
  entityId: string;
  operation: 'INSERT' | 'UPDATE';
  timestampIso: string;
  payload: Record<string, unknown>;
  status: OfflineEventStatus;
  retryCount: number;
  lastError?: string;
}

export interface SyncPushBatchResponse {
  accepted_event_ids: string[];
  duplicate_event_ids: string[];
  rejected_events: Array<{ event_id: string; reason: string }>;
  new_last_pulled_seq: number;
}

export interface EndpointSelectionResult {
  mode: 'CAMPUS_EDGE_LAN' | 'CLOUD_CUSTOM_DOMAIN' | 'CLOUD_SUBDOMAIN' | 'OFFLINE_ONLY';
  apiBaseUrl: string | null;
}

export const PILOT_WHITE_LABEL_FLAVORS: Record<string, WhiteLabelClientFlavor> = {
  future_academy_ye: {
    tenantSlug: 'future-academy-ye',
    schoolNameAr: 'أكاديمية المستقبل النموذجية',
    schoolNameEn: 'Future Model Academy',
    baseDomain: DEFAULT_PRODUCTION_BASE_DOMAIN,
    customDomain: '',
    edgeLanUrl: DEFAULT_EDGE_LAN_API_URL,
    edgeNodeId: 'EDGE1',
    receiptPrefix: 'EDGE1-RCP',
    brandPrimary: '#1E3A8A',
    brandSecondary: '#0F766E',
    brandAccent: '#D97706',
    defaultLocale: 'ar',
    hidePlatformBranding: true,
  },
  sanaa_public_01: {
    tenantSlug: 'sanaa-public-01',
    schoolNameAr: 'مدرسة صنعاء الثانوية الحكومية 01',
    schoolNameEn: 'Sanaa Public Secondary School 01',
    baseDomain: DEFAULT_PRODUCTION_BASE_DOMAIN,
    customDomain: '',
    edgeLanUrl: DEFAULT_EDGE_LAN_API_URL,
    edgeNodeId: 'EDGE-CAMPUS-1',
    receiptPrefix: 'EDGE1-RCP',
    brandPrimary: '#0F766E',
    brandSecondary: '#1E3A8A',
    brandAccent: '#B45309',
    defaultLocale: 'ar',
    hidePlatformBranding: true,
  },
};

export const UUID_V4_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function isValidUuidV4(value: string): boolean {
  return UUID_V4_PATTERN.test(value.trim());
}

/**
 * Resolves the active API endpoint automatically:
 * 1. Campus Edge LAN (`http://edge.school.local/api/v1`) when LAN edge is reachable
 * 2. School custom domain (`https://{custom_domain}/api/v1`) when configured & cloud reachable
 * 3. SaaS tenant subdomain (`https://{tenant_slug}.edu-ye.online/api/v1`) when cloud reachable
 * 4. Offline-only local SQLCipher outbox queue when neither is reachable
 */
export function selectActiveClientEndpoint(params: {
  flavor: WhiteLabelClientFlavor;
  edgeLanReachable: boolean;
  cloudReachable: boolean;
}): EndpointSelectionResult {
  const { flavor, edgeLanReachable, cloudReachable } = params;
  if (edgeLanReachable) {
    return {
      mode: 'CAMPUS_EDGE_LAN',
      apiBaseUrl: flavor.edgeLanUrl.replace(/\/+$/, ''),
    };
  }
  if (cloudReachable) {
    const cleanCustom = (flavor.customDomain ?? '')
      .trim()
      .replace(/^https?:\/\//i, '')
      .replace(/\/+$/, '');
    if (cleanCustom) {
      return {
        mode: 'CLOUD_CUSTOM_DOMAIN',
        apiBaseUrl: `https://${cleanCustom}/api/v1`,
      };
    }
    return {
      mode: 'CLOUD_SUBDOMAIN',
      apiBaseUrl: `https://${flavor.tenantSlug}.${flavor.baseDomain}/api/v1`,
    };
  }
  return { mode: 'OFFLINE_ONLY', apiBaseUrl: null };
}

/**
 * Validates SQLCipher local database encryption parameters for Android & Windows clients.
 */
export function validateLocalEncryptionConfig(
  config: LocalEncryptionConfig,
  hexKey: string,
): { valid: boolean; errors: string[] } {
  const errors: string[] = [];
  if (config.engine !== 'SQLCIPHER_AES256') {
    errors.push('Local store must use SQLCIPHER_AES256.');
  }
  if (config.cipherPageSize < 4096) {
    errors.push('cipherPageSize must be >= 4096 bytes.');
  }
  if (config.kdfIterations < 256000) {
    errors.push('kdfIterations must be >= 256000.');
  }
  if (config.keyLengthBits < 256) {
    errors.push('Encryption key must be at least 256 bits.');
  }
  if (config.hardcodedFallbackAllowed) {
    errors.push('Hardcoded fallback encryption keys are strictly prohibited.');
  }
  if (!/^[0-9a-fA-F]{64}$/.test(hexKey)) {
    errors.push('Hex encryption key must be exactly 64 hex characters (32 random bytes).');
  }
  return { valid: errors.length === 0, errors };
}

/**
 * Formats a collision-free offline cashier receipt number (`EDGE*-RCP-YYYYMMDD-NNNN`).
 */
export function formatEdgeCashierReceiptNo(params: {
  receiptPrefix: string;
  isoDate: string;
  sequenceNo: number;
}): string {
  const normalizedPrefix = params.receiptPrefix.trim().toUpperCase();
  if (!normalizedPrefix.startsWith('EDGE') || !normalizedPrefix.includes('-RCP')) {
    throw new Error('Cashier receipt prefix must match EDGE*-RCP pattern.');
  }
  if (!Number.isInteger(params.sequenceNo) || params.sequenceNo < 1) {
    throw new Error('Receipt sequence number must be a positive integer.');
  }
  const compactDate = params.isoDate.slice(0, 10).replace(/-/g, '');
  const seq = String(params.sequenceNo).padStart(4, '0');
  return `${normalizedPrefix}-${compactDate}-${seq}`;
}

/**
 * Clamps inventory `stock_delta` within safe bounds and prevents negative on-hand stock.
 */
export function applyClampedStockDelta(
  currentQty: number,
  rawDelta: number,
  maxAbs: number = MAX_ABS_STOCK_DELTA,
): { clampedDelta: number; nextQuantityOnHand: number } {
  const clampedDelta = Math.max(-maxAbs, Math.min(maxAbs, Math.trunc(rawDelta)));
  const nextQuantityOnHand = Math.max(0, currentQty + clampedDelta);
  return { clampedDelta, nextQuantityOnHand };
}

/**
 * Conflict-safe attendance merge matching PostgreSQL `GREATEST(marked_at, incoming_ts)`.
 */
export function resolveAttendanceGreatestConflict(params: {
  existingStatus: 'PRESENT' | 'ABSENT' | 'LATE' | 'EXCUSED';
  existingMarkedAtIso: string;
  incomingStatus: 'PRESENT' | 'ABSENT' | 'LATE' | 'EXCUSED';
  incomingMarkedAtIso: string;
}): {
  winningStatus: 'PRESENT' | 'ABSENT' | 'LATE' | 'EXCUSED';
  effectiveMarkedAtIso: string;
  strategy: 'LWW_CLOUD_NEWER' | 'LWW_EDGE_APPLIED';
} {
  const existingMs = Date.parse(params.existingMarkedAtIso);
  const incomingMs = Date.parse(params.incomingMarkedAtIso);
  if (existingMs > incomingMs) {
    return {
      winningStatus: params.existingStatus,
      effectiveMarkedAtIso: params.existingMarkedAtIso,
      strategy: 'LWW_CLOUD_NEWER',
    };
  }
  return {
    winningStatus: params.incomingStatus,
    effectiveMarkedAtIso: params.incomingMarkedAtIso,
    strategy: 'LWW_EDGE_APPLIED',
  };
}

/**
 * Serializes pending offline outbox events into a `POST /api/v1/sync/push` wire payload.
 */
export function serializeSyncPushBatch(params: {
  edgeNodeId: string;
  batchIdempotencyKey: string;
  lastPulledSeq: number;
  softwareVersion: string;
  events: OfflineOutboxEvent[];
}): { headers: Record<string, string>; bodyJson: string } {
  if (!isValidUuidV4(params.batchIdempotencyKey)) {
    throw new Error('Batch Idempotency-Key must be a valid UUIDv4.');
  }
  const pendingOnly = params.events.filter((ev) => ev.status === 'PENDING' || ev.status === 'FAILED');
  for (const ev of pendingOnly) {
    if (!isValidUuidV4(ev.eventId) || !isValidUuidV4(ev.idempotencyKey)) {
      throw new Error(`Outbox event ${ev.eventId} must carry UUIDv4 eventId and idempotencyKey.`);
    }
  }
  const body = {
    edge_node_id: params.edgeNodeId,
    last_pulled_seq: params.lastPulledSeq,
    software_version: params.softwareVersion,
    events: pendingOnly.map((ev) => ({
      event_id: ev.eventId,
      seq_no: ev.seqNo,
      entity_table: ev.entityTable,
      entity_id: ev.entityId,
      operation: ev.operation,
      timestamp: ev.timestampIso,
      payload: ev.payload,
    })),
  };
  return {
    headers: {
      'Content-Type': 'application/json',
      'X-Edge-Node-Id': params.edgeNodeId,
      'Idempotency-Key': params.batchIdempotencyKey,
    },
    bodyJson: JSON.stringify(body),
  };
}

/**
 * Reconciles a `POST /api/v1/sync/push` response against the local encrypted outbox.
 * Treats both `accepted_event_ids` and `duplicate_event_ids` (`DUPLICATE_IGNORED`)
 * as terminal success so network-drop retries never duplicate receipts or queue forever.
 */
export function reconcileOutboxWithSyncResponse(
  outbox: OfflineOutboxEvent[],
  response: SyncPushBatchResponse,
): OfflineOutboxEvent[] {
  const accepted = new Set(response.accepted_event_ids);
  const duplicates = new Set(response.duplicate_event_ids);
  const rejectedMap = new Map(response.rejected_events.map((r) => [r.event_id, r.reason]));

  return outbox.map((ev) => {
    if (accepted.has(ev.eventId)) {
      return { ...ev, status: 'SYNCED', lastError: undefined };
    }
    if (duplicates.has(ev.eventId)) {
      return { ...ev, status: 'DUPLICATE_IGNORED', lastError: undefined };
    }
    if (rejectedMap.has(ev.eventId)) {
      return {
        ...ev,
        status: 'FAILED',
        retryCount: ev.retryCount + 1,
        lastError: rejectedMap.get(ev.eventId),
      };
    }
    return ev;
  });
}

/**
 * Validates whether a queued offline Remote Exam submission falls within its pre-authorized window.
 */
export function validateOfflineRemoteExamWindow(params: {
  windowToken: string;
  windowStartsAtIso: string;
  windowEndsAtIso: string;
  submittedAtIso: string;
  graceMinutes?: number;
}): { allowed: boolean; reason?: string } {
  if (params.windowToken.trim().length < 12) {
    return { allowed: false, reason: 'Missing or invalid pre-authorized offline exam window token.' };
  }
  const startMs = Date.parse(params.windowStartsAtIso);
  const endMs = Date.parse(params.windowEndsAtIso) + (params.graceMinutes ?? 5) * 60 * 1000;
  const subMs = Date.parse(params.submittedAtIso);
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || Number.isNaN(subMs)) {
    return { allowed: false, reason: 'Invalid ISO-8601 window timestamps.' };
  }
  if (subMs < startMs || subMs > endMs) {
    return { allowed: false, reason: 'Submission timestamp outside pre-authorized offline window.' };
  }
  return { allowed: true };
}
