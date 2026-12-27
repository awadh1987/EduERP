"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  ConfirmDeleteModal,
} from "@/components/shared/CrudPrimitives";
import type { BudgetEnforcementMode, EquityModuleMode } from "@/lib/institutionTerms";

interface GrantRow {
  id: string;
  campus_id?: string | null;
  grant_code: string;
  title_en: string;
  title_ar: string;
  source_entity_en: string;
  source_entity_ar: string;
  source_type: "MINISTRY" | "DONOR" | "ENDOWMENT" | "NGO" | "MUNICIPALITY";
  fiscal_year: string;
  restricted_fund_flag: boolean;
  currency_code: string;
  allocated_amount: number;
  disbursed_amount: number;
  remaining_balance: number;
  status: string;
  gl_credit_account_code: string;
  journal_entry_id?: string | null;
  notes?: string | null;
}

interface BudgetSummaryLine {
  budget_yer?: number;
  planned_amount?: number;
  actual_yer?: number;
  actual_amount?: number;
}

interface SponsoredInvoiceRow {
  id: string;
  student_id: string;
  funding_source: string;
  net_amount: number;
  paid_amount: number;
}

interface AppropriationsGrantsPanelProps {
  mode: Extract<EquityModuleMode, "GOVERNMENT_APPROPRIATIONS" | "ENDOWMENTS_AND_DONORS">;
  budgetEnforcement?: BudgetEnforcementMode;
  activeCampusId?: string;
  currencyCode?: string;
}

