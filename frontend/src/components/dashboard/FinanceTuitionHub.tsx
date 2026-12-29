"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { executeOrQueueOfflineMutation } from "@/lib/offlineOutbox";
import { useLocale } from "@/lib/i18n";
import {
  getInstitutionTerms,
  POLICY_LABELS,
  type SectorInstitutionPolicy,
  type TuitionBillingMode,
} from "@/lib/institutionTerms";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";
import {
  TenantPaymentMethodsTab,
  TenantPaymentSubmissionsTab,
} from "@/components/dashboard/TenantPaymentMethodsPanel";
type FinanceTab =
  | "grade_pricing"
  | "installment_plans"
  | "student_tuition"
  | "collections"
  | "payment_methods"
  | "payment_submissions"
  | "revenue_aging";

interface FinanceTuitionHubProps {
  activeCampusId?: string;
  activeYearId?: string;
  policy?: SectorInstitutionPolicy | null;
}

interface CampusRow {
  id: string;
  name_en?: string;
  name_ar?: string;
}

interface YearRow {
  id: string;
  name?: string;
  is_current?: boolean;
}

interface GradeRow {
  id: string;
  code?: string;
  level_type?: string;
  name_en?: string;
  name_ar?: string;
}

interface StudentRow {
  id: string;
  admission_no?: string;
  full_name_en?: string;
  full_name_ar?: string;
}

interface FeeStructureRow {
  id: string;
  campus_id: string;
  academic_year_id: string;
  program_grade_id?: string | null;
  grade_code?: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  fee_category: string;
  name_en: string;
  name_ar: string;
  amount: number;
  currency_code: string;
  revenue_account_code: string;
  is_mandatory: boolean;
  is_deferred_revenue: boolean;
  recognition_months: number;
  is_active: boolean;
}

interface PlanPartSpec {
  part_no?: number;
  label_en: string;
  label_ar: string;
  percentage?: number;
  offset_days: number;
}

interface InstallmentPlanRow {
  id: string;
  campus_id: string;
  academic_year_id: string;
  code: string;
  name_en: string;
  name_ar: string;
  plan_type: string;
  parts_count: number;
  late_fee_amount: number;
  late_fee_grace_days: number;
  schedule_spec: PlanPartSpec[];
  is_default: boolean;
  is_active: boolean;
}

interface AssignmentRow {
  id: string;
  student_id: string;
  admission_no: string;
  full_name_en: string;
  full_name_ar: string;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  invoice_id: string;
  invoice_no: string;
  invoice_status: string;
  gross_amount: number;
  discount_amount: number;
  net_amount: number;
  paid_amount: number;
  credited_amount: number;
  remaining_balance: number;
  currency_code: string;
  discount_reason?: string | null;
  installments_count: number;
}

interface InstallmentRow {
  id: string;
  invoice_id: string;
  invoice_no: string;
  currency_code: string;
  installment_no: number;
  label_en: string;
  label_ar: string;
  due_date: string;
  amount: number;
  paid_amount: number;
  remaining_amount: number;
  late_fee_accrued: number;
  status: string;
  amendment_notes?: string | null;
}

interface StatementData {
  student: { id: string; admission_no: string; full_name_en: string; full_name_ar: string };
  currency_code: string;
  total_invoiced: number;
  total_paid: number;
  total_credited: number;
  total_refunded: number;
  advance_credit_balance: number;
  closing_ar_balance: number;
  entries: Array<{
    date: string;
    type: string;
    ref_no: string;
    description_en: string;
    description_ar: string;
    debit: number;
    credit: number;
    running_balance: number;
    currency_code: string;
  }>;
  installments: InstallmentRow[];
}

interface ReceiptRow {
  id: string;
  receipt_no: string;
  invoice_id: string;
  student_id: string;
  student_name_en?: string;
  student_name_ar?: string;
  amount: number;
  currency_code?: string;
  payment_method: string;
  external_reference?: string | null;
  verification_status: string;
}

interface CreditNoteRow {
  id: string;
  credit_note_no: string;
  invoice_id: string;
  invoice_no: string;
  student_id: string;
  full_name_en: string;
  full_name_ar: string;
  issue_date: string;
  amount: number;
  currency_code: string;
  reason: string;
  status: string;
}

interface RefundRow {
  id: string;
  refund_no: string;
  student_id: string;
  full_name_en: string;
  full_name_ar: string;
  refund_date: string;
  amount: number;
  currency_code: string;
  refund_method: string;
  reason: string;
  status: string;
}

interface RevRecRunRow {
  id: string;
  period_month: string;
  run_date: string;
  invoices_processed: number;
  total_gross_recognized: number;
  total_discount_recognized: number;
  total_net_recognized: number;
  journal_entry_id?: string | null;
}

interface RevRecPreviewData {
  period_month: string;
  run_date: string;
  already_run?: boolean;
  invoices_processed: number;
  total_gross_recognized: number;
  total_discount_recognized: number;
  total_net_recognized: number;
  items?: Array<{
    invoice_id: string;
    invoice_no: string;
    gross_amount: number;
    discount_amount: number;
    net_amount: number;
  }>;
}

interface ArAgingData {
  as_of_date: string;
  base_currency: string;
  total_receivable: number;
  buckets: {
    current: number;
    days_1_30: number;
    days_31_60: number;
    days_61_90: number;
    days_90_plus: number;
  };
  items: Array<{
    invoice_id: string;
    invoice_no: string;
    student_id: string;
    student_name_en: string;
    student_name_ar: string;
    due_date: string;
    days_overdue: number;
    bucket: string;
    open_base_amount: number;
  }>;
}

function statusBadgeClass(status: string): string {
  switch (status) {
    case "PAID":
    case "VERIFIED":
    case "POSTED":
      return "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300";
    case "PARTIALLY_PAID":
    case "PENDING_VERIFICATION":
      return "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300";
    case "OVERDUE":
    case "REJECTED":
      return "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300";
    default:
      return "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
  }
}

