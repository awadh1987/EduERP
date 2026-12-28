"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { downloadBulkBinary } from "@/components/shared/CrudPrimitives";

type AcademicHrTab = "contracts" | "workload" | "payroll" | "gl_posting";

interface RankOption {
  code: string;
  ar: string;
  en: string;
}

interface OverviewPayload {
  sector: {
    institution_type: string;
    hub_title_ar: string;
    hub_title_en: string;
    staff_tab_ar: string;
    staff_tab_en: string;
    workload_tab_ar: string;
    workload_tab_en: string;
    visiting_label_ar: string;
    visiting_label_en: string;
    quorum_unit_ar: string;
    quorum_unit_en: string;
    default_category: string;
    suggested_ranks: RankOption[];
  };
  tenant_slug: string;
  default_currency: string;
  capabilities: {
    can_manage_contracts: boolean;
    can_view_workload: boolean;
    can_manage_payroll: boolean;
    can_post_gl: boolean;
  };
  kpis: {
    active_contracts: number;
    full_time_count: number;
    visiting_hourly_count: number;
    total_scheduled_weekly_hours: number;
    total_payroll_runs: number;
    posted_gl_runs: number;
    latest_run_net_total: number;
  };
  users: Array<{
    id: string;
    username: string;
    email: string | null;
    full_name_ar: string;
    full_name_en: string;
  }>;
  org_units: Array<{
    id: string;
    code: string;
    name_ar: string;
    name_en: string;
  }>;
}

interface StaffContract {
  id: string;
  contract_number: string;
  user_id: string;
  username: string | null;
  full_name_ar: string | null;
  full_name_en: string | null;
  org_unit_id: string | null;
  org_unit_name_ar: string | null;
  org_unit_name_en: string | null;
  employment_category: string;
  academic_rank: string | null;
  contract_type: "FULL_TIME_SALARIED" | "VISITING_HOURLY" | "PART_TIME";
  currency_code: string;
  base_monthly_salary: number;
  housing_allowance: number;
  transport_allowance: number;
  weekly_quorum_hours: number;
  hourly_rate: number;
  overload_hourly_rate: number;
  tax_deduction_pct: number;
  social_insurance_pct: number;
  bank_account_iban: string | null;
  start_date: string | null;
  end_date: string | null;
  status: "ACTIVE" | "SUSPENDED" | "TERMINATED";
}

interface WorkloadItem {
  contract_id: string;
  contract_number: string;
  user_id: string;
  username: string;
  full_name_ar: string;
  full_name_en: string;
  org_unit_name_ar: string | null;
  org_unit_name_en: string | null;
  employment_category: string;
  academic_rank: string | null;
  contract_type: string;
  currency_code: string;
  weekly_quorum_hours: number;
  hourly_rate: number;
  overload_hourly_rate: number;
  active_slots_count: number;
  course_codes: string[];
  scheduled_weekly_hours: number;
  scheduled_monthly_hours: number;
  quorum_utilization_pct: number;
  is_overloaded: boolean;
  auto_monthly_payable_hours: number;
  delivered_teaching_hours_override: number | null;
  payable_overload_or_hourly_hours: number;
  estimated_workload_pay: number;
  estimated_gross_pay: number;
  estimated_net_pay: number;
  biometric_absent_days: number;
  adjustment: {
    id: string;
    period_month: string;
    delivered_teaching_hours: number | null;
    absence_days: number;
    advance_deduction: number;
    bonus_amount: number;
    notes: string | null;
  } | null;
}

interface GlVoucherLine {
  side: "DEBIT" | "CREDIT";
  account_code: string;
  account_name_ar: string;
  account_name_en: string;
  debit: number;
  credit: number;
}

interface GlVoucherPayload {
  currency_code: string;
  total_debit: number;
  total_credit: number;
  difference: number;
  balanced: boolean;
  gl_journal_ref?: string;
  journal_entry_id?: string | null;
  posted_in_gl_tables?: boolean;
  posted_at?: string;
  lines: GlVoucherLine[];
}

interface PayrollRun {
  id: string;
  run_code: string;
  period_month: string;
  currency_code: string;
  title_ar: string;
  title_en: string;
  status: "DRAFT" | "CALCULATED" | "APPROVED" | "POSTED_TO_GL";
  total_gross: number;
  total_deductions: number;
  total_net: number;
  gl_journal_ref: string | null;
  gl_journal_payload: GlVoucherPayload | null;
  posted_at: string | null;
  payslip_count: number | null;
}

interface PayslipItem {
  id: string;
  payroll_run_id: string;
  contract_id: string;
  user_id: string;
  contract_number: string | null;
  contract_type: string | null;
  employment_category: string | null;
  academic_rank: string | null;
  full_name_ar: string | null;
  full_name_en: string | null;
  scheduled_weekly_hours: number;
  payable_overload_or_hourly_hours: number;
  base_pay: number;
  allowances_pay: number;
  workload_hourly_pay: number;
  bonus_pay: number;
  gross_pay: number;
  absence_deduction: number;
  statutory_deduction: number;
  advance_deduction: number;
  total_deductions: number;
  net_pay: number;
  payslip_serial: string;
}

interface ContractDraftForm extends Record<string, unknown> {
  contract_number: string;
  user_id: string;
  org_unit_id: string;
  employment_category: string;
  academic_rank: string;
  contract_type: "FULL_TIME_SALARIED" | "VISITING_HOURLY" | "PART_TIME";
  currency_code: string;
  base_monthly_salary: string;
  housing_allowance: string;
  transport_allowance: string;
  weekly_quorum_hours: string;
  hourly_rate: string;
  overload_hourly_rate: string;
  tax_deduction_pct: string;
  social_insurance_pct: string;
  bank_account_iban: string;
  start_date: string;
  end_date: string;
}

