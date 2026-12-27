import {
  createSingleFlightController,
  type SingleFlightContext,
} from './phaseE73ThemeAndPrimitivesLogic';

export type ApprovalEntityType =
  | 'FEE_DISCOUNT'
  | 'RECEIPT_VOID'
  | 'BANK_RECEIPT_VERIFY'
  | 'MANUAL_JOURNAL'
  | 'PAYROLL_RUN'
  | 'GRADE_PUBLISH'
  | 'CURRICULUM_SIGN_OFF'
  | 'REMOTE_EXAM_ADJUDICATION'
  | 'STAFF_LEAVE'
  | 'ADMISSION_OVERRIDE'
  | 'DOCUMENT_SIGN'
  | 'AI_MUTATION_PROPOSAL';

export type ApprovalExecutionMode = 'SEQUENTIAL' | 'PARALLEL_QUORUM';

export type ApprovalInstanceStatus =
  | 'IN_PROGRESS'
  | 'CHANGES_REQUESTED'
  | 'APPROVED'
  | 'REJECTED'
  | 'CANCELLED';

export type ApprovalSlaStatus = 'ON_TRACK' | 'DUE_SOON' | 'BREACHED';

export type ApprovalSectorScope = 'ALL' | 'PRIVATE' | 'PUBLIC';

export interface ApprovalConditionJson {
  min_amount?: number;
  max_amount?: number;
  min_discount_percent?: number;
  min_days?: number;
  sector?: 'PRIVATE' | 'PUBLIC';
  campus_code?: string;
}

export interface ApprovalWorkflowStepDef {
  id: string;
  stepOrder: number;
  stepNameEn: string;
  stepNameAr: string;
  executionMode: ApprovalExecutionMode;
  requiredApprovals: number;
  targetRoleCode: string;
  slaHours: number;
  escalationRoleCode: string;
  conditionJson: ApprovalConditionJson;
  allowDelegation: boolean;
}

export interface ApprovalWorkflowDef {
  id: string;
  code: string;
  nameEn: string;
  nameAr: string;
  entityType: ApprovalEntityType;
  sectorScope: ApprovalSectorScope;
  campusScope: string; // 'ALL' or campus id
  isActive: boolean;
  steps: ApprovalWorkflowStepDef[];
}

export interface ApprovalStepExecutionTask {
  id: string;
  stepOrder: number;
  stepNameEn: string;
  stepNameAr: string;
  executionMode: ApprovalExecutionMode;
  requiredApprovals: number;
  approvedCount: number;
  targetRoleCode: string;
  escalatedToRoleCode: string | null;
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'CHANGES_REQUESTED' | 'ESCALATED' | 'SKIPPED';
  decidedByName?: string;
  decidedAtIso?: string;
  comment?: string;
}

export interface ApprovalCommentItem {
  id: string;
  authorNameEn: string;
  authorNameAr: string;
  authorRole: string;
  body: string;
  createdAtIso: string;
  attachmentUrl?: string | null;
  attachmentName?: string | null;
}

export interface ApprovalInstanceRecord {
  id: string;
  referenceNo: string;
  workflowId: string;
  workflowNameEn: string;
  workflowNameAr: string;
  entityType: ApprovalEntityType;
  entityId: string;
  titleEn: string;
  titleAr: string;
  campusId: string;
  campusLabelEn: string;
  campusLabelAr: string;
  makerUserId: string;
  makerNameEn: string;
  makerNameAr: string;
  makerRole: string;
  isMine: boolean;
  status: ApprovalInstanceStatus;
  currentStepOrder: number;
  resubmissionCount: number;
  amountValue?: number;
  currency?: string;
  discountPercent?: number;
  payloadSha256: string;
  createdAtIso: string;
  dueAtIso: string;
  slaHours: number;
  escalatedToRoleCode: string | null;
  beforeSnapshot: Record<string, unknown>;
  afterSnapshot: Record<string, unknown>;
  steps: ApprovalStepExecutionTask[];
  comments: ApprovalCommentItem[];
}

export interface ApprovalDelegationRecord {
  id: string;
  delegatorNameEn: string;
  delegatorNameAr: string;
  delegateUserId: string;
  delegateNameEn: string;
  delegateNameAr: string;
  delegateRole: string;
  workflowCode: string; // 'ALL' or workflow code
  campusId: string; // 'ALL' or campus id
  startsAtIso: string;
  endsAtIso: string;
  reason: string;
  isActive: boolean;
}

export const APPROVAL_ENTITY_META: Record<
  ApprovalEntityType,
  {
    labelEn: string;
    labelAr: string;
    moduleGroupEn: string;
    moduleGroupAr: string;
  }
> = {
  FEE_DISCOUNT: {
    labelEn: 'Fee Discount Waiver',
    labelAr: 'إعفاء أو خصم رسوم',
    moduleGroupEn: 'Finance',
    moduleGroupAr: 'المالية',
  },
  RECEIPT_VOID: {
    labelEn: 'Receipt Void Reversal',
    labelAr: 'إلغاء وعكس إيصال قبض',
    moduleGroupEn: 'Finance',
    moduleGroupAr: 'المالية',
  },
  BANK_RECEIPT_VERIFY: {
    labelEn: 'Bank Transfer Verification',
    labelAr: 'التحقق من حوالة بنكية',
    moduleGroupEn: 'Finance',
    moduleGroupAr: 'المالية',
  },
  MANUAL_JOURNAL: {
    labelEn: 'Manual GL Journal Entry',
    labelAr: 'قيد يومية محاسبي يدوي',
    moduleGroupEn: 'Finance',
    moduleGroupAr: 'المالية',
  },
  PAYROLL_RUN: {
    labelEn: 'Monthly Payroll Run',
    labelAr: 'اعتماد مسير الرواتب الشهري',
    moduleGroupEn: 'Finance & HR',
    moduleGroupAr: 'المالية والموارد',
  },
  GRADE_PUBLISH: {
    labelEn: 'Report Card & Grade Publish',
    labelAr: 'نشر الدرجات والشهادات',
    moduleGroupEn: 'Academics',
    moduleGroupAr: 'الأكاديمية',
  },
  CURRICULUM_SIGN_OFF: {
    labelEn: 'Curriculum Unit Sign-Off',
    labelAr: 'اعتماد وحدة منهج علمي',
    moduleGroupEn: 'Curricula',
    moduleGroupAr: 'المناهج',
  },
  REMOTE_EXAM_ADJUDICATION: {
    labelEn: 'Remote Exam Proctoring Review',
    labelAr: 'الفصل في مخالفة اختبار عن بُعد',
    moduleGroupEn: 'Remote Exams',
    moduleGroupAr: 'الاختبارات',
  },
  STAFF_LEAVE: {
    labelEn: 'Staff Leave Request',
    labelAr: 'طلب إجازة موظف',
    moduleGroupEn: 'HR',
    moduleGroupAr: 'الموارد البشرية',
  },
  ADMISSION_OVERRIDE: {
    labelEn: 'Admission Capacity Override',
    labelAr: 'استثناء قبول وتسجيل',
    moduleGroupEn: 'Admissions',
    moduleGroupAr: 'القبول والتسجيل',
  },
  DOCUMENT_SIGN: {
    labelEn: 'Official Document Signing',
    labelAr: 'توقيع وختم وثيقة رسمية',
    moduleGroupEn: 'Documents',
    moduleGroupAr: 'الوثائق الرسمية',
  },
  AI_MUTATION_PROPOSAL: {
    labelEn: 'AI Copilot Mutation Proposal',
    labelAr: 'مقترح تعديل المساعد الذكي AI',
    moduleGroupEn: 'AI Copilot',
    moduleGroupAr: 'المساعد الذكي',
  },
};

