import { useMemo, useState } from 'react';
import {
  CloudUpload,
  FileText,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldAlert,
} from 'lucide-react';
import {
  processOutboxBatch,
  runBatchReportCardJob,
  simulateCloudSyncPush,
  simulateOffsiteMirror,
  type BackupArchiveObject,
  type BatchReportCardResult,
  type ChannelProviderConfig,
  type CloudSyncPushResult,
  type CloudSyncState,
  type EdgeSyncEventInput,
  type OffsiteMirrorResult,
  type OutboxNotificationItem,
} from '../utils/workerSyncLogic';

interface WorkersSyncViewProps {
  onOpenFile: (fileId: string) => void;
}

type SyncTab = 'celery' | 'edge-sync' | 'offsite-mirror';

const INITIAL_CHANNELS: ChannelProviderConfig[] = [
  {
    channel: 'WHATSAPP',
    providerName: 'Meta WhatsApp Cloud API',
    endpointUrl: 'https://graph.facebook.com/v21.0/1084429102/messages',
    senderId: '1084429102',
    isActive: true,
    simulateFailure: false,
  },
  {
    channel: 'SMS',
    providerName: 'Yemen Local HTTP SMS Gateway',
    endpointUrl: 'https://sms.sanaa-carrier.ye/v1/send',
    senderId: 'AlNoorERP',
    isActive: true,
    simulateFailure: false,
  },
  {
    channel: 'EMAIL',
    providerName: 'School SMTP TLS (mail.alnoor.edu.ye)',
    endpointUrl: 'smtp://mail.alnoor.edu.ye:587',
    senderId: 'noreply@alnoor.edu.ye',
    isActive: true,
    simulateFailure: false,
  },
  {
    channel: 'PUSH',
    providerName: 'Firebase Cloud Messaging v1',
    endpointUrl: 'https://fcm.googleapis.com/v1/projects/alnoor-erp/messages:send',
    senderId: 'alnoor-erp',
    isActive: true,
    simulateFailure: false,
  },
];

const INITIAL_OUTBOX: OutboxNotificationItem[] = [
  {
    id: 'out-1001',
    eventType: 'ABSENCE_ALERT',
    channel: 'WHATSAPP',
    recipient: '+967771234567',
    subject: 'Attendance Alert',
    body: 'تنبيه غياب: الطالب عمر طارق المنصور غائب اليوم 2026-12-24.',
    status: 'QUEUED',
    retryCount: 0,
    nextBackoffSeconds: 0,
    providerMessageId: null,
    errorMessage: null,
  },
  {
    id: 'out-1002',
    eventType: 'FEE_RECEIPT',
    channel: 'SMS',
    recipient: '+967773344556',
    subject: 'Fee Receipt',
    body: 'تم استلام مبلغ 450 USD بنجاح - إيصال رقم RCP-2026-0041.',
    status: 'QUEUED',
    retryCount: 0,
    nextBackoffSeconds: 0,
    providerMessageId: null,
    errorMessage: null,
  },
  {
    id: 'out-1003',
    eventType: 'REPORT_CARD_READY',
    channel: 'EMAIL',
    recipient: 'tariq.mansoor@alnoor.edu.ye',
    subject: 'Term 1 Academic Report Card',
    body: 'Term 1 bilingual PDF report card for Omar Tariq is ready in the parent portal.',
    status: 'QUEUED',
    retryCount: 0,
    nextBackoffSeconds: 0,
    providerMessageId: null,
    errorMessage: null,
  },
  {
    id: 'out-1004',
    eventType: 'BUS_BOARDING',
    channel: 'PUSH',
    recipient: 'fcm_tok_98a7c1d2e3f4',
    subject: 'Bus Pickup Confirmed',
    body: 'Hamza Khalid boarded Route R-03 (STEM Express) at 07:12.',
    status: 'QUEUED',
    retryCount: 0,
    nextBackoffSeconds: 0,
    providerMessageId: null,
    errorMessage: null,
  },
];

const SECTION_ROSTERS: Record<
  string,
  Array<{ id: string; admissionNo: string; fullNameEn: string; fullNameAr: string }>
