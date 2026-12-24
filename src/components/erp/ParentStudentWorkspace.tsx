import { useState, type FormEvent } from 'react';
import {
  BookOpen,
  CheckCircle2,
  CreditCard,
  FileText,
  Globe,
  GraduationCap,
  LogOut,
  Terminal,
  Upload,
} from 'lucide-react';
import type {
  PortalBankReceipt,
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';
import { submitBankTransferSlip } from '../../utils/frontendPortalsLogic';
import {
  buildReportCardPayload,
  formatMoney,
  type ReportCardPayload,
} from '../../utils/liveErpAppLogic';

interface ParentStudentWorkspaceProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  brand: SchoolBrandPreset;
  receipts: PortalBankReceipt[];
  onReceiptsChange: (next: PortalBankReceipt[]) => void;
  onOpenReportCard: (payload: ReportCardPayload) => void;
  onNavigate: (route: PortalRoute) => void;
  onOpenDevMode: () => void;
}

const CHILDREN = [
  {
    id: 'child-salma',
    admissionNo: 'ADM-2026-0041',
    nameAr: 'سلمى عبدالله اليافعي',
    nameEn: 'Salma Abdullah Al-Yafei',
    gradeAr: 'الصف السادس - ب (بنات)',
    gradeEn: 'Grade 6 - B (Girls)',
    attendancePct: 98,
    gpa: 3.85,
    pendingHomework: 2,
    balanceDueYer: 145000,
    scores: [
      { code: 'MATH', subjectAr: 'الرياضيات المتقدمة', subjectEn: 'Mathematics', score: 96 },
      { code: 'SCI', subjectAr: 'العلوم والمختبر', subjectEn: 'Integrated Science', score: 95 },
      { code: 'ARB', subjectAr: 'اللغة العربية', subjectEn: 'Arabic Language', score: 98 },
      { code: 'ENG', subjectAr: 'اللغة الإنجليزية', subjectEn: 'English Language', score: 93 },
      { code: 'ICT', subjectAr: 'الحاسوب والروبوتيك', subjectEn: 'Computing & Robotics', score: 97 },
    ],
  },
  {
    id: 'child-yousef',
    admissionNo: 'ADM-2026-0089',
    nameAr: 'يوسف عبدالله اليافعي',
    nameEn: 'Yousef Abdullah Al-Yafei',
    gradeAr: 'الصف الرابع - أ (بنين)',
    gradeEn: 'Grade 4 - A (Boys)',
    attendancePct: 96,
    gpa: 3.62,
    pendingHomework: 1,
    balanceDueYer: 120000,
    scores: [
      { code: 'MATH', subjectAr: 'الرياضيات', subjectEn: 'Mathematics', score: 91 },
      { code: 'SCI', subjectAr: 'العلوم', subjectEn: 'Science', score: 90 },
      { code: 'ARB', subjectAr: 'اللغة العربية', subjectEn: 'Arabic Language', score: 94 },
      { code: 'ENG', subjectAr: 'اللغة الإنجليزية', subjectEn: 'English Language', score: 88 },
      { code: 'ICT', subjectAr: 'مهارات الحاسوب', subjectEn: 'Computer Skills', score: 92 },
    ],
  },
];

const HOMEWORK_LIST = [
  {
    id: 'hw-1',
    subjectAr: 'الرياضيات',
    subjectEn: 'Mathematics',
    titleAr: 'تمارين الكسور العشرية والنسب المئوية (صفحة 44)',
    titleEn: 'Decimals & Percentages Practice Set (Page 44)',
    dueAr: 'الخميس · 10 سبتمبر',
    dueEn: 'Thu · Sep 10',
    statusAr: 'قيد التسليم',
    statusEn: 'Pending',
  },
  {
    id: 'hw-2',
    subjectAr: 'العلوم والمختبر',
    subjectEn: 'Integrated Science',
    titleAr: 'تقرير تجربة الدوائر الكهربائية البسيطة',
    titleEn: 'Simple Electric Circuits Lab Report',
    dueAr: 'الأحد · 13 سبتمبر',
    dueEn: 'Sun · Sep 13',
    statusAr: 'قيد التسليم',
    statusEn: 'Pending',
  },
  {
    id: 'hw-3',
    subjectAr: 'اللغة الإنجليزية',
    subjectEn: 'English Language',
    titleAr: 'اختبار قراءة قصير عبر المنصة (الوحدة 2)',
    titleEn: 'Online Reading Comprehension Quiz (Unit 2)',
    dueAr: 'مكتمل · 19/20',
    dueEn: 'Completed · 19/20',
    statusAr: 'تم التصحيح',
    statusEn: 'Graded',
  },
];

