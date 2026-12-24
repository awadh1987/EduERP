import { useMemo, useState } from 'react';
import {
  buildInvoiceAndJournal,
  buildPayrollJournalEntry,
  buildStoreSaleJournalEntry,
  calculatePayrollRun,
  collectReceiptIdempotent,
  computeIncomeStatement,
  computeTrialBalance,
  verifyBankTransferReceipt,
  type BusRouteRecord,
  type InstitutionSector,
  type JournalEntryRecord,
  type PaymentMethod,
  type PaymentReceiptRecord,
  type StaffPayrollInput,
  type StoreInventoryItem,
  type StudentInvoiceRecord,
} from '../utils/financeHrOpsLogic';

interface FinanceHrOpsViewProps {
  onOpenFile: (fileId: string) => void;
}

type FinanceTab = 'gl-invoicing' | 'receipts' | 'payroll' | 'operations';

const INITIAL_SEED = (() => {
  const inv1 = buildInvoiceAndJournal({
    id: 'inv-1',
    invoiceNo: 'INV-202612-A101',
    studentNameEn: 'Omar Tariq Al-Mansoor',
    studentNameAr: 'عمر طارق المنصور',
    admissionNo: 'ADM-2026-MAIN-0001',
    sector: 'PRIVATE',
    grossAmount: 1200,
    siblingDiscountPercent: 10,
    dueDate: '2027-01-15',
  });
  const inv2 = buildInvoiceAndJournal({
    id: 'inv-2',
    invoiceNo: 'INV-202612-B204',
    studentNameEn: 'Sara Nadia Al-Haddad',
    studentNameAr: 'سارة نادية الحداد',
    admissionNo: 'ADM-2026-NORTH-0001',
    sector: 'PRIVATE',
    grossAmount: 850,
    siblingDiscountPercent: 0,
    dueDate: '2027-01-20',
  });

  const cashRcp = collectReceiptIdempotent({
    invoice: inv1.invoice,
    existingReceipts: [],
    amount: 580,
    paymentMethod: 'CASH',
    externalReference: 'SHIFT-MAIN-01',
    idempotencyKey: 'seed-cash-001',
    receiptNo: 'CLOUD-RCP-202612-001',
  });

  const pendingBankRcp = collectReceiptIdempotent({
    invoice: inv2.invoice,
    existingReceipts: cashRcp.receipt ? [cashRcp.receipt] : [],
    amount: 450,
    paymentMethod: 'BANK_TRANSFER',
    externalReference: 'KUR-TRX-884120',
    idempotencyKey: 'seed-bank-002',
    receiptNo: 'CLOUD-RCP-202612-002',
  });

  const invoices: StudentInvoiceRecord[] = [cashRcp.updatedInvoice, pendingBankRcp.updatedInvoice];
  const receipts: PaymentReceiptRecord[] = [
    ...(cashRcp.receipt ? [cashRcp.receipt] : []),
    ...(pendingBankRcp.receipt ? [pendingBankRcp.receipt] : []),
  ];
  const journals: JournalEntryRecord[] = [
    inv1.journal,
    inv2.journal,
    ...(cashRcp.journal ? [cashRcp.journal] : []),
  ];
  return { invoices, receipts, journals };
})();

const INITIAL_STAFF: StaffPayrollInput[] = [
  {
    id: 'st-1',
    employeeCode: 'EMP-1001',
    fullNameEn: 'Dr. Nadia Al-Harbi',
    designationEn: 'Senior Mathematics Teacher',
    contractType: 'FULL_TIME',
    basicSalary: 1500,
    allowancesTotal: 300,
    overtimeAmount: 120,
    unpaidDays: 0,
  },
  {
    id: 'st-2',
    employeeCode: 'EMP-1002',
    fullNameEn: 'Eng. Tariq Saleh',
    designationEn: 'Computer Science Lecturer',
    contractType: 'FULL_TIME',
    basicSalary: 1200,
    allowancesTotal: 250,
    overtimeAmount: 0,
    unpaidDays: 1,
  },
  {
    id: 'st-3',
    employeeCode: 'EMP-1003',
    fullNameEn: 'Mr. Faisal Al-Ansi',
    designationEn: 'Public Curriculum Coordinator',
    contractType: 'CIVIL_SERVICE',
    civilServiceGrade: 'GRADE-7A',
    basicSalary: 900,
    allowancesTotal: 150,
    overtimeAmount: 0,
    unpaidDays: 0,
  },
];

const INITIAL_ROUTES: BusRouteRecord[] = [
  {
    id: 'rt-1',
    routeCode: 'BUS-N01',
    nameEn: 'North Hadda Express',
    vehiclePlate: 'SAN-4821',
    seatCapacity: 24,
    assignedStudents: 22,
    stops: ['Hadda Circle (06:45)', 'Al-Zubairi St (07:00)', 'Main Campus (07:20)'],
  },
  {
    id: 'rt-2',
    routeCode: 'BUS-E04',
    nameEn: 'East STEM Shuttle',
    vehiclePlate: 'SAN-9104',
    seatCapacity: 18,
    assignedStudents: 18,
    stops: ['Sixty Ring Rd (06:50)', 'STEM Campus (07:25)'],
  },
];

