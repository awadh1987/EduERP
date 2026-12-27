"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { CrudModal, downloadBulkBinary } from "@/components/shared/CrudPrimitives";

export function HrBiometricPayrollWorkbench({
  mode,
  campusId,
}: {
  mode: "staff_matrix" | "biometric_payroll";
  campusId?: string;
}) {
  const { locale, isAr } = useLocale();
  const [yearMonth, setYearMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Staff 30-Day Biometric Matrix state
  const [matrix, setMatrix] = useState<{
    year_month: string;
    days: number[];
    rows: Array<Record<string, unknown>>;
  } | null>(null);
  const [overrideModal, setOverrideModal] = useState<{
    staff_id: string;
    staff_name: string;
    date: string;
  } | null>(null);
  const [overrideForm, setOverrideForm] = useState({
    status: "PRESENT",
    late_minutes: 0,
    overtime_minutes: 0,
    extra_teaching_credit_hours: 0,
    notes: "",
  });

  // Biometric Payroll Summaries state
  const [summaries, setSummaries] = useState<Array<Record<string, unknown>>>([]);
  const [totals, setTotals] = useState({
    total_base_salary: 0,
    total_bonuses: 0,
    total_deductions: 0,
    total_net_payable: 0,
  });
  const [markUnpunchedAbsent, setMarkUnpunchedAbsent] = useState(false);
  const [applyLatenessDed, setApplyLatenessDed] = useState(true);
  const [creditAccount, setCreditAccount] = useState<"2120" | "1102">("2120");
  const [editingSummary, setEditingSummary] = useState<Record<string, unknown> | null>(null);
  const [editSumForm, setEditSumForm] = useState({
    extra_teaching_credit_hours: 0,
    other_deductions: 0,
    absent_days: 0,
    paid_leave_days: 0,
  });

  const loadMatrix = useCallback(async () => {
    const qs = new URLSearchParams({ year_month: yearMonth });
    if (campusId) qs.set("campus_id", campusId);
    const res = await clientApiFetch<{
      year_month: string;
      days: number[];
      rows: Array<Record<string, unknown>>;
    }>(`/api/v1/hr/biometric-payroll/staff-monthly-matrix?${qs.toString()}`, { locale }).catch(() => null);
    setMatrix(res);
  }, [yearMonth, campusId, locale]);

  const loadSummaries = useCallback(async () => {
    const qs = new URLSearchParams({ year_month: yearMonth });
    if (campusId) qs.set("campus_id", campusId);
    const res = await clientApiFetch<{
      summaries?: Array<Record<string, unknown>>;
      total_base_salary?: number;
      total_bonuses?: number;
      total_deductions?: number;
      total_net_payable?: number;
    }>(`/api/v1/hr/biometric-payroll/summaries?${qs.toString()}`, { locale }).catch(() => null);
    setSummaries(Array.isArray(res?.summaries) ? res!.summaries : []);
    setTotals({
      total_base_salary: Number(res?.total_base_salary || 0),
      total_bonuses: Number(res?.total_bonuses || 0),
      total_deductions: Number(res?.total_deductions || 0),
      total_net_payable: Number(res?.total_net_payable || 0),
    });
  }, [yearMonth, campusId, locale]);

  useEffect(() => {
    if (mode === "staff_matrix") void loadMatrix();
    else void loadSummaries();
  }, [mode, loadMatrix, loadSummaries]);

  async function saveDailyOverride() {
    if (!overrideModal) return;
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(
        `/api/v1/hr/biometric-payroll/staff-daily/${overrideModal.staff_id}/${overrideModal.date}`,
        {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            status: overrideForm.status,
            late_minutes: Number(overrideForm.late_minutes),
            overtime_minutes: Number(overrideForm.overtime_minutes),
            extra_teaching_credit_hours: Number(overrideForm.extra_teaching_credit_hours) || undefined,
            notes: overrideForm.notes.trim() || null,
          }),
        },
      );
      setOverrideModal(null);
      setNotice(isAr ? "تم تحديث سجل بصمة الموظف بنجاح." : "Staff daily attendance updated.");
      await loadMatrix();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update daily record.");
    } finally {
      setBusy(false);
    }
  }

  async function calculatePayrollMonth() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ calculated_count: number; total_net_payable: number }>(
        "/api/v1/hr/biometric-payroll/calculate-month",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            year_month: yearMonth,
            campus_id: campusId || null,
            mark_unpunched_weekdays_absent: markUnpunchedAbsent,
            apply_lateness_deduction: applyLatenessDed,
          }),
        },
      );
      setNotice(
        isAr
          ? `تم احتساب الرواتب تلقائياً من البصمة لـ ${res.calculated_count} موظف (إجمالي الصافي: ${res.total_net_payable.toLocaleString()}).`
          : `Calculated biometric salaries for ${res.calculated_count} staff (Net Total: ${res.total_net_payable.toLocaleString()}).`,
      );
      await loadSummaries();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to calculate monthly payroll.");
    } finally {
      setBusy(false);
    }
  }

  async function saveSummaryAdjustment() {
    if (!editingSummary) return;
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/hr/biometric-payroll/summaries/${String(editingSummary.id)}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({
          extra_teaching_credit_hours: Number(editSumForm.extra_teaching_credit_hours),
          other_deductions: Number(editSumForm.other_deductions),
          absent_days: Number(editSumForm.absent_days),
          paid_leave_days: Number(editSumForm.paid_leave_days),
          apply_lateness_deduction: applyLatenessDed,
        }),
      });
      setEditingSummary(null);
      setNotice(isAr ? "تم تحديث بنود راتب الموظف وإعادة الاحتساب." : "Payroll summary adjusted and recalculated.");
      await loadSummaries();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to adjust summary.");
    } finally {
      setBusy(false);
    }
  }

  async function approveAndPostToGl() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{
        posted_count: number;
        total_net_payable: number;
        journal_entry_no?: string;
        already_posted?: boolean;
      }>("/api/v1/hr/biometric-payroll/approve-and-post-gl", {
        method: "POST",
        locale,
        body: JSON.stringify({
          year_month: yearMonth,
          campus_id: campusId || null,
          credit_account_code: creditAccount,
        }),
      });
      setNotice(
        isAr
          ? `تم اعتماد وترحيل مسير رواتب ${yearMonth} إلى دفتر الأستاذ العام (قيد ${res.journal_entry_no || "POSTED"}) لـ ${res.posted_count} موظف.`
          : `Approved & posted ${yearMonth} biometric payroll to GL (${res.journal_entry_no || "POSTED"}) for ${res.posted_count} staff.`,
      );
      await loadSummaries();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "GL posting failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}

      {mode === "staff_matrix" ? (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border bg-white p-4 text-xs shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div>
              <div className="font-extrabold text-slate-900 dark:text-white">
                {isAr ? "البصمة الشهرية للكادر التعليمي والإداري (30 يوماً)" : "Staff 30-Day Biometric Attendance Matrix"}
              </div>
              <div className="text-[11px] text-slate-500">
                {isAr
                  ? "انقر على أي يوم لتعديل الحالة يدوياً (إجازة / غياب / عطلة) أو إضافة ساعات تدريس إضافية."
                  : "Click any day cell to manually override status (ON_LEAVE / ABSENT / HOLIDAY) or log extra teaching hours."}
              </div>
            </div>
            <div className="flex items-center gap-2">
              <input
                type="month"
                value={yearMonth}
                onChange={(e) => setYearMonth(e.target.value)}
                className="rounded-xl border px-3 py-2 font-mono font-bold dark:border-white/10 dark:bg-slate-800"
              />
              <button
                type="button"
                onClick={() => void loadMatrix()}
                className="rounded-xl border px-3 py-2 font-bold hover:bg-slate-50"
              >
                {isAr ? "تحديث" : "Refresh"}
              </button>
            </div>
          </div>

          <div className="overflow-x-auto rounded-2xl border bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start text-[11px]">
              <thead className="border-b bg-slate-50 dark:bg-slate-800">
                <tr>
                  <th className="sticky start-0 bg-slate-50 px-3 py-2.5 dark:bg-slate-800">{isAr ? "الموظف" : "Staff"}</th>
                  <th className="px-2 py-2.5">{isAr ? "البصمة" : "Enroll"}</th>
                  {(matrix?.days || []).map((d) => (
                    <th key={d} className="px-1 py-2.5 text-center font-mono">
                      {String(d).padStart(2, "0")}
                    </th>
                  ))}
                  <th className="px-2 py-2.5 text-center text-emerald-700">{isAr ? "ح" : "P"}</th>
                  <th className="px-2 py-2.5 text-center text-rose-700">{isAr ? "غ" : "A"}</th>
                  <th className="px-2 py-2.5 text-center text-amber-700">{isAr ? "تأخير" : "Late"}</th>
                  <th className="px-2 py-2.5 text-center text-indigo-700">{isAr ? "إضافي" : "OT"}</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-white/5">
                {(matrix?.rows || []).map((r) => {
                  const daysMap = (r.days || {}) as Record<string, Record<string, unknown> | null>;
                  const staffName = String(isAr ? r.full_name_ar : r.full_name_en);
                  return (
                    <tr key={String(r.staff_id)} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="sticky start-0 whitespace-nowrap bg-white px-3 py-2 font-semibold dark:bg-slate-900">
                        <div>{staffName}</div>
                        <div className="font-mono text-[10px] text-slate-400">
                          {String(r.employee_code)} · {String(r.shift_start_time || "08:00").slice(0, 5)}–{String(r.shift_end_time || "14:00").slice(0, 5)}
                        </div>
                      </td>
                      <td className="px-2 py-2 font-mono text-[10px] text-slate-500">
                        {String(r.biometric_enroll_id || "—")}
                      </td>
                      {(matrix?.days || []).map((d) => {
                        const dKey = String(d).padStart(2, "0");
                        const rec = daysMap[dKey];
                        const st = rec ? String(rec.status || "") : "";
                        const short =
                          st === "PRESENT"
                            ? "P"
                            : st === "LATE"
                              ? "L"
                              : st === "ABSENT"
                                ? "A"
                                : st === "ON_LEAVE"
                                  ? "V"
                                  : st === "HOLIDAY"
                                    ? "H"
                                    : st === "WEEKEND"
                                      ? "W"
                                      : "·";
                        const cls =
                          st === "PRESENT"
                            ? "bg-emerald-100 text-emerald-800"
                            : st === "LATE"
                              ? "bg-amber-100 text-amber-800"
                              : st === "ABSENT"
                                ? "bg-rose-100 text-rose-800"
                                : st === "ON_LEAVE"
                                  ? "bg-sky-100 text-sky-800"
                                  : "text-slate-300 hover:bg-slate-100";
                        return (
                          <td key={d} className="px-0.5 py-1 text-center">
                            <button
                              type="button"
                              onClick={() => {
                                setOverrideModal({
                                  staff_id: String(r.staff_id),
                                  staff_name: staffName,
                                  date: `${yearMonth}-${dKey}`,
                                });
                                setOverrideForm({
                                  status: st || "PRESENT",
                                  late_minutes: Number(rec?.late_minutes || 0),
                                  overtime_minutes: Number(rec?.overtime_minutes || 0),
                                  extra_teaching_credit_hours: Number(r.extra_teaching_credit_hours || 0),
                                  notes: String(rec?.notes || ""),
                                });
                              }}
                              className={`min-w-[22px] rounded px-1 py-0.5 font-mono font-bold ${cls}`}
                            >
                              {short}
                            </button>
                          </td>
                        );
                      })}
                      <td className="px-2 py-2 text-center font-mono font-bold text-emerald-700">
                        {Number(r.present_days || 0)}
                      </td>
                      <td className="px-2 py-2 text-center font-mono font-bold text-rose-700">
                        {Number(r.absent_days || 0)}
                      </td>
                      <td className="px-2 py-2 text-center font-mono text-amber-700">
                        {Number(r.total_late_minutes || 0)}m
                      </td>
                      <td className="px-2 py-2 text-center font-mono text-indigo-700">
                        {Number(r.total_overtime_hours || 0)}h
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <>
          {/* Biometric Payroll Controls */}
          <div className="space-y-3 rounded-2xl border bg-white p-4 text-xs shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="font-extrabold text-slate-900 dark:text-white">
                  {isAr
                    ? "مسير الرواتب الشهري المرتبط بالبصمة والساعات الإضافية (مع الترحيل التلقائي إلى GL)"
                    : "Biometric-Driven Monthly Payroll & Double-Entry GL Sync"}
                </div>
                <div className="text-[11px] text-slate-500">
                  {isAr
                    ? "1. احتساب من البصمة -> 2. مراجعة الخصومات والساعات التدريسية -> 3. اعتماد وترحيل GL -> 4. تحميل الكشوف وقسائم QR"
                    : "1. Calculate from Biometrics -> 2. Review Deductions & Teaching Overtime -> 3. Approve & Post GL -> 4. Export XLSX/PDF & QR Payslips"}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="month"
                  value={yearMonth}
                  onChange={(e) => setYearMonth(e.target.value)}
                  className="rounded-xl border px-3 py-2 font-mono font-bold dark:border-white/10 dark:bg-slate-800"
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void calculatePayrollMonth()}
                  className="rounded-xl bg-indigo-600 px-3.5 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {isAr ? "⚡ احتساب الرواتب من البصمة" : "⚡ Calculate from Biometrics"}
                </button>
                <select
                  value={creditAccount}
                  onChange={(e) => setCreditAccount(e.target.value as "2120" | "1102")}
                  className="rounded-xl border px-2.5 py-2 font-mono text-[11px] dark:border-white/10 dark:bg-slate-800"
                >
                  <option value="2120">{isAr ? "CR 2120 رواتب مستحقة" : "CR 2120 Accrued Salaries"}</option>
                  <option value="1102">{isAr ? "CR 1102 البنك مباشرة" : "CR 1102 Bank Direct"}</option>
                </select>
                <button
                  type="button"
                  disabled={busy || summaries.length === 0}
                  onClick={() => void approveAndPostToGl()}
                  className="rounded-xl bg-emerald-600 px-3.5 py-2 font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  {isAr ? "✓ اعتماد وترحيل GL" : "✓ Approve & Post GL"}
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-2.5 dark:border-white/10">
              <div className="flex flex-wrap gap-4">
                <label className="flex items-center gap-1.5 font-medium">
                  <input
                    type="checkbox"
                    checked={applyLatenessDed}
                    onChange={(e) => setApplyLatenessDed(e.target.checked)}
                  />
                  <span>{isAr ? "تطبيق خصم دقائق التأخير" : "Apply Lateness Deduction"}</span>
                </label>
                <label className="flex items-center gap-1.5 font-medium">
                  <input
                    type="checkbox"
                    checked={markUnpunchedAbsent}
                    onChange={(e) => setMarkUnpunchedAbsent(e.target.checked)}
                  />
                  <span>{isAr ? "احتساب أيام الدوام دون بصمة كغياب" : "Mark Unpunched Weekdays Absent"}</span>
                </label>
              </div>
              <div className="flex gap-1.5">
                {(["xlsx", "csv", "pdf"] as const).map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() =>
                      void downloadBulkBinary(
                        `/api/v1/hr/biometric-payroll/export?year_month=${yearMonth}&format=${fmt}&locale=${locale}`,
                        {
                          method: "GET",
                          locale,
                          fallbackFilename: `biometric_payroll_${yearMonth}.${fmt}`,
                        },
                      )
                        .then(({ filename }) => setNotice(isAr ? `تم التصدير: ${filename}` : `Exported: ${filename}`))
                        .catch((err) => setError(err instanceof Error ? err.message : "Export failed"))
                    }
                    className={`rounded-lg px-2.5 py-1.5 font-bold ${
                      fmt === "pdf"
                        ? "bg-rose-600 text-white"
                        : fmt === "xlsx"
                          ? "bg-emerald-600 text-white"
                          : "border bg-white text-slate-700"
                    }`}
                  >
                    {fmt.toUpperCase()}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* KPI Summary Strip */}
          <div className="grid gap-3 sm:grid-cols-4 text-xs">
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "إجمالي الرواتب الأساسية" : "Total Base Salary"}</div>
              <div className="mt-1 font-mono text-lg font-black">{totals.total_base_salary.toLocaleString()}</div>
            </div>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5">
              <div className="text-emerald-800">{isAr ? "علاوات الإضافي والتدريس" : "Overtime & Teaching Bonus"}</div>
              <div className="mt-1 font-mono text-lg font-black text-emerald-700">+{totals.total_bonuses.toLocaleString()}</div>
            </div>
            <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-3.5">
              <div className="text-rose-800">{isAr ? "خصومات الغياب والتأخير" : "Absence & Late Deductions"}</div>
              <div className="mt-1 font-mono text-lg font-black text-rose-700">-{totals.total_deductions.toLocaleString()}</div>
            </div>
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-3.5">
              <div className="text-indigo-900">{isAr ? "صافي الرواتب المستحقة" : "Net Payable Payroll"}</div>
              <div className="mt-1 font-mono text-lg font-black text-indigo-700">{totals.total_net_payable.toLocaleString()}</div>
            </div>
          </div>

          {/* Summaries Table */}
          <div className="overflow-x-auto rounded-2xl border bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start text-xs">
              <thead className="border-b bg-slate-50 dark:bg-slate-800">
                <tr>
                  <th className="px-3 py-2.5">{isAr ? "الموظف / الأكاديمي" : "Employee"}</th>
                  <th className="px-2 py-2.5 text-center">{isAr ? "حضور/غياب" : "P / A"}</th>
                  <th className="px-2 py-2.5 text-center">{isAr ? "تأخير" : "Late"}</th>
                  <th className="px-2 py-2.5 text-center">{isAr ? "إضافي/ساعات" : "OT / Cr"}</th>
                  <th className="px-3 py-2.5 text-end">{isAr ? "الأساسي" : "Base"}</th>
                  <th className="px-3 py-2.5 text-end text-emerald-700">{isAr ? "العلاوة" : "Bonus"}</th>
                  <th className="px-3 py-2.5 text-end text-rose-700">{isAr ? "الخصم" : "Ded."}</th>
                  <th className="px-3 py-2.5 text-end">{isAr ? "الصافي" : "Net"}</th>
                  <th className="px-2 py-2.5 text-center">{isAr ? "الحالة" : "Status"}</th>
                  <th className="px-3 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-white/5">
                {summaries.map((s) => {
                  const totalDed =
                    Number(s.absence_deduction || 0) +
                    Number(s.lateness_deduction || 0) +
                    Number(s.other_deductions || 0);
                  return (
                    <tr key={String(s.id)}>
                      <td className="px-3 py-2.5">
                        <div className="font-bold">{String(isAr ? s.full_name_ar : s.full_name_en)}</div>
                        <div className="font-mono text-[10px] text-slate-500">{String(s.employee_code)}</div>
                      </td>
                      <td className="px-2 py-2.5 text-center font-mono">
                        {Number(s.present_days || 0)} / <span className="text-rose-700">{Number(s.absent_days || 0)}</span>
                      </td>
                      <td className="px-2 py-2.5 text-center font-mono">{Number(s.total_late_minutes || 0)}m</td>
                      <td className="px-2 py-2.5 text-center font-mono">
                        {Number(s.total_overtime_hours || 0)}h / {Number(s.extra_teaching_credit_hours || 0)}cr
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono">{Number(s.base_salary || 0).toLocaleString()}</td>
                      <td className="px-3 py-2.5 text-end font-mono font-bold text-emerald-700">
                        +{Number(s.overtime_and_teaching_bonus || 0).toLocaleString()}
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono font-bold text-rose-700">
                        -{totalDed.toLocaleString()}
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono font-black">
                        {Number(s.net_payable_salary || 0).toLocaleString()}
                      </td>
                      <td className="px-2 py-2.5 text-center">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            String(s.status) === "POSTED_GL"
                              ? "bg-emerald-100 text-emerald-800"
                              : "bg-amber-100 text-amber-800"
                          }`}
                        >
                          {String(s.status)}
                        </span>
                      </td>
                      <td className="flex flex-wrap gap-1.5 px-3 py-2.5">
                        {String(s.status) === "DRAFT" && (
                          <button
                            type="button"
                            onClick={() => {
                              setEditingSummary(s);
                              setEditSumForm({
                                extra_teaching_credit_hours: Number(s.extra_teaching_credit_hours || 0),
                                other_deductions: Number(s.other_deductions || 0),
                                absent_days: Number(s.absent_days || 0),
                                paid_leave_days: Number(s.paid_leave_days || 0),
                              });
                            }}
                            className="rounded border px-2 py-1 text-[11px] font-semibold hover:bg-slate-50"
                          >
                            {isAr ? "تعديل" : "Adjust"}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() =>
                            void downloadBulkBinary(
                              `/api/v1/hr/biometric-payroll/payslip/${String(s.id)}/pdf?locale=${locale}`,
                              {
                                method: "GET",
                                locale,
                                fallbackFilename: `payslip_${String(s.employee_code)}_${yearMonth}.pdf`,
                              },
                            )
                              .then(({ filename }) => setNotice(isAr ? `تم تحميل القسيمة: ${filename}` : `Downloaded: ${filename}`))
                              .catch((err) => setError(err instanceof Error ? err.message : "Payslip PDF failed"))
                          }
                          className="rounded border border-indigo-200 bg-indigo-50 px-2 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-100"
                        >
                          {isAr ? "قسيمة QR PDF" : "QR Payslip PDF"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
                {summaries.length === 0 && (
                  <tr>
                    <td colSpan={10} className="px-4 py-8 text-center text-slate-400">
                      {isAr
                        ? "اضغط «احتساب الرواتب من البصمة» لتوليد مسير الرواتب لهذا الشهر."
                        : "Click 'Calculate from Biometrics' to generate monthly payroll summaries."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {/* Daily Override Modal */}
      <CrudModal
        open={Boolean(overrideModal)}
        isAr={isAr}
        title={
          overrideModal
            ? `${isAr ? "تعديل سجل بصمة" : "Override Daily Attendance"}: ${overrideModal.staff_name} (${overrideModal.date})`
            : ""
        }
        onClose={() => setOverrideModal(null)}
        onSubmit={saveDailyOverride}
        busy={busy}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            value={overrideForm.status}
            onChange={(e) => setOverrideForm({ ...overrideForm, status: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="PRESENT">PRESENT</option>
            <option value="LATE">LATE</option>
            <option value="ABSENT">ABSENT</option>
            <option value="ON_LEAVE">ON_LEAVE</option>
            <option value="HOLIDAY">HOLIDAY</option>
            <option value="WEEKEND">WEEKEND</option>
          </select>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "دقائق التأخير" : "Late Minutes"}</span>
            <input
              type="number"
              min={0}
              value={overrideForm.late_minutes}
              onChange={(e) => setOverrideForm({ ...overrideForm, late_minutes: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "دقائق الإضافي" : "Overtime Minutes"}</span>
            <input
              type="number"
              min={0}
              value={overrideForm.overtime_minutes}
              onChange={(e) => setOverrideForm({ ...overrideForm, overtime_minutes: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="font-semibold text-slate-600">
              {isAr ? "ساعات تدريس معتمدة إضافية (للشهر)" : "Extra Teaching Credit Hours (Month)"}
            </span>
            <input
              type="number"
              min={0}
              step="0.5"
              value={overrideForm.extra_teaching_credit_hours}
              onChange={(e) =>
                setOverrideForm({ ...overrideForm, extra_teaching_credit_hours: Number(e.target.value) })
              }
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
          <input
            value={overrideForm.notes}
            onChange={(e) => setOverrideForm({ ...overrideForm, notes: e.target.value })}
            placeholder={isAr ? "ملاحظات (اختياري)" : "Notes (optional)"}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
        </div>
      </CrudModal>

      {/* Adjust Summary Modal */}
      <CrudModal
        open={Boolean(editingSummary)}
        isAr={isAr}
        title={isAr ? "تعديل الساعات الإضافية والخصومات" : "Adjust Teaching Hours & Deductions"}
        onClose={() => setEditingSummary(null)}
        onSubmit={saveSummaryAdjustment}
        busy={busy}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "ساعات تدريس معتمدة إضافية" : "Extra Credit Hours"}</span>
            <input
              type="number"
              min={0}
              step="0.5"
              value={editSumForm.extra_teaching_credit_hours}
              onChange={(e) =>
                setEditSumForm({ ...editSumForm, extra_teaching_credit_hours: Number(e.target.value) })
              }
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "خصومات أخرى" : "Other Deductions"}</span>
            <input
              type="number"
              min={0}
              step="0.01"
              value={editSumForm.other_deductions}
              onChange={(e) => setEditSumForm({ ...editSumForm, other_deductions: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "أيام الغياب" : "Absent Days"}</span>
            <input
              type="number"
              min={0}
              max={31}
              value={editSumForm.absent_days}
              onChange={(e) => setEditSumForm({ ...editSumForm, absent_days: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "أيام الإجازة المدفوعة" : "Paid Leave Days"}</span>
            <input
              type="number"
              min={0}
              max={31}
              value={editSumForm.paid_leave_days}
              onChange={(e) => setEditSumForm({ ...editSumForm, paid_leave_days: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 font-mono"
            />
          </label>
        </div>
      </CrudModal>
    </div>
  );
}