export const APPROVAL_ROLE_OPTIONS = [
  { code: 'ACCOUNTANT', labelEn: 'Accountant', labelAr: 'المحاسب' },
  { code: 'FINANCE_MANAGER', labelEn: 'Finance Manager', labelAr: 'المدير المالي' },
  { code: 'SCHOOL_PRINCIPAL', labelEn: 'School Principal', labelAr: 'مدير المدرسة' },
  { code: 'ACADEMIC_DIRECTOR', labelEn: 'Academic Director', labelAr: 'المدير الأكاديمي' },
  { code: 'HR_MANAGER', labelEn: 'HR Manager', labelAr: 'مدير الموارد البشرية' },
  { code: 'REGISTRAR', labelEn: 'Registrar', labelAr: 'مسجل القبول' },
  { code: 'BOARD_COMMITTEE', labelEn: 'Board Committee', labelAr: 'لجنة مجلس الإدارة' },
  { code: 'MINISTRY_AUDITOR', labelEn: 'Ministry Auditor', labelAr: 'مراجع وزارة التربية' },
];

export const APPROVAL_CAMPUS_OPTIONS = [
  { id: 'ALL', labelEn: 'All Campuses', labelAr: 'جميع الفروع' },
  { id: 'main-sanaa', labelEn: 'Main Campus — Sanaa', labelAr: 'الفرع الرئيسي — صنعاء' },
  { id: 'girls-wing', labelEn: 'Girls Wing', labelAr: 'جناح البنات' },
  { id: 'boys-wing', labelEn: 'Boys Wing', labelAr: 'جناح البنين' },
  { id: 'aden-branch', labelEn: 'Aden Branch', labelAr: 'فرع عدن' },
];

// ---------------------------------------------------------------------------
// 1. Threshold Rule Evaluation
// ---------------------------------------------------------------------------

export interface ThresholdEvaluationContext {
  amount?: number;
  discountPercent?: number;
  days?: number;
  sector?: 'PRIVATE' | 'PUBLIC';
  campusCode?: string;
}

export interface ThresholdEvaluationResult {
  triggered: boolean;
  matchedRulesEn: string[];
  matchedRulesAr: string[];
  skippedReasonEn?: string;
  skippedReasonAr?: string;
}

export function evaluateStepThresholdCondition(
  condition: ApprovalConditionJson | undefined,
  context: ThresholdEvaluationContext,
): ThresholdEvaluationResult {
  if (!condition || Object.keys(condition).length === 0) {
    return {
      triggered: true,
      matchedRulesEn: ['Always required (no threshold bypass)'],
      matchedRulesAr: ['مطلوب دائماً (بدون استثناء حد)'],
    };
  }

  const matchedEn: string[] = [];
  const matchedAr: string[] = [];

  if (typeof condition.min_amount === 'number') {
    const val = context.amount ?? 0;
    if (val <= condition.min_amount) {
      return {
        triggered: false,
        matchedRulesEn: [],
        matchedRulesAr: [],
        skippedReasonEn: `Amount ${val.toLocaleString('en-US')} does not exceed threshold ${condition.min_amount.toLocaleString('en-US')}`,
        skippedReasonAr: `المبلغ ${val.toLocaleString('en-US')} لا يتجاوز الحد ${condition.min_amount.toLocaleString('en-US')}`,
      };
    }
    matchedEn.push(`Amount > ${condition.min_amount.toLocaleString('en-US')}`);
    matchedAr.push(`المبلغ > ${condition.min_amount.toLocaleString('en-US')}`);
  }

  if (typeof condition.max_amount === 'number') {
    const val = context.amount ?? 0;
    if (val > condition.max_amount) {
      return {
        triggered: false,
        matchedRulesEn: [],
        matchedRulesAr: [],
        skippedReasonEn: `Amount ${val.toLocaleString('en-US')} exceeds upper bound ${condition.max_amount.toLocaleString('en-US')}`,
        skippedReasonAr: `المبلغ ${val.toLocaleString('en-US')} يتجاوز السقف ${condition.max_amount.toLocaleString('en-US')}`,
      };
    }
    matchedEn.push(`Amount <= ${condition.max_amount.toLocaleString('en-US')}`);
    matchedAr.push(`المبلغ <= ${condition.max_amount.toLocaleString('en-US')}`);
  }

  if (typeof condition.min_discount_percent === 'number') {
    const pct = context.discountPercent ?? 0;
    if (pct <= condition.min_discount_percent) {
      return {
        triggered: false,
        matchedRulesEn: [],
        matchedRulesAr: [],
        skippedReasonEn: `Discount ${pct}% is within ${condition.min_discount_percent}% auto-limit`,
        skippedReasonAr: `نسبة الخصم ${pct}% ضمن الحد المسموح ${condition.min_discount_percent}%`,
      };
    }
    matchedEn.push(`Discount > ${condition.min_discount_percent}%`);
    matchedAr.push(`نسبة الخصم > ${condition.min_discount_percent}%`);
  }

  if (typeof condition.min_days === 'number') {
    const days = context.days ?? 0;
    if (days <= condition.min_days) {
      return {
        triggered: false,
        matchedRulesEn: [],
        matchedRulesAr: [],
        skippedReasonEn: `Duration ${days}d does not exceed ${condition.min_days}d`,
        skippedReasonAr: `المدة ${days} أيام لا تتجاوز ${condition.min_days} أيام`,
      };
    }
    matchedEn.push(`Duration > ${condition.min_days} days`);
    matchedAr.push(`المدة > ${condition.min_days} أيام`);
  }

  if (condition.sector && context.sector && condition.sector !== context.sector) {
    return {
      triggered: false,
      matchedRulesEn: [],
      matchedRulesAr: [],
      skippedReasonEn: `Restricted to ${condition.sector} sector`,
      skippedReasonAr: `مقتصر على قطاع ${condition.sector === 'PUBLIC' ? 'حكومي' : 'أهلي'}`,
    };
  }
  if (condition.sector) {
    matchedEn.push(`Sector = ${condition.sector}`);
    matchedAr.push(`القطاع = ${condition.sector === 'PUBLIC' ? 'حكومي' : 'أهلي'}`);
  }

  if (condition.campus_code && context.campusCode && condition.campus_code !== context.campusCode) {
    return {
      triggered: false,
      matchedRulesEn: [],
      matchedRulesAr: [],
      skippedReasonEn: `Restricted to campus ${condition.campus_code}`,
      skippedReasonAr: `مقتصر على فرع ${condition.campus_code}`,
    };
  }

  return {
    triggered: true,
    matchedRulesEn: matchedEn.length ? matchedEn : ['Condition matched'],
    matchedRulesAr: matchedAr.length ? matchedAr : ['تحقق شرط المرحلة'],
  };
}

