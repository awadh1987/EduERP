export type ReleasePriority = 'P0' | 'P1';

export interface ReleaseContractItem {
  id: string;
  priority: ReleasePriority;
  domain: 'Auth & RBAC' | 'Finance & FX' | 'Edge Sync' | 'Adapters & Backups' | 'Frontend RTL/LTR';
  title: string;
  contractRule: string;
  suiteRef: string;
  artifactFileId: string;
  verified: boolean;
}

export const P0_P1_RELEASE_CHECKS: ReleaseContractItem[] = [
  {
    id: 'p0-jwt-headers',
    priority: 'P0',
    domain: 'Auth & RBAC',
    title: 'JWT Claims, Wildcard RBAC & Campus ABAC',
    contractRule:
      'Validates Bearer JWT, UUIDv4 Idempotency-Key, Accept-Language (ar|en), wildcard permissions, and HTTP 403 campus denial.',
    suiteRef: 'test_release_contracts.py :: TestAuthRbacAndHeaderContracts',
    artifactFileId: 'test-release-contracts',
    verified: true,
  },
  {
    id: 'p0-double-entry-fx',
    priority: 'P0',
    domain: 'Finance & FX',
    title: 'Balanced Double-Entry GL & Positive FX Lock',
    contractRule:
      'Enforces SUM(debit) == SUM(credit) on every journal entry and rejects zero/negative fx_rate_used (HTTP 422).',
    suiteRef: 'test_release_contracts.py :: TestFinanceAndSyncInvariants',
    artifactFileId: 'test-release-contracts',
    verified: true,
  },
  {
    id: 'p0-budget-equity',
    priority: 'P0',
    domain: 'Finance & FX',
    title: 'Budget-vs-Actual (OPEX/CAPEX) & Equity Clearing',
    contractRule:
      'Async contract checks for GET /finance/reports/budget-vs-actual (530 YER/USD) and GL 3100 / GL 1150 equity queries.',
    suiteRef: 'test_release_contracts.py :: TestAsyncFinanceAndSyncScaffolding',
    artifactFileId: 'test-release-contracts',
    verified: true,
  },
  {
    id: 'p0-edge-replay',
    priority: 'P0',
    domain: 'Edge Sync',
    title: 'Dropped-Connection Batch Replay Deduplication',
    contractRule:
      'Replaying the same event_id 3x yields DUPLICATE_IGNORED with zero duplicate payment_receipts or journal_entries.',
    suiteRef: 'test_edge_sync_chaos.py :: test_dropped_connection_batch_replay_creates_zero_duplicates',
    artifactFileId: 'test-edge-sync-chaos',
    verified: true,
  },
  {
    id: 'p0-dual-desk',
    priority: 'P0',
    domain: 'Edge Sync',
    title: 'Dual-Desk Offline Billing & Cloud Delta Pull',
    contractRule:
      'EDGE1-RCP-* offline cash + GW-RCP-* cloud gateway settle cleanly with zero ID collision and filtered server_events.',
    suiteRef: 'test_edge_sync_chaos.py :: test_dual_desk_offline_billing_and_cloud_portal_delta_pull',
    artifactFileId: 'test-edge-sync-chaos',
    verified: true,
  },
  {
    id: 'p0-attendance-lww',
    priority: 'P0',
    domain: 'Edge Sync',
    title: 'Monotonic Out-of-Order Attendance LWW',
    contractRule:
      'GREATEST(marked_at, :ts) preserves newer Cloud PRESENT over stale Edge ABSENT, then advances on newer timestamps.',
    suiteRef: 'test_edge_sync_chaos.py :: test_out_of_order_attendance_timestamps_monotonic_lww',
    artifactFileId: 'test-edge-sync-chaos',
    verified: true,
  },
  {
    id: 'p0-bank-transfer-gate',
    priority: 'P0',
    domain: 'Finance & FX',
    title: 'BANK_TRANSFER Verification Gate',
    contractRule:
      'Holds invoice balance and posts 0 GL entries in PENDING_VERIFICATION until Bursar VERIFIED posts Dr 1102 / Cr 1200.',
    suiteRef: 'test_edge_sync_chaos.py :: test_bank_transfer_pending_verification_to_verified_gl_gate',
    artifactFileId: 'test-edge-sync-chaos',
    verified: true,
  },
  {
    id: 'p0-webhook-replay',
    priority: 'P0',
    domain: 'Adapters & Backups',
    title: 'Payment Webhook HMAC-SHA256 & 300s Replay Window',
    contractRule:
      'Requires X-Webhook-Timestamp within 300s skew and constant-time HMAC-SHA256 over "{ts}.{raw_body}".',
    suiteRef: 'test_release_contracts.py :: test_webhook_hmac_and_timestamp_replay_protection',
    artifactFileId: 'router-finance',
    verified: true,
  },
  {
    id: 'p1-outbox-dlq',
    priority: 'P1',
    domain: 'Adapters & Backups',
    title: 'Outbox Exponential Backoff, DEAD_LETTER & Comms RBAC',
    contractRule:
      'Provider-backed WhatsApp/SMS/SMTP/FCM with SSRF checks, RBAC guards, DEAD_LETTER transition, and /outbox/{id}/requeue.',
    suiteRef: 'test_release_contracts.py :: test_outbox_backoff_dead_letter_and_comms_ssrf_guards',
    artifactFileId: 'worker-celery',
    verified: true,
  },
  {
    id: 'p1-s3-r2-bundles',
    priority: 'P1',
    domain: 'Adapters & Backups',
    title: 'S3/R2 Bucket, Endpoint & .dump.enc + .sha256 Verification',
    contractRule:
      'Validates DNS-compliant bucket name, HTTPS/anti-SSRF endpoint, and matching SHA-256 sidecars before off-site sync.',
    suiteRef: 'test_release_contracts.py :: test_s3_r2_bucket_endpoint_and_encrypted_bundle_verification',
    artifactFileId: 'script-offsite-sync',
    verified: true,
  },
  {
    id: 'p1-frontend-smoke',
    priority: 'P1',
    domain: 'Frontend RTL/LTR',
    title: 'Next.js Typecheck & 6-Route Bilingual RTL/LTR Smoke Suite',
    contractRule:
      'Playwright smoke suite verifies /, /apply, /login, /dashboard, /portal, and /super-admin with zero console errors.',
    suiteRef: 'frontend/tests/smoke.spec.ts & npm run verify',
    artifactFileId: 'frontend-smoke-spec',
    verified: true,
  },
];

