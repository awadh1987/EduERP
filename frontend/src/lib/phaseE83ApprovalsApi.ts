import { clientApiFetch } from "@/lib/api";

export type NextApprovalEntityType =
  | "FEE_DISCOUNT"
  | "RECEIPT_VOID"
  | "BANK_RECEIPT_VERIFY"
  | "MANUAL_JOURNAL"
  | "PAYROLL_RUN"
  | "GRADE_PUBLISH"
  | "CURRICULUM_SIGN_OFF"
  | "REMOTE_EXAM_ADJUDICATION"
  | "STAFF_LEAVE"
  | "ADMISSION_OVERRIDE"
  | "DOCUMENT_SIGN"
  | "AI_MUTATION_PROPOSAL";

export type NextApprovalExecutionMode = "SEQUENTIAL" | "PARALLEL_QUORUM";
export type NextApprovalInstanceStatus =
  | "IN_PROGRESS"
  | "CHANGES_REQUESTED"
  | "APPROVED"
  | "REJECTED"
  | "CANCELLED";
export type NextApprovalSlaStatus = "ON_TRACK" | "DUE_SOON" | "BREACHED";

export interface NextApprovalConditionJson {
  min_amount?: number;
  max_amount?: number;
  min_discount_percent?: number;
  min_days?: number;
  sector?: "PRIVATE" | "PUBLIC";
}

export interface NextApprovalWorkflowStep {
  id: string;
  stepOrder: number;
  stepNameEn: string;
  stepNameAr: string;
  executionMode: NextApprovalExecutionMode;
  requiredApprovals: number;
  targetRoleCode: string;
  slaHours: number;
  escalationRoleCode: string;
  conditionJson: NextApprovalConditionJson;
  allowDelegation: boolean;
}

export interface NextApprovalWorkflow {
  id: string;
  code: string;
  nameEn: string;
  nameAr: string;
  entityType: NextApprovalEntityType;
  sectorScope: "ALL" | "PRIVATE" | "PUBLIC";
  campusScope: string;
  isActive: boolean;
  steps: NextApprovalWorkflowStep[];
}

export interface NextApprovalStepTask {
  id: string;
  stepOrder: number;
  stepNameEn: string;
  stepNameAr: string;
  executionMode: NextApprovalExecutionMode;
  requiredApprovals: number;
  approvedCount: number;
  targetRoleCode: string;
  escalatedToRoleCode: string | null;
  status: "PENDING" | "APPROVED" | "REJECTED" | "CHANGES_REQUESTED" | "ESCALATED" | "SKIPPED";
  decidedByName?: string;
}

export interface NextApprovalComment {
  id: string;
  authorNameEn: string;
  authorNameAr: string;
  authorRole: string;
  body: string;
  createdAtIso: string;
  attachmentUrl?: string | null;
}

export interface NextApprovalInstance {
  id: string;
  referenceNo: string;
  workflowId: string;
  entityType: NextApprovalEntityType;
  entityId: string;
  titleEn: string;
  titleAr: string;
  campusId: string;
  campusLabelEn: string;
  campusLabelAr: string;
  makerNameEn: string;
  makerNameAr: string;
  isMine: boolean;
  status: NextApprovalInstanceStatus;
  currentStepOrder: number;
  resubmissionCount: number;
  amountValue?: number;
  currency?: string;
  payloadSha256: string;
  dueAtIso: string;
  escalatedToRoleCode: string | null;
  beforeSnapshot: Record<string, unknown>;
  afterSnapshot: Record<string, unknown>;
  steps: NextApprovalStepTask[];
  comments: NextApprovalComment[];
}

export interface NextApprovalDelegation {
  id: string;
  delegateUserId: string;
  delegateNameEn: string;
  delegateNameAr: string;
  delegateRole: string;
  workflowCode: string;
  campusId: string;
  startsAtIso: string;
  endsAtIso: string;
  reason: string;
  isActive: boolean;
}

export const NEXT_APPROVAL_ENTITY_LABELS: Record<
  NextApprovalEntityType,
  { en: string; ar: string }