export function ParentStudentWorkspace({
  locale,
  onToggleLocale,
  brand,
  receipts,
  onReceiptsChange,
  onOpenReportCard,
  onNavigate,
  onOpenDevMode,
}: ParentStudentWorkspaceProps) {
  const isAr = locale === 'ar';
  const [activeChildId, setActiveChildId] = useState<string>(CHILDREN[0].id);
  const [activeTab, setActiveTab] = useState<'academics' | 'finance'>('academics');
  const [bankRef, setBankRef] = useState('');
  const [amountInput, setAmountInput] = useState('145000');
  const [slipNotice, setSlipNotice] = useState<string | null>(null);

  const child = CHILDREN.find((c) => c.id === activeChildId) ?? CHILDREN[0];

  function handleOpenPdf() {
    const payload = buildReportCardPayload({
      studentNameAr: child.nameAr,
      studentNameEn: child.nameEn,
      admissionNo: child.admissionNo,
      gradeAr: child.gradeAr,
      gradeEn: child.gradeEn,
      attendancePct: child.attendancePct,
      scores: child.scores,
    });
    onOpenReportCard(payload);
  }

  function handleUploadReceipt(e: FormEvent) {
    e.preventDefault();
    const numericAmount = Number(amountInput) || 0;
    if (!bankRef.trim() || numericAmount <= 0) return;

    const updated = submitBankTransferSlip(receipts, {
      studentId: child.id,
      studentNameEn: child.nameEn,
      studentNameAr: child.nameAr,
      installmentLabelEn: 'Tuition Installment Payment',
      installmentLabelAr: 'دفعة قسط دراسي',
      referenceNo: bankRef.trim(),
      amount: numericAmount,
      proofFileName: `${bankRef.trim().toLowerCase()}.jpg`,
    });
    if (!updated.ok) {
      setSlipNotice(updated.error);
      return;
    }
    onReceiptsChange(updated.nextList);
    setBankRef('');
    setSlipNotice(
      isAr
        ? `تم رفع إيصال التحويل (${updated.receipt.referenceNo}) وإرساله إلى قسم المحاسبة للتحقق.`
        : `Transfer receipt (${updated.receipt.referenceNo}) submitted to the Finance verification queue.`,
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Top Bar */}
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-4 sm:px-6">
          <div className="flex items-center gap-3 min-w-0">
            <span
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-white"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <GraduationCap className="h-4 w-4" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <div className="truncate font-display text-sm font-bold text-slate-900">
                {isAr ? 'بوابة ولي الأمر والطالب' : 'Parent & Student Portal'}
              </div>
              <div className="truncate text-xs text-slate-500">
                {isAr ? brand.nameAr : brand.nameEn}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 sm:gap-3 shrink-0">
            <button
              type="button"
              onClick={onToggleLocale}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 whitespace-nowrap"
            >
              <Globe className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'English' : 'العربية'}</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate('/login')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'تبديل الدور' : 'Switch Role'}</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {/* Children Selector */}
        <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div>
            <h1 className="font-display text-2xl font-bold text-slate-900">
              {isAr ? 'مرحباً، أ. عبدالله اليافعي' : 'Welcome, Abdullah Al-Yafei'}
            </h1>
            <p className="text-sm text-slate-600">
              {isAr
                ? 'تابع الحضور، الواجبات، الشهادات، وسداد الأقساط الدراسية لأبنائك.'
                : 'Track daily attendance, homework, report cards, and tuition installments.'}
            </p>
          </div>

          <div className="flex flex-wrap gap-2">
            {CHILDREN.map((c) => {
              const selected = c.id === child.id;
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => {
                    setActiveChildId(c.id);
                    setAmountInput(String(c.balanceDueYer));
                  }}
                  className={`rounded-xl border px-4 py-2.5 text-start transition-colors ${
                    selected
                      ? 'border-slate-900 bg-white shadow-sm'
                      : 'border-slate-200 bg-white/70 hover:bg-white'
                  }`}
                >
                  <div className="text-sm font-bold text-slate-900">
                    {isAr ? c.nameAr : c.nameEn}
                  </div>
                  <div className="text-xs text-slate-500">
                    {isAr ? c.gradeAr : c.gradeEn}
                  </div>
                </button>
              );
            })}
          </div>
        </section>

        {/* KPI Strip */}
        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'نسبة الحضور الفصلي' : 'Term Attendance'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-emerald-700 tabular-nums">
              {child.attendancePct}%
            </div>
            <div className="mt-1 text-xs text-slate-500">
              {isAr ? 'لا توجد أيام غياب غير مبرر' : 'Zero unexcused absences'}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'المعدل التراكمي' : 'Current GPA'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
              {child.gpa.toFixed(2)} / 4.00
            </div>
            <button
              type="button"
              onClick={handleOpenPdf}
              className="mt-1 text-xs font-semibold hover:underline"
              style={{ color: 'var(--brand-primary)' }}
            >
              {isAr ? 'معاينة الشهادة (PDF)' : 'Preview Report Card PDF'}
            </button>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'واجبات قيد التسليم' : 'Upcoming Assignments'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
              {child.pendingHomework}
            </div>
            <div className="mt-1 text-xs text-slate-500">
              {isAr ? 'التسليم القادم: الخميس' : 'Next due: Thursday'}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'الرصيد المتبقي للأقساط' : 'Installment Balance Due'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
              {formatMoney(child.balanceDueYer, 'YER', locale)}
            </div>
            <button
              type="button"
              onClick={() => setActiveTab('finance')}
              className="mt-1 text-xs font-semibold hover:underline"
              style={{ color: 'var(--brand-primary)' }}
            >
              {isAr ? 'رفع إيصال تحويل بنكي' : 'Upload bank transfer slip'}
            </button>
          </div>
        </section>

        {/* Tabs */}
        <div className="flex items-center gap-2 border-b border-slate-200">
          <button
            type="button"
            onClick={() => setActiveTab('academics')}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-3 text-sm font-semibold transition-colors ${
              activeTab === 'academics'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <BookOpen className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'الأداء الأكاديمي والواجبات' : 'Academics, Grades & Homework'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('finance')}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-3 text-sm font-semibold transition-colors ${
              activeTab === 'finance'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <CreditCard className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'الأقساط وإيصالات التحويل' : 'Tuition & Bank Transfers'}</span>
          </button>
        </div>

        {activeTab === 'academics' ? (
          <div className="grid gap-6 lg:grid-cols-12">
            {/* Homework List */}
            <div className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-7 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'الواجبات والاختبارات القصيرة' : 'Homework & Online Quizzes'}
                </h2>
              </div>
              <div className="divide-y divide-slate-100">
                {HOMEWORK_LIST.map((hw) => (
                  <div key={hw.id} className="flex items-start justify-between gap-4 py-3.5">
                    <div className="space-y-0.5">
                      <div className="text-xs font-semibold text-slate-500">
                        {isAr ? hw.subjectAr : hw.subjectEn} · {isAr ? hw.dueAr : hw.dueEn}
                      </div>
                      <div className="text-sm font-semibold text-slate-900">
                        {isAr ? hw.titleAr : hw.titleEn}
                      </div>
                    </div>
                    <span
                      className={`text-xs font-semibold shrink-0 ${
                        hw.statusEn === 'Graded' ? 'text-emerald-700' : 'text-amber-700'
                      }`}
                    >
                      {isAr ? hw.statusAr : hw.statusEn}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            {/* Term Grades + PDF Action */}
            <div className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-5 space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'ملخص الدرجات الفصلية' : 'Term Grade Summary'}
                </h2>
                <button
                  type="button"
                  onClick={handleOpenPdf}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isAr ? 'الشهادة PDF' : 'Report Card PDF'}</span>
                </button>
              </div>

              <div className="divide-y divide-slate-100 text-sm">
                {child.scores.map((s) => (
                  <div key={s.code} className="flex items-center justify-between py-2.5">
                    <span className="text-slate-700">{isAr ? s.subjectAr : s.subjectEn}</span>
                    <span className="font-bold text-slate-900 tabular-nums">{s.score} / 100</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-12">
            {/* Upload Transfer Slip Form */}
            <form
              onSubmit={handleUploadReceipt}
              className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-5 space-y-4"
            >
              <div className="space-y-1">
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'رفع إيصال تحويل بنكي' : 'Submit Bank Transfer Receipt'}
                </h2>
                <p className="text-xs text-slate-500">
                  {isAr
                    ? 'يصل الإيصال مباشرة إلى طابور التحقق المالي في إدارة المدرسة.'
                    : 'Uploaded receipts route directly into the School Finance verification queue.'}
                </p>
              </div>

              {slipNotice && (
                <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{slipNotice}</span>
                </div>
              )}

              <div>
                <label
                  htmlFor="slip-ref"
                  className="block text-xs font-semibold text-slate-700 mb-1.5"
                >
                  {isAr ? 'رقم مرجع التحويل البنكي *' : 'Bank Transfer Reference *'}
                </label>
                <input
                  id="slip-ref"
                  type="text"
                  required
                  value={bankRef}
                  onChange={(e) => setBankRef(e.target.value)}
                  placeholder="KUR-2026-88421"
                  className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="slip-amt"
                  className="block text-xs font-semibold text-slate-700 mb-1.5"
                >
                  {isAr
                    ? 'المبلغ المحوّل (YER) *'
                    : 'Transferred Amount (YER) *'}
                </label>
                <input
                  id="slip-amt"
                  type="number"
                  min={1}
                  required
                  value={amountInput}
                  onChange={(e) => setAmountInput(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 tabular-nums focus:border-slate-900 focus:outline-none"
                />
              </div>

              <button
                type="submit"
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-sm font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <Upload className="h-4 w-4" aria-hidden="true" />
                <span>{isAr ? 'إرسال إيصال التحويل للمحاسبة' : 'Submit Slip for Verification'}</span>
              </button>
            </form>

            {/* Submitted Receipts History */}
            <div className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-7 space-y-4">
              <h2 className="font-display text-base font-bold text-slate-900">
                {isAr ? 'سجل الإيصالات وحالة التحقق' : 'Submitted Receipts & Verification Status'}
              </h2>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="border-b border-slate-200 text-xs text-slate-500">
                    <tr>
                      <th className="py-2.5 text-start font-semibold">
                        {isAr ? 'الطالب' : 'Student'}
                      </th>
                      <th className="py-2.5 text-start font-semibold">
                        {isAr ? 'المرجع البنكي' : 'Bank Ref'}
                      </th>
                      <th className="py-2.5 text-end font-semibold">
                        {isAr ? 'المبلغ' : 'Amount'}
                      </th>
                      <th className="py-2.5 text-end font-semibold">
                        {isAr ? 'الحالة' : 'Status'}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {receipts.map((r) => (
                      <tr key={r.id}>
                        <td className="py-3 font-medium text-slate-900">
                          {isAr ? r.studentNameAr : r.studentNameEn}
                        </td>
                        <td className="py-3 font-mono text-xs text-slate-600">
                          {r.referenceNo}
                        </td>
                        <td className="py-3 text-end font-semibold text-slate-900 tabular-nums">
                          {formatMoney(r.amount, 'YER', locale)}
                        </td>
                        <td className="py-3 text-end text-xs font-semibold">
                          <span
                            className={
                              r.status === 'VERIFIED'
                                ? 'text-emerald-700'
                                : r.status === 'REJECTED'
                                  ? 'text-rose-700'
                                  : 'text-amber-700'
                            }
                          >
                            {r.status === 'VERIFIED'
                              ? isAr
                                ? 'معتمد'
                                : 'Verified'
                              : r.status === 'REJECTED'
                                ? isAr
                                  ? 'مرفوض'
                                  : 'Rejected'
                                : isAr
                                  ? 'قيد المراجعة'
                                  : 'Pending Review'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-6 text-xs text-slate-500">
          <button
            type="button"
            onClick={() => onNavigate('/')}
            className="hover:text-slate-900 hover:underline"
          >
            {isAr ? 'العودة لموقع المدرسة العام' : 'Return to Public School Website'}
          </button>
          <button
            type="button"
            onClick={onOpenDevMode}
            className="inline-flex items-center gap-1.5 hover:text-slate-900"
          >
            <Terminal className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'وضع المطور' : 'Platform Internals (Dev Mode)'}</span>
          </button>
        </footer>
      </main>
    </div>
  );
}