export default function FinanceTuitionHub({
  activeCampusId,
  activeYearId,
  policy: policyProp,
}: FinanceTuitionHubProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [tab, setTab] = useState<FinanceTab>("grade_pricing");
  const [pendingSubmissionsCount, setPendingSubmissionsCount] = useState<number>(0);

  useEffect(() => {
    clientApiFetch<{ pending_count?: number }>(
      "/api/v1/finance/payment-submissions?status=PENDING_REVIEW",
      { locale },
    )
      .then((res) => setPendingSubmissionsCount(Number(res?.pending_count || 0)))
      .catch(() => {});
  }, [locale]);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // Adaptive Sector × Institution policy state
  const [bootstrapPolicy, setBootstrapPolicy] = useState<SectorInstitutionPolicy | null>(
    policyProp || null,
  );
  useEffect(() => {
    if (policyProp) {
      setBootstrapPolicy(policyProp);
      return;
    }
    clientApiFetch<{ policy?: SectorInstitutionPolicy }>("/api/v1/tenant/bootstrap", { locale })
      .then((res) => {
        if (res?.policy) setBootstrapPolicy(res.policy);
      })
      .catch(() => {});
  }, [policyProp, locale]);

  const billingMode: TuitionBillingMode =
    bootstrapPolicy?.tuition_billing_mode || "COMMERCIAL_INSTALLMENTS";
  const allowCommercialLateFees =
    bootstrapPolicy?.allow_commercial_late_fees ?? true;
  const instTerms = useMemo(
    () => getInstitutionTerms(bootstrapPolicy?.institution_type || "K12_SCHOOL", locale),
    [bootstrapPolicy?.institution_type, locale],
  );

  // University Per-Credit-Hour Calculator Helper state
  const [creditCalc, setCreditCalc] = useState({
    program_grade_id: "",
    creditHours: 15,
    ratePerCredit: 75,
    labAndRegFees: 120,
    programNameEn: "Semester Credit-Hour Tuition",
    programNameAr: "رسوم الساعات المعتمدة للفصل الدراسي",
  });
  const [savingCreditCalc, setSavingCreditCalc] = useState(false);
  const creditCalcTotal = useMemo(
    () =>
      Math.max(
        0,
        Number(creditCalc.creditHours || 0) * Number(creditCalc.ratePerCredit || 0) +
          Number(creditCalc.labAndRegFees || 0),
      ),
    [creditCalc.creditHours, creditCalc.ratePerCredit, creditCalc.labAndRegFees],
  );

  // Reference context
  const [campuses, setCampuses] = useState<CampusRow[]>([]);
  const [years, setYears] = useState<YearRow[]>([]);
  const [grades, setGrades] = useState<GradeRow[]>([]);
  const [students, setStudents] = useState<StudentRow[]>([]);

  const effectiveCampusId = activeCampusId || campuses[0]?.id || "";
  const effectiveYearId =
    activeYearId || years.find((y) => y.is_current)?.id || years[0]?.id || "";

  // Domain datasets
  const [feeStructures, setFeeStructures] = useState<FeeStructureRow[]>([]);
  const [installmentPlans, setInstallmentPlans] = useState<InstallmentPlanRow[]>([]);
  const [assignments, setAssignments] = useState<AssignmentRow[]>([]);
  const [receipts, setReceipts] = useState<ReceiptRow[]>([]);
  const [creditNotes, setCreditNotes] = useState<CreditNoteRow[]>([]);
  const [refunds, setRefunds] = useState<RefundRow[]>([]);
  const [revRecRuns, setRevRecRuns] = useState<RevRecRunRow[]>([]);
  const [revRecPreview, setRevRecPreview] = useState<RevRecPreviewData | null>(null);
  const [arAging, setArAging] = useState<ArAgingData | null>(null);

  // Searches & filters
  const [feeSearch, setFeeSearch] = useState("");
  const [gradeFilter, setGradeFilter] = useState("");
  const [assignSearch, setAssignSearch] = useState("");
  const [receiptSearch, setReceiptSearch] = useState("");

  // Shared modal state
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deletingItem, setDeletingItem] = useState<{ url: string; label: string } | null>(null);

  // Tab 1: Fee structure modal
  const [feeModalOpen, setFeeModalOpen] = useState(false);
  const [editingFee, setEditingFee] = useState<FeeStructureRow | null>(null);
  const [feeForm, setFeeForm] = useState({
    program_grade_id: "",
    fee_category: "TUITION",
    name_en: "",
    name_ar: "",
    amount: "1200",
    currency_code: "USD",
    revenue_account_code: "4100",
    is_mandatory: true,
    is_deferred_revenue: true,
    recognition_months: 10,
  });

  // Tab 2: Installment plan modal
  const [planModalOpen, setPlanModalOpen] = useState(false);
  const [editingPlan, setEditingPlan] = useState<InstallmentPlanRow | null>(null);
  const [planForm, setPlanForm] = useState({
    code: "",
    name_en: "",
    name_ar: "",
    plan_type: "TERMLY",
    parts_count: 3,
    late_fee_amount: "0",
    late_fee_grace_days: 7,
    is_default: false,
    custom_parts: [
      { label_en: "Part 1", label_ar: "القسط الأول", percentage: 40, offset_days: 0 },
      { label_en: "Part 2", label_ar: "القسط الثاني", percentage: 30, offset_days: 90 },
      { label_en: "Part 3", label_ar: "القسط الثالث", percentage: 30, offset_days: 180 },
    ],
  });

  // Tab 3: Single & Bulk student assignment + Installments + Amend + Statement
  const [assignModalOpen, setAssignModalOpen] = useState(false);
  const [assignForm, setAssignForm] = useState({
    student_id: "",
    program_grade_id: "",
    installment_plan_id: "",
    auto_apply_sibling_discount: true,
    custom_discount_mode: "" as "" | "PERCENT" | "FIXED",
    custom_discount_value: "0",
    discount_reason: "",
    first_due_date: new Date().toISOString().slice(0, 10),
    recognition_months: 10,
  });
  const [bulkModalOpen, setBulkModalOpen] = useState(false);
  const [bulkForm, setBulkForm] = useState({
    program_grade_id: "",
    installment_plan_id: "",
    auto_apply_sibling_discount: true,
    first_due_date: new Date().toISOString().slice(0, 10),
    recognition_months: 10,
  });
  const [expandedStudentId, setExpandedStudentId] = useState<string | null>(null);
  const [studentInstallments, setStudentInstallments] = useState<InstallmentRow[]>([]);
  const [amendModalOpen, setAmendModalOpen] = useState(false);
  const [amendingInst, setAmendingInst] = useState<InstallmentRow | null>(null);
  const [amendForm, setAmendForm] = useState({
    action: "EXTEND_DUE_DATE" as "EXTEND_DUE_DATE" | "SPLIT",
    new_due_date: "",
    split_amt_1: "",
    split_date_1: "",
    split_amt_2: "",
    split_date_2: "",
    reason: "",
  });
  const [statementOpen, setStatementOpen] = useState(false);
  const [statementData, setStatementData] = useState<StatementData | null>(null);

  // Tab 4: Collect payment, credit note, refund, late fee modals
  const [collectModalOpen, setCollectModalOpen] = useState(false);
  const [collectForm, setCollectForm] = useState({
    student_id: "",
    installment_id: "",
    amount: "",
    payment_method: "CASH",
    external_reference: "",
    auto_allocate_fifo: true,
  });
  const [collectStudentInsts, setCollectStudentInsts] = useState<InstallmentRow[]>([]);

  const [cnModalOpen, setCnModalOpen] = useState(false);
  const [cnForm, setCnForm] = useState({ invoice_id: "", amount: "", reason: "" });

  const [refundModalOpen, setRefundModalOpen] = useState(false);
  const [refundForm, setRefundForm] = useState({
    student_id: "",
    amount: "",
    refund_method: "BANK_TRANSFER",
    external_reference: "",
    reason: "",
  });

  const [lateFeeModalOpen, setLateFeeModalOpen] = useState(false);
  const [lateFeeForm, setLateFeeForm] = useState({ late_fee_amount: "25", grace_days: 7 });

  // Tab 5: Revenue recognition month
  const [revRecMonth, setRevRecMonth] = useState(() => new Date().toISOString().slice(0, 7));

  const loadReferenceData = useCallback(async () => {
    const [cRows, yRows, gRows, sRes] = await Promise.all([
      clientApiFetch<CampusRow[]>("/api/v1/campuses", { locale }).catch(() => []),
      clientApiFetch<YearRow[]>("/api/v1/academics/years", { locale }).catch(() => []),
      clientApiFetch<GradeRow[]>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<StudentRow[] | { items?: StudentRow[] }>("/api/v1/sis/students", { locale }).catch(() => []),
    ]);
    setCampuses(Array.isArray(cRows) ? cRows : []);
    setYears(Array.isArray(yRows) ? yRows : []);
    setGrades(Array.isArray(gRows) ? gRows : []);
    setStudents(Array.isArray(sRes) ? sRes : sRes.items || []);
  }, [locale]);

  useEffect(() => {
    loadReferenceData();
  }, [loadReferenceData]);

  const loadTabData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    const cq = effectiveCampusId ? `?campus_id=${encodeURIComponent(effectiveCampusId)}` : "";
    try {
      if (tab === "grade_pricing") {
        const rows = await clientApiFetch<FeeStructureRow[]>(
          `/api/v1/finance/tuition/fee-structures${cq}`,
          { locale },
        );
        setFeeStructures(Array.isArray(rows) ? rows : []);
      } else if (tab === "installment_plans") {
        const rows = await clientApiFetch<InstallmentPlanRow[]>(
          `/api/v1/finance/tuition/installment-plans${cq}`,
          { locale },
        );
        setInstallmentPlans(Array.isArray(rows) ? rows : []);
      } else if (tab === "student_tuition") {
        const [aRows, pRows] = await Promise.all([
          clientApiFetch<AssignmentRow[]>(`/api/v1/finance/tuition/assignments${cq}`, { locale }),
          clientApiFetch<InstallmentPlanRow[]>(`/api/v1/finance/tuition/installment-plans${cq}`, { locale }).catch(() => []),
        ]);
        setAssignments(Array.isArray(aRows) ? aRows : []);
        setInstallmentPlans(Array.isArray(pRows) ? pRows : []);
      } else if (tab === "collections") {
        const [rcp, cns, rfds, asg] = await Promise.all([
          clientApiFetch<ReceiptRow[]>("/api/v1/finance/receipts", { locale }).catch(() => []),
          clientApiFetch<CreditNoteRow[]>(`/api/v1/finance/tuition/credit-notes${cq}`, { locale }).catch(() => []),
          clientApiFetch<RefundRow[]>(`/api/v1/finance/tuition/refunds${cq}`, { locale }).catch(() => []),
          clientApiFetch<AssignmentRow[]>(`/api/v1/finance/tuition/assignments${cq}`, { locale }).catch(() => []),
        ]);
        setReceipts(Array.isArray(rcp) ? rcp : []);
        setCreditNotes(Array.isArray(cns) ? cns : []);
        setRefunds(Array.isArray(rfds) ? rfds : []);
        setAssignments(Array.isArray(asg) ? asg : []);
      } else if (tab === "revenue_aging") {
        const [runs, aging] = await Promise.all([
          clientApiFetch<RevRecRunRow[]>(`/api/v1/finance/tuition/revenue-recognition/runs${cq}`, { locale }).catch(() => []),
          clientApiFetch<ArAgingData>(`/api/v1/finance/reports/ar-aging${cq}`, { locale }).catch(() => null),
        ]);
        setRevRecRuns(Array.isArray(runs) ? runs : []);
        setArAging(aging);
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load finance module data.");
    } finally {
      setLoading(false);
    }
  }, [tab, effectiveCampusId, locale]);

  useEffect(() => {
    loadTabData();
  }, [loadTabData]);

  const loadStudentSchedule = useCallback(
    async (studentId: string) => {
      try {
        const rows = await clientApiFetch<InstallmentRow[]>(
          `/api/v1/finance/tuition/students/${studentId}/installments`,
          { locale },
        );
        setStudentInstallments(Array.isArray(rows) ? rows : []);
      } catch {
        setStudentInstallments([]);
      }
    },
    [locale],
  );

  // Filtered datasets
  const filteredFees = useMemo(() => {
    const q = feeSearch.trim().toLowerCase();
    return feeStructures.filter((f) => {
      if (gradeFilter && (f.program_grade_id || "") !== gradeFilter) return false;
      if (!q) return true;
      return (
        f.name_en.toLowerCase().includes(q) ||
        f.name_ar.toLowerCase().includes(q) ||
        f.fee_category.toLowerCase().includes(q) ||
        (f.grade_name_en || "").toLowerCase().includes(q)
      );
    });
  }, [feeStructures, feeSearch, gradeFilter]);

  const filteredAssignments = useMemo(() => {
    const q = assignSearch.trim().toLowerCase();
    if (!q) return assignments;
    return assignments.filter(
      (a) =>
        a.invoice_no.toLowerCase().includes(q) ||
        a.full_name_en.toLowerCase().includes(q) ||
        a.full_name_ar.toLowerCase().includes(q) ||
        a.admission_no.toLowerCase().includes(q),
    );
  }, [assignments, assignSearch]);

  const filteredReceipts = useMemo(() => {
    const q = receiptSearch.trim().toLowerCase();
    if (!q) return receipts;
    return receipts.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
  }, [receipts, receiptSearch]);

  // Handlers — Tab 1: Fee Structure CRUD
  async function handleSaveFee(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      if (editingFee) {
        await clientApiFetch(`/api/v1/finance/tuition/fee-structures/${editingFee.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            program_grade_id: feeForm.program_grade_id || null,
            fee_category: feeForm.fee_category,
            name_en: feeForm.name_en.trim(),
            name_ar: feeForm.name_ar.trim(),
            amount: Number(feeForm.amount),
            currency_code: feeForm.currency_code.toUpperCase(),
            revenue_account_code: feeForm.revenue_account_code.trim(),
            is_mandatory: feeForm.is_mandatory,
            is_deferred_revenue: feeForm.is_deferred_revenue,
            recognition_months: Number(feeForm.recognition_months),
          }),
        });
        setNotice(isAr ? "تم تحديث هيكل الرسوم بنجاح." : "Fee structure updated.");
      } else {
        if (!effectiveCampusId || !effectiveYearId) {
          throw new Error(isAr ? "يرجى التأكد من وجود فرع وسنة دراسية فعّالة." : "Active campus and academic year are required.");
        }
        await clientApiFetch("/api/v1/finance/tuition/fee-structures", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: effectiveCampusId,
            academic_year_id: effectiveYearId,
            program_grade_id: feeForm.program_grade_id || null,
            fee_category: feeForm.fee_category,
            name_en: feeForm.name_en.trim(),
            name_ar: feeForm.name_ar.trim(),
            amount: Number(feeForm.amount),
            currency_code: feeForm.currency_code.toUpperCase(),
            revenue_account_code: feeForm.revenue_account_code.trim(),
            is_mandatory: feeForm.is_mandatory,
            is_deferred_revenue: feeForm.is_deferred_revenue,
            recognition_months: Number(feeForm.recognition_months),
          }),
        });
        setNotice(
          isAr
            ? `تمت إضافة هيكل الرسوم لـ${terms.programSingular} بنجاح.`
            : `${terms.programSingular} fee structure created.`,
        );
      }
      setFeeModalOpen(false);
      await loadTabData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save fee structure.");
    } finally {
      setBusy(false);
    }
  }

  // Direct persistence from University Per-Credit-Hour Calculator to PostgreSQL
  async function handlePersistCreditCalcFee() {
    setSavingCreditCalc(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      if (!effectiveCampusId || !effectiveYearId) {
        throw new Error(
          isAr
            ? "يرجى التأكد من وجود فرع وعام جامعي فعّال أولاً."
            : "An active campus and academic year are required first.",
        );
      }
      const universityPrograms = grades.filter(
        (g) => g.level_type === "UNIVERSITY_PROGRAM" || g.level_type === "COLLEGE_PROGRAM",
      );
      const targetProgramId =
        creditCalc.program_grade_id || universityPrograms[0]?.id || grades[0]?.id || null;
      const targetProgram = grades.find((g) => g.id === targetProgramId);
      const progLabelEn = targetProgram?.name_en || creditCalc.programNameEn;
      const progLabelAr = targetProgram?.name_ar || creditCalc.programNameAr;

      await clientApiFetch("/api/v1/finance/tuition/fee-structures", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: effectiveCampusId,
          academic_year_id: effectiveYearId,
          program_grade_id: targetProgramId,
          fee_category: "TUITION",
          name_en: `${progLabelEn} (${creditCalc.creditHours} Cr × ${creditCalc.ratePerCredit})`.slice(0, 150),
          name_ar: `${progLabelAr} (${creditCalc.creditHours} ساعة × ${creditCalc.ratePerCredit})`.slice(0, 150),
          amount: Number(creditCalcTotal.toFixed(2)),
          currency_code: "USD",
          revenue_account_code: "4100",
          is_mandatory: true,
          is_deferred_revenue: true,
          recognition_months: 4,
        }),
      });
      setNotice(
        isAr
          ? `تم اعتماد وحفظ رسم الساعات المعتمدة لـ (${progLabelAr}) بمبلغ ${creditCalcTotal.toFixed(2)} USD في قاعدة البيانات.`
          : `Persisted credit-hour fee structure for (${progLabelEn}) at ${creditCalcTotal.toFixed(2)} USD.`,
      );
      await loadTabData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to persist credit-hour fee.");
    } finally {
      setSavingCreditCalc(false);
    }
  }

  // Handlers — Tab 2: Installment Plan CRUD
  async function handleSavePlan(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      const spec =
        planForm.plan_type === "CUSTOM"
          ? planForm.custom_parts.map((p, idx) => ({
              part_no: idx + 1,
              label_en: p.label_en.trim() || `Part ${idx + 1}`,
              label_ar: p.label_ar.trim() || `القسط ${idx + 1}`,
              percentage: Number(p.percentage),
              offset_days: Number(p.offset_days),
            }))
          : undefined;
      if (editingPlan) {
        await clientApiFetch(`/api/v1/finance/tuition/installment-plans/${editingPlan.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: planForm.name_en.trim(),
            name_ar: planForm.name_ar.trim(),
            late_fee_amount: Number(planForm.late_fee_amount),
            late_fee_grace_days: Number(planForm.late_fee_grace_days),
            is_default: planForm.is_default,
            ...(spec ? { schedule_spec: spec } : {}),
          }),
        });
        setNotice(isAr ? "تم تحديث خطة الأقساط." : "Installment plan template updated.");
      } else {
        await clientApiFetch("/api/v1/finance/tuition/installment-plans", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: effectiveCampusId,
            academic_year_id: effectiveYearId,
            code: planForm.code.trim().toUpperCase(),
            name_en: planForm.name_en.trim(),
            name_ar: planForm.name_ar.trim(),
            plan_type: planForm.plan_type,
            parts_count: Number(planForm.parts_count),
            late_fee_amount: Number(planForm.late_fee_amount),
            late_fee_grace_days: Number(planForm.late_fee_grace_days),
            is_default: planForm.is_default,
            ...(spec ? { schedule_spec: spec } : {}),
          }),
        });
        setNotice(isAr ? "تم إنشاء خطة الأقساط بنجاح." : "Installment plan template created.");
      }
      setPlanModalOpen(false);
      await loadTabData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save installment plan.");
    } finally {
      setBusy(false);
    }
  }

  // Handlers — Tab 3: Assign Tuition (Single & Bulk) + Amend + Statement
  async function handleAssignStudent(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/tuition/assignments", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_id: assignForm.student_id,
          campus_id: effectiveCampusId,
          academic_year_id: effectiveYearId,
          program_grade_id: assignForm.program_grade_id || null,
          installment_plan_id: assignForm.installment_plan_id || null,
          auto_apply_sibling_discount: assignForm.auto_apply_sibling_discount,
          custom_discount_mode: assignForm.custom_discount_mode || null,
          custom_discount_value: Number(assignForm.custom_discount_value || 0),
          discount_reason: assignForm.discount_reason.trim() || null,
          first_due_date: assignForm.first_due_date || null,
          recognition_months: Number(assignForm.recognition_months),
        }),
      });
      setAssignModalOpen(false);
      setNotice(
        isAr
          ? "تم ربط الرسوم وتوليد جدول الأقساط وترحيل الإيراد المؤجل (2100) بنجاح."
          : "Student tuition assigned, installment schedule generated, and IFRS 15 deferred revenue (2100) posted.",
      );
      await loadTabData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to assign student tuition.");
    } finally {
      setBusy(false);
    }
  }

  async function handleBulkAssign(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{
        students_matched: number;
        created_count: number;
        skipped_existing: number;
      }>("/api/v1/finance/tuition/assignments/bulk", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: effectiveCampusId,
          academic_year_id: effectiveYearId,
          program_grade_id: bulkForm.program_grade_id,
          installment_plan_id: bulkForm.installment_plan_id || null,
          auto_apply_sibling_discount: bulkForm.auto_apply_sibling_discount,
          first_due_date: bulkForm.first_due_date || null,
          recognition_months: Number(bulkForm.recognition_months),
        }),
      });
      setBulkModalOpen(false);
      setNotice(
        isAr
          ? `تم التعيين الجماعي للصف: ${res.created_count} فاتورة جديدة، ${res.skipped_existing} موجودة مسبقاً.`
          : `Bulk grade assignment complete: ${res.created_count} created, ${res.skipped_existing} skipped.`,
      );
      await loadTabData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Bulk grade assignment failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAmendInstallment(e: React.FormEvent) {
    e.preventDefault();
    if (!amendingInst) return;
    setBusy(true);
    setModalErr(null);
    try {
      const body =
        amendForm.action === "EXTEND_DUE_DATE"
          ? {
              action: "EXTEND_DUE_DATE",
              new_due_date: amendForm.new_due_date,
              reason: amendForm.reason.trim(),
            }
          : {
              action: "SPLIT",
              split_parts: [
                { amount: Number(amendForm.split_amt_1), due_date: amendForm.split_date_1 },
                { amount: Number(amendForm.split_amt_2), due_date: amendForm.split_date_2 },
              ],
              reason: amendForm.reason.trim(),
            };
      await clientApiFetch(`/api/v1/finance/tuition/installments/${amendingInst.id}/amend`, {
        method: "PATCH",
        locale,
        body: JSON.stringify(body),
      });
      setAmendModalOpen(false);
      setNotice(isAr ? "تم تعديل القسط وتوثيق الأثر التدقيقي." : "Installment amended with audit trail.");
      if (expandedStudentId) await loadStudentSchedule(expandedStudentId);
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Installment amendment failed.");
    } finally {
      setBusy(false);
    }
  }

  async function openStatement(studentId: string) {
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<StatementData>(
        `/api/v1/finance/tuition/students/${studentId}/statement`,
        { locale },
      );
      setStatementData(res);
      setStatementOpen(true);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load student statement.");
    }
  }

  // Handlers — Tab 4: Collection, Verify, Credit Notes, Refunds, Late Fees
  async function openCollectModal(studentId?: string, inst?: InstallmentRow) {
    setModalErr(null);
    const sid = studentId || students[0]?.id || "";
    setCollectForm({
      student_id: sid,
      installment_id: inst?.id || "",
      amount: inst ? String(inst.remaining_amount) : "",
      payment_method: "CASH",
      external_reference: "",
      auto_allocate_fifo: !inst,
    });
    setCollectModalOpen(true);
    if (sid) {
      const rows = await clientApiFetch<InstallmentRow[]>(
        `/api/v1/finance/tuition/students/${sid}/installments`,
        { locale },
      ).catch(() => []);
      setCollectStudentInsts(rows.filter((r) => r.status !== "PAID"));
    }
  }

  async function handleCollectPayment(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      const out = await executeOrQueueOfflineMutation<{
        total_collected: number;
        applied_to_installments: number;
        overpayment_advance?: { amount: number } | null;
      }>({
        tenantSlug: brand?.slug,
        category: "pos_receipt",
        label_ar: `إيصال تحصيل رسوم (${collectForm.amount} — ${collectForm.payment_method})`,
        label_en: `Tuition/POS receipt (${collectForm.amount} — ${collectForm.payment_method})`,
        endpoint: "/api/v1/finance/tuition/payments/collect",
        method: "POST",
        locale,
        payload: {
          student_id: collectForm.student_id,
          installment_id: collectForm.installment_id || null,
          amount: Number(collectForm.amount),
          payment_method: collectForm.payment_method,
          external_reference: collectForm.external_reference.trim() || null,
          auto_allocate_fifo: collectForm.auto_allocate_fifo,
        },
      });
      setCollectModalOpen(false);
      if (out.queued) {
        setNotice(
          isAr
            ? `🟠 بدون إنترنت: تم حفظ إيصال التحصيل (${collectForm.amount}) في طابور IndexedDB المحلي وسيُرحّل برمز عدم تكرار فور عودة الاتصال.`
            : `🟠 Offline: receipt (${collectForm.amount}) queued in local IndexedDB outbox with idempotency key.`,
        );
      } else {
        const res = out.data;
        const advNote = res.overpayment_advance
          ? isAr
            ? ` (ورصيد دائن مقدم ${res.overpayment_advance.amount})`
            : ` (Advance credit ${res.overpayment_advance.amount} booked to 2320)`
          : "";
        setNotice(
          isAr
            ? `تم تحصيل ${res.total_collected} وتوزيعها على الأقساط وترحيل القيد المحاسبي بنجاح${advNote}.`
            : `Collected ${res.total_collected}, allocated to installments & posted GL${advNote}.`,
        );
        await loadTabData();
        if (expandedStudentId) await loadStudentSchedule(expandedStudentId);
      }
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Payment collection failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleVerifyReceipt(receiptId: string, decision: "APPROVE" | "REJECT") {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/finance/receipts/${receiptId}/verify`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ decision }),
      });
      setNotice(
        decision === "APPROVE"
          ? isAr
            ? "تم اعتماد الإيصال وترحيل القيد المزدوج."
            : "Receipt verified and balanced GL journal posted."
          : isAr
            ? "تم رفض الإيصال."
            : "Receipt rejected.",
      );
      await loadTabData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Receipt verification failed.");
    }
  }

  async function handleCreateCreditNote(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/tuition/credit-notes", {
        method: "POST",
        locale,
        body: JSON.stringify({
          invoice_id: cnForm.invoice_id,
          amount: Number(cnForm.amount),
          reason: cnForm.reason.trim(),
        }),
      });
      setCnModalOpen(false);
      setNotice(isAr ? "تم إصدار الإشعار الدائن وترحيل قيده المحاسبي." : "Credit note issued and posted to GL.");
      await loadTabData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create credit note.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateRefund(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/tuition/refunds", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_id: refundForm.student_id,
          amount: Number(refundForm.amount),
          refund_method: refundForm.refund_method,
          external_reference: refundForm.external_reference.trim() || null,
          reason: refundForm.reason.trim(),
        }),
      });
      setRefundModalOpen(false);
      setNotice(isAr ? "تم صرف الاسترداد وترحيل القيد (2320 / النقدية)." : "Student refund posted to GL.");
      await loadTabData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to issue refund.");
    } finally {
      setBusy(false);
    }
  }

  async function handleApplyLateFees(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ installments_assessed: number; total_late_fees: number }>(
        "/api/v1/finance/tuition/late-fees/apply",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: effectiveCampusId,
            late_fee_amount: Number(lateFeeForm.late_fee_amount),
            grace_days: Number(lateFeeForm.grace_days),
          }),
        },
      );
      setLateFeeModalOpen(false);
      setNotice(
        isAr
          ? `تم احتساب غرامات التأخير لـ ${res.installments_assessed} قسط بإجمالي ${res.total_late_fees}.`
          : `Assessed late fees on ${res.installments_assessed} overdue installments (total ${res.total_late_fees}).`,
      );
      await loadTabData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Late fee assessment failed.");
    } finally {
      setBusy(false);
    }
  }

  // Handlers — Tab 5: IFRS 15 Revenue Recognition
  async function handleRevRecRun(dryRun: boolean) {
    if (!effectiveCampusId) return;
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<RevRecPreviewData & { idempotent_replay?: boolean }>(
        "/api/v1/finance/tuition/revenue-recognition/run",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: effectiveCampusId,
            academic_year_id: effectiveYearId || null,
            period_month: revRecMonth,
            dry_run: dryRun,
          }),
        },
      );
      if (dryRun) {
        setRevRecPreview(res);
      } else {
        setRevRecPreview(null);
        setNotice(
          res.idempotent_replay
            ? isAr
              ? `تم تنفيذ الاعتراف بالإيرادات لشهر ${revRecMonth} مسبقاً (حماية عدم التكرار).`
              : `Revenue recognition for ${revRecMonth} was already posted (idempotent replay).`
            : isAr
              ? `تم ترحيل قيد الاعتراف بالإيرادات لشهر ${revRecMonth}: ${res.invoices_processed} فاتورة (صافي ${res.total_net_recognized}).`
              : `Posted IFRS 15 revenue recognition for ${revRecMonth}: ${res.invoices_processed} invoices (net ${res.total_net_recognized}).`,
        );
        await loadTabData();
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Revenue recognition failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmDelete() {
    if (!deletingItem) return;
    setBusy(true);
    try {
      await clientApiFetch(deletingItem.url, { method: "DELETE", locale });
      setDeletingItem(null);
      setNotice(isAr ? "تم الحذف بنجاح." : "Deleted successfully.");
      await loadTabData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
      setDeletingItem(null);
    } finally {
      setBusy(false);
    }
  }

  const tabs: Array<{ id: FinanceTab; ar: string; en: string }> = [
    {
      id: "grade_pricing",
      ar:
        billingMode === "CREDIT_HOUR_AND_PROGRAM"
          ? "تسعير البرامج والساعات المعتمدة"
          : billingMode === "STATUTORY_AND_SUBSIDY"
            ? "الرسوم النظامية والمنح"
            : billingMode === "COHORT_PER_COURSE"
              ? "رسوم الدورات والبرامج"
              : billingMode === "MONTHLY_SUBSCRIPTION"
                ? "باقات الاشتراكات الشهرية"
                : `تسعير ${instTerms.academicUnits}`,
      en:
        billingMode === "CREDIT_HOUR_AND_PROGRAM"
          ? "Program & Credit-Hour Pricing"
          : billingMode === "STATUTORY_AND_SUBSIDY"
            ? "Statutory Fees & Subsidies"
            : billingMode === "COHORT_PER_COURSE"
              ? "Course & Cohort Fees"
              : billingMode === "MONTHLY_SUBSCRIPTION"
                ? "Monthly Subscriptions"
                : "Per-Grade Pricing",
    },
    {
      id: "installment_plans",
      ar: billingMode === "MONTHLY_SUBSCRIPTION" ? "خطط الاشتراك الشهري" : "خطط الأقساط",
      en: billingMode === "MONTHLY_SUBSCRIPTION" ? "Monthly Plans" : "Installment Plans",
    },
    {
      id: "student_tuition",
      ar:
        billingMode === "COHORT_PER_COURSE"
          ? "رسوم المتدربين والدفعات"
          : billingMode === "STATUTORY_AND_SUBSIDY"
            ? "الرسوم والمنح الطلابية"
            : "رسوم وأقساط الطلاب",
      en:
        billingMode === "COHORT_PER_COURSE"
          ? "Trainee Course Fees"
          : billingMode === "STATUTORY_AND_SUBSIDY"
            ? "Student Subsidies & Fees"
            : "Student Tuition & Schedules",
    },
    { id: "collections", ar: "التحصيل والإيصالات", en: "Collections, Credits & Refunds" },
    { id: "payment_methods", ar: "💳 بوابات وطرق الدفع الإلكتروني", en: "💳 Payment Methods" },
    { id: "payment_submissions", ar: "🧾 مراجعة إشعارات السداد الإلكتروني", en: "🧾 Transfer Proofs Queue" },
    { id: "revenue_aging", ar: "الاعتراف بالإيرادات والأعمار", en: "IFRS 15 Revenue & AR Aging" },
  ];

  const feeSel = useBulkSelection(filteredFees, (f) => f.id);
  const assignSel = useBulkSelection(filteredAssignments, (a) => a.student_id);
  const receiptSel = useBulkSelection(filteredReceipts, (r) => r.id);
  const [tuitionBulkBusy, setTuitionBulkBusy] = useState(false);

  async function printTuitionPack(
    docKind: "TUITION_STATEMENTS" | "RECEIPTS",
    format: "merged_pdf" | "zip",
    opts?: { studentIds?: string[]; receiptIds?: string[] },
  ) {
    setTuitionBulkBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const { filename, docCount } = await downloadBulkBinary("/api/v1/documents/batch/print-tuition-statements", {
        locale,
        body: {
          doc_kind: docKind,
          student_ids: opts?.studentIds && opts.studentIds.length > 0 ? opts.studentIds : undefined,
          receipt_ids: opts?.receiptIds && opts.receiptIds.length > 0 ? opts.receiptIds : undefined,
          campus_id: effectiveCampusId || undefined,
          output_format: format,
          locale,
        },
        fallbackFilename: `${docKind.toLowerCase()}.${format === "zip" ? "zip" : "pdf"}`,
      });
      setNotice(
        isAr
          ? `تم توليد حزمة الوثائق المالية (${docCount || 1} وثيقة): ${filename}`
          : `Generated finance PDF pack (${docCount || 1} docs): ${filename}`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Batch PDF print failed.");
    } finally {
      setTuitionBulkBusy(false);
    }
  }

  return (
    <div className="space-y-4 text-xs">
      {/* Adaptive Sector × Institution Billing Policy Banner */}
      {billingMode !== "COMMERCIAL_INSTALLMENTS" && (
        <div
          className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 ${
            billingMode === "STATUTORY_AND_SUBSIDY"
              ? "border-sky-200 bg-sky-50/70 text-sky-950 dark:border-sky-500/30 dark:bg-sky-950/30 dark:text-sky-100"
              : billingMode === "CREDIT_HOUR_AND_PROGRAM"
                ? "border-indigo-200 bg-indigo-50/70 text-indigo-950 dark:border-indigo-500/30 dark:bg-indigo-950/30 dark:text-indigo-100"
                : billingMode === "COHORT_PER_COURSE"
                  ? "border-violet-200 bg-violet-50/70 text-violet-950 dark:border-violet-500/30 dark:bg-violet-950/30 dark:text-violet-100"
                  : "border-teal-200 bg-teal-50/70 text-teal-950 dark:border-teal-500/30 dark:bg-teal-950/30 dark:text-teal-100"
          }`}
        >
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-slate-900/10 px-2.5 py-0.5 text-[10px] font-extrabold dark:bg-white/10">
                {isAr
                  ? POLICY_LABELS.tuition_billing_mode[billingMode].ar
                  : POLICY_LABELS.tuition_billing_mode[billingMode].en}
              </span>
              {!allowCommercialLateFees && (
                <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[10px] font-bold text-amber-900 dark:bg-amber-900/40 dark:text-amber-200">
                  {isAr
                    ? "غرامات التأخير التجارية معطلة حسب سياسة القطاع"
                    : "Commercial Late Fees Disabled by Sector Policy"}
                </span>
              )}
            </div>
            <div className="mt-1 text-sm font-extrabold">
              {billingMode === "STATUTORY_AND_SUBSIDY"
                ? isAr
                  ? "الرسوم النظامية والمنح / Statutory Fees & Subsidies"
                  : "Statutory Fees & Subsidies"
                : billingMode === "CREDIT_HOUR_AND_PROGRAM"
                  ? isAr
                    ? "تسعير البرامج والساعات المعتمدة الجامعية"
                    : "University Credit-Hour & Program Tuition Engine"
                  : billingMode === "COHORT_PER_COURSE"
                    ? isAr
                      ? "رسوم الدورات والبرامج / Course & Cohort Fees"
                      : "Course & Cohort Fees"
                    : isAr
                      ? "الاشتراكات الشهرية / Monthly Subscriptions"
                      : "Monthly Subscriptions"}
            </div>
          </div>
          {billingMode === "MONTHLY_SUBSCRIPTION" && (
            <span className="rounded-lg bg-teal-600 px-3 py-1 text-[11px] font-bold text-white">
              {isAr ? "فوترة شهرية منتظمة للرعاية والروضة" : "Recurring Monthly Care Billing"}
            </span>
          )}
        </div>
      )}

      {/* Sub-navigation Tabs */}
      <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => {
              setTab(t.id);
              setNotice(null);
              setErrorMsg(null);
            }}
            className={`flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-bold transition ${
              tab === t.id
                ? "bg-indigo-600 text-white shadow-xs"
                : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
            }`}
          >
            <span>{isAr ? t.ar : t.en}</span>
            {t.id === "payment_submissions" && pendingSubmissionsCount > 0 && (
              <span className="rounded-full bg-rose-500 px-1.5 py-0.5 text-[10px] font-extrabold text-white">
                {pendingSubmissionsCount}
              </span>
            )}
          </button>
        ))}
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}

      {/* TAB 1: Per-Grade Pricing & Fee Structures */}
      {tab === "grade_pricing" && (
        <div className="space-y-4">
          {/* University Per-Credit-Hour Calculator Helper */}
          {billingMode === "CREDIT_HOUR_AND_PROGRAM" && (
            <div className="rounded-xl border border-indigo-200 bg-white p-4 shadow-xs dark:border-indigo-500/30 dark:bg-slate-900">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-2.5 dark:border-white/10">
                <div>
                  <h3 className="text-sm font-extrabold text-indigo-900 dark:text-indigo-200">
                    {isAr
                      ? "حاسبة رسوم الساعات المعتمدة للفصل الدراسي (Per-Credit-Hour Calculator)"
                      : "Per-Credit-Hour Semester Tuition Calculator"}
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    {isAr
                      ? "احسب تكلفة الفصل الدراسي بناءً على عدد الساعات المعتمدة وسعر الساعة والرسوم الإضافية ثم أنشئ هيكل الرسوم مباشرة."
                      : "Compute semester tuition from credit hours × per-credit rate + lab/registration fees and pre-fill a fee structure."}
                  </p>
                </div>
                <div className="rounded-xl bg-indigo-50 px-3.5 py-2 text-end dark:bg-indigo-950/60">
                  <div className="text-[10px] font-semibold text-indigo-600 dark:text-indigo-300">
                    {isAr ? "الإجمالي الفصلي المحسوب" : "Calculated Semester Total"}
                  </div>
                  <div className="font-mono text-base font-extrabold text-indigo-900 dark:text-white">
                    {creditCalcTotal.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} USD
                  </div>
                </div>
              </div>
              <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <label className="space-y-1">
                  <span className="font-semibold text-slate-600 dark:text-slate-300">
                    {isAr ? `اختر ${terms.programSingular}` : `Target ${terms.programSingular}`}
                  </span>
                  <select
                    value={creditCalc.program_grade_id}
                    onChange={(e) =>
                      setCreditCalc((p) => ({ ...p, program_grade_id: e.target.value }))
                    }
                    className="w-full rounded-lg border px-3 py-1.5 dark:bg-slate-950"
                  >
                    <option value="">
                      {grades[0]
                        ? isAr
                          ? `افتراضي: ${grades[0].name_ar || grades[0].name_en}`
                          : `Default: ${grades[0].name_en || grades[0].name_ar}`
                        : isAr
                          ? `عام — ${terms.allPrograms}`
                          : terms.allPrograms}
                    </option>
                    {grades.map((g) => (
                      <option key={g.id} value={g.id}>
                        {isAr ? g.name_ar || g.name_en || g.code : g.name_en || g.name_ar || g.code}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-600 dark:text-slate-300">
                    {isAr ? "عدد الساعات المعتمدة" : "Credit Hours"}
                  </span>
                  <input
                    type="number"
                    min={1}
                    max={30}
                    value={creditCalc.creditHours}
                    onChange={(e) =>
                      setCreditCalc((p) => ({ ...p, creditHours: Number(e.target.value) }))
                    }
                    className="w-full rounded-lg border px-3 py-1.5 font-mono dark:bg-slate-950"
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-600 dark:text-slate-300">
                    {isAr ? "سعر الساعة المعتمدة" : "Rate / Credit Hour"}
                  </span>
                  <input
                    type="number"
                    min={0}
                    step="0.5"
                    value={creditCalc.ratePerCredit}
                    onChange={(e) =>
                      setCreditCalc((p) => ({ ...p, ratePerCredit: Number(e.target.value) }))
                    }
                    className="w-full rounded-lg border px-3 py-1.5 font-mono dark:bg-slate-950"
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-600 dark:text-slate-300">
                    {isAr ? "رسوم المختبرات والتسجيل" : "Lab & Program Fees"}
                  </span>
                  <input
                    type="number"
                    min={0}
                    step="1"
                    value={creditCalc.labAndRegFees}
                    onChange={(e) =>
                      setCreditCalc((p) => ({ ...p, labAndRegFees: Number(e.target.value) }))
                    }
                    className="w-full rounded-lg border px-3 py-1.5 font-mono dark:bg-slate-950"
                  />
                </label>
                <div className="flex items-end gap-1.5">
                  <button
                    type="button"
                    disabled={savingCreditCalc}
                    onClick={() => void handlePersistCreditCalcFee()}
                    className="w-full rounded-lg bg-indigo-600 px-3 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-60"
                  >
                    {savingCreditCalc
                      ? isAr
                        ? "جاري الحفظ..."
                        : "Saving..."
                      : isAr
                        ? "+ اعتماد كرسم برنامج"
                        : "+ Create Program Fee"}
                  </button>
                </div>
              </div>
            </div>
          )}

          <CrudToolbar
            isAr={isAr}
            title={
              billingMode === "STATUTORY_AND_SUBSIDY"
                ? isAr
                  ? "الرسوم النظامية والمنح الحكومية"
                  : "Statutory Fees & Government Subsidies"
                : billingMode === "COHORT_PER_COURSE"
                  ? isAr
                    ? "تسعير الدورات والبرامج التدريبية"
                    : "Course & Cohort Fee Structures"
                  : billingMode === "MONTHLY_SUBSCRIPTION"
                    ? isAr
                      ? "باقات الاشتراكات الشهرية للروضة والرعاية"
                      : "Monthly Nursery Subscription Packages"
                    : billingMode === "CREDIT_HOUR_AND_PROGRAM"
                      ? isAr
                        ? "هياكل رسوم الكليات والبرامج والساعات المعتمدة"
                        : "Faculty, Program & Credit-Hour Fee Structures"
                      : isAr
                        ? `تسعير ${terms.academicUnits}`
                        : `${terms.academicUnits} Pricing & Fee Structures`
            }
            subtitle={
              isAr
                ? `تحديد مكونات الرسوم لكل ${terms.programSingular} مع ربط حساب الإيراد والإيراد المؤجل وفق IFRS 15`
                : `Configure itemized fees per ${terms.programSingular} with GL revenue mapping and IFRS 15 deferral rules`
            }
            totalCount={filteredFees.length}
            search={feeSearch}
            onSearchChange={setFeeSearch}
            filterValue={gradeFilter}
            onFilterChange={setGradeFilter}
            filterOptions={[
              { value: "", labelAr: terms.allPrograms, labelEn: terms.allPrograms },
              ...grades.map((g) => ({
                value: g.id,
                labelAr: g.name_ar || g.name_en || g.code || g.id,
                labelEn: g.name_en || g.name_ar || g.code || g.id,
              })),
            ]}
            addLabelAr={`إضافة رسم لـ ${terms.programSingular}`}
            addLabelEn={`Add ${terms.programSingular} Fee`}
            onAdd={() => {
              setEditingFee(null);
              setModalErr(null);
              setFeeForm({
                program_grade_id: grades[0]?.id || "",
                fee_category: "TUITION",
                name_en: "",
                name_ar: "",
                amount: "1200",
                currency_code: "USD",
                revenue_account_code: "4100",
                is_mandatory: true,
                is_deferred_revenue: true,
                recognition_months: 10,
              });
              setFeeModalOpen(true);
            }}
            onRefresh={loadTabData}
            refreshing={loading}
            bulkModuleKey="fee_structures"
            bulkCampusId={effectiveCampusId}
            bulkYearId={effectiveYearId}
            onBulkComplete={loadTabData}
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={feeSel.selectedCount}
            totalMatchingCount={filteredFees.length}
            onSelectAllMatching={() => feeSel.selectAllMatching(filteredFees.map((f) => f.id))}
            onClear={feeSel.clearSelection}
            busy={tuitionBulkBusy}
            onExportXlsx={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/fee_structures", {
                locale,
                body: { format: "XLSX", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "fee_structures.xlsx",
              }).catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"))
            }
            onExportCsv={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/fee_structures", {
                locale,
                body: { format: "CSV", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "fee_structures.csv",
              }).catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"))
            }
            onBulkDelete={async () => {
              const failed: string[] = [];
              for (const id of feeSel.selectedIds) {
                try {
                  await clientApiFetch(`/api/v1/finance/tuition/fee-structures/${id}`, { method: "DELETE", locale });
                } catch (err) {
                  failed.push(err instanceof Error ? err.message : id);
                }
              }
              feeSel.clearSelection();
              if (failed.length > 0) {
                setErrorMsg(
                  isAr
                    ? `فشل حذف ${failed.length} عنصر: ${failed[0]}`
                    : `Failed to delete ${failed.length} item(s): ${failed[0]}`,
                );
              }
              await loadTabData();
            }}
          />

          {filteredFees.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr={`لا توجد هياكل رسوم مهيأة لـ ${terms.programPlural} بعد`}
              titleEn={`No ${terms.programSingular.toLowerCase()} fee structures configured yet`}
              workflowSteps={[
                { ar: `1. اختر ${terms.programSingular}`, en: `1. Pick ${terms.programSingular}` },
                { ar: "2. حدد المبلغ وحساب GL", en: "2. Set amount & GL code" },
                { ar: "3. اربط خطة الأقساط والفوترة", en: "3. Link installment billing" },
              ]}
              ctaLabelAr={`إضافة رسم لـ ${terms.programSingular}`}
              ctaLabelEn={`Add ${terms.programSingular} Fee`}
              onAdd={() => {
                setEditingFee(null);
                setFeeModalOpen(true);
              }}
            />
          ) : (
            <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
              <table className="w-full text-start">
                <thead className="border-b bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-2.5">
                      <input type="checkbox" checked={feeSel.allVisibleSelected} onChange={feeSel.selectAllVisible} />
                    </th>
                    <th className="px-3 py-2.5">{terms.programSingular}</th>
                    <th className="px-3 py-2.5">{isAr ? "البند" : "Fee Component"}</th>
                    <th className="px-3 py-2.5">{isAr ? "الفئة" : "Category"}</th>
                    <th className="px-3 py-2.5">{isAr ? "المبلغ" : "Amount"}</th>
                    <th className="px-3 py-2.5">{isAr ? "المعالجة المحاسبية IFRS 15" : "GL & IFRS 15"}</th>
                    <th className="px-3 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {filteredFees.map((f) => (
                    <tr key={f.id} className={feeSel.isSelected(f.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}>
                      <td className="px-3 py-2.5">
                        <input type="checkbox" checked={feeSel.isSelected(f.id)} onChange={() => feeSel.toggleOne(f.id)} />
                      </td>
                      <td className="px-3 py-2.5 font-semibold">
                        {isAr ? f.grade_name_ar || `عام لـ${terms.allPrograms}` : f.grade_name_en || terms.allPrograms}
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="font-bold">{isAr ? f.name_ar : f.name_en}</div>
                        <span className="text-[11px] text-slate-500">
                          {f.is_mandatory ? (isAr ? "إلزامي" : "Mandatory") : isAr ? "اختياري" : "Optional"}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 font-mono">{f.fee_category}</td>
                      <td className="px-3 py-2.5 font-mono font-bold">
                        {f.amount.toFixed(2)} {f.currency_code}
                      </td>
                      <td className="px-3 py-2.5">
                        <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono font-semibold text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
                          GL {f.revenue_account_code}
                        </span>{" "}
                        <span className="text-[11px] text-slate-500">
                          {f.is_deferred_revenue
                            ? isAr
                              ? `مؤجل (${f.recognition_months} شهر → 2100)`
                              : `Deferred (${f.recognition_months}m → 2100)`
                            : isAr
                              ? "اعتراف فوري"
                              : "Point-in-time"}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="flex gap-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingFee(f);
                              setModalErr(null);
                              setFeeForm({
                                program_grade_id: f.program_grade_id || "",
                                fee_category: f.fee_category,
                                name_en: f.name_en,
                                name_ar: f.name_ar,
                                amount: String(f.amount),
                                currency_code: f.currency_code,
                                revenue_account_code: f.revenue_account_code || "4100",
                                is_mandatory: f.is_mandatory,
                                is_deferred_revenue: f.is_deferred_revenue,
                                recognition_months: f.recognition_months || 10,
                              });
                              setFeeModalOpen(true);
                            }}
                            className="rounded border px-2.5 py-1 font-semibold hover:bg-slate-50"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setDeletingItem({
                                url: `/api/v1/finance/tuition/fee-structures/${f.id}`,
                                label: isAr ? f.name_ar : f.name_en,
                              })
                            }
                            className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                          >
                            {isAr ? "حذف" : "Delete"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: Multi-Part Installment Plan Templates */}
      {tab === "installment_plans" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "قوالب خطط الأقساط متعددة الدفعات" : "Multi-Part Installment Plan Templates"}
            subtitle={
              isAr
                ? "سنوي، فصلين، 3 فصول، ربع سنوي، شهري، أو تقسيم مخصص بنسب 100%"
                : "Annual, 2-Semester, 3-Term, Quarterly, 10-Monthly, or Custom % schedules"
            }
            totalCount={installmentPlans.length}
            addLabelAr="إضافة خطة أقساط"
            addLabelEn="Add Installment Plan"
            onAdd={() => {
              setEditingPlan(null);
              setModalErr(null);
              setPlanForm({
                code: "",
                name_en: "",
                name_ar: "",
                plan_type: billingMode === "MONTHLY_SUBSCRIPTION" ? "MONTHLY" : "TERMLY",
                parts_count: billingMode === "MONTHLY_SUBSCRIPTION" ? 10 : 3,
                late_fee_amount: "0",
                late_fee_grace_days: 7,
                is_default: false,
                custom_parts: [
                  { label_en: "Part 1", label_ar: "القسط الأول", percentage: 40, offset_days: 0 },
                  { label_en: "Part 2", label_ar: "القسط الثاني", percentage: 30, offset_days: 90 },
                  { label_en: "Part 3", label_ar: "القسط الثالث", percentage: 30, offset_days: 180 },
                ],
              });
              setPlanModalOpen(true);
            }}
            onRefresh={loadTabData}
            refreshing={loading}
          />

          {installmentPlans.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد خطط أقساط"
              titleEn="No installment plan templates found"
              onAdd={() => {
                setEditingPlan(null);
                setPlanModalOpen(true);
              }}
            />
          ) : (
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
              {installmentPlans.map((p) => (
                <div
                  key={p.id}
                  className="flex flex-col justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900"
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-mono text-[11px] font-bold text-indigo-600">{p.code}</div>
                        <div className="text-sm font-bold">{isAr ? p.name_ar : p.name_en}</div>
                      </div>
                      {p.is_default && (
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                          {isAr ? "افتراضي" : "Default"}
                        </span>
                      )}
                    </div>
                    <div className="text-slate-500">
                      {p.plan_type} · {p.parts_count} {isAr ? "دفعات" : "parts"} ·{" "}
                      {isAr ? `غرامة تأخير: ${p.late_fee_amount}` : `Late fee: ${p.late_fee_amount}`} ({p.late_fee_grace_days}d)
                    </div>
                    <div className="flex flex-wrap gap-1 pt-1">
                      {(p.schedule_spec || []).slice(0, 6).map((s, idx) => (
                        <span
                          key={idx}
                          className="rounded border bg-slate-50 px-2 py-0.5 font-mono text-[10px] dark:border-white/10 dark:bg-slate-800"
                        >
                          #{idx + 1}: {s.percentage ?? ""}% (+{s.offset_days}d)
                        </span>
                      ))}
                      {(p.schedule_spec || []).length > 6 && (
                        <span className="text-[10px] text-slate-400">
                          +{(p.schedule_spec || []).length - 6} more
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="mt-4 flex gap-2 border-t pt-3 dark:border-white/10">
                    <button
                      type="button"
                      onClick={() => {
                        setEditingPlan(p);
                        setModalErr(null);
                        setPlanForm({
                          code: p.code,
                          name_en: p.name_en,
                          name_ar: p.name_ar,
                          plan_type: p.plan_type,
                          parts_count: p.parts_count,
                          late_fee_amount: String(p.late_fee_amount),
                          late_fee_grace_days: p.late_fee_grace_days,
                          is_default: p.is_default,
                          custom_parts: (p.schedule_spec || []).map((x) => ({
                            label_en: x.label_en,
                            label_ar: x.label_ar,
                            percentage: Number(x.percentage || 0),
                            offset_days: Number(x.offset_days || 0),
                          })),
                        });
                        setPlanModalOpen(true);
                      }}
                      className="rounded border px-2.5 py-1 font-semibold hover:bg-slate-50"
                    >
                      {isAr ? "تعديل" : "Edit"}
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setDeletingItem({
                          url: `/api/v1/finance/tuition/installment-plans/${p.id}`,
                          label: isAr ? p.name_ar : p.name_en,
                        })
                      }
                      className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                    >
                      {isAr ? "حذف" : "Delete"}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 3: Per-Student Pricing, Discounts, Installment Schedules & Statements */}
      {tab === "student_tuition" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "رسوم وأقساط الطلاب وكشوف الحساب" : "Per-Student Tuition, Discounts & Installment Schedules"}
            totalCount={filteredAssignments.length}
            search={assignSearch}
            onSearchChange={setAssignSearch}
            addLabelAr="تعيين رسوم طالب"
            addLabelEn="Assign Student Tuition"
            onAdd={() => {
              setModalErr(null);
              setAssignForm({
                student_id: students[0]?.id || "",
                program_grade_id: grades[0]?.id || "",
                installment_plan_id: installmentPlans[0]?.id || "",
                auto_apply_sibling_discount: true,
                custom_discount_mode: "",
                custom_discount_value: "0",
                discount_reason: "",
                first_due_date: new Date().toISOString().slice(0, 10),
                recognition_months: 10,
              });
              setAssignModalOpen(true);
            }}
            extraActions={
              <button
                type="button"
                onClick={() => {
                  setModalErr(null);
                  setBulkForm({
                    program_grade_id: grades[0]?.id || "",
                    installment_plan_id: installmentPlans[0]?.id || "",
                    auto_apply_sibling_discount: true,
                    first_due_date: new Date().toISOString().slice(0, 10),
                    recognition_months: 10,
                  });
                  setBulkModalOpen(true);
                }}
                className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-100"
              >
                {isAr ? "تعيين جماعي للصف" : "Bulk Assign Grade"}
              </button>
            }
            onRefresh={loadTabData}
            refreshing={loading}
            bulkModuleKey="student_tuition_assignments"
            bulkCampusId={effectiveCampusId}
            bulkYearId={effectiveYearId}
            onBulkComplete={loadTabData}
            onQuickPdfPack={() => void printTuitionPack("TUITION_STATEMENTS", "merged_pdf")}
            quickPdfLabelAr="كشوف الرسوم PDF"
            quickPdfLabelEn="Tuition Statements PDF"
          />

          <BulkActionBar
            isAr={isAr}
            selectedCount={assignSel.selectedCount}
            totalMatchingCount={filteredAssignments.length}
            onSelectAllMatching={() => assignSel.selectAllMatching(filteredAssignments.map((a) => a.student_id))}
            onClear={assignSel.clearSelection}
            busy={tuitionBulkBusy}
            onExportXlsx={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/student_tuition_assignments", {
                locale,
                body: { format: "XLSX", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "student_tuition_assignments.xlsx",
              }).catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"))
            }
            pdfPackOptions={[
              {
                id: "stmts-pdf",
                labelAr: "كشوف حساب الرسوم (PDF مدمج)",
                labelEn: "Tuition Statements (Merged PDF)",
                onClick: () => void printTuitionPack("TUITION_STATEMENTS", "merged_pdf", { studentIds: assignSel.selectedIds }),
              },
              {
                id: "stmts-zip",
                labelAr: "كشوف حساب الرسوم (حزمة ZIP)",
                labelEn: "Tuition Statements (ZIP Pack)",
                onClick: () => void printTuitionPack("TUITION_STATEMENTS", "zip", { studentIds: assignSel.selectedIds }),
              },
              {
                id: "rcpts-pdf",
                labelAr: "سندات القبض للطلاب المحددين (PDF)",
                labelEn: "Receipts for Selected Students (PDF)",
                onClick: () => void printTuitionPack("RECEIPTS", "merged_pdf", { studentIds: assignSel.selectedIds }),
              },
            ]}
          />

          {filteredAssignments.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد تعيينات رسوم للطلاب بعد"
              titleEn="No student tuition assignments yet"
              onAdd={() => setAssignModalOpen(true)}
            />
          ) : (
            <div className="space-y-2.5">
              {filteredAssignments.map((a) => {
                const expanded = expandedStudentId === a.student_id;
                return (
                  <div
                    key={a.id}
                    className={`rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900 ${assignSel.isSelected(a.student_id) ? "ring-2 ring-blue-400" : ""}`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-start gap-2.5">
                        <input
                          type="checkbox"
                          className="mt-1"
                          checked={assignSel.isSelected(a.student_id)}
                          onChange={() => assignSel.toggleOne(a.student_id)}
                        />
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-bold text-sm">
                              {isAr ? a.full_name_ar : a.full_name_en}
                            </span>
                          <span className="font-mono text-[11px] text-slate-500">({a.admission_no})</span>
                          <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${statusBadgeClass(a.invoice_status)}`}>
                            {a.invoice_status}
                          </span>
                        </div>
                        <div className="mt-1 font-mono text-slate-500">
                          {a.invoice_no} · {isAr ? a.grade_name_ar || "—" : a.grade_name_en || "—"} ·{" "}
                          {isAr ? `${a.installments_count} أقساط` : `${a.installments_count} installments`}
                        </div>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-4">
                        <div className="text-end font-mono">
                          <div className="text-[11px] text-slate-500">
                            {isAr ? "الإجمالي / الخصم" : "Gross / Disc"}: {a.gross_amount.toFixed(2)} / -{a.discount_amount.toFixed(2)}
                          </div>
                          <div className="font-bold">
                            {isAr ? "الصافي" : "Net"}: {a.net_amount.toFixed(2)} ·{" "}
                            {isAr ? "المتبقي" : "Due"}: <span className="text-indigo-600">{a.remaining_balance.toFixed(2)} {a.currency_code}</span>
                          </div>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          <button
                            type="button"
                            onClick={async () => {
                              if (expanded) {
                                setExpandedStudentId(null);
                              } else {
                                setExpandedStudentId(a.student_id);
                                await loadStudentSchedule(a.student_id);
                              }
                            }}
                            className="rounded-lg border px-2.5 py-1.5 font-semibold hover:bg-slate-50"
                          >
                            {expanded
                              ? isAr
                                ? "إخفاء الأقساط"
                                : "Hide Schedule"
                              : isAr
                                ? "جدول الأقساط"
                                : "Installments"}
                          </button>
                          <button
                            type="button"
                            onClick={() => openStatement(a.student_id)}
                            className="rounded-lg border border-indigo-200 px-2.5 py-1.5 font-semibold text-indigo-700 hover:bg-indigo-50"
                          >
                            {isAr ? "كشف الحساب" : "Statement"}
                          </button>
                          <button
                            type="button"
                            onClick={() => openCollectModal(a.student_id)}
                            className="rounded-lg bg-emerald-600 px-2.5 py-1.5 font-bold text-white hover:bg-emerald-700"
                          >
                            {isAr ? "تحصيل دفعة" : "Collect"}
                          </button>
                        </div>
                      </div>
                    </div>

                    {expanded && (
                      <div className="mt-4 overflow-x-auto border-t pt-3 dark:border-white/10">
                        <table className="w-full text-start">
                          <thead className="bg-slate-50 text-[11px] dark:bg-slate-800">
                            <tr>
                              <th className="px-2.5 py-2">#</th>
                              <th className="px-2.5 py-2">{isAr ? "القسط" : "Installment"}</th>
                              <th className="px-2.5 py-2">{isAr ? "تاريخ الاستحقاق" : "Due Date"}</th>
                              <th className="px-2.5 py-2">{isAr ? "المبلغ" : "Amount"}</th>
                              <th className="px-2.5 py-2">{isAr ? "المدفوع" : "Paid"}</th>
                              <th className="px-2.5 py-2">{isAr ? "المتبقي" : "Remaining"}</th>
                              <th className="px-2.5 py-2">{isAr ? "الحالة" : "Status"}</th>
                              <th className="px-2.5 py-2">{isAr ? "إجراءات" : "Actions"}</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y dark:divide-white/5">
                            {studentInstallments.map((inst) => (
                              <tr key={inst.id}>
                                <td className="px-2.5 py-2 font-mono">{inst.installment_no}</td>
                                <td className="px-2.5 py-2 font-semibold">{isAr ? inst.label_ar : inst.label_en}</td>
                                <td className="px-2.5 py-2 font-mono">{inst.due_date}</td>
                                <td className="px-2.5 py-2 font-mono">{inst.amount.toFixed(2)}</td>
                                <td className="px-2.5 py-2 font-mono text-emerald-700">{inst.paid_amount.toFixed(2)}</td>
                                <td className="px-2.5 py-2 font-mono font-bold">{inst.remaining_amount.toFixed(2)}</td>
                                <td className="px-2.5 py-2">
                                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${statusBadgeClass(inst.status)}`}>
                                    {inst.status}
                                  </span>
                                </td>
                                <td className="px-2.5 py-2">
                                  {inst.status !== "PAID" && (
                                    <div className="flex gap-1.5">
                                      <button
                                        type="button"
                                        onClick={() => openCollectModal(a.student_id, inst)}
                                        className="rounded bg-emerald-600 px-2 py-1 font-bold text-white"
                                      >
                                        {isAr ? "سداد" : "Pay"}
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setAmendingInst(inst);
                                          setModalErr(null);
                                          const half = Number((inst.amount / 2).toFixed(2));
                                          setAmendForm({
                                            action: "EXTEND_DUE_DATE",
                                            new_due_date: inst.due_date,
                                            split_amt_1: String(half),
                                            split_date_1: inst.due_date,
                                            split_amt_2: String(Number((inst.amount - half).toFixed(2))),
                                            split_date_2: inst.due_date,
                                            reason: "",
                                          });
                                          setAmendModalOpen(true);
                                        }}
                                        className="rounded border px-2 py-1 font-semibold hover:bg-slate-50"
                                      >
                                        {isAr ? "تعديل / تقسيم" : "Amend"}
                                      </button>
                                    </div>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 4: Collections, Bank Slip Verification, Credit Notes & Refunds */}
      {tab === "collections" && (
        <div className="space-y-5">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "التحصيل وسندات القبض والتحقق البنكي" : "Payment Collection, Receipts & Bank Verification"}
            totalCount={filteredReceipts.length}
            search={receiptSearch}
            onSearchChange={setReceiptSearch}
            addLabelAr="تحصيل دفعة / قسط"
            addLabelEn="Collect Payment"
            onAdd={() => openCollectModal()}
            extraActions={
              <>
                <button
                  type="button"
                  onClick={() => {
                    setModalErr(null);
                    setCnForm({ invoice_id: assignments[0]?.invoice_id || "", amount: "", reason: "" });
                    setCnModalOpen(true);
                  }}
                  className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-bold text-amber-800 hover:bg-amber-100"
                >
                  {isAr ? "+ إشعار دائن" : "+ Credit Note"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setModalErr(null);
                    setRefundForm({
                      student_id: students[0]?.id || "",
                      amount: "",
                      refund_method: "BANK_TRANSFER",
                      external_reference: "",
                      reason: "",
                    });
                    setRefundModalOpen(true);
                  }}
                  className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-bold text-rose-800 hover:bg-rose-100"
                >
                  {isAr ? "+ استرداد لطالب" : "+ Student Refund"}
                </button>
                {allowCommercialLateFees ? (
                  <button
                    type="button"
                    onClick={() => {
                      setModalErr(null);
                      setLateFeeModalOpen(true);
                    }}
                    className="rounded-xl border px-3 py-2 text-xs font-semibold hover:bg-slate-50"
                  >
                    {isAr ? "احتساب غرامات التأخير" : "Apply Late Fees"}
                  </button>
                ) : (
                  <span
                    title={
                      isAr
                        ? "معطل حسب سياسة القطاع — يمكن تفعيله من إعدادات المنشأة والقطاع"
                        : "Disabled by sector policy — enable in Institution & Sector Settings"
                    }
                    className="inline-flex items-center rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-[11px] font-semibold text-slate-400 dark:border-white/10 dark:bg-slate-800/40"
                  >
                    {isAr ? "غرامات التأخير: معطلة" : "Late Fees: Disabled"}
                  </span>
                )}
              </>
            }
            onQuickPdfPack={() => void printTuitionPack("RECEIPTS", "merged_pdf")}
            quickPdfLabelAr="حزمة سندات القبض PDF"
            quickPdfLabelEn="Receipts Pack PDF"
            onRefresh={loadTabData}
            refreshing={loading}
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={receiptSel.selectedCount}
            totalMatchingCount={filteredReceipts.length}
            onSelectAllMatching={() => receiptSel.selectAllMatching(filteredReceipts.map((r) => r.id))}
            onClear={receiptSel.clearSelection}
            busy={tuitionBulkBusy}
            pdfPackOptions={[
              {
                id: "sel-rcpts-pdf",
                labelAr: "سندات القبض المحددة (PDF مدمج)",
                labelEn: "Selected Receipts (Merged PDF)",
                onClick: () => void printTuitionPack("RECEIPTS", "merged_pdf", { receiptIds: receiptSel.selectedIds }),
              },
              {
                id: "sel-rcpts-zip",
                labelAr: "سندات القبض المحددة (حزمة ZIP)",
                labelEn: "Selected Receipts (ZIP Pack)",
                onClick: () => void printTuitionPack("RECEIPTS", "zip", { receiptIds: receiptSel.selectedIds }),
              },
            ]}
          />

          {/* Receipts Table */}
          {filteredReceipts.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد سندات قبض بعد"
              titleEn="No payment receipts recorded yet"
              onAdd={() => openCollectModal()}
            />
          ) : (
            <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
              <table className="w-full text-start">
                <thead className="border-b bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-2.5">
                      <input type="checkbox" checked={receiptSel.allVisibleSelected} onChange={receiptSel.selectAllVisible} />
                    </th>
                    <th className="px-3 py-2.5">{isAr ? "رقم الإيصال" : "Receipt No"}</th>
                    <th className="px-3 py-2.5">{isAr ? "الطالب" : "Student"}</th>
                    <th className="px-3 py-2.5">{isAr ? "المبلغ" : "Amount"}</th>
                    <th className="px-3 py-2.5">{isAr ? "الطريقة / المرجع" : "Method / Ref"}</th>
                    <th className="px-3 py-2.5">{isAr ? "الحالة" : "Status"}</th>
                    <th className="px-3 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {filteredReceipts.map((r) => (
                    <tr key={r.id} className={receiptSel.isSelected(r.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}>
                      <td className="px-3 py-2">
                        <input type="checkbox" checked={receiptSel.isSelected(r.id)} onChange={() => receiptSel.toggleOne(r.id)} />
                      </td>
                      <td className="px-3 py-2 font-mono font-bold">{r.receipt_no}</td>
                      <td className="px-3 py-2">{isAr ? r.student_name_ar || "—" : r.student_name_en || "—"}</td>
                      <td className="px-3 py-2 font-mono font-bold">
                        {Number(r.amount).toFixed(2)} {r.currency_code || ""}
                      </td>
                      <td className="px-3 py-2">
                        {r.payment_method} · {r.external_reference || "—"}
                      </td>
                      <td className="px-3 py-2">
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${statusBadgeClass(r.verification_status)}`}>
                          {r.verification_status}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap gap-1.5">
                          {r.verification_status === "PENDING_VERIFICATION" && (
                            <>
                              <button
                                type="button"
                                onClick={() => handleVerifyReceipt(r.id, "APPROVE")}
                                className="rounded bg-emerald-600 px-2 py-1 font-bold text-white"
                              >
                                {isAr ? "اعتماد GL" : "Verify & Post"}
                              </button>
                              <button
                                type="button"
                                onClick={() => handleVerifyReceipt(r.id, "REJECT")}
                                className="rounded bg-rose-600 px-2 py-1 font-bold text-white"
                              >
                                {isAr ? "رفض" : "Reject"}
                              </button>
                            </>
                          )}
                          <a
                            href={`/api/v1/finance/receipts/${r.id}/pdf`}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded border px-2 py-1 font-semibold text-indigo-600 hover:bg-indigo-50"
                          >
                            PDF
                          </a>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* Credit Notes & Refunds side-by-side */}
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <h3 className="mb-2 text-sm font-bold">
                {isAr ? `الإشعارات الدائنة (${creditNotes.length})` : `Credit Notes (${creditNotes.length})`}
              </h3>
              {creditNotes.length === 0 ? (
                <p className="text-slate-400">{isAr ? "لا توجد إشعارات دائنة مسجلة." : "No credit notes issued yet."}</p>
              ) : (
                <div className="space-y-2">
                  {creditNotes.map((cn) => (
                    <div key={cn.id} className="flex items-center justify-between rounded-lg border p-2.5 dark:border-white/10">
                      <div>
                        <div className="font-mono font-bold">{cn.credit_note_no} · {cn.invoice_no}</div>
                        <div className="text-slate-500">
                          {isAr ? cn.full_name_ar : cn.full_name_en} — {cn.reason}
                        </div>
                      </div>
                      <div className="font-mono font-bold text-amber-700">
                        -{cn.amount.toFixed(2)} {cn.currency_code}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <h3 className="mb-2 text-sm font-bold">
                {isAr ? `الاستردادات المالية للطلاب (${refunds.length})` : `Student Refunds (${refunds.length})`}
              </h3>
              {refunds.length === 0 ? (
                <p className="text-slate-400">{isAr ? "لا توجد عمليات استرداد مسجلة." : "No student refunds issued yet."}</p>
              ) : (
                <div className="space-y-2">
                  {refunds.map((rf) => (
                    <div key={rf.id} className="flex items-center justify-between rounded-lg border p-2.5 dark:border-white/10">
                      <div>
                        <div className="font-mono font-bold">{rf.refund_no} · {rf.refund_method}</div>
                        <div className="text-slate-500">
                          {isAr ? rf.full_name_ar : rf.full_name_en} — {rf.reason}
                        </div>
                      </div>
                      <div className="font-mono font-bold text-rose-700">
                        {rf.amount.toFixed(2)} {rf.currency_code}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 5A: Tenant Payment Methods & Gateways */}
      {tab === "payment_methods" && <TenantPaymentMethodsTab />}

      {/* TAB 5B: Student Transfer Proof Verification Queue */}
      {tab === "payment_submissions" && (
        <TenantPaymentSubmissionsTab onPendingCountChange={setPendingSubmissionsCount} />
      )}

      {/* TAB 6: IFRS 15 Revenue Recognition Run & AR Aging */}
      {tab === "revenue_aging" && (
        <div className="space-y-5">
          {/* IFRS 15 Revenue Recognition Card */}
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold">
                  {isAr
                    ? "تشغيل الاعتراف الشهري بإيرادات الرسوم (IFRS 15)"
                    : "Monthly Tuition Revenue Recognition Run (IFRS 15)"}
                </h3>
                <p className="text-slate-500">
                  {isAr
                    ? "إطفاء الإيراد المؤجل (2100) وخصومات الرسوم (4190) إلى إيراد الرسوم المكتسب (4100)"
                    : "Amortizes Unearned Tuition (2100) + Contra-Revenue Discounts (4190) → Tuition Revenue (4100)"}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="month"
                  value={revRecMonth}
                  onChange={(e) => setRevRecMonth(e.target.value)}
                  className="rounded-lg border px-3 py-1.5 font-mono dark:bg-slate-950"
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleRevRecRun(true)}
                  className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 font-bold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                >
                  {isAr ? "معاينة قبل الترحيل" : "Preview (Dry Run)"}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleRevRecRun(false)}
                  className="rounded-lg bg-indigo-600 px-3.5 py-1.5 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {isAr ? "ترحيل قيد الشهر" : "Post Monthly Run"}
                </button>
              </div>
            </div>

            {revRecPreview && (
              <div className="mt-4 rounded-lg border border-indigo-200 bg-indigo-50/50 p-3 dark:border-indigo-900 dark:bg-indigo-950/30">
                <div className="flex flex-wrap items-center justify-between gap-2 font-bold">
                  <span>
                    {isAr
                      ? `معاينة شهر ${revRecPreview.period_month}: ${revRecPreview.invoices_processed} فاتورة`
                      : `Preview for ${revRecPreview.period_month}: ${revRecPreview.invoices_processed} invoices`}
                  </span>
                  <span className="font-mono">
                    DR 2100: {revRecPreview.total_net_recognized.toFixed(2)} + DR 4190:{" "}
                    {revRecPreview.total_discount_recognized.toFixed(2)} = CR 4100:{" "}
                    {revRecPreview.total_gross_recognized.toFixed(2)}
                  </span>
                </div>
                {revRecPreview.items && revRecPreview.items.length > 0 && (
                  <div className="mt-2 max-h-40 overflow-y-auto text-[11px]">
                    {revRecPreview.items.map((it) => (
                      <div key={it.invoice_id} className="flex justify-between border-t py-1 font-mono dark:border-white/10">
                        <span>{it.invoice_no}</span>
                        <span>
                          Net: {it.net_amount.toFixed(2)} · Disc: {it.discount_amount.toFixed(2)} · Gross: {it.gross_amount.toFixed(2)}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div className="mt-4">
              <div className="mb-2 font-bold text-slate-600 dark:text-slate-300">
                {isAr ? "سجل تشغيلات الاعتراف بالإيرادات" : "Posted Recognition History"}
              </div>
              {revRecRuns.length === 0 ? (
                <p className="text-slate-400">{isAr ? "لم يتم ترحيل أي تشغيل شهري بعد." : "No monthly recognition runs posted yet."}</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-start">
                    <thead className="bg-slate-50 dark:bg-slate-800">
                      <tr>
                        <th className="px-3 py-2">{isAr ? "الشهر" : "Period"}</th>
                        <th className="px-3 py-2">{isAr ? "التاريخ" : "Run Date"}</th>
                        <th className="px-3 py-2">{isAr ? "الفواتير" : "Invoices"}</th>
                        <th className="px-3 py-2">{isAr ? "صافي مؤجل 2100" : "DR 2100 Net"}</th>
                        <th className="px-3 py-2">{isAr ? "خصم مقابل 4190" : "DR 4190 Disc"}</th>
                        <th className="px-3 py-2">{isAr ? "إيراد 4100" : "CR 4100 Gross"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y font-mono dark:divide-white/5">
                      {revRecRuns.map((run) => (
                        <tr key={run.id}>
                          <td className="px-3 py-2 font-bold">{run.period_month}</td>
                          <td className="px-3 py-2">{run.run_date}</td>
                          <td className="px-3 py-2">{run.invoices_processed}</td>
                          <td className="px-3 py-2">{run.total_net_recognized.toFixed(2)}</td>
                          <td className="px-3 py-2">{run.total_discount_recognized.toFixed(2)}</td>
                          <td className="px-3 py-2 font-bold text-emerald-700">{run.total_gross_recognized.toFixed(2)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          {/* AR Aging Report */}
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold">
                  {isAr ? "تقرير أعمار الذمم المدينة (AR Aging)" : "Accounts Receivable Aging Report"}
                </h3>
                {arAging && (
                  <p className="text-slate-500">
                    {isAr ? `كما في ${arAging.as_of_date}` : `As of ${arAging.as_of_date}`} ·{" "}
                    {arAging.base_currency}
                  </p>
                )}
              </div>
              <div className="flex gap-2">
                <a
                  href={`/api/v1/finance/tuition/reports/ar-aging/export?format=csv${effectiveCampusId ? `&campus_id=${effectiveCampusId}` : ""}`}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-lg border px-3 py-1.5 font-semibold hover:bg-slate-50"
                >
                  {isAr ? "تصدير Excel/CSV" : "Export CSV"}
                </a>
                <a
                  href={`/api/v1/finance/tuition/reports/ar-aging/export?format=pdf${effectiveCampusId ? `&campus_id=${effectiveCampusId}` : ""}`}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-lg border border-indigo-200 px-3 py-1.5 font-semibold text-indigo-700 hover:bg-indigo-50"
                >
                  {isAr ? "طباعة PDF" : "Export PDF"}
                </a>
              </div>
            </div>

            {arAging && (
              <>
                <div className="mt-3 grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
                  {[
                    [isAr ? "جاري" : "Current", arAging.buckets.current],
                    ["1–30 d", arAging.buckets.days_1_30],
                    ["31–60 d", arAging.buckets.days_31_60],
                    ["61–90 d", arAging.buckets.days_61_90],
                    ["90+ d", arAging.buckets.days_90_plus],
                    [isAr ? "إجمالي الذمم" : "Total AR", arAging.total_receivable],
                  ].map(([label, val]) => (
                    <div key={String(label)} className="rounded-lg border bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800/60">
                      <div className="text-[11px] text-slate-500">{label}</div>
                      <div className="mt-1 font-mono text-sm font-extrabold">
                        {Number(val).toFixed(2)}
                      </div>
                    </div>
                  ))}
                </div>

                {arAging.items.length > 0 && (
                  <div className="mt-4 overflow-x-auto">
                    <table className="w-full text-start">
                      <thead className="bg-slate-50 dark:bg-slate-800">
                        <tr>
                          <th className="px-3 py-2">{isAr ? "الفاتورة" : "Invoice"}</th>
                          <th className="px-3 py-2">{isAr ? "الطالب" : "Student"}</th>
                          <th className="px-3 py-2">{isAr ? "الاستحقاق" : "Due Date"}</th>
                          <th className="px-3 py-2">{isAr ? "أيام التأخير" : "Overdue"}</th>
                          <th className="px-3 py-2">{isAr ? "الفئة" : "Bucket"}</th>
                          <th className="px-3 py-2">{isAr ? "الرصيد المفتوح" : "Open Balance"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y dark:divide-white/5">
                        {arAging.items.map((it) => (
                          <tr key={it.invoice_id}>
                            <td className="px-3 py-2 font-mono font-bold">{it.invoice_no}</td>
                            <td className="px-3 py-2">{isAr ? it.student_name_ar : it.student_name_en}</td>
                            <td className="px-3 py-2 font-mono">{it.due_date}</td>
                            <td className="px-3 py-2 font-mono">{it.days_overdue}</td>
                            <td className="px-3 py-2 font-mono">{it.bucket}</td>
                            <td className="px-3 py-2 font-mono font-bold">{it.open_base_amount.toFixed(2)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {/* MODALS */}
      {/* 1. Fee Structure Modal */}
      <CrudModal
        open={feeModalOpen}
        isAr={isAr}
        title={
          editingFee
            ? isAr
              ? `تعديل رسم ${terms.programSingular}`
              : `Edit ${terms.programSingular} Fee Structure`
            : isAr
              ? `إضافة رسم جديد لـ ${terms.programSingular}`
              : `Add ${terms.programSingular} Fee Structure`
        }
        onClose={() => setFeeModalOpen(false)}
        onSubmit={handleSaveFee}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{terms.programSingular}</span>
            <select
              value={feeForm.program_grade_id}
              onChange={(e) => setFeeForm({ ...feeForm, program_grade_id: e.target.value })}
              className="w-full rounded-lg border px-3 py-2"
            >
              <option value="">
                {isAr ? `عام — ${terms.allPrograms}` : `${terms.allPrograms} (${terms.wholeEntityLabel})`}
              </option>
              {grades.map((g) => (
                <option key={g.id} value={g.id}>
                  {isAr ? g.name_ar || g.name_en : g.name_en || g.name_ar}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "فئة الرسم" : "Fee Category"}</span>
            <select
              value={feeForm.fee_category}
              onChange={(e) => {
                const cat = e.target.value;
                setFeeForm({
                  ...feeForm,
                  fee_category: cat,
                  is_deferred_revenue: cat === "TUITION",
                  revenue_account_code:
                    cat === "TRANSPORT" ? "4200" : cat === "BOOKS" || cat === "UNIFORM" ? "4300" : "4100",
                });
              }}
              className="w-full rounded-lg border px-3 py-2"
            >
              <option value="TUITION">TUITION</option>
              <option value="REGISTRATION">REGISTRATION</option>
              <option value="BOOKS">BOOKS</option>
              {(terms.type === "K12_SCHOOL" ||
                terms.type === "MULTI_CAMPUS_GROUP" ||
                terms.type === "KINDERGARTEN_NURSERY" ||
                feeForm.fee_category === "UNIFORM") && <option value="UNIFORM">UNIFORM</option>}
              <option value="TRANSPORT">TRANSPORT</option>
              <option value="ACTIVITY">ACTIVITY</option>
            </select>
          </label>
          <input
            required
            value={feeForm.name_en}
            onChange={(e) => setFeeForm({ ...feeForm, name_en: e.target.value })}
            placeholder="Fee Name (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={feeForm.name_ar}
            onChange={(e) => setFeeForm({ ...feeForm, name_ar: e.target.value })}
            placeholder="اسم البند (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            type="number"
            min="0"
            step="0.01"
            value={feeForm.amount}
            onChange={(e) => setFeeForm({ ...feeForm, amount: e.target.value })}
            placeholder="Amount"
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <input
            required
            value={feeForm.revenue_account_code}
            onChange={(e) => setFeeForm({ ...feeForm, revenue_account_code: e.target.value })}
            placeholder="GL Revenue Code (4100)"
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <input
            type="number"
            min={1}
            max={24}
            value={feeForm.recognition_months}
            onChange={(e) => setFeeForm({ ...feeForm, recognition_months: Number(e.target.value) })}
            placeholder="Recognition Months (10)"
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <div className="flex items-center gap-4">
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={feeForm.is_mandatory}
                onChange={(e) => setFeeForm({ ...feeForm, is_mandatory: e.target.checked })}
              />
              <span>{isAr ? "إلزامي" : "Mandatory"}</span>
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={feeForm.is_deferred_revenue}
                onChange={(e) => setFeeForm({ ...feeForm, is_deferred_revenue: e.target.checked })}
              />
              <span>{isAr ? "مؤجل IFRS 15" : "Deferred IFRS 15"}</span>
            </label>
          </div>
        </div>
      </CrudModal>

      {/* 2. Installment Plan Modal */}
      <CrudModal
        open={planModalOpen}
        isAr={isAr}
        title={editingPlan ? (isAr ? "تعديل خطة الأقساط" : "Edit Installment Plan") : isAr ? "إضافة خطة أقساط جديدة" : "Add Installment Plan"}
        onClose={() => setPlanModalOpen(false)}
        onSubmit={handleSavePlan}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            disabled={Boolean(editingPlan)}
            value={planForm.code}
            onChange={(e) => setPlanForm({ ...planForm, code: e.target.value.toUpperCase() })}
            placeholder="PLAN-CUSTOM-4"
            className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100"
          />
          <select
            disabled={Boolean(editingPlan)}
            value={planForm.plan_type}
            onChange={(e) => setPlanForm({ ...planForm, plan_type: e.target.value })}
            className="rounded-lg border px-3 py-2 disabled:bg-slate-100"
          >
            <option value="ANNUAL">ANNUAL (1)</option>
            <option value="SEMESTER">SEMESTER (2)</option>
            <option value="TERMLY">TERMLY (3)</option>
            <option value="QUARTERLY">QUARTERLY (4)</option>
            <option value="MONTHLY">MONTHLY (10)</option>
            <option value="CUSTOM">CUSTOM (%)</option>
          </select>
          <input
            required
            value={planForm.name_en}
            onChange={(e) => setPlanForm({ ...planForm, name_en: e.target.value })}
            placeholder="Plan Name (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={planForm.name_ar}
            onChange={(e) => setPlanForm({ ...planForm, name_ar: e.target.value })}
            placeholder="اسم الخطة (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          {allowCommercialLateFees ? (
            <>
              <input
                type="number"
                min="0"
                step="0.01"
                value={planForm.late_fee_amount}
                onChange={(e) => setPlanForm({ ...planForm, late_fee_amount: e.target.value })}
                placeholder="Late Fee Amount"
                className="rounded-lg border px-3 py-2 font-mono"
              />
              <input
                type="number"
                min={0}
                value={planForm.late_fee_grace_days}
                onChange={(e) => setPlanForm({ ...planForm, late_fee_grace_days: Number(e.target.value) })}
                placeholder="Grace Days"
                className="rounded-lg border px-3 py-2 font-mono"
              />
            </>
          ) : (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-900 sm:col-span-2">
              {isAr
                ? "غرامات التأخير التجارية غير مفعلة لهذا القطاع (قيمة الغرامة 0)."
                : "Commercial late fees are disabled under the active sector policy (late fee locked at 0)."}
            </div>
          )}
          {planForm.plan_type === "CUSTOM" && (
            <div className="space-y-2 sm:col-span-2">
              <div className="flex items-center justify-between font-bold">
                <span>{isAr ? "توزيع النسب (يجب أن يكون المجموع 100%)" : "Custom Parts (must sum to 100%)"}</span>
                <button
                  type="button"
                  onClick={() =>
                    setPlanForm({
                      ...planForm,
                      custom_parts: [
                        ...planForm.custom_parts,
                        { label_en: `Part ${planForm.custom_parts.length + 1}`, label_ar: `القسط ${planForm.custom_parts.length + 1}`, percentage: 0, offset_days: 30 * planForm.custom_parts.length },
                      ],
                    })
                  }
                  className="rounded border px-2 py-0.5 text-indigo-600"
                >
                  + {isAr ? "إضافة دفعة" : "Add Part"}
                </button>
              </div>
              {planForm.custom_parts.map((pt, idx) => (
                <div key={idx} className="grid grid-cols-4 gap-2">
                  <input
                    value={pt.label_en}
                    onChange={(e) => {
                      const next = [...planForm.custom_parts];
                      next[idx] = { ...next[idx], label_en: e.target.value };
                      setPlanForm({ ...planForm, custom_parts: next });
                    }}
                    placeholder="Label EN"
                    className="rounded border px-2 py-1"
                  />
                  <input
                    dir="rtl"
                    value={pt.label_ar}
                    onChange={(e) => {
                      const next = [...planForm.custom_parts];
                      next[idx] = { ...next[idx], label_ar: e.target.value };
                      setPlanForm({ ...planForm, custom_parts: next });
                    }}
                    placeholder="التسمية"
                    className="rounded border px-2 py-1"
                  />
                  <input
                    type="number"
                    step="0.01"
                    value={pt.percentage}
                    onChange={(e) => {
                      const next = [...planForm.custom_parts];
                      next[idx] = { ...next[idx], percentage: Number(e.target.value) };
                      setPlanForm({ ...planForm, custom_parts: next });
                    }}
                    placeholder="%"
                    className="rounded border px-2 py-1 font-mono"
                  />
                  <input
                    type="number"
                    value={pt.offset_days}
                    onChange={(e) => {
                      const next = [...planForm.custom_parts];
                      next[idx] = { ...next[idx], offset_days: Number(e.target.value) };
                      setPlanForm({ ...planForm, custom_parts: next });
                    }}
                    placeholder="Days"
                    className="rounded border px-2 py-1 font-mono"
                  />
                </div>
              ))}
            </div>
          )}
        </div>
      </CrudModal>

      {/* 3. Assign Single Student Tuition Modal */}
      <CrudModal
        open={assignModalOpen}
        isAr={isAr}
        title={isAr ? "تعيين رسوم وأقساط طالب" : "Assign Student Tuition & Installments"}
        onClose={() => setAssignModalOpen(false)}
        onSubmit={handleAssignStudent}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            required
            value={assignForm.student_id}
            onChange={(e) => setAssignForm({ ...assignForm, student_id: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
            {students.map((s) => (
              <option key={s.id} value={s.id}>
                {isAr ? s.full_name_ar || s.full_name_en : s.full_name_en || s.full_name_ar} ({s.admission_no})
              </option>
            ))}
          </select>
          <select
            value={assignForm.program_grade_id}
            onChange={(e) => setAssignForm({ ...assignForm, program_grade_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? "جميع الرسوم الإلزامية" : "All Mandatory Fees"}</option>
            {grades.map((g) => (
              <option key={g.id} value={g.id}>
                {isAr ? g.name_ar || g.name_en : g.name_en || g.name_ar}
              </option>
            ))}
          </select>
          <select
            value={assignForm.installment_plan_id}
            onChange={(e) => setAssignForm({ ...assignForm, installment_plan_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? "خطة الأقساط الافتراضية" : "Default Installment Plan"}</option>
            {installmentPlans.map((p) => (
              <option key={p.id} value={p.id}>
                {isAr ? p.name_ar : p.name_en} ({p.parts_count})
              </option>
            ))}
          </select>
          <select
            value={assignForm.custom_discount_mode}
            onChange={(e) =>
              setAssignForm({ ...assignForm, custom_discount_mode: e.target.value as "" | "PERCENT" | "FIXED" })
            }
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? "بدون خصم مخصص" : "No Custom Discount"}</option>
            <option value="PERCENT">{isAr ? "خصم نسبة مئوية %" : "Percent Discount %"}</option>
            <option value="FIXED">{isAr ? "خصم مبلغ ثابت" : "Fixed Discount Amount"}</option>
          </select>
          <input
            type="number"
            min="0"
            step="0.01"
            disabled={!assignForm.custom_discount_mode}
            value={assignForm.custom_discount_value}
            onChange={(e) => setAssignForm({ ...assignForm, custom_discount_value: e.target.value })}
            placeholder={isAr ? "قيمة الخصم" : "Discount Value"}
            className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100"
          />
          <input
            value={assignForm.discount_reason}
            onChange={(e) => setAssignForm({ ...assignForm, discount_reason: e.target.value })}
            placeholder={isAr ? "سبب المنحة / الخصم" : "Scholarship / Discount Reason"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
          <input
            type="date"
            value={assignForm.first_due_date}
            onChange={(e) => setAssignForm({ ...assignForm, first_due_date: e.target.value })}
            className="rounded-lg border px-3 py-2"
          />
          <input
            type="number"
            min={1}
            max={24}
            value={assignForm.recognition_months}
            onChange={(e) => setAssignForm({ ...assignForm, recognition_months: Number(e.target.value) })}
            placeholder="IFRS 15 Months"
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <label className="flex items-center gap-2 sm:col-span-2">
            <input
              type="checkbox"
              checked={assignForm.auto_apply_sibling_discount}
              onChange={(e) => setAssignForm({ ...assignForm, auto_apply_sibling_discount: e.target.checked })}
            />
            <span>{isAr ? "تطبيق خصم الأخوة تلقائياً (خصم مقابل الإيراد 4190)" : "Auto-apply Sibling Discount (Contra-Revenue 4190)"}</span>
          </label>
        </div>
      </CrudModal>

      {/* 4. Bulk Assign Grade Modal */}
      <CrudModal
        open={bulkModalOpen}
        isAr={isAr}
        title={isAr ? "تعيين رسوم جماعي لجميع طلاب الصف" : "Bulk Assign Tuition by Grade"}
        onClose={() => setBulkModalOpen(false)}
        onSubmit={handleBulkAssign}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            required
            value={bulkForm.program_grade_id}
            onChange={(e) => setBulkForm({ ...bulkForm, program_grade_id: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "اختر الصف..." : "Select Grade..."}</option>
            {grades.map((g) => (
              <option key={g.id} value={g.id}>
                {isAr ? g.name_ar || g.name_en : g.name_en || g.name_ar}
              </option>
            ))}
          </select>
          <select
            value={bulkForm.installment_plan_id}
            onChange={(e) => setBulkForm({ ...bulkForm, installment_plan_id: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "خطة الأقساط الافتراضية" : "Default Installment Plan"}</option>
            {installmentPlans.map((p) => (
              <option key={p.id} value={p.id}>
                {isAr ? p.name_ar : p.name_en} ({p.parts_count})
              </option>
            ))}
          </select>
          <input
            type="date"
            value={bulkForm.first_due_date}
            onChange={(e) => setBulkForm({ ...bulkForm, first_due_date: e.target.value })}
            className="rounded-lg border px-3 py-2"
          />
          <input
            type="number"
            min={1}
            max={24}
            value={bulkForm.recognition_months}
            onChange={(e) => setBulkForm({ ...bulkForm, recognition_months: Number(e.target.value) })}
            className="rounded-lg border px-3 py-2 font-mono"
          />
        </div>
      </CrudModal>

      {/* 5. Amend Installment Modal */}
      <CrudModal
        open={amendModalOpen}
        isAr={isAr}
        title={isAr ? "تعديل أو تقسيم قسط" : "Amend Installment"}
        onClose={() => setAmendModalOpen(false)}
        onSubmit={handleAmendInstallment}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            value={amendForm.action}
            onChange={(e) => setAmendForm({ ...amendForm, action: e.target.value as "EXTEND_DUE_DATE" | "SPLIT" })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="EXTEND_DUE_DATE">{isAr ? "تمديد تاريخ الاستحقاق" : "Extend Due Date"}</option>
            <option value="SPLIT">{isAr ? "تقسيم القسط إلى دفعتين" : "Split Into 2 Parts"}</option>
          </select>
          {amendForm.action === "EXTEND_DUE_DATE" ? (
            <input
              required
              type="date"
              value={amendForm.new_due_date}
              onChange={(e) => setAmendForm({ ...amendForm, new_due_date: e.target.value })}
              className="rounded-lg border px-3 py-2 sm:col-span-2"
            />
          ) : (
            <>
              <input
                required
                type="number"
                step="0.01"
                value={amendForm.split_amt_1}
                onChange={(e) => setAmendForm({ ...amendForm, split_amt_1: e.target.value })}
                placeholder="Part 1 Amount"
                className="rounded-lg border px-3 py-2 font-mono"
              />
              <input
                required
                type="date"
                value={amendForm.split_date_1}
                onChange={(e) => setAmendForm({ ...amendForm, split_date_1: e.target.value })}
                className="rounded-lg border px-3 py-2"
              />
              <input
                required
                type="number"
                step="0.01"
                value={amendForm.split_amt_2}
                onChange={(e) => setAmendForm({ ...amendForm, split_amt_2: e.target.value })}
                placeholder="Part 2 Amount"
                className="rounded-lg border px-3 py-2 font-mono"
              />
              <input
                required
                type="date"
                value={amendForm.split_date_2}
                onChange={(e) => setAmendForm({ ...amendForm, split_date_2: e.target.value })}
                className="rounded-lg border px-3 py-2"
              />
            </>
          )}
          <input
            required
            value={amendForm.reason}
            onChange={(e) => setAmendForm({ ...amendForm, reason: e.target.value })}
            placeholder={isAr ? "سبب التعديل (للتدقيق)" : "Amendment Reason (Audit Trail)"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
        </div>
      </CrudModal>

      {/* 6. Collect Payment Modal */}
      <CrudModal
        open={collectModalOpen}
        isAr={isAr}
        title={isAr ? "تحصيل دفعة رسوم (قسط محدد أو FIFO)" : "Collect Tuition Payment (Installment / Partial / FIFO)"}
        onClose={() => setCollectModalOpen(false)}
        onSubmit={handleCollectPayment}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            required
            value={collectForm.student_id}
            onChange={async (e) => {
              const sid = e.target.value;
              setCollectForm({ ...collectForm, student_id: sid, installment_id: "" });
              if (sid) {
                const rows = await clientApiFetch<InstallmentRow[]>(
                  `/api/v1/finance/tuition/students/${sid}/installments`,
                  { locale },
                ).catch(() => []);
                setCollectStudentInsts(rows.filter((r) => r.status !== "PAID"));
              }
            }}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
            {students.map((s) => (
              <option key={s.id} value={s.id}>
                {isAr ? s.full_name_ar || s.full_name_en : s.full_name_en || s.full_name_ar}
              </option>
            ))}
          </select>
          <select
            value={collectForm.installment_id}
            onChange={(e) => {
              const id = e.target.value;
              const match = collectStudentInsts.find((x) => x.id === id);
              setCollectForm({
                ...collectForm,
                installment_id: id,
                amount: match ? String(match.remaining_amount) : collectForm.amount,
                auto_allocate_fifo: !id,
              });
            }}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "توزيع تلقائي FIFO على أقدم الأقساط" : "Auto-allocate FIFO across oldest unpaid installments"}</option>
            {collectStudentInsts.map((inst) => (
              <option key={inst.id} value={inst.id}>
                #{inst.installment_no} {isAr ? inst.label_ar : inst.label_en} — {inst.remaining_amount.toFixed(2)} ({inst.due_date})
              </option>
            ))}
          </select>
          <input
            required
            type="number"
            min="0.01"
            step="0.01"
            value={collectForm.amount}
            onChange={(e) => setCollectForm({ ...collectForm, amount: e.target.value })}
            placeholder={isAr ? "المبلغ المحصّل" : "Amount Collected"}
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <select
            value={collectForm.payment_method}
            onChange={(e) => setCollectForm({ ...collectForm, payment_method: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="CASH">CASH</option>
            <option value="BANK_TRANSFER">BANK_TRANSFER</option>
            <option value="CHEQUE">CHEQUE</option>
            <option value="ONLINE_GATEWAY">ONLINE_GATEWAY</option>
            <option value="MOBILE_WALLET">MOBILE_WALLET</option>
          </select>
          <input
            value={collectForm.external_reference}
            onChange={(e) => setCollectForm({ ...collectForm, external_reference: e.target.value })}
            placeholder={isAr ? "رقم المرجع / الحوالة (اختياري)" : "External Reference (Optional)"}
            className="rounded-lg border px-3 py-2 font-mono sm:col-span-2"
          />
        </div>
      </CrudModal>

      {/* 7. Credit Note Modal */}
      <CrudModal
        open={cnModalOpen}
        isAr={isAr}
        title={isAr ? "إصدار إشعار دائن (Credit Note)" : "Issue Student Credit Note"}
        onClose={() => setCnModalOpen(false)}
        onSubmit={handleCreateCreditNote}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs">
          <select
            required
            value={cnForm.invoice_id}
            onChange={(e) => setCnForm({ ...cnForm, invoice_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? "اختر الفاتورة..." : "Select Invoice..."}</option>
            {assignments.map((a) => (
              <option key={a.invoice_id} value={a.invoice_id}>
                {a.invoice_no} — {isAr ? a.full_name_ar : a.full_name_en} ({a.net_amount.toFixed(2)})
              </option>
            ))}
          </select>
          <input
            required
            type="number"
            min="0.01"
            step="0.01"
            value={cnForm.amount}
            onChange={(e) => setCnForm({ ...cnForm, amount: e.target.value })}
            placeholder={isAr ? "مبلغ الإشعار الدائن" : "Credit Note Amount"}
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <input
            required
            value={cnForm.reason}
            onChange={(e) => setCnForm({ ...cnForm, reason: e.target.value })}
            placeholder={isAr ? "سبب الإشعار الدائن (انسحاب / تعديل رسوم...)" : "Reason (Withdrawal / Fee adjustment...)"}
            className="rounded-lg border px-3 py-2"
          />
        </div>
      </CrudModal>

      {/* 8. Refund Modal */}
      <CrudModal
        open={refundModalOpen}
        isAr={isAr}
        title={isAr ? "صرف استرداد مالي لطالب" : "Issue Student Refund"}
        onClose={() => setRefundModalOpen(false)}
        onSubmit={handleCreateRefund}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            required
            value={refundForm.student_id}
            onChange={(e) => setRefundForm({ ...refundForm, student_id: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
            {students.map((s) => (
              <option key={s.id} value={s.id}>
                {isAr ? s.full_name_ar || s.full_name_en : s.full_name_en || s.full_name_ar}
              </option>
            ))}
          </select>
          <input
            required
            type="number"
            min="0.01"
            step="0.01"
            value={refundForm.amount}
            onChange={(e) => setRefundForm({ ...refundForm, amount: e.target.value })}
            placeholder={isAr ? "مبلغ الاسترداد" : "Refund Amount"}
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <select
            value={refundForm.refund_method}
            onChange={(e) => setRefundForm({ ...refundForm, refund_method: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="BANK_TRANSFER">BANK_TRANSFER</option>
            <option value="CASH">CASH</option>
            <option value="CHEQUE">CHEQUE</option>
          </select>
          <input
            required
            value={refundForm.reason}
            onChange={(e) => setRefundForm({ ...refundForm, reason: e.target.value })}
            placeholder={isAr ? "سبب الاسترداد" : "Refund Reason"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
        </div>
      </CrudModal>

      {/* 9. Late Fees Modal */}
      <CrudModal
        open={lateFeeModalOpen}
        isAr={isAr}
        title={isAr ? "احتساب غرامات التأخير على الأقساط المتأخرة" : "Assess Late Fees on Overdue Installments"}
        onClose={() => setLateFeeModalOpen(false)}
        onSubmit={handleApplyLateFees}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            type="number"
            min="0.01"
            step="0.01"
            value={lateFeeForm.late_fee_amount}
            onChange={(e) => setLateFeeForm({ ...lateFeeForm, late_fee_amount: e.target.value })}
            placeholder="Late Fee Amount"
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <input
            required
            type="number"
            min={0}
            value={lateFeeForm.grace_days}
            onChange={(e) => setLateFeeForm({ ...lateFeeForm, grace_days: Number(e.target.value) })}
            placeholder="Grace Days"
            className="rounded-lg border px-3 py-2 font-mono"
          />
        </div>
      </CrudModal>

      {/* 10. Student Account Statement Modal */}
      <CrudModal
        open={statementOpen}
        isAr={isAr}
        maxWidthClass="max-w-3xl"
        title={
          statementData
            ? `${isAr ? "كشف حساب الطالب" : "Student Account Statement"} — ${
                isAr ? statementData.student.full_name_ar : statementData.student.full_name_en
              }`
            : isAr
              ? "كشف حساب الطالب"
              : "Student Account Statement"
        }
        onClose={() => setStatementOpen(false)}
      >
        {statementData && (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
              <div className="font-mono">
                {isAr ? "الرصيد المستحق" : "Closing AR"}: <b>{statementData.closing_ar_balance.toFixed(2)} {statementData.currency_code}</b> ·{" "}
                {isAr ? "رصيد دائن مقدم" : "Advance Credit"}: <b>{statementData.advance_credit_balance.toFixed(2)}</b>
              </div>
              <div className="flex gap-2">
                <a
                  href={`/api/v1/finance/tuition/students/${statementData.student.id}/statement/export?format=csv&lang=${locale}`}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded border bg-white px-2.5 py-1 font-semibold"
                >
                  CSV
                </a>
                <a
                  href={`/api/v1/finance/tuition/students/${statementData.student.id}/statement/export?format=pdf&lang=${locale}`}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-semibold text-indigo-700"
                >
                  PDF
                </a>
              </div>
            </div>
            <div className="max-h-72 overflow-y-auto">
              <table className="w-full text-start">
                <thead className="bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="px-2 py-1.5">{isAr ? "التاريخ" : "Date"}</th>
                    <th className="px-2 py-1.5">{isAr ? "المرجع" : "Ref"}</th>
                    <th className="px-2 py-1.5">{isAr ? "البيان" : "Description"}</th>
                    <th className="px-2 py-1.5">{isAr ? "مدين" : "Debit"}</th>
                    <th className="px-2 py-1.5">{isAr ? "دائن" : "Credit"}</th>
                    <th className="px-2 py-1.5">{isAr ? "الرصيد" : "Balance"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y font-mono dark:divide-white/5">
                  {statementData.entries.map((e, idx) => (
                    <tr key={idx}>
                      <td className="px-2 py-1.5">{e.date}</td>
                      <td className="px-2 py-1.5">{e.ref_no}</td>
                      <td className="px-2 py-1.5 font-sans">{isAr ? e.description_ar : e.description_en}</td>
                      <td className="px-2 py-1.5">{e.debit.toFixed(2)}</td>
                      <td className="px-2 py-1.5 text-emerald-700">{e.credit.toFixed(2)}</td>
                      <td className="px-2 py-1.5 font-bold">{e.running_balance.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deletingItem)}
        isAr={isAr}
        itemLabel={deletingItem?.label || ""}
        busy={busy}
        onCancel={() => setDeletingItem(null)}
        onConfirm={handleConfirmDelete}
      />
    </div>
  );
}