> = {
  FEE_DISCOUNT: { en: "Fee Discount Waiver", ar: "خصم وإعفاء رسوم" },
  RECEIPT_VOID: { en: "Receipt Void Reversal", ar: "إلغاء إيصال قبض" },
  BANK_RECEIPT_VERIFY: { en: "Bank Transfer Verify", ar: "التحقق من حوالة بنكية" },
  MANUAL_JOURNAL: { en: "Manual GL Journal", ar: "قيد يومية يدوي" },
  PAYROLL_RUN: { en: "Monthly Payroll Run", ar: "اعتماد مسير الرواتب" },
  GRADE_PUBLISH: { en: "Grade & Report Publish", ar: "نشر الدرجات والشهادات" },
  CURRICULUM_SIGN_OFF: { en: "Curriculum Sign-Off", ar: "اعتماد وحدة منهج" },
  REMOTE_EXAM_ADJUDICATION: { en: "Remote Exam Adjudication", ar: "الفصل في مخالفة اختبار" },
  STAFF_LEAVE: { en: "Staff Leave Request", ar: "طلب إجازة موظف" },
  ADMISSION_OVERRIDE: { en: "Admission Override", ar: "استثناء قبول وتسجيل" },
  DOCUMENT_SIGN: { en: "Official Document Sign", ar: "توقيع وثيقة رسمية" },
  AI_MUTATION_PROPOSAL: { en: "AI Copilot Proposal", ar: "مقترح المساعد الذكي AI" },
};

export const NEXT_APPROVAL_ROLES = [
  { code: "ACCOUNTANT", en: "Accountant", ar: "المحاسب" },
  { code: "FINANCE_MANAGER", en: "Finance Manager", ar: "المدير المالي" },
  { code: "SCHOOL_PRINCIPAL", en: "School Principal", ar: "مدير المدرسة" },
  { code: "ACADEMIC_DIRECTOR", en: "Academic Director", ar: "المدير الأكاديمي" },
  { code: "HR_MANAGER", en: "HR Manager", ar: "مدير الموارد البشرية" },
  { code: "BOARD_COMMITTEE", en: "Board Committee", ar: "لجنة مجلس الإدارة" },
  { code: "MINISTRY_AUDITOR", en: "Ministry Auditor", ar: "مراجع وزارة التربية" },
];

export const NEXT_APPROVAL_CAMPUSES = [
  { id: "ALL", en: "All Campuses", ar: "جميع الفروع" },
  { id: "main-sanaa", en: "Main Campus — Sanaa", ar: "الفرع الرئيسي — صنعاء" },
  { id: "girls-wing", en: "Girls Wing", ar: "جناح البنات" },
  { id: "boys-wing", en: "Boys Wing", ar: "جناح البنين" },
  { id: "aden-branch", en: "Aden Branch", ar: "فرع عدن" },
];

export const NEXT_DELEGATE_OPTIONS = [
  { userId: "usr-vp-02", nameEn: "Prof. Mansour Al-Sharabi", nameAr: "أ. منصور الشرعبي", role: "ACADEMIC_DIRECTOR" },
  { userId: "usr-fin-01", nameEn: "Tariq Al-Kholani", nameAr: "أ. طارق الخولاني", role: "FINANCE_MANAGER" },
  { userId: "usr-hr-01", nameEn: "Nadia Al-Ahmadi", nameAr: "أ. نادية الأحمدي", role: "HR_MANAGER" },
];

export function computeNextSlaStatus(
  dueAtIso: string,
  status: NextApprovalInstanceStatus,
): { slaStatus: NextApprovalSlaStatus; labelEn: string; labelAr: string } {
  if (status === "APPROVED" || status === "REJECTED" || status === "CANCELLED") {
    return { slaStatus: "ON_TRACK", labelEn: "Closed", labelAr: "مغلق" };
  }
  const diffHours = (Date.parse(dueAtIso) - Date.now()) / 3_600_000;
  if (Number.isNaN(diffHours) || diffHours > 4) {
    const hrs = Math.max(1, Math.round(Number.isNaN(diffHours) ? 12 : diffHours));
    return { slaStatus: "ON_TRACK", labelEn: `On Track (${hrs}h left)`, labelAr: `ضمن المهلة (${hrs} س)` };
  }
  if (diffHours <= 0) {
    const over = Math.max(1, Math.round(Math.abs(diffHours)));
    return { slaStatus: "BREACHED", labelEn: `Breached (${over}h overdue)`, labelAr: `متجاوز (+${over} س)` };
  }
  const left = Math.max(1, Math.ceil(diffHours));
  return { slaStatus: "DUE_SOON", labelEn: `Due Soon (${left}h left)`, labelAr: `قريب الانتهاء (${left} س)` };
}