export function formatConditionSummary(
  condition: ApprovalConditionJson | undefined,
  locale: 'ar' | 'en',
): string {
  if (!condition || Object.keys(condition).length === 0) {
    return locale === 'ar' ? 'دائماً (بدون شرط حد)' : 'Always (no threshold)';
  }
  const parts: string[] = [];
  if (typeof condition.min_amount === 'number') {
    parts.push(
      locale === 'ar'
        ? `المبلغ > ${condition.min_amount.toLocaleString('en-US')}`
        : `Amount > ${condition.min_amount.toLocaleString('en-US')}`,
    );
  }
  if (typeof condition.min_discount_percent === 'number') {
    parts.push(
      locale === 'ar'
        ? `الخصم > ${condition.min_discount_percent}%`
        : `Discount > ${condition.min_discount_percent}%`,
    );
  }
  if (typeof condition.min_days === 'number') {
    parts.push(locale === 'ar' ? `المدة > ${condition.min_days} أيام` : `Days > ${condition.min_days}`);
  }
  if (condition.sector) {
    parts.push(
      locale === 'ar'
        ? `قطاع: ${condition.sector === 'PUBLIC' ? 'حكومي' : 'أهلي'}`
        : `Sector: ${condition.sector}`,
    );
  }
  return parts.length ? parts.join(' · ') : locale === 'ar' ? 'دائماً' : 'Always';
}

// ---------------------------------------------------------------------------
// 2. SLA Evaluation & Multi-Step / Parallel Quorum Stepper Derivation
// ---------------------------------------------------------------------------

export function computeApprovalSlaStatus(
  dueAtIso: string,
  status: ApprovalInstanceStatus,
  nowMs: number = Date.now(),
): {
  slaStatus: ApprovalSlaStatus;
  remainingHours: number;
  labelEn: string;
  labelAr: string;
} {
  if (status === 'APPROVED' || status === 'REJECTED' || status === 'CANCELLED') {
    return {
      slaStatus: 'ON_TRACK',
      remainingHours: 0,
      labelEn: 'Closed',
      labelAr: 'مغلق',
    };
  }
  const dueMs = Date.parse(dueAtIso);
  if (Number.isNaN(dueMs)) {
    return {
      slaStatus: 'ON_TRACK',
      remainingHours: 24,
      labelEn: 'On Track',
      labelAr: 'ضمن المهلة',
    };
  }
  const diffHours = (dueMs - nowMs) / 3_600_000;
  if (diffHours <= 0) {
    const overdueHrs = Math.max(1, Math.round(Math.abs(diffHours)));
    return {
      slaStatus: 'BREACHED',
      remainingHours: Math.round(diffHours),
      labelEn: `Breached (${overdueHrs}h overdue)`,
      labelAr: `متجاوز للمهلة (+${overdueHrs} س)`,
    };
  }
  if (diffHours <= 4) {
    const leftHrs = Math.max(1, Math.ceil(diffHours));
    return {
      slaStatus: 'DUE_SOON',
      remainingHours: leftHrs,
      labelEn: `Due Soon (${leftHrs}h left)`,
      labelAr: `قريب الانتهاء (${leftHrs} س متبقية)`,
    };
  }
  const leftHrs = Math.round(diffHours);
  return {
    slaStatus: 'ON_TRACK',
    remainingHours: leftHrs,
    labelEn: `On Track (${leftHrs}h left)`,
    labelAr: `ضمن المهلة (${leftHrs} س)`,
  };
}

export interface StepperVisualNode {
  stepOrder: number;
  nameEn: string;
  nameAr: string;
  executionMode: ApprovalExecutionMode;
  targetRoleCode: string;
  escalatedToRoleCode: string | null;
  state: 'COMPLETED' | 'ACTIVE' | 'ESCALATED' | 'CHANGES_REQUESTED' | 'REJECTED' | 'UPCOMING' | 'SKIPPED';
  quorumText: string;
  quorumProgressPct: number;
  isParallelQuorum: boolean;
}

export function deriveStepperVisualState(instance: ApprovalInstanceRecord): {
  nodes: StepperVisualNode[];
  completedCount: number;
  totalSteps: number;
  overallProgressPct: number;
  hasEscalation: boolean;
} {
  const sorted = [...instance.steps].sort((a, b) => a.stepOrder - b.stepOrder);
  let completedCount = 0;
  let hasEscalation = Boolean(instance.escalatedToRoleCode);

  const nodes: StepperVisualNode[] = sorted.map((step) => {
    const isParallel = step.executionMode === 'PARALLEL_QUORUM' && step.requiredApprovals > 1;
    const clampedApproved = Math.min(step.approvedCount, Math.max(1, step.requiredApprovals));
    const quorumProgressPct = Math.round(
      (clampedApproved / Math.max(1, step.requiredApprovals)) * 100,
    );
    if (step.escalatedToRoleCode || step.status === 'ESCALATED') {
      hasEscalation = true;
    }

    let state: StepperVisualNode['state'] = 'UPCOMING';
    if (step.status === 'APPROVED') {
      state = 'COMPLETED';
      completedCount += 1;
    } else if (step.status === 'SKIPPED') {
      state = 'SKIPPED';
      completedCount += 1;
    } else if (step.status === 'REJECTED') {
      state = 'REJECTED';
    } else if (step.status === 'CHANGES_REQUESTED') {
      state = 'CHANGES_REQUESTED';
    } else if (step.status === 'ESCALATED' || Boolean(step.escalatedToRoleCode)) {
      state = 'ESCALATED';
    } else if (
      step.stepOrder === instance.currentStepOrder &&
      instance.status === 'IN_PROGRESS'
    ) {
      state = 'ACTIVE';
    }

    return {
      stepOrder: step.stepOrder,
      nameEn: step.stepNameEn,
      nameAr: step.stepNameAr,
      executionMode: step.executionMode,
      targetRoleCode: step.targetRoleCode,
      escalatedToRoleCode: step.escalatedToRoleCode,
      state,
      quorumText: `${clampedApproved}/${Math.max(1, step.requiredApprovals)}`,
      quorumProgressPct,
      isParallelQuorum: isParallel,
    };
  });

  const totalSteps = Math.max(1, nodes.length);
  const overallProgressPct = Math.round((completedCount / totalSteps) * 100);
  return {
    nodes,
    completedCount,
    totalSteps,
    overallProgressPct,
    hasEscalation,
  };
}

