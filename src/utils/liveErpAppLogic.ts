import type {
  AdminDashboardModuleKey,
  PortalAdmissionItem,
  PortalBankReceipt,
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from './frontendPortalsLogic';
import { SCHOOL_BRAND_PRESETS } from './frontendPortalsLogic';

export type DemoRoleKey =
  | 'super_admin'
  | 'principal'
  | 'registrar'
  | 'accountant'
  | 'teacher'
  | 'parent_student';

export interface DemoUserSession {
  role: DemoRoleKey;
  nameAr: string;
  nameEn: string;
  titleAr: string;
  titleEn: string;
  email: string;
  campusScopeAr: string;
  campusScopeEn: string;
  defaultRoute: PortalRoute;
  defaultModule: AdminDashboardModuleKey;
  allowedModules: AdminDashboardModuleKey[];
}

export interface DemoAuthEnvConfig {
  nodeEnv?: string;
  mode?: string;
  allowDemoLogin?: string | boolean;
}

/**
 * Gates quick role-switcher shortcuts and prefilled demo credentials behind an
 * explicit non-production check (`NODE_ENV !== 'production'` and `ALLOW_DEMO_LOGIN !== 'false'`).
 */
export function isDemoLoginEnabled(env?: DemoAuthEnvConfig): boolean {
  const metaEnv = (import.meta as unknown as { env?: Record<string, unknown> })?.env;
  const procEnv =
    typeof process !== 'undefined' && process?.env ? process.env : undefined;

  const explicitEnv = env?.nodeEnv ?? env?.mode;
  const runtimeEnv =
    (typeof procEnv?.NODE_ENV === 'string' ? procEnv.NODE_ENV : undefined) ??
    (typeof metaEnv?.MODE === 'string' ? metaEnv.MODE : undefined);
  const normalizedEnv = (explicitEnv ?? runtimeEnv ?? 'development').trim().toLowerCase();

  const rawFlag =
    env?.allowDemoLogin ??
    (metaEnv?.VITE_ALLOW_DEMO_LOGIN as string | boolean | undefined) ??
    procEnv?.ALLOW_DEMO_LOGIN;

  if (normalizedEnv === 'production' || normalizedEnv === 'prod') {
    return false;
  }

  if (typeof rawFlag === 'boolean') {
    return rawFlag;
  }
  if (typeof rawFlag === 'string') {
    const normalizedFlag = rawFlag.trim().toLowerCase();
    if (['false', '0', 'no', 'off'].includes(normalizedFlag)) {
      return false;
    }
    if (['true', '1', 'yes', 'on'].includes(normalizedFlag)) {
      return true;
    }
  }

  // Enabled only in non-production preview/dev unless explicitly disabled
  return true;
}

export const FUTURE_ACADEMY_PRESET: SchoolBrandPreset = {
  slug: 'future-academy-ye',
  nameAr: 'أكاديمية المستقبل النموذجية',
  nameEn: 'Future Model Academy',
  sector: 'PRIVATE',
  institutionType: 'MULTI_CAMPUS',
  primaryColor: '#1E3A8A',
  secondaryColor: '#0F172A',
  accentColor: '#B45309',
  hidePlatformBranding: false,
  heroTitleAr: 'نبني قادة المستقبل بمعايير أكاديمية عالمية وقيم أصيلة',
  heroTitleEn: 'Shaping Tomorrow’s Leaders with Academic Rigor & Purpose',
  heroSubtitleAr:
    'بيئة تعليمية ثنائية اللغة من التمهيدي حتى الثانوي بأحدث مختبرات العلوم والروبوتيك ومتابعة فورية لأولياء الأمور.',
  heroSubtitleEn:
    'A bilingual Pre-K to Grade 12 campus featuring modern STEM laboratories, structured academic advising, and real-time parent engagement.',
  aboutAr:
    'تأسست أكاديمية المستقبل النموذجية لتقديم تعليم مؤسسي منضبط يجمع بين المناهج الوطنية والدولية، مع فصل كامل للمسارات والمراحل الدراسية وإدارة مالية وأكاديمية شفافة.',
  aboutEn:
    'Future Model Academy delivers structured bilingual education combining national excellence with international STEM tracks, campus-level pastoral care, and transparent family portals.',
  admissionsOpen: true,
  contactEmail: 'admissions@futureacademy.edu.ye',
  contactPhone: '+967 1 552 800',
  addressAr: 'شارع الزبيري — المجمع التعليمي، صنعاء، اليمن',
  addressEn: 'Al-Zubairi Educational District, Sana’a, Yemen',
};

export const ALL_SCHOOL_PRESETS: SchoolBrandPreset[] = [
  FUTURE_ACADEMY_PRESET,
  ...SCHOOL_BRAND_PRESETS,
];

export const INITIAL_LIVE_ADMISSIONS: PortalAdmissionItem[] = [
  {
    id: 'adm-1',
    referenceNo: 'APP-2026-0101',
    studentNameAr: 'ريان محمد العولقي',
    studentNameEn: 'Rayan Mohammed Al-Awlaki',
    guardianPhone: '+967 777 412 880',
    campusCode: 'MAIN-BOYS',
    gradeLabel: 'Grade 7 Preparatory',
    status: 'APPLIED',
  },
  {
    id: 'adm-2',
    referenceNo: 'APP-2026-0102',
    studentNameAr: 'دانا طارق الشميري',
    studentNameEn: 'Dana Tariq Al-Shumairi',
    guardianPhone: '+967 771 205 640',
    campusCode: 'MAIN-GIRLS',
    gradeLabel: 'Grade 4 Primary',
    status: 'ACCEPTED',
  },
  {
    id: 'adm-3',
    referenceNo: 'APP-2026-0103',
    studentNameAr: 'يوسف عبدالله اليافعي',
    studentNameEn: 'Yousef Abdullah Al-Yafei',
    guardianPhone: '+967 773 891 210',
    campusCode: 'MAIN-BOYS',
    gradeLabel: 'Grade 4 Primary',
    status: 'ENROLLED',
  },
];

export const INITIAL_LIVE_RECEIPTS: PortalBankReceipt[] = [
  {
    id: 'rcp-1',
    receiptNo: 'RCP-2026-0080',
    studentId: 'child-salma',
    studentNameEn: 'Salma Abdullah Al-Yafei',
    studentNameAr: 'سلمى عبدالله اليافعي',
    installmentLabelEn: 'Term 1 Tuition Installment',
    installmentLabelAr: 'قسط الفصل الدراسي الأول',
    method: 'BANK_TRANSFER',
    referenceNo: 'KUR-2026-77412',
    amount: 145000,
    proofFileName: 'kuraimi-slip-77412.jpg',
    status: 'PENDING_VERIFICATION',
  },
  {
    id: 'rcp-2',
    receiptNo: 'RCP-2026-0079',
    studentId: 'child-yousef',
    studentNameEn: 'Yousef Abdullah Al-Yafei',
    studentNameAr: 'يوسف عبدالله اليافعي',
    installmentLabelEn: 'Registration & Books Fee',
    installmentLabelAr: 'رسوم التسجيل والكتب الدراسية',
    method: 'BANK_TRANSFER',
    referenceNo: 'CAC-2026-55210',
    amount: 95000,
    proofFileName: 'cac-bank-55210.pdf',
    status: 'VERIFIED',
  },
];

const ALL_ADMIN_MODULES: AdminDashboardModuleKey[] = [
  'admissions',
  'students',
  'academic_grades',
  'attendance',
  'timetable',
  'gradebook',
  'curricula',
  'remote_exams',
  'online_learning',
  'lms_insights',
  'finance',
  'approvals',
  'approval_workflows',
  'budget_vs_actual',
  'shareholders_equity',
  'hr_payroll',
  'transport',
  'library_inventory',
  'health_counseling',
  'canteen_wallet',
  'campus_life_hub',
  'ai_copilot',
  'billing_infra',
  'branding',
  'cms',
  'media',
  'templates',
  'backups',
];

export const DEMO_ROLE_PROFILES: Record<DemoRoleKey, DemoUserSession> = {
  super_admin: {
    role: 'super_admin',
    nameAr: 'م. طارق المنصور',
    nameEn: 'Eng. Tariq Al-Mansour',
    titleAr: 'مدير المنصة العام',
    titleEn: 'Platform Super Admin',
    email: 'superadmin@eduerp.cloud',
    campusScopeAr: 'جميع المدارس والفروع',
    campusScopeEn: 'All Schools & Campuses',
    defaultRoute: '/super-admin',
    defaultModule: 'admissions',
    allowedModules: ALL_ADMIN_MODULES,
  },
  principal: {
    role: 'principal',
    nameAr: 'د. نادية الشامي',
    nameEn: 'Dr. Nadia Al-Shami',
    titleAr: 'مديرة المدرسة',
    titleEn: 'School Principal',
    email: 'principal@futureacademy.edu.ye',
    campusScopeAr: 'الفرع الرئيسي — بنين وبنات',
    campusScopeEn: 'Main Campus — Boys & Girls',
    defaultRoute: '/dashboard',
    defaultModule: 'admissions',
    allowedModules: ALL_ADMIN_MODULES,
  },
  registrar: {
    role: 'registrar',
    nameAr: 'أ. خالد الريمي',
    nameEn: 'Khaled Al-Raimi',
    titleAr: 'مسجل القبول وشؤون الطلاب',
    titleEn: 'Admissions & Registrar',
    email: 'registrar@futureacademy.edu.ye',
    campusScopeAr: 'مكتب القبول والتسجيل',
    campusScopeEn: 'Admissions & Student Records',
    defaultRoute: '/dashboard',
    defaultModule: 'admissions',
    allowedModules: [
      'admissions',
      'students',
      'academic_grades',
      'attendance',
      'remote_exams',
      'transport',
      'health_counseling',
      'campus_life_hub',
      'approvals',
      'ai_copilot',
      'templates',
    ],
  },
  accountant: {
    role: 'accountant',
    nameAr: 'أ. سلوى الحداد',
    nameEn: 'Salwa Al-Haddad',
    titleAr: 'المدير المالي والمحاسب',
    titleEn: 'Finance Manager & Accountant',
    email: 'finance@futureacademy.edu.ye',
    campusScopeAr: 'الإدارة المالية والميزانية',
    campusScopeEn: 'Finance, GL & Budgeting',
    defaultRoute: '/dashboard',
    defaultModule: 'finance',
    allowedModules: [
      'finance',
      'approvals',
      'budget_vs_actual',
      'shareholders_equity',
      'canteen_wallet',
      'library_inventory',
      'hr_payroll',
      'billing_infra',
      'ai_copilot',
      'backups',
    ],
  },
  teacher: {
    role: 'teacher',
    nameAr: 'أ. عمر باوزير',
    nameEn: 'Omar Bawazir',
    titleAr: 'معلم العلوم والرياضيات',
    titleEn: 'Senior STEM Teacher',
    email: 'omar.stem@futureacademy.edu.ye',
    campusScopeAr: 'المرحلة الإعدادية والثانوية',
    campusScopeEn: 'Middle & Secondary Wing',
    defaultRoute: '/dashboard',
    defaultModule: 'attendance',
    allowedModules: [
      'attendance',
      'timetable',
      'gradebook',
      'curricula',
      'remote_exams',
      'online_learning',
      'students',
      'library_inventory',
      'campus_life_hub',
      'approvals',
      'ai_copilot',
    ],
  },
  parent_student: {
    role: 'parent_student',
    nameAr: 'أ. عبدالله اليافعي',
    nameEn: 'Abdullah Al-Yafei',
    titleAr: 'ولي أمر (سلمى ويوسف)',
    titleEn: 'Parent Guardian (Salma & Yousef)',
    email: 'parent.yafei@example.com',
    campusScopeAr: 'بوابة الأسرة والطالب',
    campusScopeEn: 'Family & Student Portal',
    defaultRoute: '/portal',
    defaultModule: 'admissions',
    allowedModules: [],
  },
};

export const DEMO_ROLE_LIST: DemoUserSession[] = [
  DEMO_ROLE_PROFILES.principal,
  DEMO_ROLE_PROFILES.registrar,
  DEMO_ROLE_PROFILES.accountant,
  DEMO_ROLE_PROFILES.teacher,
  DEMO_ROLE_PROFILES.parent_student,
  DEMO_ROLE_PROFILES.super_admin,
];

export function resolveRoleDestination(role: DemoRoleKey): {
  route: PortalRoute;
  defaultModule: AdminDashboardModuleKey;
  allowedModules: AdminDashboardModuleKey[];
} {
  const profile = DEMO_ROLE_PROFILES[role];
  return {
    route: profile.defaultRoute,
    defaultModule: profile.defaultModule,
    allowedModules: profile.allowedModules,
  };
}

export interface AdmissionWizardInput {
  studentNameAr: string;
  studentNameEn: string;
  dateOfBirth: string;
  gender: 'MALE' | 'FEMALE';
  campusName: string;
  applyingGrade: string;
  guardianName: string;
  guardianRelation: string;
  guardianPhone: string;
  guardianEmail: string;
  previousSchool: string;
  notes: string;
}

export interface StepValidationResult {
  valid: boolean;
  errorAr?: string;
  errorEn?: string;
}

export function validateAdmissionStep(
  step: 1 | 2 | 3,
  input: AdmissionWizardInput,
): StepValidationResult {
  if (step === 1) {
    if (!input.studentNameAr.trim() || !input.studentNameEn.trim()) {
      return {
        valid: false,
        errorAr: 'يرجى إدخال اسم الطالب بالعربية والإنجليزية.',
        errorEn: 'Please enter the student full name in both Arabic and English.',
      };
    }
    if (!input.dateOfBirth.trim()) {
      return {
        valid: false,
        errorAr: 'يرجى تحديد تاريخ ميلاد الطالب.',
        errorEn: 'Please provide the student date of birth.',
      };
    }
    return { valid: true };
  }

  if (step === 2) {
    if (!input.guardianName.trim()) {
      return {
        valid: false,
        errorAr: 'يرجى إدخال اسم ولي الأمر الكامل.',
        errorEn: 'Please enter the guardian full name.',
      };
    }
    if (input.guardianPhone.replace(/\D/g, '').length < 8) {
      return {
        valid: false,
        errorAr: 'يرجى إدخال رقم هاتف صحيح لولي الأمر (8 أرقام على الأقل).',
        errorEn: 'Please enter a valid guardian phone number (at least 8 digits).',
      };
    }
    if (!input.applyingGrade.trim()) {
      return {
        valid: false,
        errorAr: 'يرجى اختيار الصف الدراسي المطلوب.',
        errorEn: 'Please choose the target grade level.',
      };
    }
    return { valid: true };
  }

  const s1 = validateAdmissionStep(1, input);
  if (!s1.valid) return s1;
  return validateAdmissionStep(2, input);
}

export interface ReportCardSubjectRow {
  code: string;
  subjectAr: string;
  subjectEn: string;
  maxScore: number;
  score: number;
  gradeLetter: string;
  remarkAr: string;
  remarkEn: string;
}

export interface ReportCardPayload {
  certificateNo: string;
  academicYear: string;
  termAr: string;
  termEn: string;
  studentNameAr: string;
  studentNameEn: string;
  admissionNo: string;
  gradeAr: string;
  gradeEn: string;
  attendancePct: number;
  subjects: ReportCardSubjectRow[];
  totalScore: number;
  maxTotal: number;
  percentage: number;
  gpa: number;
  standingAr: string;
  standingEn: string;
}

export function gradeLetterFromPct(pct: number): string {
  if (pct >= 95) return 'A+';
  if (pct >= 90) return 'A';
  if (pct >= 85) return 'B+';
  if (pct >= 80) return 'B';
  if (pct >= 70) return 'C';
  if (pct >= 60) return 'D';
  return 'F';
}

export function buildReportCardPayload(params: {
  studentNameAr: string;
  studentNameEn: string;
  admissionNo: string;
  gradeAr: string;
  gradeEn: string;
  attendancePct: number;
  scores: Array<{
    code: string;
    subjectAr: string;
    subjectEn: string;
    score: number;
    maxScore?: number;
  }>;
}): ReportCardPayload {
  const subjects: ReportCardSubjectRow[] = params.scores.map((item) => {
    const maxScore = item.maxScore ?? 100;
    const clamped = Math.max(0, Math.min(maxScore, item.score));
    const pct = maxScore > 0 ? (clamped / maxScore) * 100 : 0;
    const gradeLetter = gradeLetterFromPct(pct);
    return {
      code: item.code,
      subjectAr: item.subjectAr,
      subjectEn: item.subjectEn,
      maxScore,
      score: clamped,
      gradeLetter,
      remarkAr: pct >= 90 ? 'امتياز' : pct >= 80 ? 'جيد جداً' : pct >= 70 ? 'جيد' : 'يحتاج متابعة',
      remarkEn: pct >= 90 ? 'Distinction' : pct >= 80 ? 'Very Good' : pct >= 70 ? 'Good' : 'Needs Support',
    };
  });

  const totalScore = subjects.reduce((sum, s) => sum + s.score, 0);
  const maxTotal = subjects.reduce((sum, s) => sum + s.maxScore, 0);
  const percentage = maxTotal > 0 ? Number(((totalScore / maxTotal) * 100).toFixed(1)) : 0;
  const gpa = Number(Math.min(4, (percentage / 100) * 4).toFixed(2));

  return {
    certificateNo: `RC-2026-${params.admissionNo.replace(/[^A-Z0-9]/gi, '').slice(-4) || '0104'}`,
    academicYear: '2026–2027',
    termAr: 'الفصل الدراسي الأول',
    termEn: 'First Semester',
    studentNameAr: params.studentNameAr,
    studentNameEn: params.studentNameEn,
    admissionNo: params.admissionNo,
    gradeAr: params.gradeAr,
    gradeEn: params.gradeEn,
    attendancePct: params.attendancePct,
    subjects,
    totalScore,
    maxTotal,
    percentage,
    gpa,
    standingAr: percentage >= 90 ? 'مرتبة الشرف الأولى' : percentage >= 80 ? 'تقدير ممتاز' : 'ناجح ومنقول',
    standingEn: percentage >= 90 ? 'First Honors List' : percentage >= 80 ? 'High Merit' : 'Good Standing',
  };
}

export function formatMoney(amount: number, currency: string, locale: PortalLocale): string {
  const formatted = new Intl.NumberFormat(locale === 'ar' ? 'ar-YE' : 'en-US', {
    maximumFractionDigits: currency === 'USD' ? 2 : 0,
    minimumFractionDigits: currency === 'USD' ? 2 : 0,
  }).format(amount);
  return `${formatted} ${currency}`;
}