> = {
  'Grade 7 - Section A': [
    { id: 'stu-1', admissionNo: 'ADM-2026-MAIN-0001', fullNameEn: 'Omar Tariq Al-Mansoor', fullNameAr: 'عمر طارق المنصور' },
    { id: 'stu-4', admissionNo: 'ADM-2026-MAIN-0002', fullNameEn: 'Zaid Sami Al-Qadhi', fullNameAr: 'زيد سامي القاضي' },
    { id: 'stu-5', admissionNo: 'ADM-2026-MAIN-0003', fullNameEn: 'Reem Faisal Al-Ahmadi', fullNameAr: 'ريم فيصل الأحمدي' },
  ],
  'Grade 9 - Section B': [
    { id: 'stu-2', admissionNo: 'ADM-2026-NORTH-0001', fullNameEn: 'Sara Nadia Al-Haddad', fullNameAr: 'سارة نادية الحداد' },
    { id: 'stu-6', admissionNo: 'ADM-2026-NORTH-0002', fullNameEn: 'Lina Majed Al-Baidhani', fullNameAr: 'لينا ماجد البيضاني' },
  ],
};

const INITIAL_EDGE_QUEUE: EdgeSyncEventInput[] = [
  {
    eventId: '7f2a0001-4c12-4b88-9001-000000000001',
    seqNo: 401,
    entityTable: 'payment_receipts',
    entityId: 'rcp-edge1-0041',
    operation: 'INSERT',
    timestamp: '2026-12-24T08:15:00Z',
    summary: 'Offline Cash Receipt EDGE1-RCP-0041 ($450.00)',
    payload: {
      receipt_no: 'EDGE1-RCP-0041',
      idempotency_key: 'EDGE1-RCP-0041',
      amount: 450,
      payment_method: 'CASH',
    },
  },
  {
    eventId: '7f2a0001-4c12-4b88-9001-000000000002',
    seqNo: 402,
    entityTable: 'student_attendance',
    entityId: 'att-edge1-0119',
    operation: 'UPDATE',
    timestamp: '2026-12-24T08:05:00Z',
    summary: 'Offline Morning Attendance: Omar Tariq -> ABSENT (08:05 UTC)',
    payload: {
      student_id: 'stu-1',
      attendance_date: '2026-12-24',
      slot: 'DAILY',
      status: 'ABSENT',
    },
  },
  {
    eventId: '7f2a0001-4c12-4b88-9001-000000000003',
    seqNo: 403,
    entityTable: 'transport_boarding_logs',
    entityId: 'bus-edge1-0881',
    operation: 'INSERT',
    timestamp: '2026-12-24T07:12:00Z',
    summary: 'Offline QR Bus Boarding: Hamza Khalid (Route R-03 PICKUP)',
    payload: {
      student_id: 'stu-3',
      route_id: 'route-03',
      direction: 'PICKUP',
    },
  },
];

const INITIAL_CLOUD_SYNC_STATE: CloudSyncState = {
  processedEventIds: [],
  receiptKeys: [],
  attendanceByKey: {
    'stu-1|2026-12-24|DAILY': {
      key: 'stu-1|2026-12-24|DAILY',
      status: 'EXCUSED',
      updatedAt: '2026-12-24T09:10:00Z',
    },
  },
  cloudOutbox: [
    {
      eventId: 'cloud-9001',
      seqNo: 10493,
      originNodeId: 'CLOUD',
      entityTable: 'student_invoices',
      operation: 'INSERT',
      summary: 'Cloud Term 2 Tuition Invoice INV-2026-0412 ($600.00)',
    },
    {
      eventId: 'cloud-9002',
      seqNo: 10494,
      originNodeId: 'campus-02-edge',
      entityTable: 'exam_results',
      operation: 'UPDATE',
      summary: 'Peer Campus-02 Math Midterm Score (94/100)',
    },
    {
      eventId: 'self-echo-9003',
      seqNo: 10495,
      originNodeId: 'campus-01-edge',
      entityTable: 'behavior_logs',
      operation: 'INSERT',
      summary: 'Prior event originated by campus-01-edge (filtered from echo)',
    },
  ],
};

