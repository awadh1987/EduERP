import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  computeRetryBackoffSeconds,
  processOutboxBatch,
  runBatchReportCardJob,
  simulateCloudSyncPush,
  simulateOffsiteMirror,
  type BackupArchiveObject,
  type ChannelProviderConfig,
  type CloudSyncState,
  type OutboxNotificationItem,
} from './workerSyncLogic';

const ROOT = path.resolve(process.cwd());

function readBackendFile(relPath: string): string {
  return fs.readFileSync(path.join(ROOT, 'backend', relPath), 'utf-8');
}

test('computeRetryBackoffSeconds scales exponentially and caps at 3600s', () => {
  assert.equal(computeRetryBackoffSeconds(1), 60);
  assert.equal(computeRetryBackoffSeconds(2), 120);
  assert.equal(computeRetryBackoffSeconds(3), 240);
  assert.equal(computeRetryBackoffSeconds(10), 3600);
});

test('processOutboxBatch delivers active channels, backs off transient failures, and fails at maxRetries', () => {
  const channels: ChannelProviderConfig[] = [
    {
      channel: 'WHATSAPP',
      providerName: 'WhatsApp Cloud API',
      endpointUrl: 'https://graph.facebook.com/v21.0/102938/messages',
      senderId: '102938',
      isActive: true,
      simulateFailure: false,
    },
    {
      channel: 'SMS',
      providerName: 'Yemen Local HTTP SMS',
      endpointUrl: 'https://sms.local-carrier.ye/api/send',
      senderId: 'AlNoorERP',
      isActive: true,
      simulateFailure: true,
    },
  ];

  const queue: OutboxNotificationItem[] = [
    {
      id: 'n-1',
      eventType: 'ABSENCE_ALERT',
      channel: 'WHATSAPP',
      recipient: '+967771234567',
      subject: 'Absence Alert',
      body: 'Omar marked absent today.',
      status: 'QUEUED',
      retryCount: 0,
      nextBackoffSeconds: 0,
      providerMessageId: null,
      errorMessage: null,
    },
    {
      id: 'n-2',
      eventType: 'FEE_REMINDER',
      channel: 'SMS',
      recipient: '+967773344556',
      subject: 'Fee Due',
      body: 'Installment #2 due.',
      status: 'QUEUED',
      retryCount: 0,
      nextBackoffSeconds: 0,
      providerMessageId: null,
      errorMessage: null,
    },
    {
      id: 'n-3',
      eventType: 'FEE_RECEIPT',
      channel: 'SMS',
      recipient: '+967775566778',
      subject: 'Receipt',
      body: 'Final retry test.',
      status: 'QUEUED',
      retryCount: 4,
      nextBackoffSeconds: 0,
      providerMessageId: null,
      errorMessage: null,
    },
  ];

  const res = processOutboxBatch(queue, channels, 5);
  assert.equal(res.sentCount, 1);
  assert.equal(res.retriedCount, 1);
  assert.equal(res.failedCount, 1);

  assert.equal(res.updatedItems[0].status, 'SENT');
  assert.ok(res.updatedItems[0].providerMessageId);

  assert.equal(res.updatedItems[1].status, 'QUEUED');
  assert.equal(res.updatedItems[1].retryCount, 1);
  assert.equal(res.updatedItems[1].nextBackoffSeconds, 60);

  assert.equal(res.updatedItems[2].status, 'FAILED');
  assert.equal(res.updatedItems[2].retryCount, 5);
});

