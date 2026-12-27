import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildApprovalAttachmentPath,
  buildSeedApprovalInstances,
  buildSeedApprovalWorkflows,
  computeApprovalSlaStatus,
  computeJsonDiffRows,
  createApprovalDecisionFlightGuard,
  deriveStepperVisualState,
  evaluateStepThresholdCondition,
  formatConditionSummary,
  isApprovalAttachmentPathConfined,
  reorderWorkflowSteps,
  validateDelegationWindow,
} from './phaseE83ApprovalsUiLogic';

test('threshold rule evaluation matches amount, discount percentage, and sector conditions accurately', () => {
  const highDiscountCond = { min_discount_percent: 20, min_amount: 100000 };

  const belowDiscount = evaluateStepThresholdCondition(highDiscountCond, {
    discountPercent: 15,
    amount: 150000,
  });
  assert.equal(belowDiscount.triggered, false);
  assert.ok(belowDiscount.skippedReasonEn?.includes('15%'));

  const belowAmount = evaluateStepThresholdCondition(highDiscountCond, {
    discountPercent: 25,
    amount: 80000,
  });
  assert.equal(belowAmount.triggered, false);

  const triggered = evaluateStepThresholdCondition(highDiscountCond, {
    discountPercent: 25,
    amount: 185000,
  });
  assert.equal(triggered.triggered, true);
  assert.equal(triggered.matchedRulesEn.length, 2);

  const publicOnly = evaluateStepThresholdCondition(
    { sector: 'PUBLIC', min_amount: 50000 },
    { sector: 'PRIVATE', amount: 120000 },
  );
  assert.equal(publicOnly.triggered, false);

  const summaryAr = formatConditionSummary(highDiscountCond, 'ar');
  assert.ok(summaryAr.includes('20%'));
  assert.ok(summaryAr.includes('100,000'));
});

test('multi-step and parallel quorum stepper state renders completion, quorum counts, and escalations', () => {
  const fixedNow = Date.parse('2026-12-26T12:00:00Z');
  const instances = buildSeedApprovalInstances('future-academy-ye', fixedNow);

  // Instance 101: Step 1 Sequential Approved, Step 2 Parallel Quorum 1/2 Active
  const quorumInst = instances.find((i) => i.id === 'apr-inst-101')!;
  const quorumStepper = deriveStepperVisualState(quorumInst);
  assert.equal(quorumStepper.totalSteps, 2);
  assert.equal(quorumStepper.completedCount, 1);
  assert.equal(quorumStepper.overallProgressPct, 50);
  assert.equal(quorumStepper.nodes[0].state, 'COMPLETED');
  assert.equal(quorumStepper.nodes[1].state, 'ACTIVE');
  assert.equal(quorumStepper.nodes[1].isParallelQuorum, true);
  assert.equal(quorumStepper.nodes[1].quorumText, '1/2');
  assert.equal(quorumStepper.nodes[1].quorumProgressPct, 50);
  assert.equal(quorumStepper.hasEscalation, false);

  // Instance 102: Breached SLA & Auto-Escalated to SCHOOL_PRINCIPAL
  const escalatedInst = instances.find((i) => i.id === 'apr-inst-102')!;
  const escalatedStepper = deriveStepperVisualState(escalatedInst);
  assert.equal(escalatedStepper.hasEscalation, true);
  assert.equal(escalatedStepper.nodes[0].state, 'ESCALATED');
  assert.equal(escalatedStepper.nodes[0].escalatedToRoleCode, 'SCHOOL_PRINCIPAL');

  const slaBreach = computeApprovalSlaStatus(escalatedInst.dueAtIso, escalatedInst.status, fixedNow);
  assert.equal(slaBreach.slaStatus, 'BREACHED');

  const slaDueSoon = computeApprovalSlaStatus(quorumInst.dueAtIso, quorumInst.status, fixedNow);
  assert.equal(slaDueSoon.slaStatus, 'DUE_SOON');
});