// ---------------------------------------------------------------------------
// 3. Side-by-Side Before / After JSON Diff Formatter
// ---------------------------------------------------------------------------

export type DiffRowKind = 'ADDED' | 'REMOVED' | 'CHANGED' | 'UNCHANGED';

export interface JsonDiffRow {
  path: string;
  beforeFormatted: string;
  afterFormatted: string;
  kind: DiffRowKind;
}

function flattenJsonObject(
  input: Record<string, unknown> | undefined | null,
  prefix = '',
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (!input || typeof input !== 'object') return out;
  for (const key of Object.keys(input).sort()) {
    const val = input[key];
    const nextPath = prefix ? `${prefix}.${key}` : key;
    if (val !== null && typeof val === 'object' && !Array.isArray(val)) {
      const nested = flattenJsonObject(val as Record<string, unknown>, nextPath);
      if (Object.keys(nested).length === 0) {
        out[nextPath] = {};
      } else {
        Object.assign(out, nested);
      }
    } else {
      out[nextPath] = val;
    }
  }
  return out;
}

export function formatDiffScalar(value: unknown): string {
  if (value === undefined) return '—';
  if (value === null) return 'null';
  if (typeof value === 'string') return value;
  if (typeof value === 'number') return value.toLocaleString('en-US');
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  return JSON.stringify(value);
}

export function computeJsonDiffRows(
  beforeObj: Record<string, unknown> | undefined | null,
  afterObj: Record<string, unknown> | undefined | null,
): {
  rows: JsonDiffRow[];
  changedCount: number;
  addedCount: number;
  removedCount: number;
} {
  const flatBefore = flattenJsonObject(beforeObj);
  const flatAfter = flattenJsonObject(afterObj);
  const allKeys = Array.from(new Set([...Object.keys(flatBefore), ...Object.keys(flatAfter)])).sort();

  let changedCount = 0;
  let addedCount = 0;
  let removedCount = 0;

  const rows: JsonDiffRow[] = allKeys.map((path) => {
    const hasBefore = Object.prototype.hasOwnProperty.call(flatBefore, path);
    const hasAfter = Object.prototype.hasOwnProperty.call(flatAfter, path);
    const beforeVal = flatBefore[path];
    const afterVal = flatAfter[path];

    let kind: DiffRowKind = 'UNCHANGED';
    if (!hasBefore && hasAfter) {
      kind = 'ADDED';
      addedCount += 1;
    } else if (hasBefore && !hasAfter) {
      kind = 'REMOVED';
      removedCount += 1;
    } else if (JSON.stringify(beforeVal) !== JSON.stringify(afterVal)) {
      kind = 'CHANGED';
      changedCount += 1;
    }

    return {
      path,
      beforeFormatted: hasBefore ? formatDiffScalar(beforeVal) : '—',
      afterFormatted: hasAfter ? formatDiffScalar(afterVal) : '—',
      kind,
    };
  });

  return { rows, changedCount, addedCount, removedCount };
}

// ---------------------------------------------------------------------------
// 4. Delegation & Attachment Confinement Validators
// ---------------------------------------------------------------------------

export function validateDelegationWindow(input: {
  delegateUserId: string;
  currentUserId: string;
  startsAtIso: string;
  endsAtIso: string;
}): { ok: true } | { ok: false; errorEn: string; errorAr: string } {
  if (!input.delegateUserId.trim()) {
    return {
      ok: false,
      errorEn: 'Select a delegate reviewer.',
      errorAr: 'يرجى اختيار الموظف المفوّض.',
    };
  }
  if (input.delegateUserId.trim() === input.currentUserId.trim()) {
    return {
      ok: false,
      errorEn: 'You cannot delegate approvals to yourself.',
      errorAr: 'لا يمكن تفويض الاعتمادات لنفسك.',
    };
  }
  const startMs = Date.parse(input.startsAtIso);
  const endMs = Date.parse(input.endsAtIso);
  if (Number.isNaN(startMs) || Number.isNaN(endMs)) {
    return {
      ok: false,
      errorEn: 'Enter valid start and end timestamps.',
      errorAr: 'يرجى إدخال تاريخ بداية ونهاية صحيح.',
    };
  }
  if (endMs <= startMs) {
    return {
      ok: false,
      errorEn: 'Delegation end date must be strictly after start date.',
      errorAr: 'يجب أن يكون تاريخ انتهاء التفويض بعد تاريخ البداية.',
    };
  }
  return { ok: true };
}

export function buildApprovalAttachmentPath(tenantSlug: string, fileName: string): string {
  const safeSlug = (tenantSlug || 'school').toLowerCase().replace(/[^a-z0-9-_]/g, '');
  const safeName = fileName.replace(/[^a-zA-Z0-9._-]/g, '_').slice(0, 96) || 'evidence.pdf';
  return `/media/${safeSlug}/approvals/${safeName}`;
}

export function isApprovalAttachmentPathConfined(url: string, tenantSlug: string): boolean {
  const safeSlug = (tenantSlug || 'school').toLowerCase().replace(/[^a-z0-9-_]/g, '');
  if (!url.startsWith(`/media/${safeSlug}/approvals/`)) return false;
  if (url.includes('..') || url.includes('//')) return false;
  return true;
}

// ---------------------------------------------------------------------------
// 5. Single-Flight Approve/Reject/Request-Changes Flight Guard
// ---------------------------------------------------------------------------

