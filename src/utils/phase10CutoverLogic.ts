export interface PilotSchoolProfile {
  slug: string;
  nameEn: string;
  nameAr: string;
  sector: 'PRIVATE' | 'PUBLIC';
  mode: 'Cloud SaaS' | 'Hybrid Campus Edge';
  domain: string;
  academicYear: string;
  fxPolicy: string;
  seedHighlights: string;
}

export const PILOT_CUTOVER_COHORT: PilotSchoolProfile[] = [
  {
    slug: 'future-academy-ye',
    nameEn: 'Future Academy Yemen',
    nameAr: 'أكاديمية المستقبل الدولية',
    sector: 'PRIVATE',
    mode: 'Cloud SaaS',
    domain: 'erp.schoolname.edu.ye',
    academicYear: '2026-2027',
    fxPolicy: '530.00 YER / USD (Locked)',
    seedHighlights: '39.538M YER Partner Capital · 36M Tuition · 35 Grade Rows',
  },
  {
    slug: 'sanaa-public-01',
    nameEn: 'Sanaa Public Secondary School 01',
    nameAr: 'ثانوية صنعاء الحكومية 01',
    sector: 'PUBLIC',
    mode: 'Hybrid Campus Edge',
    domain: 'sanaa-public-01.erpdomain.com',
    academicYear: '2026-2027',
    fxPolicy: 'YER Ministry Capitation Grant',
    seedHighlights: 'EDGE_MODE=true · 14-day LAN Autonomy · Delta Cloud Sync',
  },
];

export interface RestoreDrillCounts {
  students: number;
  studentInvoices: number;
  journalLines: number;
}

export interface RestoreDrillResult {
  parityPassed: boolean;
  trialBalanceBalanced: boolean;
  imbalance: number;
  mismatches: string[];
  readyForCutover: boolean;
}

export function evaluateRestoreDrillParity(
  source: RestoreDrillCounts,
  restored: RestoreDrillCounts,
  trialBalanceDebit: number,
  trialBalanceCredit: number,
): RestoreDrillResult {
  const mismatches: string[] = [];
  if (source.students !== restored.students) {
    mismatches.push(`students: source=${source.students} vs restored=${restored.students}`);
  }
  if (source.studentInvoices !== restored.studentInvoices) {
    mismatches.push(
      `student_invoices: source=${source.studentInvoices} vs restored=${restored.studentInvoices}`,
    );
  }
  if (source.journalLines !== restored.journalLines) {
    mismatches.push(
      `journal_lines: source=${source.journalLines} vs restored=${restored.journalLines}`,
    );
  }

  const imbalance = Number((trialBalanceDebit - trialBalanceCredit).toFixed(2));
  const trialBalanceBalanced = Math.abs(imbalance) < 0.005;
  const parityPassed = mismatches.length === 0;

  return {
    parityPassed,
    trialBalanceBalanced,
    imbalance,
    mismatches,
    readyForCutover: parityPassed && trialBalanceBalanced,
  };
}

export interface LiveCutoverHealthMetrics {
  glImbalance: number;
  crossTenantMismatch: boolean;
  p95CrudLatencyMs: number;
  auditImmutableTriggerEnabled: boolean;
  edgeHeartbeatLagMinutes: number;
  outboxDeadLetters: number;
}

export interface RollbackEvaluation {
  status: 'HEALTHY' | 'WARNING' | 'ROLLBACK_REQUIRED';
  rollbackTriggers: string[];
  warnings: string[];
}

export function evaluateRollbackDecision(
  metrics: LiveCutoverHealthMetrics,
): RollbackEvaluation {
  const rollbackTriggers: string[] = [];
  const warnings: string[] = [];

  if (Math.abs(metrics.glImbalance) > 0.005) {
    rollbackTriggers.push(
      `RB-01 Unbalanced GL: SUM(debit) - SUM(credit) = ${metrics.glImbalance.toFixed(2)} YER.`,
    );
  }
  if (metrics.crossTenantMismatch) {
    rollbackTriggers.push(
      'RB-02 Cross-Tenant Routing Mismatch: Tenant isolation audit failed.',
    );
  }
  if (metrics.p95CrudLatencyMs > 200) {
    rollbackTriggers.push(
      `RB-03 Latency Breach: P95 CRUD latency (${metrics.p95CrudLatencyMs}ms) exceeds 200ms SLA.`,
    );
  }
  if (!metrics.auditImmutableTriggerEnabled) {
    rollbackTriggers.push(
      'RB-04 Audit Immutability: trg_audit_logs_immutable is missing or disabled.',
    );
  }

  if (metrics.edgeHeartbeatLagMinutes > 15) {
    warnings.push(
      `Edge Sync Lag: Campus node heartbeat is ${metrics.edgeHeartbeatLagMinutes}m old (SLA <= 15m).`,
    );
  }
  if (metrics.outboxDeadLetters > 0) {
    warnings.push(
      `Outbox Dead Letters: ${metrics.outboxDeadLetters} message(s) require manual requeue.`,
    );
  }

  const status: RollbackEvaluation['status'] =
    rollbackTriggers.length > 0
      ? 'ROLLBACK_REQUIRED'
      : warnings.length > 0
        ? 'WARNING'
        : 'HEALTHY';

  return { status, rollbackTriggers, warnings };
}

export interface ReleaseGateStep {
  id: string;
  order: number;
  label: string;
  command: string;
  artifactFileId: string;
}

export const RELEASE_GATE_PIPELINE: ReleaseGateStep[] = [
  {
    id: 'gate-pytest',
    order: 1,
    label: 'Backend Contracts & Edge-Sync Chaos',
    command: 'pytest backend/tests/test_release_contracts.py backend/tests/test_edge_sync_chaos.py -v',
    artifactFileId: 'test-release-contracts',
  },
  {
    id: 'gate-alembic',
    order: 2,
    label: 'Alembic Single-Head Verification',
    command: 'alembic -c backend/alembic_control.ini heads && alembic -c backend/alembic_tenant.ini heads',
    artifactFileId: 'verify-release-gates-sh',
  },
  {
    id: 'gate-nextjs',
    order: 3,
    label: 'Next.js Typegen, Typecheck & Build',
    command: 'cd frontend && npx next typegen && npx tsc --noEmit && npm run build',
    artifactFileId: 'frontend-smoke-spec',
  },
  {
    id: 'gate-compose',
    order: 4,
    label: 'Docker Compose Config (Prod & Edge)',
    command: 'docker compose -f deploy/docker-compose.prod.yml config -q && docker compose -f deploy/docker-compose.edge.yml config -q',
    artifactFileId: 'devops-compose-prod',
  },
  {
    id: 'gate-audit',
    order: 5,
    label: 'Post-Cutover Read-Only Health Audit',
    command: 'python backend/scripts/post_cutover_audit.py --max-edge-lag-minutes 15 --max-dead-letters 0',
    artifactFileId: 'post-cutover-audit-py',
  },
];
