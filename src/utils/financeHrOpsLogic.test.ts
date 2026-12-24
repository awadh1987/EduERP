import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  buildInvoiceAndJournal,
  buildPayrollJournalEntry,
  buildStoreSaleJournalEntry,
  calculatePayrollRun,
  collectReceiptIdempotent,
  computeIncomeStatement,
  computeTrialBalance,
  verifyBankTransferReceipt,
} from './financeHrOpsLogic';

const ROOT = path.resolve(process.cwd());

test('Private vs Public invoice recognition applies sibling discount or Ministry Grant GL accounts', () => {
  const priv = buildInvoiceAndJournal({
    id: 'inv-1',
    invoiceNo: 'INV-2026-001',
    studentNameEn: 'Omar Tariq',
    studentNameAr: 'عمر طارق',
    admissionNo: 'ADM-001',
    sector: 'PRIVATE',
    grossAmount: 1000,
    siblingDiscountPercent: 10,
    dueDate: '2027-01-15',
  });
  assert.equal(priv.invoice.fundingSource, 'PARENT');
  assert.equal(priv.invoice.discountAmount, 100);
  assert.equal(priv.invoice.netAmount, 900);

  const pub = buildInvoiceAndJournal({
    id: 'inv-2',
    invoiceNo: 'INV-2026-002',
    studentNameEn: 'Yousef Adel',
    studentNameAr: 'يوسف عادل',
    admissionNo: 'ADM-002',
    sector: 'PUBLIC',
    grossAmount: 400,
    siblingDiscountPercent: 10,
    dueDate: '2027-01-15',
  });
  assert.equal(pub.invoice.fundingSource, 'MINISTRY_GRANT');
  assert.equal(pub.invoice.discountAmount, 0);
  assert.equal(pub.journal.lines[0].accountCode, '1210');
  assert.equal(pub.journal.lines[1].accountCode, '4400');

  const tb = computeTrialBalance([priv.journal, pub.journal]);
  assert.equal(tb.isBalanced, true);
  assert.equal(tb.totalDebit, 1400);
  assert.equal(tb.totalCredit, 1400);
});

test('idempotent receipt collection prevents duplicates and holds BANK_TRANSFER in verification queue until approved', () => {
  const { invoice, journal: invJe } = buildInvoiceAndJournal({
    id: 'inv-10',
    invoiceNo: 'INV-2026-010',
    studentNameEn: 'Layla Tariq',
    studentNameAr: 'ليلى طارق',
    admissionNo: 'ADM-010',
    sector: 'PRIVATE',
    grossAmount: 500,
    siblingDiscountPercent: 0,
    dueDate: '2027-01-20',
  });

  // 1. Bank transfer goes to PENDING_VERIFICATION without changing invoice paidAmount
  const first = collectReceiptIdempotent({
    invoice,
    existingReceipts: [],
    amount: 300,
    paymentMethod: 'BANK_TRANSFER',
    externalReference: 'BNK-99102',
    idempotencyKey: 'idem-001',
    receiptNo: 'CLOUD-RCP-001',
  });
  assert.equal(first.idempotentReplay, false);
  assert.equal(first.receipt?.verificationStatus, 'PENDING_VERIFICATION');
  assert.equal(first.updatedInvoice.paidAmount, 0);
  assert.equal(first.journal, undefined);

  // 2. Replaying same idempotency key returns existing receipt without error or duplication
  const replay = collectReceiptIdempotent({
    invoice: first.updatedInvoice,
    existingReceipts: [first.receipt!],
    amount: 300,
    paymentMethod: 'BANK_TRANSFER',
    externalReference: 'BNK-99102',
    idempotencyKey: 'idem-001',
    receiptNo: 'CLOUD-RCP-002',
  });
  assert.equal(replay.idempotentReplay, true);
  assert.equal(replay.receipt?.receiptNo, 'CLOUD-RCP-001');

  // 3. Approving pending bank transfer updates invoice and posts Dr 1102 / Cr 1200
  const verified = verifyBankTransferReceipt(first.receipt!, first.updatedInvoice, 'APPROVE');
  assert.equal(verified.updatedReceipt.verificationStatus, 'VERIFIED');
  assert.equal(verified.updatedInvoice.paidAmount, 300);
  assert.equal(verified.updatedInvoice.status, 'PARTIAL');
  assert.ok(verified.journal);

  const tb = computeTrialBalance([invJe, verified.journal!]);
  assert.equal(tb.isBalanced, true);
  assert.equal(tb.totalDebit, 800);
});