export default function AppropriationsGrantsPanel({
  mode,
  budgetEnforcement,
  activeCampusId,
  currencyCode = "USD",
}: AppropriationsGrantsPanelProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = getInstitutionTerms(brand.institution_type, locale);
  const grantPrefix =
    terms.type === "COLLEGE_UNIVERSITY"
      ? "MOHE"
      : terms.type === "TRAINING_INSTITUTE"
        ? "TVET"
        : "MOE";
  const isPublicMode = mode === "GOVERNMENT_APPROPRIATIONS";

  const [rows, setRows] = useState<GrantRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [fundFilter, setFundFilter] = useState<"" | "RESTRICTED" | "UNRESTRICTED">("");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Budget execution summary (PUBLIC strict encumbrance / NON_PROFIT fund restriction)
  const [budgetStats, setBudgetStats] = useState<{ planned: number; actual: number }>({
    planned: 0,
    actual: 0,
  });

  // Donor-sponsored seats summary (NON_PROFIT)
  const [sponsoredSummary, setSponsoredSummary] = useState<{
    seats: number;
    totalAmount: number;
  }>({ seats: 0, totalAmount: 0 });

  // Create / Edit modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<GrantRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [form, setForm] = useState({
    grant_code: "",
    title_en: "",
    title_ar: "",
    source_entity_en: "",
    source_entity_ar: "",
    source_type: (isPublicMode ? "MINISTRY" : "ENDOWMENT") as GrantRow["source_type"],
    fiscal_year: "2026-2027",
    restricted_fund_flag: !isPublicMode,
    currency_code: currencyCode || "USD",
    allocated_amount: "50000",
    gl_credit_account_code: isPublicMode ? "4115" : "3115",
    notes: "",
  });

  // Post-to-GL disbursement modal
  const [postTarget, setPostTarget] = useState<GrantRow | null>(null);
  const [postForm, setPostForm] = useState({
    disbursement_amount: "",
    debit_account_code: "1102" as "1102" | "1101",
    credit_account_code: (isPublicMode ? "4115" : "3115") as "4115" | "3115" | "4125",
    entry_date: new Date().toISOString().slice(0, 10),
    notes: "",
  });

  const [deleting, setDeleting] = useState<{ id: string; label: string } | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = activeCampusId ? `?campus_id=${encodeURIComponent(activeCampusId)}` : "";
      const [grantRows, budgetRes] = await Promise.all([
        clientApiFetch<GrantRow[]>(`/api/v1/finance/appropriations-grants${qs}`, { locale }),
        clientApiFetch<{ lines?: BudgetSummaryLine[] }>("/api/v1/finance/reports/budget-vs-actual", {
          locale,
        }).catch(() => ({ lines: [] })),
      ]);
      setRows(Array.isArray(grantRows) ? grantRows : []);

      const lines = Array.isArray(budgetRes?.lines) ? budgetRes.lines : [];
      const planned = lines.reduce(
        (acc, l) => acc + Number(l.budget_yer ?? l.planned_amount ?? 0),
        0,
      );
      const actual = lines.reduce(
        (acc, l) => acc + Number(l.actual_yer ?? l.actual_amount ?? 0),
        0,
      );
      setBudgetStats({ planned, actual });

      if (!isPublicMode) {
        const [donorInvs, scholInvs, endInvs] = await Promise.all([
          clientApiFetch<SponsoredInvoiceRow[]>(
            "/api/v1/finance/invoices?funding_source=DONOR_SPONSORED",
            { locale },
          ).catch(() => []),
          clientApiFetch<SponsoredInvoiceRow[]>(
            "/api/v1/finance/invoices?funding_source=SCHOLARSHIP",
            { locale },
          ).catch(() => []),
          clientApiFetch<SponsoredInvoiceRow[]>(
            "/api/v1/finance/invoices?funding_source=ENDOWMENT",
            { locale },
          ).catch(() => []),
        ]);
        const combined = [...donorInvs, ...scholInvs, ...endInvs];
        const uniqueStudents = new Set(combined.map((i) => i.student_id));
        const totalSponsored = combined.reduce((acc, i) => acc + Number(i.net_amount || 0), 0);
        setSponsoredSummary({ seats: uniqueStudents.size, totalAmount: totalSponsored });
      }
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : isAr
            ? "تعذر تحميل بيانات الاعتمادات والمنح."
            : "Failed to load appropriations & grants.",
      );
    } finally {
      setLoading(false);
    }
  }, [activeCampusId, locale, isPublicMode, isAr]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((r) => {
      if (fundFilter === "RESTRICTED" && !r.restricted_fund_flag) return false;
      if (fundFilter === "UNRESTRICTED" && r.restricted_fund_flag) return false;
      if (!q) return true;
      return (
        r.grant_code.toLowerCase().includes(q) ||
        r.title_en.toLowerCase().includes(q) ||
        r.title_ar.toLowerCase().includes(q) ||
        r.source_entity_en.toLowerCase().includes(q) ||
        r.source_entity_ar.toLowerCase().includes(q)
      );
    });
  }, [rows, search, fundFilter]);

  const totals = useMemo(() => {
    const allocated = rows.reduce((s, r) => s + Number(r.allocated_amount || 0), 0);
    const disbursed = rows.reduce((s, r) => s + Number(r.disbursed_amount || 0), 0);
    const remaining = rows.reduce((s, r) => s + Number(r.remaining_balance || 0), 0);
    const restricted = rows
      .filter((r) => r.restricted_fund_flag)
      .reduce((s, r) => s + Number(r.allocated_amount || 0), 0);
    const unrestricted = allocated - restricted;
    return {
      allocated,
      disbursed,
      remaining,
      restricted,
      unrestricted,
      pct: allocated > 0 ? Math.round((disbursed / allocated) * 100) : 0,
    };
  }, [rows]);

  const budgetExecPct =
    budgetStats.planned > 0 ? Math.round((budgetStats.actual / budgetStats.planned) * 100) : 0;

  async function handleSaveGrant() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editing) {
        await clientApiFetch(`/api/v1/finance/appropriations-grants/${editing.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            title_en: form.title_en.trim(),
            title_ar: form.title_ar.trim(),
            source_entity_en: form.source_entity_en.trim(),
            source_entity_ar: form.source_entity_ar.trim(),
            source_type: form.source_type,
            fiscal_year: form.fiscal_year.trim(),
            restricted_fund_flag: form.restricted_fund_flag,
            allocated_amount: Number(form.allocated_amount),
            notes: form.notes.trim() || null,
          }),
        });
        setNotice(isAr ? "تم تحديث بيانات الاعتماد / المنحة بنجاح." : "Allocation record updated.");
      } else {
        await clientApiFetch("/api/v1/finance/appropriations-grants", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: activeCampusId || undefined,
            grant_code: form.grant_code.trim().toUpperCase(),
            title_en: form.title_en.trim(),
            title_ar: form.title_ar.trim(),
            source_entity_en: form.source_entity_en.trim(),
            source_entity_ar: form.source_entity_ar.trim(),
            source_type: form.source_type,
            fiscal_year: form.fiscal_year.trim(),
            restricted_fund_flag: form.restricted_fund_flag,
            currency_code: form.currency_code.toUpperCase(),
            allocated_amount: Number(form.allocated_amount),
            gl_credit_account_code: form.gl_credit_account_code,
            notes: form.notes.trim() || undefined,
          }),
        });
        setNotice(
          isPublicMode
            ? isAr
              ? "تم تسجيل الاعتماد الحكومي في السجل المالي."
              : "Government appropriation created."
            : isAr
              ? "تم تسجيل المنحة / الوقف في سجل الصناديق."
              : "Endowment / donor grant recorded.",
        );
      }
      setModalOpen(false);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save record.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePostGl() {
    if (!postTarget) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{
        grant_code: string;
        disbursed_amount: number;
        remaining_balance: number;
        gl_credit_account_code: string;
        journal_entry?: { entry_number?: string };
      }>(`/api/v1/finance/appropriations-grants/${postTarget.id}/post-gl`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          disbursement_amount: postForm.disbursement_amount
            ? Number(postForm.disbursement_amount)
            : undefined,
          debit_account_code: postForm.debit_account_code,
          credit_account_code: postForm.credit_account_code,
          entry_date: postForm.entry_date || undefined,
          notes: postForm.notes.trim() || undefined,
        }),
      });
      setPostTarget(null);
      setNotice(
        isAr
          ? `تم ترحيل صرف الاعتماد (${res.grant_code}) إلى دفتر الأستاذ العام (DR ${postForm.debit_account_code} / CR ${res.gl_credit_account_code}) — قيد رقم ${res.journal_entry?.entry_number || "GL"}.`
          : `Posted disbursement for ${res.grant_code} (DR ${postForm.debit_account_code} / CR ${res.gl_credit_account_code}) — JE ${res.journal_entry?.entry_number || "POSTED"}.`,
      );
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "GL disbursement posting failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/finance/appropriations-grants/${deleting.id}`, {
        method: "DELETE",
        locale,
      });
      setDeleting(null);
      setNotice(isAr ? "تم حذف السجل بنجاح." : "Record deleted.");
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const effectiveEnforcement =
    budgetEnforcement || (isPublicMode ? "STRICT_ENCUMBRANCE_BLOCK" : "FUND_RESTRICTED");

  return (
    <div className="space-y-5 text-xs">
      {/* Sector Governance & Budget Execution Banner */}
      <div
        className={`rounded-2xl border p-4 ${
          isPublicMode
            ? "border-sky-200 bg-sky-50/70 dark:border-sky-500/30 dark:bg-sky-950/30"
            : "border-emerald-200 bg-emerald-50/70 dark:border-emerald-500/30 dark:bg-emerald-950/30"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${
                  isPublicMode
                    ? "bg-sky-600 text-white"
                    : "bg-emerald-600 text-white"
                }`}
              >
                {isPublicMode
                  ? isAr
                    ? "معايير القطاع العام (IPSAS)"
                    : "IPSAS Public Budget Mode"
                  : isAr
                    ? "محاسبة الصناديق والأوقاف (Non-Profit)"
                    : "Non-Profit Fund Accounting"}
              </span>
              <span className="rounded-full border border-slate-300 bg-white px-2.5 py-0.5 font-mono text-[10px] font-bold text-slate-700 dark:border-white/15 dark:bg-slate-900 dark:text-slate-200">
                {effectiveEnforcement === "STRICT_ENCUMBRANCE_BLOCK"
                  ? isAr
                    ? "رقابة الميزانية: منع صارم للتجاوز (422 Encumbrance Block)"
                    : "Budget Control: Strict Encumbrance Block (422)"
                  : isAr
                    ? "رقابة الصناديق: مقيد حسب الصندوق (Fund-Restricted)"
                    : "Budget Control: Fund-Restricted"}
              </span>
            </div>
            <h2 className="mt-2 text-sm font-extrabold text-slate-900 dark:text-white">
              {isPublicMode
                ? isAr
                  ? "الاعتمادات والمخصصات الحكومية وتنفيذ الموازنة"
                  : "Government Appropriations & Budget Execution Ledger"
                : isAr
                  ? "الأوقاف والمنح وصناديق كفالة الطلاب"
                  : "Endowments, Donor Grants & Sponsored Seats"}
            </h2>
            <p className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-300">
              {isPublicMode
                ? isAr
                  ? "ترحيل المخصصات الوزارية مباشرة إلى دفتر الأستاذ العام (مدين 1102 البنك / دائن 4115 المخصصات الحكومية) مع تتبع الرصيد المتبقي."
                  : "Post ministry appropriations directly to GL (DR 1102 Bank / CR 4115 Government Appropriations) and monitor remaining encumbrance balance."
                : isAr
                  ? "إدارة الصناديق الوقفية المقيدة (دائن 3115) والمنح غير المقيدة وكفالة الرسوم الدراسية (دائن 4125) بربط محاسبي مزدوج."
                  : "Manage Restricted Endowment Funds (CR 3115) vs. Unrestricted Donor Grants & Sponsored Tuition (CR 4125) with balanced GL entries."}
            </p>
          </div>
          <div className="min-w-[190px] rounded-xl border bg-white p-3 text-end dark:border-white/10 dark:bg-slate-900">
            <div className="text-[10px] font-bold text-slate-500">
              {isAr ? "نسبة تنفيذ الموازنة المعتمدة" : "Budget Execution Ratio"}
            </div>
            <div className="mt-0.5 font-mono text-base font-extrabold text-slate-900 dark:text-white">
              {budgetExecPct}%
            </div>
            <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
              <div
                className={`h-full rounded-full ${
                  budgetExecPct > 95 ? "bg-rose-600" : budgetExecPct > 75 ? "bg-amber-500" : "bg-emerald-600"
                }`}
                style={{ width: `${Math.min(100, budgetExecPct)}%` }}
              />
            </div>
            <div className="mt-1 font-mono text-[10px] text-slate-500">
              {budgetStats.actual.toLocaleString()} / {budgetStats.planned.toLocaleString()} {currencyCode}
            </div>
          </div>
        </div>
      </div>

      {/* KPI Summary Cards */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] text-slate-500">
            {isPublicMode
              ? isAr
                ? "إجمالي الاعتمادات المعتمدة"
                : "Total Allocated Appropriations"
              : isAr
                ? "إجمالي المنح والأوقاف"
                : "Total Grants & Endowments"}
          </div>
          <div className="mt-1 font-mono text-lg font-extrabold text-slate-900 dark:text-white">
            {totals.allocated.toLocaleString()} {currencyCode}
          </div>
        </div>

        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] text-slate-500">
            {isAr ? "المصروف / المرحّل للخزينة (GL)" : "Disbursed / Posted to GL"}
          </div>
          <div className="mt-1 font-mono text-lg font-extrabold text-emerald-700 dark:text-emerald-400">
            {totals.disbursed.toLocaleString()} {currencyCode}
          </div>
          <div className="mt-0.5 text-[10px] font-semibold text-slate-500">
            {totals.pct}% {isAr ? "نسبة السحب" : "disbursed"}
          </div>
        </div>

        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] text-slate-500">
            {isAr ? "الرصيد المتبقي القابل للسحب" : "Remaining Available Balance"}
          </div>
          <div className="mt-1 font-mono text-lg font-extrabold text-indigo-700 dark:text-indigo-400">
            {totals.remaining.toLocaleString()} {currencyCode}
          </div>
        </div>

        {isPublicMode ? (
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="text-[11px] text-slate-500">
              {isAr ? "عدد الاعتمادات النشطة" : "Active Appropriation Lines"}
            </div>
            <div className="mt-1 font-mono text-lg font-extrabold text-sky-700 dark:text-sky-400">
              {rows.length}
            </div>
            <div className="mt-0.5 font-mono text-[10px] text-slate-500">DR 1102 / CR 4115</div>
          </div>
        ) : (
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="text-[11px] text-slate-500">
              {isAr ? "ملخص كفالة الطلاب (Donor-Sponsored Seats)" : "Donor-Sponsored Seats Summary"}
            </div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="font-mono text-lg font-extrabold text-teal-700 dark:text-teal-400">
                {sponsoredSummary.seats}
              </span>
              <span className="text-[11px] font-semibold text-slate-500">
                {isAr ? "مقعد مكفول" : "sponsored seats"}
              </span>
            </div>
            <div className="mt-0.5 font-mono text-[10px] text-slate-500">
              {isAr ? "إجمالي التغطية:" : "Coverage:"} {sponsoredSummary.totalAmount.toLocaleString()}{" "}
              {currencyCode} · {isAr ? "مقيد:" : "Restricted:"} {totals.restricted.toLocaleString()}
            </div>
          </div>
        )}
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

      {/* Toolbar */}
      <CrudToolbar
        isAr={isAr}
        title={
          isPublicMode
            ? isAr
              ? "سجل الاعتمادات والمخصصات الحكومية"
              : "Government Appropriations Ledger"
            : isAr
              ? "سجل الأوقاف والمنح وصناديق المانحين"
              : "Endowments & Donor Grants Ledger"
        }
        totalCount={filtered.length}
        search={search}
        onSearchChange={setSearch}
        filterValue={fundFilter}
        onFilterChange={(v) => setFundFilter(v as typeof fundFilter)}
        filterOptions={
          isPublicMode
            ? undefined
            : [
                { value: "", labelAr: "جميع الصناديق (مقيدة وغير مقيدة)", labelEn: "All Funds" },
                { value: "RESTRICTED", labelAr: "صناديق مقيدة (CR 3115)", labelEn: "Restricted Funds (CR 3115)" },
                { value: "UNRESTRICTED", labelAr: "منح غير مقيدة / كفالة (CR 4125)", labelEn: "Unrestricted / Sponsored (CR 4125)" },
              ]
        }
        addLabelAr={isPublicMode ? "إضافة اعتماد حكومي" : "إضافة وقف / منحة مانح"}
        addLabelEn={isPublicMode ? "Add Government Appropriation" : "Add Endowment / Grant"}
        onAdd={() => {
          setEditing(null);
          setModalErr(null);
          setForm({
            grant_code: isPublicMode
              ? `${grantPrefix}-${new Date().getFullYear()}-${String(rows.length + 1).padStart(2, "0")}`
              : `WAQF-${new Date().getFullYear()}-${String(rows.length + 1).padStart(2, "0")}`,
            title_en: "",
            title_ar: "",
            source_entity_en: isPublicMode
              ? terms.type === "COLLEGE_UNIVERSITY"
                ? "Ministry of Higher Education"
                : terms.type === "TRAINING_INSTITUTE"
                  ? "TVET Authority"
                  : "Ministry of Education"
              : "",
            source_entity_ar: isPublicMode
              ? terms.type === "COLLEGE_UNIVERSITY"
                ? "وزارة التعليم العالي"
                : terms.type === "TRAINING_INSTITUTE"
                  ? "وزارة التعليم الفني والتدريب المهني"
                  : "وزارة التربية والتعليم"
              : "",
            source_type: isPublicMode ? "MINISTRY" : "ENDOWMENT",
            fiscal_year: `${new Date().getFullYear()}-${new Date().getFullYear() + 1}`,
            restricted_fund_flag: !isPublicMode,
            currency_code: currencyCode || "USD",
            allocated_amount: "50000",
            gl_credit_account_code: isPublicMode ? "4115" : "3115",
            notes: "",
          });
          setModalOpen(true);
        }}
        onRefresh={loadData}
        refreshing={loading}
      />

      {/* Ledger Table */}
      {loading ? (
        <div className="rounded-xl border bg-white p-8 text-center text-slate-500 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري تحميل السجل من قاعدة البيانات..." : "Loading appropriations & grants ledger..."}
        </div>
      ) : filtered.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr={
            isPublicMode
              ? "لا توجد اعتمادات حكومية مسجلة بعد"
              : "لا توجد أوقاف أو منح مانحين مسجلة بعد"
          }
          titleEn={
            isPublicMode
              ? "No government appropriations recorded yet"
              : "No endowments or donor grants recorded yet"
          }
          ctaLabelAr={isPublicMode ? "إضافة أول اعتماد حكومي" : "إضافة أول منحة / وقف"}
          ctaLabelEn={isPublicMode ? "Add First Appropriation" : "Add First Grant"}
          onAdd={() => {
            setEditing(null);
            setModalOpen(true);
          }}
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
          <table className="w-full text-start">
            <thead className="border-b bg-slate-50 dark:bg-slate-800">
              <tr>
                <th className="px-3.5 py-2.5">{isAr ? "الرمز / السنة" : "Code / FY"}</th>
                <th className="px-3.5 py-2.5">{isAr ? "الاعتماد / المنحة والجهة" : "Title & Source Entity"}</th>
                <th className="px-3.5 py-2.5">{isAr ? "تصنيف الصندوق / GL" : "Fund Restriction / GL"}</th>
                <th className="px-3.5 py-2.5">{isAr ? "المخصص" : "Allocated"}</th>
                <th className="px-3.5 py-2.5">{isAr ? "المصروف" : "Disbursed"}</th>
                <th className="px-3.5 py-2.5">{isAr ? "المتبقي" : "Remaining"}</th>
                <th className="px-3.5 py-2.5">{isAr ? "الحالة" : "Status"}</th>
                <th className="px-3.5 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y dark:divide-white/5">
              {filtered.map((g) => (
                <tr key={g.id}>
                  <td className="px-3.5 py-2.5">
                    <div className="font-mono font-bold text-indigo-700 dark:text-indigo-300">
                      {g.grant_code}
                    </div>
                    <div className="font-mono text-[10px] text-slate-500">{g.fiscal_year}</div>
                  </td>
                  <td className="px-3.5 py-2.5">
                    <div className="font-bold">{isAr ? g.title_ar : g.title_en}</div>
                    <div className="text-[11px] text-slate-500">
                      {isAr ? g.source_entity_ar : g.source_entity_en} · {g.source_type}
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5">
                    <div className="flex flex-wrap items-center gap-1">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          g.restricted_fund_flag
                            ? "bg-amber-100 text-amber-900 dark:bg-amber-950/60 dark:text-amber-300"
                            : "bg-emerald-100 text-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300"
                        }`}
                      >
                        {g.restricted_fund_flag
                          ? isAr
                            ? "صندوق مقيد (Restricted)"
                            : "Restricted"
                          : isAr
                            ? "غير مقيد (Unrestricted)"
                            : "Unrestricted"}
                      </span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                        CR {g.gl_credit_account_code}
                      </span>
                    </div>
                  </td>
                  <td className="px-3.5 py-2.5 font-mono font-bold">
                    {Number(g.allocated_amount).toLocaleString()} {g.currency_code}
                  </td>
                  <td className="px-3.5 py-2.5 font-mono font-semibold text-emerald-700 dark:text-emerald-400">
                    {Number(g.disbursed_amount).toLocaleString()}
                  </td>
                  <td className="px-3.5 py-2.5 font-mono font-bold text-indigo-700 dark:text-indigo-300">
                    {Number(g.remaining_balance).toLocaleString()}
                  </td>
                  <td className="px-3.5 py-2.5">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        g.status === "DISBURSED"
                          ? "bg-emerald-100 text-emerald-800"
                          : g.status === "PARTIAL"
                            ? "bg-amber-100 text-amber-800"
                            : "bg-sky-100 text-sky-800"
                      }`}
                    >
                      {g.status}
                    </span>
                  </td>
                  <td className="px-3.5 py-2.5">
                    <div className="flex flex-wrap gap-1.5">
                      {Number(g.remaining_balance) > 0 && g.status !== "CLOSED" && g.status !== "CANCELLED" && (
                        <button
                          type="button"
                          onClick={() => {
                            setPostTarget(g);
                            setModalErr(null);
                            setPostForm({
                              disbursement_amount: String(g.remaining_balance),
                              debit_account_code: "1102",
                              credit_account_code: (
                                g.gl_credit_account_code === "3115" ||
                                g.gl_credit_account_code === "4125" ||
                                g.gl_credit_account_code === "4115"
                                  ? g.gl_credit_account_code
                                  : isPublicMode
                                    ? "4115"
                                    : g.restricted_fund_flag
                                      ? "3115"
                                      : "4125"
                              ) as "4115" | "3115" | "4125",
                              entry_date: new Date().toISOString().slice(0, 10),
                              notes: "",
                            });
                          }}
                          className="rounded-lg bg-emerald-600 px-2.5 py-1 font-bold text-white hover:bg-emerald-700"
                        >
                          {isAr ? "ترحيل GL (صرف)" : "Post GL"}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          setEditing(g);
                          setModalErr(null);
                          setForm({
                            grant_code: g.grant_code,
                            title_en: g.title_en,
                            title_ar: g.title_ar,
                            source_entity_en: g.source_entity_en,
                            source_entity_ar: g.source_entity_ar,
                            source_type: g.source_type,
                            fiscal_year: g.fiscal_year,
                            restricted_fund_flag: g.restricted_fund_flag,
                            currency_code: g.currency_code,
                            allocated_amount: String(g.allocated_amount),
                            gl_credit_account_code: g.gl_credit_account_code,
                            notes: g.notes || "",
                          });
                          setModalOpen(true);
                        }}
                        className="rounded border px-2 py-1 font-semibold hover:bg-slate-50 dark:border-white/15"
                      >
                        {isAr ? "تعديل" : "Edit"}
                      </button>
                      {Number(g.disbursed_amount) === 0 && !g.journal_entry_id && (
                        <button
                          type="button"
                          onClick={() => setDeleting({ id: g.id, label: g.grant_code })}
                          className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                        >
                          {isAr ? "حذف" : "Delete"}
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Create / Edit Modal */}
      <CrudModal
        open={modalOpen}
        isAr={isAr}
        title={
          editing
            ? isAr
              ? "تعديل بيانات الاعتماد / المنحة"
              : "Edit Allocation / Grant"
            : isPublicMode
              ? isAr
                ? "تسجيل اعتماد حكومي جديد"
                : "New Government Appropriation"
              : isAr
                ? "تسجيل وقف / منحة مانح جديدة"
                : "New Endowment / Donor Grant"
        }
        onClose={() => setModalOpen(false)}
        onSubmit={handleSaveGrant}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            disabled={Boolean(editing)}
            value={form.grant_code}
            onChange={(e) => setForm({ ...form, grant_code: e.target.value.toUpperCase() })}
            placeholder={`${grantPrefix}-2026-01`}
            className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100"
          />
          <input
            required
            value={form.fiscal_year}
            onChange={(e) => setForm({ ...form, fiscal_year: e.target.value })}
            placeholder="2026-2027"
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <input
            required
            value={form.title_en}
            onChange={(e) => setForm({ ...form, title_en: e.target.value })}
            placeholder="Title (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={form.title_ar}
            onChange={(e) => setForm({ ...form, title_ar: e.target.value })}
            placeholder="عنوان الاعتماد أو المنحة (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            value={form.source_entity_en}
            onChange={(e) => setForm({ ...form, source_entity_en: e.target.value })}
            placeholder="Source Entity (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={form.source_entity_ar}
            onChange={(e) => setForm({ ...form, source_entity_ar: e.target.value })}
            placeholder="الجهة الممولة / الوزارة / المانح (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <select
            value={form.source_type}
            onChange={(e) =>
              setForm({ ...form, source_type: e.target.value as GrantRow["source_type"] })
            }
            className="rounded-lg border px-3 py-2"
          >
            <option value="MINISTRY">{isAr ? "وزارة / حكومة (MINISTRY)" : "Ministry / Government"}</option>
            <option value="MUNICIPALITY">{isAr ? "بلدية / سلطة محلية" : "Municipality"}</option>
            <option value="ENDOWMENT">{isAr ? "وقف خيري (ENDOWMENT)" : "Endowment (Waqf)"}</option>
            <option value="DONOR">{isAr ? "مانح / كفيل (DONOR)" : "Donor / Sponsor"}</option>
            <option value="NGO">{isAr ? "منظمة غير ربحية (NGO)" : "NGO / Foundation"}</option>
          </select>
          <select
            value={form.gl_credit_account_code}
            onChange={(e) => setForm({ ...form, gl_credit_account_code: e.target.value })}
            className="rounded-lg border px-3 py-2 font-mono"
          >
            <option value="4115">CR 4115 — {isAr ? "المخصصات والمنح الحكومية" : "Government Appropriations"}</option>
            <option value="3115">CR 3115 — {isAr ? "الأوقاف وأرصدة الصناديق المقيدة" : "Endowment & Restricted Funds"}</option>
            <option value="4125">CR 4125 — {isAr ? "رسوم دراسية ممولة من المانحين" : "Donor Sponsored Tuition"}</option>
          </select>
          <input
            required
            type="number"
            min="0.01"
            step="0.01"
            value={form.allocated_amount}
            onChange={(e) => setForm({ ...form, allocated_amount: e.target.value })}
            placeholder="Allocated Amount"
            className="rounded-lg border px-3 py-2 font-mono"
          />
          <input
            required
            disabled={Boolean(editing)}
            maxLength={3}
            value={form.currency_code}
            onChange={(e) => setForm({ ...form, currency_code: e.target.value.toUpperCase() })}
            placeholder="USD"
            className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100"
          />
          <label className="flex items-center gap-2 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.restricted_fund_flag}
              onChange={(e) => {
                const checked = e.target.checked;
                setForm({
                  ...form,
                  restricted_fund_flag: checked,
                  gl_credit_account_code: checked
                    ? "3115"
                    : isPublicMode
                      ? "4115"
                      : "4125",
                });
              }}
            />
            <span className="font-semibold">
              {isAr
                ? "صندوق مقيد الغرض (Restricted Fund → CR 3115)"
                : "Restricted Fund (must be spent strictly per donor/waqf terms → CR 3115)"}
            </span>
          </label>
          <textarea
            rows={2}
            value={form.notes}
            onChange={(e) => setForm({ ...form, notes: e.target.value })}
            placeholder={isAr ? "ملاحظات وشروط الصرف..." : "Notes & disbursement terms..."}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          />
        </div>
      </CrudModal>

      {/* Post Disbursement to GL Modal */}
      <CrudModal
        open={Boolean(postTarget)}
        isAr={isAr}
        title={
          isAr
            ? `ترحيل صرف إلى دفتر الأستاذ العام — ${postTarget?.grant_code || ""}`
            : `Post Grant Disbursement to GL — ${postTarget?.grant_code || ""}`
        }
        onClose={() => setPostTarget(null)}
        onSubmit={handlePostGl}
        busy={busy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <div className="rounded-lg bg-slate-50 p-3 font-mono text-[11px] dark:bg-slate-800">
            {isAr ? "القيد المحاسبي المتوازن:" : "Balanced Double-Entry GL:"}{" "}
            <strong>
              DR {postForm.debit_account_code} / CR {postForm.credit_account_code}
            </strong>
            <div>
              {isAr ? "الرصيد المتبقي:" : "Remaining Balance:"}{" "}
              {Number(postTarget?.remaining_balance || 0).toLocaleString()} {postTarget?.currency_code}
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "مبلغ الصرف" : "Disbursement Amount"}</label>
              <input
                required
                type="number"
                min="0.01"
                step="0.01"
                max={postTarget?.remaining_balance}
                value={postForm.disbursement_amount}
                onChange={(e) => setPostForm({ ...postForm, disbursement_amount: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 font-mono"
              />
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "تاريخ القيد" : "Entry Date"}</label>
              <input
                type="date"
                value={postForm.entry_date}
                onChange={(e) => setPostForm({ ...postForm, entry_date: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 font-mono"
              />
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "حساب المدين (الخزينة/البنك)" : "Debit Account (Cash/Bank)"}</label>
              <select
                value={postForm.debit_account_code}
                onChange={(e) =>
                  setPostForm({ ...postForm, debit_account_code: e.target.value as "1102" | "1101" })
                }
                className="w-full rounded-lg border px-3 py-2 font-mono"
              >
                <option value="1102">1102 — {isAr ? "البنك / الحساب الجاري" : "Bank Current Account"}</option>
                <option value="1101">1101 — {isAr ? "الخزينة الرئيسية" : "Main Cash"}</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "حساب الدائن (الإيراد/الصندوق)" : "Credit Account"}</label>
              <select
                value={postForm.credit_account_code}
                onChange={(e) =>
                  setPostForm({
                    ...postForm,
                    credit_account_code: e.target.value as "4115" | "3115" | "4125",
                  })
                }
                className="w-full rounded-lg border px-3 py-2 font-mono"
              >
                <option value="4115">4115 — {isAr ? "المخصصات الحكومية" : "Government Appropriations"}</option>
                <option value="3115">3115 — {isAr ? "الأوقاف والصناديق المقيدة" : "Endowments & Restricted Funds"}</option>
                <option value="4125">4125 — {isAr ? "رسوم ممولة من المانحين" : "Donor Sponsored Tuition"}</option>
              </select>
            </div>
          </div>
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting?.label || ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={handleDelete}
      />
    </div>
  );
}
