import { useMemo, useState, type CSSProperties, type FormEvent } from 'react';
import {
  Download,
  Globe,
  Palette,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import {
  ADMIN_DASHBOARD_MODULES,
  SCHOOL_BRAND_PRESETS,
  buildThemeCssVars,
  getLocaleDirection,
  submitBankTransferSlip,
  submitPortalAdmission,
  verifyBankTransferReceipt,
  type AdminDashboardModuleKey,
  type PortalAdmissionItem,
  type PortalBankReceipt,
  type PortalLocale,
  type PortalRoute,
  type SchoolBrandPreset,
} from '../utils/frontendPortalsLogic';
import {
  INITIAL_CUSTODIAN_CLEARING,
  PHASE8_BUDGET_LINES,
  PHASE8_LOCKED_FX_RATE,
  PHASE8_SEPARATED_GRADES,
  PHASE8_SHAREHOLDERS,
  evaluateBudgetVsActual,
  filterSeparatedGrades,
  formatPhase8Currency,
  settleCustodianClearingEntry,
  type BudgetPeriodScope,
  type CustodianClearingRow,
  type DisplayCurrency,
  type EducationStageCode,
  type SectionGenderScope,
} from '../utils/phase8BudgetEquityLogic';
import type { TenantRecord } from '../utils/schemaParser';

interface BilingualPortalsPreviewProps {
  tenants: TenantRecord[];
  onToggleTenantStatus: (id: string) => void;
  onOpenFile: (fileId: string) => void;
}

const ROUTE_TABS: Array<{ route: PortalRoute; labelEn: string; labelAr: string }> = [
  { route: '/', labelEn: '/ Landing', labelAr: '/ الرئيسية' },
  { route: '/apply', labelEn: '/apply', labelAr: '/apply القبول' },
  { route: '/login', labelEn: '/login', labelAr: '/login الدخول' },
  { route: '/dashboard', labelEn: '/dashboard (17)', labelAr: '/dashboard الإدارة (17)' },
  { route: '/portal', labelEn: '/portal Family', labelAr: '/portal الأسرة' },
  { route: '/super-admin', labelEn: '/super-admin', labelAr: '/super-admin المنصة' },
];

const INITIAL_ADMISSIONS: PortalAdmissionItem[] = [
  {
    id: 'app-1',
    referenceNo: 'APP-2026-0101',
    studentNameAr: 'ليلى طارق المنصور',
    studentNameEn: 'Layla Tariq Al-Mansoor',
    guardianPhone: '+967771234567',
    campusCode: 'MAIN',
    gradeLabel: 'Grade 4 Primary',
    status: 'ACCEPTED',
  },
  {
    id: 'app-2',
    referenceNo: 'APP-2026-0102',
    studentNameAr: 'يوسف عادل الشرعبي',
    studentNameEn: 'Yousef Adel Al-Sharabi',
    guardianPhone: '+967778901234',
    campusCode: 'STEM',
    gradeLabel: 'Grade 11 Science',
    status: 'APPLIED',
  },
];

const INITIAL_RECEIPTS: PortalBankReceipt[] = [
  {
    id: 'rcp-portal-0080',
    receiptNo: 'RCP-2026-0080',
    studentId: 'stu-1',
    studentNameEn: 'Omar Tariq Al-Mansoor',
    studentNameAr: 'عمر طارق المنصور',
    installmentLabelEn: 'Term 2 Tuition Installment',
    installmentLabelAr: 'قسط الفصل الدراسي الثاني',
    method: 'BANK_TRANSFER',
    referenceNo: 'KUR-882910',
    amount: 450,
    proofFileName: 'kuraimi-882910.jpg',
    status: 'PENDING_VERIFICATION',
  },
];

const CHILDREN_DATA = [
  {
    id: 'stu-1',
    admissionNo: 'ADM-2026-MAIN-0001',
    nameEn: 'Omar Tariq Al-Mansoor',
    nameAr: 'عمر طارق المنصور',
    gradeEn: 'Grade 7 · Section A',
    gradeAr: 'الصف السابع · شعبة أ',
    attendancePct: 96.4,
    gpa: 3.85,
    percent: 93.2,
    homework: [
      { id: 'hw-1', subject: 'MATH-7', titleEn: 'Linear Equations Set #4', titleAr: 'تمارين المعادلات الخطية 4', due: '2026-12-26', state: 'PENDING' },
      { id: 'hw-2', subject: 'SCI-7', titleEn: 'Photosynthesis MCQ Quiz', titleAr: 'اختبار البناء الضوئي', due: '2026-12-21', state: '19 / 20' },
    ],
  },
  {
    id: 'stu-2',
    admissionNo: 'ADM-2026-MAIN-0008',
    nameEn: 'Layla Tariq Al-Mansoor',
    nameAr: 'ليلى طارق المنصور',
    gradeEn: 'Grade 4 · Section B',
    gradeAr: 'الصف الرابع · شعبة ب',
    attendancePct: 98.9,
    gpa: 3.95,
    percent: 96.0,
    homework: [
      { id: 'hw-3', subject: 'ARB-4', titleEn: 'Arabic Reading Worksheet', titleAr: 'ورقة عمل القراءة والفهم', due: '2026-12-27', state: 'SUBMITTED' },
    ],
  },
];

export function BilingualPortalsPreview({
  tenants,
  onToggleTenantStatus,
  onOpenFile,
}: BilingualPortalsPreviewProps) {
  const [locale, setLocale] = useState<PortalLocale>('ar');
  const [activeRoute, setActiveRoute] = useState<PortalRoute>('/dashboard');
  const [brand, setBrand] = useState<SchoolBrandPreset>(SCHOOL_BRAND_PRESETS[0]);

  // Shared live state across /, /apply, /dashboard, /portal
  const [admissions, setAdmissions] = useState<PortalAdmissionItem[]>(INITIAL_ADMISSIONS);
  const [receipts, setReceipts] = useState<PortalBankReceipt[]>(INITIAL_RECEIPTS);
  const [adminModule, setAdminModule] = useState<AdminDashboardModuleKey>('budget_vs_actual');
  const [dashboardNotice, setDashboardNotice] = useState<string | null>(null);

  // Phase 8 interactive state (Budget vs. Actual, Shareholders/Custodian, 35 Grades)
  const [budgetPeriod, setBudgetPeriod] = useState<BudgetPeriodScope>('ANNUAL');
  const [displayCurrency, setDisplayCurrency] = useState<DisplayCurrency>('YER');
  const [custodians, setCustodians] = useState<CustodianClearingRow[]>(INITIAL_CUSTODIAN_CLEARING);
  const [stageFilter, setStageFilter] = useState<'ALL' | EducationStageCode>('ALL');
  const [genderFilter, setGenderFilter] = useState<'ALL' | SectionGenderScope>('ALL');

  // /apply form state
  const [applyForm, setApplyForm] = useState({
    studentNameAr: '',
    studentNameEn: '',
    guardianPhone: '',
    campusCode: 'MAIN',
    gradeLabel: 'Grade 4 Primary',
  });
  const [applyFeedback, setApplyFeedback] = useState<{ ok: boolean; msg: string } | null>(null);

  // /login form state
  const [loginEmail, setLoginEmail] = useState('principal@alnoor.edu.ye');
  const [loginPassword, setLoginPassword] = useState('');
  const [loginMessage, setLoginMessage] = useState<string | null>(null);

  // /portal state
  const [selectedChildId, setSelectedChildId] = useState(CHILDREN_DATA[0].id);
  const [transferRef, setTransferRef] = useState('');
  const [transferAmount, setTransferAmount] = useState('450');
  const [transferFileName, setTransferFileName] = useState<string | null>(null);
  const [portalNotice, setPortalNotice] = useState<string | null>(null);

  // Admin dashboard extra interactive state (Media, Templates, Backups)
  const [mediaItems, setMediaItems] = useState([
    { id: 'm-1', path: '/branding/school-logo-light.svg', sizeKb: 24 },
    { id: 'm-2', path: '/branding/favicon.ico', sizeKb: 12 },
    { id: 'm-3', path: '/receipts/kuraimi-882910.jpg', sizeKb: 318 },
    { id: 'm-4', path: '/report_cards/report-card-ADM-2026-MAIN-0001-ar.pdf', sizeKb: 142 },
  ]);
  const [templateChannel, setTemplateChannel] = useState<'WHATSAPP' | 'SMS' | 'EMAIL' | 'PUSH'>('WHATSAPP');
  const [templateAr, setTemplateAr] = useState(
    'عزيزي ولي الأمر، تم تسجيل غياب الطالب {{student_name}} بتاريخ {{date}}.',
  );
  const [templateEn, setTemplateEn] = useState(
    'Dear Parent, {{student_name}} was marked absent on {{date}}.',
  );
  const [schoolBackups, setSchoolBackups] = useState([
    { id: 'bk-1', name: 'alnoor-academy_2026-12-24_0200.dump.enc', sizeMb: 48.2, date: '2026-12-24 02:00 UTC' },
  ]);

  const isAr = locale === 'ar';
  const dir = getLocaleDirection(locale);
  const themeVars = useMemo(() => buildThemeCssVars(brand) as CSSProperties, [brand]);
  const activeChild = CHILDREN_DATA.find((c) => c.id === selectedChildId) ?? CHILDREN_DATA[0];

  function handleSelectPreset(slug: string) {
    const found = SCHOOL_BRAND_PRESETS.find((p) => p.slug === slug);
    if (found) setBrand(found);
  }

  function handleApplySubmit(e: FormEvent) {
    e.preventDefault();
    const res = submitPortalAdmission(admissions, applyForm);
    if (!res.ok) {
      setApplyFeedback({ ok: false, msg: res.error });
      return;
    }
    setAdmissions(res.nextList);
    setApplyFeedback({
      ok: true,
      msg: isAr
        ? `تم تسجيل الطلب بنجاح برقم مرجعي: ${res.item.referenceNo}`
        : `Admission application submitted with reference: ${res.item.referenceNo}`,
    });
    setApplyForm({
      studentNameAr: '',
      studentNameEn: '',
      guardianPhone: '',
      campusCode: 'MAIN',
      gradeLabel: 'Grade 4 Primary',
    });
  }

  function handleLoginSubmit(e: FormEvent) {
    e.preventDefault();
    if (!loginEmail.trim() || !loginPassword.trim()) {
      setLoginMessage(
        isAr ? 'يرجى إدخال البريد وكلمة المرور.' : 'Please enter email and password.',
      );
      return;
    }
    const isParent = loginEmail.toLowerCase().includes('parent');
    setLoginMessage(
      isAr
        ? `تم تسجيل الدخول بنجاح — تحويل إلى ${isParent ? '/portal' : '/dashboard'}`
        : `Authenticated — redirecting to ${isParent ? '/portal' : '/dashboard'}`,
    );
    setActiveRoute(isParent ? '/portal' : '/dashboard');
  }

  function handlePortalTransferSubmit(e: FormEvent) {
    e.preventDefault();
    const res = submitBankTransferSlip(receipts, {
      studentId: activeChild.id,
      studentNameEn: activeChild.nameEn,
      studentNameAr: activeChild.nameAr,
      installmentLabelEn: 'Term 2 Tuition Installment',
      installmentLabelAr: 'قسط الفصل الدراسي الثاني',
      referenceNo: transferRef,
      amount: Number(transferAmount),
      proofFileName: transferFileName,
    });
    if (!res.ok) {
      setPortalNotice(res.error);
      return;
    }
    setReceipts(res.nextList);
    setPortalNotice(
      isAr
        ? `تم إرسال إيصال الحوالة ${res.receipt.receiptNo} (${res.receipt.referenceNo}) للمراجعة المحاسبية.`
        : `Submitted bank transfer ${res.receipt.receiptNo} (${res.receipt.referenceNo}) for accountant verification.`,
    );
    setTransferRef('');
    setTransferFileName(null);
  }

  function handleVerifyReceipt(id: string, decision: 'VERIFIED' | 'REJECTED') {
    setReceipts((prev) => verifyBankTransferReceipt(prev, id, decision));
    setDashboardNotice(
      decision === 'VERIFIED'
        ? isAr
          ? 'تم توثيق إيصال الحوالة البنكية وترحيل القيد المزدوج (GL).'
          : 'Bank transfer verified and balanced General Ledger journal posted.'
        : isAr
          ? 'تم رفض إيصال الحوالة.'
          : 'Bank transfer receipt rejected.',
    );
  }

  function handleTriggerSchoolBackup() {
    const nextIdx = schoolBackups.length + 1;
    setSchoolBackups((prev) => [
      {
        id: `bk-${Date.now()}`,
        name: `${brand.slug}_2026-12-24_manual_0${nextIdx}.dump.enc`,
        sizeMb: 48.6,
        date: 'Just now (AES-256)',
      },
      ...prev,
    ]);
    setDashboardNotice(
      isAr
        ? 'تم إنشاء نسخة احتياطية مشفرة خاصة بالمؤسسة بنجاح.'
        : 'Encrypted per-school backup snapshot generated.',
    );
  }

  const activeAdminMeta =
    ADMIN_DASHBOARD_MODULES.find((m) => m.key === adminModule) ?? ADMIN_DASHBOARD_MODULES[0];

  return (
    <div className="space-y-5">
      {/* Control Strip: Route Switcher, Live RTL/LTR Toggle, School Theme Presets & CSS Vars */}
      <div className="rounded-lg border border-slate-200 bg-white p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Next.js App Router Bilingual Portals (Live RTL/LTR &amp; White-Label Theme)
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Switch routes, flip Arabic RTL / English LTR instantaneously, and customize
              --brand-primary, --brand-secondary, and --brand-accent CSS variables.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => onOpenFile('mig-tenant-0003')}
              className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              0003_equity_budget_fx.py
            </button>
            <button
              type="button"
              onClick={() => onOpenFile('script-import-budget')}
              className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              import_budget_xlsx.py
            </button>
            <button
              type="button"
              onClick={() => onOpenFile('fe-dashboard')}
              className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              SchoolAdminDashboard.tsx
            </button>
            <button
              type="button"
              onClick={() => onOpenFile('fe-portal')}
              className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              ParentStudentPortal.tsx
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
          {/* Route Selector */}
          <div
            role="tablist"
            aria-label="Next.js App Router routes"
            className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-100 p-1"
          >
            {ROUTE_TABS.map((item) => (
              <button
                key={item.route}
                type="button"
                role="tab"
                aria-selected={activeRoute === item.route}
                onClick={() => setActiveRoute(item.route)}
                className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap transition-colors ${
                  activeRoute === item.route
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {isAr ? item.labelAr : item.labelEn}
              </button>
            ))}
          </div>

          {/* Locale + School Theme Controls */}
          <div className="flex flex-wrap items-center gap-3">
            <div className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setLocale('ar')}
                className={`rounded-md px-2.5 py-1 font-semibold whitespace-nowrap ${
                  locale === 'ar' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                العربية (RTL)
              </button>
              <button
                type="button"
                onClick={() => setLocale('en')}
                className={`rounded-md px-2.5 py-1 font-semibold whitespace-nowrap ${
                  locale === 'en' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                EN (LTR)
              </button>
            </div>

            <select
              aria-label="Select white-label school tenant preset"
              value={brand.slug}
              onChange={(e) => handleSelectPreset(e.target.value)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800"
            >
              {SCHOOL_BRAND_PRESETS.map((preset) => (
                <option key={preset.slug} value={preset.slug}>
                  {preset.nameEn}
                </option>
              ))}
            </select>

            <div className="flex items-center gap-2 text-xs text-slate-600">
              <Palette className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
              <label className="flex items-center gap-1" title="--brand-primary">
                <input
                  type="color"
                  aria-label="Brand primary color"
                  value={brand.primaryColor}
                  onChange={(e) => setBrand({ ...brand, primaryColor: e.target.value })}
                  className="h-6 w-6 cursor-pointer rounded border border-slate-200"
                />
              </label>
              <label className="flex items-center gap-1" title="--brand-secondary">
                <input
                  type="color"
                  aria-label="Brand secondary color"
                  value={brand.secondaryColor}
                  onChange={(e) => setBrand({ ...brand, secondaryColor: e.target.value })}
                  className="h-6 w-6 cursor-pointer rounded border border-slate-200"
                />
              </label>
              <label className="flex items-center gap-1" title="--brand-accent">
                <input
                  type="color"
                  aria-label="Brand accent color"
                  value={brand.accentColor}
                  onChange={(e) => setBrand({ ...brand, accentColor: e.target.value })}
                  className="h-6 w-6 cursor-pointer rounded border border-slate-200"
                />
              </label>
            </div>
          </div>
        </div>
      </div>

      {/* Live Preview Frame with dir={dir} and CSS Custom Properties */}
      <div
        data-testid="nextjs-portal-frame"
        data-dir={dir}
        data-route={activeRoute}
        dir={dir}
        lang={locale}
        style={{
          ...themeVars,
          fontFamily: isAr
            ? '"Cairo", system-ui, sans-serif'
            : '"Plus Jakarta Sans", "DM Sans", system-ui, sans-serif',
        }}
        className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xs"
      >
        {/* ROUTE 1: / (SchoolLandingPage) */}
        {activeRoute === '/' && (
          <div>
            <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
              <span
                style={{ color: 'var(--brand-primary)' }}
                className="text-base font-bold whitespace-nowrap"
              >
                {isAr ? brand.nameAr : brand.nameEn}
              </span>
              <nav className="flex flex-wrap items-center gap-5 text-xs font-medium text-slate-600">
                <button type="button" onClick={() => setActiveRoute('/apply')} className="hover:text-slate-900 whitespace-nowrap">
                  {isAr ? 'التقديم الإلكتروني' : 'Online Admission'}
                </button>
                <button type="button" onClick={() => setActiveRoute('/portal')} className="hover:text-slate-900 whitespace-nowrap">
                  {isAr ? 'بوابة الأسرة' : 'Family Portal'}
                </button>
                <button type="button" onClick={() => setActiveRoute('/dashboard')} className="hover:text-slate-900 whitespace-nowrap">
                  {isAr ? 'لوحة الإدارة' : 'Admin Dashboard'}
                </button>
                <button
                  type="button"
                  onClick={() => setLocale(isAr ? 'en' : 'ar')}
                  className="inline-flex items-center gap-1 text-slate-700 hover:underline whitespace-nowrap"
                >
                  <Globe className="h-3.5 w-3.5" aria-hidden="true" />
                  {isAr ? 'English' : 'العربية'}
                </button>
              </nav>
              <button
                type="button"
                onClick={() => setActiveRoute('/login')}
                style={{ backgroundColor: 'var(--brand-primary)' }}
                className="rounded-lg px-4 py-2 text-xs font-semibold text-white whitespace-nowrap"
              >
                {isAr ? 'بوابة الدخول' : 'ERP Portal Login'}
              </button>
            </header>

            <section
              style={{
                background: 'linear-gradient(135deg, var(--brand-primary), var(--brand-secondary))',
              }}
              className="px-6 py-16 text-center text-white"
            >
              <div className="mx-auto max-w-3xl">
                {brand.admissionsOpen && (
                  <p className="mb-2 text-xs font-semibold text-white/90">
                    {isAr
                      ? 'باب القبول والتسجيل مفتوح للعام الدراسي 2026-2027'
                      : 'Admissions Open for Academic Year 2026-2027'}
                  </p>
                )}
                <h3 className="text-balance text-2xl font-extrabold sm:text-4xl">
                  {isAr ? brand.heroTitleAr : brand.heroTitleEn}
                </h3>
                <p className="mx-auto mt-4 max-w-2xl text-sm leading-relaxed text-white/90">
                  {isAr ? brand.heroSubtitleAr : brand.heroSubtitleEn}
                </p>
                <div className="mt-7 flex flex-wrap justify-center gap-3">
                  {brand.admissionsOpen && (
                    <button
                      type="button"
                      onClick={() => setActiveRoute('/apply')}
                      style={{ backgroundColor: 'var(--brand-accent)' }}
                      className="rounded-lg px-5 py-2.5 text-xs font-bold text-white"
                    >
                      {isAr ? 'قدّم طلب التحاق الآن' : 'Apply Now'}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setActiveRoute('/login')}
                    className="rounded-lg border border-white/40 bg-white/10 px-5 py-2.5 text-xs font-semibold text-white hover:bg-white/20"
                  >
                    {isAr ? 'دخول أولياء الأمور والطلاب والمعلمين' : 'Parent, Student & Staff Login'}
                  </button>
                </div>
              </div>
            </section>

            <section className="mx-auto max-w-4xl px-6 py-10 text-center">
              <h4 style={{ color: 'var(--brand-primary)' }} className="text-lg font-bold">
                {isAr ? 'عن المؤسسة التعليمية' : 'About Our Institution'}
              </h4>
              <p className="mt-2 text-sm leading-relaxed text-slate-600">
                {isAr ? brand.aboutAr : brand.aboutEn}
              </p>
            </section>

            <footer
              style={{ backgroundColor: 'var(--brand-primary)' }}
              className="flex flex-wrap items-center justify-between gap-4 px-6 py-6 text-xs text-white"
            >
              <div>
                <div className="font-bold">{isAr ? brand.nameAr : brand.nameEn}</div>
                <div className="mt-0.5 text-white/80">
                  {isAr ? brand.addressAr : brand.addressEn} · {brand.contactPhone} · {brand.contactEmail}
                </div>
              </div>
              <div className="text-white/80">
                {brand.hidePlatformBranding
                  ? isAr
                    ? 'هوية بيضاء كاملة للمؤسسة'
                    : 'Full White-Label Mode (Platform Footer Hidden)'
                  : isAr
                    ? 'مدعوم من سحابة التعليم المدرسي'
                    : 'Powered by School Education Cloud'}
              </div>
            </footer>
          </div>
        )}

        {/* ROUTE 2: /apply */}
        {activeRoute === '/apply' && (
          <div className="p-6">
            <div className="mx-auto max-w-3xl space-y-5">
              <div>
                <h3 style={{ color: 'var(--brand-primary)' }} className="text-lg font-bold">
                  {isAr ? 'التقديم الإلكتروني للقبول (/apply)' : 'Online Admission Application (/apply)'}
                </h3>
                <p className="mt-1 text-xs text-slate-500">
                  {isAr
                    ? 'يتم إرسال الطلب مباشرة إلى POST /api/v1/public/admissions ويظهر فوراً في لوحة القبول.'
                    : 'Submits directly to POST /api/v1/public/admissions and appears immediately in the School Admin Admissions queue.'}
                </p>
              </div>

              {applyFeedback && (
                <div
                  className={`rounded-lg border p-3 text-xs font-medium ${
                    applyFeedback.ok
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                      : 'border-rose-200 bg-rose-50 text-rose-700'
                  }`}
                >
                  {applyFeedback.msg}
                </div>
              )}

              <form onSubmit={handleApplySubmit} className="grid gap-4 sm:grid-cols-2 text-xs">
                <div>
                  <label htmlFor="apply-name-ar" className="block font-semibold text-slate-700">
                    {isAr ? 'اسم الطالب (عربي) *' : 'Student Name (Arabic) *'}
                  </label>
                  <input
                    id="apply-name-ar"
                    dir="rtl"
                    required
                    value={applyForm.studentNameAr}
                    onChange={(e) => setApplyForm({ ...applyForm, studentNameAr: e.target.value })}
                    placeholder="سلمان فهد الحمادي"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label htmlFor="apply-name-en" className="block font-semibold text-slate-700">
                    {isAr ? 'اسم الطالب (إنجليزي) *' : 'Student Name (English) *'}
                  </label>
                  <input
                    id="apply-name-en"
                    dir="ltr"
                    required
                    value={applyForm.studentNameEn}
                    onChange={(e) => setApplyForm({ ...applyForm, studentNameEn: e.target.value })}
                    placeholder="Salman Fahad Al-Hammadi"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label htmlFor="apply-phone" className="block font-semibold text-slate-700">
                    {isAr ? 'رقم هاتف ولي الأمر *' : 'Guardian Phone (WhatsApp) *'}
                  </label>
                  <input
                    id="apply-phone"
                    dir="ltr"
                    required
                    value={applyForm.guardianPhone}
                    onChange={(e) => setApplyForm({ ...applyForm, guardianPhone: e.target.value })}
                    placeholder="+967774556677"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
                <div>
                  <label htmlFor="apply-grade" className="block font-semibold text-slate-700">
                    {isAr ? 'الصف الدراسي' : 'Target Grade'}
                  </label>
                  <select
                    id="apply-grade"
                    value={applyForm.gradeLabel}
                    onChange={(e) => setApplyForm({ ...applyForm, gradeLabel: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                  >
                    <option value="Grade 4 Primary">Grade 4 Primary</option>
                    <option value="Grade 7 Preparatory">Grade 7 Preparatory</option>
                    <option value="Grade 11 Science">Grade 11 Science</option>
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <button
                    type="submit"
                    style={{ backgroundColor: 'var(--brand-primary)' }}
                    className="rounded-lg px-5 py-2 text-xs font-semibold text-white"
                  >
                    {isAr ? 'إرسال طلب الالتحاق' : 'Submit Admission Application'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* ROUTE 3: /login */}
        {activeRoute === '/login' && (
          <div className="bg-slate-50 p-8">
            <div className="mx-auto max-w-md rounded-lg border border-slate-200 bg-white p-6">
              <h3 style={{ color: 'var(--brand-primary)' }} className="text-lg font-bold">
                {isAr ? `تسجيل الدخول — ${brand.nameAr}` : `Sign In — ${brand.nameEn}`}
              </h3>
              <p className="mt-1 text-xs text-slate-500">
                {isAr
                  ? 'أدخل بريد ولي الأمر (parent@...) للانتقال إلى /portal أو بريد الإدارة للانتقال إلى /dashboard.'
                  : 'Use parent@... to route to /portal or staff email to route to /dashboard.'}
              </p>

              {loginMessage && (
                <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 p-2.5 text-xs text-slate-700">
                  {loginMessage}
                </div>
              )}

              <form onSubmit={handleLoginSubmit} className="mt-4 space-y-3 text-xs">
                <div>
                  <label htmlFor="login-id" className="block font-semibold text-slate-700">
                    {isAr ? 'البريد الإلكتروني' : 'Email'}
                  </label>
                  <input
                    id="login-id"
                    dir="ltr"
                    value={loginEmail}
                    onChange={(e) => setLoginEmail(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label htmlFor="login-pwd" className="block font-semibold text-slate-700">
                    {isAr ? 'كلمة المرور' : 'Password'}
                  </label>
                  <input
                    id="login-pwd"
                    type="password"
                    value={loginPassword}
                    onChange={(e) => setLoginPassword(e.target.value)}
                    placeholder="••••••••"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <button
                  type="submit"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                  className="w-full rounded-lg px-4 py-2 text-xs font-semibold text-white"
                >
                  {isAr ? 'تسجيل الدخول' : 'Sign In'}
                </button>
              </form>
            </div>
          </div>
        )}

        {/* ROUTE 4: /dashboard (All 17 School Admin & Staff Modules) */}
        {activeRoute === '/dashboard' && (
          <div className="grid grid-cols-1 lg:grid-cols-12">
            <aside className="border-b border-slate-200 bg-slate-50 p-3 lg:col-span-3 lg:border-b-0 lg:border-e">
              <div
                style={{ color: 'var(--brand-primary)' }}
                className="mb-2 px-2 text-xs font-bold"
              >
                {isAr ? 'وحدات لوحة الإدارة (17 وحدة)' : 'School Admin Modules (17)'}
              </div>
              <div className="grid grid-cols-2 gap-1 sm:grid-cols-3 lg:grid-cols-1">
                {ADMIN_DASHBOARD_MODULES.map((mod) => {
                  const active = adminModule === mod.key;
                  return (
                    <button
                      key={mod.key}
                      type="button"
                      onClick={() => {
                        setAdminModule(mod.key);
                        setDashboardNotice(null);
                      }}
                      style={active ? { color: 'var(--brand-primary)' } : undefined}
                      className={`rounded-md px-2.5 py-1.5 text-start text-xs font-medium transition-colors ${
                        active ? 'bg-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-white/60'
                      }`}
                    >
                      {isAr ? mod.labelAr : mod.labelEn}
                    </button>
                  );
                })}
              </div>
            </aside>

            <div className="p-5 lg:col-span-9 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    {isAr ? activeAdminMeta.labelAr : activeAdminMeta.labelEn}
                  </h3>
                  <div dir="ltr" className="font-mono text-[11px] text-slate-500">
                    {activeAdminMeta.endpoint}
                  </div>
                </div>
                <span className="text-xs text-slate-500">
                  {isAr ? brand.nameAr : brand.nameEn}
                </span>
              </div>

              {dashboardNotice && (
                <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
                  {dashboardNotice}
                </div>
              )}

              {adminModule === 'finance' && (
                <div className="overflow-x-auto">
                  <table className="w-full text-start text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="pb-2 text-start font-medium">{isAr ? 'الإيصال' : 'Receipt'}</th>
                        <th className="pb-2 text-start font-medium">{isAr ? 'الطالب' : 'Student'}</th>
                        <th className="pb-2 text-start font-medium">{isAr ? 'المرجع البنكي' : 'Bank Ref'}</th>
                        <th className="pb-2 text-start font-medium">{isAr ? 'المبلغ' : 'Amount'}</th>
                        <th className="pb-2 text-start font-medium">{isAr ? 'الحالة' : 'Status'}</th>
                        <th className="pb-2 text-start font-medium">{isAr ? 'الإجراء' : 'Action'}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {receipts.map((rcp) => (
                        <tr key={rcp.id}>
                          <td className="py-2.5 font-mono font-semibold">{rcp.receiptNo}</td>
                          <td className="py-2.5">
                            {isAr ? rcp.studentNameAr : rcp.studentNameEn}
                          </td>
                          <td className="py-2.5 font-mono text-slate-600">{rcp.referenceNo}</td>
                          <td className="py-2.5 font-mono tabular-nums">${rcp.amount.toFixed(2)}</td>
                          <td className="py-2.5 font-semibold">{rcp.status}</td>
                          <td className="py-2.5">
                            {rcp.status === 'PENDING_VERIFICATION' ? (
                              <button
                                type="button"
                                onClick={() => handleVerifyReceipt(rcp.id, 'VERIFIED')}
                                style={{ backgroundColor: 'var(--brand-secondary)' }}
                                className="rounded-md px-2.5 py-1 text-xs font-semibold text-white"
                              >
                                {isAr ? 'توثيق وترحيل GL' : 'Verify & Post GL'}
                              </button>
                            ) : (
                              <span className="text-emerald-700 font-medium">
                                {isAr ? 'مرحل' : 'Posted'}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {adminModule === 'admissions' && (
                <div className="overflow-x-auto">
                  <table className="w-full text-start text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="pb-2 text-start font-medium">{isAr ? 'الرقم المرجعي' : 'Reference'}</th>
                        <th className="pb-2 text-start font-medium">{isAr ? 'الطالب' : 'Student'}</th>
                        <th className="pb-2 text-start font-medium">{isAr ? 'الصف' : 'Grade'}</th>
                        <th className="pb-2 text-start font-medium">{isAr ? 'الحالة' : 'Status'}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {admissions.map((app) => (
                        <tr key={app.id}>
                          <td className="py-2 font-mono">{app.referenceNo}</td>
                          <td className="py-2 font-medium">
                            {isAr ? app.studentNameAr : app.studentNameEn}
                          </td>
                          <td className="py-2">{app.gradeLabel}</td>
                          <td className="py-2 font-semibold">{app.status}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {adminModule === 'branding' && (
                <div className="grid gap-4 sm:grid-cols-2 text-xs">
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? 'اسم المؤسسة (عربي)' : 'Brand Name (Arabic)'}
                    </label>
                    <input
                      dir="rtl"
                      value={brand.nameAr}
                      onChange={(e) => setBrand({ ...brand, nameAr: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? 'اسم المؤسسة (إنجليزي)' : 'Brand Name (English)'}
                    </label>
                    <input
                      dir="ltr"
                      value={brand.nameEn}
                      onChange={(e) => setBrand({ ...brand, nameEn: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? 'رفع الشعار (Logo Light)' : 'Upload Logo / Favicon'}
                    </label>
                    <input
                      type="file"
                      accept="image/*"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (!file) return;
                        setMediaItems((prev) => [
                          { id: `m-${Date.now()}`, path: `/branding/${file.name}`, sizeKb: Math.max(1, Math.round(file.size / 1024)) },
                          ...prev,
                        ]);
                        setDashboardNotice(`Uploaded ${file.name} to tenant media storage.`);
                      }}
                      className="mt-1 block w-full text-xs text-slate-600"
                    />
                  </div>
                  <div className="flex items-end">
                    <label className="flex items-center gap-2 font-semibold text-slate-700">
                      <input
                        type="checkbox"
                        checked={brand.hidePlatformBranding}
                        onChange={(e) =>
                          setBrand({ ...brand, hidePlatformBranding: e.target.checked })
                        }
                      />
                      {isAr ? 'إخفاء تذييل المنصة (هوية بيضاء كاملة)' : 'Hide Platform Branding'}
                    </label>
                  </div>
                </div>
              )}

              {adminModule === 'cms' && (
                <div className="space-y-3 text-xs">
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? 'العنوان الرئيسي للصفحة (عربي)' : 'Hero Title (Arabic)'}
                    </label>
                    <input
                      dir="rtl"
                      value={brand.heroTitleAr}
                      onChange={(e) => setBrand({ ...brand, heroTitleAr: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? 'العنوان الرئيسي للصفحة (إنجليزي)' : 'Hero Title (English)'}
                    </label>
                    <input
                      dir="ltr"
                      value={brand.heroTitleEn}
                      onChange={(e) => setBrand({ ...brand, heroTitleEn: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <label className="flex items-center gap-2 font-semibold text-slate-700">
                    <input
                      type="checkbox"
                      checked={brand.admissionsOpen}
                      onChange={(e) => setBrand({ ...brand, admissionsOpen: e.target.checked })}
                    />
                    {isAr ? 'تفعيل بوابة القبول الإلكتروني على الصفحة الرئيسية' : 'Show Online Admissions CTA on /'}
                  </label>
                </div>
              )}

              {adminModule === 'media' && (
                <ul className="divide-y divide-slate-100 text-xs">
                  {mediaItems.map((item) => (
                    <li key={item.id} className="flex items-center justify-between py-2">
                      <span className="font-mono text-slate-800">{item.path}</span>
                      <span className="tabular-nums text-slate-500">{item.sizeKb} KB</span>
                    </li>
                  ))}
                </ul>
              )}

              {adminModule === 'templates' && (
                <div className="space-y-3 text-xs">
                  <div className="flex items-center gap-2">
                    {(['WHATSAPP', 'SMS', 'EMAIL', 'PUSH'] as const).map((ch) => (
                      <button
                        key={ch}
                        type="button"
                        onClick={() => setTemplateChannel(ch)}
                        className={`rounded-md px-3 py-1 font-semibold ${
                          templateChannel === ch
                            ? 'bg-slate-900 text-white'
                            : 'border border-slate-200 text-slate-600'
                        }`}
                      >
                        {ch}
                      </button>
                    ))}
                  </div>
                  <textarea
                    dir="rtl"
                    rows={2}
                    value={templateAr}
                    onChange={(e) => setTemplateAr(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 p-2.5"
                  />
                  <textarea
                    dir="ltr"
                    rows={2}
                    value={templateEn}
                    onChange={(e) => setTemplateEn(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 p-2.5"
                  />
                  <button
                    type="button"
                    onClick={() =>
                      setDashboardNotice(
                        isAr
                          ? `تم حفظ قالب ${templateChannel} ثنائي اللغة.`
                          : `Saved bilingual ${templateChannel} template.`,
                      )
                    }
                    style={{ backgroundColor: 'var(--brand-primary)' }}
                    className="rounded-lg px-4 py-1.5 font-semibold text-white"
                  >
                    {isAr ? 'حفظ القالب' : 'Save Template'}
                  </button>
                </div>
              )}

              {adminModule === 'backups' && (
                <div className="space-y-3 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-slate-600">
                      {isAr ? 'نسخ احتياطية مشفرة AES-256 معزولة للمؤسسة' : 'Isolated AES-256 per-school snapshots'}
                    </span>
                    <button
                      type="button"
                      onClick={handleTriggerSchoolBackup}
                      style={{ backgroundColor: 'var(--brand-primary)' }}
                      className="rounded-lg px-3.5 py-1.5 font-semibold text-white"
                    >
                      {isAr ? 'إنشاء نسخة الآن' : 'Trigger Backup'}
                    </button>
                  </div>
                  <ul className="divide-y divide-slate-100">
                    {schoolBackups.map((bk) => (
                      <li key={bk.id} className="flex items-center justify-between py-2">
                        <span className="font-mono text-slate-800">{bk.name}</span>
                        <span className="tabular-nums text-slate-500">
                          {bk.sizeMb} MB · {bk.date}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {adminModule === 'budget_vs_actual' && (() => {
                const report = evaluateBudgetVsActual(PHASE8_BUDGET_LINES, budgetPeriod, PHASE8_LOCKED_FX_RATE);
                return (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-xs text-slate-500">
                        {isAr
                          ? `أكاديمية المستقبل (2026-2027) • سعر الصرف المعتمد ${PHASE8_LOCKED_FX_RATE}.00 ريال/دولار`
                          : `Future Academy (2026-2027) • Locked FX ${PHASE8_LOCKED_FX_RATE}.00 YER/USD`}
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 text-xs">
                        {(['ANNUAL', 'H1', 'H2'] as const).map((period) => (
                          <button
                            key={period}
                            type="button"
                            onClick={() => setBudgetPeriod(period)}
                            style={budgetPeriod === period ? { backgroundColor: 'var(--brand-primary)' } : undefined}
                            className={`rounded-md px-2.5 py-1 font-semibold whitespace-nowrap ${
                              budgetPeriod === period
                                ? 'text-white'
                                : 'border border-slate-200 text-slate-700 hover:bg-slate-50'
                            }`}
                          >
                            {period === 'ANNUAL' ? (isAr ? 'سنوي' : 'Annual') : period}
                          </button>
                        ))}
                        <button
                          type="button"
                          onClick={() => setDisplayCurrency((c) => (c === 'YER' ? 'USD' : 'YER'))}
                          className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 font-semibold text-slate-800 whitespace-nowrap"
                        >
                          {displayCurrency === 'YER' ? 'YER -> USD' : 'USD -> YER'}
                        </button>
                      </div>
                    </div>

                    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4 text-xs">
                      <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                        <div className="text-slate-500">{isAr ? 'إيرادات الرسوم (مخطط)' : 'Projected Revenue'}</div>
                        <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">
                          {formatPhase8Currency(report.revenuePlannedYer, displayCurrency)}
                        </div>
                        <div className="mt-0.5 text-[11px] tabular-nums text-slate-500">
                          {isAr ? 'الفعلي:' : 'Actual:'} {formatPhase8Currency(report.revenueActualYer, displayCurrency)}
                        </div>
                      </div>
                      <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                        <div className="text-slate-500">{isAr ? 'المصروفات التشغيلية (OPEX)' : 'Operating Outflows (OPEX)'}</div>
                        <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">
                          {formatPhase8Currency(report.opexPlannedYer, displayCurrency)}
                        </div>
                        <div className="mt-0.5 text-[11px] tabular-nums text-slate-500">
                          {isAr ? 'الفعلي:' : 'Actual:'} {formatPhase8Currency(report.opexActualYer, displayCurrency)}
                        </div>
                      </div>
                      <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                        <div className="text-slate-500">{isAr ? 'النفقات الرأسمالية (CAPEX)' : 'Capital Outflows (CAPEX)'}</div>
                        <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">
                          {formatPhase8Currency(report.capexPlannedYer, displayCurrency)}
                        </div>
                        <div className="mt-0.5 text-[11px] tabular-nums text-amber-700">
                          {isAr ? 'الفعلي:' : 'Actual:'} {formatPhase8Currency(report.capexActualYer, displayCurrency)}
                        </div>
                      </div>
                      <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3">
                        <div className="text-emerald-700">{isAr ? 'صافي الفائض المخطط' : 'Projected Net Surplus'}</div>
                        <div className="mt-1 text-sm font-bold tabular-nums text-emerald-900">
                          {formatPhase8Currency(report.netSurplusPlannedYer, displayCurrency)}
                        </div>
                        <div className="mt-0.5 text-[11px] tabular-nums text-emerald-700">
                          {isAr ? 'إجمالي التدفقات:' : 'Outflows:'} {formatPhase8Currency(report.totalOutflowsPlannedYer, displayCurrency)}
                        </div>
                      </div>
                    </div>

                    {report.warnings.length > 0 && (
                      <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                        <div className="font-semibold">
                          {isAr ? 'تنبيهات انحراف CAPEX مقابل OPEX' : 'CapEx vs. OpEx Variance Warnings'}
                        </div>
                        <ul className="mt-1.5 space-y-1">
                          {report.warnings.map((w) => (
                            <li key={w.glCode}>
                              <span className="font-mono font-semibold">[{w.costClass} GL {w.glCode}]</span>{' '}
                              {isAr ? w.labelAr : w.labelEn}: +{formatPhase8Currency(w.varianceYer, displayCurrency)} (+{w.variancePct.toFixed(1)}%)
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    <div className="overflow-x-auto">
                      <table className="w-full text-start text-xs">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500">
                            <th className="py-2 pe-3 text-start font-medium">GL</th>
                            <th className="py-2 px-3 text-start font-medium">{isAr ? 'البند' : 'Category'}</th>
                            <th className="py-2 px-3 text-start font-medium">{isAr ? 'التصنيف' : 'Class'}</th>
                            <th className="py-2 px-3 text-start font-medium">{isAr ? 'المخطط' : 'Planned'}</th>
                            <th className="py-2 px-3 text-start font-medium">{isAr ? 'الفعلي' : 'Actual'}</th>
                            <th className="py-2 ps-3 text-start font-medium">{isAr ? 'الانحراف' : 'Variance'}</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {report.rows.map((row) => {
                            const isOver = row.costClass !== 'REVENUE' && row.varianceYer > 0;
                            return (
                              <tr key={row.glCode}>
                                <td className="py-2.5 pe-3 font-mono font-semibold text-slate-900 whitespace-nowrap">{row.glCode}</td>
                                <td className="py-2.5 px-3 text-slate-800">{isAr ? row.labelAr : row.labelEn}</td>
                                <td className="py-2.5 px-3 font-mono text-[11px] font-semibold text-slate-600 whitespace-nowrap">{row.costClass}</td>
                                <td className="py-2.5 px-3 tabular-nums text-slate-700 whitespace-nowrap">{formatPhase8Currency(row.plannedYer, displayCurrency)}</td>
                                <td className="py-2.5 px-3 tabular-nums font-medium text-slate-900 whitespace-nowrap">{formatPhase8Currency(row.actualYer, displayCurrency)}</td>
                                <td className={`py-2.5 ps-3 tabular-nums font-semibold whitespace-nowrap ${isOver ? 'text-rose-700' : 'text-emerald-700'}`}>
                                  <span dir="ltr" className="inline-block">
                                    {row.varianceYer >= 0 ? '+' : '-'}
                                    {formatPhase8Currency(Math.abs(row.varianceYer), displayCurrency)}
                                  </span>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}

              {adminModule === 'shareholders_equity' && (() => {
                const totalCapitalYer = PHASE8_SHAREHOLDERS.reduce((s, p) => s + p.capitalYer, 0);
                const openCustodianYer = custodians.reduce((s, c) => s + (c.holdingYer - c.settledYer), 0);
                return (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="text-slate-500">
                        {isAr
                          ? '7 شركاء • نموذج تقييم 40 سهماً • تسوية عُهد المحصلين GL 1150'
                          : '7 Partners • 40-Share Valuation Model • GL 1150 Custodian Clearing'}
                      </span>
                      <button
                        type="button"
                        onClick={() => setDisplayCurrency((c) => (c === 'YER' ? 'USD' : 'YER'))}
                        className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 font-semibold text-slate-800 whitespace-nowrap"
                      >
                        {displayCurrency === 'YER' ? 'YER -> USD' : 'USD -> YER'}
                      </button>
                    </div>

                    <div className="grid gap-3 sm:grid-cols-3 text-xs">
                      <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                        <div className="text-slate-500">{isAr ? 'رأس المال المدفوع (GL 3100)' : 'Paid-in Capital (GL 3100)'}</div>
                        <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">
                          {formatPhase8Currency(totalCapitalYer, displayCurrency)}
                        </div>
                      </div>
                      <div className="rounded-md border border-amber-200 bg-amber-50 p-3">
                        <div className="text-amber-700">{isAr ? 'عُهد المحصلين المفتوحة (GL 1150)' : 'Open Custodian Clearing (GL 1150)'}</div>
                        <div className="mt-1 text-sm font-bold tabular-nums text-amber-900">
                          {formatPhase8Currency(openCustodianYer, displayCurrency)}
                        </div>
                      </div>
                      <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                        <div className="text-slate-500">{isAr ? 'إجمالي الأسهم' : 'Total Valuation Shares'}</div>
                        <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">40 / 40 (100%)</div>
                      </div>
                    </div>

                    <div className="overflow-x-auto">
                      <table className="w-full text-start text-xs">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500">
                            <th className="py-2 pe-3 text-start font-medium">{isAr ? 'الشريك' : 'Partner'}</th>
                            <th className="py-2 px-3 text-start font-medium">{isAr ? 'الاسم' : 'Name'}</th>
                            <th className="py-2 px-3 text-start font-medium">{isAr ? 'الأسهم' : 'Shares'}</th>
                            <th className="py-2 px-3 text-start font-medium">{isAr ? 'النسبة' : 'Ownership'}</th>
                            <th className="py-2 ps-3 text-start font-medium">{isAr ? 'رأس المال' : 'Capital'}</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {PHASE8_SHAREHOLDERS.map((p) => (
                            <tr key={p.partnerCode}>
                              <td className="py-2 pe-3 font-mono font-semibold text-slate-900 whitespace-nowrap">{p.partnerCode}</td>
                              <td className="py-2 px-3 text-slate-800">{isAr ? p.nameAr : p.nameEn}</td>
                              <td className="py-2 px-3 tabular-nums text-slate-700">{p.shares}</td>
                              <td className="py-2 px-3 tabular-nums font-medium text-slate-900">{p.ownershipPct.toFixed(1)}%</td>
                              <td className="py-2 ps-3 tabular-nums font-semibold text-slate-900 whitespace-nowrap">
                                {formatPhase8Currency(p.capitalYer, displayCurrency)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    <div className="rounded-md border border-slate-200 p-3.5 space-y-2.5">
                      <div className="text-xs font-semibold text-slate-900">
                        {isAr ? 'تسوية عُهد المحصلين (GL 1150 -> GL 1101)' : 'Custodian / Collector Clearing (GL 1150 -> GL 1101)'}
                      </div>
                      <div className="overflow-x-auto">
                        <table className="w-full text-start text-xs">
                          <thead>
                            <tr className="border-b border-slate-200 text-slate-500">
                              <th className="py-1.5 pe-3 text-start font-medium">{isAr ? 'القيد' : 'Entry'}</th>
                              <th className="py-1.5 px-3 text-start font-medium">{isAr ? 'المحصّل' : 'Custodian'}</th>
                              <th className="py-1.5 px-3 text-start font-medium">{isAr ? 'الرصيد المفتوح' : 'Open Balance'}</th>
                              <th className="py-1.5 ps-3 text-start font-medium">{isAr ? 'الإجراء' : 'Action'}</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {custodians.map((c) => (
                              <tr key={c.id}>
                                <td className="py-2 pe-3 font-mono font-semibold text-slate-900 whitespace-nowrap">{c.entryCode}</td>
                                <td className="py-2 px-3 text-slate-800">{isAr ? c.nameAr : c.nameEn}</td>
                                <td className="py-2 px-3 tabular-nums font-semibold text-slate-900 whitespace-nowrap">
                                  {formatPhase8Currency(c.holdingYer - c.settledYer, displayCurrency)}
                                </td>
                                <td className="py-2 ps-3 whitespace-nowrap">
                                  {c.status === 'OPEN' ? (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setCustodians((prev) => settleCustodianClearingEntry(prev, c.id));
                                        setDashboardNotice(
                                          isAr
                                            ? `تم ترحيل عهدة ${c.entryCode} من GL 1150 إلى الصندوق GL 1101.`
                                            : `Remitted ${c.entryCode} from GL 1150 to Cash & Bank GL 1101.`,
                                        );
                                      }}
                                      style={{ backgroundColor: 'var(--brand-primary)' }}
                                      className="rounded px-2.5 py-1 text-white font-semibold"
                                    >
                                      {isAr ? 'ترحيل إلى GL 1101' : 'Remit to GL 1101'}
                                    </button>
                                  ) : (
                                    <span className="font-semibold text-emerald-700">{isAr ? 'مسوى' : 'Cleared'}</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                );
              })()}

              {adminModule === 'academic_grades' && (() => {
                const filtered = filterSeparatedGrades(PHASE8_SEPARATED_GRADES, stageFilter, genderFilter);
                return (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="text-slate-600">
                        {isAr
                          ? `عرض ${filtered.length} من 35 صف/شعبة مفصولة (PRE0 -> PG-PHD)`
                          : `Showing ${filtered.length} of 35 separated grade/section entries (PRE0 -> PG-PHD)`}
                      </span>
                      <div className="flex flex-wrap gap-2">
                        <select
                          aria-label="Filter academic stage"
                          value={stageFilter}
                          onChange={(e) => setStageFilter(e.target.value as 'ALL' | EducationStageCode)}
                          className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-slate-800"
                        >
                          <option value="ALL">{isAr ? 'كل المراحل (35)' : 'All Stages (35)'}</option>
                          <option value="PRE_K">PRE_K (PRE0–KG2)</option>
                          <option value="PRIMARY">PRIMARY (G1–G6)</option>
                          <option value="PREP">PREP (G7–G9)</option>
                          <option value="SECONDARY">SECONDARY (G10–G12)</option>
                          <option value="COLLEGE">COLLEGE (FOUND–Y4)</option>
                          <option value="POSTGRAD">POSTGRAD (DIP–PHD)</option>
                        </select>
                        <select
                          aria-label="Filter gender scope"
                          value={genderFilter}
                          onChange={(e) => setGenderFilter(e.target.value as 'ALL' | SectionGenderScope)}
                          className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-slate-800"
                        >
                          <option value="ALL">{isAr ? 'كل المسارات' : 'All Scopes'}</option>
                          <option value="MALE">{isAr ? 'بنين (MALE)' : 'Boys (MALE)'}</option>
                          <option value="FEMALE">{isAr ? 'بنات (FEMALE)' : 'Girls (FEMALE)'}</option>
                          <option value="MIXED">{isAr ? 'مختلط (MIXED)' : 'Mixed (MIXED)'}</option>
                        </select>
                      </div>
                    </div>

                    <div className="max-h-96 overflow-auto rounded-md border border-slate-200">
                      <table className="w-full text-start text-xs">
                        <thead className="sticky top-0 bg-slate-50">
                          <tr className="border-b border-slate-200 text-slate-500">
                            <th className="py-2 ps-3 pe-2 text-start font-medium">#</th>
                            <th className="py-2 px-2 text-start font-medium">{isAr ? 'المرحلة' : 'Stage'}</th>
                            <th className="py-2 px-2 text-start font-medium">{isAr ? 'الصف' : 'Code'}</th>
                            <th className="py-2 px-2 text-start font-medium">{isAr ? 'المسمى' : 'Program / Grade'}</th>
                            <th className="py-2 px-2 text-start font-medium">{isAr ? 'الشعبة' : 'Section'}</th>
                            <th className="py-2 ps-2 pe-3 text-start font-medium">{isAr ? 'المسار' : 'Gender'}</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {filtered.map((row) => (
                            <tr key={`${row.gradeCode}-${row.sectionCode}`}>
                              <td className="py-2 ps-3 pe-2 tabular-nums text-slate-500">{row.seq}</td>
                              <td className="py-2 px-2 font-mono text-[11px] font-semibold text-slate-700 whitespace-nowrap">{row.stageCode}</td>
                              <td className="py-2 px-2 font-mono font-semibold text-slate-900 whitespace-nowrap">{row.gradeCode}</td>
                              <td className="py-2 px-2 text-slate-800">{isAr ? row.nameAr : row.nameEn}</td>
                              <td className="py-2 px-2 font-mono text-slate-700 whitespace-nowrap">{row.sectionName}</td>
                              <td className="py-2 ps-2 pe-3 font-mono text-[11px] font-semibold text-slate-600 whitespace-nowrap">{row.genderScope}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                );
              })()}

              {(adminModule === 'students' ||
                adminModule === 'attendance' ||
                adminModule === 'timetable' ||
                adminModule === 'gradebook' ||
                adminModule === 'hr_payroll' ||
                adminModule === 'transport' ||
                adminModule === 'library_inventory') && (
                <div className="grid gap-3 sm:grid-cols-3 text-xs">
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-3.5">
                    <div className="text-slate-500">{isAr ? 'الوحدة النشطة' : 'Active Module'}</div>
                    <div className="mt-1 font-semibold text-slate-900">
                      {isAr ? activeAdminMeta.labelAr : activeAdminMeta.labelEn}
                    </div>
                  </div>
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-3.5">
                    <div className="text-slate-500">{isAr ? 'اتجاه الواجهة' : 'Layout Direction'}</div>
                    <div className="mt-1 font-mono font-semibold text-slate-900">
                      {dir.toUpperCase()} ({locale.toUpperCase()})
                    </div>
                  </div>
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-3.5">
                    <div className="text-slate-500">{isAr ? 'واجهة البرمجة' : 'Connected API'}</div>
                    <div className="mt-1 truncate font-mono text-slate-800">
                      {activeAdminMeta.endpoint}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* ROUTE 5: /portal (Parent & Student Portal) */}
        {activeRoute === '/portal' && (
          <div className="p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex items-center gap-1 rounded-lg bg-slate-100 p-1">
                {CHILDREN_DATA.map((child) => (
                  <button
                    key={child.id}
                    type="button"
                    onClick={() => {
                      setSelectedChildId(child.id);
                      setPortalNotice(null);
                    }}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap ${
                      selectedChildId === child.id
                        ? 'bg-white text-slate-900 shadow-xs'
                        : 'text-slate-600'
                    }`}
                  >
                    {isAr ? child.nameAr : child.nameEn}
                  </button>
                ))}
              </div>

              <button
                type="button"
                onClick={() =>
                  setPortalNotice(
                    isAr
                      ? `جاهز للتحميل: /api/v1/academics/students/${activeChild.id}/report-card?lang=${locale}`
                      : `Prepared WeasyPrint PDF: /api/v1/academics/students/${activeChild.id}/report-card?lang=${locale}`,
                  )
                }
                style={{ backgroundColor: 'var(--brand-primary)' }}
                className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                {isAr ? 'تحميل كشف الدرجات PDF' : 'Download Report Card PDF'}
              </button>
            </div>

            {portalNotice && (
              <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
                {portalNotice}
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3 text-xs">
              <div className="rounded-lg border border-slate-200 p-4">
                <div className="text-slate-500">{isAr ? 'الطالب والصف' : 'Student & Grade'}</div>
                <div className="mt-1 text-sm font-bold text-slate-900">
                  {isAr ? activeChild.gradeAr : activeChild.gradeEn}
                </div>
                <div className="font-mono text-slate-500">{activeChild.admissionNo}</div>
              </div>
              <div className="rounded-lg border border-slate-200 p-4">
                <div className="text-slate-500">{isAr ? 'نسبة الحضور' : 'Attendance Rate'}</div>
                <div className="mt-1 text-2xl font-bold text-emerald-700 tabular-nums">
                  {activeChild.attendancePct}%
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-4">
                <div className="text-slate-500">{isAr ? 'المعدل الفصلي' : 'Term GPA'}</div>
                <div
                  style={{ color: 'var(--brand-primary)' }}
                  className="mt-1 text-2xl font-bold tabular-nums"
                >
                  {activeChild.gpa.toFixed(2)} · {activeChild.percent}%
                </div>
              </div>
            </div>

            <div className="grid gap-6 lg:grid-cols-2 text-xs">
              <div className="rounded-lg border border-slate-200 p-4 space-y-3">
                <h4 className="font-bold text-slate-900">
                  {isAr ? 'الواجبات المنزلية والاختبارات' : 'Homework & Quizzes'}
                </h4>
                <ul className="divide-y divide-slate-100">
                  {activeChild.homework.map((hw) => (
                    <li key={hw.id} className="flex items-center justify-between py-2">
                      <div>
                        <div className="font-semibold text-slate-900">
                          {isAr ? hw.titleAr : hw.titleEn}
                        </div>
                        <div className="text-slate-500">
                          {hw.subject} · {hw.due}
                        </div>
                      </div>
                      <span className="font-semibold text-slate-700">{hw.state}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <form
                onSubmit={handlePortalTransferSubmit}
                className="rounded-lg border border-slate-200 p-4 space-y-3"
              >
                <h4 className="font-bold text-slate-900">
                  {isAr ? 'الأقساط ورفع إيصال الحوالة البنكية' : 'Fee Installments & Bank-Transfer Receipt Upload'}
                </h4>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="portal-bank-ref" className="block font-semibold text-slate-700">
                      {isAr ? 'رقم مرجع الحوالة *' : 'Bank Reference No *'}
                    </label>
                    <input
                      id="portal-bank-ref"
                      required
                      dir="ltr"
                      placeholder="KUR-994120"
                      value={transferRef}
                      onChange={(e) => setTransferRef(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono"
                    />
                  </div>
                  <div>
                    <label htmlFor="portal-bank-amt" className="block font-semibold text-slate-700">
                      {isAr ? 'المبلغ المحول *' : 'Amount (USD) *'}
                    </label>
                    <input
                      id="portal-bank-amt"
                      required
                      type="number"
                      min="0.01"
                      step="0.01"
                      value={transferAmount}
                      onChange={(e) => setTransferAmount(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 font-mono"
                    />
                  </div>
                </div>
                <div>
                  <label htmlFor="portal-slip-file" className="block font-semibold text-slate-700">
                    {isAr ? 'صورة سند الإيداع' : 'Deposit Slip Photo'}
                  </label>
                  <input
                    id="portal-slip-file"
                    type="file"
                    accept="image/*,application/pdf"
                    onChange={(e) => setTransferFileName(e.target.files?.[0]?.name ?? null)}
                    className="mt-1 block w-full text-xs text-slate-600"
                  />
                </div>
                <button
                  type="submit"
                  style={{ backgroundColor: 'var(--brand-accent)' }}
                  className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 font-semibold text-white"
                >
                  <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                  {isAr ? 'إرسال إيصال الحوالة للتوثيق' : 'Upload Bank Transfer Slip'}
                </button>

                <div className="border-t border-slate-100 pt-2">
                  <div className="font-semibold text-slate-700">
                    {isAr ? 'الإيصالات المرسلة' : 'Submitted Receipts'}
                  </div>
                  <ul className="mt-1.5 space-y-1">
                    {receipts.slice(0, 3).map((r) => (
                      <li key={r.id} className="flex items-center justify-between font-mono text-[11px]">
                        <span>
                          {r.receiptNo} · {r.referenceNo} (${r.amount})
                        </span>
                        <span
                          className={
                            r.status === 'VERIFIED' ? 'text-emerald-700 font-semibold' : 'text-amber-700 font-semibold'
                          }
                        >
                          {r.status}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* ROUTE 6: /super-admin (SuperAdminDashboard) */}
        {activeRoute === '/super-admin' && (
          <div className="p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  {isAr ? 'بوابة مدير المنصة (/super-admin)' : 'Platform Super Admin Portal (/super-admin)'}
                </h3>
                <p className="text-xs text-slate-500">
                  {isAr
                    ? 'مدعوم بواسطة SuperAdminDashboard.tsx مع وكيل خادم يحمي مفتاح الإدارة.'
                    : 'Powered by SuperAdminDashboard.tsx with server-side proxy routes protecting PLATFORM_ADMIN_API_KEY.'}
                </p>
              </div>
              <div className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                {isAr ? 'المفتاح محمي على الخادم' : 'Server-Side Proxy Protected'}
              </div>
            </div>

            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full text-start text-xs">
                <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <tr>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'المؤسسة' : 'Institution'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'النطاق' : 'Domain'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'القطاع' : 'Sector'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'قاعدة البيانات' : 'Isolated DB'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الحالة' : 'Status'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'إجراء' : 'Action'}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {tenants.map((t) => (
                    <tr key={t.id}>
                      <td className="px-4 py-2.5 font-semibold text-slate-900">
                        {isAr ? t.nameAr : t.nameEn}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-slate-600">
                        {t.customDomain ?? `${t.slug}.erpdomain.com`}
                      </td>
                      <td className="px-4 py-2.5">
                        {t.institutionSector} · {t.institutionType}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-slate-600">
                        {t.dbName}@{t.dbHost}
                      </td>
                      <td className="px-4 py-2.5 font-semibold">
                        <span className={t.status === 'ACTIVE' ? 'text-emerald-700' : 'text-rose-700'}>
                          {t.status}
                        </span>
                      </td>
                      <td className="px-4 py-2.5">
                        <button
                          type="button"
                          onClick={() => onToggleTenantStatus(t.id)}
                          className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-semibold hover:bg-slate-50"
                        >
                          {t.status === 'ACTIVE'
                            ? isAr
                              ? 'إيقاف'
                              : 'Suspend'
                            : isAr
                              ? 'تفعيل'
                              : 'Activate'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
