export type NotificationChannel = 'WHATSAPP' | 'SMS' | 'EMAIL' | 'PUSH';

export interface ChannelProviderConfig {
  channel: NotificationChannel;
  providerName: string;
  endpointUrl: string;
  senderId: string;
  isActive: boolean;
  simulateFailure: boolean;
}

export interface OutboxNotificationItem {
  id: string;
  eventType: string;
  channel: NotificationChannel;
  recipient: string;
  subject: string;
  body: string;
  status: 'QUEUED' | 'SENT' | 'FAILED';
  retryCount: number;
  nextBackoffSeconds: number;
  providerMessageId: string | null;
  errorMessage: string | null;
}

export interface BatchReportCardFile {
  studentId: string;
  admissionNo: string;
  studentName: string;
  publicUrl: string;
  sizeKb: number;
  checksumPrefix: string;
}

export interface BatchReportCardResult {
  tenantSlug: string;
  sectionName: string;
  termId: string;
  lang: 'ar' | 'en';
  generatedCount: number;
  totalSizeKb: number;
  files: BatchReportCardFile[];
}

export const ALLOWED_SYNC_TABLES = new Set([
  'payment_receipts',
  'student_attendance',
  'exam_results',
  'transport_boarding_logs',
  'behavior_logs',
  'library_loans',
  'inventory_transactions',
]);

export interface EdgeSyncEventInput {
  eventId: string;
  seqNo: number;
  entityTable: string;
  entityId: string;
  operation: 'INSERT' | 'UPDATE' | 'DELETE';
  timestamp: string;
  summary: string;
  payload: Record<string, string | number | boolean | null>;
}

export interface CloudAttendanceSnapshot {
  key: string;
  status: string;
  updatedAt: string;
}

export interface CloudDeltaEvent {
  eventId: string;
  seqNo: number;
  originNodeId: string;
  entityTable: string;
  operation: 'INSERT' | 'UPDATE';
  summary: string;
}

export interface CloudSyncState {
  processedEventIds: string[];
  receiptKeys: string[];
  attendanceByKey: Record<string, CloudAttendanceSnapshot>;
  cloudOutbox: CloudDeltaEvent[];
}

export interface SyncConflictResolution {
  eventId: string;
  entityTable: string;
  strategy: 'APPEND_ONLY_KEEP_EXISTING' | 'LWW_CLOUD_NEWER' | 'LWW_EDGE_APPLIED';
  detail: string;
}

export interface CloudSyncPushResult {
  edgeNodeId: string;
  acceptedEventIds: string[];
  duplicateEventIds: string[];
  rejectedEvents: Array<{ eventId: string; entityTable: string; reason: string }>;
  conflictsResolved: SyncConflictResolution[];
  newLastPulledSeq: number;
  serverEvents: CloudDeltaEvent[];
  nextState: CloudSyncState;
}

export interface BackupArchiveObject {
  key: string;
  tier: 'daily' | 'weekly' | 'monthly' | 'per_school';
  sizeMb: number;
  encrypted: boolean;
}

export interface OffsiteMirrorResult {
  enabled: boolean;
  bucket: string;
  dryRun: boolean;
  uploadedKeys: string[];
  skippedKeys: string[];
  prunedRemoteKeys: string[];
  nextRemoteObjects: BackupArchiveObject[];
  totalRemoteMb: number;
}

export function computeRetryBackoffSeconds(retryCount: number, baseSeconds = 60): number {
  const exponent = Math.max(0, Math.floor(retryCount) - 1);
  return Math.min(3600, baseSeconds * 2 ** exponent);
}

export function processOutboxBatch(
  items: OutboxNotificationItem[],
  channels: ChannelProviderConfig[],
  maxRetries = 5,
): {
  updatedItems: OutboxNotificationItem[];
  sentCount: number;
  retriedCount: number;
  failedCount: number;
} {
  const channelMap = new Map<NotificationChannel, ChannelProviderConfig>(
    channels.map((c) => [c.channel, c]),
  );

  let sentCount = 0;
  let retriedCount = 0;
  let failedCount = 0;

  const updatedItems = items.map((item) => {
    if (item.status !== 'QUEUED') {
      return item;
    }

    const cfg = channelMap.get(item.channel);
    if (!cfg || !cfg.isActive || cfg.simulateFailure) {
      const nextRetry = item.retryCount + 1;
      const reason = !cfg || !cfg.isActive
        ? `No active ${item.channel} provider configured in communication_channels.`
        : `${cfg.providerName} returned HTTP 503 transient gateway error.`;

      if (nextRetry >= maxRetries) {
        failedCount += 1;
        return {
          ...item,
          status: 'FAILED' as const,
          retryCount: nextRetry,
          nextBackoffSeconds: 0,
          errorMessage: reason,
        };
      }

      retriedCount += 1;
      return {
        ...item,
        status: 'QUEUED' as const,
        retryCount: nextRetry,
        nextBackoffSeconds: computeRetryBackoffSeconds(nextRetry),
        errorMessage: reason,
      };
    }

    sentCount += 1;
    const prefix = item.channel.toLowerCase().slice(0, 3);
    const shortId = item.id.replace(/[^a-zA-Z0-9]/g, '').slice(-6) || '000001';
    return {
      ...item,
      status: 'SENT' as const,
      nextBackoffSeconds: 0,
      providerMessageId: `${prefix}-${shortId}-ok`,
      errorMessage: null,
    };
  });

  return { updatedItems, sentCount, retriedCount, failedCount };
}

