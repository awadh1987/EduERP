/**
 * Pure domain logic mirroring Phase 4 Finance (Double-Entry GL, Public vs. Private rules,
 * Idempotent Receipts, Bank Transfer Verification Queue), HR/Payroll, and Campus Operations
 * (Transport, Library ISBN Loans, School Store Inventory).
 */

export type InstitutionSector = 'PRIVATE' | 'PUBLIC';
export type FundingSource = 'PARENT' | 'MINISTRY_GRANT' | 'SCHOLARSHIP';
export type PaymentMethod =
  | 'CASH'
  | 'BANK_TRANSFER'
  | 'CHEQUE'
  | 'ONLINE_GATEWAY'
  | 'MOBILE_WALLET';

export interface JournalLine {
  accountCode: string;
  accountNameEn: string;
  accountType: 'ASSET' | 'LIABILITY' | 'EQUITY' | 'REVENUE' | 'EXPENSE';
  debit: number;
  credit: number;
}

export interface JournalEntryRecord {
  id: string;
  entryNo: string;
  entryDate: string;
  referenceType: 'INVOICE' | 'PAYMENT' | 'PAYROLL' | 'INVENTORY' | 'GRANT';
  description: string;
  lines: JournalLine[];
}

export interface StudentInvoiceRecord {
  id: string;
  invoiceNo: string;
  studentNameEn: string;
  studentNameAr: string;
  admissionNo: string;
  fundingSource: FundingSource;
  grossAmount: number;
  discountAmount: number;
  netAmount: number;
  paidAmount: number;
  dueDate: string;
  status: 'UNPAID' | 'PARTIAL' | 'PAID';
}

export interface PaymentReceiptRecord {
  id: string;
  receiptNo: string;
  invoiceId: string;
  invoiceNo: string;
  studentNameEn: string;
  studentNameAr: string;
  admissionNo: string;
  fundingSource: FundingSource;
  amount: number;
  paymentMethod: PaymentMethod;
  externalReference: string;
  verificationStatus: 'PENDING_VERIFICATION' | 'VERIFIED' | 'REJECTED';
  idempotencyKey: string;
  paidAt: string;
}

export interface TrialBalanceRow {
  code: string;
  nameEn: string;
  accountType: JournalLine['accountType'];
  totalDebit: number;
  totalCredit: number;
  netBalance: number;
}

export interface TrialBalanceReport {
  rows: TrialBalanceRow[];
  totalDebit: number;
  totalCredit: number;
  isBalanced: boolean;
}

export interface IncomeStatementReport {
  revenues: Array<{ code: string; nameEn: string; amount: number }>;
  expenses: Array<{ code: string; nameEn: string; amount: number }>;
  totalRevenue: number;
  totalExpense: number;
  netSurplus: number;
}

export interface StaffPayrollInput {
  id: string;
  employeeCode: string;
  fullNameEn: string;
  designationEn: string;
  contractType: 'FULL_TIME' | 'PART_TIME' | 'CIVIL_SERVICE';
  civilServiceGrade?: string;
  basicSalary: number;
  allowancesTotal: number;
  overtimeAmount: number;
  unpaidDays: number;
}

export interface StaffSalarySlip {
  staffId: string;
  employeeCode: string;
  fullNameEn: string;
  designationEn: string;
  contractType: StaffPayrollInput['contractType'];
  civilServiceGrade?: string;
  basicSalary: number;
  allowancesTotal: number;
  overtimeAmount: number;
  grossSalary: number;
  deductionsTotal: number;
  netSalary: number;
}

export interface BusRouteRecord {
  id: string;
  routeCode: string;
  nameEn: string;
  vehiclePlate: string;
  seatCapacity: number;
  assignedStudents: number;
  stops: string[];
}

export interface StoreInventoryItem {
  id: string;
  sku: string;
  category: 'UNIFORM' | 'TEXTBOOK' | 'LIBRARY_BOOK';
  isbn?: string;
  nameEn: string;
  quantityOnHand: number;
  reorderLevel: number;
  unitPrice: number;
}

const COA_META: Record<
  string,
  { nameEn: string; accountType: JournalLine['accountType'] }
