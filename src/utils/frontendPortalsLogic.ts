export type PortalLocale = 'ar' | 'en';
export type PortalRoute =
  | '/'
  | '/apply'
  | '/register-school'
  | '/login'
  | '/dashboard'
  | '/portal'
  | '/super-admin';

export type AdminDashboardModuleKey =
  | 'admissions'
  | 'students'
  | 'academic_grades'
  | 'attendance'
  | 'timetable'
  | 'gradebook'
  | 'curricula'
  | 'remote_exams'
  | 'online_learning'
  | 'lms_insights'
  | 'finance'
  | 'approvals'
  | 'approval_workflows'
  | 'budget_vs_actual'
  | 'shareholders_equity'
  | 'hr_payroll'
  | 'transport'
  | 'library_inventory'
  | 'health_counseling'
  | 'canteen_wallet'
  | 'campus_life_hub'
  | 'ai_copilot'
  | 'billing_infra'
  | 'branding'
  | 'cms'
  | 'media'
  | 'templates'
  | 'backups';

export interface SchoolBrandPreset {
  slug: string;
  nameEn: string;
  nameAr: string;
  sector: 'PRIVATE' | 'PUBLIC';
  institutionType: 'K12' | 'COLLEGE' | 'MULTI_CAMPUS';
  primaryColor: string;
  secondaryColor: string;
  accentColor: string;
  hidePlatformBranding: boolean;
  heroTitleEn: string;
  heroTitleAr: string;
  heroSubtitleEn: string;
  heroSubtitleAr: string;
  aboutEn: string;
  aboutAr: string;
  admissionsOpen: boolean;
  contactPhone: string;
  contactEmail: string;
  addressEn: string;
  addressAr: string;
}

export interface PortalBankReceipt {
  id: string;
  receiptNo: string;
  studentId: string;
  studentNameEn: string;
  studentNameAr: string;
  installmentLabelEn: string;
  installmentLabelAr: string;
  method: 'BANK_TRANSFER' | 'CASH';
  referenceNo: string;
  amount: number;
  proofFileName: string | null;
  status: 'PENDING_VERIFICATION' | 'VERIFIED' | 'REJECTED';
}

export interface PortalAdmissionItem {
  id: string;
  referenceNo: string;
  studentNameAr: string;
  studentNameEn: string;
  guardianPhone: string;
  campusCode: string;
  gradeLabel: string;
  status: 'APPLIED' | 'ACCEPTED' | 'ENROLLED';
}