test('Before / After JSON diff formatter identifies changed, added, removed, and unchanged fields', () => {
  const diff = computeJsonDiffRows(
    {
      invoice_no: 'INV-2026-4410',
      discount_percent: 10,
      net_payable_yer: 666000,
      legacy_flag: true,
      nested: { account: '4190', note: 'Old' },
    },
    {
      invoice_no: 'INV-2026-4410',
      discount_percent: 25,
      net_payable_yer: 555000,
      waiver_policy: 'SIBLING_HONOR_2026',
      nested: { account: '4190', note: 'Updated' },
    },
  );

  assert.equal(diff.changedCount, 3);
  assert.equal(diff.addedCount, 1);
  assert.equal(diff.removedCount, 1);

  const byPath = new Map(diff.rows.map((r) => [r.path, r]));
  assert.equal(byPath.get('invoice_no')?.kind, 'UNCHANGED');
  assert.equal(byPath.get('discount_percent')?.kind, 'CHANGED');
  assert.equal(byPath.get('discount_percent')?.beforeFormatted, '10');
  assert.equal(byPath.get('discount_percent')?.afterFormatted, '25');
  assert.equal(byPath.get('waiver_policy')?.kind, 'ADDED');
  assert.equal(byPath.get('waiver_policy')?.beforeFormatted, '—');
  assert.equal(byPath.get('legacy_flag')?.kind, 'REMOVED');
  assert.equal(byPath.get('legacy_flag')?.afterFormatted, '—');
  assert.equal(byPath.get('nested.note')?.kind, 'CHANGED');
});

test('single-flight ActionButton approve guard blocks rapid double-clicks and attaches UUIDv4 Idempotency-Key', async () => {
  const guard = createApprovalDecisionFlightGuard(80);
  let executions = 0;
  let capturedKey: string | null = null;

  let resolvePending!: () => void;
  const gate = new Promise<void>((resolve) => {
    resolvePending = resolve;
  });

  const firstCall = guard.executeDecision(async (ctx) => {
    executions += 1;
    capturedKey = ctx.idempotencyKey;
    assert.equal(ctx.headers['Idempotency-Key'], ctx.idempotencyKey);
    await gate;
    return 'APPROVED';
  });

  assert.equal(guard.isBusy(), true);

  // Rapid duplicate click while in-flight must be ignored
  const duplicateCall = await guard.executeDecision(async () => {
    executions += 1;
    return 'DUPLICATE';
  });
  assert.equal(duplicateCall.executed, false);
  assert.equal(executions, 1);

  resolvePending();
  const firstRes = await firstCall;
  assert.equal(firstRes.executed, true);
  assert.equal(firstRes.value, 'APPROVED');
  assert.match(
    capturedKey || '',
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
  );

  // Immediate click during cooldown is also rejected
  const cooldownClick = await guard.executeDecision(async () => {
    executions += 1;
    return 'COOLDOWN';
  });
  assert.equal(cooldownClick.executed, false);
  assert.equal(executions, 1);

  // Wait past cooldown -> allowed again with a fresh key
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(guard.isBusy(), false);
  const secondAllowed = await guard.executeDecision(async (ctx) => {
    executions += 1;
    assert.notEqual(ctx.idempotencyKey, capturedKey);
    return 'SECOND_OK';
  });
  assert.equal(secondAllowed.executed, true);
  assert.equal(executions, 2);
});

test('delegation window validation, workflow reordering, and tenant attachment confinement', () => {
  const selfDel = validateDelegationWindow({
    delegateUserId: 'usr-me',
    currentUserId: 'usr-me',
    startsAtIso: '2026-12-26T09:00',
    endsAtIso: '2026-12-28T09:00',
  });
  assert.equal(selfDel.ok, false);

  const invertedDates = validateDelegationWindow({
    delegateUserId: 'usr-vp',
    currentUserId: 'usr-me',
    startsAtIso: '2026-12-29T09:00',
    endsAtIso: '2026-12-28T09:00',
  });
  assert.equal(invertedDates.ok, false);

  const validDel = validateDelegationWindow({
    delegateUserId: 'usr-vp',
    currentUserId: 'usr-me',
    startsAtIso: '2026-12-26T09:00',
    endsAtIso: '2026-12-30T17:00',
  });
  assert.equal(validDel.ok, true);

  const workflows = buildSeedApprovalWorkflows('PRIVATE');
  const payrollSteps = workflows.find((w) => w.code === 'WF_PAYROLL_RUN')!.steps;
  const reordered = reorderWorkflowSteps(payrollSteps, 2, 'up');
  assert.equal(reordered[1].id, payrollSteps[2].id);
  assert.equal(reordered[1].stepOrder, 2);
  assert.equal(reordered[2].stepOrder, 3);

  const path = buildApprovalAttachmentPath('future-academy-ye', 'receipt proof (1).pdf');
  assert.equal(path, '/media/future-academy-ye/approvals/receipt_proof__1_.pdf');
  assert.equal(isApprovalAttachmentPathConfined(path, 'future-academy-ye'), true);
  assert.equal(
    isApprovalAttachmentPathConfined('/media/other-school/approvals/x.pdf', 'future-academy-ye'),
    false,
  );
  assert.equal(
    isApprovalAttachmentPathConfined('/media/future-academy-ye/approvals/../secrets.pdf', 'future-academy-ye'),
    false,
  );
});