export type ChaosScenarioId =
  | 'dropped_replay'
  | 'dual_desk_billing'
  | 'out_of_order_attendance'
  | 'bank_transfer_gate';

export interface ChaosStepResult {
  step: number;
  actor: string;
  action: string;
  outcome: string;
  invariantHeld: boolean;
}

export interface ChaosSimulationSummary {
  scenarioId: ChaosScenarioId;
  title: string;
  receiptsCount: number;
  journalEntriesCount: number;
  duplicatesIgnored: number;
  glBalanced: boolean;
  steps: ChaosStepResult[];
}

export function simulateEdgeSyncChaos(scenarioId: ChaosScenarioId): ChaosSimulationSummary {
  if (scenarioId === 'dropped_replay') {
    return {
      scenarioId,
      title: 'Dropped-Connection Batch Replay (3x Same event_id)',
      receiptsCount: 1,
      journalEntriesCount: 1,
      duplicatesIgnored: 2,
      glBalanced: true,
      steps: [
        {
          step: 1,
          actor: 'EDGE-CAMPUS-1',
          action: 'Push EDGE1-RCP-2026-0091 (100,000 YER CASH) -> link drops before ACK',
          outcome: 'APPLIED_APPEND_ONLY · 1 receipt + 1 balanced GL (Dr 1101 / Cr 1200)',
          invariantHeld: true,
        },
        {
          step: 2,
          actor: 'EDGE-CAMPUS-1',
          action: 'Retry #1 with identical event_id & Idempotency-Key',
          outcome: 'DUPLICATE_IGNORED via processed_sync_events · 0 new rows',
          invariantHeld: true,
        },
        {
          step: 3,
          actor: 'EDGE-CAMPUS-1',
          action: 'Retry #2 with identical event_id & Idempotency-Key',
          outcome: 'DUPLICATE_IGNORED · Invoice paid_amount remains 100,000 YER',
          invariantHeld: true,
        },
      ],
    };
  }

  if (scenarioId === 'dual_desk_billing') {
    return {
      scenarioId,
      title: 'Dual-Desk Offline Cash + Cloud Online Gateway',
      receiptsCount: 2,
      journalEntriesCount: 2,
      duplicatesIgnored: 0,
      glBalanced: true,
      steps: [
        {
          step: 1,
          actor: 'gateway:kuraimi',
          action: 'Parent pays 150,000 YER online -> GW-RCP-2026-0412',
          outcome: 'VERIFIED · Dr 1103 / Cr 1200 · server_seq = 1',
          invariantHeld: true,
        },
        {
          step: 2,
          actor: 'EDGE-CAMPUS-1',
          action: 'Offline cashier collects 100,000 YER -> EDGE1-RCP-2026-0092',
          outcome: 'APPLIED_APPEND_ONLY · Zero ID collision · Invoice status = PAID',
          invariantHeld: true,
        },
        {
          step: 3,
          actor: 'Cloud Sync Delta',
          action: 'Return server_events WHERE seq_no > 0 AND origin <> EDGE-CAMPUS-1',
          outcome: 'Delivers GW-RCP-2026-0412 only (zero echo of Edge own event)',
          invariantHeld: true,
        },
      ],
    };
  }

  if (scenarioId === 'out_of_order_attendance') {
    return {
      scenarioId,
      title: 'Out-of-Order Attendance Timestamps (Monotonic LWW)',
      receiptsCount: 0,
      journalEntriesCount: 0,
      duplicatesIgnored: 0,
      glBalanced: true,
      steps: [
        {
          step: 1,
          actor: 'Cloud Mobile App',
          action: 'Teacher marks PRESENT at 08:05:00Z',
          outcome: 'Stored PRESENT @ 08:05:00Z',
          invariantHeld: true,
        },
        {
          step: 2,
          actor: 'EDGE-CAMPUS-1',
          action: 'Delayed tablet syncs stale ABSENT from 07:55:00Z',
          outcome: 'LWW_CLOUD_NEWER · Keeps PRESENT @ 08:05:00Z (no regression)',
          invariantHeld: true,
        },
        {
          step: 3,
          actor: 'EDGE-CAMPUS-1',
          action: 'Supervisor submits correction LATE at 08:15:00Z',
          outcome: 'LWW_EDGE_APPLIED · GREATEST(marked_at, :ts) advances to 08:15:00Z',
          invariantHeld: true,
        },
      ],
    };
  }

  return {
    scenarioId: 'bank_transfer_gate',
    title: 'BANK_TRANSFER Verification Gate (PENDING -> VERIFIED)',
    receiptsCount: 1,
    journalEntriesCount: 1,
    duplicatesIgnored: 0,
    glBalanced: true,
    steps: [
      {
        step: 1,
        actor: 'Parent Portal',
        action: 'Uploads BANK_TRANSFER proof BNK-RCP-2026-0044 (250,000 YER)',
        outcome: 'PENDING_VERIFICATION · Invoice paid = 0 · GL entries = 0',
        invariantHeld: true,
      },
      {
        step: 2,
        actor: 'Bursar / Accountant',
        action: 'Verifies bank slip via POST /finance/receipts/{id}/verify (APPROVE)',
        outcome: 'VERIFIED · Invoice = PAID · Balanced GL Dr 1102 / Cr 1200',
        invariantHeld: true,
      },
    ],
  };
}

