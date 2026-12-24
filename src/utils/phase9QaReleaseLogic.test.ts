import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, it } from 'node:test';
import {
  P0_P1_RELEASE_CHECKS,
  computeOutboxFailureTransition,
  evaluateWebhookReplayGuard,
  simulateEdgeSyncChaos,
  validateS3MirrorReadiness,
} from './phase9QaReleaseLogic';

const REPO_ROOT = resolve(process.cwd());

describe('Phase 9 QA, Contract & Adapter Hardening', () => {
  it('simulates all 4 edge-sync chaos scenarios with strict financial & LWW invariants', () => {
    const replay = simulateEdgeSyncChaos('dropped_replay');
    assert.equal(replay.receiptsCount, 1);
    assert.equal(replay.journalEntriesCount, 1);
    assert.equal(replay.duplicatesIgnored, 2);
    assert.equal(replay.glBalanced, true);

    const dualDesk = simulateEdgeSyncChaos('dual_desk_billing');
    assert.equal(dualDesk.receiptsCount, 2);
    assert.equal(dualDesk.journalEntriesCount, 2);
    assert.equal(dualDesk.glBalanced, true);

    const attendance = simulateEdgeSyncChaos('out_of_order_attendance');
    assert.ok(attendance.steps.every((s) => s.invariantHeld));

    const bankGate = simulateEdgeSyncChaos('bank_transfer_gate');
    assert.equal(bankGate.receiptsCount, 1);
    assert.equal(bankGate.journalEntriesCount, 1);
    assert.ok(bankGate.steps[0].outcome.includes('GL entries = 0'));
  });

  it('enforces HMAC-SHA256 webhook signature and 300s timestamp replay window', () => {
    const valid = evaluateWebhookReplayGuard({
      timestampAgeSeconds: 42,
      signatureMatches: true,
      hasTimestampHeader: true,
    });
    assert.equal(valid.accepted, true);
    assert.equal(valid.httpStatus, 200);

    const expired = evaluateWebhookReplayGuard({
      timestampAgeSeconds: 450,
      signatureMatches: true,
      hasTimestampHeader: true,
    });
    assert.equal(expired.accepted, false);
    assert.equal(expired.httpStatus, 401);

    const badSig = evaluateWebhookReplayGuard({
      timestampAgeSeconds: 10,
      signatureMatches: false,
      hasTimestampHeader: true,
    });
    assert.equal(badSig.accepted, false);
    assert.equal(badSig.httpStatus, 401);

    const missingTs = evaluateWebhookReplayGuard({
      timestampAgeSeconds: 0,
      signatureMatches: true,
      hasTimestampHeader: false,
    });
    assert.equal(missingTs.accepted, false);
    assert.equal(missingTs.httpStatus, 401);
  });

  it('validates S3/R2 bucket names, HTTPS/anti-SSRF endpoints, and .dump.enc/.sha256 pairs', () => {
    const ok = validateS3MirrorReadiness({
      bucketName: 'school-erp-backups-ye',
      endpointUrl: 'https://acct123.r2.cloudflarestorage.com',
      hasSha256Sidecar: true,
      checksumMatches: true,
    });
    assert.equal(ok.valid, true);
    assert.equal(ok.errors.length, 0);

    const bad = validateS3MirrorReadiness({
      bucketName: 'Invalid_Bucket',
      endpointUrl: 'http://169.254.169.254/latest/meta-data/',
      hasSha256Sidecar: true,
      checksumMatches: false,
    });
    assert.equal(bad.valid, false);
    assert.ok(bad.errors.length >= 3);
  });

  it('computes exponential outbox retry backoff and DEAD_LETTER transition', () => {
    const retry1 = computeOutboxFailureTransition(0, 5, 60);
    assert.equal(retry1.nextStatus, 'QUEUED');
    assert.equal(retry1.backoffSeconds, 60);

    const retry3 = computeOutboxFailureTransition(2, 5, 60);
    assert.equal(retry3.nextStatus, 'QUEUED');
    assert.equal(retry3.backoffSeconds, 240);

    const dlq = computeOutboxFailureTransition(4, 5, 60);
    assert.equal(dlq.nextStatus, 'DEAD_LETTER');
    assert.equal(dlq.deadLettered, true);
    assert.equal(dlq.backoffSeconds, 0);
  });

  it('verifies backend Phase 9 hardening contracts & frontend smoke files exist on disk', () => {
    const workerPy = readFileSync(resolve(REPO_ROOT, 'backend/app/worker.py'), 'utf8');
    assert.ok(workerPy.includes('classify_outbox_failure'));
    assert.ok(workerPy.includes("SET status = 'DEAD_LETTER'"));
    assert.ok(workerPy.includes('_validate_smtp_host'));

    const commsPy = readFileSync(
      resolve(REPO_ROOT, 'backend/app/modules/communications/communications_service.py'),
      'utf8',
    );
    assert.ok(commsPy.includes('require_permission("comms.channels.write")'));
    assert.ok(commsPy.includes('validate_channel_endpoint_url'));
    assert.ok(commsPy.includes('/outbox/{outbox_id}/requeue'));

    const financePy = readFileSync(
      resolve(REPO_ROOT, 'backend/app/modules/finance/router.py'),
      'utf8',
    );
    assert.ok(financePy.includes('verify_webhook_hmac_and_timestamp'));
    assert.ok(financePy.includes('X-Webhook-Timestamp'));

    const s3SyncPy = readFileSync(resolve(REPO_ROOT, 'backend/offsite_s3_r2_sync.py'), 'utf8');
    assert.ok(s3SyncPy.includes('validate_s3_bucket_name'));
    assert.ok(s3SyncPy.includes('validate_s3_endpoint_url'));
    assert.ok(s3SyncPy.includes('verify_encrypted_backup_bundles'));

    const smokeSpec = readFileSync(resolve(REPO_ROOT, 'frontend/tests/smoke.spec.ts'), 'utf8');
    for (const route of ['/', '/apply', '/login', '/dashboard', '/portal', '/super-admin']) {
      assert.ok(smokeSpec.includes(`"${route}"`), `Missing route ${route} in smoke.spec.ts`);
    }

    const frontendPkg = readFileSync(resolve(REPO_ROOT, 'frontend/package.json'), 'utf8');
    assert.ok(frontendPkg.includes('next typegen && tsc --noEmit'));

    assert.ok(P0_P1_RELEASE_CHECKS.length >= 10);
  });
});
