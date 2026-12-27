/**
 * Omnichannel Communications, Signed Webhooks, In-App Messaging & Multi-Type Media Pipeline Logic
 * -----------------------------------------------------------------------------------------------
 * Pure TypeScript domain module (zero DOM/Node-only imports) shared by the live preview workspaces
 * and covered by `src/utils/commsMediaLogic.test.ts`.
 */

export type ShareChannel = 'WHATSAPP' | 'TELEGRAM' | 'EMAIL' | 'SMS' | 'PUSH';
export type WebhookDeliveryStatus = 'PENDING' | 'RETRYING' | 'DELIVERED' | 'DEAD_LETTER';
export type MediaCategory = 'IMAGE' | 'PDF' | 'DOCUMENT' | 'AUDIO' | 'VIDEO' | 'ARCHIVE';

export interface MediaAttachmentRef {
  assetId?: string;
  filename: string;
  url: string;
  mimeType: string;
  sizeBytes: number;
  category?: MediaCategory;
}

export interface OfficeHoursConfig {
  enabled: boolean;
  startHour: number;
  endHour: number;
  /** JS/UTC weekday indices: 0=Sun..6=Sat (Yemen Sun-Thu => [0,1,2,3,4]) */
  days: number[];
  timezoneOffsetHours: number;
  allowUrgentOverride: boolean;
}

export interface OfficeHoursEvaluation {
  allowedNow: boolean;
  queuedForOfficeHours: boolean;
  releaseAtIso: string | null;
  noticeAr: string | null;
  noticeEn: string | null;
}

export interface WebhookSubscriptionItem {
  id: string;
  name: string;
  targetUrl: string;
  events: string[];
  isActive: boolean;
  maxRetries: number;
  signingSecretPreview: string;
}

export interface WebhookDeliveryItem {
  id: string;
  subscriptionId: string;
  subscriptionName: string;
  eventType: string;
  status: WebhookDeliveryStatus;
  attemptCount: number;
  httpStatus: number | null;
  signatureHeader: string;
  timestampHeader: string;
  errorMessage: string | null;
  createdAt: string;
}

export interface ChatMessageItem {
  id: string;
  senderNameAr: string;
  senderNameEn: string;
  senderRole: 'TEACHER' | 'SCHOOL_ADMIN' | 'PARENT' | 'STUDENT';
  body: string;
  attachments: MediaAttachmentRef[];
  isUrgent: boolean;
  queuedForOfficeHours: boolean;
  releaseAtIso: string | null;
  sentAtLabel: string;
  readByRecipient: boolean;
}

export interface ChatThreadItem {
  id: string;
  campusId: string;
  campusLabelAr: string;
  campusLabelEn: string;
  subjectAr: string;
  subjectEn: string;
  participantSummaryAr: string;
  participantSummaryEn: string;
  officeHours: OfficeHoursConfig;
  unreadCount: number;
  lastReadLabel: string;
  messages: ChatMessageItem[];
}

export interface MediaVaultAsset {
  id: string;
  folder: string;
  filename: string;
  publicUrl: string;
  mimeType: string;
  category: MediaCategory;
  sizeBytes: number;
  sha256: string;
  dedupHitCount: number;
  previewSummaryAr: string;
  previewSummaryEn: string;
  uploadedAt: string;
}

export const SAFE_MEDIA_EXTENSIONS: Record<string, { category: MediaCategory; mimeType: string }> = {
  '.png': { category: 'IMAGE', mimeType: 'image/png' },
  '.jpg': { category: 'IMAGE', mimeType: 'image/jpeg' },
  '.jpeg': { category: 'IMAGE', mimeType: 'image/jpeg' },
  '.webp': { category: 'IMAGE', mimeType: 'image/webp' },
  '.pdf': { category: 'PDF', mimeType: 'application/pdf' },
  '.docx': {
    category: 'DOCUMENT',
    mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  },
  '.xlsx': {
    category: 'DOCUMENT',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  },
  '.pptx': {
    category: 'DOCUMENT',
    mimeType: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  },
  '.txt': { category: 'DOCUMENT', mimeType: 'text/plain' },
  '.csv': { category: 'DOCUMENT', mimeType: 'text/csv' },
  '.mp3': { category: 'AUDIO', mimeType: 'audio/mpeg' },
  '.m4a': { category: 'AUDIO', mimeType: 'audio/mp4' },
  '.ogg': { category: 'AUDIO', mimeType: 'audio/ogg' },
  '.wav': { category: 'AUDIO', mimeType: 'audio/wav' },
  '.mp4': { category: 'VIDEO', mimeType: 'video/mp4' },
  '.webm': { category: 'VIDEO', mimeType: 'video/webm' },
  '.zip': { category: 'ARCHIVE', mimeType: 'application/zip' },
};

