import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, it } from 'node:test';
import {
  PILOT_CUTOVER_COHORT,
  RELEASE_GATE_PIPELINE,
  evaluateRestoreDrillParity,
  evaluateRollbackDecision,
} from './phase10CutoverLogic';

const REPO_ROOT = resolve(process.cwd());

describe('Phase 10 Live Release Cutover, Restore Drill & Post-Cutover Audit', () => {
  it('verifies staging restore-drill row-count parity and balanced trial balance', () => {
    const ok = evaluateRestoreDrillParity(
      { students: 420, studentInvoices: 840, journalLines: 2520 },
      { students: 420, studentInvoices: 840, journalLines: 2520 },
      75538000,
      75538000,
    );
    assert.equal(ok.parityPassed, true);
    assert.equal(ok.trialBalanceBalanced, true);
    assert.equal(ok.readyForCutover, true);

    const broken = evaluateRestoreDrillParity(
      { students: 420, studentInvoices: 840, journalLines: 2520 },
      { students: 418, studentInvoices: 840, journalLines: 2518 },
      75538000,
      75537500,
    );
    assert.equal(broken.parityPassed, false);
    assert.equal(broken.trialBalanceBalanced, false);
    assert.equal(broken.readyForCutover, false);
    assert.equal(broken.mismatches.length, 2);
  });

  it('evaluates P0 rollback triggers and SRE warnings accurately', () => {
    const healthy = evaluateRollbackDecision({
      glImbalance: 0,
      crossTenantMismatch: false,
      p95CrudLatencyMs: 68,
      auditImmutableTriggerEnabled: true,
      edgeHeartbeatLagMinutes: 4,
      outboxDeadLetters: 0,
    });
    assert.equal(healthy.status, 'HEALTHY');
    assert.equal(healthy.rollbackTriggers.length, 0);

    const warn = evaluateRollbackDecision({
      glImbalance: 0,
      crossTenantMismatch: false,
      p95CrudLatencyMs: 110,
      auditImmutableTriggerEnabled: true,
      edgeHeartbeatLagMinutes: 25,
      outboxDeadLetters: 2,
    });
    assert.equal(warn.status, 'WARNING');
    assert.equal(warn.warnings.length, 2);

    const rollback = evaluateRollbackDecision({
      glImbalance: 150,
      crossTenantMismatch: true,
      p95CrudLatencyMs: 240,
      auditImmutableTriggerEnabled: false,
      edgeHeartbeatLagMinutes: 5,
      outboxDeadLetters: 0,
    });
    assert.equal(rollback.status, 'ROLLBACK_REQUIRED');
    assert.equal(rollback.rollbackTriggers.length, 4);
  });

  it('verifies Phase 10 release script, cutover runbook, and read-only audit CLI exist with required safeguards', () => {
    const gateSh = readFileSync(resolve(REPO_ROOT, 'deploy/verify_release_gates.sh'), 'utf8');
    assert.ok(gateSh.includes('pytest backend/tests/test_release_contracts.py backend/tests/test_edge_sync_chaos.py -v'));
    assert.ok(gateSh.includes('alembic -c backend/alembic_control.ini heads'));
    assert.ok(gateSh.includes('alembic -c backend/alembic_tenant.ini heads'));
    assert.ok(gateSh.includes('npx next typegen && npx tsc --noEmit && npm run build'));
    assert.ok(gateSh.includes('deploy/docker-compose.prod.yml'));
    assert.ok(gateSh.includes('deploy/docker-compose.edge.yml'));

    const runbookMd = readFileSync(
      resolve(REPO_ROOT, 'docs/10_LIVE_RELEASE_CUTOVER_RUNBOOK.md'),
      'utf8',
    );
    assert.ok(runbookMd.includes('future-academy-ye'));
    assert.ok(runbookMd.includes('530.00'));
    assert.ok(runbookMd.includes('sanaa-public-01'));
    assert.ok(runbookMd.includes('*.erpdomain.com'));
    assert.ok(runbookMd.includes('erp.schoolname.edu.ye'));
    assert.ok(runbookMd.includes('72-hour') || runbookMd.includes('72-Hour'));
    assert.ok(runbookMd.includes('200ms'));
    assert.ok(runbookMd.includes('student_invoices'));
    assert.ok(runbookMd.includes('journal_lines'));

    const auditPy = readFileSync(
      resolve(REPO_ROOT, 'backend/scripts/post_cutover_audit.py'),
      'utf8',
    );
    assert.ok(auditPy.includes('SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY'));
    assert.ok(auditPy.includes('edge_sync_nodes'));
    assert.ok(auditPy.includes('notification_outbox'));
    assert.ok(auditPy.includes('trg_audit_logs_immutable'));

    assert.equal(PILOT_CUTOVER_COHORT.length, 2);
    assert.equal(RELEASE_GATE_PIPELINE.length, 5);
  });
});
