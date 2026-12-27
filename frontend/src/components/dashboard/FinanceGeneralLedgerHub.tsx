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

type GlTab = "coa" | "journals" | "statements" | "ledger" | "fx";
type StatementKind = "trial_balance" | "income_statement" | "balance_sheet" | "cash_flow" | "equity_changes";

interface CoaNode {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  account_type: "ASSET" | "LIABILITY" | "EQUITY" | "REVENUE" | "EXPENSE";
  normal_balance: "DEBIT" | "CREDIT";
  parent_id?: string | null;
  parent_code?: string | null;
  allow_posting: boolean;
  is_control_account: boolean;
  is_active: boolean;
  total_debit: number;
  total_credit: number;
  net_balance: number;
  journal_line_count: number;
  children?: CoaNode[];
}

interface CoaResponse {
  as_of_date: string;
  base_currency: string;
  total_accounts: number;
  tree: CoaNode[];
  accounts: CoaNode[];
}

interface JournalSummary {
  id: string;
  entry_no: string;
  campus_id: string;
  entry_date: string;
  reference_type: string;
  reference_id?: string | null;
  description: string;
  status: string;
  adjustment_type: string;
  reversed_entry_id?: string | null;
  created_by?: string | null;
  created_by_name_en?: string;
  created_by_name_ar?: string;
  approved_by?: string | null;
  rejection_reason?: string | null;
  line_count: number;
  total_debit: number;
  total_credit: number;
  currency_code: string;
  created_at?: string;
}

interface JournalLineDetail {
  id: string;
  account_code: string;
  account_name_en: string;
  account_name_ar: string;
  account_type: string;
  debit: number;
  credit: number;
  currency_code: string;
  fx_rate_used: number;
  base_currency_amount: number;
  cost_center_code?: string | null;
  cost_center_name_en?: string | null;
  cost_center_name_ar?: string | null;
}

interface JournalDetail extends JournalSummary {
  campus_name_en?: string;
  campus_name_ar?: string;
  approved_by_name_en?: string;
  approved_by_name_ar?: string;
  is_balanced: boolean;
  lines: JournalLineDetail[];
}

interface CostCenterOpt {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  is_active: boolean;
}

interface FxRateRow {
  id: string;
  base_currency: string;
  quote_currency: string;
  rate: number;
  effective_date: string;
  locked_at?: string | null;
  notes?: string | null;
}

interface CampusOpt {
  id: string;
  name_en?: string;
  name_ar?: string;
}