export const BLOCKED_SCRIPT_EXTENSIONS = new Set([
  '.php',
  '.phtml',
  '.py',
  '.sh',
  '.bash',
  '.js',
  '.mjs',
  '.cjs',
  '.ts',
  '.tsx',
  '.html',
  '.htm',
  '.svg',
  '.exe',
  '.bat',
  '.cmd',
  '.jsp',
  '.asp',
  '.aspx',
]);

export const CATEGORY_MAX_BYTES: Record<MediaCategory, number> = {
  IMAGE: 20 * 1024 * 1024,
  PDF: 50 * 1024 * 1024,
  DOCUMENT: 50 * 1024 * 1024,
  AUDIO: 80 * 1024 * 1024,
  VIDEO: 250 * 1024 * 1024,
  ARCHIVE: 250 * 1024 * 1024,
};

const STAFF_ROLES = new Set([
  'SUPER_ADMIN',
  'SCHOOL_ADMIN',
  'CAMPUS_PRINCIPAL',
  'TEACHER',
  'REGISTRAR',
  'ACCOUNTANT',
]);

// ------------------------------------------------------------------
// 1. Compact Pure-JS SHA-256 & HMAC-SHA256 (Browser + Node Parity)
// ------------------------------------------------------------------
const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function rotr(x: number, n: number): number {
  return (x >>> n) | (x << (32 - n));
}

function sha256Bytes(data: Uint8Array): Uint8Array {
  const bitLen = data.length * 8;
  const paddedLen = Math.ceil((data.length + 9) / 64) * 64;
  const padded = new Uint8Array(paddedLen);
  padded.set(data);
  padded[data.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000), false);
  view.setUint32(paddedLen - 4, bitLen >>> 0, false);

  let h0 = 0x6a09e667;
  let h1 = 0xbb67ae85;
  let h2 = 0x3c6ef372;
  let h3 = 0xa54ff53a;
  let h4 = 0x510e527f;
  let h5 = 0x9b05688c;
  let h6 = 0x1f83d9ab;
  let h7 = 0x5be0cd19;

  const w = new Uint32Array(64);
  for (let offset = 0; offset < paddedLen; offset += 64) {
    for (let i = 0; i < 16; i++) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }

    let a = h0;
    let b = h1;
    let c = h2;
    let d = h3;
    let e = h4;
    let f = h5;
    let g = h6;
    let h = h7;

    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;

      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }

    h0 = (h0 + a) >>> 0;
    h1 = (h1 + b) >>> 0;
    h2 = (h2 + c) >>> 0;
    h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0;
    h5 = (h5 + f) >>> 0;
    h6 = (h6 + g) >>> 0;
    h7 = (h7 + h) >>> 0;
  }

  const out = new Uint8Array(32);
  const outView = new DataView(out.buffer);
  [h0, h1, h2, h3, h4, h5, h6, h7].forEach((val, idx) => outView.setUint32(idx * 4, val, false));
  return out;
}

function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

export function sha256Hex(input: string): string {
  return bytesToHex(sha256Bytes(new TextEncoder().encode(input)));
}

export function hmacSha256Hex(secret: string, message: string): string {
  const enc = new TextEncoder();
  let keyBytes: Uint8Array = enc.encode(secret);
  if (keyBytes.length > 64) {
    keyBytes = sha256Bytes(keyBytes);
  }
  const blockKey = new Uint8Array(64);
  blockKey.set(keyBytes);

  const oPad = new Uint8Array(64);
  const iPad = new Uint8Array(64);
  for (let i = 0; i < 64; i++) {
    oPad[i] = blockKey[i] ^ 0x5c;
    iPad[i] = blockKey[i] ^ 0x36;
  }

  const msgBytes = enc.encode(message);
  const innerInput = new Uint8Array(64 + msgBytes.length);
  innerInput.set(iPad);
  innerInput.set(msgBytes, 64);
  const innerHash = sha256Bytes(innerInput);

  const outerInput = new Uint8Array(64 + 32);
  outerInput.set(oPad);
  outerInput.set(innerHash, 64);
  return bytesToHex(sha256Bytes(outerInput));
}

function constantTimeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

// ------------------------------------------------------------------
// 2. Signed Webhooks & SSRF Guard
// ------------------------------------------------------------------
export function validateWebhookUrl(rawUrl: string): { valid: boolean; reason?: string } {
  const trimmed = rawUrl.trim();
  if (!trimmed) return { valid: false, reason: 'Webhook URL is required.' };
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return { valid: false, reason: 'Invalid URL format.' };
  }
  if (parsed.protocol !== 'https:') {
    return { valid: false, reason: 'Webhook destination must use HTTPS.' };
  }
  if (parsed.username || parsed.password) {
    return { valid: false, reason: 'Embedded credentials are not permitted in webhook URLs.' };
  }
  const host = parsed.hostname.toLowerCase();
  if (
    host === 'localhost' ||
    host === '127.0.0.1' ||
    host === '::1' ||
    host === '169.254.169.254' ||
    host === 'metadata.google.internal' ||
    host.endsWith('.local') ||
    host.endsWith('.internal') ||
    host.startsWith('10.') ||
    host.startsWith('192.168.') ||
    /^172\.(1[6-9]|2\d|3[0-1])\./.test(host)
  ) {
    return { valid: false, reason: 'Private, loopback, or metadata hosts are blocked.' };
  }
  return { valid: true };
}

export function signWebhookPayload(secret: string, timestamp: number, rawBody: string): string {
  return `sha256=${hmacSha256Hex(secret, `${timestamp}.${rawBody}`)}`;
}

export function verifyWebhookSignature(
  secret: string,
  timestamp: number,
  rawBody: string,
  signatureHeader: string,
  nowTs: number,
  maxSkewSeconds = 300,
): boolean {
  if (!signatureHeader.startsWith('sha256=')) return false;
  if (Math.abs(nowTs - timestamp) > maxSkewSeconds) return false;
  const expected = signWebhookPayload(secret, timestamp, rawBody);
  return constantTimeEqual(expected, signatureHeader);
}

export function replayDeadLetterDelivery(
  deliveries: WebhookDeliveryItem[],
  deliveryId: string,
  secret: string,
  nowTs = Math.floor(Date.now() / 1000),
): WebhookDeliveryItem[] {
  return deliveries.map((d) => {
    if (d.id !== deliveryId || d.status !== 'DEAD_LETTER') return d;
    const rawBody = JSON.stringify({ eventType: d.eventType, deliveryId: d.id, replay: true });
    return {
      ...d,
      status: 'PENDING',
      attemptCount: 0,
      httpStatus: null,
      errorMessage: null,
      timestampHeader: String(nowTs),
      signatureHeader: signWebhookPayload(secret, nowTs, rawBody),
    };
  });
}