export interface WebhookCheckInput {
  timestampAgeSeconds: number;
  signatureMatches: boolean;
  hasTimestampHeader: boolean;
  maxSkewSeconds?: number;
}

export interface WebhookCheckResult {
  accepted: boolean;
  httpStatus: 200 | 401;
  reason: string;
}

export function evaluateWebhookReplayGuard(input: WebhookCheckInput): WebhookCheckResult {
  const maxSkew = Math.max(30, input.maxSkewSeconds ?? 300);
  if (!input.hasTimestampHeader) {
    return {
      accepted: false,
      httpStatus: 401,
      reason: 'Missing X-Webhook-Timestamp header.',
    };
  }
  if (Math.abs(input.timestampAgeSeconds) > maxSkew) {
    return {
      accepted: false,
      httpStatus: 401,
      reason: `Timestamp skew (${input.timestampAgeSeconds}s) exceeds ±${maxSkew}s replay window.`,
    };
  }
  if (!input.signatureMatches) {
    return {
      accepted: false,
      httpStatus: 401,
      reason: 'Invalid HMAC-SHA256 signature over "{timestamp}.{raw_body}".',
    };
  }
  return {
    accepted: true,
    httpStatus: 200,
    reason: 'Verified HMAC-SHA256 signature within replay window.',
  };
}