export function createApprovalDecisionFlightGuard(cooldownMs = 350) {
  const controller = createSingleFlightController({ cooldownMs });
  return {
    isBusy: () => controller.isBusy(),
    executeDecision: async <T,>(
      decisionFn: (ctx: SingleFlightContext) => Promise<T> | T,
    ) => {
      return controller.run(decisionFn, { method: 'POST' });
    },
  };
}

// ---------------------------------------------------------------------------
// 6. Workflow Step Reordering Helper
// ---------------------------------------------------------------------------

export function reorderWorkflowSteps(
  steps: ApprovalWorkflowStepDef[],
  fromIndex: number,
  direction: 'up' | 'down',
): ApprovalWorkflowStepDef[] {
  const targetIndex = direction === 'up' ? fromIndex - 1 : fromIndex + 1;
  if (fromIndex < 0 || fromIndex >= steps.length || targetIndex < 0 || targetIndex >= steps.length) {
    return steps;
  }
  const cloned = [...steps];
  const [moved] = cloned.splice(fromIndex, 1);
  cloned.splice(targetIndex, 0, moved);
  return cloned.map((s, idx) => ({ ...s, stepOrder: idx + 1 }));
}

// ---------------------------------------------------------------------------
// 7. Deterministic Bilingual Seed Data (Preview & Offline Fallback)
// ---------------------------------------------------------------------------

export function buildSeedApprovalWorkflows(sector: 'PRIVATE' | 'PUBLIC' = 'PRIVATE'): ApprovalWorkflowDef[] {
  const isPublic = sector === 'PUBLIC';
  return [
    {
      id: 'wf-fee-discount',
      code: 'WF_FEE_DISCOUNT',
      nameEn: 'High-Value Fee Discount Approval',
      nameAr: 'اعتماد خصومات وإعفاءات الرسوم المرتفعة',
      entityType: 'FEE_DISCOUNT',
      sectorScope: 'PRIVATE',
      campusScope: 'ALL',
      isActive: true,
      steps: [
        {
          id: 'st-fd-1',
          stepOrder: 1,
          stepNameEn: 'Finance Manager Verification',
          stepNameAr: 'مراجعة المدير المالي',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: 'FINANCE_MANAGER',
          slaHours: 12,
          escalationRoleCode: 'SCHOOL_PRINCIPAL',
          conditionJson: { min_discount_percent: 10 },
          allowDelegation: true,
        },
        {
          id: 'st-fd-2',
          stepOrder: 2,
          stepNameEn: 'Principal & Board Quorum Sign-Off',
          stepNameAr: 'اعتماد النصاب (المدير ولجنة المجلس)',
          executionMode: 'PARALLEL_QUORUM',
          requiredApprovals: 2,
          targetRoleCode: 'BOARD_COMMITTEE',
          slaHours: 24,
          escalationRoleCode: 'SCHOOL_PRINCIPAL',
          conditionJson: { min_discount_percent: 20, min_amount: 100000 },
          allowDelegation: false,
        },
      ],
    },
    {
      id: 'wf-payroll-run',
      code: 'WF_PAYROLL_RUN',
      nameEn: isPublic ? 'Public Civil Payroll & Ministry Audit' : 'Executive Monthly Payroll Run',
      nameAr: isPublic ? 'مسير الرواتب الحكومي وتدقيق الوزارة' : 'اعتماد مسير الرواتب الشهري التنفيذي',
      entityType: 'PAYROLL_RUN',
      sectorScope: isPublic ? 'PUBLIC' : 'PRIVATE',
      campusScope: 'ALL',
      isActive: true,
      steps: [
        {
          id: 'st-pr-1',
          stepOrder: 1,
          stepNameEn: 'Accountant Ledger Balancing',
          stepNameAr: 'مطابقة القيود المحاسبية',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: 'ACCOUNTANT',
          slaHours: 8,
          escalationRoleCode: 'FINANCE_MANAGER',
          conditionJson: {},
          allowDelegation: true,
        },
        {
          id: 'st-pr-2',
          stepOrder: 2,
          stepNameEn: 'Finance Manager Audit',
          stepNameAr: 'تدقيق المدير المالي',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: 'FINANCE_MANAGER',
          slaHours: 16,
          escalationRoleCode: 'SCHOOL_PRINCIPAL',
          conditionJson: { min_amount: 500000 },
          allowDelegation: true,
        },
        {
          id: 'st-pr-3',
          stepOrder: 3,
          stepNameEn: isPublic ? 'Ministry Auditor Final Release' : 'School Principal Release',
          stepNameAr: isPublic ? 'الإجازة النهائية لمراجع الوزارة' : 'اعتماد وصرف مدير المدرسة',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: isPublic ? 'MINISTRY_AUDITOR' : 'SCHOOL_PRINCIPAL',
          slaHours: 24,
          escalationRoleCode: 'BOARD_COMMITTEE',
          conditionJson: { min_amount: 1000000 },
          allowDelegation: false,
        },
      ],
    },
    {
      id: 'wf-receipt-void',
      code: 'WF_RECEIPT_VOID',
      nameEn: 'Receipt Void & Double-Entry Reversal',
      nameAr: 'إلغاء إيصال قبض وعكس القيد المزدوج',
      entityType: 'RECEIPT_VOID',
      sectorScope: 'ALL',
      campusScope: 'ALL',
      isActive: true,
      steps: [
        {
          id: 'st-rv-1',
          stepOrder: 1,
          stepNameEn: 'Finance Manager Maker-Checker',
          stepNameAr: 'تحقق المدير المالي (Maker-Checker)',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: 'FINANCE_MANAGER',
          slaHours: 6,
          escalationRoleCode: 'SCHOOL_PRINCIPAL',
          conditionJson: {},
          allowDelegation: false,
        },
      ],
    },
    {
      id: 'wf-grade-publish',
      code: 'WF_GRADE_PUBLISH',
      nameEn: 'Term Report Card Publication',
      nameAr: 'نشر نتائج وشهادات الفصل الدراسي',
      entityType: 'GRADE_PUBLISH',
      sectorScope: 'ALL',
      campusScope: 'ALL',
      isActive: true,
      steps: [
        {
          id: 'st-gp-1',
          stepOrder: 1,
          stepNameEn: 'Academic Director Quality Gate',
          stepNameAr: 'فحص جودة المدير الأكاديمي',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: 'ACADEMIC_DIRECTOR',
          slaHours: 12,
          escalationRoleCode: 'SCHOOL_PRINCIPAL',
          conditionJson: {},
          allowDelegation: true,
        },
        {
          id: 'st-gp-2',
          stepOrder: 2,
          stepNameEn: 'Principal Publication Sign-Off',
          stepNameAr: 'توقيع واعتماد مدير المدرسة للنشر',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: 'SCHOOL_PRINCIPAL',
          slaHours: 12,
          escalationRoleCode: 'BOARD_COMMITTEE',
          conditionJson: {},
          allowDelegation: false,
        },
      ],
    },
    {
      id: 'wf-ai-proposal',
      code: 'WF_AI_MUTATION',
      nameEn: 'AI Copilot Proposed Mutation Gate',
      nameAr: 'بوابة اعتماد مقترحات المساعد الذكي AI',
      entityType: 'AI_MUTATION_PROPOSAL',
      sectorScope: 'ALL',
      campusScope: 'ALL',
      isActive: true,
      steps: [
        {
          id: 'st-ai-1',
          stepOrder: 1,
          stepNameEn: 'Human-in-the-Loop Executive Review',
          stepNameAr: 'المراجعة البشرية التنفيذية الإلزامية',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: 'SCHOOL_PRINCIPAL',
          slaHours: 8,
          escalationRoleCode: 'BOARD_COMMITTEE',
          conditionJson: {},
          allowDelegation: false,
        },
      ],
    },
  ];
}

