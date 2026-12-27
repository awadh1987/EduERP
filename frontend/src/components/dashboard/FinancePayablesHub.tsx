"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";

type ApTab = "vendors" | "bills_payments" | "aging_statements";

interface VendorRow {
  id: string;
  vendor_code: string;
  name_en: string;
  name_ar: string;
  tax_id?: string | null;
  phone?: string | null;
  email?: string | null;
  currency_code: string;
  payment_terms_days: number;
  is_active: boolean;
  bill_count?: number;
  total_billed?: number;
  total_paid?: number;
  open_balance?: number;
}

interface BillRow {
  id: string;
  bill_no: string;
  vendor_id: string;
  vendor_code: string;
  vendor_name_en: string;
  vendor_name_ar: string;
  vendor_invoice_ref: string;
  bill_date: string;
  due_date: string;
  expense_gl_code: string;
  currency_code: string;
  subtotal_amount: number;
  tax_amount: number;
  total_amount: number;
  paid_amount: number;
  remaining_balance: number;
  match_status: string;
  status: string;
  journal_entry_id?: string | null;
}

interface PaymentRow {
  id: string;
  payment_no: string;
  bill_no: string;
  vendor_code: string;
  vendor_name_en: string;
  vendor_name_ar: string;
  payment_date: string;
  payment_method: string;
  external_reference?: string | null;
  currency_code: string;
  amount: number;
  base_currency_amount: number;
}

interface ApAgingReport {
  as_of_date: string;
  base_currency: string;
  total_payable: number;
  bill_count: number;
  buckets: {
    current: number;
    days_1_30: number;
    days_0_30: number;
    days_31_60: number;
    days_61_90: number;
    days_90_plus: number;
  };
  by_vendor: Array<{
    vendor_id: string;
    vendor_code: string;
    vendor_name_en: string;
    vendor_name_ar: string;
    days_0_30: number;
    days_31_60: number;
    days_61_90: number;
    days_90_plus: number;
    total: number;
  }>;
}

interface VendorStatement {
  vendor: VendorRow;
  base_currency: string;
  total_billed: number;
  total_paid: number;
  closing_balance: number;
  entries: Array<{
    date: string;
    type: string;
    ref_no: string;
    description: string;
    debit: number;
    credit: number;
    running_balance: number;
  }>;
}

interface GlAccOpt {
  code: string;
  name_en: string;
  name_ar: string;
  account_type: string;
  allow_posting: boolean;
  is_active: boolean;
}

interface CostCenterOpt {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  is_active: boolean;
}

interface CampusOpt {
  id: string;
}