export const ADMIN_DASHBOARD_MODULES: Array<{
  key: AdminDashboardModuleKey;
  labelEn: string;
  labelAr: string;
  endpoint: string;
}> = [
  { key: 'admissions', labelEn: 'Admissions', labelAr: 'القبول والتسجيل', endpoint: '/api/v1/sis/admissions' },
  { key: 'students', labelEn: 'Students', labelAr: 'شؤون الطلاب', endpoint: '/api/v1/sis/students' },
  { key: 'academic_grades', labelEn: 'Academic Grades (Pre-0–Postgrad)', labelAr: 'المراحل والصفوف (تمهيدي–دكتوراه)', endpoint: '/api/v1/academics/programs' },
  { key: 'attendance', labelEn: 'Attendance', labelAr: 'الحضور والغياب', endpoint: '/api/v1/attendance/bulk' },
  { key: 'timetable', labelEn: 'Timetable', labelAr: 'الجدول الدراسي', endpoint: '/api/v1/academics/timetable/slots' },
  { key: 'gradebook', labelEn: 'Gradebook', labelAr: 'سجل الدرجات', endpoint: '/api/v1/academics/exams' },
  { key: 'curricula', labelEn: 'Curricula Studio', labelAr: 'استوديو المناهج العلمية', endpoint: '/api/v1/curricula/frameworks' },
  { key: 'remote_exams', labelEn: 'Remote Exams & Proctoring', labelAr: 'الاختبارات عن بُعد والمراقبة', endpoint: '/api/v1/remote-exams/policies' },
  { key: 'online_learning', labelEn: 'Online Learning', labelAr: 'التعليم الإلكتروني', endpoint: '/api/v1/lms/courses' },
  { key: 'lms_insights', labelEn: 'LMS Insights', labelAr: 'تحليلات التعلم الإلكتروني', endpoint: '/api/v1/lms/courses' },
  { key: 'finance', labelEn: 'Finance & Receipts', labelAr: 'المالية والإيصالات', endpoint: '/api/v1/finance/receipts/pending-verification' },
  { key: 'approvals', labelEn: 'Approvals Inbox', labelAr: 'صندوق الاعتمادات', endpoint: '/api/v1/approvals/instances' },
  { key: 'approval_workflows', labelEn: 'Approval Workflows Studio', labelAr: 'استوديو مسارات الاعتماد', endpoint: '/api/v1/approvals/workflows' },
  { key: 'budget_vs_actual', labelEn: 'Budget vs. Actual', labelAr: 'الميزانية مقابل الفعلي', endpoint: '/api/v1/finance/reports/budget-vs-actual' },
  { key: 'shareholders_equity', labelEn: 'Shareholders & Equity', labelAr: 'الشركاء وحقوق الملكية', endpoint: '/api/v1/finance/equity' },
  { key: 'hr_payroll', labelEn: 'HR & Payroll', labelAr: 'الموارد والرواتب', endpoint: '/api/v1/hr/payroll/runs/generate' },
  { key: 'transport', labelEn: 'Transport', labelAr: 'النقل المدرسي', endpoint: '/api/v1/operations/transport/routes' },
  { key: 'library_inventory', labelEn: 'Multi-Scope Libraries', labelAr: 'المكتبات متعددة النطاق', endpoint: '/api/v1/library/collections' },
  { key: 'health_counseling', labelEn: 'Health & Counseling', labelAr: 'العيادة والإرشاد', endpoint: '/api/v1/campus-life/counseling/cases' },
  { key: 'canteen_wallet', labelEn: 'Wallet & Canteen POS', labelAr: 'المحفظة والمقصف', endpoint: '/api/v1/campus-life/canteen/pos/checkout' },
  { key: 'campus_life_hub', labelEn: 'Substitutions, Hostel, PTC & QA', labelAr: 'الاحتياط والسكن والفعاليات والجودة', endpoint: '/api/v1/campus-life/substitutions' },
  { key: 'branding', labelEn: 'White-Label Branding', labelAr: 'الهوية والألوان', endpoint: '/api/v1/branding' },
  { key: 'cms', labelEn: 'Landing Page CMS', labelAr: 'إدارة الموقع', endpoint: '/api/v1/cms/landing-page' },
  { key: 'media', labelEn: 'Media Manager', labelAr: 'مدير الوسائط', endpoint: '/api/v1/cms/media' },
  { key: 'templates', labelEn: 'Message Templates', labelAr: 'قوالب الإشعارات', endpoint: '/api/v1/communications/templates' },
  { key: 'ai_copilot', labelEn: 'AI Copilot & Assistants', labelAr: 'المساعد الذكي والذكاء الاصطناعي', endpoint: '/api/v1/ai/copilot/query' },
  { key: 'billing_infra', labelEn: 'Billing & Infrastructure', labelAr: 'الفوترة والبنية التحتية', endpoint: '/api/v1/billing/subscription' },
  { key: 'backups', labelEn: 'School Backups', labelAr: 'النسخ الاحتياطي', endpoint: '/api/v1/system/backups' },
];