export function computeNextJsonDiff(
  beforeObj: Record<string, unknown>,
  afterObj: Record<string, unknown>,
): Array<{ path: string; beforeVal: string; afterVal: string; kind: "ADDED" | "REMOVED" | "CHANGED" | "UNCHANGED" }> {
  const keys = Array.from(new Set([...Object.keys(beforeObj || {}), ...Object.keys(afterObj || {})])).sort();
  return keys.map((k) => {
    const hasB = Object.prototype.hasOwnProperty.call(beforeObj || {}, k);
    const hasA = Object.prototype.hasOwnProperty.call(afterObj || {}, k);
    const bRaw = beforeObj?.[k];
    const aRaw = afterObj?.[k];
    const fmt = (v: unknown) =>
      v === undefined ? "—" : typeof v === "number" ? v.toLocaleString("en-US") : typeof v === "string" ? v : JSON.stringify(v);
    let kind: "ADDED" | "REMOVED" | "CHANGED" | "UNCHANGED" = "UNCHANGED";
    if (!hasB && hasA) kind = "ADDED";
    else if (hasB && !hasA) kind = "REMOVED";
    else if (JSON.stringify(bRaw) !== JSON.stringify(aRaw)) kind = "CHANGED";
    return { path: k, beforeVal: hasB ? fmt(bRaw) : "—", afterVal: hasA ? fmt(aRaw) : "—", kind };
  });
}

export function createSeedNextWorkflows(): NextApprovalWorkflow[] {
  return [
    {
      id: "wf-fee-discount",
      code: "WF_FEE_DISCOUNT",
      nameEn: "High-Value Fee Discount Approval",
      nameAr: "اعتماد خصومات وإعفاءات الرسوم المرتفعة",
      entityType: "FEE_DISCOUNT",
      sectorScope: "PRIVATE",
      campusScope: "ALL",
      isActive: true,
      steps: [
        {
          id: "st-1",
          stepOrder: 1,
          stepNameEn: "Finance Manager Verification",
          stepNameAr: "مراجعة المدير المالي",
          executionMode: "SEQUENTIAL",
          requiredApprovals: 1,
          targetRoleCode: "FINANCE_MANAGER",
          slaHours: 12,
          escalationRoleCode: "SCHOOL_PRINCIPAL",
          conditionJson: { min_discount_percent: 10 },
          allowDelegation: true,
        },
        {
          id: "st-2",
          stepOrder: 2,
          stepNameEn: "Principal & Board Quorum Sign-Off",
          stepNameAr: "اعتماد النصاب (المدير ولجنة المجلس)",
          executionMode: "PARALLEL_QUORUM",
          requiredApprovals: 2,
          targetRoleCode: "BOARD_COMMITTEE",
          slaHours: 24,
          escalationRoleCode: "SCHOOL_PRINCIPAL",
          conditionJson: { min_discount_percent: 20, min_amount: 100000 },
          allowDelegation: false,
        },
      ],
    },
    {
      id: "wf-payroll-run",
      code: "WF_PAYROLL_RUN",
      nameEn: "Executive Monthly Payroll Run",
      nameAr: "اعتماد مسير الرواتب الشهري التنفيذي",
      entityType: "PAYROLL_RUN",
      sectorScope: "ALL",
      campusScope: "ALL",
      isActive: true,
      steps: [
        {
          id: "st-p1",
          stepOrder: 1,
          stepNameEn: "Accountant Ledger Balancing",
          stepNameAr: "مطابقة القيود المحاسبية",
          executionMode: "SEQUENTIAL",
          requiredApprovals: 1,
          targetRoleCode: "ACCOUNTANT",
          slaHours: 8,
          escalationRoleCode: "FINANCE_MANAGER",
          conditionJson: {},
          allowDelegation: true,
        },
        {
          id: "st-p2",
          stepOrder: 2,
          stepNameEn: "Finance Manager Audit",
          stepNameAr: "تدقيق المدير المالي",
          executionMode: "SEQUENTIAL",
          requiredApprovals: 1,
          targetRoleCode: "FINANCE_MANAGER",
          slaHours: 16,
          escalationRoleCode: "SCHOOL_PRINCIPAL",
          conditionJson: { min_amount: 500000 },
          allowDelegation: true,
        },
        {
          id: "st-p3",
          stepOrder: 3,
          stepNameEn: "School Principal Final Release",
          stepNameAr: "اعتماد وصرف مدير المدرسة",
          executionMode: "SEQUENTIAL",
          requiredApprovals: 1,
          targetRoleCode: "SCHOOL_PRINCIPAL",
          slaHours: 24,
          escalationRoleCode: "BOARD_COMMITTEE",
          conditionJson: { min_amount: 1000000 },
          allowDelegation: false,
        },
      ],
    },
  ];
}