> = {
  '1101': { nameEn: 'Main Cash Box', accountType: 'ASSET' },
  '1102': { nameEn: 'Bank Current Accounts', accountType: 'ASSET' },
  '1103': { nameEn: 'Online Payment Gateway Clearing', accountType: 'ASSET' },
  '1200': { nameEn: 'Student Tuition Receivable', accountType: 'ASSET' },
  '1210': { nameEn: 'Ministry Grants Receivable', accountType: 'ASSET' },
  '2200': { nameEn: 'Salaries & Payroll Payable', accountType: 'LIABILITY' },
  '4100': { nameEn: 'Tuition Fee Revenue', accountType: 'REVENUE' },
  '4300': { nameEn: 'Books & Uniform Sales', accountType: 'REVENUE' },
  '4400': { nameEn: 'Government Capitation Grants', accountType: 'REVENUE' },
  '5100': { nameEn: 'Scholarships & Sibling Discounts', accountType: 'EXPENSE' },
  '5200': { nameEn: 'Academic & Admin Salaries', accountType: 'EXPENSE' },
};

export function roundMoney(val: number): number {
  return Math.round((val + Number.EPSILON) * 100) / 100;
}

function makeLine(accountCode: string, debit: number, credit: number): JournalLine {
  const meta = COA_META[accountCode] ?? {
    nameEn: `GL ${accountCode}`,
    accountType: 'ASSET' as const,
  };
  return {
    accountCode,
    accountNameEn: meta.nameEn,
    accountType: meta.accountType,
    debit: roundMoney(debit),
    credit: roundMoney(credit),
  };
}

export function buildInvoiceAndJournal(params: {
  id: string;
  invoiceNo: string;
  studentNameEn: string;
  studentNameAr: string;
  admissionNo: string;
  sector: InstitutionSector;
  grossAmount: number;
  siblingDiscountPercent: number;
  dueDate: string;
}): { invoice: StudentInvoiceRecord; journal: JournalEntryRecord } {
  const gross = roundMoney(Math.max(0, params.grossAmount));
  const fundingSource: FundingSource =
    params.sector === 'PUBLIC' ? 'MINISTRY_GRANT' : 'PARENT';
  const discount =
    fundingSource === 'PARENT'
      ? roundMoney((gross * Math.max(0, Math.min(100, params.siblingDiscountPercent))) / 100)
      : 0;
  const net = roundMoney(Math.max(0, gross - discount));

  const invoice: StudentInvoiceRecord = {
    id: params.id,
    invoiceNo: params.invoiceNo,
    studentNameEn: params.studentNameEn,
    studentNameAr: params.studentNameAr,
    admissionNo: params.admissionNo,
    fundingSource,
    grossAmount: gross,
    discountAmount: discount,
    netAmount: net,
    paidAmount: 0,
    dueDate: params.dueDate,
    status: net === 0 ? 'PAID' : 'UNPAID',
  };

  const lines: JournalLine[] = [];
  const isGrant = fundingSource === 'MINISTRY_GRANT';
  if (net > 0) {
    lines.push(makeLine(isGrant ? '1210' : '1200', net, 0));
  }
  if (discount > 0) {
    lines.push(makeLine('5100', discount, 0));
  }
  lines.push(makeLine(isGrant ? '4400' : '4100', 0, gross));

  const journal: JournalEntryRecord = {
    id: `je-${params.id}`,
    entryNo: `INV-JE-${params.invoiceNo}`,
    entryDate: '2026-12-24',
    referenceType: isGrant ? 'GRANT' : 'INVOICE',
    description: `Recognize ${isGrant ? 'Ministry Capitation Grant' : 'Student Tuition Invoice'} ${params.invoiceNo}`,
    lines,
  };

  return { invoice, journal };
}

export function paymentMethodToAccount(method: PaymentMethod): string {
  switch (method) {
    case 'CASH':
      return '1101';
    case 'BANK_TRANSFER':
    case 'CHEQUE':
      return '1102';
    case 'ONLINE_GATEWAY':
    case 'MOBILE_WALLET':
      return '1103';
  }
}