export const SCHOOL_BRAND_PRESETS: SchoolBrandPreset[] = [
  {
    slug: 'alnoor-academy',
    nameEn: 'Al-Noor International Academy',
    nameAr: 'أكاديمية النور الدولية',
    sector: 'PRIVATE',
    institutionType: 'MULTI_CAMPUS',
    primaryColor: '#1E3A8A',
    secondaryColor: '#0D9488',
    accentColor: '#D97706',
    hidePlatformBranding: true,
    heroTitleEn: 'Empowering Bilingual Excellence from K-12 to University',
    heroTitleAr: 'نصنع التميز التعليمي ثنائي اللغة من التمهيدي حتى الجامعة',
    heroSubtitleEn:
      'Accredited STEM & bilingual programs with instant WhatsApp parent updates, transparent tuition installments, and campus safety.',
    heroSubtitleAr:
      'برامج تعليمية معتمدة ثنائية اللغة مع متابعة فورية لأولياء الأمور وشفافية كاملة في الرسوم والحضور المدرسي.',
    aboutEn:
      'Al-Noor International Academy serves three campuses with modern STEM laboratories, accredited bilingual tracks, and digital family portals.',
    aboutAr:
      'تضم أكاديمية النور الدولية ثلاثة فروع تعليمية مجهزة بمختبرات العلوم والحاسوب ومسارات تعليمية معتمدة باللغتين العربية والإنجليزية.',
    admissionsOpen: true,
    contactPhone: '+967 1 445 890',
    contactEmail: 'admissions@alnoor.edu.ye',
    addressEn: 'Hadda Street, Diplomatic Quarter, Sanaa',
    addressAr: 'شارع حدة، الحي الدبلوماسي، صنعاء',
  },
  {
    slug: 'sanaa-public-01',
    nameEn: 'Sanaa Public Secondary School 01',
    nameAr: 'مدرسة صنعاء الثانوية الحكومية 01',
    sector: 'PUBLIC',
    institutionType: 'K12',
    primaryColor: '#0F766E',
    secondaryColor: '#1D4ED8',
    accentColor: '#B45309',
    hidePlatformBranding: false,
    heroTitleEn: 'Public Secondary Education Built for National Excellence',
    heroTitleAr: 'تعليم ثانوي حكومي متميز لخدمة المجتمع وبناء المستقبل',
    heroSubtitleEn:
      'Free government textbook circulation, Ministry-aligned attendance reporting, and digital student transcripts.',
    heroSubtitleAr:
      'توزيع الكتب المدرسية المجانية وتقارير الحضور المعتمدة وكشوف الدرجات الإلكترونية.',
    aboutEn:
      'Operating under Ministry of Education guidelines with hybrid campus-edge resilience for uninterrupted attendance and exam grading.',
    aboutAr:
      'تعمل المدرسة وفق معايير وزارة التربية والتعليم مع دعم التشغيل المحلي لضمان استمرارية الحضور والاختبارات.',
    admissionsOpen: true,
    contactPhone: '+967 1 221 310',
    contactEmail: 'office@sanaapublic01.edu.ye',
    addressEn: 'Al-Tahrir District, Sanaa',
    addressAr: 'مديرية التحرير، صنعاء',
  },
  {
    slug: 'aden-tech-college',
    nameEn: 'Aden College of Engineering & IT',
    nameAr: 'كلية عدن للهندسة وتقنية المعلومات',
    sector: 'PRIVATE',
    institutionType: 'COLLEGE',
    primaryColor: '#7C2D12',
    secondaryColor: '#0369A1',
    accentColor: '#CA8A04',
    hidePlatformBranding: true,
    heroTitleEn: 'Credit-Hour Engineering & Computing Degrees in Aden',
    heroTitleAr: 'برامج الساعات المعتمدة في الهندسة وتقنية المعلومات في عدن',
    heroSubtitleEn:
      'Dedicated PostgreSQL sovereignty, prerequisite-aware course registration, and automated bilingual GPA transcripts.',
    heroSubtitleAr:
      'تسجيل مساقات ذكي بضوابط المتطلبات السابقة وكشوف درجات ومعدلات تراكمية ثنائية اللغة.',
    aboutEn:
      'Aden College of Engineering & IT delivers BSc programs in Software Engineering, Networks, and Civil Engineering.',
    aboutAr:
      'تقدم كلية عدن برامج البكالوريوس في هندسة البرمجيات والشبكات والهندسة المدنية وفق نظام الساعات المعتمدة.',
    admissionsOpen: true,
    contactPhone: '+967 2 355 120',
    contactEmail: 'registrar@adentech.edu.ye',
    addressEn: 'Khormaksar University Boulevard, Aden',
    addressAr: 'شارع الجامعة، خورمكسر، عدن',
  },
];