test('runBatchReportCardJob generates confined tenant media paths and deterministic checksums', () => {
  const job = runBatchReportCardJob({
    tenantSlug: 'alnoor-academy',
    sectionName: 'Grade 7 - Section A',
    termId: 'term-2026-t1',
    lang: 'ar',
    students: [
      { id: 'stu-1', admissionNo: 'ADM-2026-0001', fullNameEn: 'Omar', fullNameAr: 'عمر طارق' },
      { id: 'stu-2', admissionNo: 'ADM-2026-0002', fullNameEn: 'Sara', fullNameAr: 'سارة نادية' },
    ],
  });

  assert.equal(job.generatedCount, 2);
  assert.equal(
    job.files[0].publicUrl,
    '/media/alnoor-academy/report_cards/term-2026-t1/report-card-ADM-2026-0001-ar.pdf',
  );
  assert.equal(job.files[0].studentName, 'عمر طارق');
  assert.equal(job.files[0].checksumPrefix.length, 8);
});

test('simulateCloudSyncPush enforces idempotency, allowlist, LWW conflict resolution, and delta pull without echo', () => {
  const initialState: CloudSyncState = {
    processedEventIds: [],
    receiptKeys: ['EDGE1-RCP-EXISTING'],
    attendanceByKey: {
      'stu-1|2026-12-24|DAILY': {
        key: 'stu-1|2026-12-24|DAILY',
        status: 'EXCUSED',
        updatedAt: '2026-12-24T09:00:00Z',
      },
    },
    cloudOutbox: [
      {
        eventId: 'cloud-ev-1',
        seqNo: 101,
        originNodeId: 'CLOUD',
        entityTable: 'student_invoices',
        operation: 'INSERT',
        summary: 'Cloud invoice INV-2026-0099 created',
      },
      {
        eventId: 'self-ev-0',
        seqNo: 102,
        originNodeId: 'campus-01-edge',
        entityTable: 'student_attendance',
        operation: 'INSERT',
        summary: 'Previous event from same node (must not echo)',
      },
    ],
  };

  const firstPush = simulateCloudSyncPush(initialState, {
    edgeNodeId: 'campus-01-edge',
    lastPulledSeq: 100,
    events: [
      {
        eventId: 'edge-ev-1',
        seqNo: 1,
        entityTable: 'payment_receipts',
        entityId: 'rcp-1',
        operation: 'INSERT',
        timestamp: '2026-12-24T08:15:00Z',
        summary: 'Offline Cash Receipt EDGE1-RCP-0001 ($450)',
        payload: { idempotency_key: 'EDGE1-RCP-0001', amount: 450 },
      },
      {
        eventId: 'edge-ev-2',
        seqNo: 2,
        entityTable: 'student_attendance',
        entityId: 'att-1',
        operation: 'UPDATE',
        timestamp: '2026-12-24T08:00:00Z', // older than Cloud 09:00:00Z
        summary: 'Offline attendance ABSENT for stu-1',
        payload: { student_id: 'stu-1', attendance_date: '2026-12-24', status: 'ABSENT' },
      },
      {
        eventId: 'edge-ev-bad',
        seqNo: 3,
        entityTable: 'users; DROP TABLE students;--',
        entityId: 'x-1',
        operation: 'DELETE',
        timestamp: '2026-12-24T08:30:00Z',
        summary: 'Disallowed table injection attempt',
        payload: {},
      },
    ],
  });

  assert.deepEqual(firstPush.acceptedEventIds, ['edge-ev-1', 'edge-ev-2']);
  assert.equal(firstPush.duplicateEventIds.length, 0);
  assert.equal(firstPush.rejectedEvents.length, 1);
  assert.equal(firstPush.conflictsResolved.length, 1);
  assert.equal(firstPush.conflictsResolved[0].strategy, 'LWW_CLOUD_NEWER');
  // Delta pull includes CLOUD seq 101 and excludes campus-01-edge events
  assert.equal(firstPush.serverEvents.length, 1);
  assert.equal(firstPush.serverEvents[0].seqNo, 101);
  assert.equal(firstPush.newLastPulledSeq, 101);

  // Replaying the same event_id must deduplicate cleanly
  const replay = simulateCloudSyncPush(firstPush.nextState, {
    edgeNodeId: 'campus-01-edge',
    lastPulledSeq: firstPush.newLastPulledSeq,
    events: [
      {
        eventId: 'edge-ev-1',
        seqNo: 1,
        entityTable: 'payment_receipts',
        entityId: 'rcp-1',
        operation: 'INSERT',
        timestamp: '2026-12-24T08:15:00Z',
        summary: 'Replayed receipt',
        payload: { idempotency_key: 'EDGE1-RCP-0001', amount: 450 },
      },
    ],
  });
  assert.deepEqual(replay.duplicateEventIds, ['edge-ev-1']);
  assert.equal(replay.acceptedEventIds.length, 0);
});