test('payroll calculation deducts unpaid days accurately and posts balanced GL payroll and store entries', () => {
  const run = calculatePayrollRun(
    [
      {
        id: 'st-1',
        employeeCode: 'EMP-001',
        fullNameEn: 'Dr. Nadia Al-Harbi',
        designationEn: 'Senior Math Teacher',
        contractType: 'FULL_TIME',
        basicSalary: 1500,
        allowancesTotal: 300,
        overtimeAmount: 100,
        unpaidDays: 2, // 1500/30 * 2 = 100
      },
    ],
    30,
  );
  assert.equal(run.totalGross, 1900);
  assert.equal(run.totalDeductions, 100);
  assert.equal(run.totalNet, 1800);

  const payJe = buildPayrollJournalEntry('2026-12', run.totalNet);
  const storeJe = buildStoreSaleJournalEntry('UNIF-M', 75, 1);
  const isReport = computeIncomeStatement([payJe, storeJe]);
  assert.equal(isReport.totalRevenue, 75);
  assert.equal(isReport.totalExpense, 1800);
  assert.equal(isReport.netSurplus, -1725);
});

test('Phase 4 backend GL service, routers, and WeasyPrint fee receipt template define all required symbols', () => {
  const glSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/finance/gl_service.py'), 'utf-8');
  const finSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/finance/router.py'), 'utf-8');
  const hrSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/hr/router.py'), 'utf-8');
  const opsSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/operations/router.py'), 'utf-8');
  const tplSrc = fs.readFileSync(path.join(ROOT, 'backend/app/templates/pdf/fee_receipt_template.html'), 'utf-8');

  assert.match(glSrc, /def validate_balanced_lines/);
  assert.match(glSrc, /async def post_journal_entry/);
  assert.match(glSrc, /async def compute_trial_balance/);
  assert.match(glSrc, /async def compute_income_statement/);

  assert.match(finSrc, /@finance_router\.post\("\/fee-structures"/);
  assert.match(finSrc, /@finance_router\.post\(\s*"\/fee-structures\/\{fee_structure_id\}\/installments\/generate"/);
  assert.match(finSrc, /@finance_router\.post\("\/invoices"/);
  assert.match(finSrc, /@finance_router\.post\("\/receipts"/);
  assert.match(finSrc, /@finance_router\.patch\("\/receipts\/\{receipt_id\}\/verify"/);
  assert.match(finSrc, /@finance_router\.get\("\/receipts\/\{receipt_id\}\/pdf"/);
  assert.match(finSrc, /@finance_router\.get\("\/reports\/trial-balance"/);
  assert.match(finSrc, /@finance_router\.get\("\/reports\/income-statement"/);
  assert.match(finSrc, /hmac\.compare_digest/);
  assert.match(finSrc, /_safe_weasyprint_url_fetcher/);

  assert.match(hrSrc, /@hr_router\.post\("\/staff"/);
  assert.match(hrSrc, /@hr_router\.post\("\/payroll\/runs\/generate"/);
  assert.match(hrSrc, /@hr_router\.post\("\/payroll\/runs\/\{run_id\}\/post-gl"/);
  assert.match(hrSrc, /@hr_router\.post\("\/payroll\/runs\/\{run_id\}\/export-ministry"/);

  assert.match(opsSrc, /@operations_router\.post\("\/transport\/routes"/);
  assert.match(opsSrc, /@operations_router\.post\("\/transport\/assignments"/);
  assert.match(opsSrc, /@operations_router\.post\("\/library\/loans"/);
  assert.match(opsSrc, /@operations_router\.post\("\/inventory\/transactions"/);

  assert.match(tplSrc, /dir="\{\{ 'rtl' if lang == 'ar' else 'ltr' \}\}"/);
  assert.match(tplSrc, /official_stamp_url/);
});