const INITIAL_LOCAL_BACKUPS: BackupArchiveObject[] = [
  { key: 'daily/2026-12-24_control_plane.dump.enc', tier: 'daily', sizeMb: 6.4, encrypted: true },
  { key: 'daily/2026-12-24_alnoor-academy.dump.enc', tier: 'daily', sizeMb: 48.2, encrypted: true },
  { key: 'daily/2026-12-24_sanaa-public-01.dump.enc', tier: 'daily', sizeMb: 31.8, encrypted: true },
  { key: 'weekly/2026-W51_full_cluster.dump.enc', tier: 'weekly', sizeMb: 84.5, encrypted: true },
  { key: 'per_school/aden-tech-college_2026-12-23.tar.gz.enc', tier: 'per_school', sizeMb: 19.6, encrypted: true },
];

const INITIAL_REMOTE_BACKUPS: BackupArchiveObject[] = [
  { key: 'weekly/2026-W51_full_cluster.dump.enc', tier: 'weekly', sizeMb: 84.5, encrypted: true },
  { key: 'daily/2026-12-10_alnoor-academy.dump.enc', tier: 'daily', sizeMb: 44.1, encrypted: true },
  { key: 'daily/2026-12-10_sanaa-public-01.dump.enc', tier: 'daily', sizeMb: 29.5, encrypted: true },
];

