"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { CrudEmptyState, CrudModal, CrudToolbar } from "@/components/shared/CrudPrimitives";

interface BankAccountRow {
  id: string;
  account_code: string;
  name_en: string;
  name_ar: string;
  account_kind: string;
  gl_account_code: string;
  currency_code: string;
  bank_name?: string | null;
  iban_or_account_no?: string | null;
  book_balance: number;
  is_active: boolean;
}

interface BankTransferRow {
  id: string;
  transfer_no: string;
  transfer_date: string;
  from_code: string;
  to_code: string;
  amount: number;
  currency_code: string;
  target_amount: number;
  target_currency_code: string;
  status: string;
}

interface ChequeRow {
  id: string;
  cheque_no: string;
  direction: string;
  bank_code: string;
  counterparty_name: string;
  maturity_date: string;
  amount: number;
  currency_code: string;
  status: string;
}

interface PettyCashFundRow {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  custodian_name: string;
  gl_account_code: string;
  imprest_limit: number;
  current_balance: number;
  currency_code: string;
}

interface StatementRow {
  id: string;
  bank_account_id: string;
  bank_code: string;
  statement_ref: string;
  period_start: string;
  period_end: string;
  closing_balance: number;
  total_lines: number;
  matched_lines: number;
}

interface ReconciliationRow {
  id: string;
  bank_code: string;
  statement_ref: string;
  as_of_date: string;
  book_balance: number;
  statement_balance: number;
  adjusted_bank_balance: number;
  difference: number;
  status: string;
}

