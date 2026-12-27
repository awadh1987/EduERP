import test from 'node:test';
import assert from 'node:assert/strict';
import {
  applyClampedStockDelta,
  formatEdgeCashierReceiptNo,
  isValidUuidV4,
  PILOT_WHITE_LABEL_FLAVORS,
  reconcileOutboxWithSyncResponse,
  resolveAttendanceGreatestConflict,
  selectActiveClientEndpoint,
  serializeSyncPushBatch,
  validateLocalEncryptionConfig,
  validateOfflineRemoteExamWindow,
  type LocalEncryptionConfig,
  type OfflineOutboxEvent,
} from './phaseE6OfflineSyncLogic';

const UUID_1 = '11111111-1111-4111-8111-111111111111';
const UUID_2 = '22222222-2222-4222-8222-222222222222';
const UUID_3 = '33333333-3333-4333-8333-333333333333';
const UUID_BATCH = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
const ENTITY_ID = '99999999-9999-4999-8999-999999999999';

test('auto-switches between Campus Edge LAN, custom domain, edu-ye.online subdomain, and offline mode', () => {
  const futureFlavor = PILOT_WHITE_LABEL_FLAVORS.future_academy_ye;

  const lan = selectActiveClientEndpoint({
    flavor: futureFlavor,
    edgeLanReachable: true,
    cloudReachable: true,
  });
  assert.equal(lan.mode, 'CAMPUS_EDGE_LAN');
  assert.equal(lan.apiBaseUrl, 'http://edge.school.local/api/v1');

  const cloudSub = selectActiveClientEndpoint({
    flavor: futureFlavor,
    edgeLanReachable: false,
    cloudReachable: true,
  });
  assert.equal(cloudSub.mode, 'CLOUD_SUBDOMAIN');
  assert.equal(cloudSub.apiBaseUrl, 'https://future-academy-ye.edu-ye.online/api/v1');

  const customDomain = selectActiveClientEndpoint({
    flavor: { ...futureFlavor, customDomain: 'erp.futureacademy.edu.ye' },
    edgeLanReachable: false,
    cloudReachable: true,
  });
  assert.equal(customDomain.mode, 'CLOUD_CUSTOM_DOMAIN');
  assert.equal(customDomain.apiBaseUrl, 'https://erp.futureacademy.edu.ye/api/v1');

  const offline = selectActiveClientEndpoint({
    flavor: futureFlavor,
    edgeLanReachable: false,
    cloudReachable: false,
  });
  assert.equal(offline.mode, 'OFFLINE_ONLY');
  assert.equal(offline.apiBaseUrl, null);
});

test('local SQLCipher encryption config enforces 256-bit hex key, >=256k KDF iterations, and zero hardcoded fallback', () => {
  const compliantConfig: LocalEncryptionConfig = {
    engine: 'SQLCIPHER_AES256',
    cipherPageSize: 4096,
    kdfIterations: 256000,
    keyLengthBits: 256,
    hmacAlgorithm: 'HMAC_SHA512',
    kdfAlgorithm: 'PBKDF2_HMAC_SHA512',
    keyStorageBackend: 'ANDROID_KEYSTORE',
    hardcodedFallbackAllowed: false,
  };
  const validHexKey = 'a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90';

  const ok = validateLocalEncryptionConfig(compliantConfig, validHexKey);
  assert.equal(ok.valid, true);
  assert.equal(ok.errors.length, 0);

  const weak = validateLocalEncryptionConfig(
    { ...compliantConfig, kdfIterations: 1000, hardcodedFallbackAllowed: true },
    'short-key',
  );
  assert.equal(weak.valid, false);
  assert.ok(weak.errors.length >= 3);
});