export function WorkersSyncView({ onOpenFile }: WorkersSyncViewProps) {
  const [activeTab, setActiveTab] = useState<SyncTab>('celery');

  // Tab 1: Celery Notification Outbox & Batch Report Cards
  const [channels, setChannels] = useState<ChannelProviderConfig[]>(INITIAL_CHANNELS);
  const [outbox, setOutbox] = useState<OutboxNotificationItem[]>(INITIAL_OUTBOX);
  const [lastWorkerSummary, setLastWorkerSummary] = useState<string | null>(null);
  const [selectedSection, setSelectedSection] = useState<string>('Grade 7 - Section A');
  const [selectedLang, setSelectedLang] = useState<'ar' | 'en'>('ar');
  const [batchResult, setBatchResult] = useState<BatchReportCardResult | null>(null);

  // Tab 2: Edge-to-Cloud Sync
  const [cloudState, setCloudState] = useState<CloudSyncState>(INITIAL_CLOUD_SYNC_STATE);
  const [edgeQueue, setEdgeQueue] = useState<EdgeSyncEventInput[]>(INITIAL_EDGE_QUEUE);
  const [lastPulledSeq, setLastPulledSeq] = useState<number>(10492);
  const [lastPushResult, setLastPushResult] = useState<CloudSyncPushResult | null>(null);
  const [receiptCounter, setReceiptCounter] = useState<number>(42);

  // Tab 3: S3/R2 Off-Site Mirror
  const [localBackups, setLocalBackups] = useState<BackupArchiveObject[]>(INITIAL_LOCAL_BACKUPS);
  const [remoteBackups, setRemoteBackups] = useState<BackupArchiveObject[]>(INITIAL_REMOTE_BACKUPS);
  const [pruneRemote, setPruneRemote] = useState<boolean>(true);
  const [dryRun, setDryRun] = useState<boolean>(false);
  const [lastMirrorResult, setLastMirrorResult] = useState<OffsiteMirrorResult | null>(null);

  const outboxStats = useMemo(() => {
    let queued = 0;
    let sent = 0;
    let failed = 0;
    for (const item of outbox) {
      if (item.status === 'QUEUED') queued += 1;
      else if (item.status === 'SENT') sent += 1;
      else failed += 1;
    }
    return { queued, sent, failed };
  }, [outbox]);

  function handleToggleChannelField(
    channel: ChannelProviderConfig['channel'],
    field: 'isActive' | 'simulateFailure',
  ) {
    setChannels((prev) =>
      prev.map((c) => (c.channel === channel ? { ...c, [field]: !c[field] } : c)),
    );
  }

  function handleRunOutboxWorker() {
    const res = processOutboxBatch(outbox, channels, 5);
    setOutbox(res.updatedItems);
    setLastWorkerSummary(
      `Dispatched batch: ${res.sentCount} sent, ${res.retriedCount} scheduled for exponential backoff, ${res.failedCount} failed.`,
    );
  }

  function handleResetOutbox() {
    setOutbox(INITIAL_OUTBOX);
    setChannels(INITIAL_CHANNELS);
    setLastWorkerSummary(null);
  }

  function handleGenerateBatchPdfs() {
    const roster = SECTION_ROSTERS[selectedSection] ?? [];
    const res = runBatchReportCardJob({
      tenantSlug: 'alnoor-academy',
      sectionName: selectedSection,
      termId: 'term-2026-t1',
      lang: selectedLang,
      students: roster,
    });
    setBatchResult(res);
  }

  function handlePushEdgeSync() {
    const res = simulateCloudSyncPush(cloudState, {
      edgeNodeId: 'campus-01-edge',
      lastPulledSeq,
      events: edgeQueue,
    });
    setCloudState(res.nextState);
    setLastPulledSeq(res.newLastPulledSeq);
    setLastPushResult(res);
  }

  function handleQueueOfflineReceipt() {
    const num = String(receiptCounter).padStart(4, '0');
    const newEv: EdgeSyncEventInput = {
      eventId: `7f2a0001-4c12-4b88-9001-00000000${num}`,
      seqNo: 400 + receiptCounter,
      entityTable: 'payment_receipts',
      entityId: `rcp-edge1-${num}`,
      operation: 'INSERT',
      timestamp: '2026-12-24T10:15:00Z',
      summary: `Offline Cash Receipt EDGE1-RCP-${num} ($320.00)`,
      payload: {
        receipt_no: `EDGE1-RCP-${num}`,
        idempotency_key: `EDGE1-RCP-${num}`,
        amount: 320,
        payment_method: 'CASH',
      },
    };
    setReceiptCounter((n) => n + 1);
    setEdgeQueue((prev) => [...prev, newEv]);
  }

  function handleResetEdgeSync() {
    setCloudState(INITIAL_CLOUD_SYNC_STATE);
    setEdgeQueue(INITIAL_EDGE_QUEUE);
    setLastPulledSeq(10492);
    setLastPushResult(null);
    setReceiptCounter(42);
  }

  function handleRunOffsiteMirror() {
    const res = simulateOffsiteMirror({
      enabled: true,
      bucket: 'school-erp-backups-r2',
      pruneRemote,
      dryRun,
      localBackups,
      remoteObjects: remoteBackups,
    });
    setRemoteBackups(res.nextRemoteObjects);
    setLastMirrorResult(res);
  }

  function handleAddLocalSnapshot() {
    const nextIdx = localBackups.length + 1;
    const key = `per_school/alnoor-academy_manual_0${nextIdx}.dump.enc`;
    if (localBackups.some((b) => b.key === key)) return;
    setLocalBackups((prev) => [
      { key, tier: 'per_school', sizeMb: 49.1, encrypted: true },
      ...prev,
    ]);
  }

  function handleResetMirror() {
    setLocalBackups(INITIAL_LOCAL_BACKUPS);
    setRemoteBackups(INITIAL_REMOTE_BACKUPS);
    setLastMirrorResult(null);
  }

  return (
    <div className="space-y-6">
      {/* Header & Source Quick Links */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            Celery Workers, Offline Edge Sync &amp; S3/R2 Backup Mirror
          </h2>
          <p className="mt-0.5 text-sm text-slate-500">
            Async notification outbox dispatch, batch bilingual report card PDFs, deterministic
            Campus Edge ingestion, and off-site encrypted disaster recovery.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => onOpenFile('worker-celery')}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
          >
            worker.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('router-sync')}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
          >
            cloud_sync_router.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('script-offsite-sync')}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
          >
            offsite_s3_r2_sync.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('script-edge-agent')}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
          >
            edge_agent.py
          </button>
        </div>
      </div>

      {/* Tab Navigation */}
      <div
        role="tablist"
        aria-label="Phase 5 Workers and Sync modules"
        className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-200/70 p-1"
      >
        {(
          [
            { key: 'celery', label: 'Celery Outbox & Batch PDFs' },
            { key: 'edge-sync', label: 'Edge-to-Cloud Sync' },
            { key: 'offsite-mirror', label: 'S3/R2 Backup Mirror' },
          ] as const
        ).map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`rounded-md px-3.5 py-1.5 text-xs font-medium whitespace-nowrap transition-colors ${
              activeTab === tab.key
                ? 'bg-white text-slate-900 shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* TAB 1: CELERY NOTIFICATION OUTBOX & BATCH REPORT CARDS */}
      {activeTab === 'celery' && (
        <div className="space-y-6">
          {/* KPI Summary Strip */}
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="text-xs font-medium text-slate-500">Queued in Outbox</div>
              <div className="mt-1 text-2xl font-semibold text-slate-900 tabular-nums">
                {outboxStats.queued}
              </div>
              <div className="mt-0.5 text-xs text-slate-500">FOR UPDATE SKIP LOCKED</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="text-xs font-medium text-slate-500">Delivered (SENT)</div>
              <div className="mt-1 text-2xl font-semibold text-emerald-700 tabular-nums">
                {outboxStats.sent}
              </div>
              <div className="mt-0.5 text-xs text-slate-500">Per-school credentials</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="text-xs font-medium text-slate-500">Failed (Max Retries)</div>
              <div className="mt-1 text-2xl font-semibold text-amber-700 tabular-nums">
                {outboxStats.failed}
              </div>
              <div className="mt-0.5 text-xs text-slate-500">Cap: 5 exponential retries</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="text-xs font-medium text-slate-500">Batch Report Cards</div>
              <div className="mt-1 text-2xl font-semibold text-[#1E3A8A] tabular-nums">
                {batchResult ? batchResult.generatedCount : 0}
              </div>
              <div className="mt-0.5 text-xs text-slate-500">WeasyPrint RTL/LTR PDFs</div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* School Communication Channels Configuration */}
            <div className="rounded-lg border border-slate-200 bg-white p-5 lg:col-span-5">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    School Communication Channels
                  </h3>
                  <p className="text-xs text-slate-500">
                    Fernet-decrypted per-tenant providers in communication_channels
                  </p>
                </div>
              </div>

              <div className="mt-4 space-y-3">
                {channels.map((ch) => (
                  <div
                    key={ch.channel}
                    className="rounded-md border border-slate-200 bg-slate-50/60 p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold text-slate-900">
                        {ch.channel}
                      </span>
                      <div className="flex items-center gap-3 text-xs">
                        <label className="flex items-center gap-1.5 text-slate-700">
                          <input
                            type="checkbox"
                            checked={ch.isActive}
                            onChange={() => handleToggleChannelField(ch.channel, 'isActive')}
                            className="h-3.5 w-3.5 rounded border-slate-300 text-[#1E3A8A]"
                          />
                          Active
                        </label>
                        <label className="flex items-center gap-1.5 text-amber-700">
                          <input
                            type="checkbox"
                            checked={ch.simulateFailure}
                            onChange={() =>
                              handleToggleChannelField(ch.channel, 'simulateFailure')
                            }
                            className="h-3.5 w-3.5 rounded border-slate-300 text-amber-600"
                          />
                          503 Outage
                        </label>
                      </div>
                    </div>
                    <div className="mt-1 text-xs font-medium text-slate-700">
                      {ch.providerName}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                      {ch.endpointUrl}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Notification Outbox Worker Runner */}
            <div className="rounded-lg border border-slate-200 bg-white p-5 lg:col-span-7">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    notification_outbox Queue (Beat Every 30s)
                  </h3>
                  <p className="text-xs text-slate-500">
                    Runs process_all_tenants_notification_outbox across active tenants.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleResetOutbox}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                    Reset
                  </button>
                  <button
                    type="button"
                    onClick={handleRunOutboxWorker}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A8A] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
                  >
                    <Send className="h-3.5 w-3.5" aria-hidden="true" />
                    Run Outbox Worker
                  </button>
                </div>
              </div>

              {lastWorkerSummary && (
                <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                  {lastWorkerSummary}
                </div>
              )}

              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="pb-2 pr-3 font-medium">Channel &amp; Event</th>
                      <th className="pb-2 pr-3 font-medium">Recipient</th>
                      <th className="pb-2 pr-3 font-medium">Retries / Backoff</th>
                      <th className="pb-2 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {outbox.map((item) => (
                      <tr key={item.id}>
                        <td className="py-2.5 pr-3">
                          <div className="font-mono font-semibold text-slate-900">
                            {item.channel}
                          </div>
                          <div className="text-slate-500">{item.eventType}</div>
                        </td>
                        <td className="py-2.5 pr-3">
                          <div className="font-mono text-slate-800">{item.recipient}</div>
                          <div className="max-w-[190px] truncate text-slate-500">{item.body}</div>
                        </td>
                        <td className="py-2.5 pr-3 tabular-nums text-slate-600 whitespace-nowrap">
                          {item.retryCount}/5
                          {item.nextBackoffSeconds > 0 && (
                            <div className="text-[11px] text-amber-700">
                              +{item.nextBackoffSeconds}s backoff
                            </div>
                          )}
                        </td>
                        <td className="py-2.5 min-w-[110px]">
                          <div
                            className={`font-semibold ${
                              item.status === 'SENT'
                                ? 'text-emerald-700'
                                : item.status === 'FAILED'
                                  ? 'text-red-700'
                                  : 'text-[#1E3A8A]'
                            }`}
                          >
                            {item.status}
                          </div>
                          {item.providerMessageId && (
                            <div className="font-mono text-[11px] text-slate-500 whitespace-nowrap">
                              {item.providerMessageId}
                            </div>
                          )}
                          {item.errorMessage && (
                            <div className="max-w-[150px] truncate text-[11px] text-amber-700">
                              {item.errorMessage}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          {/* Batch Report Cards Celery Task */}
          <div className="rounded-lg border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Batch Report Card PDF Task (generate_batch_report_cards)
                </h3>
                <p className="mt-0.5 text-xs text-slate-500">
                  Renders white-labeled Arabic RTL or English LTR WeasyPrint PDFs into tenant
                  MEDIA_ROOT and records SHA-256 checksums in media_assets.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Select section for batch report cards"
                  value={selectedSection}
                  onChange={(e) => setSelectedSection(e.target.value)}
                  className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-800"
                >
                  {Object.keys(SECTION_ROSTERS).map((sec) => (
                    <option key={sec} value={sec}>
                      {sec}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Select report card language"
                  value={selectedLang}
                  onChange={(e) => setSelectedLang(e.target.value as 'ar' | 'en')}
                  className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-800"
                >
                  <option value="ar">Arabic RTL (ar)</option>
                  <option value="en">English LTR (en)</option>
                </select>
                <button
                  type="button"
                  onClick={handleGenerateBatchPdfs}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#0D9488] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#0D9488]/90"
                >
                  <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                  Generate Batch PDFs
                </button>
              </div>
            </div>

            {batchResult && (
              <div className="mt-4 overflow-x-auto border-t border-slate-200 pt-4">
                <div className="mb-2 text-xs text-slate-600 tabular-nums">
                  Generated <span className="font-semibold text-slate-900">{batchResult.generatedCount}</span>{' '}
                  PDFs ({batchResult.totalSizeKb} KB total) for {batchResult.sectionName} ·{' '}
                  {batchResult.lang.toUpperCase()}
                </div>
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="pb-2 pr-3 font-medium">Student</th>
                      <th className="pb-2 pr-3 font-medium">Confined Media Path</th>
                      <th className="pb-2 pr-3 font-medium">Size</th>
                      <th className="pb-2 font-medium">SHA-256 Prefix</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {batchResult.files.map((f) => (
                      <tr key={f.studentId}>
                        <td className="py-2 pr-3 font-medium text-slate-900">
                          {f.studentName}{' '}
                          <span className="font-mono text-slate-500">({f.admissionNo})</span>
                        </td>
                        <td className="py-2 pr-3 font-mono text-slate-700">{f.publicUrl}</td>
                        <td className="py-2 pr-3 tabular-nums text-slate-600">{f.sizeKb} KB</td>
                        <td className="py-2 font-mono text-slate-600">{f.checksumPrefix}…</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: EDGE-TO-CLOUD SYNC */}
      {activeTab === 'edge-sync' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Local Campus Edge Queue */}
            <div className="rounded-lg border border-slate-200 bg-white p-5 lg:col-span-7">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Campus Edge Outbox (campus-01-edge · Prefix EDGE1)
                  </h3>
                  <p className="text-xs text-slate-500 tabular-nums">
                    Watermark last_pulled_seq: {lastPulledSeq} · Re-pushing tests idempotent
                    deduplication
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={handleQueueOfflineReceipt}
                    className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    + Offline Receipt
                  </button>
                  <button
                    type="button"
                    onClick={handleResetEdgeSync}
                    className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Reset
                  </button>
                  <button
                    type="button"
                    onClick={handlePushEdgeSync}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A8A] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
                  >
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                    POST /api/v1/sync/push
                  </button>
                </div>
              </div>

              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="pb-2 pr-3 font-medium">Seq</th>
                      <th className="pb-2 pr-3 font-medium">Entity Table</th>
                      <th className="pb-2 pr-3 font-medium">Operation &amp; Payload Summary</th>
                      <th className="pb-2 font-medium">Cloud State</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {edgeQueue.map((ev) => {
                      const alreadySynced = cloudState.processedEventIds.includes(ev.eventId);
                      return (
                        <tr key={ev.eventId}>
                          <td className="py-2.5 pr-3 font-mono tabular-nums text-slate-600">
                            #{ev.seqNo}
                          </td>
                          <td className="py-2.5 pr-3 font-mono font-medium text-slate-900">
                            {ev.entityTable}
                          </td>
                          <td className="py-2.5 pr-3">
                            <span className="font-mono font-semibold text-[#1E3A8A]">
                              {ev.operation}
                            </span>{' '}
                            <span className="text-slate-700">{ev.summary}</span>
                          </td>
                          <td className="py-2.5 font-medium">
                            {alreadySynced ? (
                              <span className="text-emerald-700">Synced (Idempotent)</span>
                            ) : (
                              <span className="text-amber-700">Pending Push</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Cloud Sync Response & Delta Pull */}
            <div className="rounded-lg border border-slate-200 bg-white p-5 lg:col-span-5 space-y-4">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Cloud Ingestion &amp; Conflict Resolution Result
                </h3>
                <p className="text-xs text-slate-500">
                  Bearer token verified via SHA-256 against edge_sync_nodes.sync_token_hash.
                </p>
              </div>

              {!lastPushResult ? (
                <div className="rounded-md border border-dashed border-slate-200 p-4 text-xs text-slate-500">
                  Click <span className="font-medium text-slate-800">POST /api/v1/sync/push</span>{' '}
                  to ingest offline events, trigger LWW conflict resolution against Cloud{' '}
                  <span className="font-mono">EXCUSED</span> attendance, and pull Cloud delta
                  events. Click a second time to verify idempotent replay skipping.
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="grid grid-cols-3 gap-2 text-center">
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                      <div className="text-[11px] text-slate-500">Accepted</div>
                      <div className="text-lg font-semibold text-emerald-700 tabular-nums">
                        {lastPushResult.acceptedEventIds.length}
                      </div>
                    </div>
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                      <div className="text-[11px] text-slate-500">Duplicates</div>
                      <div className="text-lg font-semibold text-[#1E3A8A] tabular-nums">
                        {lastPushResult.duplicateEventIds.length}
                      </div>
                    </div>
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5">
                      <div className="text-[11px] text-slate-500">Delta Pulled</div>
                      <div className="text-lg font-semibold text-[#0D9488] tabular-nums">
                        {lastPushResult.serverEvents.length}
                      </div>
                    </div>
                  </div>

                  {lastPushResult.conflictsResolved.length > 0 && (
                    <div className="rounded-md border border-amber-200 bg-amber-50/70 p-3 space-y-1.5">
                      <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-900">
                        <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                        Deterministic Conflicts Resolved
                      </div>
                      {lastPushResult.conflictsResolved.map((c) => (
                        <div key={c.eventId} className="text-xs text-amber-800">
                          <span className="font-mono font-semibold">{c.strategy}</span>:{' '}
                          {c.detail}
                        </div>
                      ))}
                    </div>
                  )}

                  <div>
                    <div className="text-xs font-semibold text-slate-800">
                      Returned Cloud Delta (server_events · new watermark:{' '}
                      <span className="font-mono">{lastPushResult.newLastPulledSeq}</span>)
                    </div>
                    {lastPushResult.serverEvents.length === 0 ? (
                      <div className="mt-1 text-xs text-slate-500">
                        Up to date — no new remote events since seq {lastPushResult.newLastPulledSeq}.
                      </div>
                    ) : (
                      <ul className="mt-2 space-y-1.5">
                        {lastPushResult.serverEvents.map((sev) => (
                          <li
                            key={sev.eventId}
                            className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
                          >
                            <div className="flex items-center justify-between font-mono text-[11px] text-slate-500">
                              <span>
                                seq #{sev.seqNo} · {sev.entityTable}
                              </span>
                              <span>origin: {sev.originNodeId}</span>
                            </div>
                            <div className="mt-0.5 text-slate-800">{sev.summary}</div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: S3 / CLOUDFLARE R2 OFF-SITE BACKUP MIRROR */}
      {activeTab === 'offsite-mirror' && (
        <div className="space-y-6">
          <div className="rounded-lg border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Off-Site Encrypted Mirror (offsite_s3_r2_sync.py)
                </h3>
                <p className="mt-0.5 text-xs text-slate-500">
                  Nightly Celery Beat task (03:30 UTC) mirrors AES-256 pg_dump archives to
                  s3://school-erp-backups-r2 and prunes locally expired GFS keys.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={pruneRemote}
                    onChange={(e) => setPruneRemote(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-[#1E3A8A]"
                  />
                  Prune expired remote keys
                </label>
                <label className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={dryRun}
                    onChange={(e) => setDryRun(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-[#1E3A8A]"
                  />
                  Dry run
                </label>
                <button
                  type="button"
                  onClick={handleAddLocalSnapshot}
                  className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  + Local Snapshot
                </button>
                <button
                  type="button"
                  onClick={handleResetMirror}
                  className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Reset
                </button>
                <button
                  type="button"
                  onClick={handleRunOffsiteMirror}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A8A] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
                >
                  <CloudUpload className="h-3.5 w-3.5" aria-hidden="true" />
                  Run S3/R2 Mirror
                </button>
              </div>
            </div>

            {lastMirrorResult && (
              <div className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-200 pt-4 sm:grid-cols-4">
                <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[11px] text-slate-500">
                    {lastMirrorResult.dryRun ? 'Would Upload' : 'Uploaded'}
                  </div>
                  <div className="text-lg font-semibold text-emerald-700 tabular-nums">
                    {lastMirrorResult.uploadedKeys.length}
                  </div>
                </div>
                <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[11px] text-slate-500">Already Synced</div>
                  <div className="text-lg font-semibold text-slate-800 tabular-nums">
                    {lastMirrorResult.skippedKeys.length}
                  </div>
                </div>
                <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[11px] text-slate-500">
                    {lastMirrorResult.dryRun ? 'Would Prune' : 'Pruned Remote'}
                  </div>
                  <div className="text-lg font-semibold text-amber-700 tabular-nums">
                    {lastMirrorResult.prunedRemoteKeys.length}
                  </div>
                </div>
                <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[11px] text-slate-500">Remote Bucket Size</div>
                  <div className="text-lg font-semibold text-[#1E3A8A] tabular-nums">
                    {lastMirrorResult.totalRemoteMb.toFixed(1)} MB
                  </div>
                </div>
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-lg border border-slate-200 bg-white p-5">
              <h4 className="text-sm font-semibold text-slate-900">
                Local VPS BACKUP_ROOT ({localBackups.length} encrypted archives)
              </h4>
              <ul className="mt-3 divide-y divide-slate-100 text-xs">
                {localBackups.map((obj) => (
                  <li key={obj.key} className="flex items-center justify-between gap-3 py-2">
                    <span className="truncate font-mono text-slate-800">{obj.key}</span>
                    <span className="shrink-0 tabular-nums text-slate-500">
                      {obj.sizeMb.toFixed(1)} MB
                    </span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-5">
              <h4 className="text-sm font-semibold text-slate-900">
                Remote Bucket s3://school-erp-backups-r2 ({remoteBackups.length} objects)
              </h4>
              <ul className="mt-3 divide-y divide-slate-100 text-xs">
                {remoteBackups.map((obj) => {
                  const isStale = !localBackups.some((l) => l.key === obj.key);
                  return (
                    <li key={obj.key} className="flex items-center justify-between gap-3 py-2">
                      <span
                        className={`truncate font-mono ${
                          isStale ? 'text-amber-700' : 'text-slate-800'
                        }`}
                      >
                        {obj.key}
                        {isStale ? ' (expired locally)' : ''}
                      </span>
                      <span className="shrink-0 tabular-nums text-slate-500">
                        {obj.sizeMb.toFixed(1)} MB
                      </span>
                    </li>
                  );
                })}
              </ul>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
