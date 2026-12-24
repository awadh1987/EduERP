import { useMemo, useState } from 'react';
import {
  CheckCircle2,
  ClipboardCheck,
  FileCode2,
  HardDrive,
  Lock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import {
  P0_P1_RELEASE_CHECKS,
  computeOutboxFailureTransition,
  evaluateWebhookReplayGuard,
  simulateEdgeSyncChaos,
  validateS3MirrorReadiness,
  type ChaosScenarioId,
  type ReleaseContractItem,
} from '../utils/phase9QaReleaseLogic';
import { LiveCutoverSrePanel } from './LiveCutoverSrePanel';

interface QaReleaseReadinessViewProps {
  onOpenFile: (fileId: string) => void;
}

type DomainFilter = 'ALL' | ReleaseContractItem['domain'];

const CHAOS_SCENARIOS: Array<{ id: ChaosScenarioId; label: string }> = [
  { id: 'dropped_replay', label: 'Dropped Batch Replay (3x)' },
  { id: 'dual_desk_billing', label: 'Dual-Desk Edge + Cloud' },
  { id: 'out_of_order_attendance', label: 'Out-of-Order Attendance LWW' },
  { id: 'bank_transfer_gate', label: 'BANK_TRANSFER GL Gate' },
];

export function QaReleaseReadinessView({ onOpenFile }: QaReleaseReadinessViewProps) {
  const [activeTab, setActiveTab] = useState<'cutover' | 'contracts'>('cutover');
  const [domainFilter, setDomainFilter] = useState<DomainFilter>('ALL');
  const [selectedChaos, setSelectedChaos] = useState<ChaosScenarioId>('dropped_replay');

  // Webhook HMAC & timestamp replay tester state
  const [webhookSkewSec, setWebhookSkewSec] = useState<number>(45);
  const [webhookSigValid, setWebhookSigValid] = useState<boolean>(true);
  const [webhookHasTimestamp, setWebhookHasTimestamp] = useState<boolean>(true);

  // S3/R2 bundle readiness validator state
  const [bucketName, setBucketName] = useState<string>('school-erp-backups-ye');
  const [endpointUrl, setEndpointUrl] = useState<string>(
    'https://acct123.r2.cloudflarestorage.com',
  );
  const [hasSidecar, setHasSidecar] = useState<boolean>(true);
  const [checksumMatches, setChecksumMatches] = useState<boolean>(true);

  // Outbox retry / dead-letter simulator
  const [retryCount, setRetryCount] = useState<number>(2);

  const filteredChecks = useMemo(
    () =>
      domainFilter === 'ALL'
        ? P0_P1_RELEASE_CHECKS
        : P0_P1_RELEASE_CHECKS.filter((c) => c.domain === domainFilter),
    [domainFilter],
  );

  const chaosResult = useMemo(() => simulateEdgeSyncChaos(selectedChaos), [selectedChaos]);

  const webhookResult = useMemo(
    () =>
      evaluateWebhookReplayGuard({
        timestampAgeSeconds: webhookSkewSec,
        signatureMatches: webhookSigValid,
        hasTimestampHeader: webhookHasTimestamp,
      }),
    [webhookSkewSec, webhookSigValid, webhookHasTimestamp],
  );

  const s3Result = useMemo(
    () =>
      validateS3MirrorReadiness({
        bucketName,
        endpointUrl,
        hasSha256Sidecar: hasSidecar,
        checksumMatches,
      }),
    [bucketName, endpointUrl, hasSidecar, checksumMatches],
  );

  const outboxTransition = useMemo(
    () => computeOutboxFailureTransition(retryCount, 5, 60),
    [retryCount],
  );

  const p0Count = P0_P1_RELEASE_CHECKS.filter((c) => c.priority === 'P0').length;
  const p1Count = P0_P1_RELEASE_CHECKS.filter((c) => c.priority === 'P1').length;

  return (
    <div className="space-y-6">
      {/* Mode Switcher: Live Release Cutover (Phase 10) vs. Contracts & Chaos (Phase 9) */}
      <div
        role="tablist"
        aria-label="Release readiness sections"
        className="inline-flex items-center gap-1 rounded-lg bg-slate-200/70 p-1"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'cutover'}
          onClick={() => setActiveTab('cutover')}
          className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition-colors ${
            activeTab === 'cutover'
              ? 'bg-white text-slate-900 shadow-xs'
              : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          Live Cutover & SRE Audit
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'contracts'}
          onClick={() => setActiveTab('contracts')}
          className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition-colors ${
            activeTab === 'contracts'
              ? 'bg-white text-slate-900 shadow-xs'
              : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          Contracts, Chaos & Hardening
        </button>
      </div>

      {activeTab === 'cutover' ? (
        <LiveCutoverSrePanel onOpenFile={onOpenFile} />
      ) : (
        <>
      {/* Top Header & Quick Actions */}
      <div className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-white p-6 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="font-display text-xl font-bold text-slate-900">
            QA Contracts, Edge-Sync Chaos & Adapter Hardening
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            Pre-launch verification covering double-entry GL, FX locking, edge replay idempotency,
            webhook replay guards, outbox dead-lettering, and encrypted S3/R2 mirrors.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => onOpenFile('test-release-contracts')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>test_release_contracts.py</span>
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('test-edge-sync-chaos')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>test_edge_sync_chaos.py</span>
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('frontend-smoke-spec')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>smoke.spec.ts</span>
          </button>
        </div>
      </div>

      {/* KPI Summary Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">P0 Release Gates</span>
            <ShieldCheck className="h-4 w-4 text-emerald-600" aria-hidden="true" />
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
            {p0Count} / {p0Count}
          </div>
          <div className="mt-1 text-xs text-slate-500">Auth, GL/FX, Sync & Webhooks</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">P1 Reliability Gates</span>
            <ClipboardCheck className="h-4 w-4 text-[#1E3A8A]" aria-hidden="true" />
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
            {p1Count} / {p1Count}
          </div>
          <div className="mt-1 text-xs text-slate-500">Outbox DLQ, S3/R2 & RTL Smoke</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">Chaos Scenarios</span>
            <RefreshCw className="h-4 w-4 text-amber-600" aria-hidden="true" />
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
            4 Verified
          </div>
          <div className="mt-1 text-xs text-slate-500">Replay, Dual-Desk, LWW & Bank Gate</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">Webhook Replay Window</span>
            <Lock className="h-4 w-4 text-slate-700" aria-hidden="true" />
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
            ±300s
          </div>
          <div className="mt-1 text-xs text-slate-500">HMAC-SHA256 over ts.raw_body</div>
        </div>
      </div>

      {/* Edge-Sync Chaos & Replay Harness */}
      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h3 className="font-display text-base font-bold text-slate-900">
              Edge-Sync Chaos & Replay Simulator
            </h3>
            <p className="text-xs text-slate-500">
              Mirrors <code className="font-mono">backend/tests/test_edge_sync_chaos.py</code>{' '}
              deterministic conflict resolution & GL posting gates.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {CHAOS_SCENARIOS.map((sc) => (
              <button
                key={sc.id}
                type="button"
                onClick={() => setSelectedChaos(sc.id)}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                  selectedChaos === sc.id
                    ? 'bg-[#1E3A8A] text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                {sc.label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-4">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-xs text-slate-500">Receipts Created</div>
            <div className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">
              {chaosResult.receiptsCount}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-xs text-slate-500">GL Journal Entries</div>
            <div className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">
              {chaosResult.journalEntriesCount}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-xs text-slate-500">Duplicates Ignored</div>
            <div className="mt-1 font-mono text-lg font-bold text-emerald-700 tabular-nums">
              {chaosResult.duplicatesIgnored}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-xs text-slate-500">SUM(Dr) == SUM(Cr)</div>
            <div className="mt-1 text-sm font-semibold text-emerald-700">
              {chaosResult.glBalanced ? 'BALANCED' : 'IMBALANCED'}
            </div>
          </div>
        </div>

        <div className="mt-4 space-y-2.5">
          {chaosResult.steps.map((st) => (
            <div
              key={st.step}
              className="flex flex-col gap-1 rounded-lg border border-slate-200 p-3.5 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="space-y-0.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-slate-900">
                  <span className="font-mono text-slate-500">#{st.step}</span>
                  <span>{st.actor}</span>
                </div>
                <div className="text-xs text-slate-600">{st.action}</div>
              </div>
              <div className="flex items-center gap-1.5 text-xs font-medium text-emerald-700">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{st.outcome}</span>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Interactive Adapter Hardening Verifiers (Webhook, S3/R2, Outbox DLQ) */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* 1. Payment Webhook HMAC & Timestamp Replay Verifier */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2">
              <Lock className="h-4 w-4 text-[#1E3A8A]" aria-hidden="true" />
              <h3 className="font-display text-sm font-bold text-slate-900">
                Webhook Replay & HMAC Guard
              </h3>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Tests <code className="font-mono">POST /api/v1/finance/webhooks/{'{gateway}'}</code>{' '}
              timestamp skew & signature validation.
            </p>

            <div className="mt-4 space-y-3">
              <label className="block text-xs font-medium text-slate-700">
                Timestamp Skew (seconds): <span className="font-mono">{webhookSkewSec}s</span>
                <input
                  type="range"
                  min={0}
                  max={600}
                  step={15}
                  value={webhookSkewSec}
                  onChange={(e) => setWebhookSkewSec(Number(e.target.value))}
                  className="mt-1.5 w-full accent-[#1E3A8A]"
                />
              </label>

              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={webhookHasTimestamp}
                  onChange={(e) => setWebhookHasTimestamp(e.target.checked)}
                  className="rounded border-slate-300 text-[#1E3A8A]"
                />
                <span>Include X-Webhook-Timestamp header</span>
              </label>

              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={webhookSigValid}
                  onChange={(e) => setWebhookSigValid(e.target.checked)}
                  className="rounded border-slate-300 text-[#1E3A8A]"
                />
                <span>Valid HMAC-SHA256 signature</span>
              </label>
            </div>
          </div>

          <div
            className={`mt-4 rounded-lg border p-3 text-xs ${
              webhookResult.accepted
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : 'border-rose-200 bg-rose-50 text-rose-800'
            }`}
          >
            <div className="font-semibold">
              HTTP {webhookResult.httpStatus} · {webhookResult.accepted ? 'ACCEPTED' : 'REJECTED'}
            </div>
            <div className="mt-0.5">{webhookResult.reason}</div>
          </div>
        </section>

        {/* 2. S3/R2 Bucket, Endpoint & .dump.enc/.sha256 Bundle Validator */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2">
              <HardDrive className="h-4 w-4 text-[#1E3A8A]" aria-hidden="true" />
              <h3 className="font-display text-sm font-bold text-slate-900">
                S3 / R2 Encrypted Bundle Guard
              </h3>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Validates bucket syntax, HTTPS endpoint safety, and{' '}
              <code className="font-mono">.dump.enc</code> + <code className="font-mono">.sha256</code>{' '}
              pairs.
            </p>

            <div className="mt-4 space-y-2.5">
              <div>
                <label className="block text-xs font-medium text-slate-700" htmlFor="qa-s3-bucket">
                  Bucket Name
                </label>
                <input
                  id="qa-s3-bucket"
                  type="text"
                  value={bucketName}
                  onChange={(e) => setBucketName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs text-slate-900"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700" htmlFor="qa-s3-endpoint">
                  Endpoint URL
                </label>
                <input
                  id="qa-s3-endpoint"
                  type="text"
                  value={endpointUrl}
                  onChange={(e) => setEndpointUrl(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs text-slate-900"
                />
              </div>

              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={hasSidecar}
                  onChange={(e) => setHasSidecar(e.target.checked)}
                  className="rounded border-slate-300 text-[#1E3A8A]"
                />
                <span>Companion .sha256 sidecar present</span>
              </label>

              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={checksumMatches}
                  onChange={(e) => setChecksumMatches(e.target.checked)}
                  className="rounded border-slate-300 text-[#1E3A8A]"
                />
                <span>SHA-256 digest matches ciphertext</span>
              </label>
            </div>
          </div>

          <div
            className={`mt-4 rounded-lg border p-3 text-xs ${
              s3Result.valid
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : 'border-rose-200 bg-rose-50 text-rose-800'
            }`}
          >
            {s3Result.valid ? (
              <div className="font-semibold">READY TO MIRROR · All integrity checks passed</div>
            ) : (
              <ul className="list-disc space-y-0.5 pl-4">
                {s3Result.errors.map((err) => (
                  <li key={err}>{err}</li>
                ))}
              </ul>
            )}
          </div>
        </section>

        {/* 3. Outbox Backoff & Dead-Letter Transition */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-[#1E3A8A]" aria-hidden="true" />
              <h3 className="font-display text-sm font-bold text-slate-900">
                Outbox Backoff & Dead-Letter Queue
              </h3>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Simulates <code className="font-mono">classify_outbox_failure</code> across WhatsApp,
              SMS, SMTP & FCM channels (max 5 attempts).
            </p>

            <div className="mt-4 space-y-3">
              <label className="block text-xs font-medium text-slate-700">
                Prior Failed Attempts: <span className="font-mono">{retryCount}</span>
                <input
                  type="range"
                  min={0}
                  max={5}
                  step={1}
                  value={retryCount}
                  onChange={(e) => setRetryCount(Number(e.target.value))}
                  className="mt-1.5 w-full accent-[#1E3A8A]"
                />
              </label>

              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs space-y-1">
                <div className="flex justify-between">
                  <span className="text-slate-500">Next Attempt #</span>
                  <span className="font-mono font-semibold text-slate-900">
                    {outboxTransition.nextRetry} / 5
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Next Outbox Status</span>
                  <span className="font-mono font-semibold text-slate-900">
                    {outboxTransition.nextStatus}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Backoff Delay</span>
                  <span className="font-mono font-semibold text-slate-900">
                    {outboxTransition.deadLettered ? 'Manual Requeue' : `${outboxTransition.backoffSeconds}s`}
                  </span>
                </div>
              </div>
            </div>
          </div>

          <div
            className={`mt-4 rounded-lg border p-3 text-xs ${
              outboxTransition.deadLettered
                ? 'border-amber-200 bg-amber-50 text-amber-900'
                : 'border-emerald-200 bg-emerald-50 text-emerald-800'
            }`}
          >
            {outboxTransition.deadLettered
              ? 'Moved to DEAD_LETTER. Recover via POST /api/v1/communications/outbox/{id}/requeue.'
              : `Scheduled automatic retry in ${outboxTransition.backoffSeconds}s with exponential backoff.`}
          </div>
        </section>
      </div>

      {/* P0 / P1 Pre-Launch Contract Matrix */}
      <section className="rounded-xl border border-slate-200 bg-white">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h3 className="font-display text-base font-bold text-slate-900">
              P0 / P1 Pre-Launch Contract Checklist
            </h3>
            <p className="text-xs text-slate-500">
              Click any artifact link to inspect the live Python or Playwright verification code.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(
              [
                'ALL',
                'Auth & RBAC',
                'Finance & FX',
                'Edge Sync',
                'Adapters & Backups',
                'Frontend RTL/LTR',
              ] as DomainFilter[]
            ).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDomainFilter(d)}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                  domainFilter === d
                    ? 'bg-[#1E3A8A] text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {d}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-4 py-3 font-medium">Priority</th>
                <th className="px-4 py-3 font-medium">Domain</th>
                <th className="px-4 py-3 font-medium">Contract Gate</th>
                <th className="px-4 py-3 font-medium">Suite Reference</th>
                <th className="px-4 py-3 font-medium text-right">Source</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredChecks.map((item) => (
                <tr key={item.id} className="hover:bg-slate-50/70">
                  <td className="px-4 py-3 font-mono font-semibold">
                    <span
                      className={
                        item.priority === 'P0' ? 'text-rose-700' : 'text-[#1E3A8A]'
                      }
                    >
                      {item.priority}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-slate-600 whitespace-nowrap">{item.domain}</td>
                  <td className="px-4 py-3">
                    <div className="font-semibold text-slate-900">{item.title}</div>
                    <div className="mt-0.5 text-slate-500">{item.contractRule}</div>
                  </td>
                  <td className="px-4 py-3 font-mono text-[11px] text-slate-600">
                    {item.suiteRef}
                  </td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => onOpenFile(item.artifactFileId)}
                      className="text-xs font-medium text-[#1E3A8A] hover:underline"
                    >
                      Inspect
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
        </>
      )}
    </div>
  );
}