// ------------------------------------------------------------------
// 3. Chat Office-Hours Quiet Rules & Multi-Attachment Validation
// ------------------------------------------------------------------
export function evaluateOfficeHoursRule(
  cfg: OfficeHoursConfig,
  nowIso: string,
  senderRole: string,
  isUrgent = false,
): OfficeHoursEvaluation {
  if (STAFF_ROLES.has(senderRole.toUpperCase()) || !cfg.enabled) {
    return {
      allowedNow: true,
      queuedForOfficeHours: false,
      releaseAtIso: null,
      noticeAr: null,
      noticeEn: null,
    };
  }

  const baseMs = Date.parse(nowIso);
  const shifted = new Date(baseMs + cfg.timezoneOffsetHours * 3600 * 1000);
  const localDay = shifted.getUTCDay();
  const localHour = shifted.getUTCHours();
  const inWorkingDay = cfg.days.includes(localDay);
  const inWorkingHours = localHour >= cfg.startHour && localHour < cfg.endHour;

  if (inWorkingDay && inWorkingHours) {
    return {
      allowedNow: true,
      queuedForOfficeHours: false,
      releaseAtIso: null,
      noticeAr: null,
      noticeEn: null,
    };
  }

  if (isUrgent && cfg.allowUrgentOverride) {
    return {
      allowedNow: true,
      queuedForOfficeHours: false,
      releaseAtIso: null,
      noticeAr: 'تم إرسال الرسالة العاجلة فوراً بتجاوز ساعات الدوام المكتبي.',
      noticeEn: 'Urgent message delivered immediately via office-hours override.',
    };
  }

  // Compute next office-hour opening
  let nextReleaseMs = baseMs;
  for (let d = 0; d <= 7; d++) {
    const probeLocal = new Date(shifted.getTime() + d * 86400 * 1000);
    probeLocal.setUTCHours(cfg.startHour, 0, 0, 0);
    const probeUtcMs = probeLocal.getTime() - cfg.timezoneOffsetHours * 3600 * 1000;
    if (probeUtcMs > baseMs && cfg.days.includes(probeLocal.getUTCDay())) {
      nextReleaseMs = probeUtcMs;
      break;
    }
  }

  const startStr = `${String(cfg.startHour).padStart(2, '0')}:00`;
  const endStr = `${String(cfg.endHour).padStart(2, '0')}:00`;
  return {
    allowedNow: false,
    queuedForOfficeHours: true,
    releaseAtIso: new Date(nextReleaseMs).toISOString(),
    noticeAr: `تمت جدولة الرسالة لتصل للمعلم مع بداية الساعات المكتبية (${startStr}–${endStr}).`,
    noticeEn: `Queued for teacher office hours (${startStr}–${endStr}); will notify automatically at opening.`,
  };
}

export function validateAttachmentsForTenant(
  attachments: MediaAttachmentRef[],
  tenantSlug: string,
  maxCount = 5,
  maxTotalBytes = 25 * 1024 * 1024,
): { valid: boolean; error?: string; sanitized: MediaAttachmentRef[] } {
  if (attachments.length > maxCount) {
    return { valid: false, error: `Maximum ${maxCount} attachments allowed.`, sanitized: [] };
  }
  const prefix = `/media/${tenantSlug.trim().toLowerCase()}/`;
  let totalBytes = 0;
  const sanitized: MediaAttachmentRef[] = [];

  for (const att of attachments) {
    const lowerName = att.filename.trim().toLowerCase();
    const parts = lowerName.split('.');
    if (parts.length < 2) {
      return { valid: false, error: `Missing extension on ${att.filename}.`, sanitized: [] };
    }
    const ext = `.${parts[parts.length - 1]}`;
    if (BLOCKED_SCRIPT_EXTENSIONS.has(ext)) {
      return { valid: false, error: `Blocked script/executable extension: ${ext}`, sanitized: [] };
    }
    for (let i = 1; i < parts.length - 1; i++) {
      if (BLOCKED_SCRIPT_EXTENSIONS.has(`.${parts[i]}`)) {
        return { valid: false, error: `Blocked double extension: ${att.filename}`, sanitized: [] };
      }
    }
    const spec = SAFE_MEDIA_EXTENSIONS[ext];
    if (!spec) {
      return { valid: false, error: `Unsupported attachment type: ${ext}`, sanitized: [] };
    }
    if (att.url.includes('..') || att.url.includes('\\') || !att.url.startsWith(prefix)) {
      return { valid: false, error: `Attachment URL must stay inside ${prefix}`, sanitized: [] };
    }
    totalBytes += Math.max(0, att.sizeBytes);
    if (totalBytes > maxTotalBytes) {
      return {
        valid: false,
        error: `Attachments exceed ${Math.round(maxTotalBytes / (1024 * 1024))} MB limit.`,
        sanitized: [],
      };
    }
    sanitized.push({ ...att, category: spec.category, mimeType: spec.mimeType });
  }
  return { valid: true, sanitized };
}

// ------------------------------------------------------------------
// 4. Chunked Upload Planner, SHA-256 Dedup & Signed Download Tokens
// ------------------------------------------------------------------
export interface ChunkedUploadPlan {
  valid: boolean;
  error?: string;
  filename: string;
  category?: MediaCategory;
  mimeType?: string;
  totalChunks: number;
  chunkSizeBytes: number;
  targetPublicUrl: string;
}