export function buildSeedApprovalInstances(
  tenantSlug: string,
  nowMs: number = Date.now(),
): ApprovalInstanceRecord[] {
  const safeSlug = (tenantSlug || 'future-academy-ye').toLowerCase();
  const hr = 3_600_000;

  return [
    {
      id: 'apr-inst-101',
      referenceNo: 'APR-2026-0101',
      workflowId: 'wf-fee-discount',
      workflowNameEn: 'High-Value Fee Discount Approval',
      workflowNameAr: 'اعتماد خصومات وإعفاءات الرسوم المرتفعة',
      entityType: 'FEE_DISCOUNT',
      entityId: 'INV-2026-4410',
      titleEn: '25% Sibling Scholarship Waiver — Salma & Yousef Al-Yafei',
      titleAr: 'منحة خصم أشقاء 25% — سلمى ويوسف اليافعي',
      campusId: 'girls-wing',
      campusLabelEn: 'Girls Wing',
      campusLabelAr: 'جناح البنات',
      makerUserId: 'usr-acct-01',
      makerNameEn: 'Salwa Al-Haddad',
      makerNameAr: 'أ. سلوى الحداد',
      makerRole: 'ACCOUNTANT',
      isMine: false,
      status: 'IN_PROGRESS',
      currentStepOrder: 2,
      resubmissionCount: 0,
      amountValue: 185000,
      currency: 'YER',
      discountPercent: 25,
      payloadSha256: '8f4a21c9b0d1e7a2f43188c6b9a0f12445d9e2c112a9881bc3e2d901a7e24b11',
      createdAtIso: new Date(nowMs - 14 * hr).toISOString(),
      dueAtIso: new Date(nowMs + 2.5 * hr).toISOString(), // DUE_SOON
      slaHours: 24,
      escalatedToRoleCode: null,
      beforeSnapshot: {
        invoice_no: 'INV-2026-4410',
        gross_tuition_yer: 740000,
        discount_percent: 10,
        discount_yer: 74000,
        net_payable_yer: 666000,
        gl_contra_account: '4190-Fee-Discounts',
      },
      afterSnapshot: {
        invoice_no: 'INV-2026-4410',
        gross_tuition_yer: 740000,
        discount_percent: 25,
        discount_yer: 185000,
        net_payable_yer: 555000,
        gl_contra_account: '4190-Fee-Discounts',
        waiver_policy: 'SIBLING_HONOR_2026',
      },
      steps: [
        {
          id: 'tsk-101-1',
          stepOrder: 1,
          stepNameEn: 'Finance Manager Verification',
          stepNameAr: 'مراجعة المدير المالي',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          approvedCount: 1,
          targetRoleCode: 'FINANCE_MANAGER',
          escalatedToRoleCode: null,
          status: 'APPROVED',
          decidedByName: 'Tariq Al-Kholani',
          decidedAtIso: new Date(nowMs - 10 * hr).toISOString(),
          comment: 'Verified sibling enrollment & ledger capacity.',
        },
        {
          id: 'tsk-101-2',
          stepOrder: 2,
          stepNameEn: 'Principal & Board Quorum Sign-Off',
          stepNameAr: 'اعتماد النصاب (المدير ولجنة المجلس)',
          executionMode: 'PARALLEL_QUORUM',
          requiredApprovals: 2,
          approvedCount: 1,
          targetRoleCode: 'BOARD_COMMITTEE',
          escalatedToRoleCode: null,
          status: 'PENDING',
        },
      ],
      comments: [
        {
          id: 'cmt-101-1',
          authorNameEn: 'Salwa Al-Haddad',
          authorNameAr: 'أ. سلوى الحداد',
          authorRole: 'ACCOUNTANT',
          body: 'Attached guardian income certificate & sibling enrollment ledger for 25% discount review.',
          createdAtIso: new Date(nowMs - 14 * hr).toISOString(),
          attachmentUrl: `/media/${safeSlug}/approvals/sibling-waiver-4410.pdf`,
          attachmentName: 'sibling-waiver-4410.pdf',
        },
      ],
    },
    {
      id: 'apr-inst-102',
      referenceNo: 'APR-2026-0102',
      workflowId: 'wf-receipt-void',
      workflowNameEn: 'Receipt Void & Double-Entry Reversal',
      workflowNameAr: 'إلغاء إيصال قبض وعكس القيد المزدوج',
      entityType: 'RECEIPT_VOID',
      entityId: 'RCP-2026-0081',
      titleEn: 'Void Duplicate Kuraimi Bank Slip RCP-2026-0081 (145,000 YER)',
      titleAr: 'إلغاء إيصال حوالة الكريمي المكرر RCP-2026-0081 (145,000 ر.ي)',
      campusId: 'main-sanaa',
      campusLabelEn: 'Main Campus — Sanaa',
      campusLabelAr: 'الفرع الرئيسي — صنعاء',
      makerUserId: 'usr-cashier-02',
      makerNameEn: 'Yasser Al-Zubairi',
      makerNameAr: 'أ. ياسر الزبيري',
      makerRole: 'ACCOUNTANT',
      isMine: false,
      status: 'IN_PROGRESS',
      currentStepOrder: 1,
      resubmissionCount: 0,
      amountValue: 145000,
      currency: 'YER',
      payloadSha256: '3c1f0e889ab277145d01941cc2b9a722a1170fe3a4e1780291aa81320f6b1e04',
      createdAtIso: new Date(nowMs - 11 * hr).toISOString(),
      dueAtIso: new Date(nowMs - 3 * hr).toISOString(), // BREACHED + ESCALATED
      slaHours: 6,
      escalatedToRoleCode: 'SCHOOL_PRINCIPAL',
      beforeSnapshot: {
        receipt_no: 'RCP-2026-0081',
        status: 'VERIFIED',
        posted_debit_gl_1120: 145000,
        posted_credit_gl_1200: 145000,
      },
      afterSnapshot: {
        receipt_no: 'RCP-2026-0081',
        status: 'VOIDED',
        reversal_debit_gl_1200: 145000,
        reversal_credit_gl_1120: 145000,
        void_reason: 'Duplicate bank transfer reference KUR-2026-77412',
      },
      steps: [
        {
          id: 'tsk-102-1',
          stepOrder: 1,
          stepNameEn: 'Finance Manager Maker-Checker',
          stepNameAr: 'تحقق المدير المالي (Maker-Checker)',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          approvedCount: 0,
          targetRoleCode: 'FINANCE_MANAGER',
          escalatedToRoleCode: 'SCHOOL_PRINCIPAL',
          status: 'ESCALATED',
        },
      ],
      comments: [
        {
          id: 'cmt-102-1',
          authorNameEn: 'SLA Watchdog (Celery)',
          authorNameAr: 'مراقب SLA التلقائي',
          authorRole: 'SYSTEM_ESCALATION',
          body: 'SLA breached by 3h — auto-escalated to SCHOOL_PRINCIPAL with audit trail.',
          createdAtIso: new Date(nowMs - 3 * hr).toISOString(),
          attachmentUrl: `/media/${safeSlug}/approvals/bank-duplicate-proof-0081.png`,
          attachmentName: 'bank-duplicate-proof-0081.png',
        },
      ],
    },
    {
      id: 'apr-inst-103',
      referenceNo: 'APR-2026-0103',
      workflowId: 'wf-payroll-run',
      workflowNameEn: 'Executive Monthly Payroll Run',
      workflowNameAr: 'اعتماد مسير الرواتب الشهري التنفيذي',
      entityType: 'PAYROLL_RUN',
      entityId: 'PAY-2026-12',
      titleEn: 'December 2026 Multi-Campus Staff Payroll (14,850,000 YER)',
      titleAr: 'مسير رواتب الكادر لشهر ديسمبر 2026 (14,850,000 ر.ي)',
      campusId: 'main-sanaa',
      campusLabelEn: 'Main Campus — Sanaa',
      campusLabelAr: 'الفرع الرئيسي — صنعاء',
      makerUserId: 'usr-hr-01',
      makerNameEn: 'Nadia Al-Ahmadi',
      makerNameAr: 'أ. نادية الأحمدي',
      makerRole: 'HR_MANAGER',
      isMine: false,
      status: 'IN_PROGRESS',
      currentStepOrder: 3,
      resubmissionCount: 0,
      amountValue: 14850000,
      currency: 'YER',
      payloadSha256: 'e12d45a799f2c118204ab8c34011ff65028812cb719044fa312809ce921088aa',
      createdAtIso: new Date(nowMs - 20 * hr).toISOString(),
      dueAtIso: new Date(nowMs + 18 * hr).toISOString(), // ON_TRACK
      slaHours: 24,
      escalatedToRoleCode: null,
      beforeSnapshot: {
        payroll_period: '2026-12',
        status: 'DRAFT',
        headcount: 84,
        total_gross_yer: 14600000,
        total_net_yer: 14600000,
      },
      afterSnapshot: {
        payroll_period: '2026-12',
        status: 'APPROVED_POSTED',
        headcount: 86,
        total_gross_yer: 14850000,
        total_net_yer: 14850000,
        gl_debit_5200: 14850000,
        gl_credit_2100: 14850000,
      },
      steps: [
        {
          id: 'tsk-103-1',
          stepOrder: 1,
          stepNameEn: 'Accountant Ledger Balancing',
          stepNameAr: 'مطابقة القيود المحاسبية',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          approvedCount: 1,
          targetRoleCode: 'ACCOUNTANT',
          escalatedToRoleCode: null,
          status: 'APPROVED',
          decidedByName: 'Salwa Al-Haddad',
          decidedAtIso: new Date(nowMs - 16 * hr).toISOString(),
        },
        {
          id: 'tsk-103-2',
          stepOrder: 2,
          stepNameEn: 'Finance Manager Audit',
          stepNameAr: 'تدقيق المدير المالي',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          approvedCount: 1,
          targetRoleCode: 'FINANCE_MANAGER',
          escalatedToRoleCode: null,
          status: 'APPROVED',
          decidedByName: 'Tariq Al-Kholani',
          decidedAtIso: new Date(nowMs - 6 * hr).toISOString(),
        },
        {
          id: 'tsk-103-3',
          stepOrder: 3,
          stepNameEn: 'School Principal Release',
          stepNameAr: 'اعتماد وصرف مدير المدرسة',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          approvedCount: 0,
          targetRoleCode: 'SCHOOL_PRINCIPAL',
          escalatedToRoleCode: null,
          status: 'PENDING',
        },
      ],
      comments: [
        {
          id: 'cmt-103-1',
          authorNameEn: 'Nadia Al-Ahmadi',
          authorNameAr: 'أ. نادية الأحمدي',
          authorRole: 'HR_MANAGER',
          body: 'Added 2 newly contracted STEM lab instructors; GL debit/credit balanced.',
          createdAtIso: new Date(nowMs - 20 * hr).toISOString(),
          attachmentUrl: `/media/${safeSlug}/approvals/payroll-summary-2026-12.xlsx`,
          attachmentName: 'payroll-summary-2026-12.xlsx',
        },
      ],
    },
    {
      id: 'apr-inst-104',
      referenceNo: 'APR-2026-0104',
      workflowId: 'wf-ai-proposal',
      workflowNameEn: 'AI Copilot Proposed Mutation Gate',
      workflowNameAr: 'بوابة اعتماد مقترحات المساعد الذكي AI',
      entityType: 'AI_MUTATION_PROPOSAL',
      entityId: 'AI-PROP-772',
      titleEn: 'AI Proposal: Bulk Fee Reminder Schedule & 12 Late Installment Extensions',
      titleAr: 'مقترح الذكاء الاصطناعي: جدولة تذكيرات الرسوم وتمديد 12 قسطاً',
      campusId: 'boys-wing',
      campusLabelEn: 'Boys Wing',
      campusLabelAr: 'جناح البنين',
      makerUserId: 'usr-ai-copilot',
      makerNameEn: 'ERP Finance AI Copilot (Gemini)',
      makerNameAr: 'المساعد المالي الذكي (Gemini)',
      makerRole: 'AI_PROPOSER',
      isMine: false,
      status: 'IN_PROGRESS',
      currentStepOrder: 1,
      resubmissionCount: 0,
      payloadSha256: 'a901bc442e7781c3094fe2281aa9044d7721cb118842aa90bc124e8f7712c90e',
      createdAtIso: new Date(nowMs - 2 * hr).toISOString(),
      dueAtIso: new Date(nowMs + 6 * hr).toISOString(), // ON_TRACK
      slaHours: 8,
      escalatedToRoleCode: null,
      beforeSnapshot: {
        affected_invoices: 12,
        grace_period_days: 0,
        whatsapp_reminders: 'DISABLED',
      },
      afterSnapshot: {
        affected_invoices: 12,
        grace_period_days: 7,
        whatsapp_reminders: 'QUEUED_OUTBOX',
        ai_provider: 'CLOUD_GEMINI',
        pii_redacted: true,
      },
      steps: [
        {
          id: 'tsk-104-1',
          stepOrder: 1,
          stepNameEn: 'Human-in-the-Loop Executive Review',
          stepNameAr: 'المراجعة البشرية التنفيذية الإلزامية',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          approvedCount: 0,
          targetRoleCode: 'SCHOOL_PRINCIPAL',
          escalatedToRoleCode: null,
          status: 'PENDING',
        },
      ],
      comments: [],
    },
    {
      id: 'apr-inst-105',
      referenceNo: 'APR-2026-0105',
      workflowId: 'wf-grade-publish',
      workflowNameEn: 'Term Report Card Publication',
      workflowNameAr: 'نشر نتائج وشهادات الفصل الدراسي',
      entityType: 'GRADE_PUBLISH',
      entityId: 'TERM-2026-T1-G9',
      titleEn: 'Publish Term 1 Grade 9 Report Cards (48 Students)',
      titleAr: 'نشر شهادات الفصل الأول للصف التاسع (48 طالباً)',
      campusId: 'aden-branch',
      campusLabelEn: 'Aden Branch',
      campusLabelAr: 'فرع عدن',
      makerUserId: 'usr-principal-me',
      makerNameEn: 'Dr. Nadia Al-Shami',
      makerNameAr: 'د. نادية الشامي',
      makerRole: 'SCHOOL_PRINCIPAL',
      isMine: true,
      status: 'CHANGES_REQUESTED',
      currentStepOrder: 1,
      resubmissionCount: 1,
      payloadSha256: 'b44201f98a231c9082de7710aa49811bc23d8801fe4221a9043188d9e0021c7f',
      createdAtIso: new Date(nowMs - 26 * hr).toISOString(),
      dueAtIso: new Date(nowMs + 10 * hr).toISOString(),
      slaHours: 12,
      escalatedToRoleCode: null,
      beforeSnapshot: {
        grade_level: 'Grade 9 Preparatory',
        published_status: 'LOCKED_DRAFT',
        missing_science_lab_scores: 2,
      },
      afterSnapshot: {
        grade_level: 'Grade 9 Preparatory',
        published_status: 'PUBLISHED_WITH_QR',
        missing_science_lab_scores: 0,
        qr_signature_applied: true,
      },
      steps: [
        {
          id: 'tsk-105-1',
          stepOrder: 1,
          stepNameEn: 'Academic Director Quality Gate',
          stepNameAr: 'فحص جودة المدير الأكاديمي',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          approvedCount: 0,
          targetRoleCode: 'ACADEMIC_DIRECTOR',
          escalatedToRoleCode: null,
          status: 'CHANGES_REQUESTED',
          decidedByName: 'Prof. Mansour Al-Sharabi',
          decidedAtIso: new Date(nowMs - 5 * hr).toISOString(),
          comment: 'Please attach finalized Science Lab practical rubric scores for 2 transfer students.',
        },
        {
          id: 'tsk-105-2',
          stepOrder: 2,
          stepNameEn: 'Principal Publication Sign-Off',
          stepNameAr: 'توقيع واعتماد مدير المدرسة للنشر',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          approvedCount: 0,
          targetRoleCode: 'SCHOOL_PRINCIPAL',
          escalatedToRoleCode: null,
          status: 'PENDING',
        },
      ],
      comments: [
        {
          id: 'cmt-105-1',
          authorNameEn: 'Prof. Mansour Al-Sharabi',
          authorNameAr: 'أ. منصور الشرعبي',
          authorRole: 'ACADEMIC_DIRECTOR',
          body: 'Please attach finalized Science Lab practical rubric scores for 2 transfer students before resubmitting.',
          createdAtIso: new Date(nowMs - 5 * hr).toISOString(),
        },
      ],
    },
  ];
}