test('simulateOffsiteMirror uploads missing encrypted dumps and prunes stale remote keys', () => {
  const local: BackupArchiveObject[] = [
    { key: 'daily/2026-12-24_alnoor.dump.enc', tier: 'daily', sizeMb: 42.5, encrypted: true },
    { key: 'weekly/2026-W51_control.dump.enc', tier: 'weekly', sizeMb: 8.2, encrypted: true },
  ];
  const remote: BackupArchiveObject[] = [
    { key: 'weekly/2026-W51_control.dump.enc', tier: 'weekly', sizeMb: 8.2, encrypted: true },
    { key: 'daily/2026-12-10_expired.dump.enc', tier: 'daily', sizeMb: 40.0, encrypted: true },
  ];

  const mirror = simulateOffsiteMirror({
    enabled: true,
    bucket: 'school-erp-backups-r2',
    pruneRemote: true,
    dryRun: false,
    localBackups: local,
    remoteObjects: remote,
  });

  assert.deepEqual(mirror.uploadedKeys, ['daily/2026-12-24_alnoor.dump.enc']);
  assert.deepEqual(mirror.skippedKeys, ['weekly/2026-W51_control.dump.enc']);
  assert.deepEqual(mirror.prunedRemoteKeys, ['daily/2026-12-10_expired.dump.enc']);
  assert.equal(mirror.nextRemoteObjects.length, 2);
  assert.equal(mirror.totalRemoteMb, 50.7);
});

test('Phase 5 backend modules contain required Celery tasks, SSRF checks, S3 sync, and Edge Sync routes', () => {
  const workerPy = readBackendFile('app/worker.py');
  assert.match(workerPy, /process_all_tenants_notification_outbox/);
  assert.match(workerPy, /process_tenant_notification_outbox/);
  assert.match(workerPy, /generate_batch_report_cards/);
  assert.match(workerPy, /trigger_offsite_backup_mirror/);
  assert.match(workerPy, /FOR UPDATE SKIP LOCKED/);
  assert.match(workerPy, /_validate_outbound_url/);
  assert.match(workerPy, /_send_whatsapp/);
  assert.match(workerPy, /_send_http_sms/);
  assert.match(workerPy, /_send_smtp_email_sync/);
  assert.match(workerPy, /_send_fcm_push/);
  assert.match(workerPy, /offsite_s3_r2_sync/);

  const offsitePy = readBackendFile('offsite_s3_r2_sync.py');
  assert.match(offsitePy, /def sync_backups_to_offsite/);
  assert.match(offsitePy, /is_relative_to/);
  assert.match(offsitePy, /delete_objects/);

  const syncRouterPy = readBackendFile('app/modules/sync/cloud_sync_router.py');
  assert.match(syncRouterPy, /@cloud_sync_router\.post\("\/push"\)/);
  assert.match(syncRouterPy, /hmac\.compare_digest/);
  assert.match(syncRouterPy, /processed_sync_events/);
  assert.match(syncRouterPy, /ALLOWED_SYNC_TABLES/);
  assert.match(syncRouterPy, /LWW_CLOUD_NEWER/);
  assert.match(syncRouterPy, /APPEND_ONLY_KEEP_EXISTING/);

  const edgeAgentPy = readBackendFile('edge_agent.py');
  assert.match(edgeAgentPy, /outbox_sync_events/);
  assert.match(edgeAgentPy, /X-Edge-Node-Id/);
});