const fmtMoney = (n: number | undefined | null) =>
  Number(n ?? 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const STATUS_BADGES: Record<string, string> = {
  POSTED: "bg-emerald-100 text-emerald-800",
  DRAFT: "bg-slate-200 text-slate-700",
  PENDING_APPROVAL: "bg-amber-100 text-amber-800",
  REVERSED: "bg-indigo-100 text-indigo-800",
  REJECTED: "bg-rose-100 text-rose-800",
};

const TYPE_LABELS: Record<string, { ar: string; en: string; cls: string }> = {
  ASSET: { ar: "أصول", en: "ASSET", cls: "bg-blue-50 text-blue-700" },
  LIABILITY: { ar: "التزامات", en: "LIABILITY", cls: "bg-amber-50 text-amber-700" },
  EQUITY: { ar: "حقوق ملكية", en: "EQUITY", cls: "bg-purple-50 text-purple-700" },
  REVENUE: { ar: "إيرادات", en: "REVENUE", cls: "bg-emerald-50 text-emerald-700" },
  EXPENSE: { ar: "مصروفات", en: "EXPENSE", cls: "bg-rose-50 text-rose-700" },
};

export default function FinanceGeneralLedgerHub({
  activeCampusId = "",
}: {
  activeCampusId?: string;
}) {
  const { locale, isAr } = useLocale();
  const [tab, setTab] = useState<GlTab>("coa");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const [campuses, setCampuses] = useState<CampusOpt[]>([]);
  const [costCenters, setCostCenters] = useState<CostCenterOpt[]>([]);
  const effectiveCampusId = activeCampusId || campuses[0]?.id || "";

  // Tab 1: CoA
  const [coaData, setCoaData] = useState<CoaResponse | null>(null);
  const [coaSearch, setCoaSearch] = useState("");
  const [expandedCodes, setExpandedCodes] = useState<Record<string, boolean>>({
    "1000": true,
    "2000": true,
    "3000": true,
    "4000": true,
    "5000": true,
  });
  const [coaModalOpen, setCoaModalOpen] = useState(false);
  const [editingAcc, setEditingAcc] = useState<CoaNode | null>(null);
  const [coaForm, setCoaForm] = useState({
    parent_code: "5000",
    code: "",
    name_en: "",
    name_ar: "",
    is_active: true,
  });
  const [deletingAcc, setDeletingAcc] = useState<CoaNode | null>(null);

  // Tab 2: Journals
  const [journals, setJournals] = useState<JournalSummary[]>([]);
  const [jSearch, setJSearch] = useState("");
  const [jStatus, setJStatus] = useState("");
  const [jType, setJType] = useState("");
  const [jFrom, setJFrom] = useState("");
  const [jTo, setJTo] = useState("");
  const [selectedJournal, setSelectedJournal] = useState<JournalDetail | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);
  const [jeModalOpen, setJeModalOpen] = useState(false);
  const [jeForm, setJeForm] = useState({
    entry_date: new Date().toISOString().slice(0, 10),
    currency_code: "YER",
    adjustment_type: "STANDARD" as "STANDARD" | "OPENING_BALANCE" | "SYSTEM_ADJUSTMENT",
    submit_for_approval: true,
    description: "",
  });
  const [jeLines, setJeLines] = useState<Array<{ account_code: string; debit: string; credit: string; cost_center_id: string }>>([
    { account_code: "5300", debit: "", credit: "", cost_center_id: "" },
    { account_code: "5400", debit: "", credit: "", cost_center_id: "" },
  ]);
  const [actionModal, setActionModal] = useState<{
    kind: "reject" | "reverse";
    entry: JournalSummary;
    reason: string;
    date: string;
  } | null>(null);

  // Tab 3: Financial Statements
  const [stmtKind, setStmtKind] = useState<StatementKind>("trial_balance");
  const todayStr = useMemo(() => new Date().toISOString().slice(0, 10), []);
  const yearStartStr = useMemo(() => `${new Date().getFullYear()}-01-01`, []);
  const [stmtStart, setStmtStart] = useState(yearStartStr);
  const [stmtEnd, setStmtEnd] = useState(todayStr);
  const [includeZero, setIncludeZero] = useState(false);
  const [comparePrior, setComparePrior] = useState(false);
  const [stmtCostCenter, setStmtCostCenter] = useState("");
  const [stmtData, setStmtData] = useState<Record<string, unknown> | null>(null);

  // Tab 4: Account Ledger
  const [ledgerCode, setLedgerCode] = useState("1101");
  const [ledgerStart, setLedgerStart] = useState(yearStartStr);
  const [ledgerEnd, setLedgerEnd] = useState(todayStr);
  const [ledgerData, setLedgerData] = useState<Record<string, unknown> | null>(null);

  // Tab 5: FX Rates
  const [fxRates, setFxRates] = useState<FxRateRow[]>([]);
  const [fxModalOpen, setFxModalOpen] = useState(false);
  const [fxForm, setFxForm] = useState({
    base_currency: "YER",
    quote_currency: "USD",
    rate: "530.00",
    effective_date: todayStr,
    lock_immediately: true,
    notes: "",
  });

  useEffect(() => {
    Promise.all([
      clientApiFetch<CampusOpt[]>("/api/v1/sis/campuses", { locale }).catch(() => []),
      clientApiFetch<CostCenterOpt[]>("/api/v1/finance/cost-centers", { locale }).catch(() => []),
    ]).then(([cList, ccList]) => {
      if (Array.isArray(cList)) setCampuses(cList);
      if (Array.isArray(ccList)) setCostCenters(ccList);
    });
  }, [locale]);

  const loadCoa = useCallback(async () => {
    const qs = new URLSearchParams();
    if (activeCampusId) qs.set("campus_id", activeCampusId);
    const res = await clientApiFetch<CoaResponse>(`/api/v1/finance/coa${qs.toString() ? `?${qs}` : ""}`, { locale });
    setCoaData(res);
  }, [activeCampusId, locale]);

  const loadJournals = useCallback(async () => {
    const qs = new URLSearchParams();
    if (activeCampusId) qs.set("campus_id", activeCampusId);
    if (jStatus) qs.set("status", jStatus);
    if (jType) qs.set("entry_type", jType);
    if (jFrom) qs.set("date_from", jFrom);
    if (jTo) qs.set("date_to", jTo);
    if (jSearch.trim()) qs.set("search", jSearch.trim());
    qs.set("limit", "150");
    const res = await clientApiFetch<JournalSummary[]>(`/api/v1/finance/journals?${qs}`, { locale });
    setJournals(Array.isArray(res) ? res : []);
  }, [activeCampusId, jFrom, jSearch, jStatus, jTo, jType, locale]);

  const loadStatement = useCallback(async () => {
    const qs = new URLSearchParams();
    if (activeCampusId) qs.set("campus_id", activeCampusId);
    let url = "";
    if (stmtKind === "trial_balance") {
      if (stmtStart) qs.set("start_date", stmtStart);
      if (stmtEnd) qs.set("end_date", stmtEnd);
      qs.set("include_zero_balances", String(includeZero));
      url = `/api/v1/finance/reports/trial-balance?${qs}`;
    } else if (stmtKind === "income_statement") {
      qs.set("start_date", stmtStart);
      qs.set("end_date", stmtEnd);
      qs.set("compare_prior_period", String(comparePrior));
      if (stmtCostCenter) qs.set("cost_center_id", stmtCostCenter);
      url = `/api/v1/finance/reports/income-statement?${qs}`;
    } else if (stmtKind === "balance_sheet") {
      if (stmtEnd) qs.set("as_of_date", stmtEnd);
      url = `/api/v1/finance/reports/balance-sheet?${qs}`;
    } else if (stmtKind === "cash_flow") {
      qs.set("start_date", stmtStart);
      qs.set("end_date", stmtEnd);
      url = `/api/v1/finance/reports/cash-flow?${qs}`;
    } else {
      qs.set("start_date", stmtStart);
      qs.set("end_date", stmtEnd);
      url = `/api/v1/finance/reports/equity-changes?${qs}`;
    }
    const res = await clientApiFetch<Record<string, unknown>>(url, { locale });
    setStmtData(res);
  }, [activeCampusId, comparePrior, includeZero, locale, stmtCostCenter, stmtEnd, stmtKind, stmtStart]);

  const loadLedger = useCallback(async () => {
    if (!ledgerCode) return;
    const qs = new URLSearchParams({ account_code: ledgerCode });
    if (ledgerStart) qs.set("start_date", ledgerStart);
    if (ledgerEnd) qs.set("end_date", ledgerEnd);
    if (activeCampusId) qs.set("campus_id", activeCampusId);
    const res = await clientApiFetch<Record<string, unknown>>(`/api/v1/finance/reports/account-ledger?${qs}`, { locale });
    setLedgerData(res);
  }, [activeCampusId, ledgerCode, ledgerEnd, ledgerStart, locale]);

  const loadFx = useCallback(async () => {
    const res = await clientApiFetch<FxRateRow[]>("/api/v1/finance/fx-rates", { locale });
    setFxRates(Array.isArray(res) ? res : []);
  }, [locale]);

  const refreshActiveTab = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      if (tab === "coa") {
        await loadCoa();
      } else if (tab === "journals") {
        await Promise.all([loadJournals(), coaData ? Promise.resolve() : loadCoa()]);
      } else if (tab === "statements") {
        await loadStatement();
      } else if (tab === "ledger") {
        await Promise.all([loadLedger(), coaData ? Promise.resolve() : loadCoa()]);
      } else if (tab === "fx") {
        await loadFx();
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load General Ledger data.");
    } finally {
      setLoading(false);
    }
  }, [coaData, loadCoa, loadFx, loadJournals, loadLedger, loadStatement, tab]);

  useEffect(() => {
    refreshActiveTab();
  }, [refreshActiveTab]);

  const headerAccounts = useMemo(
    () => (coaData?.accounts || []).filter((a) => !a.allow_posting),
    [coaData],
  );
  const postingAccounts = useMemo(
    () => (coaData?.accounts || []).filter((a) => a.allow_posting && a.is_active),
    [coaData],
  );

  // CoA CRUD handlers
  async function handleSaveCoa(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      if (editingAcc) {
        await clientApiFetch(`/api/v1/finance/coa/${editingAcc.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: coaForm.name_en.trim(),
            name_ar: coaForm.name_ar.trim(),
            is_active: coaForm.is_active,
          }),
        });
        setNotice(isAr ? `تم تحديث الحساب ${editingAcc.code}.` : `Updated account ${editingAcc.code}.`);
      } else {
        const parent = headerAccounts.find((h) => h.code === coaForm.parent_code);
        await clientApiFetch("/api/v1/finance/coa", {
          method: "POST",
          locale,
          body: JSON.stringify({
            code: coaForm.code.trim().toUpperCase(),
            name_en: coaForm.name_en.trim(),
            name_ar: coaForm.name_ar.trim(),
            account_type: parent?.account_type || "EXPENSE",
            parent_code: coaForm.parent_code,
          }),
        });
        setNotice(isAr ? `تم إنشاء الحساب ${coaForm.code.trim().toUpperCase()} بنجاح.` : `Created GL account ${coaForm.code.trim().toUpperCase()}.`);
      }
      setCoaModalOpen(false);
      await loadCoa();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save GL account.");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleActive(acc: CoaNode) {
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      await clientApiFetch(`/api/v1/finance/coa/${acc.id}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ is_active: !acc.is_active }),
      });
      setNotice(
        isAr
          ? `تم ${acc.is_active ? "تعطيل" : "تفعيل"} الحساب ${acc.code}.`
          : `${acc.is_active ? "Deactivated" : "Activated"} account ${acc.code}.`,
      );
      await loadCoa();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update account status.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteCoa() {
    if (!deletingAcc) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch(`/api/v1/finance/coa/${deletingAcc.id}`, { method: "DELETE", locale });
      setDeletingAcc(null);
      setNotice(isAr ? `تم حذف الحساب ${deletingAcc.code}.` : `Deleted GL account ${deletingAcc.code}.`);
      await loadCoa();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to delete account.");
    } finally {
      setBusy(false);
    }
  }

  // Journal handlers
  async function openJournalDetail(entryId: string) {
    setErrorMsg(null);
    try {
      const det = await clientApiFetch<JournalDetail>(`/api/v1/finance/journals/${entryId}`, { locale });
      setSelectedJournal(det);
      setDetailOpen(true);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load journal lines.");
    }
  }

  const jeTotals = useMemo(() => {
    let dr = 0;
    let cr = 0;
    let validLines = 0;
    for (const ln of jeLines) {
      const d = Number(ln.debit) || 0;
      const c = Number(ln.credit) || 0;
      dr += d;
      cr += c;
      if (ln.account_code && ((d > 0 && c === 0) || (c > 0 && d === 0))) {
        validLines += 1;
      }
    }
    const drRounded = Math.round(dr * 100) / 100;
    const crRounded = Math.round(cr * 100) / 100;
    const diff = Math.round((drRounded - crRounded) * 100) / 100;
    const isBalanced = drRounded > 0 && diff === 0 && validLines >= 2 && validLines === jeLines.length;
    return { dr: drRounded, cr: crRounded, diff, isBalanced };
  }, [jeLines]);

  async function handleCreateManualJournal(e: React.FormEvent) {
    e.preventDefault();
    if (!jeTotals.isBalanced || !effectiveCampusId) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ entry_no: string; status: string }>("/api/v1/finance/journals", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: effectiveCampusId,
          entry_date: jeForm.entry_date,
          currency_code: jeForm.currency_code,
          adjustment_type: jeForm.adjustment_type,
          submit_for_approval: jeForm.submit_for_approval,
          description: jeForm.description.trim(),
          lines: jeLines.map((ln) => ({
            account_code: ln.account_code,
            debit: Number(ln.debit) || 0,
            credit: Number(ln.credit) || 0,
            cost_center_id: ln.cost_center_id || null,
          })),
        }),
      });
      setJeModalOpen(false);
      setNotice(
        isAr
          ? `تم إنشاء القيد اليدوي ${res.entry_no} (${res.status}). يتطلب اعتماد مستخدم آخر (فصل المهام).`
          : `Manual journal ${res.entry_no} created (${res.status}). Requires second-user SoD approval to post.`,
      );
      await loadJournals();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create manual journal.");
    } finally {
      setBusy(false);
    }
  }

  async function handleJournalAction(entryId: string, action: "submit" | "approve") {
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ entry_no: string; status: string }>(
        `/api/v1/finance/journals/${entryId}/${action}`,
        { method: "POST", locale },
      );
      setNotice(isAr ? `تم تنفيذ العملية على القيد ${res.entry_no} (${res.status}).` : `Journal ${res.entry_no} -> ${res.status}.`);
      await loadJournals();
      if (detailOpen && selectedJournal?.id === entryId) {
        await openJournalDetail(entryId);
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : `Journal ${action} failed.`);
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmRejectOrReverse(e: React.FormEvent) {
    e.preventDefault();
    if (!actionModal) return;
    setBusy(true);
    setModalErr(null);
    try {
      if (actionModal.kind === "reject") {
        await clientApiFetch(`/api/v1/finance/journals/${actionModal.entry.id}/reject`, {
          method: "POST",
          locale,
          body: JSON.stringify({ reason: actionModal.reason.trim() }),
        });
        setNotice(isAr ? `تم رفض القيد ${actionModal.entry.entry_no}.` : `Rejected journal ${actionModal.entry.entry_no}.`);
      } else {
        await clientApiFetch(`/api/v1/finance/journals/${actionModal.entry.id}/reverse`, {
          method: "POST",
          locale,
          body: JSON.stringify({ reversal_date: actionModal.date, reason: actionModal.reason.trim() }),
        });
        setNotice(isAr ? `تم إنشاء قيد عكسي للقيد ${actionModal.entry.entry_no}.` : `Reversed journal ${actionModal.entry.entry_no}.`);
      }
      setActionModal(null);
      setDetailOpen(false);
      await loadJournals();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Journal operation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveFx(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/fx-rates", {
        method: "POST",
        locale,
        body: JSON.stringify({
          base_currency: fxForm.base_currency.trim().toUpperCase(),
          quote_currency: fxForm.quote_currency.trim().toUpperCase(),
          rate: Number(fxForm.rate),
          effective_date: fxForm.effective_date,
          lock_immediately: fxForm.lock_immediately,
          notes: fxForm.notes.trim() || null,
        }),
      });
      setFxModalOpen(false);
      setNotice(isAr ? "تم حفظ سعر الصرف بنجاح." : "FX rate saved successfully.");
      await loadFx();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save FX rate.");
    } finally {
      setBusy(false);
    }
  }

  function statementExportUrl(fmt: "csv" | "pdf") {
    const qs = new URLSearchParams({ format: fmt });
    if (activeCampusId) qs.set("campus_id", activeCampusId);
    if (stmtKind === "trial_balance") {
      if (stmtStart) qs.set("start_date", stmtStart);
      if (stmtEnd) qs.set("end_date", stmtEnd);
      qs.set("include_zero_balances", String(includeZero));
      return `/api/v1/finance/reports/trial-balance/export?${qs}`;
    }
    if (stmtKind === "income_statement") {
      qs.set("start_date", stmtStart);
      qs.set("end_date", stmtEnd);
      qs.set("compare_prior_period", String(comparePrior));
      if (stmtCostCenter) qs.set("cost_center_id", stmtCostCenter);
      return `/api/v1/finance/reports/income-statement/export?${qs}`;
    }
    if (stmtKind === "balance_sheet") {
      if (stmtEnd) qs.set("as_of_date", stmtEnd);
      return `/api/v1/finance/reports/balance-sheet/export?${qs}`;
    }
    if (stmtKind === "cash_flow") {
      qs.set("start_date", stmtStart);
      qs.set("end_date", stmtEnd);
      return `/api/v1/finance/reports/cash-flow/export?${qs}`;
    }
    qs.set("start_date", stmtStart);
    qs.set("end_date", stmtEnd);
    return `/api/v1/finance/reports/equity-changes/export?${qs}`;
  }

  function ledgerExportUrl(fmt: "csv" | "pdf") {
    const qs = new URLSearchParams({ format: fmt, account_code: ledgerCode });
    if (ledgerStart) qs.set("start_date", ledgerStart);
    if (ledgerEnd) qs.set("end_date", ledgerEnd);
    if (activeCampusId) qs.set("campus_id", activeCampusId);
    return `/api/v1/finance/reports/account-ledger/export?${qs}`;
  }

  const renderCoaRows = (nodes: CoaNode[], depth = 0): React.ReactNode => {
    const q = coaSearch.trim().toLowerCase();
    return nodes.map((node) => {
      const hasKids = (node.children?.length ?? 0) > 0;
      const isExpanded = expandedCodes[node.code] ?? true;
      const matchesSelf =
        !q ||
        node.code.toLowerCase().includes(q) ||
        node.name_en.toLowerCase().includes(q) ||
        node.name_ar.toLowerCase().includes(q);
      const matchingKids = (node.children || []).filter(
        (c) =>
          !q ||
          c.code.toLowerCase().includes(q) ||
          c.name_en.toLowerCase().includes(q) ||
          c.name_ar.toLowerCase().includes(q),
      );
      if (q && !matchesSelf && matchingKids.length === 0) return null;

      const tMeta = TYPE_LABELS[node.account_type] || { ar: node.account_type, en: node.account_type, cls: "bg-slate-100 text-slate-700" };
      return (
        <React.Fragment key={node.id}>
          <tr className={`${!node.allow_posting ? "bg-slate-50/90 font-bold dark:bg-slate-800/50" : ""} ${!node.is_active ? "opacity-55" : ""}`}>
            <td className="px-3 py-2 font-mono">
              <div className="flex items-center gap-1.5" style={{ paddingInlineStart: `${depth * 18}px` }}>
                {hasKids ? (
                  <button
                    type="button"
                    onClick={() => setExpandedCodes((prev) => ({ ...prev, [node.code]: !isExpanded }))}
                    className="h-5 w-5 rounded border border-slate-300 text-[10px] font-bold hover:bg-slate-200"
                  >
                    {isExpanded ? "−" : "+"}
                  </button>
                ) : (
                  <span className="inline-block w-5 text-center text-slate-300">•</span>
                )}
                <span className="font-bold text-indigo-700 dark:text-indigo-400">{node.code}</span>
              </div>
            </td>
            <td className="px-3 py-2">
              <div className="font-semibold">{isAr ? node.name_ar : node.name_en}</div>
              <div className="text-[10px] text-slate-500">{isAr ? node.name_en : node.name_ar}</div>
            </td>
            <td className="px-3 py-2">
              <div className="flex flex-wrap gap-1">
                <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${tMeta.cls}`}>
                  {isAr ? tMeta.ar : tMeta.en}
                </span>
                {!node.allow_posting && (
                  <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-bold text-white">
                    {isAr ? "رئيسي" : "Header"}
                  </span>
                )}
                {node.is_control_account && (
                  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
                    {isAr ? "حساب تحكم" : "Control"}
                  </span>
                )}
                {!node.is_active && (
                  <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                    {isAr ? "معطل" : "Inactive"}
                  </span>
                )}
              </div>
            </td>
            <td className="px-3 py-2 font-mono text-[11px]">{node.normal_balance}</td>
            <td className="px-3 py-2 font-mono">{fmtMoney(node.total_debit)}</td>
            <td className="px-3 py-2 font-mono">{fmtMoney(node.total_credit)}</td>
            <td className={`px-3 py-2 font-mono font-bold ${node.net_balance < 0 ? "text-rose-700" : "text-slate-900 dark:text-white"}`}>
              {fmtMoney(node.net_balance)}
            </td>
            <td className="px-3 py-2">
              <div className="flex flex-wrap gap-1">
                {node.allow_posting && (
                  <button
                    type="button"
                    onClick={() => {
                      setLedgerCode(node.code);
                      setTab("ledger");
                    }}
                    className="rounded border border-indigo-200 px-2 py-0.5 text-[10px] font-semibold text-indigo-700 hover:bg-indigo-50"
                  >
                    {isAr ? "الأستاذ" : "Ledger"}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setEditingAcc(node);
                    setModalErr(null);
                    setCoaForm({
                      parent_code: node.parent_code || "5000",
                      code: node.code,
                      name_en: node.name_en,
                      name_ar: node.name_ar,
                      is_active: node.is_active,
                    });
                    setCoaModalOpen(true);
                  }}
                  className="rounded border px-2 py-0.5 text-[10px] font-semibold hover:bg-slate-100"
                >
                  {isAr ? "تعديل" : "Edit"}
                </button>
                {node.allow_posting && !node.is_control_account && (
                  <>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleToggleActive(node)}
                      className="rounded border px-2 py-0.5 text-[10px] font-semibold hover:bg-slate-100"
                    >
                      {node.is_active ? (isAr ? "تعطيل" : "Disable") : isAr ? "تفعيل" : "Enable"}
                    </button>
                    {node.journal_line_count === 0 && (
                      <button
                        type="button"
                        onClick={() => {
                          setModalErr(null);
                          setDeletingAcc(node);
                        }}
                        className="rounded border border-rose-200 px-2 py-0.5 text-[10px] font-semibold text-rose-700 hover:bg-rose-50"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    )}
                  </>
                )}
              </div>
            </td>
          </tr>
          {hasKids && (isExpanded || Boolean(q)) && renderCoaRows(node.children || [], depth + 1)}
        </React.Fragment>
      );
    });
  };

  const tabs: Array<{ id: GlTab; ar: string; en: string }> = [
    { id: "coa", ar: "دليل الحسابات (CoA)", en: "Chart of Accounts" },
    { id: "journals", ar: "القيود اليومية (Journals)", en: "Journal Entries" },
    { id: "statements", ar: "القوائم المالية (Financial Statements)", en: "Financial Statements" },
    { id: "ledger", ar: "دفتر الأستاذ وكشف الحساب (Account Ledger)", en: "Account Ledger" },
    { id: "fx", ar: "العملات وأسعار الصرف (FX Rates)", en: "FX Rates" },
  ];

  const journalSel = useBulkSelection(journals, (j) => j.id);
  const [jeBulkBusy, setJeBulkBusy] = useState(false);

  async function handleBulkJournalAction(action: "SUBMIT" | "APPROVE" | "REJECT") {
    if (journalSel.selectedCount === 0) return;
    let reason: string | undefined;
    if (action === "REJECT") {
      const promptMsg = isAr ? "سبب رفض القيود المحددة (4 أحرف على الأقل):" : "Rejection reason (min 4 chars):";
      const val = window.prompt(promptMsg);
      if (!val || val.trim().length < 4) return;
      reason = val.trim();
    }
    setJeBulkBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{
        succeeded_count: number;
        failed_count: number;
        results: Array<{ entry_no?: string; ok: boolean; error?: string }>;
      }>("/api/v1/finance/journals/bulk-action", {
        method: "POST",
        locale,
        body: JSON.stringify({ entry_ids: journalSel.selectedIds, action, reason }),
      });
      const failedMsgs = res.results
        .filter((r) => !r.ok && r.error)
        .slice(0, 3)
        .map((r) => `${r.entry_no || "JE"}: ${r.error}`)
        .join(" | ");
      if (res.succeeded_count > 0) {
        setNotice(
          isAr
            ? `تم تنفيذ (${action}): نجح ${res.succeeded_count}، تعذر ${res.failed_count}${failedMsgs ? ` (${failedMsgs})` : ""}`
            : `Bulk journal (${action}): ${res.succeeded_count} succeeded, ${res.failed_count} failed${failedMsgs ? ` (${failedMsgs})` : ""}`,
        );
      } else if (failedMsgs) {
        setErrorMsg(failedMsgs);
      }
      journalSel.clearSelection();
      await refreshActiveTab();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Bulk journal action failed.");
    } finally {
      setJeBulkBusy(false);
    }
  }

  return (
    <div className="space-y-4 text-xs">
      {/* Tabs */}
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
              tab === t.id
                ? "bg-indigo-600 text-white shadow-xs"
                : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
            }`}
          >
            {isAr ? t.ar : t.en}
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

      {/* TAB 1: Chart of Accounts */}
      {tab === "coa" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "شجرة دليل الحسابات والأرصدة الحية" : "Hierarchical Chart of Accounts & Live Balances"}
            subtitle={
              coaData
                ? `${coaData.as_of_date} · ${coaData.base_currency} · ${coaData.total_accounts} ${isAr ? "حساب" : "accounts"}`
                : undefined
            }
            totalCount={coaData?.total_accounts}
            search={coaSearch}
            onSearchChange={setCoaSearch}
            addLabelAr="إضافة حساب فرعي"
            addLabelEn="Add Leaf Account"
            onAdd={() => {
              setEditingAcc(null);
              setModalErr(null);
              setCoaForm({ parent_code: "5000", code: "", name_en: "", name_ar: "", is_active: true });
              setCoaModalOpen(true);
            }}
            onRefresh={refreshActiveTab}
            refreshing={loading}
            bulkModuleKey="coa_accounts"
            bulkCampusId={effectiveCampusId}
            onBulkComplete={refreshActiveTab}
          />
          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            {!coaData || coaData.tree.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا توجد حسابات"
                titleEn="No accounts loaded"
                descAr="أضف حساباً جديداً أو حدّث البيانات."
                descEn="Add a leaf account or refresh."
              />
            ) : (
              <table className="w-full text-start">
                <thead className="bg-slate-50 text-[11px] dark:bg-slate-800">
                  <tr>
                    <th className="px-3 py-2.5">{isAr ? "الكود" : "Code"}</th>
                    <th className="px-3 py-2.5">{isAr ? "اسم الحساب" : "Account Name"}</th>
                    <th className="px-3 py-2.5">{isAr ? "التصنيف والخصائص" : "Type & Flags"}</th>
                    <th className="px-3 py-2.5">{isAr ? "الطبيعة" : "Normal"}</th>
                    <th className="px-3 py-2.5">{isAr ? "مدين" : "Debit"}</th>
                    <th className="px-3 py-2.5">{isAr ? "دائن" : "Credit"}</th>
                    <th className="px-3 py-2.5">{isAr ? "الرصيد الصافي" : "Net Balance"}</th>
                    <th className="px-3 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">{renderCoaRows(coaData.tree)}</tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: Journal Entries */}
      {tab === "journals" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "دفتر القيود اليومية واعتماد فصل المهام (SoD)" : "General Ledger Journals & SoD Workflow"}
            totalCount={journals.length}
            search={jSearch}
            onSearchChange={setJSearch}
            searchPlaceholderAr="بحث برقم القيد أو البيان..."
            searchPlaceholderEn="Search by entry no or description..."
            filterValue={jStatus}
            onFilterChange={setJStatus}
            filterOptions={[
              { value: "", labelAr: "كل الحالات", labelEn: "All Statuses" },
              { value: "POSTED", labelAr: "مرحّل (POSTED)", labelEn: "POSTED" },
              { value: "PENDING_APPROVAL", labelAr: "بانتظار الاعتماد", labelEn: "PENDING_APPROVAL" },
              { value: "DRAFT", labelAr: "مسودة (DRAFT)", labelEn: "DRAFT" },
              { value: "REVERSED", labelAr: "معكوس (REVERSED)", labelEn: "REVERSED" },
              { value: "REJECTED", labelAr: "مرفوض (REJECTED)", labelEn: "REJECTED" },
            ]}
            addLabelAr="إنشاء قيد يومية يدوي"
            addLabelEn="New Manual Journal"
            onAdd={() => {
              setModalErr(null);
              setJeForm({
                entry_date: todayStr,
                currency_code: coaData?.base_currency || "YER",
                adjustment_type: "STANDARD",
                submit_for_approval: true,
                description: "",
              });
              setJeLines([
                { account_code: "5300", debit: "", credit: "", cost_center_id: "" },
                { account_code: "5400", debit: "", credit: "", cost_center_id: "" },
              ]);
              setJeModalOpen(true);
            }}
            onRefresh={refreshActiveTab}
            refreshing={loading}
            bulkModuleKey="journal_entries"
            bulkCampusId={effectiveCampusId}
            onBulkComplete={refreshActiveTab}
            extraActions={
              <div className="flex flex-wrap items-center gap-1.5">
                <select
                  value={jType}
                  onChange={(e) => setJType(e.target.value)}
                  className="rounded-lg border px-2 py-1.5 text-xs dark:bg-slate-950"
                >
                  <option value="">{isAr ? "كل المصادر" : "All Sources"}</option>
                  {["MANUAL", "INVOICE", "PAYMENT", "AP_BILL", "AP_PAYMENT", "FIXED_ASSET", "DEPRECIATION", "PAYROLL", "BANK_TRANSFER", "EQUITY", "CLOSING", "REVERSAL"].map((rt) => (
                    <option key={rt} value={rt}>{rt}</option>
                  ))}
                </select>
                <input type="date" value={jFrom} onChange={(e) => setJFrom(e.target.value)} className="rounded-lg border px-2 py-1 text-xs font-mono dark:bg-slate-950" />
                <input type="date" value={jTo} onChange={(e) => setJTo(e.target.value)} className="rounded-lg border px-2 py-1 text-xs font-mono dark:bg-slate-950" />
              </div>
            }
          />

          <BulkActionBar
            isAr={isAr}
            selectedCount={journalSel.selectedCount}
            totalMatchingCount={journals.length}
            onSelectAllMatching={() => journalSel.selectAllMatching(journals.map((j) => j.id))}
            onClear={journalSel.clearSelection}
            busy={jeBulkBusy}
            onExportXlsx={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/journal_entries", {
                locale,
                body: { format: "XLSX", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "journal_entries.xlsx",
              }).catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"))
            }
            onExportCsv={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/journal_entries", {
                locale,
                body: { format: "CSV", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "journal_entries.csv",
              }).catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"))
            }
            onPrintPdfPack={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/journal_entries", {
                locale,
                body: { format: "PDF", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "journal_entries.pdf",
              }).catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"))
            }
            workflowActions={[
              {
                id: "je-submit",
                labelAr: "إرسال للاعتماد (SUBMIT)",
                labelEn: "Bulk Submit",
                icon: "↗",
                tone: "primary",
                onClick: () => void handleBulkJournalAction("SUBMIT"),
              },
              {
                id: "je-approve",
                labelAr: "اعتماد وترحيل (SoD)",
                labelEn: "Bulk Approve (SoD)",
                icon: "✓",
                tone: "emerald",
                onClick: () => void handleBulkJournalAction("APPROVE"),
              },
              {
                id: "je-reject",
                labelAr: "رفض جماعي (SoD)",
                labelEn: "Bulk Reject (SoD)",
                icon: "✕",
                tone: "rose",
                onClick: () => void handleBulkJournalAction("REJECT"),
              },
            ]}
          />

          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            {journals.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا توجد قيود مطابقة"
                titleEn="No matching journal entries"
                descAr="جرّب تغيير الفلاتر أو أنشئ قيداً يدوياً متوازناً."
                descEn="Adjust filters or create a balanced manual journal."
              />
            ) : (
              <table className="w-full text-start">
                <thead className="bg-slate-50 text-[11px] dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-2.5">
                      <input type="checkbox" checked={journalSel.allVisibleSelected} onChange={journalSel.selectAllVisible} />
                    </th>
                    <th className="px-3 py-2.5">{isAr ? "رقم القيد" : "Entry No"}</th>
                    <th className="px-3 py-2.5">{isAr ? "التاريخ" : "Date"}</th>
                    <th className="px-3 py-2.5">{isAr ? "المصدر" : "Source"}</th>
                    <th className="px-3 py-2.5">{isAr ? "البيان" : "Description"}</th>
                    <th className="px-3 py-2.5">{isAr ? "مدين" : "Debit"}</th>
                    <th className="px-3 py-2.5">{isAr ? "دائن" : "Credit"}</th>
                    <th className="px-3 py-2.5">{isAr ? "الحالة" : "Status"}</th>
                    <th className="px-3 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {journals.map((j) => (
                    <tr key={j.id} className={`hover:bg-slate-50/70 dark:hover:bg-slate-800/40 ${journalSel.isSelected(j.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}`}>
                      <td className="px-3 py-2">
                        <input type="checkbox" checked={journalSel.isSelected(j.id)} onChange={() => journalSel.toggleOne(j.id)} />
                      </td>
                      <td className="px-3 py-2 font-mono font-bold text-indigo-700 dark:text-indigo-400">
                        <button type="button" onClick={() => openJournalDetail(j.id)} className="hover:underline">
                          {j.entry_no}
                        </button>
                      </td>
                      <td className="px-3 py-2 font-mono">{j.entry_date}</td>
                      <td className="px-3 py-2 font-mono text-[11px]">{j.reference_type}</td>
                      <td className="max-w-xs truncate px-3 py-2">{j.description}</td>
                      <td className="px-3 py-2 font-mono font-semibold">{fmtMoney(j.total_debit)}</td>
                      <td className="px-3 py-2 font-mono font-semibold">{fmtMoney(j.total_credit)}</td>
                      <td className="px-3 py-2">
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${STATUS_BADGES[j.status] || "bg-slate-100 text-slate-700"}`}>
                          {j.status}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap gap-1">
                          <button
                            type="button"
                            onClick={() => openJournalDetail(j.id)}
                            className="rounded border px-2 py-0.5 text-[10px] font-semibold hover:bg-slate-100"
                          >
                            {isAr ? "تفاصيل" : "Lines"}
                          </button>
                          {j.status === "DRAFT" && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleJournalAction(j.id, "submit")}
                              className="rounded bg-amber-600 px-2 py-0.5 text-[10px] font-bold text-white"
                            >
                              {isAr ? "تقديم" : "Submit"}
                            </button>
                          )}
                          {j.status === "PENDING_APPROVAL" && (
                            <>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleJournalAction(j.id, "approve")}
                                className="rounded bg-emerald-600 px-2 py-0.5 text-[10px] font-bold text-white"
                              >
                                {isAr ? "اعتماد" : "Approve"}
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => {
                                  setModalErr(null);
                                  setActionModal({ kind: "reject", entry: j, reason: "", date: todayStr });
                                }}
                                className="rounded bg-rose-600 px-2 py-0.5 text-[10px] font-bold text-white"
                              >
                                {isAr ? "رفض" : "Reject"}
                              </button>
                            </>
                          )}
                          {j.status === "POSTED" && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => {
                                setModalErr(null);
                                setActionModal({ kind: "reverse", entry: j, reason: "", date: todayStr });
                              }}
                              className="rounded border border-rose-300 px-2 py-0.5 text-[10px] font-bold text-rose-700 hover:bg-rose-50"
                            >
                              {isAr ? "عكس القيد" : "Reverse"}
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

      {/* TAB 3: Financial Statements */}
      {tab === "statements" && (
        <div className="space-y-4">
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    ["trial_balance", "ميزان المراجعة", "Trial Balance"],
                    ["income_statement", "قائمة الدخل (P&L)", "Income Statement"],
                    ["balance_sheet", "الميزانية العمومية", "Balance Sheet"],
                    ["cash_flow", "التدفقات النقدية", "Cash Flow"],
                    ["equity_changes", "التغير في حقوق الملكية", "Changes in Equity"],
                  ] as Array<[StatementKind, string, string]>
                ).map(([k, ar, en]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setStmtKind(k)}
                    className={`rounded-lg px-3 py-1.5 font-bold ${
                      stmtKind === k ? "bg-slate-900 text-white dark:bg-indigo-600" : "border hover:bg-slate-50"
                    }`}
                  >
                    {isAr ? ar : en}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <a
                  href={statementExportUrl("csv")}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-lg border px-3 py-1.5 font-bold hover:bg-slate-50"
                >
                  {isAr ? "تصدير CSV" : "Export CSV"}
                </a>
                <a
                  href={statementExportUrl("pdf")}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700"
                >
                  {isAr ? "طباعة PDF" : "Print PDF"}
                </a>
              </div>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-3 border-t pt-3 dark:border-white/10">
              {stmtKind !== "balance_sheet" && (
                <label className="flex items-center gap-1.5 font-semibold">
                  <span>{isAr ? "من" : "From"}:</span>
                  <input type="date" value={stmtStart} onChange={(e) => setStmtStart(e.target.value)} className="rounded-lg border px-2 py-1 font-mono dark:bg-slate-950" />
                </label>
              )}
              <label className="flex items-center gap-1.5 font-semibold">
                <span>{stmtKind === "balance_sheet" ? (isAr ? "كما في تاريخ" : "As Of") : isAr ? "إلى" : "To"}:</span>
                <input type="date" value={stmtEnd} onChange={(e) => setStmtEnd(e.target.value)} className="rounded-lg border px-2 py-1 font-mono dark:bg-slate-950" />
              </label>
              {stmtKind === "trial_balance" && (
                <label className="flex items-center gap-1.5 font-semibold">
                  <input type="checkbox" checked={includeZero} onChange={(e) => setIncludeZero(e.target.checked)} />
                  <span>{isAr ? "تضمين الأرصدة الصفرية" : "Include zero balances"}</span>
                </label>
              )}
              {stmtKind === "income_statement" && (
                <>
                  <label className="flex items-center gap-1.5 font-semibold">
                    <input type="checkbox" checked={comparePrior} onChange={(e) => setComparePrior(e.target.checked)} />
                    <span>{isAr ? "مقارنة بالفترة السابقة" : "Compare prior period"}</span>
                  </label>
                  <select
                    value={stmtCostCenter}
                    onChange={(e) => setStmtCostCenter(e.target.value)}
                    className="rounded-lg border px-2 py-1 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "كل مراكز التكلفة" : "All Cost Centers"}</option>
                    {costCenters.map((cc) => (
                      <option key={cc.id} value={cc.id}>
                        {cc.code} — {isAr ? cc.name_ar : cc.name_en}
                      </option>
                    ))}
                  </select>
                </>
              )}
              <button
                type="button"
                onClick={refreshActiveTab}
                disabled={loading}
                className="rounded-lg border px-3 py-1.5 font-bold hover:bg-slate-100"
              >
                {isAr ? "تحديث التقرير" : "Run Report"}
              </button>
            </div>
          </div>

          {/* Render Active Financial Statement */}
          {stmtData && stmtKind === "trial_balance" && (
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="font-bold">
                  {isAr ? "ميزان المراجعة" : "Trial Balance"} · {String(stmtData.base_currency || "")}
                </div>
                <span
                  className={`rounded-full px-3 py-1 font-bold ${
                    stmtData.is_balanced ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"
                  }`}
                >
                  {stmtData.is_balanced ? (isAr ? "متوازن (مدين = دائن)" : "BALANCED (DR == CR)") : isAr ? "غير متوازن" : "IMBALANCED"}
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-start">
                  <thead className="bg-slate-50 dark:bg-slate-800">
                    <tr>
                      <th className="px-3 py-2">{isAr ? "الكود" : "Code"}</th>
                      <th className="px-3 py-2">{isAr ? "الحساب" : "Account"}</th>
                      <th className="px-3 py-2">{isAr ? "النوع" : "Type"}</th>
                      <th className="px-3 py-2">{isAr ? "إجمالي مدين" : "Total DR"}</th>
                      <th className="px-3 py-2">{isAr ? "إجمالي دائن" : "Total CR"}</th>
                      <th className="px-3 py-2">{isAr ? "صافي مدين" : "Net DR"}</th>
                      <th className="px-3 py-2">{isAr ? "صافي دائن" : "Net CR"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y font-mono dark:divide-white/5">
                    {((stmtData.accounts as Array<Record<string, unknown>>) || []).map((a) => (
                      <tr key={String(a.code)}>
                        <td className="px-3 py-1.5 font-bold text-indigo-700">{String(a.code)}</td>
                        <td className="px-3 py-1.5 font-sans">{isAr ? String(a.name_ar) : String(a.name_en)}</td>
                        <td className="px-3 py-1.5">{String(a.account_type)}</td>
                        <td className="px-3 py-1.5">{fmtMoney(Number(a.total_debit))}</td>
                        <td className="px-3 py-1.5">{fmtMoney(Number(a.total_credit))}</td>
                        <td className="px-3 py-1.5 font-bold">{fmtMoney(Number(a.net_debit))}</td>
                        <td className="px-3 py-1.5 font-bold">{fmtMoney(Number(a.net_credit))}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="bg-slate-100 font-mono font-bold dark:bg-slate-800">
                    <tr>
                      <td colSpan={3} className="px-3 py-2 font-sans">{isAr ? "الإجمالي العام" : "Grand Total"}</td>
                      <td className="px-3 py-2">{fmtMoney(Number(stmtData.total_debit))}</td>
                      <td className="px-3 py-2">{fmtMoney(Number(stmtData.total_credit))}</td>
                      <td className="px-3 py-2">{fmtMoney(Number(stmtData.total_net_debit))}</td>
                      <td className="px-3 py-2">{fmtMoney(Number(stmtData.total_net_credit))}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </div>
          )}

          {stmtData && stmtKind === "income_statement" && (
            <div className="space-y-3">
              <div className="grid gap-3 md:grid-cols-4">
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "إجمالي الإيرادات" : "Total Revenue"}</div>
                  <div className="mt-1 font-mono text-lg font-extrabold text-emerald-700">{fmtMoney(Number(stmtData.total_revenue))}</div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "إجمالي المصروفات" : "Total Expenses"}</div>
                  <div className="mt-1 font-mono text-lg font-extrabold text-rose-700">{fmtMoney(Number(stmtData.total_expense))}</div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "صافي الربح / الخسارة" : "Net Profit / (Loss)"}</div>
                  <div className={`mt-1 font-mono text-lg font-extrabold ${Number(stmtData.net_surplus) >= 0 ? "text-emerald-700" : "text-rose-700"}`}>
                    {fmtMoney(Number(stmtData.net_surplus))}
                  </div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "هامش صافي الربح" : "Net Margin %"}</div>
                  <div className="mt-1 font-mono text-lg font-extrabold text-indigo-700">{Number(stmtData.profit_margin_pct || 0).toFixed(1)}%</div>
                </div>
              </div>
              <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <table className="w-full text-start">
                  <thead className="bg-slate-50 dark:bg-slate-800">
                    <tr>
                      <th className="px-3 py-2">{isAr ? "الكود" : "Code"}</th>
                      <th className="px-3 py-2">{isAr ? "البند" : "Account"}</th>
                      <th className="px-3 py-2">{isAr ? "الفترة الحالية" : "Current Period"}</th>
                      {Boolean(stmtData.prior_period) && (
                        <>
                          <th className="px-3 py-2">{isAr ? "الفترة السابقة" : "Prior Period"}</th>
                          <th className="px-3 py-2">{isAr ? "الفرق" : "Variance"}</th>
                        </>
                      )}
                    </tr>
                  </thead>
                  <tbody className="divide-y font-mono dark:divide-white/5">
                    <tr className="bg-emerald-50/70 font-sans font-bold text-emerald-900"><td colSpan={stmtData.prior_period ? 5 : 3} className="px-3 py-1.5">{isAr ? "الإيرادات (Revenues)" : "Revenues"}</td></tr>
                    {((stmtData.revenues as Array<Record<string, unknown>>) || []).map((r) => (
                      <tr key={String(r.code)}>
                        <td className="px-3 py-1.5">{String(r.code)}</td>
                        <td className="px-3 py-1.5 font-sans">{isAr ? String(r.name_ar) : String(r.name_en)}</td>
                        <td className="px-3 py-1.5 font-bold">{fmtMoney(Number(r.amount))}</td>
                        {Boolean(stmtData.prior_period) && (
                          <>
                            <td className="px-3 py-1.5">{fmtMoney(Number(r.prior_amount))}</td>
                            <td className="px-3 py-1.5">{fmtMoney(Number(r.variance))}</td>
                          </>
                        )}
                      </tr>
                    ))}
                    <tr className="bg-rose-50/70 font-sans font-bold text-rose-900"><td colSpan={stmtData.prior_period ? 5 : 3} className="px-3 py-1.5">{isAr ? "المصروفات (Expenses)" : "Expenses"}</td></tr>
                    {((stmtData.expenses as Array<Record<string, unknown>>) || []).map((e) => (
                      <tr key={String(e.code)}>
                        <td className="px-3 py-1.5">{String(e.code)}</td>
                        <td className="px-3 py-1.5 font-sans">{isAr ? String(e.name_ar) : String(e.name_en)}</td>
                        <td className="px-3 py-1.5 font-bold">{fmtMoney(Number(e.amount))}</td>
                        {Boolean(stmtData.prior_period) && (
                          <>
                            <td className="px-3 py-1.5">{fmtMoney(Number(e.prior_amount))}</td>
                            <td className="px-3 py-1.5">{fmtMoney(Number(e.variance))}</td>
                          </>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {stmtData && stmtKind === "balance_sheet" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div>
                  <div className="text-sm font-bold">{isAr ? "الميزانية العمومية" : "Statement of Financial Position"}</div>
                  <div className="text-slate-500">
                    {isAr ? "الأصول" : "Assets"}: <b className="font-mono">{fmtMoney(Number(stmtData.total_assets))}</b> ·{" "}
                    {isAr ? "الالتزامات + حقوق الملكية" : "Liabilities + Equity"}: <b className="font-mono">{fmtMoney(Number(stmtData.total_liabilities_and_equity))}</b>
                  </div>
                </div>
                <span className={`rounded-full px-3 py-1 font-bold ${stmtData.is_balanced ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>
                  {stmtData.is_balanced
                    ? isAr ? "متوازنة (الأصول = الالتزامات + الملكية)" : "BALANCED (Assets == Liab + Equity)"
                    : `IMBALANCED Δ ${fmtMoney(Number(stmtData.balance_difference))}`}
                </span>
              </div>
              <div className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <h4 className="mb-2 font-bold text-blue-800">{isAr ? "الأصول (Assets)" : "Assets"}</h4>
                  <table className="w-full text-start font-mono">
                    <tbody className="divide-y dark:divide-white/5">
                      {((stmtData.assets as Array<Record<string, unknown>>) || []).map((a) => (
                        <tr key={String(a.code)}>
                          <td className="py-1.5">{String(a.code)}</td>
                          <td className="py-1.5 font-sans">{isAr ? String(a.name_ar) : String(a.name_en)}</td>
                          <td className="py-1.5 text-end font-bold">{fmtMoney(Number(a.net_balance))}</td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot className="border-t-2 font-bold">
                      <tr>
                        <td colSpan={2} className="py-2 font-sans">{isAr ? "إجمالي الأصول" : "Total Assets"}</td>
                        <td className="py-2 text-end text-blue-700">{fmtMoney(Number(stmtData.total_assets))}</td>
                      </tr>
                    </tfoot>
                  </table>
                </div>
                <div className="space-y-4">
                  <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                    <h4 className="mb-2 font-bold text-amber-800">{isAr ? "الالتزامات (Liabilities)" : "Liabilities"}</h4>
                    <table className="w-full text-start font-mono">
                      <tbody className="divide-y dark:divide-white/5">
                        {((stmtData.liabilities as Array<Record<string, unknown>>) || []).map((l) => (
                          <tr key={String(l.code)}>
                            <td className="py-1.5">{String(l.code)}</td>
                            <td className="py-1.5 font-sans">{isAr ? String(l.name_ar) : String(l.name_en)}</td>
                            <td className="py-1.5 text-end font-bold">{fmtMoney(Number(l.net_balance))}</td>
                          </tr>
                        ))}
                      </tbody>
                      <tfoot className="border-t font-bold">
                        <tr>
                          <td colSpan={2} className="py-2 font-sans">{isAr ? "إجمالي الالتزامات" : "Total Liabilities"}</td>
                          <td className="py-2 text-end">{fmtMoney(Number(stmtData.total_liabilities))}</td>
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                  <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                    <h4 className="mb-2 font-bold text-purple-800">{isAr ? "حقوق الملكية (Equity)" : "Equity"}</h4>
                    <table className="w-full text-start font-mono">
                      <tbody className="divide-y dark:divide-white/5">
                        {((stmtData.equity as Array<Record<string, unknown>>) || []).map((eq) => (
                          <tr key={String(eq.code)}>
                            <td className="py-1.5">{String(eq.code)}</td>
                            <td className="py-1.5 font-sans">{isAr ? String(eq.name_ar) : String(eq.name_en)}</td>
                            <td className="py-1.5 text-end font-bold">{fmtMoney(Number(eq.net_balance))}</td>
                          </tr>
                        ))}
                        <tr>
                          <td className="py-1.5">—</td>
                          <td className="py-1.5 font-sans italic">{isAr ? "صافي ربح/خسارة الفترة غير المقفل" : "Current Period Net Surplus/(Loss)"}</td>
                          <td className="py-1.5 text-end font-bold">{fmtMoney(Number(stmtData.current_period_net_surplus))}</td>
                        </tr>
                      </tbody>
                      <tfoot className="border-t-2 font-bold">
                        <tr>
                          <td colSpan={2} className="py-2 font-sans">{isAr ? "إجمالي الالتزامات وحقوق الملكية" : "Total Liabilities & Equity"}</td>
                          <td className="py-2 text-end text-purple-700">{fmtMoney(Number(stmtData.total_liabilities_and_equity))}</td>
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                </div>
              </div>
            </div>
          )}

          {stmtData && stmtKind === "cash_flow" && (
            <div className="space-y-3">
              <div className="grid gap-3 md:grid-cols-4">
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "النقد الافتتاحي" : "Opening Cash"}</div>
                  <div className="mt-1 font-mono text-base font-extrabold">{fmtMoney(Number(stmtData.opening_cash))}</div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "صافي التغير في النقد" : "Net Change in Cash"}</div>
                  <div className={`mt-1 font-mono text-base font-extrabold ${Number(stmtData.net_change_in_cash) >= 0 ? "text-emerald-700" : "text-rose-700"}`}>
                    {fmtMoney(Number(stmtData.net_change_in_cash))}
                  </div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "النقد الختامي" : "Closing Cash"}</div>
                  <div className="mt-1 font-mono text-base font-extrabold text-indigo-700">{fmtMoney(Number(stmtData.closing_cash))}</div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "مطابقة النقد" : "Reconciliation"}</div>
                  <div className={`mt-1 font-bold ${stmtData.is_reconciled ? "text-emerald-700" : "text-rose-700"}`}>
                    {stmtData.is_reconciled ? (isAr ? "متطابق 100%" : "Reconciled 100%") : "Mismatch"}
                  </div>
                </div>
              </div>
              {(["operating", "investing", "financing"] as const).map((secKey) => {
                const sec = (stmtData[secKey] as { items: Array<Record<string, unknown>>; total_inflows: number; total_outflows: number; net: number }) || { items: [], total_inflows: 0, total_outflows: 0, net: 0 };
                const title =
                  secKey === "operating"
                    ? isAr ? "الأنشطة التشغيلية (Operating Activities)" : "Operating Activities"
                    : secKey === "investing"
                      ? isAr ? "الأنشطة الاستثمارية (Investing Activities)" : "Investing Activities"
                      : isAr ? "الأنشطة التمويلية (Financing Activities)" : "Financing Activities";
                return (
                  <div key={secKey} className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                    <div className="mb-2 flex items-center justify-between font-bold">
                      <span>{title}</span>
                      <span className="font-mono">{fmtMoney(sec.net)}</span>
                    </div>
                    <table className="w-full text-start font-mono">
                      <thead className="bg-slate-50 font-sans dark:bg-slate-800">
                        <tr>
                          <th className="px-3 py-1.5">{isAr ? "البند" : "Category"}</th>
                          <th className="px-3 py-1.5">{isAr ? "تدفقات داخلة" : "Inflows"}</th>
                          <th className="px-3 py-1.5">{isAr ? "تدفقات خارجة" : "Outflows"}</th>
                          <th className="px-3 py-1.5">{isAr ? "الصافي" : "Net"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y dark:divide-white/5">
                        {sec.items.length === 0 ? (
                          <tr><td colSpan={4} className="px-3 py-2 font-sans text-slate-400">{isAr ? "لا توجد حركات في هذه الفترة" : "No movements in period"}</td></tr>
                        ) : (
                          sec.items.map((it, idx) => (
                            <tr key={idx}>
                              <td className="px-3 py-1.5 font-sans">{isAr ? String(it.label_ar) : String(it.label_en)}</td>
                              <td className="px-3 py-1.5 text-emerald-700">{fmtMoney(Number(it.inflows))}</td>
                              <td className="px-3 py-1.5 text-rose-700">{fmtMoney(Number(it.outflows))}</td>
                              <td className="px-3 py-1.5 font-bold">{fmtMoney(Number(it.net))}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                );
              })}
            </div>
          )}

          {stmtData && stmtKind === "equity_changes" && (
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="font-bold">{isAr ? "قائمة التغير في حقوق الملكية" : "Statement of Changes in Equity"}</div>
                <span className={`rounded-full px-3 py-1 font-bold ${stmtData.is_reconciled ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>
                  {stmtData.is_reconciled ? (isAr ? "متطابق مع الميزانية" : "Reconciled to Balance Sheet") : "Variance"}
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-start font-mono">
                  <thead className="bg-slate-50 font-sans dark:bg-slate-800">
                    <tr>
                      <th className="px-3 py-2">{isAr ? "الكود" : "Code"}</th>
                      <th className="px-3 py-2">{isAr ? "الحساب" : "Account"}</th>
                      <th className="px-3 py-2">{isAr ? "الافتتاحي" : "Opening"}</th>
                      <th className="px-3 py-2">{isAr ? "مساهمات" : "Contributions"}</th>
                      <th className="px-3 py-2">{isAr ? "توزيعات/سحوبات" : "Dividends/Draws"}</th>
                      <th className="px-3 py-2">{isAr ? "ترحيل الإقفال" : "Closing Trf"}</th>
                      <th className="px-3 py-2">{isAr ? "الختامي" : "Closing"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {((stmtData.accounts as Array<Record<string, unknown>>) || []).map((a) => (
                      <tr key={String(a.code)}>
                        <td className="px-3 py-1.5 font-bold text-indigo-700">{String(a.code)}</td>
                        <td className="px-3 py-1.5 font-sans">{isAr ? String(a.name_ar) : String(a.name_en)}</td>
                        <td className="px-3 py-1.5">{fmtMoney(Number(a.opening_balance))}</td>
                        <td className="px-3 py-1.5 text-emerald-700">{fmtMoney(Number(a.contributions))}</td>
                        <td className="px-3 py-1.5 text-rose-700">{fmtMoney(Number(a.dividends_withdrawals))}</td>
                        <td className="px-3 py-1.5">{fmtMoney(Number(a.closing_transfers))}</td>
                        <td className="px-3 py-1.5 font-bold">{fmtMoney(Number(a.closing_balance))}</td>
                      </tr>
                    ))}
                    <tr className="bg-slate-50/70">
                      <td className="px-3 py-1.5">—</td>
                      <td className="px-3 py-1.5 font-sans italic">{isAr ? "صافي ربح/خسارة غير مقفل" : "Unclosed Net Income/(Loss)"}</td>
                      <td className="px-3 py-1.5">{fmtMoney(Number(stmtData.opening_unclosed_earnings))}</td>
                      <td className="px-3 py-1.5">0.00</td>
                      <td className="px-3 py-1.5">0.00</td>
                      <td className="px-3 py-1.5">{fmtMoney(Number(stmtData.period_net_income) - Number(stmtData.closing_transfers_to_retained_earnings))}</td>
                      <td className="px-3 py-1.5 font-bold">{fmtMoney(Number(stmtData.closing_unclosed_earnings))}</td>
                    </tr>
                  </tbody>
                  <tfoot className="bg-slate-100 font-bold dark:bg-slate-800">
                    <tr>
                      <td colSpan={2} className="px-3 py-2 font-sans">{isAr ? "إجمالي حقوق الملكية" : "Total Equity"}</td>
                      <td className="px-3 py-2">{fmtMoney(Number(stmtData.total_opening_equity))}</td>
                      <td className="px-3 py-2">{fmtMoney(Number(stmtData.total_contributions))}</td>
                      <td className="px-3 py-2">{fmtMoney(Number(stmtData.total_dividends_withdrawals))}</td>
                      <td className="px-3 py-2">{fmtMoney(Number(stmtData.period_net_income))}</td>
                      <td className="px-3 py-2 text-indigo-700">{fmtMoney(Number(stmtData.total_closing_equity))}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 4: Account Ledger */}
      {tab === "ledger" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={ledgerCode}
                onChange={(e) => setLedgerCode(e.target.value)}
                className="min-w-[260px] rounded-lg border px-3 py-1.5 font-semibold dark:bg-slate-950"
              >
                {postingAccounts.map((a) => (
                  <option key={a.id} value={a.code}>
                    {a.code} — {isAr ? a.name_ar : a.name_en}
                  </option>
                ))}
              </select>
              <input type="date" value={ledgerStart} onChange={(e) => setLedgerStart(e.target.value)} className="rounded-lg border px-2 py-1.5 font-mono dark:bg-slate-950" />
              <input type="date" value={ledgerEnd} onChange={(e) => setLedgerEnd(e.target.value)} className="rounded-lg border px-2 py-1.5 font-mono dark:bg-slate-950" />
              <button type="button" onClick={loadLedger} className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white">
                {isAr ? "عرض كشف الحساب" : "Load Ledger"}
              </button>
            </div>
            <div className="flex gap-2">
              <a href={ledgerExportUrl("csv")} target="_blank" rel="noreferrer" className="rounded-lg border px-3 py-1.5 font-bold hover:bg-slate-50">CSV</a>
              <a href={ledgerExportUrl("pdf")} target="_blank" rel="noreferrer" className="rounded-lg border border-indigo-200 px-3 py-1.5 font-bold text-indigo-700 hover:bg-indigo-50">PDF</a>
            </div>
          </div>

          {ledgerData && (
            <>
              <div className="grid gap-3 md:grid-cols-4">
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "الرصيد الافتتاحي" : "Opening Balance"}</div>
                  <div className="mt-1 font-mono text-base font-extrabold">{fmtMoney(Number(ledgerData.opening_balance))}</div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "حركات مدين" : "Period Debits"}</div>
                  <div className="mt-1 font-mono text-base font-extrabold text-blue-700">{fmtMoney(Number(ledgerData.period_debit))}</div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "حركات دائن" : "Period Credits"}</div>
                  <div className="mt-1 font-mono text-base font-extrabold text-amber-700">{fmtMoney(Number(ledgerData.period_credit))}</div>
                </div>
                <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                  <div className="text-slate-500">{isAr ? "الرصيد الختامي" : "Closing Balance"}</div>
                  <div className="mt-1 font-mono text-base font-extrabold text-indigo-700">{fmtMoney(Number(ledgerData.closing_balance))}</div>
                </div>
              </div>
              <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
                <table className="w-full text-start">
                  <thead className="bg-slate-50 dark:bg-slate-800">
                    <tr>
                      <th className="px-3 py-2">{isAr ? "التاريخ" : "Date"}</th>
                      <th className="px-3 py-2">{isAr ? "رقم القيد" : "Entry No"}</th>
                      <th className="px-3 py-2">{isAr ? "المصدر" : "Source"}</th>
                      <th className="px-3 py-2">{isAr ? "البيان" : "Description"}</th>
                      <th className="px-3 py-2">{isAr ? "مدين" : "Debit"}</th>
                      <th className="px-3 py-2">{isAr ? "دائن" : "Credit"}</th>
                      <th className="px-3 py-2">{isAr ? "الرصيد المتحرك" : "Running Balance"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y font-mono dark:divide-white/5">
                    {((ledgerData.entries as Array<Record<string, unknown>>) || []).map((e, i) => (
                      <tr key={i} className="hover:bg-slate-50">
                        <td className="px-3 py-1.5">{String(e.entry_date)}</td>
                        <td className="px-3 py-1.5 font-bold text-indigo-700">
                          <button type="button" onClick={() => openJournalDetail(String(e.journal_entry_id))} className="hover:underline">
                            {String(e.entry_no)}
                          </button>
                        </td>
                        <td className="px-3 py-1.5 text-[11px]">{String(e.reference_type)}</td>
                        <td className="px-3 py-1.5 font-sans">{String(e.description)}</td>
                        <td className="px-3 py-1.5">{fmtMoney(Number(e.base_debit))}</td>
                        <td className="px-3 py-1.5">{fmtMoney(Number(e.base_credit))}</td>
                        <td className="px-3 py-1.5 font-bold">{fmtMoney(Number(e.running_balance))}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 5: FX Rates */}
      {tab === "fx" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "أسعار الصرف المؤرخة (FX Rates)" : "Effective-Dated FX Rates"}
            subtitle={isAr ? "لا يتم استخدام أي سعر صرف افتراضي صامت؛ كل قيد بعملة أجنبية يعتمد السعر المقفل هنا." : "No silent fallback rates; every foreign-currency posting resolves its locked rate here."}
            totalCount={fxRates.length}
            addLabelAr="إضافة سعر صرف"
            addLabelEn="Add FX Rate"
            onAdd={() => {
              setModalErr(null);
              setFxForm({
                base_currency: coaData?.base_currency || "YER",
                quote_currency: "USD",
                rate: "530.00",
                effective_date: todayStr,
                lock_immediately: true,
                notes: "",
              });
              setFxModalOpen(true);
            }}
            onRefresh={loadFx}
            refreshing={loading}
          />
          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            {fxRates.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا توجد أسعار صرف مسجلة"
                titleEn="No FX rates recorded"
                descAr="أضف سعر الصرف الفعّال للعملات الأجنبية."
                descEn="Record an effective-dated exchange rate."
              />
            ) : (
              <table className="w-full text-start font-mono">
                <thead className="bg-slate-50 font-sans dark:bg-slate-800">
                  <tr>
                    <th className="px-3 py-2">{isAr ? "تاريخ السريان" : "Effective Date"}</th>
                    <th className="px-3 py-2">{isAr ? "الزوج" : "Pair"}</th>
                    <th className="px-3 py-2">{isAr ? "السعر" : "Rate"}</th>
                    <th className="px-3 py-2">{isAr ? "حالة القفل" : "Lock Status"}</th>
                    <th className="px-3 py-2">{isAr ? "ملاحظات" : "Notes"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {fxRates.map((fx) => (
                    <tr key={fx.id}>
                      <td className="px-3 py-2">{fx.effective_date}</td>
                      <td className="px-3 py-2 font-bold">1 {fx.quote_currency} = {fx.base_currency}</td>
                      <td className="px-3 py-2 font-bold text-indigo-700">{fx.rate.toFixed(4)}</td>
                      <td className="px-3 py-2 font-sans">
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${fx.locked_at ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>
                          {fx.locked_at ? (isAr ? "مقفل" : "LOCKED") : isAr ? "مفتوح" : "OPEN"}
                        </span>
                      </td>
                      <td className="px-3 py-2 font-sans text-slate-500">{fx.notes || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* MODAL: Add/Edit CoA Account */}
      <CrudModal
        open={coaModalOpen}
        isAr={isAr}
        title={editingAcc ? (isAr ? `تعديل الحساب ${editingAcc.code}` : `Edit Account ${editingAcc.code}`) : isAr ? "إضافة حساب فرعي جديد" : "Add Leaf GL Account"}
        onClose={() => setCoaModalOpen(false)}
        onSubmit={handleSaveCoa}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {!editingAcc ? (
            <>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "الحساب الرئيسي (الأب)" : "Parent Header"}</span>
                <select
                  value={coaForm.parent_code}
                  onChange={(e) => setCoaForm({ ...coaForm, parent_code: e.target.value })}
                  className="w-full rounded-lg border px-3 py-2"
                >
                  {headerAccounts.map((h) => (
                    <option key={h.id} value={h.code}>
                      {h.code} — {isAr ? h.name_ar : h.name_en} ({h.account_type})
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "رقم/كود الحساب" : "Account Code"}</span>
                <input
                  required
                  value={coaForm.code}
                  onChange={(e) => setCoaForm({ ...coaForm, code: e.target.value })}
                  placeholder="e.g. 5410"
                  className="w-full rounded-lg border px-3 py-2 font-mono"
                />
              </label>
            </>
          ) : (
            <div className="rounded-lg bg-slate-50 p-2.5 sm:col-span-2">
              <span className="font-mono font-bold">{editingAcc.code}</span> · {editingAcc.account_type} ({editingAcc.normal_balance})
            </div>
          )}
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الاسم بالإنجليزية" : "English Name"}</span>
            <input required value={coaForm.name_en} onChange={(e) => setCoaForm({ ...coaForm, name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الاسم بالعربية" : "Arabic Name"}</span>
            <input required value={coaForm.name_ar} onChange={(e) => setCoaForm({ ...coaForm, name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          {editingAcc && editingAcc.allow_posting && !editingAcc.is_control_account && (
            <label className="flex items-center gap-2 sm:col-span-2">
              <input type="checkbox" checked={coaForm.is_active} onChange={(e) => setCoaForm({ ...coaForm, is_active: e.target.checked })} />
              <span className="font-semibold">{isAr ? "الحساب نشط" : "Account Active"}</span>
            </label>
          )}
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deletingAcc)}
        isAr={isAr}
        itemLabel={deletingAcc ? `${deletingAcc.code} — ${isAr ? deletingAcc.name_ar : deletingAcc.name_en}` : ""}
        busy={busy}
        error={modalErr}
        onCancel={() => setDeletingAcc(null)}
        onConfirm={handleDeleteCoa}
      />

      {/* MODAL: Manual Balanced Journal Builder */}
      <CrudModal
        open={jeModalOpen}
        isAr={isAr}
        title={isAr ? "إنشاء قيد يومية يدوي متوازن" : "Balanced Manual Journal Builder"}
        subtitle={isAr ? "لا يُفعّل الحفظ إلا عند تساوي إجمالي المدين مع الدائن (> 0)." : "Submit stays disabled until Total Debit == Total Credit and > 0."}
        onClose={() => setJeModalOpen(false)}
        onSubmit={handleCreateManualJournal}
        submitLabelAr={jeForm.submit_for_approval ? "حفظ وتقديم للاعتماد" : "حفظ كمسودة"}
        submitLabelEn={jeForm.submit_for_approval ? "Save & Submit for Approval" : "Save as Draft"}
        busy={busy || !jeTotals.isBalanced}
        error={modalErr}
        maxWidthClass="max-w-3xl"
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="space-y-1">
              <span className="font-bold">{isAr ? "التاريخ" : "Entry Date"}</span>
              <input type="date" required value={jeForm.entry_date} onChange={(e) => setJeForm({ ...jeForm, entry_date: e.target.value })} className="w-full rounded-lg border px-2.5 py-1.5 font-mono" />
            </label>
            <label className="space-y-1">
              <span className="font-bold">{isAr ? "العملة" : "Currency"}</span>
              <input required maxLength={3} value={jeForm.currency_code} onChange={(e) => setJeForm({ ...jeForm, currency_code: e.target.value.toUpperCase() })} className="w-full rounded-lg border px-2.5 py-1.5 font-mono" />
            </label>
            <label className="space-y-1">
              <span className="font-bold">{isAr ? "نوع التسوية" : "Adjustment Type"}</span>
              <select value={jeForm.adjustment_type} onChange={(e) => setJeForm({ ...jeForm, adjustment_type: e.target.value as "STANDARD" | "OPENING_BALANCE" | "SYSTEM_ADJUSTMENT" })} className="w-full rounded-lg border px-2.5 py-1.5">
                <option value="STANDARD">STANDARD</option>
                <option value="OPENING_BALANCE">OPENING_BALANCE</option>
                <option value="SYSTEM_ADJUSTMENT">SYSTEM_ADJUSTMENT</option>
              </select>
            </label>
          </div>
          <label className="block space-y-1">
            <span className="font-bold">{isAr ? "البيان / الوصف" : "Description"}</span>
            <input required minLength={4} value={jeForm.description} onChange={(e) => setJeForm({ ...jeForm, description: e.target.value })} className="w-full rounded-lg border px-3 py-2" placeholder={isAr ? "وصف القيد المحاسبي..." : "Journal entry narration..."} />
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={jeForm.submit_for_approval} onChange={(e) => setJeForm({ ...jeForm, submit_for_approval: e.target.checked })} />
            <span className="font-semibold">{isAr ? "تقديم فوري للاعتماد (PENDING_APPROVAL)" : "Submit immediately for SoD approval"}</span>
          </label>

          <div className="space-y-2 rounded-xl border p-3">
            <div className="flex items-center justify-between">
              <span className="font-bold">{isAr ? "سطور القيد" : "Journal Lines"}</span>
              <button
                type="button"
                onClick={() => setJeLines([...jeLines, { account_code: "5300", debit: "", credit: "", cost_center_id: "" }])}
                className="rounded-lg border px-2.5 py-1 font-bold text-indigo-700 hover:bg-indigo-50"
              >
                + {isAr ? "إضافة سطر" : "Add Line"}
              </button>
            </div>
            {jeLines.map((ln, idx) => (
              <div key={idx} className="grid items-center gap-2 sm:grid-cols-12">
                <select
                  value={ln.account_code}
                  onChange={(e) => {
                    const copy = [...jeLines];
                    copy[idx] = { ...ln, account_code: e.target.value };
                    setJeLines(copy);
                  }}
                  className="rounded-lg border px-2 py-1.5 sm:col-span-4"
                >
                  {postingAccounts.map((a) => (
                    <option key={a.id} value={a.code}>
                      {a.code} — {isAr ? a.name_ar : a.name_en}
                    </option>
                  ))}
                </select>
                <select
                  value={ln.cost_center_id}
                  onChange={(e) => {
                    const copy = [...jeLines];
                    copy[idx] = { ...ln, cost_center_id: e.target.value };
                    setJeLines(copy);
                  }}
                  className="rounded-lg border px-2 py-1.5 sm:col-span-3"
                >
                  <option value="">{isAr ? "بدون مركز تكلفة" : "No Cost Center"}</option>
                  {costCenters.filter((c) => c.is_active).map((cc) => (
                    <option key={cc.id} value={cc.id}>{cc.code}</option>
                  ))}
                </select>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  placeholder={isAr ? "مدين" : "Debit"}
                  value={ln.debit}
                  onChange={(e) => {
                    const copy = [...jeLines];
                    copy[idx] = { ...ln, debit: e.target.value, credit: e.target.value ? "" : ln.credit };
                    setJeLines(copy);
                  }}
                  className="rounded-lg border px-2 py-1.5 font-mono sm:col-span-2"
                />
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  placeholder={isAr ? "دائن" : "Credit"}
                  value={ln.credit}
                  onChange={(e) => {
                    const copy = [...jeLines];
                    copy[idx] = { ...ln, credit: e.target.value, debit: e.target.value ? "" : ln.debit };
                    setJeLines(copy);
                  }}
                  className="rounded-lg border px-2 py-1.5 font-mono sm:col-span-2"
                />
                <button
                  type="button"
                  disabled={jeLines.length <= 2}
                  onClick={() => setJeLines(jeLines.filter((_, i) => i !== idx))}
                  className="rounded border px-2 py-1.5 text-rose-700 disabled:opacity-40 sm:col-span-1"
                >
                  ✕
                </button>
              </div>
            ))}

            {/* Live DR vs CR indicator */}
            <div className={`mt-2 flex flex-wrap items-center justify-between rounded-lg px-3 py-2 font-mono font-bold ${jeTotals.isBalanced ? "bg-emerald-50 text-emerald-900" : "bg-amber-50 text-amber-900"}`}>
              <span>{isAr ? "إجمالي المدين" : "Total DR"}: {fmtMoney(jeTotals.dr)}</span>
              <span>{isAr ? "إجمالي الدائن" : "Total CR"}: {fmtMoney(jeTotals.cr)}</span>
              <span>
                {jeTotals.isBalanced
                  ? isAr ? "✓ القيد متوازن وجاهز للحفظ" : "✓ Balanced (DR == CR)"
                  : `${isAr ? "الفرق" : "Diff"}: ${fmtMoney(jeTotals.diff)}`}
              </span>
            </div>
          </div>
        </div>
      </CrudModal>

      {/* MODAL: Journal Entry Detail Drawer */}
      <CrudModal
        open={detailOpen && Boolean(selectedJournal)}
        isAr={isAr}
        title={selectedJournal ? `${selectedJournal.entry_no} (${selectedJournal.status})` : ""}
        subtitle={selectedJournal ? `${selectedJournal.entry_date} · ${selectedJournal.reference_type} · ${selectedJournal.description}` : undefined}
        onClose={() => setDetailOpen(false)}
        maxWidthClass="max-w-3xl"
      >
        {selectedJournal && (
          <div className="space-y-3 text-xs">
            <div className="grid gap-2 rounded-lg bg-slate-50 p-3 sm:grid-cols-3">
              <div><span className="text-slate-500">{isAr ? "المُعِد" : "Prepared by"}:</span> <b>{isAr ? selectedJournal.created_by_name_ar || selectedJournal.created_by_name_en : selectedJournal.created_by_name_en || "System"}</b></div>
              <div><span className="text-slate-500">{isAr ? "المُعتمد" : "Approved by"}:</span> <b>{isAr ? selectedJournal.approved_by_name_ar || selectedJournal.approved_by_name_en || "—" : selectedJournal.approved_by_name_en || "—"}</b></div>
              <div><span className="text-slate-500">{isAr ? "التوازن" : "Balance"}:</span> <b className="text-emerald-700">{selectedJournal.is_balanced ? "OK (DR == CR)" : "IMBALANCED"}</b></div>
            </div>
            <table className="w-full text-start font-mono">
              <thead className="bg-slate-100 font-sans">
                <tr>
                  <th className="px-3 py-2">{isAr ? "الحساب" : "Account"}</th>
                  <th className="px-3 py-2">{isAr ? "مركز التكلفة" : "Cost Center"}</th>
                  <th className="px-3 py-2">{isAr ? "مدين" : "Debit"}</th>
                  <th className="px-3 py-2">{isAr ? "دائن" : "Credit"}</th>
                  <th className="px-3 py-2">{isAr ? "الأساس" : "Base Amt"}</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {selectedJournal.lines.map((ln) => (
                  <tr key={ln.id}>
                    <td className="px-3 py-1.5 font-sans">
                      <span className="font-mono font-bold text-indigo-700">{ln.account_code}</span> — {isAr ? ln.account_name_ar : ln.account_name_en}
                    </td>
                    <td className="px-3 py-1.5">{ln.cost_center_code || "—"}</td>
                    <td className="px-3 py-1.5">{fmtMoney(ln.debit)}</td>
                    <td className="px-3 py-1.5">{fmtMoney(ln.credit)}</td>
                    <td className="px-3 py-1.5 font-bold">{fmtMoney(ln.base_currency_amount)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="bg-slate-50 font-bold">
                <tr>
                  <td colSpan={2} className="px-3 py-2 font-sans">{isAr ? "الإجمالي" : "Total"}</td>
                  <td className="px-3 py-2">{fmtMoney(selectedJournal.total_debit)}</td>
                  <td className="px-3 py-2">{fmtMoney(selectedJournal.total_credit)}</td>
                  <td className="px-3 py-2" />
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </CrudModal>

      {/* MODAL: Reject or Reverse Journal */}
      <CrudModal
        open={Boolean(actionModal)}
        isAr={isAr}
        title={
          actionModal?.kind === "reject"
            ? isAr ? `رفض القيد ${actionModal.entry.entry_no}` : `Reject Journal ${actionModal.entry.entry_no}`
            : isAr ? `عكس القيد ${actionModal?.entry.entry_no}` : `Reverse Journal ${actionModal?.entry.entry_no}`
        }
        onClose={() => setActionModal(null)}
        onSubmit={handleConfirmRejectOrReverse}
        submitLabelAr={actionModal?.kind === "reject" ? "تأكيد الرفض" : "إنشاء القيد العكسي"}
        submitLabelEn={actionModal?.kind === "reject" ? "Confirm Rejection" : "Post Reversal Entry"}
        busy={busy}
        error={modalErr}
      >
        {actionModal && (
          <div className="space-y-3 text-xs">
            {actionModal.kind === "reverse" && (
              <label className="block space-y-1">
                <span className="font-bold">{isAr ? "تاريخ القيد العكسي" : "Reversal Date"}</span>
                <input
                  type="date"
                  required
                  value={actionModal.date}
                  onChange={(e) => setActionModal({ ...actionModal, date: e.target.value })}
                  className="w-full rounded-lg border px-3 py-2 font-mono"
                />
              </label>
            )}
            <label className="block space-y-1">
              <span className="font-bold">{isAr ? "السبب (إلزامي للتدقيق)" : "Reason (Audit Trail)"}</span>
              <textarea
                required
                minLength={4}
                rows={3}
                value={actionModal.reason}
                onChange={(e) => setActionModal({ ...actionModal, reason: e.target.value })}
                className="w-full rounded-lg border px-3 py-2"
              />
            </label>
          </div>
        )}
      </CrudModal>

      {/* MODAL: Add FX Rate */}
      <CrudModal
        open={fxModalOpen}
        isAr={isAr}
        title={isAr ? "إضافة / تحديث سعر صرف" : "Record Effective-Dated FX Rate"}
        onClose={() => setFxModalOpen(false)}
        onSubmit={handleSaveFx}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "عملة الأساس" : "Base Currency"}</span>
            <input required maxLength={3} value={fxForm.base_currency} onChange={(e) => setFxForm({ ...fxForm, base_currency: e.target.value.toUpperCase() })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "العملة الأجنبية" : "Quote Currency"}</span>
            <input required maxLength={3} value={fxForm.quote_currency} onChange={(e) => setFxForm({ ...fxForm, quote_currency: e.target.value.toUpperCase() })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "السعر (وحدات أساس لكل 1 عملة أجنبية)" : "Rate (Base per 1 Quote)"}</span>
            <input type="number" step="0.0001" min="0.0001" required value={fxForm.rate} onChange={(e) => setFxForm({ ...fxForm, rate: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "تاريخ السريان" : "Effective Date"}</span>
            <input type="date" required value={fxForm.effective_date} onChange={(e) => setFxForm({ ...fxForm, effective_date: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="font-bold">{isAr ? "ملاحظات" : "Notes"}</span>
            <input value={fxForm.notes} onChange={(e) => setFxForm({ ...fxForm, notes: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="flex items-center gap-2 sm:col-span-2">
            <input type="checkbox" checked={fxForm.lock_immediately} onChange={(e) => setFxForm({ ...fxForm, lock_immediately: e.target.checked })} />
            <span className="font-semibold">{isAr ? "قفل السعر فوراً للاستخدام في القيود" : "Lock rate immediately for GL posting"}</span>
          </label>
        </div>
      </CrudModal>
    </div>
  );
}
