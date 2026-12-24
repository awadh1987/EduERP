import { useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  DatabaseBackup,
  FileCode2,
  Rocket,
  ShieldCheck,
} from 'lucide-react';
import {
  PILOT_CUTOVER_COHORT,
  RELEASE_GATE_PIPELINE,
  evaluateRestoreDrillParity,
  evaluateRollbackDecision,
} from '../utils/phase10CutoverLogic';

interface LiveCutoverSrePanelProps {
  onOpenFile: (fileId: string) => void;
}

export function LiveCutoverSrePanel({ onOpenFile }: LiveCutoverSrePanelProps) {
  // Staging Restore Drill Parity Simulator
  const [restoredStudents, setRestoredStudents] = useState<number>(420);
  const [restoredInvoices, setRestoredInvoices] = useState<number>(840);
  const [restoredJournalLines, setRestoredJournalLines] = useState<number>(2520);
  const [trialCredit, setTrialCredit] = useState<number>(75538000);

  // Post-Cutover Rollback Trigger & Health Simulator
  const [glImbalance, setGlImbalance] = useState<number>(0);
  const [p95LatencyMs, setP95LatencyMs] = useState<number>(64);
  const [edgeLagMin, setEdgeLagMin] = useState<number>(4);
  const [deadLetters, setDeadLetters] = useState<number>(0);
  const [crossTenantMismatch, setCrossTenantMismatch] = useState<boolean>(false);
  const [auditTriggerEnabled, setAuditTriggerEnabled] = useState<boolean>(true);

  const restoreResult = useMemo(
    () =>
      evaluateRestoreDrillParity(
        { students: 420, studentInvoices: 840, journalLines: 2520 },
        {
          students: restoredStudents,
          studentInvoices: restoredInvoices,
          journalLines: restoredJournalLines,
        },
        75538000,
        trialCredit,
      ),
    [restoredStudents, restoredInvoices, restoredJournalLines, trialCredit],
  );

  const rollbackResult = useMemo(
    () =>
      evaluateRollbackDecision({
        glImbalance,
        crossTenantMismatch,
        p95CrudLatencyMs: p95LatencyMs,
        auditImmutableTriggerEnabled: auditTriggerEnabled,
        edgeHeartbeatLagMinutes: edgeLagMin,
        outboxDeadLetters: deadLetters,
      }),
    [
      glImbalance,
      crossTenantMismatch,
      p95LatencyMs,
      auditTriggerEnabled,
      edgeLagMin,
      deadLetters,
    ],
  );

  return (
    <div className="space-y-6">
      {/* Phase 10 Artifact Quick-Inspect Header */}
      <div className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-white p-6 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="font-display text-xl font-bold text-slate-900">
            Live Release Cutover, Restore Drill & Post-Cutover SRE Audit
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            Automated release gates, isolated staging restore verification, 72-hour legacy standby
            controls, and strictly read-only post-cutover health auditing.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => onOpenFile('verify-release-gates-sh')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>verify_release_gates.sh</span>
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('live-cutover-runbook-md')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>10_LIVE_RELEASE_CUTOVER_RUNBOOK.md</span>
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('post-cutover-audit-py')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>post_cutover_audit.py</span>
          </button>
        </div>
      </div>

      {/* Pilot Cutover Cohort (Private K-12 & Public / Hybrid Edge) */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {PILOT_CUTOVER_COHORT.map((pilot) => (
          <section
            key={pilot.slug}
            className="rounded-xl border border-slate-200 bg-white p-5 space-y-3"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <Rocket className="h-4 w-4 text-[#1E3A8A]" aria-hidden="true" />
                  <h3 className="font-display text-sm font-bold text-slate-900">
                    {pilot.nameEn}
                  </h3>
                </div>
                <p className="mt-0.5 text-xs text-slate-500" dir="rtl">
                  {pilot.nameAr}
                </p>
              </div>
              <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                {pilot.sector} · {pilot.mode}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs">
              <div>
                <div className="text-slate-500">Tenant Slug</div>
                <div className="mt-0.5 font-mono font-semibold text-slate-900">{pilot.slug}</div>
              </div>
              <div>
                <div className="text-slate-500">DNS Target</div>
                <div className="mt-0.5 font-mono font-semibold text-slate-900 truncate">
                  {pilot.domain}
                </div>
              </div>
              <div>
                <div className="text-slate-500">Academic Year & FX</div>
                <div className="mt-0.5 font-medium text-slate-800">
                  {pilot.academicYear} · {pilot.fxPolicy}
                </div>
              </div>
              <div>
                <div className="text-slate-500">Pilot Scope</div>
                <div className="mt-0.5 font-medium text-slate-800">{pilot.seedHighlights}</div>
              </div>
            </div>
          </section>
        ))}
      </div>

      {/* Interactive Staging Restore Drill & Post-Cutover Rollback Evaluator */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Staging Restore Drill Parity Check */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2">
              <DatabaseBackup className="h-4 w-4 text-[#1E3A8A]" aria-hidden="true" />
              <h3 className="font-display text-sm font-bold text-slate-900">
                Isolated Staging Restore-Drill Parity Check
              </h3>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Verifies decrypted AES-256 staging restore matches source row counts (420 / 840 /
              2,520) and Trial Balance Debit = Credit (75,538,000 YER).
            </p>

            <div className="mt-4 grid grid-cols-2 gap-3">
              <label className="text-xs font-medium text-slate-700">
                Restored students
                <input
                  type="number"
                  value={restoredStudents}
                  onChange={(e) => setRestoredStudents(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs text-slate-900"
                />
              </label>
              <label className="text-xs font-medium text-slate-700">
                Restored student_invoices
                <input
                  type="number"
                  value={restoredInvoices}
                  onChange={(e) => setRestoredInvoices(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs text-slate-900"
                />
              </label>
              <label className="text-xs font-medium text-slate-700">
                Restored journal_lines
                <input
                  type="number"
                  value={restoredJournalLines}
                  onChange={(e) => setRestoredJournalLines(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs text-slate-900"
                />
              </label>
              <label className="text-xs font-medium text-slate-700">
                Trial Balance Credit (YER)
                <input
                  type="number"
                  value={trialCredit}
                  onChange={(e) => setTrialCredit(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs text-slate-900"
                />
              </label>
            </div>
          </div>

          <div
            className={`mt-4 rounded-lg border p-3 text-xs ${
              restoreResult.readyForCutover
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : 'border-rose-200 bg-rose-50 text-rose-800'
            }`}
          >
            {restoreResult.readyForCutover ? (
              <div className="flex items-center gap-1.5 font-semibold">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>RESTORE DRILL PASSED · 100% Row Parity & Balanced Trial Balance (0.00)</span>
              </div>
            ) : (
              <div className="space-y-1">
                <div className="font-semibold">HOLD CUTOVER · Restore Parity Failed</div>
                {restoreResult.mismatches.map((m) => (
                  <div key={m}>• {m}</div>
                ))}
                {!restoreResult.trialBalanceBalanced && (
                  <div>• Trial Balance imbalance: {restoreResult.imbalance} YER</div>
                )}
              </div>
            )}
          </div>
        </section>

        {/* Post-Cutover Audit & Rollback Trigger Evaluator */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-[#1E3A8A]" aria-hidden="true" />
              <h3 className="font-display text-sm font-bold text-slate-900">
                Post-Cutover Audit & Rollback Trigger Simulator
              </h3>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Mirrors <code className="font-mono">post_cutover_audit.py</code> 72-hour standby
              thresholds (GL balance, isolation, P95 ≤ 200ms, Edge lag ≤ 15m).
            </p>

            <div className="mt-4 space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <label className="text-xs font-medium text-slate-700">
                  P95 CRUD Latency: <span className="font-mono">{p95LatencyMs}ms</span>
                  <input
                    type="range"
                    min={20}
                    max={350}
                    step={10}
                    value={p95LatencyMs}
                    onChange={(e) => setP95LatencyMs(Number(e.target.value))}
                    className="mt-1 w-full accent-[#1E3A8A]"
                  />
                </label>

                <label className="text-xs font-medium text-slate-700">
                  Edge Heartbeat Lag: <span className="font-mono">{edgeLagMin}m</span>
                  <input
                    type="range"
                    min={0}
                    max={45}
                    step={1}
                    value={edgeLagMin}
                    onChange={(e) => setEdgeLagMin(Number(e.target.value))}
                    className="mt-1 w-full accent-[#1E3A8A]"
                  />
                </label>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <label className="text-xs font-medium text-slate-700">
                  GL Imbalance (YER)
                  <input
                    type="number"
                    value={glImbalance}
                    onChange={(e) => setGlImbalance(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs text-slate-900"
                  />
                </label>
                <label className="text-xs font-medium text-slate-700">
                  Outbox Dead Letters
                  <input
                    type="number"
                    min={0}
                    value={deadLetters}
                    onChange={(e) => setDeadLetters(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs text-slate-900"
                  />
                </label>
              </div>

              <div className="flex flex-wrap gap-4 pt-1">
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={auditTriggerEnabled}
                    onChange={(e) => setAuditTriggerEnabled(e.target.checked)}
                    className="rounded border-slate-300 text-[#1E3A8A]"
                  />
                  <span>trg_audit_logs_immutable enabled</span>
                </label>
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={crossTenantMismatch}
                    onChange={(e) => setCrossTenantMismatch(e.target.checked)}
                    className="rounded border-slate-300 text-[#1E3A8A]"
                  />
                  <span>Simulate routing mismatch</span>
                </label>
              </div>
            </div>
          </div>

          <div
            className={`mt-4 rounded-lg border p-3 text-xs ${
              rollbackResult.status === 'HEALTHY'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : rollbackResult.status === 'WARNING'
                  ? 'border-amber-200 bg-amber-50 text-amber-900'
                  : 'border-rose-200 bg-rose-50 text-rose-800'
            }`}
          >
            <div className="flex items-center gap-1.5 font-semibold">
              {rollbackResult.status === 'HEALTHY' ? (
                <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
              )}
              <span>POST-CUTOVER STATUS: {rollbackResult.status}</span>
            </div>
            {rollbackResult.rollbackTriggers.map((t) => (
              <div key={t} className="mt-1 font-medium">
                !! {t}
              </div>
            ))}
            {rollbackResult.warnings.map((w) => (
              <div key={w} className="mt-1">
                ! {w}
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* Automated Release Gate Pipeline Table */}
      <section className="rounded-xl border border-slate-200 bg-white">
        <div className="border-b border-slate-200 p-5">
          <h3 className="font-display text-base font-bold text-slate-900">
            Automated Pre-Release & Post-Cutover Gate Pipeline
          </h3>
          <p className="text-xs text-slate-500">
            Executed via <code className="font-mono">bash deploy/verify_release_gates.sh</code> and{' '}
            <code className="font-mono">python backend/scripts/post_cutover_audit.py</code>.
          </p>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-4 py-3 font-medium">Gate</th>
                <th className="px-4 py-3 font-medium">Verification Command</th>
                <th className="px-4 py-3 font-medium text-right">Artifact</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {RELEASE_GATE_PIPELINE.map((step) => (
                <tr key={step.id} className="hover:bg-slate-50/70">
                  <td className="px-4 py-3 font-semibold text-slate-900 whitespace-nowrap">
                    #{step.order} · {step.label}
                  </td>
                  <td className="px-4 py-3 font-mono text-[11px] text-slate-600">
                    {step.command}
                  </td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => onOpenFile(step.artifactFileId)}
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
    </div>
  );
}