export function planChunkedUpload(
  filename: string,
  totalSizeBytes: number,
  chunkSizeBytes: number,
  tenantSlug: string,
  folder = 'general',
): ChunkedUploadPlan {
  const lower = filename.trim().toLowerCase();
  const parts = lower.split('.');
  if (parts.length < 2) {
    return { valid: false, error: 'File must have a valid extension.', filename, totalChunks: 0, chunkSizeBytes: 0, targetPublicUrl: '' };
  }
  const ext = `.${parts[parts.length - 1]}`;
  if (BLOCKED_SCRIPT_EXTENSIONS.has(ext) || parts.slice(1, -1).some((p) => BLOCKED_SCRIPT_EXTENSIONS.has(`.${p}`))) {
    return { valid: false, error: `Blocked script/executable format (${ext}).`, filename, totalChunks: 0, chunkSizeBytes: 0, targetPublicUrl: '' };
  }
  const spec = SAFE_MEDIA_EXTENSIONS[ext];
  if (!spec) {
    return { valid: false, error: `Unsupported format (${ext}).`, filename, totalChunks: 0, chunkSizeBytes: 0, targetPublicUrl: '' };
  }
  if (totalSizeBytes <= 0 || totalSizeBytes > CATEGORY_MAX_BYTES[spec.category]) {
    return {
      valid: false,
      error: `Size must be under ${Math.round(CATEGORY_MAX_BYTES[spec.category] / (1024 * 1024))} MB for ${spec.category}.`,
      filename,
      totalChunks: 0,
      chunkSizeBytes: 0,
      targetPublicUrl: '',
    };
  }
  const safeFolder = folder.replace(/[^a-z0-9_-]/gi, '').toLowerCase() || 'general';
  const clampedChunk = Math.max(64 * 1024, Math.min(10 * 1024 * 1024, chunkSizeBytes));
  const totalChunks = Math.max(1, Math.ceil(totalSizeBytes / clampedChunk));
  return {
    valid: true,
    filename,
    category: spec.category,
    mimeType: spec.mimeType,
    totalChunks,
    chunkSizeBytes: clampedChunk,
    targetPublicUrl: `/media/${tenantSlug.toLowerCase()}/${safeFolder}/${filename.replace(/[^a-zA-Z0-9._-]/g, '_')}`,
  };
}

export function detectSha256Duplicate(
  existingAssets: MediaVaultAsset[],
  candidateSha256: string,
): MediaVaultAsset | null {
  const normalized = candidateSha256.trim().toLowerCase();
  return existingAssets.find((a) => a.sha256.toLowerCase() === normalized) ?? null;
}

export function buildSignedDownloadUrl(
  tenantSlug: string,
  assetId: string,
  publicUrl: string,
  secret: string,
  ttlSeconds = 300,
  nowTs = Math.floor(Date.now() / 1000),
): { expires: number; sig: string; url: string } {
  const clampedTtl = Math.max(30, Math.min(3600, ttlSeconds));
  const expires = nowTs + clampedTtl;
  const sig = hmacSha256Hex(secret, `${tenantSlug.toLowerCase()}|${assetId}|${publicUrl}|${expires}`);
  return {
    expires,
    sig,
    url: `/api/v1/media/download/${assetId}?expires=${expires}&sig=${sig}`,
  };
}

export function verifySignedDownloadUrl(
  tenantSlug: string,
  assetId: string,
  publicUrl: string,
  expires: number,
  sig: string,
  secret: string,
  nowTs = Math.floor(Date.now() / 1000),
): boolean {
  if (expires < nowTs) return false;
  const expected = hmacSha256Hex(secret, `${tenantSlug.toLowerCase()}|${assetId}|${publicUrl}|${expires}`);
  return constantTimeEqual(expected, sig);
}