const HEX_RE = /^#[0-9A-Fa-f]{6}$/;

export function getLocaleDirection(locale: PortalLocale): 'rtl' | 'ltr' {
  return locale === 'ar' ? 'rtl' : 'ltr';
}

export function sanitizeBrandHex(input: string, fallback: string): string {
  return HEX_RE.test(input.trim()) ? input.trim() : fallback;
}

export function buildThemeCssVars(brand: Pick<SchoolBrandPreset, 'primaryColor' | 'secondaryColor' | 'accentColor'>): Record<string, string> {
  return {
    '--brand-primary': sanitizeBrandHex(brand.primaryColor, '#1E3A8A'),
    '--brand-secondary': sanitizeBrandHex(brand.secondaryColor, '#0D9488'),
    '--brand-accent': sanitizeBrandHex(brand.accentColor, '#D97706'),
  };
}

export function submitPortalAdmission(
  existing: PortalAdmissionItem[],
  input: {
    studentNameAr: string;
    studentNameEn: string;
    guardianPhone: string;
    campusCode: string;
    gradeLabel: string;
  },
): { ok: true; item: PortalAdmissionItem; nextList: PortalAdmissionItem[] } | { ok: false; error: string } {
  if (!input.studentNameAr.trim() || !input.studentNameEn.trim()) {
    return { ok: false, error: 'Student bilingual names (Arabic and English) are required.' };
  }
  if (!input.guardianPhone.trim() || input.guardianPhone.trim().length < 7) {
    return { ok: false, error: 'A valid guardian phone number is required.' };
  }
  const seq = String(existing.length + 101).padStart(4, '0');
  const item: PortalAdmissionItem = {
    id: `app-${Date.now()}-${seq}`,
    referenceNo: `APP-2026-${seq}`,
    studentNameAr: input.studentNameAr.trim(),
    studentNameEn: input.studentNameEn.trim(),
    guardianPhone: input.guardianPhone.trim(),
    campusCode: input.campusCode,
    gradeLabel: input.gradeLabel,
    status: 'APPLIED',
  };
  return { ok: true, item, nextList: [item, ...existing] };
}

export function submitBankTransferSlip(
  existing: PortalBankReceipt[],
  input: {
    studentId: string;
    studentNameEn: string;
    studentNameAr: string;
    installmentLabelEn: string;
    installmentLabelAr: string;
    referenceNo: string;
    amount: number;
    proofFileName: string | null;
  },
): { ok: true; receipt: PortalBankReceipt; nextList: PortalBankReceipt[] } | { ok: false; error: string } {
  const ref = input.referenceNo.trim();
  if (!ref) {
    return { ok: false, error: 'Bank transfer reference number is required.' };
  }
  if (!Number.isFinite(input.amount) || input.amount <= 0) {
    return { ok: false, error: 'Transfer amount must be greater than zero.' };
  }
  if (existing.some((r) => r.referenceNo.toLowerCase() === ref.toLowerCase())) {
    return { ok: false, error: `Reference ${ref} was already submitted.` };
  }
  const num = String(existing.length + 81).padStart(4, '0');
  const receipt: PortalBankReceipt = {
    id: `rcp-portal-${num}`,
    receiptNo: `RCP-2026-${num}`,
    studentId: input.studentId,
    studentNameEn: input.studentNameEn,
    studentNameAr: input.studentNameAr,
    installmentLabelEn: input.installmentLabelEn,
    installmentLabelAr: input.installmentLabelAr,
    method: 'BANK_TRANSFER',
    referenceNo: ref,
    amount: Number(input.amount.toFixed(2)),
    proofFileName: input.proofFileName || 'deposit-slip.jpg',
    status: 'PENDING_VERIFICATION',
  };
  return { ok: true, receipt, nextList: [receipt, ...existing] };
}

export function verifyBankTransferReceipt(
  existing: PortalBankReceipt[],
  receiptId: string,
  decision: 'VERIFIED' | 'REJECTED',
): PortalBankReceipt[] {
  return existing.map((r) => (r.id === receiptId ? { ...r, status: decision } : r));
}