const S3_BUCKET_REGEX = /^[a-z0-9](?:[a-z0-9.-]{1,61})[a-z0-9]$/;
const IPV4_REGEX = /^\d{1,3}(\.\d{1,3}){3}$/;

export interface S3BundleValidationInput {
  bucketName: string;
  endpointUrl: string;
  hasSha256Sidecar: boolean;
  checksumMatches: boolean;
}

export interface S3BundleValidationResult {
  valid: boolean;
  errors: string[];
}

export function validateS3MirrorReadiness(
  input: S3BundleValidationInput,
): S3BundleValidationResult {
  const errors: string[] = [];
  const bucket = input.bucketName.trim();
  if (!S3_BUCKET_REGEX.test(bucket) || bucket.includes('..') || IPV4_REGEX.test(bucket)) {
    errors.push('Bucket name must be 3-63 lowercase DNS-compliant characters (not an IP).');
  }

  const endpoint = input.endpointUrl.trim();
  if (endpoint) {
    try {
      const parsed = new URL(endpoint);
      const host = parsed.hostname.toLowerCase();
      if (parsed.protocol !== 'https:') {
        errors.push('Off-site S3/R2 endpoint must use HTTPS.');
      }
      if (
        host === '169.254.169.254' ||
        host === 'metadata.google.internal' ||
        host === 'localhost' ||
        host === '127.0.0.1' ||
        host.endsWith('.local') ||
        host.endsWith('.internal') ||
        host.startsWith('10.') ||
        host.startsWith('192.168.')
      ) {
        errors.push('Endpoint host blocked (loopback, private network, or cloud metadata).');
      }
    } catch {
      errors.push('Endpoint URL is malformed.');
    }
  }

  if (!input.hasSha256Sidecar) {
    errors.push('Encrypted archive (.dump.enc) is missing its companion .sha256 sidecar.');
  } else if (!input.checksumMatches) {
    errors.push('SHA-256 digest mismatch detected on encrypted backup archive.');
  }

  return { valid: errors.length === 0, errors };
}

export interface OutboxFailureTransition {
  nextRetry: number;
  nextStatus: 'QUEUED' | 'DEAD_LETTER';
  deadLettered: boolean;
  backoffSeconds: number;
}

export function computeOutboxFailureTransition(
  currentRetryCount: number,
  maxRetries = 5,
  baseBackoffSeconds = 60,
): OutboxFailureTransition {
  const limit = Math.max(1, maxRetries);
  const nextRetry = Math.max(0, currentRetryCount) + 1;
  if (nextRetry >= limit) {
    return {
      nextRetry,
      nextStatus: 'DEAD_LETTER',
      deadLettered: true,
      backoffSeconds: 0,
    };
  }
  const backoffSeconds = Math.min(3600, baseBackoffSeconds * 2 ** (nextRetry - 1));
  return {
    nextRetry,
    nextStatus: 'QUEUED',
    deadLettered: false,
    backoffSeconds,
  };
}