export function runBatchReportCardJob(input: {
  tenantSlug: string;
  sectionName: string;
  termId: string;
  lang: 'ar' | 'en';
  students: Array<{ id: string; admissionNo: string; fullNameEn: string; fullNameAr: string }>;
}): BatchReportCardResult {
  const safeSlug = input.tenantSlug.replace(/[^a-zA-Z0-9_-]/g, '') || 'tenant';
  const files: BatchReportCardFile[] = input.students.map((st, idx) => {
    const safeAdm = st.admissionNo.replace(/[^a-zA-Z0-9_-]/g, '') || st.id;
    const filename = `report-card-${safeAdm}-${input.lang}.pdf`;
    const sizeKb = 142 + ((idx * 17) % 39);
    const checksumSeed = `${safeSlug}:${input.termId}:${safeAdm}:${input.lang}`;
    let hash = 2166136261;
    for (let i = 0; i < checksumSeed.length; i += 1) {
      hash ^= checksumSeed.charCodeAt(i);
      hash = Math.imul(hash, 16777619);
    }
    const checksumPrefix = (hash >>> 0).toString(16).padStart(8, '0');
    return {
      studentId: st.id,
      admissionNo: st.admissionNo,
      studentName: input.lang === 'ar' ? st.fullNameAr : st.fullNameEn,
      publicUrl: `/media/${safeSlug}/report_cards/${input.termId}/${filename}`,
      sizeKb,
      checksumPrefix,
    };
  });

  return {
    tenantSlug: safeSlug,
    sectionName: input.sectionName,
    termId: input.termId,
    lang: input.lang,
    generatedCount: files.length,
    totalSizeKb: files.reduce((acc, f) => acc + f.sizeKb, 0),
    files,
  };
}