const fmt = (n: number | undefined | null) =>
  Number(n ?? 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function FinancePayablesHub({
  activeCampusId = "",
}: {
  activeCampusId?: string;
}) {
  const { locale, isAr } = useLocale();
  const [tab, setTab] = useState<ApTab>("vendors");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const [campuses, setCampuses] = useState<CampusOpt[]>([]);
  const [glAccounts, setGlAccounts] = useState<GlAccOpt[]>([]);
  const [costCenters, setCostCenters] = useState<CostCenterOpt[]>([]);
  const effectiveCampusId = activeCampusId || campuses[0]?.id || "";
  const todayStr = useMemo(() => new Date().toISOString().slice(0, 10), []);

  // Data
  const [vendors, setVendors] = useState<VendorRow[]>([]);
  const [bills, setBills] = useState<BillRow[]>([]);
  const [payments, setPayments] = useState<PaymentRow[]>([]);
  const [aging, setAging] = useState<ApAgingReport | null>(null);
  const [statementVendorId, setStatementVendorId] = useState("");
  const [statement, setStatement] = useState<VendorStatement | null>(null);

  // Filters
  const [vSearch, setVSearch] = useState("");
  const [bSearch, setBSearch] = useState("");
  const [bStatus, setBStatus] = useState("");

  // Vendor Modal
  const [vendorModalOpen, setVendorModalOpen] = useState(false);
  const [editingVendor, setEditingVendor] = useState<VendorRow | null>(null);
  const [deletingVendor, setDeletingVendor] = useState<VendorRow | null>(null);
  const [vForm, setVForm] = useState({
    vendor_code: "",
    name_en: "",
    name_ar: "",
    tax_id: "",
    phone: "",
    email: "",
    currency_code: "YER",
    payment_terms_days: "30",
    is_active: true,
  });

  // Bill Modal
  const [billModalOpen, setBillModalOpen] = useState(false);
  const [bForm, setBForm] = useState({
    vendor_id: "",
    vendor_invoice_ref: "",
    bill_date: todayStr,
    due_date: todayStr,
    expense_gl_code: "5300",
    currency_code: "YER",
    subtotal_amount: "",
    tax_amount: "0.00",
    cost_center_id: "",
    initial_status: "POSTED" as "DRAFT" | "POSTED",
  });

  // Payment Modal
  const [payingBill, setPayingBill] = useState<BillRow | null>(null);
  const [pForm, setPForm] = useState({
    amount: "",
    payment_method: "BANK_TRANSFER" as "BANK_TRANSFER" | "CASH" | "CHEQUE",
    external_reference: "",
    payment_date: todayStr,
  });

  useEffect(() => {
    Promise.all([
      clientApiFetch<CampusOpt[]>("/api/v1/sis/campuses", { locale }).catch(() => []),
      clientApiFetch<{ accounts?: GlAccOpt[] }>("/api/v1/finance/coa", { locale }).catch(() => ({ accounts: [] })),
      clientApiFetch<CostCenterOpt[]>("/api/v1/finance/cost-centers", { locale }).catch(() => []),
    ]).then(([cList, coaRes, ccList]) => {
      if (Array.isArray(cList)) setCampuses(cList);
      if (Array.isArray(coaRes?.accounts)) {
        setGlAccounts(
          coaRes.accounts.filter((a) => a.allow_posting && a.is_active && (a.account_type === "EXPENSE" || a.account_type === "ASSET")),
        );
      }
      if (Array.isArray(ccList)) setCostCenters(ccList);
    });
  }, [locale]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    const cq = activeCampusId ? `?campus_id=${encodeURIComponent(activeCampusId)}` : "";
    try {
      const vList = await clientApiFetch<VendorRow[]>(`/api/v1/finance/ap/vendors${cq}`, { locale });
      setVendors(Array.isArray(vList) ? vList : []);
      if (tab === "bills_payments") {
        const bqs = new URLSearchParams();
        if (activeCampusId) bqs.set("campus_id", activeCampusId);
        if (bStatus) bqs.set("status", bStatus);
        if (bSearch.trim()) bqs.set("search", bSearch.trim());
        const [bList, pList] = await Promise.all([
          clientApiFetch<BillRow[]>(`/api/v1/finance/ap/invoices?${bqs}`, { locale }),
          clientApiFetch<PaymentRow[]>(`/api/v1/finance/ap/payments${cq}`, { locale }),
        ]);
        setBills(Array.isArray(bList) ? bList : []);
        setPayments(Array.isArray(pList) ? pList : []);
      } else if (tab === "aging_statements") {
        const ag = await clientApiFetch<ApAgingReport>(`/api/v1/finance/ap/aging${cq}`, { locale });
        setAging(ag);
        const targetVid = statementVendorId || (Array.isArray(vList) && vList[0]?.id) || "";
        if (targetVid) {
          if (!statementVendorId) setStatementVendorId(targetVid);
          const st = await clientApiFetch<VendorStatement>(
            `/api/v1/finance/ap/vendors/${targetVid}/statement${cq}`,
            { locale },
          );
          setStatement(st);
        } else {
          setStatement(null);
        }
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load Accounts Payable data.");
    } finally {
      setLoading(false);
    }
  }, [activeCampusId, bSearch, bStatus, locale, statementVendorId, tab]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const filteredVendors = useMemo(() => {
    const q = vSearch.trim().toLowerCase();
    if (!q) return vendors;
    return vendors.filter(
      (v) =>
        v.vendor_code.toLowerCase().includes(q) ||
        v.name_en.toLowerCase().includes(q) ||
        v.name_ar.toLowerCase().includes(q),
    );
  }, [vSearch, vendors]);

  const vendorTotals = useMemo(
    () =>
      vendors.reduce(
        (acc, v) => ({
          billed: acc.billed + Number(v.total_billed || 0),
          paid: acc.paid + Number(v.total_paid || 0),
          open: acc.open + Number(v.open_balance || 0),
        }),
        { billed: 0, paid: 0, open: 0 },
      ),
    [vendors],
  );

  async function handleSaveVendor(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      if (editingVendor) {
        await clientApiFetch(`/api/v1/finance/ap/vendors/${editingVendor.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: vForm.name_en.trim(),
            name_ar: vForm.name_ar.trim(),
            tax_id: vForm.tax_id.trim() || null,
            phone: vForm.phone.trim() || null,
            email: vForm.email.trim() || null,
            currency_code: vForm.currency_code.trim().toUpperCase(),
            payment_terms_days: Number(vForm.payment_terms_days) || 30,
            is_active: vForm.is_active,
          }),
        });
        setNotice(isAr ? "تم تحديث بيانات المورد." : "Vendor updated.");
      } else {
        await clientApiFetch("/api/v1/finance/ap/vendors", {
          method: "POST",
          locale,
          body: JSON.stringify({
            vendor_code: vForm.vendor_code.trim().toUpperCase(),
            name_en: vForm.name_en.trim(),
            name_ar: vForm.name_ar.trim(),
            tax_id: vForm.tax_id.trim() || null,
            phone: vForm.phone.trim() || null,
            email: vForm.email.trim() || null,
            currency_code: vForm.currency_code.trim().toUpperCase(),
            payment_terms_days: Number(vForm.payment_terms_days) || 30,
          }),
        });
        setNotice(isAr ? "تم إنشاء المورد بنجاح." : "Vendor created.");
      }
      setVendorModalOpen(false);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save vendor.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteVendor() {
    if (!deletingVendor) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch(`/api/v1/finance/ap/vendors/${deletingVendor.id}`, { method: "DELETE", locale });
      setDeletingVendor(null);
      setNotice(isAr ? "تم حذف المورد." : "Vendor deleted.");
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to delete vendor.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateBill(e: React.FormEvent) {
    e.preventDefault();
    if (!effectiveCampusId || !bForm.vendor_id) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ bill_no: string; status: string }>("/api/v1/finance/ap/invoices", {
        method: "POST",
        locale,
        body: JSON.stringify({
          vendor_id: bForm.vendor_id,
          campus_id: effectiveCampusId,
          vendor_invoice_ref: bForm.vendor_invoice_ref.trim(),
          bill_date: bForm.bill_date,
          due_date: bForm.due_date,
          expense_gl_code: bForm.expense_gl_code,
          currency_code: bForm.currency_code.trim().toUpperCase(),
          subtotal_amount: Number(bForm.subtotal_amount),
          tax_amount: Number(bForm.tax_amount) || 0,
          cost_center_id: bForm.cost_center_id || null,
          initial_status: bForm.initial_status,
        }),
      });
      setBillModalOpen(false);
      setNotice(isAr ? `تم إنشاء فاتورة المورد ${res.bill_no} (${res.status}).` : `Vendor bill ${res.bill_no} created (${res.status}).`);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create vendor bill.");
    } finally {
      setBusy(false);
    }
  }

  async function handleBillAction(billId: string, action: "post" | "void") {
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ bill_no: string; status: string }>(
        `/api/v1/finance/ap/invoices/${billId}/${action}`,
        { method: "POST", locale },
      );
      setNotice(isAr ? `تم تحديث الفاتورة ${res.bill_no} إلى ${res.status}.` : `Bill ${res.bill_no} -> ${res.status}.`);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : `Bill ${action} failed.`);
    } finally {
      setBusy(false);
    }
  }

  async function handlePayBill(e: React.FormEvent) {
    e.preventDefault();
    if (!payingBill) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ payment_no: string; bill_status: string }>(
        `/api/v1/finance/ap/invoices/${payingBill.id}/pay`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            amount: Number(pForm.amount),
            payment_method: pForm.payment_method,
            external_reference: pForm.external_reference.trim() || null,
            payment_date: pForm.payment_date,
          }),
        },
      );
      setPayingBill(null);
      setNotice(isAr ? `تم صرف السند ${res.payment_no} (حالة الفاتورة: ${res.bill_status}).` : `Payment ${res.payment_no} posted (Bill: ${res.bill_status}).`);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Vendor payment failed.");
    } finally {
      setBusy(false);
    }
  }

  const tabs: Array<{ id: ApTab; ar: string; en: string }> = [
    { id: "vendors", ar: "الموردون (Vendors)", en: "Vendors" },
    { id: "bills_payments", ar: "فواتير الموردين وسندات الصرف", en: "Bills & Payment Vouchers" },
    { id: "aging_statements", ar: "أعمار الذمم الدائنة وكشف المورد", en: "AP Aging & Vendor Statements" },
  ];

  const vendorSel = useBulkSelection(filteredVendors, (v) => v.id);
  const billSel = useBulkSelection(bills, (b) => b.id);
  const [apBulkBusy, setApBulkBusy] = useState(false);

  return (
    <div className="space-y-4 text-xs">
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
            className={`rounded-lg px-3.5 py-2 font-bold transition ${
              tab === t.id ? "bg-indigo-600 text-white shadow-xs" : "text-slate-700 hover:bg-slate-100 dark:text-slate-200"
            }`}
          >
            {isAr ? t.ar : t.en}
          </button>
        ))}
      </div>

      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 font-semibold text-emerald-900">{notice}</div>}
      {errorMsg && <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 font-semibold text-rose-800">{errorMsg}</div>}

      {/* TAB 1: Vendors */}
      {tab === "vendors" && (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-4">
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "عدد الموردين" : "Total Vendors"}</div>
              <div className="mt-1 font-mono text-lg font-extrabold">{vendors.length}</div>
            </div>
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "إجمالي الفواتير" : "Total Billed"}</div>
              <div className="mt-1 font-mono text-lg font-extrabold">{fmt(vendorTotals.billed)}</div>
            </div>
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "إجمالي المدفوع" : "Total Paid"}</div>
              <div className="mt-1 font-mono text-lg font-extrabold text-emerald-700">{fmt(vendorTotals.paid)}</div>
            </div>
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "الذمم الدائنة المفتوحة (2010)" : "Open Payables (GL 2010)"}</div>
              <div className="mt-1 font-mono text-lg font-extrabold text-rose-700">{fmt(vendorTotals.open)}</div>
            </div>
          </div>

          <CrudToolbar
            isAr={isAr}
            title={isAr ? "دليل الموردين وأرصدة الذمم الدائنة" : "Vendors Directory & Balances"}
            totalCount={filteredVendors.length}
            search={vSearch}
            onSearchChange={setVSearch}
            addLabelAr="إضافة مورد"
            addLabelEn="Add Vendor"
            onAdd={() => {
              setEditingVendor(null);
              setModalErr(null);
              setVForm({ vendor_code: "", name_en: "", name_ar: "", tax_id: "", phone: "", email: "", currency_code: "YER", payment_terms_days: "30", is_active: true });
              setVendorModalOpen(true);
            }}
            onRefresh={loadData}
            refreshing={loading}
            bulkModuleKey="vendors"
            bulkCampusId={effectiveCampusId}
            onBulkComplete={loadData}
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={vendorSel.selectedCount}
            totalMatchingCount={filteredVendors.length}
            onSelectAllMatching={() => vendorSel.selectAllMatching(filteredVendors.map((v) => v.id))}
            onClear={vendorSel.clearSelection}
            busy={apBulkBusy}
            onExportXlsx={() => {
              setApBulkBusy(true);
              void downloadBulkBinary("/api/v1/documents/bulk/export/vendors", {
                locale,
                body: { format: "XLSX", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "vendors.xlsx",
              })
                .then(({ filename }) => setNotice(isAr ? `تم التصدير: ${filename}` : `Exported: ${filename}`))
                .catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"))
                .finally(() => setApBulkBusy(false));
            }}
            onExportCsv={() => {
              setApBulkBusy(true);
              void downloadBulkBinary("/api/v1/documents/bulk/export/vendors", {
                locale,
                body: { format: "CSV", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "vendors.csv",
              })
                .then(({ filename }) => setNotice(isAr ? `تم التصدير: ${filename}` : `Exported: ${filename}`))
                .catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"))
                .finally(() => setApBulkBusy(false));
            }}
            onPrintPdfPack={() => {
              setApBulkBusy(true);
              void downloadBulkBinary("/api/v1/documents/bulk/export/vendors", {
                locale,
                body: { format: "PDF", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "vendors_directory.pdf",
              })
                .then(({ filename }) => setNotice(isAr ? `تم توليد PDF: ${filename}` : `Generated: ${filename}`))
                .catch((err) => setErrorMsg(err instanceof Error ? err.message : "PDF export failed"))
                .finally(() => setApBulkBusy(false));
            }}
          />

          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            {filteredVendors.length === 0 ? (
              <CrudEmptyState isAr={isAr} titleAr="لا يوجد موردون" titleEn="No vendors found" descAr="أضف مورداً لبدء إصدار فواتير المشتريات." descEn="Add a vendor to record purchase bills." />
            ) : (
              <table className="w-full text-start">
                <thead className="bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-2">
                      <input type="checkbox" checked={vendorSel.allVisibleSelected} onChange={vendorSel.selectAllVisible} />
                    </th>
                    <th className="px-3 py-2">{isAr ? "الكود" : "Code"}</th>
                    <th className="px-3 py-2">{isAr ? "اسم المورد" : "Vendor Name"}</th>
                    <th className="px-3 py-2">{isAr ? "التواصل / الضريبي" : "Contact / Tax"}</th>
                    <th className="px-3 py-2">{isAr ? "شروط السداد" : "Terms"}</th>
                    <th className="px-3 py-2">{isAr ? "الفواتير" : "Billed"}</th>
                    <th className="px-3 py-2">{isAr ? "المدفوع" : "Paid"}</th>
                    <th className="px-3 py-2">{isAr ? "الرصيد المستحق" : "Open Balance"}</th>
                    <th className="px-3 py-2">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {filteredVendors.map((v) => (
                    <tr key={v.id} className={`${!v.is_active ? "opacity-55" : ""} ${vendorSel.isSelected(v.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}`}>
                      <td className="px-3 py-2">
                        <input type="checkbox" checked={vendorSel.isSelected(v.id)} onChange={() => vendorSel.toggleOne(v.id)} />
                      </td>
                      <td className="px-3 py-2 font-mono font-bold text-indigo-700">{v.vendor_code}</td>
                      <td className="px-3 py-2">
                        <div className="font-bold">{isAr ? v.name_ar : v.name_en}</div>
                        <div className="text-[10px] text-slate-500">{isAr ? v.name_en : v.name_ar}</div>
                      </td>
                      <td className="px-3 py-2 text-[11px]">{v.phone || v.email || "—"} {v.tax_id ? `· TIN ${v.tax_id}` : ""}</td>
                      <td className="px-3 py-2 font-mono">{v.payment_terms_days}d · {v.currency_code}</td>
                      <td className="px-3 py-2 font-mono">{fmt(v.total_billed)}</td>
                      <td className="px-3 py-2 font-mono text-emerald-700">{fmt(v.total_paid)}</td>
                      <td className="px-3 py-2 font-mono font-bold text-rose-700">{fmt(v.open_balance)}</td>
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap gap-1">
                          <button
                            type="button"
                            onClick={() => {
                              setStatementVendorId(v.id);
                              setTab("aging_statements");
                            }}
                            className="rounded border border-indigo-200 px-2 py-0.5 text-[10px] font-semibold text-indigo-700"
                          >
                            {isAr ? "كشف حساب" : "Statement"}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setEditingVendor(v);
                              setModalErr(null);
                              setVForm({
                                vendor_code: v.vendor_code,
                                name_en: v.name_en,
                                name_ar: v.name_ar,
                                tax_id: v.tax_id || "",
                                phone: v.phone || "",
                                email: v.email || "",
                                currency_code: v.currency_code,
                                payment_terms_days: String(v.payment_terms_days),
                                is_active: v.is_active,
                              });
                              setVendorModalOpen(true);
                            }}
                            className="rounded border px-2 py-0.5 text-[10px] font-semibold"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          {(v.bill_count ?? 0) === 0 && (
                            <button
                              type="button"
                              onClick={() => {
                                setModalErr(null);
                                setDeletingVendor(v);
                              }}
                              className="rounded border border-rose-200 px-2 py-0.5 text-[10px] font-semibold text-rose-700"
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
            )}
          </div>
        </div>
      )}

      {/* TAB 2: Bills & Payment Vouchers */}
      {tab === "bills_payments" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "فواتير الموردين وسندات الصرف" : "Vendor Purchase Bills & Payment Vouchers"}
            totalCount={bills.length}
            search={bSearch}
            onSearchChange={setBSearch}
            filterValue={bStatus}
            onFilterChange={setBStatus}
            filterOptions={[
              { value: "", labelAr: "كل الحالات", labelEn: "All Statuses" },
              { value: "DRAFT", labelAr: "مسودة", labelEn: "DRAFT" },
              { value: "POSTED", labelAr: "مرحّلة", labelEn: "POSTED" },
              { value: "PARTIAL", labelAr: "مدفوعة جزئياً", labelEn: "PARTIAL" },
              { value: "PAID", labelAr: "مدفوعة بالكامل", labelEn: "PAID" },
              { value: "VOID", labelAr: "ملغاة", labelEn: "VOID" },
            ]}
            addLabelAr="تسجيل فاتورة مورد"
            addLabelEn="New Vendor Bill"
            onAdd={() => {
              setModalErr(null);
              setBForm({
                vendor_id: vendors[0]?.id || "",
                vendor_invoice_ref: "",
                bill_date: todayStr,
                due_date: todayStr,
                expense_gl_code: "5300",
                currency_code: "YER",
                subtotal_amount: "",
                tax_amount: "0.00",
                cost_center_id: "",
                initial_status: "POSTED",
              });
              setBillModalOpen(true);
            }}
            onRefresh={loadData}
            refreshing={loading}
            bulkModuleKey="vendors"
            bulkCampusId={effectiveCampusId}
            onBulkComplete={loadData}
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={billSel.selectedCount}
            totalMatchingCount={bills.length}
            onSelectAllMatching={() => billSel.selectAllMatching(bills.map((b) => b.id))}
            onClear={billSel.clearSelection}
            onExportCsv={() => {
              const rows = billSel.selectedItems.map((b) => [b.bill_no, b.vendor_name_en, b.bill_date, b.due_date, b.total_amount, b.paid_amount, b.status]);
              const csvText = "\uFEFF" + [["Bill No", "Vendor", "Date", "Due", "Total", "Paid", "Status"], ...rows].map((r) => r.join(",")).join("\n");
              const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
              const url = URL.createObjectURL(blob);
              const a = document.createElement("a");
              a.href = url;
              a.download = "ap_bills_selected.csv";
              a.click();
              URL.revokeObjectURL(url);
            }}
          />

          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            {bills.length === 0 ? (
              <CrudEmptyState isAr={isAr} titleAr="لا توجد فواتير موردين" titleEn="No vendor bills" descAr="أنشئ فاتورة مورد لترحيل المصروف والذمم الدائنة (2010)." descEn="Create a vendor bill to book Expense/Asset & AP 2010." />
            ) : (
              <table className="w-full text-start">
                <thead className="bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-2">
                      <input type="checkbox" checked={billSel.allVisibleSelected} onChange={billSel.selectAllVisible} />
                    </th>
                    <th className="px-3 py-2">{isAr ? "رقم الفاتورة" : "Bill No"}</th>
                    <th className="px-3 py-2">{isAr ? "المورد" : "Vendor"}</th>
                    <th className="px-3 py-2">{isAr ? "التاريخ / الاستحقاق" : "Date / Due"}</th>
                    <th className="px-3 py-2">{isAr ? "الحساب" : "GL"}</th>
                    <th className="px-3 py-2">{isAr ? "الإجمالي" : "Total"}</th>
                    <th className="px-3 py-2">{isAr ? "المدفوع" : "Paid"}</th>
                    <th className="px-3 py-2">{isAr ? "المتبقي" : "Balance"}</th>
                    <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                    <th className="px-3 py-2">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y font-mono dark:divide-white/5">
                  {bills.map((b) => (
                    <tr key={b.id} className={billSel.isSelected(b.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}>
                      <td className="px-3 py-2">
                        <input type="checkbox" checked={billSel.isSelected(b.id)} onChange={() => billSel.toggleOne(b.id)} />
                      </td>
                      <td className="px-3 py-2 font-bold text-indigo-700">
                        <div>{b.bill_no}</div>
                        <div className="text-[10px] font-normal text-slate-500">{b.vendor_invoice_ref}</div>
                      </td>
                      <td className="px-3 py-2 font-sans font-semibold">{isAr ? b.vendor_name_ar : b.vendor_name_en}</td>
                      <td className="px-3 py-2 text-[11px]">{b.bill_date} → {b.due_date}</td>
                      <td className="px-3 py-2">{b.expense_gl_code}</td>
                      <td className="px-3 py-2 font-bold">{fmt(b.total_amount)} {b.currency_code}</td>
                      <td className="px-3 py-2 text-emerald-700">{fmt(b.paid_amount)}</td>
                      <td className="px-3 py-2 font-bold text-rose-700">{fmt(b.remaining_balance)}</td>
                      <td className="px-3 py-2 font-sans">
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold">{b.status}</span>
                      </td>
                      <td className="px-3 py-2 font-sans">
                        <div className="flex flex-wrap gap-1">
                          {b.status === "DRAFT" && (
                            <button type="button" disabled={busy} onClick={() => handleBillAction(b.id, "post")} className="rounded bg-emerald-600 px-2 py-0.5 text-[10px] font-bold text-white">
                              {isAr ? "اعتماد وترحيل" : "Post GL"}
                            </button>
                          )}
                          {(b.status === "POSTED" || b.status === "PARTIAL") && b.remaining_balance > 0 && (
                            <button
                              type="button"
                              onClick={() => {
                                setModalErr(null);
                                setPayingBill(b);
                                setPForm({
                                  amount: String(b.remaining_balance),
                                  payment_method: "BANK_TRANSFER",
                                  external_reference: "",
                                  payment_date: todayStr,
                                });
                              }}
                              className="rounded bg-indigo-600 px-2 py-0.5 text-[10px] font-bold text-white"
                            >
                              {isAr ? "سند صرف" : "Pay"}
                            </button>
                          )}
                          {(b.status === "DRAFT" || (b.status === "POSTED" && b.paid_amount === 0)) && (
                            <button type="button" disabled={busy} onClick={() => handleBillAction(b.id, "void")} className="rounded border border-rose-200 px-2 py-0.5 text-[10px] font-bold text-rose-700">
                              {isAr ? "إلغاء" : "Void"}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* Payment Vouchers History */}
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <h4 className="mb-2 text-sm font-bold">{isAr ? "سجل سندات الصرف للموردين" : "Vendor Payment Vouchers"}</h4>
            {payments.length === 0 ? (
              <p className="text-slate-500">{isAr ? "لا توجد سندات صرف مسجلة بعد." : "No vendor payments posted yet."}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-start font-mono">
                  <thead className="bg-slate-50 font-sans dark:bg-slate-800">
                    <tr>
                      <th className="px-3 py-1.5">{isAr ? "رقم السند" : "Voucher No"}</th>
                      <th className="px-3 py-1.5">{isAr ? "التاريخ" : "Date"}</th>
                      <th className="px-3 py-1.5">{isAr ? "الفاتورة" : "Bill"}</th>
                      <th className="px-3 py-1.5">{isAr ? "المورد" : "Vendor"}</th>
                      <th className="px-3 py-1.5">{isAr ? "الطريقة" : "Method"}</th>
                      <th className="px-3 py-1.5">{isAr ? "المبلغ" : "Amount"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {payments.map((p) => (
                      <tr key={p.id}>
                        <td className="px-3 py-1.5 font-bold text-emerald-700">{p.payment_no}</td>
                        <td className="px-3 py-1.5">{p.payment_date}</td>
                        <td className="px-3 py-1.5">{p.bill_no}</td>
                        <td className="px-3 py-1.5 font-sans">{isAr ? p.vendor_name_ar : p.vendor_name_en}</td>
                        <td className="px-3 py-1.5">{p.payment_method}</td>
                        <td className="px-3 py-1.5 font-bold">{fmt(p.amount)} {p.currency_code}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: AP Aging & Vendor Statements */}
      {tab === "aging_statements" && (
        <div className="space-y-4">
          {aging && (
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-sm font-bold">{isAr ? "تقرير أعمار الذمم الدائنة (AP Aging)" : "Accounts Payable Aging Report"}</h4>
                  <p className="text-slate-500">{aging.as_of_date} · {aging.base_currency} · {aging.bill_count} {isAr ? "فاتورة مفتوحة" : "open bills"}</p>
                </div>
                <div className="flex gap-2">
                  <a href={`/api/v1/finance/ap/aging/export?format=csv${activeCampusId ? `&campus_id=${activeCampusId}` : ""}`} target="_blank" rel="noreferrer" className="rounded-lg border px-3 py-1.5 font-bold hover:bg-slate-50">CSV</a>
                  <a href={`/api/v1/finance/ap/aging/export?format=pdf${activeCampusId ? `&campus_id=${activeCampusId}` : ""}`} target="_blank" rel="noreferrer" className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white">PDF</a>
                </div>
              </div>
              <div className="grid gap-3 md:grid-cols-5">
                <div className="rounded-lg border bg-slate-50 p-3"><div className="text-slate-500">0–30 {isAr ? "يوم" : "Days"}</div><div className="mt-1 font-mono font-extrabold">{fmt(aging.buckets.days_0_30)}</div></div>
                <div className="rounded-lg border bg-slate-50 p-3"><div className="text-slate-500">31–60 {isAr ? "يوم" : "Days"}</div><div className="mt-1 font-mono font-extrabold text-amber-700">{fmt(aging.buckets.days_31_60)}</div></div>
                <div className="rounded-lg border bg-slate-50 p-3"><div className="text-slate-500">61–90 {isAr ? "يوم" : "Days"}</div><div className="mt-1 font-mono font-extrabold text-orange-700">{fmt(aging.buckets.days_61_90)}</div></div>
                <div className="rounded-lg border bg-slate-50 p-3"><div className="text-slate-500">90+ {isAr ? "يوم" : "Days"}</div><div className="mt-1 font-mono font-extrabold text-rose-700">{fmt(aging.buckets.days_90_plus)}</div></div>
                <div className="rounded-lg border bg-indigo-50 p-3"><div className="text-indigo-700">{isAr ? "إجمالي المستحق" : "Total Payable"}</div><div className="mt-1 font-mono font-extrabold text-indigo-900">{fmt(aging.total_payable)}</div></div>
              </div>
              {aging.by_vendor.length > 0 && (
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-start font-mono">
                    <thead className="bg-slate-50 font-sans dark:bg-slate-800">
                      <tr>
                        <th className="px-3 py-2">{isAr ? "المورد" : "Vendor"}</th>
                        <th className="px-3 py-2">0–30</th>
                        <th className="px-3 py-2">31–60</th>
                        <th className="px-3 py-2">61–90</th>
                        <th className="px-3 py-2">90+</th>
                        <th className="px-3 py-2">{isAr ? "الإجمالي" : "Total"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y dark:divide-white/5">
                      {aging.by_vendor.map((v) => (
                        <tr key={v.vendor_id}>
                          <td className="px-3 py-1.5 font-sans font-bold">{v.vendor_code} — {isAr ? v.vendor_name_ar : v.vendor_name_en}</td>
                          <td className="px-3 py-1.5">{fmt(v.days_0_30)}</td>
                          <td className="px-3 py-1.5">{fmt(v.days_31_60)}</td>
                          <td className="px-3 py-1.5">{fmt(v.days_61_90)}</td>
                          <td className="px-3 py-1.5 text-rose-700">{fmt(v.days_90_plus)}</td>
                          <td className="px-3 py-1.5 font-bold">{fmt(v.total)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* Vendor Statement */}
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <h4 className="text-sm font-bold">{isAr ? "كشف حساب المورد" : "Vendor Statement"}</h4>
                <select
                  value={statementVendorId}
                  onChange={(e) => setStatementVendorId(e.target.value)}
                  className="min-w-[240px] rounded-lg border px-3 py-1.5 font-semibold dark:bg-slate-950"
                >
                  {vendors.map((v) => (
                    <option key={v.id} value={v.id}>{v.vendor_code} — {isAr ? v.name_ar : v.name_en}</option>
                  ))}
                </select>
              </div>
              {statementVendorId && (
                <div className="flex gap-2">
                  <a href={`/api/v1/finance/ap/vendors/${statementVendorId}/statement/export?format=csv${activeCampusId ? `&campus_id=${activeCampusId}` : ""}`} target="_blank" rel="noreferrer" className="rounded-lg border px-3 py-1.5 font-bold hover:bg-slate-50">CSV</a>
                  <a href={`/api/v1/finance/ap/vendors/${statementVendorId}/statement/export?format=pdf${activeCampusId ? `&campus_id=${activeCampusId}` : ""}`} target="_blank" rel="noreferrer" className="rounded-lg border border-indigo-200 px-3 py-1.5 font-bold text-indigo-700">PDF</a>
                </div>
              )}
            </div>
            {statement && (
              <div className="overflow-x-auto">
                <table className="w-full text-start font-mono">
                  <thead className="bg-slate-50 font-sans dark:bg-slate-800">
                    <tr>
                      <th className="px-3 py-1.5">{isAr ? "التاريخ" : "Date"}</th>
                      <th className="px-3 py-1.5">{isAr ? "النوع" : "Type"}</th>
                      <th className="px-3 py-1.5">{isAr ? "المرجع" : "Ref"}</th>
                      <th className="px-3 py-1.5">{isAr ? "البيان" : "Description"}</th>
                      <th className="px-3 py-1.5">{isAr ? "مدفوعات (مدين)" : "Paid (DR)"}</th>
                      <th className="px-3 py-1.5">{isAr ? "فواتير (دائن)" : "Billed (CR)"}</th>
                      <th className="px-3 py-1.5">{isAr ? "الرصيد" : "Balance"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {statement.entries.map((e, i) => (
                      <tr key={i}>
                        <td className="px-3 py-1.5">{e.date}</td>
                        <td className="px-3 py-1.5">{e.type}</td>
                        <td className="px-3 py-1.5 font-bold">{e.ref_no}</td>
                        <td className="px-3 py-1.5 font-sans">{e.description}</td>
                        <td className="px-3 py-1.5 text-emerald-700">{fmt(e.debit)}</td>
                        <td className="px-3 py-1.5 text-rose-700">{fmt(e.credit)}</td>
                        <td className="px-3 py-1.5 font-bold">{fmt(e.running_balance)}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="bg-slate-100 font-bold dark:bg-slate-800">
                    <tr>
                      <td colSpan={4} className="px-3 py-2 font-sans">{isAr ? "الرصيد الختامي للمورد" : "Closing Balance"}</td>
                      <td className="px-3 py-2">{fmt(statement.total_paid)}</td>
                      <td className="px-3 py-2">{fmt(statement.total_billed)}</td>
                      <td className="px-3 py-2 text-indigo-700">{fmt(statement.closing_balance)}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* MODAL: Vendor CRUD */}
      <CrudModal
        open={vendorModalOpen}
        isAr={isAr}
        title={editingVendor ? (isAr ? "تعديل بيانات مورد" : "Edit Vendor") : isAr ? "إضافة مورد جديد" : "Add Vendor"}
        onClose={() => setVendorModalOpen(false)}
        onSubmit={handleSaveVendor}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {!editingVendor && (
            <label className="space-y-1">
              <span className="font-bold">{isAr ? "كود المورد" : "Vendor Code"}</span>
              <input required value={vForm.vendor_code} onChange={(e) => setVForm({ ...vForm, vendor_code: e.target.value })} placeholder="VEND-001" className="w-full rounded-lg border px-3 py-2 font-mono" />
            </label>
          )}
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "العملة" : "Currency"}</span>
            <input required maxLength={3} value={vForm.currency_code} onChange={(e) => setVForm({ ...vForm, currency_code: e.target.value.toUpperCase() })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الاسم بالإنجليزية" : "English Name"}</span>
            <input required value={vForm.name_en} onChange={(e) => setVForm({ ...vForm, name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الاسم بالعربية" : "Arabic Name"}</span>
            <input required value={vForm.name_ar} onChange={(e) => setVForm({ ...vForm, name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الهاتف" : "Phone"}</span>
            <input value={vForm.phone} onChange={(e) => setVForm({ ...vForm, phone: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "البريد الإلكتروني" : "Email"}</span>
            <input type="email" value={vForm.email} onChange={(e) => setVForm({ ...vForm, email: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الرقم الضريبي" : "Tax ID"}</span>
            <input value={vForm.tax_id} onChange={(e) => setVForm({ ...vForm, tax_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "مهلة السداد (أيام)" : "Payment Terms (Days)"}</span>
            <input type="number" min={0} max={365} value={vForm.payment_terms_days} onChange={(e) => setVForm({ ...vForm, payment_terms_days: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deletingVendor)}
        isAr={isAr}
        itemLabel={deletingVendor ? `${deletingVendor.vendor_code} — ${isAr ? deletingVendor.name_ar : deletingVendor.name_en}` : ""}
        busy={busy}
        error={modalErr}
        onCancel={() => setDeletingVendor(null)}
        onConfirm={handleDeleteVendor}
      />

      {/* MODAL: New Vendor Bill */}
      <CrudModal
        open={billModalOpen}
        isAr={isAr}
        title={isAr ? "تسجيل فاتورة مورد جديدة" : "Create Vendor Purchase Bill"}
        onClose={() => setBillModalOpen(false)}
        onSubmit={handleCreateBill}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <label className="space-y-1 sm:col-span-2">
            <span className="font-bold">{isAr ? "المورد" : "Vendor"}</span>
            <select required value={bForm.vendor_id} onChange={(e) => setBForm({ ...bForm, vendor_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              <option value="">{isAr ? "اختر مورداً..." : "Select vendor..."}</option>
              {vendors.filter((v) => v.is_active).map((v) => (
                <option key={v.id} value={v.id}>{v.vendor_code} — {isAr ? v.name_ar : v.name_en}</option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "مرجع فاتورة المورد" : "Vendor Invoice Ref"}</span>
            <input required value={bForm.vendor_invoice_ref} onChange={(e) => setBForm({ ...bForm, vendor_invoice_ref: e.target.value })} placeholder="INV-2026-881" className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "حساب المصروف / الأصل" : "Expense / Asset GL"}</span>
            <select value={bForm.expense_gl_code} onChange={(e) => setBForm({ ...bForm, expense_gl_code: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              {glAccounts.map((a) => (
                <option key={a.code} value={a.code}>{a.code} — {isAr ? a.name_ar : a.name_en}</option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "تاريخ الفاتورة" : "Bill Date"}</span>
            <input type="date" required value={bForm.bill_date} onChange={(e) => setBForm({ ...bForm, bill_date: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "تاريخ الاستحقاق" : "Due Date"}</span>
            <input type="date" required value={bForm.due_date} onChange={(e) => setBForm({ ...bForm, due_date: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "المبلغ قبل الضريبة" : "Subtotal"}</span>
            <input type="number" step="0.01" min="0.01" required value={bForm.subtotal_amount} onChange={(e) => setBForm({ ...bForm, subtotal_amount: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الضريبة" : "Tax"}</span>
            <input type="number" step="0.01" min="0" value={bForm.tax_amount} onChange={(e) => setBForm({ ...bForm, tax_amount: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "مركز التكلفة (اختياري)" : "Cost Center (Optional)"}</span>
            <select value={bForm.cost_center_id} onChange={(e) => setBForm({ ...bForm, cost_center_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              <option value="">{isAr ? "عام / غير محدد" : "Unallocated"}</option>
              {costCenters.filter((c) => c.is_active).map((cc) => (
                <option key={cc.id} value={cc.id}>{cc.code} — {isAr ? cc.name_ar : cc.name_en}</option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الترحيل" : "Posting Mode"}</span>
            <select value={bForm.initial_status} onChange={(e) => setBForm({ ...bForm, initial_status: e.target.value as "DRAFT" | "POSTED" })} className="w-full rounded-lg border px-3 py-2">
              <option value="POSTED">{isAr ? "ترحيل فوري للأستاذ العام (POSTED)" : "Post Immediately to GL"}</option>
              <option value="DRAFT">{isAr ? "حفظ كمسودة للمراجعة (DRAFT)" : "Save as Draft"}</option>
            </select>
          </label>
        </div>
      </CrudModal>

      {/* MODAL: Pay Vendor Bill */}
      <CrudModal
        open={Boolean(payingBill)}
        isAr={isAr}
        title={payingBill ? (isAr ? `سند صرف للفاتورة ${payingBill.bill_no}` : `Pay Bill ${payingBill.bill_no}`) : ""}
        subtitle={payingBill ? `${isAr ? "المتبقي" : "Remaining"}: ${fmt(payingBill.remaining_balance)} ${payingBill.currency_code}` : undefined}
        onClose={() => setPayingBill(null)}
        onSubmit={handlePayBill}
        submitLabelAr="ترحيل سند الصرف"
        submitLabelEn="Post Vendor Payment"
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "المبلغ المدفوع" : "Payment Amount"}</span>
            <input type="number" step="0.01" min="0.01" required value={pForm.amount} onChange={(e) => setPForm({ ...pForm, amount: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "طريقة الصرف" : "Payment Method"}</span>
            <select value={pForm.payment_method} onChange={(e) => setPForm({ ...pForm, payment_method: e.target.value as "BANK_TRANSFER" | "CASH" | "CHEQUE" })} className="w-full rounded-lg border px-3 py-2">
              <option value="BANK_TRANSFER">{isAr ? "تحويل بنكي (GL 1102)" : "Bank Transfer (GL 1102)"}</option>
              <option value="CASH">{isAr ? "نقداً من الصندوق (GL 1101)" : "Cash (GL 1101)"}</option>
              <option value="CHEQUE">{isAr ? "شيك (GL 1102)" : "Cheque (GL 1102)"}</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "تاريخ الصرف" : "Payment Date"}</span>
            <input type="date" required value={pForm.payment_date} onChange={(e) => setPForm({ ...pForm, payment_date: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "المرجع / رقم الحوالة" : "External Reference"}</span>
            <input value={pForm.external_reference} onChange={(e) => setPForm({ ...pForm, external_reference: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
        </div>
      </CrudModal>
    </div>
  );
}