export default function FinanceCashBankPanel({ campusId }: { campusId: string }) {
  const { locale, isAr } = useLocale();
  const [subTab, setSubTab] = useState<"accounts" | "transfers" | "cheques" | "petty_cash" | "reconciliation">("accounts");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const [accounts, setAccounts] = useState<BankAccountRow[]>([]);
  const [transfers, setTransfers] = useState<BankTransferRow[]>([]);
  const [cheques, setCheques] = useState<ChequeRow[]>([]);
  const [funds, setFunds] = useState<PettyCashFundRow[]>([]);
  const [statements, setStatements] = useState<StatementRow[]>([]);
  const [recons, setRecons] = useState<ReconciliationRow[]>([]);

  // Modals
  const [acctModal, setAcctModal] = useState(false);
  const [acctForm, setAcctForm] = useState({
    account_code: "",
    name_en: "",
    name_ar: "",
    account_kind: "BANK",
    currency_code: "USD",
    bank_name: "",
    iban_or_account_no: "",
  });

  const [trfModal, setTrfModal] = useState(false);
  const [trfForm, setTrfForm] = useState({
    from_bank_account_id: "",
    to_bank_account_id: "",
    amount: "",
    reference_no: "",
    notes: "",
  });

  const [chqModal, setChqModal] = useState(false);
  const [chqForm, setChqForm] = useState({
    bank_account_id: "",
    cheque_no: "",
    direction: "RECEIVED" as "RECEIVED" | "ISSUED",
    counterparty_name: "",
    maturity_date: new Date().toISOString().slice(0, 10),
    amount: "",
    currency_code: "USD",
  });

  const [fundModal, setFundModal] = useState(false);
  const [fundForm, setFundForm] = useState({
    code: "",
    name_en: "",
    name_ar: "",
    custodian_name: "",
    imprest_limit: "500",
    initial_amount: "500",
    currency_code: "USD",
  });

  const [voucherModal, setVoucherModal] = useState(false);
  const [voucherForm, setVoucherForm] = useState({
    fund_id: "",
    voucher_type: "EXPENSE" as "EXPENSE" | "REPLENISHMENT",
    amount: "",
    expense_gl_code: "5300",
    source_bank_account_id: "",
    description: "",
  });

  const [stmtModal, setStmtModal] = useState(false);
  const [stmtForm, setStmtForm] = useState({
    bank_account_id: "",
    statement_ref: "",
    period_start: new Date().toISOString().slice(0, 8) + "01",
    period_end: new Date().toISOString().slice(0, 10),
    opening_balance: "0",
    closing_balance: "0",
    csv_content: "date,description,reference,debit,credit,balance\n",
  });

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    const cq = campusId ? `?campus_id=${encodeURIComponent(campusId)}` : "";
    try {
      const [ac, tr, ch, fn, st, rc] = await Promise.all([
        clientApiFetch<BankAccountRow[]>(`/api/v1/finance/cash-bank/accounts${cq}`, { locale }).catch(() => []),
        clientApiFetch<BankTransferRow[]>(`/api/v1/finance/cash-bank/transfers${cq}`, { locale }).catch(() => []),
        clientApiFetch<ChequeRow[]>(`/api/v1/finance/cash-bank/cheques${cq}`, { locale }).catch(() => []),
        clientApiFetch<PettyCashFundRow[]>(`/api/v1/finance/cash-bank/petty-cash/funds${cq}`, { locale }).catch(() => []),
        clientApiFetch<StatementRow[]>(`/api/v1/finance/cash-bank/statements${cq}`, { locale }).catch(() => []),
        clientApiFetch<ReconciliationRow[]>(`/api/v1/finance/cash-bank/reconciliations${cq}`, { locale }).catch(() => []),
      ]);
      setAccounts(Array.isArray(ac) ? ac : []);
      setTransfers(Array.isArray(tr) ? tr : []);
      setCheques(Array.isArray(ch) ? ch : []);
      setFunds(Array.isArray(fn) ? fn : []);
      setStatements(Array.isArray(st) ? st : []);
      setRecons(Array.isArray(rc) ? rc : []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load Cash & Bank data.");
    } finally {
      setLoading(false);
    }
  }, [campusId, locale]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleCreateAccount(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/cash-bank/accounts", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId,
          ...acctForm,
          account_code: acctForm.account_code.trim().toUpperCase(),
          currency_code: acctForm.currency_code.toUpperCase(),
        }),
      });
      setAcctModal(false);
      setNotice(isAr ? "تم إنشاء الحساب البنكي وربطه بحساب أستاذ فرعي مخصص." : "Bank/cash account created with 1-to-1 GL sub-account.");
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create bank account.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateTransfer(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/cash-bank/transfers", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId,
          from_bank_account_id: trfForm.from_bank_account_id,
          to_bank_account_id: trfForm.to_bank_account_id,
          amount: Number(trfForm.amount),
          reference_no: trfForm.reference_no.trim() || null,
          notes: trfForm.notes.trim() || null,
        }),
      });
      setTrfModal(false);
      setNotice(isAr ? "تم تنفيذ التحويل البنكي وترحيل قيده المتوازن." : "Inter-account bank transfer posted to GL.");
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Transfer failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateCheque(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/cash-bank/cheques", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId,
          ...chqForm,
          amount: Number(chqForm.amount),
        }),
      });
      setChqModal(false);
      setNotice(isAr ? "تم تسجيل الشيك بنجاح." : "Cheque registered successfully.");
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Cheque creation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleChequeAction(id: string, action: "deposit" | "clear" | "bounce") {
    setErrorMsg(null);
    setNotice(null);
    try {
      await clientApiFetch(`/api/v1/finance/cash-bank/cheques/${id}/${action}`, {
        method: "POST",
        locale,
        body: JSON.stringify({}),
      });
      setNotice(isAr ? `تم تحديث حالة الشيك (${action}) وترحيل القيد المحاسبي.` : `Cheque ${action} completed and posted to GL.`);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : `Cheque ${action} failed.`);
    }
  }

  async function handleCreateFund(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/cash-bank/petty-cash/funds", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId,
          code: fundForm.code.trim().toUpperCase(),
          name_en: fundForm.name_en.trim(),
          name_ar: fundForm.name_ar.trim(),
          custodian_name: fundForm.custodian_name.trim(),
          imprest_limit: Number(fundForm.imprest_limit),
          initial_amount: Number(fundForm.initial_amount),
          currency_code: fundForm.currency_code.toUpperCase(),
        }),
      });
      setFundModal(false);
      setNotice(isAr ? "تم إنشاء صندوق المصروفات النثرية وترحيل التمويل." : "Petty cash imprest fund created.");
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create petty cash fund.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateVoucher(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/finance/cash-bank/petty-cash/vouchers", {
        method: "POST",
        locale,
        body: JSON.stringify({
          fund_id: voucherForm.fund_id,
          voucher_type: voucherForm.voucher_type,
          amount: Number(voucherForm.amount),
          expense_gl_code: voucherForm.voucher_type === "EXPENSE" ? voucherForm.expense_gl_code : null,
          source_bank_account_id: voucherForm.voucher_type === "REPLENISHMENT" && voucherForm.source_bank_account_id ? voucherForm.source_bank_account_id : null,
          description: voucherForm.description.trim(),
        }),
      });
      setVoucherModal(false);
      setNotice(isAr ? "تم ترحيل سند الصندوق النثري." : "Petty cash voucher posted to GL.");
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to post voucher.");
    } finally {
      setBusy(false);
    }
  }

  async function handleImportCsv(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ lines_imported: number; auto_matched: number }>("/api/v1/finance/cash-bank/statements/import-csv", {
        method: "POST",
        locale,
        body: JSON.stringify({
          bank_account_id: stmtForm.bank_account_id,
          statement_ref: stmtForm.statement_ref.trim(),
          period_start: stmtForm.period_start,
          period_end: stmtForm.period_end,
          opening_balance: Number(stmtForm.opening_balance),
          closing_balance: Number(stmtForm.closing_balance),
          csv_content: stmtForm.csv_content,
        }),
      });
      setStmtModal(false);
      setNotice(
        isAr
          ? `تم استيراد ${res.lines_imported} حركة بنكية ومطابقة ${res.auto_matched} تلقائياً.`
          : `Imported ${res.lines_imported} statement lines (${res.auto_matched} auto-matched with GL).`,
      );
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "CSV import failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSignOffRecon(stmt: StatementRow) {
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ status: string; difference: number }>("/api/v1/finance/cash-bank/reconciliations/sign-off", {
        method: "POST",
        locale,
        body: JSON.stringify({
          bank_account_id: stmt.bank_account_id,
          statement_id: stmt.id,
          outstanding_deposits: 0,
          outstanding_cheques: 0,
        }),
      });
      setNotice(
        isAr
          ? `نتيجة التسوية البنكية: ${res.status} (الفرق: ${res.difference.toFixed(2)})`
          : `Reconciliation result: ${res.status} (Difference: ${res.difference.toFixed(2)})`,
      );
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Reconciliation sign-off failed.");
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5">
        {(
          [
            ["accounts", "الحسابات البنكية والصناديق", "Bank & Cash Accounts"],
            ["transfers", "التحويلات بين الحسابات", "Transfers"],
            ["cheques", "الشيكات والمؤجلة PDC", "Cheques & PDCs"],
            ["petty_cash", "المصروفات النثرية", "Petty Cash"],
            ["reconciliation", "كشوف البنك والتسوية", "Statements & Recon"],
          ] as const
        ).map(([id, ar, en]) => (
          <button
            key={id}
            type="button"
            onClick={() => setSubTab(id)}
            className={`rounded-lg px-3 py-1.5 font-bold ${
              subTab === id ? "bg-slate-900 text-white dark:bg-indigo-600" : "border bg-white text-slate-700 dark:border-white/10 dark:bg-slate-900 dark:text-slate-200"
            }`}
          >
            {isAr ? ar : en}
          </button>
        ))}
      </div>

      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 font-semibold text-emerald-900">{notice}</div>}
      {errorMsg && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 font-semibold text-rose-800">{errorMsg}</div>}

      {subTab === "accounts" && (
        <div className="space-y-3">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "الحسابات البنكية والصناديق (1:1 مع دليل الحسابات)" : "Bank & Cash Accounts (1-to-1 Dedicated GL)"}
            totalCount={accounts.length}
            addLabelAr="إضافة حساب بنكي/صندوق"
            addLabelEn="Add Bank/Cash Account"
            onAdd={() => { setModalErr(null); setAcctModal(true); }}
            onRefresh={loadData}
            refreshing={loading}
          />
          {accounts.length === 0 ? (
            <CrudEmptyState isAr={isAr} titleAr="لا توجد حسابات بنكية مسجلة" titleEn="No bank/cash accounts yet" onAdd={() => setAcctModal(true)} />
          ) : (
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
              {accounts.map((a) => (
                <div key={a.id} className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-indigo-600">{a.account_code}</span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] dark:bg-slate-800">GL {a.gl_account_code}</span>
                  </div>
                  <div className="mt-1 text-sm font-bold">{isAr ? a.name_ar : a.name_en}</div>
                  <div className="text-slate-500">{a.account_kind} · {a.bank_name || "—"} {a.iban_or_account_no ? `· ${a.iban_or_account_no}` : ""}</div>
                  <div className="mt-3 font-mono text-base font-extrabold text-emerald-700">
                    {a.book_balance.toFixed(2)} {a.currency_code}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {subTab === "transfers" && (
        <div className="space-y-3">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "التحويلات البنكية والنقدية" : "Inter-Account Bank Transfers"}
            totalCount={transfers.length}
            addLabelAr="تحويل جديد"
            addLabelEn="New Transfer"
            onAdd={() => {
              setModalErr(null);
              setTrfForm({ from_bank_account_id: accounts[0]?.id || "", to_bank_account_id: accounts[1]?.id || "", amount: "", reference_no: "", notes: "" });
              setTrfModal(true);
            }}
            onRefresh={loadData}
          />
          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start">
              <thead className="border-b bg-slate-50 dark:bg-slate-800">
                <tr>
                  <th className="px-3 py-2">{isAr ? "الرقم" : "Transfer No"}</th>
                  <th className="px-3 py-2">{isAr ? "التاريخ" : "Date"}</th>
                  <th className="px-3 py-2">{isAr ? "من → إلى" : "From → To"}</th>
                  <th className="px-3 py-2">{isAr ? "المبلغ" : "Amount"}</th>
                  <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                </tr>
              </thead>
              <tbody className="divide-y font-mono dark:divide-white/5">
                {transfers.map((t) => (
                  <tr key={t.id}>
                    <td className="px-3 py-2 font-bold">{t.transfer_no}</td>
                    <td className="px-3 py-2">{t.transfer_date}</td>
                    <td className="px-3 py-2">{t.from_code} → {t.to_code}</td>
                    <td className="px-3 py-2 font-bold">{t.amount.toFixed(2)} {t.currency_code}</td>
                    <td className="px-3 py-2">{t.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {subTab === "cheques" && (
        <div className="space-y-3">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "سجل الشيكات والشيكات المؤجلة (PDC)" : "Cheques & Post-Dated Cheques (PDC)"}
            totalCount={cheques.length}
            addLabelAr="تسجيل شيك"
            addLabelEn="Register Cheque"
            onAdd={() => {
              setModalErr(null);
              setChqForm({ ...chqForm, bank_account_id: accounts[0]?.id || "" });
              setChqModal(true);
            }}
            onRefresh={loadData}
          />
          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start">
              <thead className="border-b bg-slate-50 dark:bg-slate-800">
                <tr>
                  <th className="px-3 py-2">{isAr ? "رقم الشيك" : "Cheque #"}</th>
                  <th className="px-3 py-2">{isAr ? "الاتجاه" : "Direction"}</th>
                  <th className="px-3 py-2">{isAr ? "الطرف" : "Counterparty"}</th>
                  <th className="px-3 py-2">{isAr ? "الاستحقاق" : "Maturity"}</th>
                  <th className="px-3 py-2">{isAr ? "المبلغ" : "Amount"}</th>
                  <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                  <th className="px-3 py-2">{isAr ? "إجراءات" : "Actions"}</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-white/5">
                {cheques.map((c) => (
                  <tr key={c.id}>
                    <td className="px-3 py-2 font-mono font-bold">{c.cheque_no}</td>
                    <td className="px-3 py-2 font-mono">{c.direction}</td>
                    <td className="px-3 py-2">{c.counterparty_name}</td>
                    <td className="px-3 py-2 font-mono">{c.maturity_date}</td>
                    <td className="px-3 py-2 font-mono font-bold">{c.amount.toFixed(2)} {c.currency_code}</td>
                    <td className="px-3 py-2 font-mono font-bold">{c.status}</td>
                    <td className="px-3 py-2">
                      <div className="flex gap-1">
                        {c.direction === "RECEIVED" && c.status === "RECEIVED" && (
                          <button type="button" onClick={() => handleChequeAction(c.id, "deposit")} className="rounded bg-indigo-600 px-2 py-1 text-white font-bold">{isAr ? "إيداع" : "Deposit"}</button>
                        )}
                        {((c.direction === "RECEIVED" && c.status === "DEPOSITED") || (c.direction === "ISSUED" && c.status === "ISSUED")) && (
                          <>
                            <button type="button" onClick={() => handleChequeAction(c.id, "clear")} className="rounded bg-emerald-600 px-2 py-1 text-white font-bold">{isAr ? "تحصيل/صرف" : "Clear"}</button>
                            <button type="button" onClick={() => handleChequeAction(c.id, "bounce")} className="rounded bg-rose-600 px-2 py-1 text-white font-bold">{isAr ? "مرتجع" : "Bounce"}</button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {subTab === "petty_cash" && (
        <div className="space-y-3">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "صناديق العهد والمصروفات النثرية" : "Petty Cash Imprest Funds & Vouchers"}
            totalCount={funds.length}
            addLabelAr="إنشاء صندوق نثري"
            addLabelEn="New Petty Cash Fund"
            onAdd={() => { setModalErr(null); setFundModal(true); }}
            extraActions={
              funds.length > 0 ? (
                <button
                  type="button"
                  onClick={() => {
                    setModalErr(null);
                    setVoucherForm({ ...voucherForm, fund_id: funds[0].id, source_bank_account_id: accounts[0]?.id || "" });
                    setVoucherModal(true);
                  }}
                  className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-bold text-indigo-700"
                >
                  {isAr ? "+ سند صرف / استعاضة" : "+ Expense / Replenish"}
                </button>
              ) : null
            }
            onRefresh={loadData}
          />
          <div className="grid gap-3 md:grid-cols-2">
            {funds.map((f) => (
              <div key={f.id} className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="font-mono font-bold text-indigo-600">{f.code} · GL {f.gl_account_code}</div>
                <div className="text-sm font-bold">{isAr ? f.name_ar : f.name_en}</div>
                <div className="text-slate-500">{isAr ? "أمين العهدة" : "Custodian"}: {f.custodian_name}</div>
                <div className="mt-2 font-mono font-bold">
                  {f.current_balance.toFixed(2)} / {f.imprest_limit.toFixed(2)} {f.currency_code}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {subTab === "reconciliation" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "استيراد كشوف البنك والتسوية البنكية" : "Bank Statements CSV Import & Reconciliation"}
            totalCount={statements.length}
            addLabelAr="استيراد كشف CSV"
            addLabelEn="Import CSV Statement"
            onAdd={() => {
              setModalErr(null);
              setStmtForm({ ...stmtForm, bank_account_id: accounts[0]?.id || "" });
              setStmtModal(true);
            }}
            onRefresh={loadData}
          />
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <h3 className="mb-2 text-sm font-bold">{isAr ? "كشوف البنك المستوردة" : "Imported Bank Statements"}</h3>
              {statements.length === 0 ? (
                <p className="text-slate-400">{isAr ? "لا توجد كشوف بنكية مستوردة." : "No bank statements imported yet."}</p>
              ) : (
                <div className="space-y-2">
                  {statements.map((s) => (
                    <div key={s.id} className="flex items-center justify-between rounded-lg border p-2.5 dark:border-white/10">
                      <div>
                        <div className="font-mono font-bold">{s.bank_code} · {s.statement_ref}</div>
                        <div className="text-slate-500">{s.period_start} → {s.period_end} · {s.matched_lines}/{s.total_lines} matched</div>
                      </div>
                      <button type="button" onClick={() => handleSignOffRecon(s)} className="rounded bg-emerald-600 px-2.5 py-1 font-bold text-white">
                        {isAr ? "اعتماد التسوية" : "Reconcile"}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <h3 className="mb-2 text-sm font-bold">{isAr ? "سجل التسويات البنكية" : "Bank Reconciliations"}</h3>
              {recons.length === 0 ? (
                <p className="text-slate-400">{isAr ? "لا توجد تسويات معتمدة بعد." : "No reconciliations recorded yet."}</p>
              ) : (
                <div className="space-y-2 font-mono">
                  {recons.map((r) => (
                    <div key={r.id} className="flex items-center justify-between rounded-lg border p-2.5 dark:border-white/10">
                      <div>
                        <div className="font-bold">{r.bank_code} · {r.as_of_date}</div>
                        <div className="text-[11px] text-slate-500">Book: {r.book_balance.toFixed(2)} | Stmt: {r.statement_balance.toFixed(2)}</div>
                      </div>
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${r.status === "RECONCILED" ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>
                        {r.status} (Δ {r.difference.toFixed(2)})
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Modals */}
      <CrudModal open={acctModal} isAr={isAr} title={isAr ? "إضافة حساب بنكي / صندوق" : "Add Bank or Cash Account"} onClose={() => setAcctModal(false)} onSubmit={handleCreateAccount} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={acctForm.account_code} onChange={(e) => setAcctForm({ ...acctForm, account_code: e.target.value })} placeholder="BNK-MAIN" className="rounded-lg border px-3 py-2 font-mono" />
          <select value={acctForm.account_kind} onChange={(e) => setAcctForm({ ...acctForm, account_kind: e.target.value })} className="rounded-lg border px-3 py-2">
            <option value="BANK">BANK</option>
            <option value="CASH">CASH</option>
            <option value="PETTY_CASH">PETTY_CASH</option>
            <option value="MOBILE_WALLET">MOBILE_WALLET</option>
          </select>
          <input required value={acctForm.name_en} onChange={(e) => setAcctForm({ ...acctForm, name_en: e.target.value })} placeholder="Account Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={acctForm.name_ar} onChange={(e) => setAcctForm({ ...acctForm, name_ar: e.target.value })} placeholder="اسم الحساب (عربي)" className="rounded-lg border px-3 py-2" />
          <input value={acctForm.bank_name} onChange={(e) => setAcctForm({ ...acctForm, bank_name: e.target.value })} placeholder="Bank Name" className="rounded-lg border px-3 py-2" />
          <input value={acctForm.iban_or_account_no} onChange={(e) => setAcctForm({ ...acctForm, iban_or_account_no: e.target.value })} placeholder="IBAN / Account #" className="rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <CrudModal open={trfModal} isAr={isAr} title={isAr ? "تحويل بين الحسابات البنكية" : "Inter-Account Transfer"} onClose={() => setTrfModal(false)} onSubmit={handleCreateTransfer} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select required value={trfForm.from_bank_account_id} onChange={(e) => setTrfForm({ ...trfForm, from_bank_account_id: e.target.value })} className="rounded-lg border px-3 py-2">
            <option value="">{isAr ? "من حساب..." : "From Account..."}</option>
            {accounts.map((a) => <option key={a.id} value={a.id}>{a.account_code} ({a.currency_code})</option>)}
          </select>
          <select required value={trfForm.to_bank_account_id} onChange={(e) => setTrfForm({ ...trfForm, to_bank_account_id: e.target.value })} className="rounded-lg border px-3 py-2">
            <option value="">{isAr ? "إلى حساب..." : "To Account..."}</option>
            {accounts.map((a) => <option key={a.id} value={a.id}>{a.account_code} ({a.currency_code})</option>)}
          </select>
          <input required type="number" step="0.01" min="0.01" value={trfForm.amount} onChange={(e) => setTrfForm({ ...trfForm, amount: e.target.value })} placeholder="Amount" className="rounded-lg border px-3 py-2 font-mono" />
          <input value={trfForm.reference_no} onChange={(e) => setTrfForm({ ...trfForm, reference_no: e.target.value })} placeholder="Reference #" className="rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <CrudModal open={chqModal} isAr={isAr} title={isAr ? "تسجيل شيك / PDC" : "Register Cheque / PDC"} onClose={() => setChqModal(false)} onSubmit={handleCreateCheque} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select required value={chqForm.bank_account_id} onChange={(e) => setChqForm({ ...chqForm, bank_account_id: e.target.value })} className="rounded-lg border px-3 py-2">
            {accounts.map((a) => <option key={a.id} value={a.id}>{a.account_code}</option>)}
          </select>
          <select value={chqForm.direction} onChange={(e) => setChqForm({ ...chqForm, direction: e.target.value as "RECEIVED" | "ISSUED" })} className="rounded-lg border px-3 py-2">
            <option value="RECEIVED">RECEIVED</option>
            <option value="ISSUED">ISSUED</option>
          </select>
          <input required value={chqForm.cheque_no} onChange={(e) => setChqForm({ ...chqForm, cheque_no: e.target.value })} placeholder="Cheque No" className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={chqForm.counterparty_name} onChange={(e) => setChqForm({ ...chqForm, counterparty_name: e.target.value })} placeholder="Counterparty" className="rounded-lg border px-3 py-2" />
          <input required type="number" step="0.01" value={chqForm.amount} onChange={(e) => setChqForm({ ...chqForm, amount: e.target.value })} placeholder="Amount" className="rounded-lg border px-3 py-2 font-mono" />
          <input required type="date" value={chqForm.maturity_date} onChange={(e) => setChqForm({ ...chqForm, maturity_date: e.target.value })} className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <CrudModal open={fundModal} isAr={isAr} title={isAr ? "إنشاء صندوق مصروفات نثرية" : "Create Petty Cash Fund"} onClose={() => setFundModal(false)} onSubmit={handleCreateFund} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={fundForm.code} onChange={(e) => setFundForm({ ...fundForm, code: e.target.value })} placeholder="PC-MAIN" className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={fundForm.custodian_name} onChange={(e) => setFundForm({ ...fundForm, custodian_name: e.target.value })} placeholder="Custodian Name" className="rounded-lg border px-3 py-2" />
          <input required value={fundForm.name_en} onChange={(e) => setFundForm({ ...fundForm, name_en: e.target.value })} placeholder="Fund Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={fundForm.name_ar} onChange={(e) => setFundForm({ ...fundForm, name_ar: e.target.value })} placeholder="اسم الصندوق (عربي)" className="rounded-lg border px-3 py-2" />
          <input required type="number" step="0.01" value={fundForm.imprest_limit} onChange={(e) => setFundForm({ ...fundForm, imprest_limit: e.target.value })} placeholder="Imprest Limit" className="rounded-lg border px-3 py-2 font-mono" />
          <input required type="number" step="0.01" value={fundForm.initial_amount} onChange={(e) => setFundForm({ ...fundForm, initial_amount: e.target.value })} placeholder="Initial Funding" className="rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <CrudModal open={voucherModal} isAr={isAr} title={isAr ? "سند صرف / استعاضة نثرية" : "Petty Cash Expense / Replenishment"} onClose={() => setVoucherModal(false)} onSubmit={handleCreateVoucher} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select required value={voucherForm.fund_id} onChange={(e) => setVoucherForm({ ...voucherForm, fund_id: e.target.value })} className="rounded-lg border px-3 py-2">
            {funds.map((f) => <option key={f.id} value={f.id}>{f.code} ({f.current_balance.toFixed(2)})</option>)}
          </select>
          <select value={voucherForm.voucher_type} onChange={(e) => setVoucherForm({ ...voucherForm, voucher_type: e.target.value as "EXPENSE" | "REPLENISHMENT" })} className="rounded-lg border px-3 py-2">
            <option value="EXPENSE">EXPENSE</option>
            <option value="REPLENISHMENT">REPLENISHMENT</option>
          </select>
          <input required type="number" step="0.01" value={voucherForm.amount} onChange={(e) => setVoucherForm({ ...voucherForm, amount: e.target.value })} placeholder="Amount" className="rounded-lg border px-3 py-2 font-mono" />
          {voucherForm.voucher_type === "EXPENSE" ? (
            <input required value={voucherForm.expense_gl_code} onChange={(e) => setVoucherForm({ ...voucherForm, expense_gl_code: e.target.value })} placeholder="Expense GL (5300)" className="rounded-lg border px-3 py-2 font-mono" />
          ) : (
            <select value={voucherForm.source_bank_account_id} onChange={(e) => setVoucherForm({ ...voucherForm, source_bank_account_id: e.target.value })} className="rounded-lg border px-3 py-2">
              <option value="">Main Cash (1101)</option>
              {accounts.map((a) => <option key={a.id} value={a.id}>{a.account_code}</option>)}
            </select>
          )}
          <input required value={voucherForm.description} onChange={(e) => setVoucherForm({ ...voucherForm, description: e.target.value })} placeholder="Description" className="rounded-lg border px-3 py-2 sm:col-span-2" />
        </div>
      </CrudModal>

      <CrudModal open={stmtModal} isAr={isAr} title={isAr ? "استيراد كشف بنكي CSV" : "Import Bank Statement CSV"} onClose={() => setStmtModal(false)} onSubmit={handleImportCsv} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select required value={stmtForm.bank_account_id} onChange={(e) => setStmtForm({ ...stmtForm, bank_account_id: e.target.value })} className="rounded-lg border px-3 py-2">
            {accounts.map((a) => <option key={a.id} value={a.id}>{a.account_code}</option>)}
          </select>
          <input required value={stmtForm.statement_ref} onChange={(e) => setStmtForm({ ...stmtForm, statement_ref: e.target.value })} placeholder="STMT-2026-12" className="rounded-lg border px-3 py-2 font-mono" />
          <input required type="date" value={stmtForm.period_start} onChange={(e) => setStmtForm({ ...stmtForm, period_start: e.target.value })} className="rounded-lg border px-3 py-2" />
          <input required type="date" value={stmtForm.period_end} onChange={(e) => setStmtForm({ ...stmtForm, period_end: e.target.value })} className="rounded-lg border px-3 py-2" />
          <input required type="number" step="0.01" value={stmtForm.opening_balance} onChange={(e) => setStmtForm({ ...stmtForm, opening_balance: e.target.value })} placeholder="Opening Balance" className="rounded-lg border px-3 py-2 font-mono" />
          <input required type="number" step="0.01" value={stmtForm.closing_balance} onChange={(e) => setStmtForm({ ...stmtForm, closing_balance: e.target.value })} placeholder="Closing Balance" className="rounded-lg border px-3 py-2 font-mono" />
          <textarea required rows={5} value={stmtForm.csv_content} onChange={(e) => setStmtForm({ ...stmtForm, csv_content: e.target.value })} className="rounded-lg border px-3 py-2 font-mono sm:col-span-2" />
        </div>
      </CrudModal>
    </div>
  );
}