export function simulateCloudSyncPush(
  state: CloudSyncState,
  request: {
    edgeNodeId: string;
    lastPulledSeq: number;
    events: EdgeSyncEventInput[];
  },
): CloudSyncPushResult {
  const processedSet = new Set(state.processedEventIds);
  const receiptKeySet = new Set(state.receiptKeys);
  const attendanceMap: Record<string, CloudAttendanceSnapshot> = { ...state.attendanceByKey };
  const nextOutbox: CloudDeltaEvent[] = [...state.cloudOutbox];
  let nextSeq = nextOutbox.reduce((max, ev) => Math.max(max, ev.seqNo), 0);

  const acceptedEventIds: string[] = [];
  const duplicateEventIds: string[] = [];
  const rejectedEvents: Array<{ eventId: string; entityTable: string; reason: string }> = [];
  const conflictsResolved: SyncConflictResolution[] = [];

  for (const ev of request.events) {
    if (processedSet.has(ev.eventId)) {
      duplicateEventIds.push(ev.eventId);
      continue;
    }

    if (!ALLOWED_SYNC_TABLES.has(ev.entityTable)) {
      rejectedEvents.push({
        eventId: ev.eventId,
        entityTable: ev.entityTable,
        reason: `Table '${ev.entityTable}' is not in the allowlisted Edge sync schema.`,
      });
      continue;
    }

    if (ev.entityTable === 'payment_receipts') {
      const idempotencyKey = String(ev.payload.idempotency_key ?? ev.eventId);
      if (receiptKeySet.has(idempotencyKey)) {
        conflictsResolved.push({
          eventId: ev.eventId,
          entityTable: 'payment_receipts',
          strategy: 'APPEND_ONLY_KEEP_EXISTING',
          detail: `Idempotency key '${idempotencyKey}' already posted; preserved original GL receipt.`,
        });
      } else {
        receiptKeySet.add(idempotencyKey);
      }
    } else if (ev.entityTable === 'student_attendance') {
      const attKey = `${ev.payload.student_id}|${ev.payload.attendance_date}|${ev.payload.slot ?? 'DAILY'}`;
      const existing = attendanceMap[attKey];
      const incomingStatus = String(ev.payload.status ?? 'PRESENT');
      if (existing) {
        const existingMs = Date.parse(existing.updatedAt);
        const incomingMs = Date.parse(ev.timestamp);
        if (existingMs > incomingMs) {
          conflictsResolved.push({
            eventId: ev.eventId,
            entityTable: 'student_attendance',
            strategy: 'LWW_CLOUD_NEWER',
            detail: `Kept Cloud status (${existing.status}) because Cloud timestamp is newer than Edge (${incomingStatus}).`,
          });
        } else {
          attendanceMap[attKey] = {
            key: attKey,
            status: incomingStatus,
            updatedAt: ev.timestamp,
          };
          conflictsResolved.push({
            eventId: ev.eventId,
            entityTable: 'student_attendance',
            strategy: 'LWW_EDGE_APPLIED',
            detail: `Updated attendance to ${incomingStatus} (Edge event timestamp is newer).`,
          });
        }
      } else {
        attendanceMap[attKey] = {
          key: attKey,
          status: incomingStatus,
          updatedAt: ev.timestamp,
        };
      }
    }

    processedSet.add(ev.eventId);
    acceptedEventIds.push(ev.eventId);
    nextSeq += 1;
    nextOutbox.push({
      eventId: ev.eventId,
      seqNo: nextSeq,
      originNodeId: request.edgeNodeId,
      entityTable: ev.entityTable,
      operation: ev.operation === 'DELETE' ? 'UPDATE' : ev.operation,
      summary: ev.summary,
    });
  }

  const serverEvents = nextOutbox.filter(
    (ev) => ev.seqNo > request.lastPulledSeq && ev.originNodeId !== request.edgeNodeId,
  );
  const newLastPulledSeq = serverEvents.reduce(
    (max, ev) => Math.max(max, ev.seqNo),
    request.lastPulledSeq,
  );

  return {
    edgeNodeId: request.edgeNodeId,
    acceptedEventIds,
    duplicateEventIds,
    rejectedEvents,
    conflictsResolved,
    newLastPulledSeq,
    serverEvents,
    nextState: {
      processedEventIds: Array.from(processedSet),
      receiptKeys: Array.from(receiptKeySet),
      attendanceByKey: attendanceMap,
      cloudOutbox: nextOutbox,
    },
  };
}

export function simulateOffsiteMirror(input: {
  enabled: boolean;
  bucket: string;
  pruneRemote: boolean;
  dryRun: boolean;
  localBackups: BackupArchiveObject[];
  remoteObjects: BackupArchiveObject[];
}): OffsiteMirrorResult {
  if (!input.enabled) {
    return {
      enabled: false,
      bucket: input.bucket,
      dryRun: input.dryRun,
      uploadedKeys: [],
      skippedKeys: [],
      prunedRemoteKeys: [],
      nextRemoteObjects: [...input.remoteObjects],
      totalRemoteMb: Number(
        input.remoteObjects.reduce((sum, obj) => sum + obj.sizeMb, 0).toFixed(1),
      ),
    };
  }

  const remoteByKey = new Map(input.remoteObjects.map((o) => [o.key, o]));
  const localByKey = new Map(input.localBackups.map((o) => [o.key, o]));

  const uploadedKeys: string[] = [];
  const skippedKeys: string[] = [];

  for (const local of input.localBackups) {
    if (remoteByKey.has(local.key)) {
      skippedKeys.push(local.key);
    } else {
      uploadedKeys.push(local.key);
    }
  }

  const prunedRemoteKeys: string[] = [];
  if (input.pruneRemote) {
    for (const remote of input.remoteObjects) {
      if (!localByKey.has(remote.key)) {
        prunedRemoteKeys.push(remote.key);
      }
    }
  }

  const nextRemoteObjects = input.dryRun
    ? [...input.remoteObjects]
    : [
        ...input.remoteObjects.filter((r) => !prunedRemoteKeys.includes(r.key)),
        ...input.localBackups.filter((l) => uploadedKeys.includes(l.key)),
      ].sort((a, b) => a.key.localeCompare(b.key));

  return {
    enabled: true,
    bucket: input.bucket,
    dryRun: input.dryRun,
    uploadedKeys,
    skippedKeys,
    prunedRemoteKeys,
    nextRemoteObjects,
    totalRemoteMb: Number(
      nextRemoteObjects.reduce((sum, obj) => sum + obj.sizeMb, 0).toFixed(1),
    ),
  };
}