export function collectReceiptIdempotent(params: {
  invoice: StudentInvoiceRecord;
  existingReceipts: PaymentReceiptRecord[];
  amount: number;
  paymentMethod: PaymentMethod;
  externalReference: string;
  idempotencyKey: string;
  receiptNo: string;
}): {
  error?: string;
  idempotentReplay: boolean;
  receipt?: PaymentReceiptRecord;
  updatedInvoice: StudentInvoiceRecord;
  journal?: JournalEntryRecord;
} {
  const replay = params.existingReceipts.find(
    (r) => r.idempotencyKey === params.idempotencyKey.trim() && params.idempotencyKey.trim() !== '',
  );
  if (replay) {
    return {
      idempotentReplay: true,
      receipt: replay,
      updatedInvoice: params.invoice,
    };
  }

  const payAmt = roundMoney(params.amount);
  const remaining = roundMoney(params.invoice.netAmount - params.invoice.paidAmount);
  if (payAmt <= 0) {
    return { error: 'Payment amount must be greater than zero.', idempotentReplay: false, updatedInvoice: params.invoice };
  }
  if (payAmt > remaining) {
    return {
      error: `Payment (${payAmt.toFixed(2)}) exceeds remaining invoice balance (${remaining.toFixed(2)}).`,
      idempotentReplay: false,
      updatedInvoice: params.invoice,
    };
  }

  const isPending = params.paymentMethod === 'BANK_TRANSFER';
  const receipt: PaymentReceiptRecord = {
    id: `rcp-${Date.now()}-${params.existingReceipts.length + 1}`,
    receiptNo: params.receiptNo,
    invoiceId: params.invoice.id,
    invoiceNo: params.invoice.invoiceNo,
    studentNameEn: params.invoice.studentNameEn,
    studentNameAr: params.invoice.studentNameAr,
    admissionNo: params.invoice.admissionNo,
    fundingSource: params.invoice.fundingSource,
    amount: payAmt,
    paymentMethod: params.paymentMethod,
    externalReference: params.externalReference.trim() || 'CASH-DESK',
    verificationStatus: isPending ? 'PENDING_VERIFICATION' : 'VERIFIED',
    idempotencyKey: params.idempotencyKey.trim(),
    paidAt: '2026-12-24 10:15',
  };

  if (isPending) {
    return {
      idempotentReplay: false,
      receipt,
      updatedInvoice: params.invoice,
    };
  }

  const newPaid = roundMoney(params.invoice.paidAmount + payAmt);
  const updatedInvoice: StudentInvoiceRecord = {
    ...params.invoice,
    paidAmount: newPaid,
    status: newPaid >= params.invoice.netAmount ? 'PAID' : 'PARTIAL',
  };

  const journal: JournalEntryRecord = {
    id: `je-${receipt.id}`,
    entryNo: `RCP-JE-${receipt.receiptNo}`,
    entryDate: '2026-12-24',
    referenceType: 'PAYMENT',
    description: `Receipt ${receipt.receiptNo} via ${receipt.paymentMethod}`,
    lines: [
      makeLine(paymentMethodToAccount(receipt.paymentMethod), payAmt, 0),
      makeLine(receipt.fundingSource === 'MINISTRY_GRANT' ? '1210' : '1200', 0, payAmt),
    ],
  };

  return { idempotentReplay: false, receipt, updatedInvoice, journal };
}

export function verifyBankTransferReceipt(
  receipt: PaymentReceiptRecord,
  invoice: StudentInvoiceRecord,
  decision: 'APPROVE' | 'REJECT',
): {
  updatedReceipt: PaymentReceiptRecord;
  updatedInvoice: StudentInvoiceRecord;
  journal?: JournalEntryRecord;
} {
  if (decision === 'REJECT') {
    return {
      updatedReceipt: { ...receipt, verificationStatus: 'REJECTED' },
      updatedInvoice: invoice,
    };
  }

  const newPaid = roundMoney(invoice.paidAmount + receipt.amount);
  const updatedInvoice: StudentInvoiceRecord = {
    ...invoice,
    paidAmount: newPaid,
    status: newPaid >= invoice.netAmount ? 'PAID' : 'PARTIAL',
  };
  const updatedReceipt: PaymentReceiptRecord = {
    ...receipt,
    verificationStatus: 'VERIFIED',
  };
  const journal: JournalEntryRecord = {
    id: `je-ver-${receipt.id}`,
    entryNo: `RCP-JE-${receipt.receiptNo}`,
    entryDate: '2026-12-24',
    referenceType: 'PAYMENT',
    description: `Verified Bank Transfer ${receipt.receiptNo} (${receipt.externalReference})`,
    lines: [
      makeLine('1102', receipt.amount, 0),
      makeLine(invoice.fundingSource === 'MINISTRY_GRANT' ? '1210' : '1200', 0, receipt.amount),
    ],
  };
  return { updatedReceipt, updatedInvoice, journal };
}