function currentYearMonth(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function fmtMoney(v: number | null | undefined, curr?: string): string {
  const num = Number(v || 0);
  const formatted = num.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return curr ? `${formatted} ${curr}` : formatted;
}

function extractApiError(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

const INITIAL_CONTRACT_FORM: ContractDraftForm = {
  contract_number: "",
  user_id: "",
  org_unit_id: "",
  employment_category: "FACULTY",
  academic_rank: "ASST_PROFESSOR",
  contract_type: "FULL_TIME_SALARIED",
  currency_code: "YER",
  base_monthly_salary: "300000",
  housing_allowance: "40000",
  transport_allowance: "20000",
  weekly_quorum_hours: "12",
  hourly_rate: "0",
  overload_hourly_rate: "8000",
  tax_deduction_pct: "5",
  social_insurance_pct: "6",
  bank_account_iban: "",
  start_date: todayIso(),
  end_date: "",
};

export function AcademicHrAndPayrollHub() {
  const { locale } = useLocale();
  const isAr = locale === "ar";

  const [activeTab, setActiveTab] = useState<AcademicHrTab>("contracts");
  const [overview, setOverview] = useState<OverviewPayload | null>(null);
  const [contracts, setContracts] = useState<StaffContract[]>([]);
  const [periodMonth, setPeriodMonth] = useState<string>(currentYearMonth());
  const [workloadItems, setWorkloadItems] = useState<WorkloadItem[]>([]);
  const [workloadSummary, setWorkloadSummary] = useState<{
    active_contracts: number;
    overloaded_instructors: number;
    total_scheduled_weekly_hours: number;
    total_payable_monthly_hours: number;
  } | null>(null);
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [selectedRunDetail, setSelectedRunDetail] = useState<{
    run: PayrollRun;
    payslips: PayslipItem[];
    gl_voucher_preview: GlVoucherPayload;
  } | null>(null);

  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Contract form (with persisted draft)
  const [editingContractId, setEditingContractId] = useState<string | null>(null);
  const contractDraft = usePersistedFormDraft<ContractDraftForm>(
    "p14_academic_hr_contract_form",
    INITIAL_CONTRACT_FORM,
    { enabled: !editingContractId },
  );

  // Monthly adjustment form state
  const [adjContractId, setAdjContractId] = useState<string>("");
  const [adjDeliveredHours, setAdjDeliveredHours] = useState<string>("");
  const [adjAbsenceDays, setAdjAbsenceDays] = useState<string>("0");
  const [adjAdvanceDed, setAdjAdvanceDed] = useState<string>("0");
  const [adjBonusAmt, setAdjBonusAmt] = useState<string>("0");
  const [adjNotes, setAdjNotes] = useState<string>("");

  // Create payroll run form state
  const [newRunMonth, setNewRunMonth] = useState<string>(currentYearMonth());
  const [newRunCurrency, setNewRunCurrency] = useState<string>("YER");
  const [newRunTitleAr, setNewRunTitleAr] = useState<string>("");
  const [newRunTitleEn, setNewRunTitleEn] = useState<string>("");

  // GL posting options
  const [glNotes, setGlNotes] = useState<string>("");

  const notify = useCallback((kind: "ok" | "err", text: string) => {
    setFeedback({ kind, text });
  }, []);

  const loadRunDetail = useCallback(async (runId: string) => {
    if (!runId) {
      setSelectedRunDetail(null);
      return;
    }
    try {
      const detail = await clientApiFetch<{
        run: PayrollRun;
        payslips: PayslipItem[];
        gl_voucher_preview: GlVoucherPayload;
      }>(`/api/v1/academic-hr-payroll/runs/${runId}`);
      setSelectedRunDetail(detail);
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر تحميل تفاصيل مسير الرواتب" : "Failed to load payroll run detail"));
    }
  }, [isAr, notify]);

  const loadWorkload = useCallback(async (pm: string) => {
    try {
      const res = await clientApiFetch<{
        period_month: string;
        summary: {
          active_contracts: number;
          overloaded_instructors: number;
          total_scheduled_weekly_hours: number;
          total_payable_monthly_hours: number;
        };
        items: WorkloadItem[];
      }>(`/api/v1/academic-hr-payroll/workload-analysis?period_month=${encodeURIComponent(pm)}`);
      setWorkloadItems(res.items || []);
      setWorkloadSummary(res.summary || null);
      if (!adjContractId && res.items && res.items.length > 0) {
        setAdjContractId(res.items[0].contract_id);
      }
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر تحميل تحليل الأنصبة التدريسية" : "Failed to load workload analysis"));
    }
  }, [adjContractId, isAr, notify]);

  const refreshAll = useCallback(async () => {
    setLoading(true);
    try {
      const [ov, ct, rn] = await Promise.all([
        clientApiFetch<OverviewPayload>("/api/v1/academic-hr-payroll/overview"),
        clientApiFetch<{ count: number; contracts: StaffContract[] }>("/api/v1/academic-hr-payroll/contracts"),
        clientApiFetch<{ count: number; runs: PayrollRun[] }>("/api/v1/academic-hr-payroll/runs"),
      ]);
      setOverview(ov);
      setContracts(ct.contracts || []);
      setRuns(rn.runs || []);
      if (ov.default_currency) {
        setNewRunCurrency((prev) => prev || ov.default_currency);
      }
      if (!editingContractId && !contractDraft.values.user_id && ov.users.length > 0) {
        contractDraft.patchValues({
          user_id: ov.users[0].id,
          employment_category: ov.sector.default_category || "FACULTY",
          currency_code: ov.default_currency || "YER",
        });
      }
      const nextRunId = selectedRunId || rn.runs?.[0]?.id || "";
      if (nextRunId) {
        setSelectedRunId(nextRunId);
        await loadRunDetail(nextRunId);
      }
      await loadWorkload(periodMonth);
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر تحميل بيانات الموارد البشرية والرواتب" : "Failed to load Academic HR & Payroll data"));
    } finally {
      setLoading(false);
    }
  }, [editingContractId, contractDraft, selectedRunId, loadRunDetail, loadWorkload, periodMonth, notify, isAr]);

  useEffect(() => {
    void refreshAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!loading) {
      void loadWorkload(periodMonth);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [periodMonth]);

  useEffect(() => {
    if (selectedRunId) {
      void loadRunDetail(selectedRunId);
    }
  }, [selectedRunId, loadRunDetail]);

  const sector = overview?.sector;
  const caps = overview?.capabilities;

  const tabs = useMemo(
    () => [
      {
        id: "contracts" as const,
        icon: "📑",
        label: isAr
          ? sector?.staff_tab_ar || "العقود والكادر الأكاديمي والإداري"
          : sector?.staff_tab_en || "Staff & Faculty Contracts",
      },
      {
        id: "workload" as const,
        icon: "⏱️",
        label: isAr
          ? sector?.workload_tab_ar || "الأنصبة التدريسية والساعات الإضافية"
          : sector?.workload_tab_en || "Live Teaching Workload & Quorum",
      },
      {
        id: "payroll" as const,
        icon: "💰",
        label: isAr ? "مسيرات الرواتب الشهرية والقسائم" : "Monthly Payroll Runs & Payslips",
      },
      {
        id: "gl_posting" as const,
        icon: "📒",
        label: isAr ? "الترحيل المحاسبي للأستاذ العام" : "Payroll-to-GL Balanced Posting",
      },
    ],
    [isAr, sector],
  );

  // ------------------------------------------------------------------
  // Handlers
  // ------------------------------------------------------------------
  const handleSaveContract = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyAction("save_contract");
    setFeedback(null);
    const v = contractDraft.values;
    try {
      const payload = {
        contract_number: v.contract_number.trim().toUpperCase(),
        user_id: v.user_id,
        org_unit_id: v.org_unit_id || null,
        employment_category: v.employment_category,
        academic_rank: v.academic_rank.trim() || null,
        contract_type: v.contract_type,
        currency_code: (v.currency_code || "YER").trim().toUpperCase(),
        base_monthly_salary: Number(v.base_monthly_salary || 0),
        housing_allowance: Number(v.housing_allowance || 0),
        transport_allowance: Number(v.transport_allowance || 0),
        weekly_quorum_hours: Number(v.weekly_quorum_hours || 0),
        hourly_rate: Number(v.hourly_rate || 0),
        overload_hourly_rate: Number(v.overload_hourly_rate || 0),
        tax_deduction_pct: Number(v.tax_deduction_pct || 0),
        social_insurance_pct: Number(v.social_insurance_pct || 0),
        bank_account_iban: v.bank_account_iban.trim() || null,
        start_date: v.start_date || todayIso(),
        end_date: v.end_date || null,
      };
      if (editingContractId) {
        await clientApiFetch(`/api/v1/academic-hr-payroll/contracts/${editingContractId}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        notify("ok", isAr ? "تم تحديث العقد بنجاح." : "Contract updated successfully.");
        setEditingContractId(null);
      } else {
        await clientApiFetch("/api/v1/academic-hr-payroll/contracts", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        notify("ok", isAr ? "تم إنشاء العقد الوظيفي بنجاح." : "Staff contract created successfully.");
        contractDraft.clearDraft({
          ...INITIAL_CONTRACT_FORM,
          user_id: overview?.users[0]?.id || "",
          employment_category: sector?.default_category || "FACULTY",
          currency_code: overview?.default_currency || "YER",
          start_date: todayIso(),
        });
      }
      await refreshAll();
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر حفظ العقد" : "Failed to save contract"));
    } finally {
      setBusyAction(null);
    }
  };

  const handleEditContract = (c: StaffContract) => {
    setEditingContractId(c.id);
    contractDraft.setValues({
      contract_number: c.contract_number,
      user_id: c.user_id,
      org_unit_id: c.org_unit_id || "",
      employment_category: c.employment_category,
      academic_rank: c.academic_rank || "",
      contract_type: c.contract_type,
      currency_code: c.currency_code,
      base_monthly_salary: String(c.base_monthly_salary),
      housing_allowance: String(c.housing_allowance),
      transport_allowance: String(c.transport_allowance),
      weekly_quorum_hours: String(c.weekly_quorum_hours),
      hourly_rate: String(c.hourly_rate),
      overload_hourly_rate: String(c.overload_hourly_rate),
      tax_deduction_pct: String(c.tax_deduction_pct),
      social_insurance_pct: String(c.social_insurance_pct),
      bank_account_iban: c.bank_account_iban || "",
      start_date: c.start_date || todayIso(),
      end_date: c.end_date || "",
    });
  };

  const handleToggleContractStatus = async (c: StaffContract) => {
    setBusyAction(`status_${c.id}`);
    setFeedback(null);
    const nextStatus = c.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE";
    try {
      await clientApiFetch(`/api/v1/academic-hr-payroll/contracts/${c.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      notify(
        "ok",
        isAr
          ? `تم تغيير حالة العقد ${c.contract_number} إلى ${nextStatus}.`
          : `Contract ${c.contract_number} status updated to ${nextStatus}.`,
      );
      await refreshAll();
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر تحديث الحالة" : "Failed to update status"));
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveAdjustment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!adjContractId) return;
    setBusyAction("save_adj");
    setFeedback(null);
    try {
      await clientApiFetch("/api/v1/academic-hr-payroll/attendance-adjustments", {
        method: "POST",
        body: JSON.stringify({
          contract_id: adjContractId,
          period_month: periodMonth,
          delivered_teaching_hours: adjDeliveredHours.trim() === "" ? null : Number(adjDeliveredHours),
          absence_days: Number(adjAbsenceDays || 0),
          advance_deduction: Number(adjAdvanceDed || 0),
          bonus_amount: Number(adjBonusAmt || 0),
          notes: adjNotes.trim() || null,
        }),
      });
      notify("ok", isAr ? "تم حفظ التسوية الشهرية للحضور والساعات." : "Monthly attendance & workload adjustment saved.");
      await loadWorkload(periodMonth);
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر حفظ التسوية الشهرية" : "Failed to save monthly adjustment"));
    } finally {
      setBusyAction(null);
    }
  };

  const handleCreateRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyAction("create_run");
    setFeedback(null);
    try {
      const created = await clientApiFetch<PayrollRun>("/api/v1/academic-hr-payroll/runs", {
        method: "POST",
        body: JSON.stringify({
          period_month: newRunMonth,
          currency_code: newRunCurrency.trim().toUpperCase(),
          title_ar: newRunTitleAr.trim() || null,
          title_en: newRunTitleEn.trim() || null,
        }),
      });
      notify("ok", isAr ? `تم إنشاء مسير الرواتب ${created.run_code}.` : `Payroll run ${created.run_code} created.`);
      setSelectedRunId(created.id);
      setNewRunTitleAr("");
      setNewRunTitleEn("");
      await refreshAll();
      await loadRunDetail(created.id);
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر إنشاء مسير الرواتب" : "Failed to create payroll run"));
    } finally {
      setBusyAction(null);
    }
  };

  const handleCalculateRun = async (runId: string) => {
    setBusyAction(`calc_${runId}`);
    setFeedback(null);
    try {
      const detail = await clientApiFetch<{
        run: PayrollRun;
        payslips: PayslipItem[];
        gl_voucher_preview: GlVoucherPayload;
      }>(`/api/v1/academic-hr-payroll/runs/${runId}/calculate`, {
        method: "POST",
      });
      setSelectedRunDetail(detail);
      notify(
        "ok",
        isAr
          ? `تم احتساب المسير آلياً (${detail.payslips.length} قسيمة) — الصافي: ${fmtMoney(detail.run.total_net, detail.run.currency_code)}`
          : `Payroll calculated (${detail.payslips.length} payslips) — Net: ${fmtMoney(detail.run.total_net, detail.run.currency_code)}`,
      );
      await refreshAll();
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر احتساب مسير الرواتب" : "Failed to calculate payroll run"));
    } finally {
      setBusyAction(null);
    }
  };

  const handlePostRunToGl = async (runId: string) => {
    setBusyAction(`post_gl_${runId}`);
    setFeedback(null);
    try {
      const res = await clientApiFetch<{
        run: PayrollRun;
        gl_journal_ref: string;
      }>(`/api/v1/academic-hr-payroll/runs/${runId}/post-to-gl`, {
        method: "POST",
        body: JSON.stringify({ notes: glNotes.trim() || null }),
      });
      notify(
        "ok",
        isAr
          ? `تم اعتماد وترحيل القيد المتوازن للأستاذ العام بنجاح — المرجع: ${res.gl_journal_ref}`
          : `Balanced GL journal posted successfully — Ref: ${res.gl_journal_ref}`,
      );
      setGlNotes("");
      await refreshAll();
      await loadRunDetail(runId);
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر ترحيل القيد للأستاذ العام" : "Failed to post payroll to GL"));
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownloadMasterPdf = async (run: PayrollRun) => {
    setBusyAction(`pdf_run_${run.id}`);
    try {
      await downloadBulkBinary(
        `/api/v1/academic-hr-payroll/runs/${run.id}/payroll-sheet.pdf?locale=${locale}`,
        {
          method: "GET",
          locale,
          fallbackFilename: `payroll_sheet_${run.run_code}.pdf`,
        },
      );
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر تحميل ملف PDF" : "Failed to download PDF"));
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownloadPayslipPdf = async (slip: PayslipItem) => {
    setBusyAction(`pdf_slip_${slip.id}`);
    try {
      await downloadBulkBinary(
        `/api/v1/academic-hr-payroll/payslips/${slip.id}/payslip.pdf?locale=${locale}`,
        {
          method: "GET",
          locale,
          fallbackFilename: `payslip_${slip.payslip_serial}.pdf`,
        },
      );
    } catch (err) {
      notify("err", extractApiError(err, isAr ? "تعذر تحميل قسيمة الراتب" : "Failed to download payslip PDF"));
    } finally {
      setBusyAction(null);
    }
  };

  const activeRun = selectedRunDetail?.run || runs.find((r) => r.id === selectedRunId) || null;
  const activeVoucher = selectedRunDetail?.gl_voucher_preview || activeRun?.gl_journal_payload || null;

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="rounded-3xl border border-indigo-200/70 bg-gradient-to-br from-indigo-950 via-slate-900 to-teal-950 p-6 text-white shadow-xl">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-[11px] font-bold text-teal-200">
              <span>👔</span>
              <span>
                {isAr
                  ? "محرك الأنصبة التدريسية المتزامن مع الجداول P11 والترحيل المحاسبي GL"
                  : "Phase-P11 Timetable-Synced Workload & Double-Entry GL Payroll"}
              </span>
            </div>
            <h2 className="text-xl font-extrabold tracking-tight sm:text-2xl">
              {isAr
                ? sector?.hub_title_ar || "الموارد البشرية الأكاديمية والأنصبة والرواتب"
                : sector?.hub_title_en || "Academic HR, Workload & Payroll-to-GL"}
            </h2>
            <p className="max-w-3xl text-xs text-slate-300 sm:text-sm">
              {isAr
                ? "إدارة عقود الكادر الدائم والساعات الإضافية والمحاضرين المتعاقدين بالساعة مع احتساب تلقائي للأنصبة وترحيل قيود متوازنة مباشرةً للأستاذ العام."
                : "Manage salaried contracts with overload credit hours, visiting hourly lecturers, automated monthly payroll calculation, and balanced double-entry GL posting."}
            </p>
          </div>
          <button
            type="button"
            onClick={() => void refreshAll()}
            disabled={loading}
            className="rounded-xl border border-white/20 bg-white/10 px-4 py-2 text-xs font-bold text-white transition hover:bg-white/20 disabled:opacity-50"
          >
            {loading ? (isAr ? "جاري التحديث..." : "Refreshing...") : isAr ? "🔄 تحديث البيانات" : "🔄 Refresh"}
          </button>
        </div>

        {/* KPI Cards */}
        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-2xl border border-white/10 bg-white/10 p-3.5 backdrop-blur-md">
            <div className="text-[11px] font-semibold text-indigo-200">
              {isAr ? "العقود النشطة" : "Active Contracts"}
            </div>
            <div className="mt-1 text-2xl font-extrabold">{overview?.kpis.active_contracts ?? 0}</div>
            <div className="mt-0.5 text-[10px] text-slate-300">
              {isAr
                ? `دائم: ${overview?.kpis.full_time_count ?? 0} · بالساعة: ${overview?.kpis.visiting_hourly_count ?? 0}`
                : `Full-Time: ${overview?.kpis.full_time_count ?? 0} · Hourly: ${overview?.kpis.visiting_hourly_count ?? 0}`}
            </div>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/10 p-3.5 backdrop-blur-md">
            <div className="text-[11px] font-semibold text-teal-200">
              {isAr ? "ساعات الجدول الأسبوعي (P11)" : "P11 Scheduled Weekly Hrs"}
            </div>
            <div className="mt-1 text-2xl font-extrabold">
              {(overview?.kpis.total_scheduled_weekly_hours ?? 0).toFixed(2)}h
            </div>
            <div className="mt-0.5 text-[10px] text-slate-300">
              {isAr ? sector?.quorum_unit_ar || "ساعة / أسبوع" : sector?.quorum_unit_en || "Hrs / Week"}
            </div>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/10 p-3.5 backdrop-blur-md">
            <div className="text-[11px] font-semibold text-amber-200">
              {isAr ? "مسيرات الرواتب المرحّلة GL" : "GL-Posted Payroll Runs"}
            </div>
            <div className="mt-1 text-2xl font-extrabold">
              {overview?.kpis.posted_gl_runs ?? 0} / {overview?.kpis.total_payroll_runs ?? 0}
            </div>
            <div className="mt-0.5 text-[10px] text-slate-300">
              {isAr ? "قيود مزدوجة متوازنة" : "Balanced Double-Entry"}
            </div>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/10 p-3.5 backdrop-blur-md">
            <div className="text-[11px] font-semibold text-emerald-200">
              {isAr ? "صافي آخر مسير" : "Latest Run Net Total"}
            </div>
            <div className="mt-1 text-xl font-extrabold">
              {fmtMoney(overview?.kpis.latest_run_net_total ?? 0, overview?.default_currency)}
            </div>
            <div className="mt-0.5 text-[10px] text-slate-300">
              {isAr ? "جاهز للصرف والأستاذ العام" : "Disbursement & GL Ready"}
            </div>
          </div>
        </div>
      </div>

      {/* Feedback Toast */}
      {feedback && (
        <div
          role="alert"
          className={`flex items-center justify-between gap-3 rounded-2xl border px-4 py-3 text-xs font-bold ${
            feedback.kind === "ok"
              ? "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
              : "border-rose-300 bg-rose-50 text-rose-900 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200"
          }`}
        >
          <span>
            {feedback.kind === "ok" ? "✅ " : "⚠️ "}
            {feedback.text}
          </span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="rounded-lg px-2 py-0.5 text-xs opacity-70 hover:opacity-100"
          >
            ✕
          </button>
        </div>
      )}

      {/* 4 Tabs Navigation */}
      <div className="flex flex-wrap gap-2 rounded-2xl border border-slate-200 bg-white/90 p-2 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80">
        {tabs.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-extrabold transition ${
                active
                  ? "bg-indigo-600 text-white shadow-md"
                  : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              <span>{tab.icon}</span>
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* ============================================================
          TAB 1: STAFF & FACULTY CONTRACTS
         ============================================================ */}
      {activeTab === "contracts" && (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          {caps?.can_manage_contracts && (
            <form
              onSubmit={handleSaveContract}
              className="space-y-4 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80 xl:col-span-5"
            >
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                  {editingContractId
                    ? isAr
                      ? "✏️ تعديل العقد الوظيفي"
                      : "✏️ Edit Staff Contract"
                    : isAr
                      ? "➕ إضافة عقد كادر / عضو هيئة تدريس"
                      : "➕ New Staff / Faculty Contract"}
                </h3>
                {editingContractId && (
                  <button
                    type="button"
                    onClick={() => {
                      setEditingContractId(null);
                      contractDraft.clearDraft(INITIAL_CONTRACT_FORM);
                    }}
                    className="rounded-lg border border-slate-300 px-2.5 py-1 text-[11px] font-bold text-slate-600 dark:border-slate-600 dark:text-slate-300"
                  >
                    {isAr ? "إلغاء التعديل" : "Cancel Edit"}
                  </button>
                )}
              </div>

              {!editingContractId && (
                <DraftStatusBar
                  isAr={isAr}
                  hasRestoredDraft={contractDraft.hasRestoredDraft}
                  isDirty={contractDraft.isDirty}
                  lastSavedAt={contractDraft.lastSavedAt}
                  onReset={() => contractDraft.clearDraft(INITIAL_CONTRACT_FORM)}
                />
              )}

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "رقم العقد *" : "Contract Number *"}
                  </label>
                  <input
                    required
                    disabled={Boolean(editingContractId)}
                    value={contractDraft.values.contract_number}
                    onChange={(e) => contractDraft.patchValues({ contract_number: e.target.value })}
                    placeholder="CNT-FAC-2026-01"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "الموظف / عضو التدريس *" : "Staff / Faculty User *"}
                  </label>
                  <select
                    required
                    disabled={Boolean(editingContractId)}
                    value={contractDraft.values.user_id}
                    onChange={(e) => contractDraft.patchValues({ user_id: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "-- اختر مستخدماً --" : "-- Select User --"}</option>
                    {(overview?.users || []).map((u) => (
                      <option key={u.id} value={u.id}>
                        {isAr ? u.full_name_ar : u.full_name_en} ({u.username})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "نوع التعاقد *" : "Contract Type *"}
                  </label>
                  <select
                    value={contractDraft.values.contract_type}
                    onChange={(e) =>
                      contractDraft.patchValues({
                        contract_type: e.target.value as ContractDraftForm["contract_type"],
                      })
                    }
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="FULL_TIME_SALARIED">
                      {isAr ? "دوام كامل (راتب أساسي + ساعات نصاب إضافي)" : "Full-Time Salaried + Overload"}
                    </option>
                    <option value="VISITING_HOURLY">
                      {isAr ? "متعاقد بالساعة / محاضر زائر" : "Visiting / Adjunct Hourly"}
                    </option>
                    <option value="PART_TIME">
                      {isAr ? "دوام جزئي" : "Part-Time"}
                    </option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "فئة الوظيفة" : "Employment Category"}
                  </label>
                  <select
                    value={contractDraft.values.employment_category}
                    onChange={(e) => contractDraft.patchValues({ employment_category: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="FACULTY">{isAr ? "هيئة تدريس جامعية (FACULTY)" : "Faculty"}</option>
                    <option value="TEACHER">{isAr ? "معلم (TEACHER)" : "Teacher"}</option>
                    <option value="TRAINER">{isAr ? "مدرب معتمد (TRAINER)" : "Trainer"}</option>
                    <option value="CAREGIVER">{isAr ? "مربية / مشرفة طفولة (CAREGIVER)" : "Caregiver"}</option>
                    <option value="ADMINISTRATIVE">{isAr ? "إداري (ADMINISTRATIVE)" : "Administrative"}</option>
                    <option value="SECURITY_OPERATIONS">{isAr ? "أمن وعمليات (SECURITY_OPERATIONS)" : "Security & Ops"}</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "اللقب العلمي / الدرجة" : "Academic Rank / Title"}
                  </label>
                  <input
                    list="p14-rank-suggestions"
                    value={contractDraft.values.academic_rank}
                    onChange={(e) => contractDraft.patchValues({ academic_rank: e.target.value })}
                    placeholder={isAr ? "ASST_PROFESSOR / SENIOR_TEACHER" : "ASST_PROFESSOR / SENIOR_TEACHER"}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                  <datalist id="p14-rank-suggestions">
                    {(sector?.suggested_ranks || []).map((rk) => (
                      <option key={rk.code} value={rk.code}>
                        {isAr ? rk.ar : rk.en}
                      </option>
                    ))}
                  </datalist>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "الكلية / القسم / الوحدة" : "Org Unit / Department"}
                  </label>
                  <select
                    value={contractDraft.values.org_unit_id}
                    onChange={(e) => contractDraft.patchValues({ org_unit_id: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "-- عام / بدون وحدة محددة --" : "-- General / Unassigned --"}</option>
                    {(overview?.org_units || []).map((ou) => (
                      <option key={ou.id} value={ou.id}>
                        {ou.code} — {isAr ? ou.name_ar : ou.name_en}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "الراتب الأساسي الشهري" : "Base Monthly Salary"}
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={contractDraft.values.base_monthly_salary}
                    onChange={(e) => contractDraft.patchValues({ base_monthly_salary: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "العملة" : "Currency"}
                  </label>
                  <select
                    value={contractDraft.values.currency_code}
                    onChange={(e) => contractDraft.patchValues({ currency_code: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="YER">YER</option>
                    <option value="USD">USD</option>
                    <option value="SAR">SAR</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "بدل السكن" : "Housing Allowance"}
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={contractDraft.values.housing_allowance}
                    onChange={(e) => contractDraft.patchValues({ housing_allowance: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "بدل المواصلات" : "Transport Allowance"}
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={contractDraft.values.transport_allowance}
                    onChange={(e) => contractDraft.patchValues({ transport_allowance: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "النصاب الأسبوعي (ساعات)" : "Weekly Quorum Hours"}
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.25"
                    value={contractDraft.values.weekly_quorum_hours}
                    onChange={(e) => contractDraft.patchValues({ weekly_quorum_hours: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "أجر الساعة الإضافية (للدائم)" : "Overload Hourly Rate"}
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={contractDraft.values.overload_hourly_rate}
                    onChange={(e) => contractDraft.patchValues({ overload_hourly_rate: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "أجر الساعة (للمتعاقد الزائر)" : "Visiting Hourly Rate"}
                  </label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={contractDraft.values.hourly_rate}
                    onChange={(e) => contractDraft.patchValues({ hourly_rate: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "الضريبة %" : "Tax %"}
                    </label>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="0.1"
                      value={contractDraft.values.tax_deduction_pct}
                      onChange={(e) => contractDraft.patchValues({ tax_deduction_pct: e.target.value })}
                      className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "تأمينات %" : "Social %"}
                    </label>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="0.1"
                      value={contractDraft.values.social_insurance_pct}
                      onChange={(e) => contractDraft.patchValues({ social_insurance_pct: e.target.value })}
                      className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "تاريخ بداية العقد" : "Start Date"}
                  </label>
                  <input
                    type="date"
                    value={contractDraft.values.start_date}
                    onChange={(e) => contractDraft.patchValues({ start_date: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "الحساب البنكي / IBAN" : "Bank Account / IBAN"}
                  </label>
                  <input
                    value={contractDraft.values.bank_account_iban}
                    onChange={(e) => contractDraft.patchValues({ bank_account_iban: e.target.value })}
                    placeholder="YE00-XXXX-XXXX"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={busyAction === "save_contract"}
                className="w-full rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-extrabold text-white shadow-md transition hover:bg-indigo-700 disabled:opacity-50"
              >
                {busyAction === "save_contract"
                  ? isAr
                    ? "جاري الحفظ..."
                    : "Saving..."
                  : editingContractId
                    ? isAr
                      ? "💾 حفظ تعديلات العقد"
                      : "💾 Update Contract"
                    : isAr
                      ? "✅ اعتماد وإنشاء العقد"
                      : "✅ Create Staff Contract"}
              </button>
            </form>
          )}

          {/* Contracts Table */}
          <div
            className={`rounded-3xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80 ${
              caps?.can_manage_contracts ? "xl:col-span-7" : "xl:col-span-12"
            }`}
          >
            <h3 className="mb-4 text-sm font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? `📋 سجل العقود (${contracts.length})`
                : `📋 Registered Contracts (${contracts.length})`}
            </h3>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-300">
                    <th className="p-2.5 text-start">{isAr ? "العقد / الكادر" : "Contract / Staff"}</th>
                    <th className="p-2.5 text-start">{isAr ? "النوع والرتبة" : "Type & Rank"}</th>
                    <th className="p-2.5 text-end">{isAr ? "الأساسي + البدلات" : "Base + Allowances"}</th>
                    <th className="p-2.5 text-end">{isAr ? "النصاب / السعر" : "Quorum / Rate"}</th>
                    <th className="p-2.5 text-center">{isAr ? "الحالة" : "Status"}</th>
                    {caps?.can_manage_contracts && (
                      <th className="p-2.5 text-center">{isAr ? "إجراءات" : "Actions"}</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {contracts.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="p-8 text-center text-slate-400">
                        {isAr ? "لا توجد عقود مسجلة بعد." : "No contracts registered yet."}
                      </td>
                    </tr>
                  ) : (
                    contracts.map((c) => (
                      <tr key={c.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                        <td className="p-2.5">
                          <div className="font-mono text-[11px] font-bold text-indigo-700 dark:text-indigo-300">
                            {c.contract_number}
                          </div>
                          <div className="font-bold text-slate-900 dark:text-white">
                            {isAr ? c.full_name_ar : c.full_name_en}
                          </div>
                          {(c.org_unit_name_ar || c.org_unit_name_en) && (
                            <div className="text-[10px] text-slate-500">
                              {isAr ? c.org_unit_name_ar : c.org_unit_name_en}
                            </div>
                          )}
                        </td>
                        <td className="p-2.5">
                          <span
                            className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              c.contract_type === "FULL_TIME_SALARIED"
                                ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200"
                                : "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                            }`}
                          >
                            {c.contract_type === "FULL_TIME_SALARIED"
                              ? isAr
                                ? "دائم + نصاب"
                                : "Full-Time"
                              : c.contract_type === "VISITING_HOURLY"
                                ? isAr
                                  ? "زائر بالساعة"
                                  : "Visiting Hourly"
                                : isAr
                                  ? "جزئي"
                                  : "Part-Time"}
                          </span>
                          <div className="mt-0.5 text-[10px] text-slate-500">
                            {c.employment_category} {c.academic_rank ? `· ${c.academic_rank}` : ""}
                          </div>
                        </td>
                        <td className="p-2.5 text-end font-mono">
                          <div className="font-bold">{fmtMoney(c.base_monthly_salary, c.currency_code)}</div>
                          <div className="text-[10px] text-slate-500">
                            +{fmtMoney(c.housing_allowance + c.transport_allowance)}
                          </div>
                        </td>
                        <td className="p-2.5 text-end font-mono text-[11px]">
                          {c.contract_type === "FULL_TIME_SALARIED" ? (
                            <>
                              <div>{c.weekly_quorum_hours}h/wk</div>
                              <div className="text-[10px] text-teal-600 dark:text-teal-300">
                                +{fmtMoney(c.overload_hourly_rate)}/h
                              </div>
                            </>
                          ) : (
                            <div className="font-bold text-amber-700 dark:text-amber-300">
                              {fmtMoney(c.hourly_rate, c.currency_code)}/h
                            </div>
                          )}
                        </td>
                        <td className="p-2.5 text-center">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                              c.status === "ACTIVE"
                                ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                                : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
                            }`}
                          >
                            {c.status}
                          </span>
                        </td>
                        {caps?.can_manage_contracts && (
                          <td className="p-2.5 text-center">
                            <div className="flex items-center justify-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => handleEditContract(c)}
                                className="rounded-lg border border-indigo-200 px-2 py-1 text-[10px] font-bold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/30 dark:text-indigo-300"
                              >
                                {isAr ? "تعديل" : "Edit"}
                              </button>
                              <button
                                type="button"
                                disabled={busyAction === `status_${c.id}`}
                                onClick={() => void handleToggleContractStatus(c)}
                                className="rounded-lg border border-slate-200 px-2 py-1 text-[10px] font-bold text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300"
                              >
                                {c.status === "ACTIVE" ? (isAr ? "تعليق" : "Suspend") : isAr ? "تفعيل" : "Activate"}
                              </button>
                            </div>
                          </td>
                        )}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ============================================================
          TAB 2: LIVE TEACHING WORKLOAD & QUORUM ANALYZER
         ============================================================ */}
      {activeTab === "workload" && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-teal-200 bg-teal-50/70 p-4 dark:border-teal-500/30 dark:bg-teal-950/30">
            <div className="flex flex-wrap items-center gap-3">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-teal-600 px-3 py-1 text-[11px] font-extrabold text-white">
                <span>🔄</span>
                <span>
                  {isAr
                    ? "مزامنة حية مع جداول المرحلة P11 (timetable_schedule_slots)"
                    : "Live Synced with Phase-P11 Timetables"}
                </span>
              </span>
              {workloadSummary && (
                <span className="text-xs font-bold text-teal-900 dark:text-teal-200">
                  {isAr
                    ? `الساعات الأسبوعية المجدولة: ${workloadSummary.total_scheduled_weekly_hours.toFixed(2)}h · متجاوزو النصاب: ${workloadSummary.overloaded_instructors} · ساعات شهرية مستحقة: ${workloadSummary.total_payable_monthly_hours.toFixed(2)}h`
                    : `Scheduled Weekly: ${workloadSummary.total_scheduled_weekly_hours.toFixed(2)}h · Overloaded: ${workloadSummary.overloaded_instructors} · Monthly Payable Hrs: ${workloadSummary.total_payable_monthly_hours.toFixed(2)}h`}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <label className="text-xs font-bold text-slate-700 dark:text-slate-300">
                {isAr ? "الشهر:" : "Month:"}
              </label>
              <input
                type="month"
                value={periodMonth}
                onChange={(e) => setPeriodMonth(e.target.value)}
                className="rounded-xl border border-teal-300 bg-white px-3 py-1.5 text-xs font-bold dark:border-teal-500/40 dark:bg-slate-900"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
            {/* Workload Analyzer Table */}
            <div
              className={`rounded-3xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80 ${
                caps?.can_manage_payroll ? "xl:col-span-8" : "xl:col-span-12"
              }`}
            >
              <h3 className="mb-4 text-sm font-extrabold text-slate-900 dark:text-white">
                {isAr
                  ? `⏱️ تحليل الأنصبة والساعات المستحقة لشهر ${periodMonth}`
                  : `⏱️ Live Quorum & Payable Hours Analysis (${periodMonth})`}
              </h3>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-300">
                      <th className="p-2.5 text-start">{isAr ? "المحاضر / المعلم" : "Instructor"}</th>
                      <th className="p-2.5 text-center">{isAr ? "المجدول / النصاب" : "Scheduled / Quorum"}</th>
                      <th className="p-2.5 text-center">{isAr ? "نسبة الإشغال" : "Utilization"}</th>
                      <th className="p-2.5 text-end">{isAr ? "الساعات المستحقة شهرياً" : "Payable Hrs / Mo"}</th>
                      <th className="p-2.5 text-end">{isAr ? "أجر الساعات المتوقع" : "Est. Workload Pay"}</th>
                      <th className="p-2.5 text-end">{isAr ? "صافي متوقع" : "Est. Net"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {workloadItems.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="p-8 text-center text-slate-400">
                          {isAr ? "لا توجد عقود نشطة لعرض أنصبتها." : "No active contracts to analyze."}
                        </td>
                      </tr>
                    ) : (
                      workloadItems.map((w) => (
                        <tr
                          key={w.contract_id}
                          onClick={() => {
                            setAdjContractId(w.contract_id);
                            setAdjDeliveredHours(
                              w.delivered_teaching_hours_override !== null
                                ? String(w.delivered_teaching_hours_override)
                                : "",
                            );
                            setAdjAbsenceDays(String(w.adjustment?.absence_days ?? w.biometric_absent_days ?? 0));
                            setAdjAdvanceDed(String(w.adjustment?.advance_deduction ?? 0));
                            setAdjBonusAmt(String(w.adjustment?.bonus_amount ?? 0));
                            setAdjNotes(w.adjustment?.notes ?? "");
                          }}
                          className={`cursor-pointer transition hover:bg-indigo-50/50 dark:hover:bg-indigo-950/30 ${
                            adjContractId === w.contract_id ? "bg-indigo-50/70 dark:bg-indigo-950/40" : ""
                          }`}
                        >
                          <td className="p-2.5">
                            <div className="font-bold text-slate-900 dark:text-white">
                              {isAr ? w.full_name_ar : w.full_name_en}
                            </div>
                            <div className="text-[10px] text-slate-500">
                              {w.contract_number} · {w.contract_type}
                              {w.course_codes.length > 0 ? ` · [${w.course_codes.join(", ")}]` : ""}
                            </div>
                          </td>
                          <td className="p-2.5 text-center font-mono">
                            <span className="font-bold">{w.scheduled_weekly_hours.toFixed(2)}h</span>
                            <span className="text-slate-400"> / {w.weekly_quorum_hours.toFixed(2)}h</span>
                            <div className="text-[10px] text-slate-500">
                              {w.active_slots_count} {isAr ? "حصة/محاضرة" : "slots"}
                            </div>
                          </td>
                          <td className="p-2.5 text-center">
                            <div className="mx-auto w-24">
                              <div className="h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                                <div
                                  className={`h-full rounded-full ${
                                    w.is_overloaded
                                      ? "bg-amber-500"
                                      : w.quorum_utilization_pct >= 80
                                        ? "bg-emerald-500"
                                        : "bg-indigo-500"
                                  }`}
                                  style={{ width: `${Math.min(100, Math.max(4, w.quorum_utilization_pct))}%` }}
                                />
                              </div>
                              <div className="mt-1 flex items-center justify-center gap-1 text-[10px] font-bold">
                                <span>{w.quorum_utilization_pct.toFixed(0)}%</span>
                                {w.is_overloaded && (
                                  <span className="rounded bg-amber-100 px-1 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200">
                                    {isAr ? "نصاب زائد" : "Overload"}
                                  </span>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="p-2.5 text-end font-mono font-bold text-teal-700 dark:text-teal-300">
                            {w.payable_overload_or_hourly_hours.toFixed(2)}h
                            {w.delivered_teaching_hours_override !== null && (
                              <div className="text-[10px] font-normal text-indigo-500">
                                {isAr ? "(تعديل يدوي)" : "(override)"}
                              </div>
                            )}
                          </td>
                          <td className="p-2.5 text-end font-mono font-bold text-emerald-700 dark:text-emerald-300">
                            {fmtMoney(w.estimated_workload_pay, w.currency_code)}
                          </td>
                          <td className="p-2.5 text-end font-mono font-extrabold">
                            {fmtMoney(w.estimated_net_pay, w.currency_code)}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Monthly Attendance / Advance / Bonus Adjustment Form */}
            {caps?.can_manage_payroll && (
              <form
                onSubmit={handleSaveAdjustment}
                className="space-y-3.5 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80 xl:col-span-4"
              >
                <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                  {isAr ? `📝 تسويات شهر ${periodMonth}` : `📝 Monthly Adjustments (${periodMonth})`}
                </h3>
                <p className="text-[11px] text-slate-500">
                  {isAr
                    ? "اختر عقداً من الجدول أو القائمة لتسجيل ساعات فعلية أو أيام غياب أو سلف أو مكافآت."
                    : "Select a contract to log delivered teaching hours override, absence days, advances, or bonuses."}
                </p>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "العقد *" : "Contract *"}
                  </label>
                  <select
                    required
                    value={adjContractId}
                    onChange={(e) => setAdjContractId(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "-- اختر عقداً --" : "-- Select Contract --"}</option>
                    {workloadItems.map((w) => (
                      <option key={w.contract_id} value={w.contract_id}>
                        {w.contract_number} — {isAr ? w.full_name_ar : w.full_name_en}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "ساعات منفذة (اختياري)" : "Delivered Hrs (opt.)"}
                    </label>
                    <input
                      type="number"
                      min="0"
                      step="0.25"
                      value={adjDeliveredHours}
                      onChange={(e) => setAdjDeliveredHours(e.target.value)}
                      placeholder={isAr ? "تلقائي من P11" : "Auto from P11"}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "أيام الغياب" : "Absence Days"}
                    </label>
                    <input
                      type="number"
                      min="0"
                      step="0.5"
                      value={adjAbsenceDays}
                      onChange={(e) => setAdjAbsenceDays(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "خصم سلفة" : "Advance Deduction"}
                    </label>
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      value={adjAdvanceDed}
                      onChange={(e) => setAdjAdvanceDed(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "مكافأة / حافز" : "Bonus Amount"}
                    </label>
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      value={adjBonusAmt}
                      onChange={(e) => setAdjBonusAmt(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "ملاحظات" : "Notes"}
                  </label>
                  <textarea
                    rows={2}
                    value={adjNotes}
                    onChange={(e) => setAdjNotes(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>

                <button
                  type="submit"
                  disabled={busyAction === "save_adj" || !adjContractId}
                  className="w-full rounded-xl bg-teal-600 px-4 py-2.5 text-xs font-extrabold text-white shadow-md transition hover:bg-teal-700 disabled:opacity-50"
                >
                  {busyAction === "save_adj"
                    ? isAr
                      ? "جاري الحفظ..."
                      : "Saving..."
                    : isAr
                      ? "💾 حفظ التسوية الشهرية"
                      : "💾 Save Monthly Adjustment"}
                </button>
              </form>
            )}
          </div>
        </div>
      )}

      {/* ============================================================
          TAB 3: MONTHLY PAYROLL RUNS & PAYSLIPS
         ============================================================ */}
      {activeTab === "payroll" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
            {/* Create Run Card */}
            {caps?.can_manage_payroll && (
              <form
                onSubmit={handleCreateRun}
                className="space-y-3 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80 xl:col-span-4"
              >
                <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                  {isAr ? "➕ فتح مسير رواتب شهري جديد" : "➕ Open New Monthly Payroll Run"}
                </h3>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "الشهر *" : "Period Month *"}
                    </label>
                    <input
                      type="month"
                      required
                      value={newRunMonth}
                      onChange={(e) => setNewRunMonth(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "العملة *" : "Currency *"}
                    </label>
                    <select
                      value={newRunCurrency}
                      onChange={(e) => setNewRunCurrency(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-950"
                    >
                      <option value="YER">YER</option>
                      <option value="USD">USD</option>
                      <option value="SAR">SAR</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "عنوان المسير بالعربية (اختياري)" : "Arabic Title (optional)"}
                  </label>
                  <input
                    value={newRunTitleAr}
                    onChange={(e) => setNewRunTitleAr(e.target.value)}
                    placeholder={`مسير رواتب شهر ${newRunMonth}`}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "عنوان المسير بالإنجليزية (اختياري)" : "English Title (optional)"}
                  </label>
                  <input
                    value={newRunTitleEn}
                    onChange={(e) => setNewRunTitleEn(e.target.value)}
                    placeholder={`Monthly Payroll Run ${newRunMonth}`}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busyAction === "create_run"}
                  className="w-full rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-extrabold text-white shadow-md transition hover:bg-indigo-700 disabled:opacity-50"
                >
                  {busyAction === "create_run"
                    ? isAr
                      ? "جاري الإنشاء..."
                      : "Creating..."
                    : isAr
                      ? "➕ إنشاء مسير الرواتب"
                      : "➕ Create Payroll Run"}
                </button>
              </form>
            )}

            {/* Payroll Runs List */}
            <div
              className={`rounded-3xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80 ${
                caps?.can_manage_payroll ? "xl:col-span-8" : "xl:col-span-12"
              }`}
            >
              <h3 className="mb-4 text-sm font-extrabold text-slate-900 dark:text-white">
                {isAr ? `💰 مسيرات الرواتب (${runs.length})` : `💰 Payroll Runs (${runs.length})`}
              </h3>
              <div className="space-y-2.5">
                {runs.length === 0 ? (
                  <div className="rounded-2xl border border-dashed border-slate-300 p-8 text-center text-xs text-slate-400">
                    {isAr ? "لا توجد مسيرات رواتب بعد. افتح مسيراً شهرياً للبدء." : "No payroll runs yet. Open a monthly run to begin."}
                  </div>
                ) : (
                  runs.map((run) => {
                    const isSelected = run.id === selectedRunId;
                    return (
                      <div
                        key={run.id}
                        onClick={() => setSelectedRunId(run.id)}
                        className={`flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-3.5 transition cursor-pointer ${
                          isSelected
                            ? "border-indigo-500 bg-indigo-50/70 dark:border-indigo-400 dark:bg-indigo-950/40"
                            : "border-slate-200 hover:bg-slate-50 dark:border-slate-700/70 dark:hover:bg-slate-800/40"
                        }`}
                      >
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-xs font-extrabold text-indigo-700 dark:text-indigo-300">
                              {run.run_code}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                                run.status === "POSTED_TO_GL"
                                  ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                                  : run.status === "CALCULATED"
                                    ? "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                                    : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
                              }`}
                            >
                              {run.status}
                            </span>
                            {run.gl_journal_ref && (
                              <span className="font-mono text-[10px] font-bold text-teal-700 dark:text-teal-300">
                                GL: {run.gl_journal_ref}
                              </span>
                            )}
                          </div>
                          <div className="mt-1 text-xs font-bold text-slate-900 dark:text-white">
                            {isAr ? run.title_ar : run.title_en}
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-500">
                            {isAr
                              ? `الإجمالي: ${fmtMoney(run.total_gross, run.currency_code)} · الاستقطاعات: ${fmtMoney(run.total_deductions)} · الصافي: ${fmtMoney(run.total_net, run.currency_code)}`
                              : `Gross: ${fmtMoney(run.total_gross, run.currency_code)} · Deductions: ${fmtMoney(run.total_deductions)} · Net: ${fmtMoney(run.total_net, run.currency_code)}`}
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-2" onClick={(e) => e.stopPropagation()}>
                          {caps?.can_manage_payroll && run.status !== "POSTED_TO_GL" && (
                            <button
                              type="button"
                              disabled={busyAction === `calc_${run.id}`}
                              onClick={() => void handleCalculateRun(run.id)}
                              className="rounded-xl bg-amber-500 px-3 py-2 text-xs font-extrabold text-slate-950 shadow-sm transition hover:bg-amber-400 disabled:opacity-50"
                            >
                              {busyAction === `calc_${run.id}`
                                ? isAr
                                  ? "جاري الاحتساب..."
                                  : "Calculating..."
                                : isAr
                                  ? "⚡ احتساب المسير الآلي"
                                  : "⚡ Auto-Calculate Run"}
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={busyAction === `pdf_run_${run.id}`}
                            onClick={() => void handleDownloadMasterPdf(run)}
                            className="rounded-xl border border-indigo-300 bg-white px-3 py-2 text-xs font-bold text-indigo-700 transition hover:bg-indigo-50 dark:border-indigo-500/40 dark:bg-slate-900 dark:text-indigo-200"
                          >
                            {isAr ? "📄 كشف المسير PDF" : "📄 Master Sheet PDF"}
                          </button>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </div>

          {/* Selected Run Payslips Table */}
          {selectedRunDetail && (
            <div className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                  {isAr
                    ? `🧾 قسائم الرواتب الفردية — ${selectedRunDetail.run.run_code} (${selectedRunDetail.payslips.length})`
                    : `🧾 Individual Payslips — ${selectedRunDetail.run.run_code} (${selectedRunDetail.payslips.length})`}
                </h3>
                <button
                  type="button"
                  onClick={() => setActiveTab("gl_posting")}
                  className="rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-extrabold text-white shadow-sm hover:bg-emerald-700"
                >
                  {isAr ? "📒 معاينة وترحيل قيد الأستاذ العام ←" : "📒 Preview & Post GL Voucher →"}
                </button>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-300">
                      <th className="p-2.5 text-start">{isAr ? "الموظف / القسيمة" : "Staff / Serial"}</th>
                      <th className="p-2.5 text-center">{isAr ? "ساعات أسبوعية / مستحقة" : "Wk / Payable Hrs"}</th>
                      <th className="p-2.5 text-end">{isAr ? "الأساسي" : "Base"}</th>
                      <th className="p-2.5 text-end">{isAr ? "البدلات" : "Allowances"}</th>
                      <th className="p-2.5 text-end">{isAr ? "أجر الساعات" : "Workload Pay"}</th>
                      <th className="p-2.5 text-end">{isAr ? "الإجمالي" : "Gross"}</th>
                      <th className="p-2.5 text-end">{isAr ? "الاستقطاعات" : "Deductions"}</th>
                      <th className="p-2.5 text-end">{isAr ? "الصافي" : "Net Pay"}</th>
                      <th className="p-2.5 text-center">{isAr ? "القسيمة" : "PDF"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {selectedRunDetail.payslips.length === 0 ? (
                      <tr>
                        <td colSpan={9} className="p-8 text-center text-slate-400">
                          {isAr
                            ? "اضغط «⚡ احتساب المسير الآلي» لتوليد القسائم."
                            : "Click Auto-Calculate Run to generate payslips."}
                        </td>
                      </tr>
                    ) : (
                      selectedRunDetail.payslips.map((p) => (
                        <tr key={p.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="p-2.5">
                            <div className="font-bold text-slate-900 dark:text-white">
                              {isAr ? p.full_name_ar : p.full_name_en}
                            </div>
                            <div className="font-mono text-[10px] text-slate-500">
                              {p.payslip_serial} · {p.contract_type}
                            </div>
                          </td>
                          <td className="p-2.5 text-center font-mono">
                            {p.scheduled_weekly_hours.toFixed(2)}h /{" "}
                            <span className="font-bold text-teal-700 dark:text-teal-300">
                              {p.payable_overload_or_hourly_hours.toFixed(2)}h
                            </span>
                          </td>
                          <td className="p-2.5 text-end font-mono">{fmtMoney(p.base_pay)}</td>
                          <td className="p-2.5 text-end font-mono">{fmtMoney(p.allowances_pay)}</td>
                          <td className="p-2.5 text-end font-mono font-bold text-emerald-700 dark:text-emerald-300">
                            +{fmtMoney(p.workload_hourly_pay + p.bonus_pay)}
                          </td>
                          <td className="p-2.5 text-end font-mono font-bold">{fmtMoney(p.gross_pay)}</td>
                          <td className="p-2.5 text-end font-mono text-rose-600 dark:text-rose-400">
                            -{fmtMoney(p.total_deductions)}
                          </td>
                          <td className="p-2.5 text-end font-mono font-extrabold text-indigo-700 dark:text-indigo-300">
                            {fmtMoney(p.net_pay, selectedRunDetail.run.currency_code)}
                          </td>
                          <td className="p-2.5 text-center">
                            <button
                              type="button"
                              disabled={busyAction === `pdf_slip_${p.id}`}
                              onClick={() => void handleDownloadPayslipPdf(p)}
                              className="rounded-lg border border-indigo-200 px-2.5 py-1 text-[10px] font-bold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/30 dark:text-indigo-200"
                            >
                              {isAr ? "📄 قسيمة PDF" : "📄 Payslip"}
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ============================================================
          TAB 4: PAYROLL-TO-GL BALANCED VOUCHER PREVIEW & POSTING
         ============================================================ */}
      {activeTab === "gl_posting" && (
        <div className="space-y-5 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-700/70 dark:bg-slate-900/80">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
                {isAr
                  ? "📒 معاينة وترحيل قيد الرواتب المزدوج للأستاذ العام (Double-Entry GL)"
                  : "📒 Payroll-to-GL Balanced Double-Entry Voucher Preview & Posting"}
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">
                {isAr
                  ? "يتحقق النظام ذرياً من توازن القيد (مجموع المدين = مجموع الدائن) قبل الترحيل للأستاذ العام ومنع التكرار."
                  : "Atomically enforces SUM(Debit) == SUM(Credit) to 2 decimal places before writing immutable GL entries and locking against duplicate replay."}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <label className="text-xs font-bold text-slate-600 dark:text-slate-300">
                {isAr ? "مسير الرواتب:" : "Payroll Run:"}
              </label>
              <select
                value={selectedRunId}
                onChange={(e) => setSelectedRunId(e.target.value)}
                className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "-- اختر مسيراً --" : "-- Select Run --"}</option>
                {runs.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.run_code} ({r.status}) — {fmtMoney(r.total_net, r.currency_code)}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {!activeRun || !activeVoucher ? (
            <div className="rounded-2xl border border-dashed border-slate-300 p-10 text-center text-xs text-slate-400">
              {isAr
                ? "اختر مسير رواتب محسوباً لمعاينة سطور القيد المحاسبي المزدوج."
                : "Select a calculated payroll run to preview its balanced double-entry GL lines."}
            </div>
          ) : (
            <div className="space-y-4">
              {/* Balance Verification Strip */}
              <div
                className={`flex flex-wrap items-center justify-between gap-3 rounded-2xl border px-4 py-3 text-xs font-extrabold ${
                  activeVoucher.balanced
                    ? "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
                    : "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200"
                }`}
              >
                <div>
                  {activeVoucher.balanced
                    ? isAr
                      ? "✅ القيد المحاسبي متوازن تماماً: SUM(Debit) == SUM(Credit)"
                      : "✅ Balanced Double-Entry Verified: SUM(Debit) == SUM(Credit)"
                    : isAr
                      ? "⚠️ لم يُحتسب المسير بعد أو القيد فارغ"
                      : "⚠️ Run has no calculated items yet"}
                </div>
                <div className="font-mono">
                  DR: {fmtMoney(activeVoucher.total_debit, activeRun.currency_code)} | CR:{" "}
                  {fmtMoney(activeVoucher.total_credit, activeRun.currency_code)}
                </div>
              </div>

              {/* GL Lines Table */}
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-900 text-white">
                      <th className="p-3 text-start">{isAr ? "رمز الحساب" : "Account Code"}</th>
                      <th className="p-3 text-start">{isAr ? "الحساب المحاسبي" : "GL Account"}</th>
                      <th className="p-3 text-center">{isAr ? "الطرف" : "Side"}</th>
                      <th className="p-3 text-end">{isAr ? "مدين (Debit)" : "Debit (DR)"}</th>
                      <th className="p-3 text-end">{isAr ? "دائن (Credit)" : "Credit (CR)"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {(activeVoucher.lines || []).map((ln, idx) => (
                      <tr key={`${ln.account_code}-${idx}`}>
                        <td className="p-3 font-mono font-extrabold text-indigo-700 dark:text-indigo-300">
                          {ln.account_code}
                        </td>
                        <td className="p-3 font-bold text-slate-900 dark:text-white">
                          {isAr ? ln.account_name_ar : ln.account_name_en}
                        </td>
                        <td className="p-3 text-center">
                          <span
                            className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${
                              ln.side === "DEBIT"
                                ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200"
                                : "bg-teal-100 text-teal-800 dark:bg-teal-500/20 dark:text-teal-200"
                            }`}
                          >
                            {ln.side}
                          </span>
                        </td>
                        <td className="p-3 text-end font-mono font-bold">
                          {ln.debit > 0 ? fmtMoney(ln.debit, activeRun.currency_code) : "—"}
                        </td>
                        <td className="p-3 text-end font-mono font-bold">
                          {ln.credit > 0 ? fmtMoney(ln.credit, activeRun.currency_code) : "—"}
                        </td>
                      </tr>
                    ))}
                    <tr className="bg-slate-100 font-extrabold dark:bg-slate-800">
                      <td colSpan={3} className="p-3">
                        {isAr ? "الإجمالي المتوازن" : "Balanced Voucher Totals"}
                      </td>
                      <td className="p-3 text-end font-mono text-indigo-700 dark:text-indigo-300">
                        {fmtMoney(activeVoucher.total_debit, activeRun.currency_code)}
                      </td>
                      <td className="p-3 text-end font-mono text-teal-700 dark:text-teal-300">
                        {fmtMoney(activeVoucher.total_credit, activeRun.currency_code)}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              {/* Posting Action or Immutable Receipt */}
              {activeRun.status === "POSTED_TO_GL" ? (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-400/50 bg-emerald-50/80 p-4 dark:bg-emerald-950/30">
                  <div className="space-y-1 text-xs">
                    <div className="font-extrabold text-emerald-900 dark:text-emerald-200">
                      {isAr
                        ? "✅ تم ترحيل هذا المسير بنجاح إلى الأستاذ العام ومقفل ضد التكرار"
                        : "✅ Posted to General Ledger & Locked Against Duplicate Replay"}
                    </div>
                    <div className="font-mono text-[11px] text-emerald-800 dark:text-emerald-300">
                      {isAr ? "مرجع القيد:" : "GL Journal Ref:"} <strong>{activeRun.gl_journal_ref}</strong>
                      {activeRun.posted_at ? ` · ${activeRun.posted_at}` : ""}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleDownloadMasterPdf(activeRun)}
                    className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-extrabold text-white hover:bg-indigo-700"
                  >
                    {isAr ? "📄 تحميل المسير وسند القيد PDF" : "📄 Download Payroll & GL Voucher PDF"}
                  </button>
                </div>
              ) : (
                caps?.can_post_gl && (
                  <div className="flex flex-wrap items-end justify-between gap-3 rounded-2xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-800/50">
                    <div className="min-w-[240px] flex-1">
                      <label className="mb-1 block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                        {isAr ? "ملاحظة القيد المحاسبي (اختياري)" : "GL Voucher Narration Note (optional)"}
                      </label>
                      <input
                        value={glNotes}
                        onChange={(e) => setGlNotes(e.target.value)}
                        placeholder={isAr ? "اعتماد رواتب الكادر الأكاديمي والإداري" : "Approved monthly faculty & staff payroll"}
                        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                      />
                    </div>
                    <button
                      type="button"
                      disabled={!activeVoucher.balanced || busyAction === `post_gl_${activeRun.id}`}
                      onClick={() => void handlePostRunToGl(activeRun.id)}
                      className="rounded-xl bg-emerald-600 px-5 py-2.5 text-xs font-extrabold text-white shadow-md transition hover:bg-emerald-700 disabled:opacity-50"
                    >
                      {busyAction === `post_gl_${activeRun.id}`
                        ? isAr
                          ? "جاري الترحيل للأستاذ العام..."
                          : "Posting to GL..."
                        : isAr
                          ? "✅ اعتماد وترحيل القيد للأستاذ العام"
                          : "✅ Approve & Post Balanced GL Journal"}
                    </button>
                  </div>
                )
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