export function formatBytesCompact(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

// ------------------------------------------------------------------
// 5. Realistic Bilingual Seed Data for Live Preview Workspaces
// ------------------------------------------------------------------
export const INITIAL_MEDIA_VAULT_ASSETS: MediaVaultAsset[] = [
  {
    id: 'asset-001',
    folder: 'lms',
    filename: 'grade6-algebra-walkthrough.mp4',
    publicUrl: '/media/future-academy-ye/lms/grade6-algebra-walkthrough.mp4',
    mimeType: 'video/mp4',
    category: 'VIDEO',
    sizeBytes: 48_400_000,
    sha256: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    dedupHitCount: 3,
    previewSummaryAr: 'فيديو HD · 14 دقيقة · متوافق مع البث المقسّم',
    previewSummaryEn: 'HD Video · 14m · Resumable stream ready',
    uploadedAt: '2026-09-02',
  },
  {
    id: 'asset-002',
    folder: 'packets',
    filename: 'term1-science-lab-pack.zip',
    publicUrl: '/media/future-academy-ye/packets/term1-science-lab-pack.zip',
    mimeType: 'application/zip',
    category: 'ARCHIVE',
    sizeBytes: 18_700_000,
    sha256: '4b227777d4dd1fc61c6f884f48641d02b4d121d3fd328cb08b5531fcacdabf8a',
    dedupHitCount: 1,
    previewSummaryAr: 'حزمة أوراق عمل أوفلاين (ZIP) · 6 ملفات',
    previewSummaryEn: 'Offline worksheet bundle (ZIP) · 6 files',
    uploadedAt: '2026-09-04',
  },
  {
    id: 'asset-003',
    folder: 'reports',
    filename: 'circular-autumn-exam-schedule.pdf',
    publicUrl: '/media/future-academy-ye/reports/circular-autumn-exam-schedule.pdf',
    mimeType: 'application/pdf',
    category: 'PDF',
    sizeBytes: 1_240_000,
    sha256: 'ef2d127de37b942baad06145e54b0c619a1f22327b2ebbcfbec78f5564afe39d',
    dedupHitCount: 2,
    previewSummaryAr: 'ملف PDF رسمي · 4 صفحات · عربي/إنجليزي',
    previewSummaryEn: 'Official PDF · 4 pages · Bilingual',
    uploadedAt: '2026-09-05',
  },
  {
    id: 'asset-004',
    folder: 'audio',
    filename: 'tajweed-pronunciation-lesson3.mp3',
    publicUrl: '/media/future-academy-ye/audio/tajweed-pronunciation-lesson3.mp3',
    mimeType: 'audio/mpeg',
    category: 'AUDIO',
    sizeBytes: 4_850_000,
    sha256: '7902699be42c8a8e46fbbb4501726517e86b22c56a189f7625a6da49081b2451',
    dedupHitCount: 0,
    previewSummaryAr: 'ملف صوتي MP3 · 06:20 · مراجعة نطق',
    previewSummaryEn: 'MP3 Audio · 06:20 · Pronunciation guide',
    uploadedAt: '2026-09-06',
  },
];

export const INITIAL_WEBHOOK_SUBSCRIPTIONS: WebhookSubscriptionItem[] = [
  {
    id: 'wh-sub-1',
    name: 'ERP Accounting Bridge (GL Sync)',
    targetUrl: 'https://hooks.future-academy-erp.org/v1/finance-events',
    events: ['invoice.paid', 'receipt.verified', 'period.closed'],
    isActive: true,
    maxRetries: 5,
    signingSecretPreview: 'whsec_••••••••9f3a',
  },
  {
    id: 'wh-sub-2',
    name: 'Parent WhatsApp & Telegram Gateway',
    targetUrl: 'https://relay.yemen-edu-comms.net/v2/school-alerts',
    events: ['attendance.absent', 'lms.certificate.issued'],
    isActive: true,
    maxRetries: 5,
    signingSecretPreview: 'whsec_••••••••4c1d',
  },
];

export const INITIAL_WEBHOOK_DELIVERIES: WebhookDeliveryItem[] = [
  {
    id: 'del-901',
    subscriptionId: 'wh-sub-1',
    subscriptionName: 'ERP Accounting Bridge (GL Sync)',
    eventType: 'receipt.verified',
    status: 'DELIVERED',
    attemptCount: 1,
    httpStatus: 200,
    signatureHeader: 'sha256=8a9c41f7b2e0c4d19f2a5b6c7d8e9f01a2b3c4d5e6f708192a3b4c5d6e7f8091',
    timestampHeader: '1757241000',
    errorMessage: null,
    createdAt: '2026-09-06 09:12',
  },
  {
    id: 'del-902',
    subscriptionId: 'wh-sub-2',
    subscriptionName: 'Parent WhatsApp & Telegram Gateway',
    eventType: 'attendance.absent',
    status: 'DEAD_LETTER',
    attemptCount: 5,
    httpStatus: 503,
    signatureHeader: 'sha256=3f1120c9a4d7b8e11029384756abcdef1029384756abcdef1029384756abcd12',
    timestampHeader: '1757238400',
    errorMessage: 'Upstream gateway returned HTTP 503 after 5 exponential backoff attempts.',
    createdAt: '2026-09-06 08:25',
  },
];

export const INITIAL_CHAT_THREADS: ChatThreadItem[] = [
  {
    id: 'thr-101',
    campusId: 'campus-main',
    campusLabelAr: 'الحرم الرئيسي — صنعاء',
    campusLabelEn: 'Main Campus — Sanaa',
    subjectAr: 'متابعة مشروع الرياضيات — الصف السادس (ب)',
    subjectEn: 'Grade 6-B Mathematics Project Follow-up',
    participantSummaryAr: 'أ. سارة الهمداني (معلمة الرياضيات) · ولي أمر سلمى',
    participantSummaryEn: 'Ms. Sarah Al-Hamdani (Math Teacher) · Salma Guardian',
    officeHours: {
      enabled: true,
      startHour: 7,
      endHour: 16,
      days: [0, 1, 2, 3, 4],
      timezoneOffsetHours: 3,
      allowUrgentOverride: true,
    },
    unreadCount: 1,
    lastReadLabel: '09:42',
    messages: [
      {
        id: 'msg-1',
        senderNameAr: 'أ. سارة الهمداني',
        senderNameEn: 'Ms. Sarah Al-Hamdani',
        senderRole: 'TEACHER',
        body: 'تم رفع شرح فيديو الوحدة الثانية وحزمة أوراق العمل للمراجعة قبل اختبار الخميس.',
        attachments: [
          {
            assetId: 'asset-001',
            filename: 'grade6-algebra-walkthrough.mp4',
            url: '/media/future-academy-ye/lms/grade6-algebra-walkthrough.mp4',
            mimeType: 'video/mp4',
            sizeBytes: 48_400_000,
            category: 'VIDEO',
          },
          {
            assetId: 'asset-003',
            filename: 'circular-autumn-exam-schedule.pdf',
            url: '/media/future-academy-ye/reports/circular-autumn-exam-schedule.pdf',
            mimeType: 'application/pdf',
            sizeBytes: 1_240_000,
            category: 'PDF',
          },
        ],
        isUrgent: false,
        queuedForOfficeHours: false,
        releaseAtIso: null,
        sentAtLabel: '09:30',
        readByRecipient: true,
      },
    ],
  },
  {
    id: 'thr-102',
    campusId: 'campus-main',
    campusLabelAr: 'الحرم الرئيسي — صنعاء',
    campusLabelEn: 'Main Campus — Sanaa',
    subjectAr: 'مختبر العلوم والتسجيل الصوتي للوحدة الثالثة',
    subjectEn: 'Science Lab & Unit 3 Audio Guide',
    participantSummaryAr: 'أ. خالد النعمي (العلوم) · أولياء أمور الشعبة',
    participantSummaryEn: 'Mr. Khalid Al-Naami (Science) · Section Guardians',
    officeHours: {
      enabled: true,
      startHour: 7,
      endHour: 15,
      days: [0, 1, 2, 3, 4],
      timezoneOffsetHours: 3,
      allowUrgentOverride: true,
    },
    unreadCount: 0,
    lastReadLabel: '11:15',
    messages: [
      {
        id: 'msg-2',
        senderNameAr: 'أ. خالد النعمي',
        senderNameEn: 'Mr. Khalid Al-Naami',
        senderRole: 'TEACHER',
        body: 'يرجى تحميل حزمة المختبر المضغوطة (ZIP) وإحضار كراسة الملاحظات يوم الأحد.',
        attachments: [
          {
            assetId: 'asset-002',
            filename: 'term1-science-lab-pack.zip',
            url: '/media/future-academy-ye/packets/term1-science-lab-pack.zip',
            mimeType: 'application/zip',
            sizeBytes: 18_700_000,
            category: 'ARCHIVE',
          },
        ],
        isUrgent: false,
        queuedForOfficeHours: false,
        releaseAtIso: null,
        sentAtLabel: '11:10',
        readByRecipient: true,
      },
    ],
  },
];