export function computeTrialBalance(entries: JournalEntryRecord[]): TrialBalanceReport {
  const byCode = new Map<string, TrialBalanceRow>();
  for (const entry of entries) {
    for (const line of entry.lines) {
      const curr = byCode.get(line.accountCode) ?? {
        code: line.accountCode,
        nameEn: line.accountNameEn,
        accountType: line.accountType,
        totalDebit: 0,
        totalCredit: 0,
        netBalance: 0,
      };
      curr.totalDebit = roundMoney(curr.totalDebit + line.debit);
      curr.totalCredit = roundMoney(curr.totalCredit + line.credit);
      curr.netBalance =
        curr.accountType === 'ASSET' || curr.accountType === 'EXPENSE'
          ? roundMoney(curr.totalDebit - curr.totalCredit)
          : roundMoney(curr.totalCredit - curr.totalDebit);
      byCode.set(line.accountCode, curr);
    }
  }
  const rows = Array.from(byCode.values()).sort((a, b) => a.code.localeCompare(b.code));
  const totalDebit = roundMoney(rows.reduce((acc, r) => acc + r.totalDebit, 0));
  const totalCredit = roundMoney(rows.reduce((acc, r) => acc + r.totalCredit, 0));
  return {
    rows,
    totalDebit,
    totalCredit,
    isBalanced: Math.abs(totalDebit - totalCredit) < 0.005,
  };
}

export function computeIncomeStatement(entries: JournalEntryRecord[]): IncomeStatementReport {
  const tb = computeTrialBalance(entries);
  const revenues = tb.rows
    .filter((r) => r.accountType === 'REVENUE')
    .map((r) => ({ code: r.code, nameEn: r.nameEn, amount: roundMoney(r.totalCredit - r.totalDebit) }));
  const expenses = tb.rows
    .filter((r) => r.accountType === 'EXPENSE')
    .map((r) => ({ code: r.code, nameEn: r.nameEn, amount: roundMoney(r.totalDebit - r.totalCredit) }));
  const totalRevenue = roundMoney(revenues.reduce((s, r) => s + r.amount, 0));
  const totalExpense = roundMoney(expenses.reduce((s, e) => s + e.amount, 0));
  return {
    revenues,
    expenses,
    totalRevenue,
    totalExpense,
    netSurplus: roundMoney(totalRevenue - totalExpense),
  };
}

export function calculatePayrollRun(
  staffList: StaffPayrollInput[],
  daysInMonth = 30,
): {
  slips: StaffSalarySlip[];
  totalGross: number;
  totalDeductions: number;
  totalNet: number;
} {
  const slips: StaffSalarySlip[] = staffList.map((st) => {
    const grossSalary = roundMoney(st.basicSalary + st.allowancesTotal + st.overtimeAmount);
    const dailyRate = daysInMonth > 0 ? st.basicSalary / daysInMonth : 0;
    const deductionsTotal = roundMoney(Math.min(grossSalary, dailyRate * Math.max(0, st.unpaidDays)));
    const netSalary = roundMoney(Math.max(0, grossSalary - deductionsTotal));
    return {
      staffId: st.id,
      employeeCode: st.employeeCode,
      fullNameEn: st.fullNameEn,
      designationEn: st.designationEn,
      contractType: st.contractType,
      civilServiceGrade: st.civilServiceGrade,
      basicSalary: roundMoney(st.basicSalary),
      allowancesTotal: roundMoney(st.allowancesTotal),
      overtimeAmount: roundMoney(st.overtimeAmount),
      grossSalary,
      deductionsTotal,
      netSalary,
    };
  });

  return {
    slips,
    totalGross: roundMoney(slips.reduce((s, x) => s + x.grossSalary, 0)),
    totalDeductions: roundMoney(slips.reduce((s, x) => s + x.deductionsTotal, 0)),
    totalNet: roundMoney(slips.reduce((s, x) => s + x.netSalary, 0)),
  };
}

export function buildPayrollJournalEntry(periodLabel: string, totalNet: number): JournalEntryRecord {
  const net = roundMoney(totalNet);
  return {
    id: `je-pay-${periodLabel}`,
    entryNo: `PAY-JE-${periodLabel}`,
    entryDate: '2026-12-24',
    referenceType: 'PAYROLL',
    description: `Monthly Payroll Accrual for ${periodLabel}`,
    lines: [makeLine('5200', net, 0), makeLine('2200', 0, net)],
  };
}

export function buildStoreSaleJournalEntry(
  sku: string,
  amount: number,
  seq: number,
): JournalEntryRecord {
  const amt = roundMoney(amount);
  return {
    id: `je-pos-${seq}`,
    entryNo: `POS-JE-${sku}-${seq}`,
    entryDate: '2026-12-24',
    referenceType: 'INVENTORY',
    description: `School Store Sale (${sku})`,
    lines: [makeLine('1101', amt, 0), makeLine('4300', 0, amt)],
  };
}