export function createSeedNextInstances(tenantSlug = "alnoor-academy"): NextApprovalInstance[] {
  const hr = 3_600_000;
  const now = Date.now();
  return [
    {
      id: "apr-101",
      referenceNo: "APR-2026-0101",
      workflowId: "wf-fee-discount",
      entityType: "FEE_DISCOUNT",
      entityId: "INV-2026-4410",
      titleEn: "25% Sibling Scholarship Waiver — Salma & Yousef Al-Yafei",
      titleAr: "منحة خصم أشقاء 25% — سلمى ويوسف اليافعي",
      campusId: "girls-wing",
      campusLabelEn: "Girls Wing",
      campusLabelAr: "جناح البنات",
      makerNameEn: "Salwa Al-Haddad",
      makerNameAr: "أ. سلوى الحداد",
      isMine: false,
      status: "IN_PROGRESS",
      currentStepOrder: 2,
      resubmissionCount: 0,
      amountValue: 185000,
      currency: "YER",
      payloadSha256: "8f4a21c9b0d1e7a2f43188c6b9a0f12445d9e2c112a9881bc3e2d901a7e24b11",
      dueAtIso: new Date(now + 2.5 * hr).toISOString(),
      escalatedToRoleCode: null,
      beforeSnapshot: { invoice_no: "INV-2026-4410", discount_percent: 10, net_payable_yer: 666000 },
      afterSnapshot: { invoice_no: "INV-2026-4410", discount_percent: 25, net_payable_yer: 555000, waiver_policy: "SIBLING_HONOR_2026" },
      steps: [
        { id: "t-1", stepOrder: 1, stepNameEn: "Finance Manager", stepNameAr: "المدير المالي", executionMode: "SEQUENTIAL", requiredApprovals: 1, approvedCount: 1, targetRoleCode: "FINANCE_MANAGER", escalatedToRoleCode: null, status: "APPROVED" },
        { id: "t-2", stepOrder: 2, stepNameEn: "Board Quorum", stepNameAr: "نصاب المجلس", executionMode: "PARALLEL_QUORUM", requiredApprovals: 2, approvedCount: 1, targetRoleCode: "BOARD_COMMITTEE", escalatedToRoleCode: null, status: "PENDING" },
      ],
      comments: [
        {
          id: "c-1",
          authorNameEn: "Salwa Al-Haddad",
          authorNameAr: "أ. سلوى الحداد",
          authorRole: "ACCOUNTANT",
          body: "Attached verified sibling enrollment certificate.",
          createdAtIso: new Date(now - 6 * hr).toISOString(),
          attachmentUrl: `/media/${tenantSlug}/approvals/sibling-waiver-4410.pdf`,
        },
      ],
    },
    {
      id: "apr-102",
      referenceNo: "APR-2026-0102",
      workflowId: "wf-receipt-void",
      entityType: "RECEIPT_VOID",
      entityId: "RCP-2026-0081",
      titleEn: "Void Duplicate Bank Slip RCP-2026-0081 (145,000 YER)",
      titleAr: "إلغاء إيصال حوالة مكرر RCP-2026-0081 (145,000 ر.ي)",
      campusId: "main-sanaa",
      campusLabelEn: "Main Campus — Sanaa",
      campusLabelAr: "الفرع الرئيسي — صنعاء",
      makerNameEn: "Yasser Al-Zubairi",
      makerNameAr: "أ. ياسر الزبيري",
      isMine: false,
      status: "IN_PROGRESS",
      currentStepOrder: 1,
      resubmissionCount: 0,
      amountValue: 145000,
      currency: "YER",
      payloadSha256: "3c1f0e889ab277145d01941cc2b9a722a1170fe3a4e1780291aa81320f6b1e04",
      dueAtIso: new Date(now - 3 * hr).toISOString(),
      escalatedToRoleCode: "SCHOOL_PRINCIPAL",
      beforeSnapshot: { receipt_no: "RCP-2026-0081", status: "VERIFIED", debit_gl_1120: 145000 },
      afterSnapshot: { receipt_no: "RCP-2026-0081", status: "VOIDED", reversal_credit_gl_1120: 145000 },
      steps: [
        { id: "t-21", stepOrder: 1, stepNameEn: "Finance Maker-Checker", stepNameAr: "تدقيق المدير المالي", executionMode: "SEQUENTIAL", requiredApprovals: 1, approvedCount: 0, targetRoleCode: "FINANCE_MANAGER", escalatedToRoleCode: "SCHOOL_PRINCIPAL", status: "ESCALATED" },
      ],
      comments: [],
    },
    {
      id: "apr-105",
      referenceNo: "APR-2026-0105",
      workflowId: "wf-grade-publish",
      entityType: "GRADE_PUBLISH",
      entityId: "TERM-2026-T1-G9",
      titleEn: "Publish Term 1 Grade 9 Report Cards (48 Students)",
      titleAr: "نشر شهادات الفصل الأول للصف التاسع (48 طالباً)",
      campusId: "aden-branch",
      campusLabelEn: "Aden Branch",
      campusLabelAr: "فرع عدن",
      makerNameEn: "Dr. Nadia Al-Shami",
      makerNameAr: "د. نادية الشامي",
      isMine: true,
      status: "CHANGES_REQUESTED",
      currentStepOrder: 1,
      resubmissionCount: 1,
      payloadSha256: "b44201f98a231c9082de7710aa49811bc23d8801fe4221a9043188d9e0021c7f",
      dueAtIso: new Date(now + 10 * hr).toISOString(),
      escalatedToRoleCode: null,
      beforeSnapshot: { grade_level: "Grade 9", published_status: "LOCKED_DRAFT", missing_lab_scores: 2 },
      afterSnapshot: { grade_level: "Grade 9", published_status: "PUBLISHED_WITH_QR", missing_lab_scores: 0 },
      steps: [
        { id: "t-51", stepOrder: 1, stepNameEn: "Academic Director", stepNameAr: "المدير الأكاديمي", executionMode: "SEQUENTIAL", requiredApprovals: 1, approvedCount: 0, targetRoleCode: "ACADEMIC_DIRECTOR", escalatedToRoleCode: null, status: "CHANGES_REQUESTED" },
      ],
      comments: [],
    },
  ];
}

