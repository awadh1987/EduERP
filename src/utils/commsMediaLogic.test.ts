import test from 'node:test';
import assert from 'node:assert/strict';
import {
  INITIAL_MEDIA_VAULT_ASSETS,
  INITIAL_WEBHOOK_DELIVERIES,
  buildSignedDownloadUrl,
  detectSha256Duplicate,
  evaluateOfficeHoursRule,
  planChunkedUpload,
  replayDeadLetterDelivery,
  signWebhookPayload,
  validateAttachmentsForTenant,
  validateWebhookUrl,
  verifySignedDownloadUrl,
  verifyWebhookSignature,
} from './commsMediaLogic.ts';

test('HMAC-SHA256 webhook signing, verification, tamper rejection, and replay window', () => {
  const secret = 'whsec_test_super_secret_key_2026';
  const ts = 1757241000;
  const body = JSON.stringify({ event: 'invoice.paid', amount: 145000 });
  const sig = signWebhookPayload(secret, ts, body);

  assert.ok(sig.startsWith('sha256='));
  assert.equal(sig.length, 7 + 64);
  assert.equal(verifyWebhookSignature(secret, ts, body, sig, ts + 60), true);
  assert.equal(verifyWebhookSignature(secret, ts, body + ' ', sig, ts + 60), false);
  assert.equal(verifyWebhookSignature(secret, ts, body, sig, ts + 600), false);
});

test('Webhook URL SSRF guard allows HTTPS public targets and blocks private/loopback/HTTP targets', () => {
  assert.equal(validateWebhookUrl('https://hooks.school-partner.org/events').valid, true);
  assert.equal(validateWebhookUrl('http://hooks.school-partner.org/events').valid, false);
  assert.equal(validateWebhookUrl('https://localhost:8080/hook').valid, false);
  assert.equal(validateWebhookUrl('https://169.254.169.254/latest/meta-data').valid, false);
  assert.equal(validateWebhookUrl('https://10.0.0.5/internal').valid, false);
  assert.equal(validateWebhookUrl('https://192.168.1.25/hook').valid, false);
});

test('Dead-letter webhook replay resets status to PENDING with fresh signature', () => {
  const replayed = replayDeadLetterDelivery(
    INITIAL_WEBHOOK_DELIVERIES,
    'del-902',
    'whsec_replay_secret_123456',
    1757300000,
  );
  const item = replayed.find((d) => d.id === 'del-902');
  assert.ok(item);
  assert.equal(item.status, 'PENDING');
  assert.equal(item.attemptCount, 0);
  assert.equal(item.timestampHeader, '1757300000');
  assert.ok(item.signatureHeader.startsWith('sha256='));
});

test('Teacher office-hours quiet rules defer after-hours parent messages unless urgent override is enabled', () => {
  const cfg = {
    enabled: true,
    startHour: 7,
    endHour: 16,
    days: [0, 1, 2, 3, 4],
    timezoneOffsetHours: 3,
    allowUrgentOverride: true,
  };

  // Monday 19:30 UTC+3 => 16:30 UTC (after 16:00 local)
  const afterHours = evaluateOfficeHoursRule(cfg, '2026-09-07T16:30:00Z', 'PARENT', false);
  assert.equal(afterHours.allowedNow, false);
  assert.equal(afterHours.queuedForOfficeHours, true);
  assert.ok(afterHours.releaseAtIso);

  const urgentOverride = evaluateOfficeHoursRule(cfg, '2026-09-07T16:30:00Z', 'PARENT', true);
  assert.equal(urgentOverride.allowedNow, true);
  assert.equal(urgentOverride.queuedForOfficeHours, false);

  const teacherAfterHours = evaluateOfficeHoursRule(cfg, '2026-09-07T16:30:00Z', 'TEACHER', false);
  assert.equal(teacherAfterHours.allowedNow, true);
});

test('Multi-attachment validator confines paths to tenant /media/<slug>/ and blocks scripts & excess counts', () => {
  const ok = validateAttachmentsForTenant(
    [
      {
        filename: 'worksheet.pdf',
        url: '/media/future-academy-ye/reports/worksheet.pdf',
        mimeType: 'application/pdf',
        sizeBytes: 500_000,
      },
      {
        filename: 'pack.zip',
        url: '/media/future-academy-ye/packets/pack.zip',
        mimeType: 'application/zip',
        sizeBytes: 2_000_000,
      },
    ],
    'future-academy-ye',
  );
  assert.equal(ok.valid, true);
  assert.equal(ok.sanitized.length, 2);

  const crossTenant = validateAttachmentsForTenant(
    [
      {
        filename: 'leak.pdf',
        url: '/media/other-school/reports/leak.pdf',
        mimeType: 'application/pdf',
        sizeBytes: 1000,
      },
    ],
    'future-academy-ye',
  );
  assert.equal(crossTenant.valid, false);

  const scriptBlocked = validateAttachmentsForTenant(
    [
      {
        filename: 'shell.php',
        url: '/media/future-academy-ye/uploads/shell.php',
        mimeType: 'text/plain',
        sizeBytes: 100,
      },
    ],
    'future-academy-ye',
  );
  assert.equal(scriptBlocked.valid, false);
});

test('Chunked upload planner, SHA-256 deduplication, and signed download tokens work deterministically', () => {
  const videoPlan = planChunkedUpload('lesson-hd.mp4', 25 * 1024 * 1024, 5 * 1024 * 1024, 'future-academy-ye', 'lms');
  assert.equal(videoPlan.valid, true);
  assert.equal(videoPlan.category, 'VIDEO');
  assert.equal(videoPlan.totalChunks, 5);

  const blockedHtml = planChunkedUpload('payload.html', 1024, 65536, 'future-academy-ye');
  assert.equal(blockedHtml.valid, false);

  const dup = detectSha256Duplicate(INITIAL_MEDIA_VAULT_ASSETS, INITIAL_MEDIA_VAULT_ASSETS[0].sha256);
  assert.ok(dup);
  assert.equal(dup.id, 'asset-001');

  const signed = buildSignedDownloadUrl(
    'future-academy-ye',
    'asset-001',
    INITIAL_MEDIA_VAULT_ASSETS[0].publicUrl,
    'server_media_signing_secret_key',
    300,
    1757241000,
  );
  assert.equal(
    verifySignedDownloadUrl(
      'future-academy-ye',
      'asset-001',
      INITIAL_MEDIA_VAULT_ASSETS[0].publicUrl,
      signed.expires,
      signed.sig,
      'server_media_signing_secret_key',
      1757241100,
    ),
    true,
  );
  assert.equal(
    verifySignedDownloadUrl(
      'future-academy-ye',
      'asset-001',
      INITIAL_MEDIA_VAULT_ASSETS[0].publicUrl,
      signed.expires,
      signed.sig,
      'server_media_signing_secret_key',
      1757241500,
    ),
    false,
  );
});