export function buildSeedDelegations(nowMs: number = Date.now()): ApprovalDelegationRecord[] {
  const day = 86_400_000;
  return [
    {
      id: 'del-01',
      delegatorNameEn: 'Dr. Nadia Al-Shami',
      delegatorNameAr: 'د. نادية الشامي',
      delegateUserId: 'usr-vp-02',
      delegateNameEn: 'Prof. Mansour Al-Sharabi',
      delegateNameAr: 'أ. منصور الشرعبي',
      delegateRole: 'ACADEMIC_DIRECTOR',
      workflowCode: 'WF_GRADE_PUBLISH',
      campusId: 'girls-wing',
      startsAtIso: new Date(nowMs - 1 * day).toISOString().slice(0, 16),
      endsAtIso: new Date(nowMs + 5 * day).toISOString().slice(0, 16),
      reason: 'Ministry education summit travel — academic grade sign-off coverage.',
      isActive: true,
    },
  ];
}

export const DELEGATE_CANDIDATES = [
  {
    userId: 'usr-vp-02',
    nameEn: 'Prof. Mansour Al-Sharabi',
    nameAr: 'أ. منصور الشرعبي',
    role: 'ACADEMIC_DIRECTOR',
  },
  {
    userId: 'usr-fin-01',
    nameEn: 'Tariq Al-Kholani',
    nameAr: 'أ. طارق الخولاني',
    role: 'FINANCE_MANAGER',
  },
  {
    userId: 'usr-hr-01',
    nameEn: 'Nadia Al-Ahmadi',
    nameAr: 'أ. نادية الأحمدي',
    role: 'HR_MANAGER',
  },
  {
    userId: 'usr-reg-01',
    nameEn: 'Khaled Al-Raimi',
    nameAr: 'أ. خالد الريمي',
    role: 'REGISTRAR',
  },
];