export function createSeedNextDelegations(): NextApprovalDelegation[] {
  const day = 86_400_000;
  const now = Date.now();
  return [
    {
      id: "del-next-1",
      delegateUserId: "usr-vp-02",
      delegateNameEn: "Prof. Mansour Al-Sharabi",
      delegateNameAr: "أ. منصور الشرعبي",
      delegateRole: "ACADEMIC_DIRECTOR",
      workflowCode: "WF_FEE_DISCOUNT",
      campusId: "girls-wing",
      startsAtIso: new Date(now - day).toISOString().slice(0, 16),
      endsAtIso: new Date(now + 4 * day).toISOString().slice(0, 16),
      reason: "Ministry summit travel coverage.",
      isActive: true,
    },
  ];
}

// Live Backend API Wrappers (Phase E8.1–E8.2)
export async function decideApprovalInstanceApi(
  instanceId: string,
  action: "approve" | "reject" | "request-changes",
  payload: { comment?: string; payload_sha256: string },
  idempotencyKey: string,
  locale: "ar" | "en",
) {
  return clientApiFetch(`/api/v1/approvals/instances/${instanceId}/${action}`, {
    method: "POST",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function resubmitApprovalInstanceApi(
  instanceId: string,
  payload: { comment: string; after_snapshot: Record<string, unknown> },
  locale: "ar" | "en",
) {
  return clientApiFetch(`/api/v1/approvals/instances/${instanceId}/resubmit`, {
    method: "POST",
    locale,
    body: JSON.stringify(payload),
  });
}

export async function uploadApprovalAttachmentApi(
  instanceId: string,
  file: File,
  locale: "ar" | "en",
) {
  const form = new FormData();
  form.append("file", file);
  return clientApiFetch(`/api/v1/approvals/instances/${instanceId}/attachments`, {
    method: "POST",
    locale,
    body: form,
  });
}

export async function createDelegationApi(
  payload: {
    delegate_user_id: string;
    workflow_code: string | null;
    campus_id: string | null;
    starts_at: string;
    ends_at: string;
    reason: string;
  },
  locale: "ar" | "en",
) {
  return clientApiFetch("/api/v1/approvals/delegations", {
    method: "POST",
    locale,
    body: JSON.stringify(payload),
  });
}

export async function revokeDelegationApi(delegationId: string, locale: "ar" | "en") {
  return clientApiFetch(`/api/v1/approvals/delegations/${delegationId}/revoke`, {
    method: "PATCH",
    locale,
  });
}

export async function saveWorkflowDefinitionApi(
  workflowId: string,
  payload: { name_en: string; name_ar: string; sector_scope: string; is_active: boolean },
  locale: "ar" | "en",
) {
  return clientApiFetch(`/api/v1/approvals/workflows/${workflowId}`, {
    method: "PATCH",
    locale,
    body: JSON.stringify(payload),
  });
}