const INITIAL_INVENTORY: StoreInventoryItem[] = [
  {
    id: 'inv-item-1',
    sku: 'UNIF-G7-M',
    category: 'UNIFORM',
    nameEn: 'Boys School Uniform Set (Medium)',
    quantityOnHand: 42,
    reorderLevel: 10,
    unitPrice: 45,
  },
  {
    id: 'inv-item-2',
    sku: 'TXT-MATH-7',
    category: 'TEXTBOOK',
    isbn: '978-603-8120-07-4',
    nameEn: 'Grade 7 National Mathematics Textbook',
    quantityOnHand: 18,
    reorderLevel: 15,
    unitPrice: 18,
  },
  {
    id: 'inv-item-3',
    sku: 'LIB-ALG-01',
    category: 'LIBRARY_BOOK',
    isbn: '978-0-13-468599-1',
    nameEn: 'Introduction to Algorithms & Problem Solving',
    quantityOnHand: 6,
    reorderLevel: 3,
    unitPrice: 0,
  },
];

export function FinanceHrOpsView({ onOpenFile }: FinanceHrOpsViewProps) {
  const [activeTab, setActiveTab] = useState<FinanceTab>('gl-invoicing');
  const [sector, setSector] = useState<InstitutionSector>('PRIVATE');

  // Finance & GL State
  const [invoices, setInvoices] = useState<StudentInvoiceRecord[]>(INITIAL_SEED.invoices);
  const [receipts, setReceipts] = useState<PaymentReceiptRecord[]>(INITIAL_SEED.receipts);
  const [journals, setJournals] = useState<JournalEntryRecord[]>(INITIAL_SEED.journals);

  // Invoice Generator Form
  const [invStudent, setInvStudent] = useState<string>('Hamza Khalid Al-Sakkaf');
  const [invGross, setInvGross] = useState<number>(1000);
  const [invDiscountPct, setInvDiscountPct] = useState<number>(10);
  const [invStatusMsg, setInvStatusMsg] = useState<string | null>(null);

  // Receipt Collection Form
  const [selectedInvoiceId, setSelectedInvoiceId] = useState<string>(INITIAL_SEED.invoices[0].id);
  const [payAmount, setPayAmount] = useState<number>(250);
  const [payMethod, setPayMethod] = useState<PaymentMethod>('BANK_TRANSFER');
  const [payRef, setPayRef] = useState<string>('BNK-2026-7731');
  const [payIdemKey, setPayIdemKey] = useState<string>('rcp-idem-2026-003');
  const [receiptBanner, setReceiptBanner] = useState<{ kind: 'ok' | 'warn' | 'err'; text: string } | null>(null);
  const [pdfLang, setPdfLang] = useState<'ar' | 'en'>('ar');
  const [selectedReceiptId, setSelectedReceiptId] = useState<string>(INITIAL_SEED.receipts[0].id);

  // HR & Payroll State
  const [payrollStatus, setPayrollStatus] = useState<'DRAFT' | 'APPROVED' | 'EXPORTED_MINISTRY'>('DRAFT');
  const [payrollNotice, setPayrollNotice] = useState<string | null>(null);

  // Operations State
  const [routes, setRoutes] = useState<BusRouteRecord[]>(INITIAL_ROUTES);
  const [inventory, setInventory] = useState<StoreInventoryItem[]>(INITIAL_INVENTORY);
  const [opsNotice, setOpsNotice] = useState<string | null>(null);
  const [saleSeq, setSaleSeq] = useState<number>(1);

  const trialBalance = useMemo(() => computeTrialBalance(journals), [journals]);
  const incomeStatement = useMemo(() => computeIncomeStatement(journals), [journals]);
  const payrollRun = useMemo(() => calculatePayrollRun(INITIAL_STAFF, 30), []);
  const pendingReceipts = useMemo(
    () => receipts.filter((r) => r.verificationStatus === 'PENDING_VERIFICATION'),
    [receipts],
  );
  const previewReceipt =
    receipts.find((r) => r.id === selectedReceiptId) ?? receipts[0];

  function handleCreateInvoice(e: React.FormEvent) {
    e.preventDefault();
    const nextNo = `INV-202612-${String(invoices.length + 101).padStart(4, '0')}`;
    const built = buildInvoiceAndJournal({
      id: `inv-${invoices.length + 1}`,
      invoiceNo: nextNo,
      studentNameEn: invStudent,
      studentNameAr: invStudent === 'Hamza Khalid Al-Sakkaf' ? 'حمزة خالد السقاف' : 'عمر طارق المنصور',
      admissionNo: invStudent === 'Hamza Khalid Al-Sakkaf' ? 'ADM-2026-STEM-0001' : 'ADM-2026-MAIN-0001',
      sector,
      grossAmount: invGross,
      siblingDiscountPercent: invDiscountPct,
      dueDate: '2027-02-01',
    });
    setInvoices((prev) => [built.invoice, ...prev]);
    setJournals((prev) => [built.journal, ...prev]);
    setSelectedInvoiceId(built.invoice.id);
    setInvStatusMsg(
      `Issued ${built.invoice.invoiceNo} (${built.invoice.fundingSource}, Net $${built.invoice.netAmount.toFixed(2)}) and posted ${built.journal.entryNo} to GL.`,
    );
  }

  function handleCollectReceipt(e: React.FormEvent) {
    e.preventDefault();
    const inv = invoices.find((i) => i.id === selectedInvoiceId);
    if (!inv) return;

    const receiptNo = `CLOUD-RCP-202612-${String(receipts.length + 1).padStart(3, '0')}`;
    const res = collectReceiptIdempotent({
      invoice: inv,
      existingReceipts: receipts,
      amount: payAmount,
      paymentMethod: payMethod,
      externalReference: payRef,
      idempotencyKey: payIdemKey,
      receiptNo,
    });

    if (res.error) {
      setReceiptBanner({ kind: 'err', text: res.error });
      return;
    }
    if (res.idempotentReplay && res.receipt) {
      setReceiptBanner({
        kind: 'warn',
        text: `Idempotent replay detected for key "${payIdemKey}" — returned existing ${res.receipt.receiptNo} without duplicating GL entries.`,
      });
      return;
    }
    if (res.receipt) {
      setReceipts((prev) => [res.receipt!, ...prev]);
      setSelectedReceiptId(res.receipt.id);
      setInvoices((prev) => prev.map((i) => (i.id === inv.id ? res.updatedInvoice : i)));
      if (res.journal) {
        setJournals((prev) => [res.journal!, ...prev]);
      }
      setReceiptBanner({
        kind: 'ok',
        text:
          res.receipt.verificationStatus === 'PENDING_VERIFICATION'
            ? `Recorded ${res.receipt.receiptNo} in Bank Transfer Verification Queue (awaiting Accountant approval).`
            : `Verified ${res.receipt.receiptNo} ($${res.receipt.amount.toFixed(2)}) and posted balanced entry to GL.`,
      });
      setPayIdemKey(`rcp-idem-2026-${String(receipts.length + 4).padStart(3, '0')}`);
    }
  }

  function handleVerifyReceipt(receiptId: string, decision: 'APPROVE' | 'REJECT') {
    const rcp = receipts.find((r) => r.id === receiptId);
    if (!rcp) return;
    const inv = invoices.find((i) => i.id === rcp.invoiceId);
    if (!inv) return;

    const result = verifyBankTransferReceipt(rcp, inv, decision);
    setReceipts((prev) => prev.map((r) => (r.id === receiptId ? result.updatedReceipt : r)));
    setInvoices((prev) => prev.map((i) => (i.id === inv.id ? result.updatedInvoice : i)));
    if (result.journal) {
      setJournals((prev) => [result.journal!, ...prev]);
    }
    setSelectedReceiptId(receiptId);
    setReceiptBanner({
      kind: decision === 'APPROVE' ? 'ok' : 'warn',
      text:
        decision === 'APPROVE'
          ? `Approved ${rcp.receiptNo} — updated ${inv.invoiceNo} to ${result.updatedInvoice.status} and posted Dr 1102 / Cr ${inv.fundingSource === 'MINISTRY_GRANT' ? '1210' : '1200'}.`
          : `Rejected bank transfer receipt ${rcp.receiptNo}.`,
    });
  }

  function handlePostPayrollToGl() {
    if (payrollStatus === 'APPROVED') return;
    const je = buildPayrollJournalEntry('2026-12', payrollRun.totalNet);
    setJournals((prev) => [je, ...prev]);
    setPayrollStatus('APPROVED');
    setPayrollNotice(
      `Posted ${je.entryNo}: Dr 5200 Academic & Admin Salaries ($${payrollRun.totalNet.toFixed(2)}) / Cr 2200 Salaries Payable ($${payrollRun.totalNet.toFixed(2)}).`,
    );
  }

  function handleExportMinistryPayroll() {
    setPayrollStatus('EXPORTED_MINISTRY');
    setPayrollNotice(
      'Exported civil-service attendance & grade sheet to Ministry HR/Finance portal (no local salary expense posted for government-funded staff).',
    );
  }

  function handleAssignBusSeat(routeId: string) {
    const route = routes.find((r) => r.id === routeId);
    if (!route) return;
    if (route.assignedStudents >= route.seatCapacity) {
      setOpsNotice(`409 Conflict: Bus route ${route.routeCode} is at full seat capacity (${route.seatCapacity}/${route.seatCapacity}).`);
      return;
    }
    setRoutes((prev) =>
      prev.map((r) =>
        r.id === routeId ? { ...r, assignedStudents: r.assignedStudents + 1 } : r,
      ),
    );
    setOpsNotice(`Assigned student to ${route.routeCode} (${route.assignedStudents + 1}/${route.seatCapacity} seats occupied).`);
  }

  function handleInventoryAction(itemId: string) {
    const item = inventory.find((x) => x.id === itemId);
    if (!item || item.quantityOnHand <= 0) return;

    setInventory((prev) =>
      prev.map((x) =>
        x.id === itemId ? { ...x, quantityOnHand: x.quantityOnHand - 1 } : x,
      ),
    );

    if (item.category === 'UNIFORM' || (item.category === 'TEXTBOOK' && sector === 'PRIVATE')) {
      const nextSeq = saleSeq;
      setSaleSeq((s) => s + 1);
      const je = buildStoreSaleJournalEntry(item.sku, item.unitPrice, nextSeq);
      setJournals((prev) => [je, ...prev]);
      setOpsNotice(
        `Sold 1× ${item.sku} ($${item.unitPrice.toFixed(2)}) — posted ${je.entryNo} (Dr 1101 Cash / Cr 4300 Books & Uniform Sales).`,
      );
    } else {
      const loanType = sector === 'PUBLIC' && item.category === 'TEXTBOOK' ? 'PUBLIC_TEXTBOOK_LOAN' : 'LIBRARY';
      setOpsNotice(`Issued 1× ${item.sku} as ${loanType} (0.00 fee; return condition tracked).`);
    }
  }

  return (
    <div className="space-y-6">
      {/* Top Bar: Sub-tabs + Public/Private Sector Toggle + Source Shortcuts */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Finance HR and Operations tabs"
          className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-200/70 p-1"
        >
          {(
            [
              { key: 'gl-invoicing', label: 'Tuition & GL Reports' },
              { key: 'receipts', label: `Receipts & PDF (${pendingReceipts.length} pending)` },
              { key: 'payroll', label: 'HR & Payroll' },
              { key: 'operations', label: 'Transport, Library & Store' },
            ] as const
          ).map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.key}
              onClick={() => setActiveTab(tab.key)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap transition-colors ${
                activeTab === tab.key
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="tablist"
            aria-label="Institution sector profile"
            className="inline-flex shrink-0 rounded-lg border border-slate-200 bg-white p-0.5"
          >
            <button
              type="button"
              role="tab"
              aria-selected={sector === 'PRIVATE'}
              onClick={() => setSector('PRIVATE')}
              className={`rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap ${
                sector === 'PRIVATE' ? 'bg-[#1E3A8A] text-white' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Private School
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={sector === 'PUBLIC'}
              onClick={() => setSector('PUBLIC')}
              className={`rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap ${
                sector === 'PUBLIC' ? 'bg-teal-700 text-white' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Public School
            </button>
          </div>

          <button
            type="button"
            onClick={() => onOpenFile('service-gl')}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            gl_service.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('router-finance')}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            finance/router.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('router-hr')}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            hr/router.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('router-operations')}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            operations/router.py
          </button>
        </div>
      </div>

      {/* Tab 1: Public vs Private Invoicing, Trial Balance & Income Statement */}
      {activeTab === 'gl-invoicing' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <form
            onSubmit={handleCreateInvoice}
            className="rounded-lg border border-slate-200 bg-white p-6 space-y-4 lg:col-span-5"
          >
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Issue Student Invoice ({sector === 'PUBLIC' ? 'MINISTRY_GRANT' : 'PARENT Tuition'})
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                {sector === 'PUBLIC'
                  ? 'Public mode posts Dr 1210 Ministry Grants Receivable / Cr 4400 Government Capitation Grants.'
                  : 'Private mode posts Dr 1200 Tuition Receivable + Dr 5100 Discounts / Cr 4100 Tuition Revenue.'}
              </p>
            </div>

            <div>
              <label htmlFor="inv-student" className="block text-xs font-medium text-slate-700">
                Student
              </label>
              <select
                id="inv-student"
                value={invStudent}
                onChange={(e) => setInvStudent(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900"
              >
                <option value="Hamza Khalid Al-Sakkaf">Hamza Khalid Al-Sakkaf (STEM)</option>
                <option value="Omar Tariq Al-Mansoor">Omar Tariq Al-Mansoor (MAIN)</option>
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="inv-gross" className="block text-xs font-medium text-slate-700">
                  {sector === 'PUBLIC' ? 'Capitation Grant ($)' : 'Gross Tuition ($)'}
                </label>
                <input
                  id="inv-gross"
                  type="number"
                  min={0.01}
                  step="0.01"
                  value={invGross}
                  onChange={(e) => setInvGross(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900"
                />
              </div>
              <div>
                <label htmlFor="inv-disc" className="block text-xs font-medium text-slate-700">
                  Sibling Discount (%)
                </label>
                <input
                  id="inv-disc"
                  type="number"
                  min={0}
                  max={100}
                  disabled={sector === 'PUBLIC'}
                  value={sector === 'PUBLIC' ? 0 : invDiscountPct}
                  onChange={(e) => setInvDiscountPct(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900 disabled:bg-slate-100 disabled:text-slate-400"
                />
              </div>
            </div>

            {invStatusMsg && (
              <div
                role="status"
                className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800"
              >
                {invStatusMsg}
              </div>
            )}

            <button
              type="submit"
              className="w-full rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
            >
              Generate Invoice &amp; Post GL Entry
            </button>

            {/* Income Statement Summary */}
            <div className="border-t border-slate-200 pt-4 space-y-2">
              <div className="text-xs font-semibold text-slate-900">
                Live Income Statement (P&amp;L)
              </div>
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="rounded-md bg-slate-50 p-2.5">
                  <div className="text-[11px] text-slate-500">Revenue</div>
                  <div className="font-mono text-sm font-bold text-emerald-700 tabular-nums">
                    ${incomeStatement.totalRevenue.toFixed(2)}
                  </div>
                </div>
                <div className="rounded-md bg-slate-50 p-2.5">
                  <div className="text-[11px] text-slate-500">Expenses</div>
                  <div className="font-mono text-sm font-bold text-rose-700 tabular-nums">
                    ${incomeStatement.totalExpense.toFixed(2)}
                  </div>
                </div>
                <div className="rounded-md bg-slate-50 p-2.5">
                  <div className="text-[11px] text-slate-500">Net Surplus</div>
                  <div className="font-mono text-sm font-bold text-[#1E3A8A] tabular-nums">
                    ${incomeStatement.netSurplus.toFixed(2)}
                  </div>
                </div>
              </div>
            </div>
          </form>

          {/* Right: Live General Ledger Trial Balance */}
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-7">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  General Ledger Trial Balance ({journals.length} posted entries)
                </h3>
                <p className="mt-0.5 text-xs text-slate-500">
                  Enforces double-entry invariant <code className="font-mono">SUM(debit) == SUM(credit)</code>.
                </p>
              </div>
              <span
                className={`font-mono text-xs font-semibold ${
                  trialBalance.isBalanced ? 'text-emerald-700' : 'text-rose-700'
                }`}
              >
                {trialBalance.isBalanced ? 'BALANCED' : 'IMBALANCED'}
              </span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 bg-slate-50/70 font-medium text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Account</th>
                    <th className="px-4 py-3">Type</th>
                    <th className="px-4 py-3 text-right">Debit ($)</th>
                    <th className="px-4 py-3 text-right">Credit ($)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {trialBalance.rows.map((row) => (
                    <tr key={row.code}>
                      <td className="px-4 py-2.5">
                        <span className="font-mono font-semibold text-slate-900">{row.code}</span>{' '}
                        <span className="text-slate-700">{row.nameEn}</span>
                      </td>
                      <td className="px-4 py-2.5 font-mono text-[11px] text-slate-500">
                        {row.accountType}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono tabular-nums text-slate-900">
                        {row.totalDebit > 0 ? row.totalDebit.toFixed(2) : '—'}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono tabular-nums text-slate-900">
                        {row.totalCredit > 0 ? row.totalCredit.toFixed(2) : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot className="border-t-2 border-slate-200 bg-slate-50 font-mono font-bold text-slate-900">
                  <tr>
                    <td colSpan={2} className="px-4 py-3">
                      Totals
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      ${trialBalance.totalDebit.toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      ${trialBalance.totalCredit.toFixed(2)}
                    </td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Tab 2: Idempotent Receipts, Bank Transfer Verification Queue & Bilingual PDF */}
      {activeTab === 'receipts' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-6 lg:col-span-6">
            <form
              onSubmit={handleCollectReceipt}
              className="rounded-lg border border-slate-200 bg-white p-6 space-y-4"
            >
              <div>
                <h2 className="text-base font-semibold text-slate-900">
                  Collect Fee Payment (Idempotent)
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  <code className="font-mono">BANK_TRANSFER</code> enters Accountant verification queue; Cash/Online post immediately.
                </p>
              </div>

              <div>
                <label htmlFor="rcp-inv" className="block text-xs font-medium text-slate-700">
                  Target Invoice
                </label>
                <select
                  id="rcp-inv"
                  value={selectedInvoiceId}
                  onChange={(e) => setSelectedInvoiceId(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900"
                >
                  {invoices.map((inv) => (
                    <option key={inv.id} value={inv.id}>
                      {inv.invoiceNo} · {inv.studentNameEn} (Bal: $
                      {(inv.netAmount - inv.paidAmount).toFixed(2)} · {inv.status})
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="rcp-amount" className="block text-xs font-medium text-slate-700">
                    Amount ($)
                  </label>
                  <input
                    id="rcp-amount"
                    type="number"
                    min={0.01}
                    step="0.01"
                    value={payAmount}
                    onChange={(e) => setPayAmount(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900"
                  />
                </div>
                <div>
                  <label htmlFor="rcp-method" className="block text-xs font-medium text-slate-700">
                    Payment Method
                  </label>
                  <select
                    id="rcp-method"
                    value={payMethod}
                    onChange={(e) => setPayMethod(e.target.value as PaymentMethod)}
                    className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-mono text-xs text-slate-900"
                  >
                    <option value="CASH">CASH (1101)</option>
                    <option value="BANK_TRANSFER">BANK_TRANSFER (Queue)</option>
                    <option value="CHEQUE">CHEQUE (1102)</option>
                    <option value="ONLINE_GATEWAY">ONLINE_GATEWAY (1103)</option>
                    <option value="MOBILE_WALLET">MOBILE_WALLET (1103)</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="rcp-ref" className="block text-xs font-medium text-slate-700">
                    Bank / Gateway Ref
                  </label>
                  <input
                    id="rcp-ref"
                    type="text"
                    value={payRef}
                    onChange={(e) => setPayRef(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900"
                  />
                </div>
                <div>
                  <label htmlFor="rcp-idem" className="block text-xs font-medium text-slate-700">
                    Idempotency-Key
                  </label>
                  <input
                    id="rcp-idem"
                    type="text"
                    value={payIdemKey}
                    onChange={(e) => setPayIdemKey(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900"
                  />
                </div>
              </div>

              {receiptBanner && (
                <div
                  role={receiptBanner.kind === 'err' ? 'alert' : 'status'}
                  className={`rounded-lg border px-3.5 py-2.5 text-xs ${
                    receiptBanner.kind === 'ok'
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                      : receiptBanner.kind === 'warn'
                        ? 'border-amber-200 bg-amber-50 text-amber-800'
                        : 'border-rose-200 bg-rose-50 text-rose-800'
                  }`}
                >
                  {receiptBanner.text}
                </div>
              )}

              <button
                type="submit"
                className="w-full rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
              >
                Record Payment Receipt
              </button>
            </form>

            {/* Bank Transfer Verification Queue */}
            <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
              <div className="border-b border-slate-200 px-5 py-3.5">
                <h3 className="text-sm font-semibold text-slate-900">
                  Bank Transfer Verification Queue ({pendingReceipts.length})
                </h3>
              </div>
              <div className="divide-y divide-slate-100">
                {pendingReceipts.map((rcp) => (
                  <div
                    key={rcp.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-xs"
                  >
                    <div>
                      <div className="font-mono font-semibold text-slate-900">
                        {rcp.receiptNo} · ${rcp.amount.toFixed(2)}
                      </div>
                      <div className="text-slate-500">
                        {rcp.studentNameEn} · Ref: <span className="font-mono">{rcp.externalReference}</span>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => handleVerifyReceipt(rcp.id, 'APPROVE')}
                        className="rounded-md bg-emerald-700 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-800"
                      >
                        Verify &amp; Post GL
                      </button>
                      <button
                        type="button"
                        onClick={() => handleVerifyReceipt(rcp.id, 'REJECT')}
                        className="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                      >
                        Reject
                      </button>
                    </div>
                  </div>
                ))}
                {pendingReceipts.length === 0 && (
                  <div className="px-5 py-6 text-center text-xs text-slate-500">
                    All bank transfer deposit slips have been verified.
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Right: Bilingual Branded WeasyPrint Fee Receipt Preview */}
          <div className="space-y-3 lg:col-span-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => onOpenFile('template-fee-receipt')}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Inspect fee_receipt_template.html
              </button>
              <div
                role="tablist"
                aria-label="Fee receipt language"
                className="inline-flex shrink-0 rounded-lg bg-slate-200/70 p-0.5"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={pdfLang === 'ar'}
                  onClick={() => setPdfLang('ar')}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap ${
                    pdfLang === 'ar' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
                  }`}
                >
                  Arabic RTL
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={pdfLang === 'en'}
                  onClick={() => setPdfLang('en')}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap ${
                    pdfLang === 'en' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
                  }`}
                >
                  English LTR
                </button>
              </div>
            </div>

            {previewReceipt && (
              <div
                dir={pdfLang === 'ar' ? 'rtl' : 'ltr'}
                className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs"
              >
                <div className="flex items-center justify-between border-b-2 border-[#1E3A8A] pb-4">
                  <div className="flex items-center gap-3">
                    <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-[#1E3A8A] font-display text-xs font-bold text-white">
                      AN
                    </div>
                    <div>
                      <div className="text-sm font-bold text-[#1E3A8A]">
                        {pdfLang === 'ar' ? 'أكاديمية النور الدولية' : 'Al-Noor International Academy'}
                      </div>
                      <div className="text-xs text-slate-500">
                        {pdfLang === 'ar' ? 'الإدارة المالية — سند قبض' : 'Finance & Bursar Office'}
                      </div>
                    </div>
                  </div>
                  <div className={pdfLang === 'ar' ? 'text-left' : 'text-right'}>
                    <div className="text-xs font-bold uppercase text-teal-700">
                      {pdfLang === 'ar' ? 'سند قبض رسوم دراسية' : 'Official Fee Receipt'}
                    </div>
                    <div dir="ltr" className="font-mono text-[11px] font-semibold text-slate-700">
                      {previewReceipt.receiptNo}
                    </div>
                  </div>
                </div>

                <div className="mt-4 grid grid-cols-2 gap-2 rounded-md border border-slate-200 bg-slate-50 px-3.5 py-3 text-xs">
                  <div>
                    <span className="text-slate-500">{pdfLang === 'ar' ? 'الطالب/ة: ' : 'Student: '}</span>
                    <span className="font-semibold text-slate-900">
                      {pdfLang === 'ar' ? previewReceipt.studentNameAr : previewReceipt.studentNameEn}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-500">{pdfLang === 'ar' ? 'الفاتورة: ' : 'Invoice: '}</span>
                    <span dir="ltr" className="inline-block font-mono font-semibold text-slate-900">
                      {previewReceipt.invoiceNo}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-500">{pdfLang === 'ar' ? 'طريقة الدفع: ' : 'Method: '}</span>
                    <span dir="ltr" className="inline-block font-mono text-slate-900">
                      {previewReceipt.paymentMethod}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-500">{pdfLang === 'ar' ? 'الحالة: ' : 'Status: '}</span>
                    <span dir="ltr" className="inline-block font-mono font-semibold text-emerald-700">
                      {previewReceipt.verificationStatus}
                    </span>
                  </div>
                </div>

                <div className="mt-4 flex items-center justify-between rounded-md border-2 border-[#1E3A8A] bg-slate-50 px-4 py-3">
                  <span className="text-xs font-semibold text-slate-600">
                    {pdfLang === 'ar' ? 'المبلغ المستلم' : 'Amount Received'}
                  </span>
                  <span dir="ltr" className="font-mono text-lg font-bold text-[#1E3A8A] tabular-nums">
                    ${previewReceipt.amount.toFixed(2)} USD
                  </span>
                </div>

                <div className="mt-6 grid grid-cols-3 gap-4 pt-4 text-center text-[11px] text-slate-600">
                  <div className="flex flex-col justify-end">
                    <div className="h-10" />
                    <div className="border-t border-slate-300 pt-1.5 font-medium">
                      {pdfLang === 'ar' ? 'أمين الصندوق' : 'Cashier / Bursar'}
                    </div>
                  </div>
                  <div className="flex flex-col items-center justify-end">
                    <div className="mb-1.5 flex h-11 w-11 items-center justify-center rounded-full border-2 border-dashed border-[#1E3A8A]/50 font-mono text-[9px] font-bold text-[#1E3A8A]">
                      STAMP
                    </div>
                    <div className="w-full border-t border-slate-300 pt-1.5 font-medium">
                      {pdfLang === 'ar' ? 'الختم الرسمي' : 'Official Stamp'}
                    </div>
                  </div>
                  <div className="flex flex-col items-center justify-end">
                    <div className="mb-1.5 font-serif text-xs italic text-slate-700">
                      Finance Dept.
                    </div>
                    <div className="w-full border-t border-slate-300 pt-1.5 font-medium">
                      {pdfLang === 'ar' ? 'المدير المالي' : 'Finance Director'}
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Tab 3: HR, Staff Contracts & Monthly Payroll GL Posting */}
      {activeTab === 'payroll' && (
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-6 py-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Monthly Payroll Run — December 2026 ({payrollStatus})
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Total Gross ${payrollRun.totalGross.toFixed(2)} · Unpaid Leave Deductions $
                {payrollRun.totalDeductions.toFixed(2)} · Net Payable ${payrollRun.totalNet.toFixed(2)}
              </p>
            </div>
            <div className="flex items-center gap-2">
              {sector === 'PRIVATE' ? (
                <button
                  type="button"
                  disabled={payrollStatus === 'APPROVED'}
                  onClick={handlePostPayrollToGl}
                  className="rounded-lg bg-[#1E3A8A] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1E3A8A]/90 disabled:opacity-50"
                >
                  {payrollStatus === 'APPROVED'
                    ? 'Posted to GL (5200 / 2200)'
                    : 'Approve & Post Payroll to GL'}
                </button>
              ) : (
                <button
                  type="button"
                  disabled={payrollStatus === 'EXPORTED_MINISTRY'}
                  onClick={handleExportMinistryPayroll}
                  className="rounded-lg bg-teal-700 px-3.5 py-2 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
                >
                  {payrollStatus === 'EXPORTED_MINISTRY'
                    ? 'Exported to Ministry'
                    : 'Export Ministry Attendance Sheet'}
                </button>
              )}
            </div>
          </div>

          {payrollNotice && (
            <div
              role="status"
              className="mx-6 mt-4 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800"
            >
              {payrollNotice}
            </div>
          )}

          <div className="overflow-x-auto p-6">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50/70 font-medium text-slate-500">
                <tr>
                  <th className="px-4 py-3">Employee</th>
                  <th className="px-4 py-3">Contract</th>
                  <th className="px-4 py-3 text-right">Basic ($)</th>
                  <th className="px-4 py-3 text-right">Allowances + OT</th>
                  <th className="px-4 py-3 text-right">Deductions</th>
                  <th className="px-4 py-3 text-right">Net Slip ($)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {payrollRun.slips.map((slip) => (
                  <tr key={slip.staffId}>
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-900">{slip.fullNameEn}</div>
                      <div className="font-mono text-[11px] text-slate-500">
                        {slip.employeeCode} · {slip.designationEn}
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-slate-700">
                      {slip.contractType}
                      {slip.civilServiceGrade ? ` (${slip.civilServiceGrade})` : ''}
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums">
                      {slip.basicSalary.toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums">
                      {(slip.allowancesTotal + slip.overtimeAmount).toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-rose-700">
                      {slip.deductionsTotal > 0 ? `-${slip.deductionsTotal.toFixed(2)}` : '0.00'}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-semibold text-slate-900 tabular-nums">
                      ${slip.netSalary.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 4: Bus Transport Routes, Library ISBN Loans & School Store Inventory */}
      {activeTab === 'operations' && (
        <div className="space-y-6">
          {opsNotice && (
            <div
              role="status"
              className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-xs text-slate-800 shadow-xs"
            >
              {opsNotice}
            </div>
          )}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Bus Routes & Capacity */}
            <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-5">
              <div className="border-b border-slate-200 px-5 py-4">
                <h2 className="text-sm font-semibold text-slate-900">
                  Transport Routes &amp; Seat Capacity
                </h2>
              </div>
              <div className="divide-y divide-slate-100">
                {routes.map((rt) => (
                  <div key={rt.id} className="space-y-2 px-5 py-4 text-xs">
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="font-mono font-semibold text-[#1E3A8A]">{rt.routeCode}</span>{' '}
                        <span className="font-medium text-slate-900">{rt.nameEn}</span>
                      </div>
                      <span className="font-mono text-[11px] font-semibold text-slate-600 tabular-nums">
                        {rt.assignedStudents}/{rt.seatCapacity} seats
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Plate: <span className="font-mono">{rt.vehiclePlate}</span> · Stops:{' '}
                      {rt.stops.join(' → ')}
                    </div>
                    <button
                      type="button"
                      onClick={() => handleAssignBusSeat(rt.id)}
                      className="rounded-md border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-800 hover:bg-slate-50"
                    >
                      Assign Student Seat
                    </button>
                  </div>
                ))}
              </div>
            </div>

            {/* Library ISBN Catalog & School Store Inventory */}
            <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-7">
              <div className="border-b border-slate-200 px-5 py-4">
                <h2 className="text-sm font-semibold text-slate-900">
                  Library ISBN Catalog &amp; School Store ({sector} Mode)
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50/70 font-medium text-slate-500">
                    <tr>
                      <th className="px-4 py-3">Item / ISBN</th>
                      <th className="px-4 py-3">Category</th>
                      <th className="px-4 py-3 text-right">On Hand</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {inventory.map((item) => {
                      const isSale =
                        item.category === 'UNIFORM' ||
                        (item.category === 'TEXTBOOK' && sector === 'PRIVATE');
                      return (
                        <tr key={item.id}>
                          <td className="px-4 py-3">
                            <div className="font-medium text-slate-900">{item.nameEn}</div>
                            <div className="font-mono text-[11px] text-slate-500">
                              {item.sku}
                              {item.isbn ? ` · ISBN ${item.isbn}` : ''}
                            </div>
                          </td>
                          <td className="px-4 py-3 font-mono text-[11px] text-slate-600">
                            {item.category}
                          </td>
                          <td className="px-4 py-3 text-right font-mono font-semibold tabular-nums text-slate-900">
                            {item.quantityOnHand}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <button
                              type="button"
                              disabled={item.quantityOnHand <= 0}
                              onClick={() => handleInventoryAction(item.id)}
                              className="rounded-md bg-[#1E3A8A] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#1E3A8A]/90 disabled:opacity-50"
                            >
                              {isSale
                                ? `Sell ($${item.unitPrice})`
                                : item.category === 'TEXTBOOK'
                                  ? 'Issue Free Loan'
                                  : 'Loan Book'}
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