test('offline queue serialization enforces UUIDv4 Idempotency-Key & idempotent DUPLICATE_IGNORED retry reconciliation', () => {
  assert.equal(isValidUuidV4(UUID_1), true);
  assert.equal(isValidUuidV4('not-a-uuid'), false);

  const outbox: OfflineOutboxEvent[] = [
    {
      eventId: UUID_1,
      idempotencyKey: UUID_1,
      seqNo: 1,
      entityTable: 'payment_receipts',
      entityId: ENTITY_ID,
      operation: 'INSERT',
      timestampIso: '2026-12-26T10:00:00Z',
      payload: { receipt_no: 'EDGE1-RCP-20261226-0001', amount: '120000.00' },
      status: 'PENDING',
      retryCount: 0,
    },
    {
      eventId: UUID_2,
      idempotencyKey: UUID_2,
      seqNo: 2,
      entityTable: 'student_attendance',
      entityId: ENTITY_ID,
      operation: 'INSERT',
      timestampIso: '2026-12-26T10:01:00Z',
      payload: { status: 'PRESENT', capture_method: 'QR' },
      status: 'PENDING',
      retryCount: 0,
    },
    {
      eventId: UUID_3,
      idempotencyKey: UUID_3,
      seqNo: 3,
      entityTable: 'library_loans',
      entityId: ENTITY_ID,
      operation: 'INSERT',
      timestampIso: '2026-12-26T10:02:00Z',
      payload: { status: 'ISSUED' },
      status: 'FAILED',
      retryCount: 1,
      lastError: 'timeout',
    },
  ];

  const serialized = serializeSyncPushBatch({
    edgeNodeId: 'EDGE1',
    batchIdempotencyKey: UUID_BATCH,
    lastPulledSeq: 10,
    softwareVersion: '2.6.0-flutter',
    events: outbox,
  });
  assert.equal(serialized.headers['Idempotency-Key'], UUID_BATCH);
  assert.equal(serialized.headers['X-Edge-Node-Id'], 'EDGE1');
  const parsed = JSON.parse(serialized.bodyJson);
  assert.equal(parsed.events.length, 3);
  assert.equal(parsed.events[0].event_id, UUID_1);

  // Reconcile response where UUID_1 was already replayed (DUPLICATE_IGNORED), UUID_2 applied, UUID_3 rejected
  const reconciled = reconcileOutboxWithSyncResponse(outbox, {
    accepted_event_ids: [UUID_2],
    duplicate_event_ids: [UUID_1],
    rejected_events: [{ event_id: UUID_3, reason: 'Temporary server lock' }],
    new_last_pulled_seq: 14,
  });

  assert.equal(reconciled[0].status, 'DUPLICATE_IGNORED');
  assert.equal(reconciled[1].status, 'SYNCED');
  assert.equal(reconciled[2].status, 'FAILED');
  assert.equal(reconciled[2].retryCount, 2);

  // Next retry batch ONLY re-sends UUID_3 (never duplicates SYNCED or DUPLICATE_IGNORED items)
  const retryBatch = serializeSyncPushBatch({
    edgeNodeId: 'EDGE1',
    batchIdempotencyKey: UUID_BATCH,
    lastPulledSeq: 14,
    softwareVersion: '2.6.0-flutter',
    events: reconciled,
  });
  const retryParsed = JSON.parse(retryBatch.bodyJson);
  assert.equal(retryParsed.events.length, 1);
  assert.equal(retryParsed.events[0].event_id, UUID_3);
});

test('formats EDGE*-RCP- cashier receipt numbers, clamps stock_delta, and enforces GREATEST() attendance & Remote Exam window', () => {
  const rcp = formatEdgeCashierReceiptNo({
    receiptPrefix: 'EDGE1-RCP',
    isoDate: '2026-12-26',
    sequenceNo: 7,
  });
  assert.equal(rcp, 'EDGE1-RCP-20261226-0007');
  assert.throws(() =>
    formatEdgeCashierReceiptNo({ receiptPrefix: 'CLOUD-INV', isoDate: '2026-12-26', sequenceNo: 1 }),
  );

  // Clamped stock_delta never drops stock below zero
  const stock1 = applyClampedStockDelta(12, -50000);
  assert.equal(stock1.clampedDelta, -10000);
  assert.equal(stock1.nextQuantityOnHand, 0);

  const stock2 = applyClampedStockDelta(12, 25);
  assert.equal(stock2.clampedDelta, 25);
  assert.equal(stock2.nextQuantityOnHand, 37);

  // GREATEST() attendance LWW
  const stale = resolveAttendanceGreatestConflict({
    existingStatus: 'PRESENT',
    existingMarkedAtIso: '2026-12-26T08:30:00Z',
    incomingStatus: 'ABSENT',
    incomingMarkedAtIso: '2026-12-26T08:05:00Z',
  });
  assert.equal(stale.strategy, 'LWW_CLOUD_NEWER');
  assert.equal(stale.winningStatus, 'PRESENT');

  const newer = resolveAttendanceGreatestConflict({
    existingStatus: 'PRESENT',
    existingMarkedAtIso: '2026-12-26T08:30:00Z',
    incomingStatus: 'LATE',
    incomingMarkedAtIso: '2026-12-26T08:45:00Z',
  });
  assert.equal(newer.strategy, 'LWW_EDGE_APPLIED');
  assert.equal(newer.winningStatus, 'LATE');

  // Pre-authorized offline Remote Exam window check
  const examOk = validateOfflineRemoteExamWindow({
    windowToken: 'EXAM-OFFLINE-TOKEN-2026-991A',
    windowStartsAtIso: '2026-12-26T09:00:00Z',
    windowEndsAtIso: '2026-12-26T10:00:00Z',
    submittedAtIso: '2026-12-26T09:52:00Z',
  });
  assert.equal(examOk.allowed, true);

  const examExpired = validateOfflineRemoteExamWindow({
    windowToken: 'EXAM-OFFLINE-TOKEN-2026-991A',
    windowStartsAtIso: '2026-12-26T09:00:00Z',
    windowEndsAtIso: '2026-12-26T10:00:00Z',
    submittedAtIso: '2026-12-26T10:45:00Z',
  });
  assert.equal(examExpired.allowed, false);
});
