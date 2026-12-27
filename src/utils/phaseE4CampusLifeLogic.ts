/**
 * Phase E4 Pure Domain Logic:
 *  - Dynamic multi-step admissions registration (auto-sibling linking, medical/allergy intake,
 *    transport stop, tenant-confined /media/ document checklist, PRIVATE deposit vs PUBLIC zoning)
 *  - Zero-PII public QR application status tracking (/apply/status/[token])
 *  - Multi-scope Libraries (Tenant, Campus, Grade PRE0..PG-PHD, Digital E-Library) +
 *    Exam/Curriculum reading list linking + automated overdue-fine posting into balanced GL (DR 1200 / CR 4150)
 *  - Extended Campus-Life modules toggleable via enabled_modules:
 *      * Smart Timetable clash-free Teacher Substitutions
 *      * Health/Clinic & strictly ABAC-isolated Counseling/Safeguarding + Remote Exam IEP extended time
 *      * Student Digital Wallet & Canteen POS (balanced GL 2150 liability, daily cap, allergy auto-block)
 *      * Hostel/Boarding, PTC with Jitsi meet.<BASE_DOMAIN>, Alumni Transcript QR -> /verify/[token], QA Evidence Packs
 */

import type { AdminDashboardModuleKey } from './frontendPortalsLogic';

export type SchoolSectorType = 'PRIVATE' | 'PUBLIC';

// ------------------------------------------------------------------
// 1. Dynamic Admissions Registration & Zero-PII QR Status Tracking
// ------------------------------------------------------------------
export interface KnownEnrolledSibling {
  studentId: string;
  studentNo: string;
  nameAr: string;
  nameEn: string;
  gradeCode: string;
  guardianPhoneNormalized: string;
  guardianNameAr: string;
  guardianNameEn: string;
}

export const KNOWN_ENROLLED_SIBLINGS: KnownEnrolledSibling[] = [
  {
    studentId: 'child-salma',
    studentNo: 'STU-2026-0412',
    nameAr: 'سلمى عبدالله اليافعي',
    nameEn: 'Salma Abdullah Al-Yafei',
    gradeCode: 'G9',
    guardianPhoneNormalized: '967773891210',
    guardianNameAr: 'عبدالله اليافعي',
    guardianNameEn: 'Abdullah Al-Yafei',
  },
  {
    studentId: 'child-yousef',
    studentNo: 'STU-2026-0419',
    nameAr: 'يوسف عبدالله اليافعي',
    nameEn: 'Yousef Abdullah Al-Yafei',
    gradeCode: 'G4',
    guardianPhoneNormalized: '967773891210',
    guardianNameAr: 'عبدالله اليافعي',
    guardianNameEn: 'Abdullah Al-Yafei',
  },
  {
    studentId: 'stu-qahtani-1',
    studentNo: 'STU-2026-0101',
    nameAr: 'أحمد منصور القحطاني',
    nameEn: 'Ahmed Mansour Al-Qahtani',
    gradeCode: 'G10',
    guardianPhoneNormalized: '967771234567',
    guardianNameAr: 'منصور القحطاني',
    guardianNameEn: 'Mansour Al-Qahtani',
  },
];

export const TRANSPORT_STOPS = [
  { code: 'NONE', labelAr: 'بدون نقل مدرسي (ولي الأمر)', labelEn: 'No School Bus (Parent Drop-off)', feeYer: 0 },
  { code: 'STOP-HADDA-01', labelAr: 'حي حدة — جولة المصباحي (حافلة B-01)', labelEn: 'Hadda — Al-Misbahi Circle (Bus B-01)', feeYer: 25000 },
  { code: 'STOP-ZUBAIRI-02', labelAr: 'شارع الزبيري — المركز الطبي (حافلة B-02)', labelEn: 'Al-Zubairi St — Medical Plaza (Bus B-02)', feeYer: 22000 },
  { code: 'STOP-TAHRIR-03', labelAr: 'مديرية التحرير — المجمع الشمالي (حافلة B-03)', labelEn: 'Al-Tahrir District — North Hub (Bus B-03)', feeYer: 20000 },
];

export interface DynamicAdmissionDraft {
  studentNameAr: string;
  studentNameEn: string;
  dateOfBirth: string;
  gender: 'MALE' | 'FEMALE';
  campusCode: string;
  applyingGradeCode: string;
  guardianName: string;
  guardianRelation: string;
  guardianPhone: string;
  guardianEmail: string;
  linkedSiblingStudentId: string | null;
  allergies: string[];
  chronicConditions: string;
  immunizationComplete: boolean;
  transportStopCode: string;
  uploadedDocs: Array<{ docKey: string; labelEn: string; labelAr: string; mediaUrl: string }>;
  seatDepositAmountYer: number;
  seatDepositMethod: 'BANK_TRANSFER' | 'CASH_AT_CAMPUS' | 'WAIVED_PUBLIC';
  publicZoningCode: string;
  previousSchool: string;
}

export interface PublicApplicationStatusView {
  referenceNo: string;
  trackingToken: string;
  status: 'APPLIED' | 'WAITLISTED' | 'INTERVIEW_SCHEDULED' | 'ACCEPTED' | 'ENROLLED' | 'REJECTED';
  campusCode: string;
  gradeCode: string;
  sector: SchoolSectorType;
  waitlistPosition: number | null;
  interviewScheduledAt: string | null;
  seatDepositStatus: 'NOT_REQUIRED' | 'PENDING' | 'PAID';
  publicZoningVerified: boolean;
  schoolNameAr: string;
  schoolNameEn: string;
  updatedAt: string;
}

export function normalizePhoneDigits(phone: string): string {
  return (phone || '').replace(/\D/g, '');
}

export function detectMatchingSiblings(
  guardianPhone: string,
  catalog: KnownEnrolledSibling[] = KNOWN_ENROLLED_SIBLINGS,
): KnownEnrolledSibling[] {
  const digits = normalizePhoneDigits(guardianPhone);
  if (digits.length < 7) return [];
  const suffix = digits.slice(-9);
  return catalog.filter((s) => s.guardianPhoneNormalized.endsWith(suffix));
}

export function isTenantMediaPathValid(url: string, tenantSlug: string): boolean {
  const cleaned = (url || '').trim();
  const prefix = `/media/${tenantSlug.trim().toLowerCase()}/`;
  if (!cleaned.startsWith(prefix)) return false;
  if (cleaned.includes('..') || cleaned.includes('\\') || cleaned.includes('?') || cleaned.includes('#')) {
    return false;
  }
  return /\.(pdf|png|jpe?g|webp|docx?|mp3|mp4|epub|zip)$/i.test(cleaned);
}

export function buildApplicationTrackingToken(tenantSlug: string, referenceNo: string): string {
  const seed = `${tenantSlug.toLowerCase()}|${referenceNo.toUpperCase()}|E4-STATUS`;
  let hash = 2166136261;
  for (let i = 0; i < seed.length; i += 1) {
    hash ^= seed.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  const hex = (hash >>> 0).toString(16).toUpperCase().padStart(8, '0');
  const cleanRef = referenceNo.toUpperCase().replace(/[^A-Z0-9-]/g, '').slice(0, 18);
  return `APPQ-${cleanRef}-${hex}`;
}

export function validateDynamicRegistrationStep(
  step: 1 | 2 | 3,
  draft: DynamicAdmissionDraft,
  sector: SchoolSectorType,
  tenantSlug: string,
): { valid: boolean; errorEn?: string; errorAr?: string } {
  if (step === 1) {
    if (!draft.studentNameAr.trim() || !draft.studentNameEn.trim()) {
      return {
        valid: false,
        errorEn: 'Enter student full name in both Arabic and English.',
        errorAr: 'يرجى إدخال اسم الطالب بالعربية والإنجليزية.',
      };
    }
    if (!draft.dateOfBirth.trim()) {
      return {
        valid: false,
        errorEn: 'Date of birth is required.',
        errorAr: 'تاريخ ميلاد الطالب مطلوب.',
      };
    }
    return { valid: true };
  }

  if (step === 2) {
    if (!draft.guardianName.trim()) {
      return {
        valid: false,
        errorEn: 'Guardian full name is required.',
        errorAr: 'اسم ولي الأمر الكامل مطلوب.',
      };
    }
    if (normalizePhoneDigits(draft.guardianPhone).length < 8) {
      return {
        valid: false,
        errorEn: 'Guardian phone number must contain at least 8 digits.',
        errorAr: 'رقم هاتف ولي الأمر يجب أن يحتوي على 8 أرقام على الأقل.',
      };
    }
    return { valid: true };
  }

  // Step 3: Documents (confined to tenant /media/) + sector-specific rules
  for (const doc of draft.uploadedDocs) {
    if (!isTenantMediaPathValid(doc.mediaUrl, tenantSlug)) {
      return {
        valid: false,
        errorEn: `Document '${doc.labelEn}' must stay inside /media/${tenantSlug}/.`,
        errorAr: `المستند '${doc.labelAr}' يجب أن يكون ضمن مسار /media/${tenantSlug}/.`,
      };
    }
  }
  if (sector === 'PUBLIC') {
    if ((draft.publicZoningCode || '').trim().length < 4) {
      return {
        valid: false,
        errorEn: 'Public sector admissions require a valid Ministry catchment zoning code (min 4 chars).',
        errorAr: 'القبول في المدارس الحكومية يتطلب إدخال رمز النطاق الجغرافي الوزاري (4 أحرف على الأقل).',
      };
    }
  } else if (draft.seatDepositAmountYer < 0) {
    return {
      valid: false,
      errorEn: 'Seat reservation deposit cannot be negative.',
      errorAr: 'عربون حجز المقعد لا يمكن أن يكون سالباً.',
    };
  }
  return { valid: true };
}

/**
 * Strictly constructs a zero-PII public status payload suitable for /apply/status/[token].
 * Deliberately excludes student name, guardian name/phone/email, medical allergies, and address.
 */
export function buildZeroPiiApplicationStatusView(params: {
  referenceNo: string;
  tenantSlug: string;
  status: PublicApplicationStatusView['status'];
  campusCode: string;
  gradeCode: string;
  sector: SchoolSectorType;
  waitlistPosition?: number | null;
  interviewScheduledAt?: string | null;
  seatDepositStatus?: PublicApplicationStatusView['seatDepositStatus'];
  publicZoningVerified?: boolean;
  schoolNameAr: string;
  schoolNameEn: string;
  updatedAt?: string;
}): PublicApplicationStatusView {
  return {
    referenceNo: params.referenceNo,
    trackingToken: buildApplicationTrackingToken(params.tenantSlug, params.referenceNo),
    status: params.status,
    campusCode: params.campusCode,
    gradeCode: params.gradeCode,
    sector: params.sector,
    waitlistPosition: params.waitlistPosition ?? null,
    interviewScheduledAt: params.interviewScheduledAt ?? null,
    seatDepositStatus:
      params.seatDepositStatus ?? (params.sector === 'PUBLIC' ? 'NOT_REQUIRED' : 'PENDING'),
    publicZoningVerified: Boolean(params.publicZoningVerified),
    schoolNameAr: params.schoolNameAr,
    schoolNameEn: params.schoolNameEn,
    updatedAt: params.updatedAt ?? '2026-12-26 11:45 UTC',
  };
}

export const INITIAL_PUBLIC_APPLICATION_STATUSES: PublicApplicationStatusView[] = [
  buildZeroPiiApplicationStatusView({
    referenceNo: 'APP-2026-0101',
    tenantSlug: 'future-academy-ye',
    status: 'INTERVIEW_SCHEDULED',
    campusCode: 'MAIN-BOYS',
    gradeCode: 'G7',
    sector: 'PRIVATE',
    waitlistPosition: null,
    interviewScheduledAt: '2026-12-29 09:30 AM (Room A-102)',
    seatDepositStatus: 'PENDING',
    schoolNameAr: 'أكاديمية المستقبل النموذجية',
    schoolNameEn: 'Future Model Academy',
  }),
  buildZeroPiiApplicationStatusView({
    referenceNo: 'APP-2026-0102',
    tenantSlug: 'future-academy-ye',
    status: 'WAITLISTED',
    campusCode: 'MAIN-GIRLS',
    gradeCode: 'G4',
    sector: 'PRIVATE',
    waitlistPosition: 3,
    interviewScheduledAt: null,
    seatDepositStatus: 'PAID',
    schoolNameAr: 'أكاديمية المستقبل النموذجية',
    schoolNameEn: 'Future Model Academy',
  }),
  buildZeroPiiApplicationStatusView({
    referenceNo: 'APP-2026-0103',
    tenantSlug: 'sanaa-public-01',
    status: 'ACCEPTED',
    campusCode: 'MAIN-BOYS',
    gradeCode: 'G10',
    sector: 'PUBLIC',
    publicZoningVerified: true,
    seatDepositStatus: 'NOT_REQUIRED',
    schoolNameAr: 'مدرسة صنعاء الثانوية الحكومية 01',
    schoolNameEn: 'Sanaa Public Secondary School 01',
  }),
];

// ------------------------------------------------------------------
// 2. Multi-Scope Libraries (Tenant / Campus / Grade / Digital) & GL Fines
// ------------------------------------------------------------------
export type LibraryScopeType = 'TENANT' | 'CAMPUS' | 'GRADE' | 'DIGITAL';

export interface LibraryCollection {
  id: string;
  code: string;
  scopeType: LibraryScopeType;
  campusCode: string | null;
  gradeCode: string | null;
  nameAr: string;
  nameEn: string;
  itemCount: number;
}

export interface LibraryCatalogItem {
  id: string;
  collectionId: string;
  scopeType: LibraryScopeType;
  isbn: string;
  ddcCode: string;
  marcTag: string;
  barcode: string;
  titleAr: string;
  titleEn: string;
  authorEn: string;
  gradeCode: string | null;
  availableCopies: number;
  totalCopies: number;
  digitalAssetUrl?: string;
  digitalFormat?: 'PDF' | 'EPUB' | 'AUDIO' | 'VIDEO';
  linkedCurriculumUnit?: string;
  linkedExamCode?: string;
}

export interface LibraryFineItem {
  id: string;
  loanRef: string;
  studentNo: string;
  studentNameAr: string;
  studentNameEn: string;
  bookTitleEn: string;
  bookTitleAr: string;
  daysOverdue: number;
  amountYer: number;
  postedToGl: boolean;
  glJournalRef?: string;
  studentInvoiceRef?: string;
}

export interface BalancedGlJournalEntry {
  journalRef: string;
  memo: string;
  currency: 'YER';
  lines: Array<{
    accountCode: string;
    accountNameEn: string;
    accountNameAr: string;
    debit: number;
    credit: number;
  }>;
  totalDebit: number;
  totalCredit: number;
  balanced: boolean;
}

const DIGITAL_EXT_RE = /\.(pdf|epub|mp3|m4a|wav|mp4|webm)$/i;

export function validateDigitalLibraryAssetUrl(url: string, tenantSlug: string): boolean {
  const cleaned = (url || '').trim();
  const prefix = `/media/${tenantSlug.trim().toLowerCase()}/`;
  if (!cleaned.startsWith(prefix)) return false;
  if (cleaned.includes('..') || cleaned.includes('\\') || cleaned.includes('?') || cleaned.includes('#')) {
    return false;
  }
  return DIGITAL_EXT_RE.test(cleaned);
}

export function buildLibraryFineGlJournal(
  fine: Pick<LibraryFineItem, 'loanRef' | 'studentNo' | 'amountYer'>,
): { ok: true; journal: BalancedGlJournalEntry; studentInvoiceRef: string } | { ok: false; error: string } {
  const amount = Math.round(fine.amountYer);
  if (!Number.isFinite(amount) || amount <= 0) {
    return { ok: false, error: 'Overdue fine amount must be greater than zero.' };
  }
  const cleanLoan = fine.loanRef.replace(/[^A-Z0-9-]/gi, '').toUpperCase();
  const journal: BalancedGlJournalEntry = {
    journalRef: `JV-LIB-${cleanLoan}`,
    memo: `Library overdue fine for ${fine.studentNo} (${fine.loanRef})`,
    currency: 'YER',
    lines: [
      {
        accountCode: '1200',
        accountNameEn: 'Student Accounts Receivable',
        accountNameAr: 'ذمم الطلاب المدينة',
        debit: amount,
        credit: 0,
      },
      {
        accountCode: '4150',
        accountNameEn: 'Library Overdue Fines Revenue',
        accountNameAr: 'إيرادات غرامات تأخير المكتبة',
        debit: 0,
        credit: amount,
      },
    ],
    totalDebit: amount,
    totalCredit: amount,
    balanced: true,
  };
  return {
    ok: true,
    journal,
    studentInvoiceRef: `INV-LIB-${cleanLoan}`,
  };
}

export const INITIAL_LIBRARY_COLLECTIONS: LibraryCollection[] = [
  {
    id: 'col-tenant',
    code: 'LIB-TENANT-MAIN',
    scopeType: 'TENANT',
    campusCode: null,
    gradeCode: null,
    nameAr: 'المكتبة المركزية للمؤسسة',
    nameEn: 'Institution-Wide Central Library',
    itemCount: 4820,
  },
  {
    id: 'col-campus-girls',
    code: 'LIB-CAMPUS-GIRLS',
    scopeType: 'CAMPUS',
    campusCode: 'MAIN-GIRLS',
    gradeCode: null,
    nameAr: 'مكتبة فرع البنات — القراءة والأبحاث',
    nameEn: 'Main Girls Campus Library',
    itemCount: 1640,
  },
  {
    id: 'col-grade-g10',
    code: 'LIB-GRADE-G10',
    scopeType: 'GRADE',
    campusCode: 'MAIN-BOYS',
    gradeCode: 'G10',
    nameAr: 'مكتبة الصف العاشر الثانوي (مراجع STEM)',
    nameEn: 'Grade 10 Secondary STEM Shelf',
    itemCount: 310,
  },
  {
    id: 'col-grade-phd',
    code: 'LIB-GRADE-PG-PHD',
    scopeType: 'GRADE',
    campusCode: null,
    gradeCode: 'PG-PHD',
    nameAr: 'مستودع أطروحات الدراسات العليا والدكتوراه',
    nameEn: 'Postgraduate & PhD Research Collection',
    itemCount: 540,
  },
  {
    id: 'col-digital',
    code: 'LIB-DIGITAL-ELIB',
    scopeType: 'DIGITAL',
    campusCode: null,
    gradeCode: null,
    nameAr: 'المكتبة الرقمية الإلكترونية (PDF / ePub / صوتي / فيديو)',
    nameEn: 'Digital E-Library (PDF / ePub / Audio / Video)',
    itemCount: 1290,
  },
];

export const INITIAL_LIBRARY_ITEMS: LibraryCatalogItem[] = [
  {
    id: 'item-1',
    collectionId: 'col-grade-g10',
    scopeType: 'GRADE',
    isbn: '978-9953-68-410-2',
    ddcCode: '512.007',
    marcTag: 'MARC 082$a 512 / 245$a',
    barcode: 'BC-G10-00412',
    titleAr: 'الجبر الخطي والتفاضل التأسيسي — مرجع الصف العاشر',
    titleEn: 'Foundations of Linear Algebra & Calculus — Grade 10',
    authorEn: 'Dr. H. Al-Salami',
    gradeCode: 'G10',
    availableCopies: 14,
    totalCopies: 18,
    linkedCurriculumUnit: 'CURR-G10-MATH-U2',
    linkedExamCode: 'EXM-2026-G10-MATH',
  },
  {
    id: 'item-2',
    collectionId: 'col-digital',
    scopeType: 'DIGITAL',
    isbn: '978-0-19-839012-1',
    ddcCode: '530.12',
    marcTag: 'MARC 856$u /media/elib',
    barcode: 'ELIB-PHYS-0091',
    titleAr: 'الفيزياء التطبيقية والمختبرات الرقمية (كتاب تفاعلي PDF)',
    titleEn: 'Applied Physics & Digital Lab Manual (Interactive PDF)',
    authorEn: 'Oxford STEM Press',
    gradeCode: 'G10',
    availableCopies: 999,
    totalCopies: 999,
    digitalAssetUrl: '/media/future-academy-ye/library/applied-physics-g10.pdf',
    digitalFormat: 'PDF',
    linkedCurriculumUnit: 'CURR-G10-PHYS-U1',
    linkedExamCode: 'EXM-2026-G10-PHYS',
  },
  {
    id: 'item-3',
    collectionId: 'col-digital',
    scopeType: 'DIGITAL',
    isbn: '978-977-408-921-0',
    ddcCode: '492.75',
    marcTag: 'MARC 856$u /media/audio',
    barcode: 'ELIB-ARB-0144',
    titleAr: 'الأدب العربي والبلاغة الصوتية — تسجيلات صفية (MP3)',
    titleEn: 'Arabic Rhetoric & Literature Audio Companion (MP3)',
    authorEn: 'Dr. A. Al-Zubairi',
    gradeCode: 'G9',
    availableCopies: 999,
    totalCopies: 999,
    digitalAssetUrl: '/media/future-academy-ye/library/arabic-rhetoric-g9.mp3',
    digitalFormat: 'AUDIO',
    linkedCurriculumUnit: 'CURR-G9-ARB-U3',
  },
  {
    id: 'item-4',
    collectionId: 'col-campus-girls',
    scopeType: 'CAMPUS',
    isbn: '978-1-4028-9462-6',
    ddcCode: '570.72',
    marcTag: 'MARC 082$a 570.72',
    barcode: 'BC-GRL-01108',
    titleAr: 'أطلس الأحياء الجزيئية للمرحلة الثانوية',
    titleEn: 'Secondary Molecular Biology Atlas',
    authorEn: 'S. Al-Harazi',
    gradeCode: 'G11',
    availableCopies: 6,
    totalCopies: 8,
    linkedCurriculumUnit: 'CURR-G11-BIO-U1',
  },
  {
    id: 'item-5',
    collectionId: 'col-grade-phd',
    scopeType: 'GRADE',
    isbn: '978-3-031-18290-4',
    ddcCode: '004.678',
    marcTag: 'MARC 502$a Dissertation',
    barcode: 'BC-PHD-00019',
    titleAr: 'منهجية البحث الأكاديمي والحوسبة الموزعة (دكتوراه)',
    titleEn: 'Distributed Systems & Doctoral Research Methodology (PhD)',
    authorEn: 'Prof. M. Al-Kibsi',
    gradeCode: 'PG-PHD',
    availableCopies: 3,
    totalCopies: 4,
    digitalAssetUrl: '/media/future-academy-ye/library/phd-methodology-2026.epub',
    digitalFormat: 'EPUB',
  },
];

export const INITIAL_LIBRARY_FINES: LibraryFineItem[] = [
  {
    id: 'fine-1',
    loanRef: 'LN-2026-0881',
    studentNo: 'STU-2026-0412',
    studentNameAr: 'سلمى عبدالله اليافعي',
    studentNameEn: 'Salma Abdullah Al-Yafei',
    bookTitleAr: 'أطلس الأحياء الجزيئية للمرحلة الثانوية',
    bookTitleEn: 'Secondary Molecular Biology Atlas',
    daysOverdue: 6,
    amountYer: 3000,
    postedToGl: false,
  },
  {
    id: 'fine-2',
    loanRef: 'LN-2026-0854',
    studentNo: 'STU-2026-0101',
    studentNameAr: 'أحمد منصور القحطاني',
    studentNameEn: 'Ahmed Mansour Al-Qahtani',
    bookTitleAr: 'الجبر الخطي والتفاضل التأسيسي',
    bookTitleEn: 'Foundations of Linear Algebra & Calculus',
    daysOverdue: 4,
    amountYer: 2000,
    postedToGl: true,
    glJournalRef: 'JV-LIB-LN-2026-0854',
    studentInvoiceRef: 'INV-LIB-LN-2026-0854',
  },
];

// ------------------------------------------------------------------
// 3. Enabled Modules Feature Gating
// ------------------------------------------------------------------
export type OptionalFeatureModuleKey =
  | 'library_inventory'
  | 'health_counseling'
  | 'canteen_wallet'
  | 'campus_life_hub'
  | 'transport'
  | 'curricula'
  | 'remote_exams'
  | 'online_learning'
  | 'ai_copilot';

export type EnabledModulesMap = Record<OptionalFeatureModuleKey, boolean>;

export const DEFAULT_ENABLED_MODULES: EnabledModulesMap = {
  library_inventory: true,
  health_counseling: true,
  canteen_wallet: true,
  campus_life_hub: true,
  transport: true,
  curricula: true,
  remote_exams: true,
  online_learning: true,
  ai_copilot: true,
};

export function isAdminModuleEnabled(
  moduleKey: AdminDashboardModuleKey,
  enabledFlags: Partial<EnabledModulesMap>,
): boolean {
  if (moduleKey in enabledFlags) {
    return enabledFlags[moduleKey as OptionalFeatureModuleKey] !== false;
  }
  return true;
}

// ------------------------------------------------------------------
// 4. Smart Timetable & 1-Click Clash-Free Teacher Substitutions
// ------------------------------------------------------------------
export interface TeacherCandidate {
  teacherId: string;
  nameAr: string;
  nameEn: string;
  subjectCodes: string[];
  busySlots: string[]; // e.g., 'SUN-P1', 'SUN-P2'
  onApprovedLeave: boolean;
}

export interface SubstitutionAssignment {
  id: string;
  dayCode: string;
  periodNo: number;
  sectionCode: string;
  subjectCode: string;
  absentTeacherNameAr: string;
  absentTeacherNameEn: string;
  leaveRef: string;
  substituteTeacherId: string | null;
  substituteTeacherNameAr: string | null;
  substituteTeacherNameEn: string | null;
  notifiedViaOutbox: boolean;
}

export function findClashFreeSubstitutes(
  teachers: TeacherCandidate[],
  dayCode: string,
  periodNo: number,
  subjectCode: string,
): TeacherCandidate[] {
  const slotKey = `${dayCode.toUpperCase()}-P${periodNo}`;
  return teachers
    .filter((t) => !t.onApprovedLeave && !t.busySlots.includes(slotKey))
    .sort((a, b) => {
      const aMatch = a.subjectCodes.includes(subjectCode) ? 1 : 0;
      const bMatch = b.subjectCodes.includes(subjectCode) ? 1 : 0;
      return bMatch - aMatch;
    });
}

export const INITIAL_TEACHER_CANDIDATES: TeacherCandidate[] = [
  {
    teacherId: 'tch-omar',
    nameAr: 'أ. عمر باوزير',
    nameEn: 'Omar Bawazir',
    subjectCodes: ['MATH-10', 'PHYS-10'],
    busySlots: ['SUN-P1', 'SUN-P3'],
    onApprovedLeave: true,
  },
  {
    teacherId: 'tch-sami',
    nameAr: 'أ. سامي الدبعي',
    nameEn: 'Sami Al-Dubaei',
    subjectCodes: ['MATH-10', 'MATH-9'],
    busySlots: ['SUN-P2'],
    onApprovedLeave: false,
  },
  {
    teacherId: 'tch-huda',
    nameAr: 'أ. هدى الحضرمي',
    nameEn: 'Huda Al-Hadhrami',
    subjectCodes: ['PHYS-10', 'CHEM-10'],
    busySlots: ['SUN-P1'],
    onApprovedLeave: false,
  },
  {
    teacherId: 'tch-khalil',
    nameAr: 'أ. خليل الأهدل',
    nameEn: 'Khalil Al-Ahdal',
    subjectCodes: ['MATH-10', 'CS-10'],
    busySlots: ['SUN-P4'],
    onApprovedLeave: false,
  },
];

export const INITIAL_SUBSTITUTIONS: SubstitutionAssignment[] = [
  {
    id: 'sub-1',
    dayCode: 'SUN',
    periodNo: 1,
    sectionCode: 'G10-A',
    subjectCode: 'MATH-10',
    absentTeacherNameAr: 'أ. عمر باوزير',
    absentTeacherNameEn: 'Omar Bawazir',
    leaveRef: 'HR-LV-2026-019 (Medical Leave — Approved)',
    substituteTeacherId: null,
    substituteTeacherNameAr: null,
    substituteTeacherNameEn: null,
    notifiedViaOutbox: false,
  },
  {
    id: 'sub-2',
    dayCode: 'SUN',
    periodNo: 3,
    sectionCode: 'G10-B',
    subjectCode: 'PHYS-10',
    absentTeacherNameAr: 'أ. عمر باوزير',
    absentTeacherNameEn: 'Omar Bawazir',
    leaveRef: 'HR-LV-2026-019 (Medical Leave — Approved)',
    substituteTeacherId: null,
    substituteTeacherNameAr: null,
    substituteTeacherNameEn: null,
    notifiedViaOutbox: false,
  },
];

// ------------------------------------------------------------------
// 5. Health/Clinic & Strictly ABAC-Isolated Counseling / Safeguarding
// ------------------------------------------------------------------
export interface StudentHealthProfile {
  studentId: string;
  studentNo: string;
  studentNameAr: string;
  studentNameEn: string;
  gradeCode: string;
  campusCode: string;
  bloodType: string;
  allergies: string[];
  immunizations: Array<{ code: string; nameEn: string; nameAr: string; status: 'COMPLETE' | 'DUE' }>;
  emergencyPhone: string;
}

export interface ClinicVisitRecord {
  id: string;
  studentId: string;
  studentNameAr: string;
  studentNameEn: string;
  visitedAt: string;
  complaintAr: string;
  complaintEn: string;
  actionTakenAr: string;
  actionTakenEn: string;
  parentEmergencyAlertSent: boolean;
}

export interface CounselingSafeguardingCase {
  id: string;
  caseNo: string;
  studentId: string;
  studentNameAr: string;
  studentNameEn: string;
  campusCode: string;
  category: 'IEP_ACCOMMODATION' | 'BEHAVIORAL_SUPPORT' | 'SAFEGUARDING';
  confidentialityLevel: 'RESTRICTED_COUNSELOR' | 'HIGH_SAFEGUARDING';
  summaryAr: string;
  summaryEn: string;
  iepExtraExamMinutes: number;
  syncedToRemoteExams: boolean;
  updatedAt: string;
}

const COUNSELING_ALLOWED_ROLES = new Set(['super_admin', 'principal', 'counselor']);

export function canRoleAccessCounselingCase(params: {
  role: string;
  userCampusCode: string;
  caseCampusCode: string;
}): { allowed: boolean; reasonEn: string; reasonAr: string } {
  const normalizedRole = (params.role || '').trim().toLowerCase();
  if (!COUNSELING_ALLOWED_ROLES.has(normalizedRole)) {
    return {
      allowed: false,
      reasonEn: `403 ABAC Denied: Role '${params.role}' cannot access confidential Counseling & Safeguarding records.`,
      reasonAr: `403 مرفوض (ABAC): الدور '${params.role}' غير مخول بالاطلاع على ملفات الإرشاد والحماية السرية.`,
    };
  }
  if (
    normalizedRole !== 'super_admin' &&
    params.userCampusCode !== 'ALL' &&
    params.userCampusCode !== params.caseCampusCode
  ) {
    return {
      allowed: false,
      reasonEn: `403 Campus ABAC Denied: User campus '${params.userCampusCode}' does not match case campus '${params.caseCampusCode}'.`,
      reasonAr: `403 مرفوض (نطاق الفرع): الفرع '${params.userCampusCode}' لا يطابق فرع الحالة '${params.caseCampusCode}'.`,
    };
  }
  return {
    allowed: true,
    reasonEn: 'Authorized via Counseling ABAC & logged to append-only audit_logs.',
    reasonAr: 'مصرح وفق سياسة ABAC ومسجل في سجل التدقيق غير القابل للتعديل.',
  };
}

export const INITIAL_HEALTH_PROFILES: StudentHealthProfile[] = [
  {
    studentId: 'child-salma',
    studentNo: 'STU-2026-0412',
    studentNameAr: 'سلمى عبدالله اليافعي',
    studentNameEn: 'Salma Abdullah Al-Yafei',
    gradeCode: 'G9',
    campusCode: 'MAIN-GIRLS',
    bloodType: 'O+',
    allergies: ['PEANUTS', 'SESAME'],
    immunizations: [
      { code: 'MMR', nameEn: 'MMR Booster', nameAr: 'تطعيم الحصبة والنكاف', status: 'COMPLETE' },
      { code: 'TDAP', nameEn: 'Tdap Adolescent', nameAr: 'تطعيم الكزاز والدفتيريا', status: 'COMPLETE' },
    ],
    emergencyPhone: '+967 773 891 210',
  },
  {
    studentId: 'child-yousef',
    studentNo: 'STU-2026-0419',
    studentNameAr: 'يوسف عبدالله اليافعي',
    studentNameEn: 'Yousef Abdullah Al-Yafei',
    gradeCode: 'G4',
    campusCode: 'MAIN-BOYS',
    bloodType: 'A+',
    allergies: ['LACTOSE'],
    immunizations: [
      { code: 'POLIO', nameEn: 'Polio Booster', nameAr: 'شلل الأطفال', status: 'COMPLETE' },
      { code: 'FLU', nameEn: 'Seasonal Flu', nameAr: 'الإنفلونزا الموسمية', status: 'DUE' },
    ],
    emergencyPhone: '+967 773 891 210',
  },
];

export const INITIAL_CLINIC_VISITS: ClinicVisitRecord[] = [
  {
    id: 'vis-1',
    studentId: 'child-yousef',
    studentNameAr: 'يوسف عبدالله اليافعي',
    studentNameEn: 'Yousef Abdullah Al-Yafei',
    visitedAt: '2026-12-25 10:20 AM',
    complaintAr: 'صداع خفيف أثناء حصة الرياضة',
    complaintEn: 'Mild headache during PE class',
    actionTakenAr: 'قياس الحرارة (36.8°)، راحة 20 دقيقة وشرب سوائل',
    actionTakenEn: 'Temp checked (36.8°C), 20 min rest & hydration',
    parentEmergencyAlertSent: true,
  },
];

export const INITIAL_COUNSELING_CASES: CounselingSafeguardingCase[] = [
  {
    id: 'cns-1',
    caseNo: 'CNS-2026-0041',
    studentId: 'child-salma',
    studentNameAr: 'سلمى عبدالله اليافعي',
    studentNameEn: 'Salma Abdullah Al-Yafei',
    campusCode: 'MAIN-GIRLS',
    category: 'IEP_ACCOMMODATION',
    confidentialityLevel: 'RESTRICTED_COUNSELOR',
    summaryAr: 'تسهيلات اختبار فردية (IEP): منح 20 دقيقة إضافية في الاختبارات عن بُعد وبيئة هادئة.',
    summaryEn: 'IEP Accommodation: +20 minutes extended time in Remote Exams & quiet proctoring.',
    iepExtraExamMinutes: 20,
    syncedToRemoteExams: true,
    updatedAt: '2026-12-24 14:10 UTC',
  },
  {
    id: 'cns-2',
    caseNo: 'CNS-2026-0045',
    studentId: 'child-yousef',
    studentNameAr: 'يوسف عبدالله اليافعي',
    studentNameEn: 'Yousef Abdullah Al-Yafei',
    campusCode: 'MAIN-BOYS',
    category: 'SAFEGUARDING',
    confidentialityLevel: 'HIGH_SAFEGUARDING',
    summaryAr: 'متابعة إرشادية سرية لتعزيز الاندماج الصفي والتواصل مع الأسرة.',
    summaryEn: 'Confidential pastoral follow-up for classroom transition support with guardian.',
    iepExtraExamMinutes: 0,
    syncedToRemoteExams: false,
    updatedAt: '2026-12-25 09:40 UTC',
  },
];

// ------------------------------------------------------------------
// 6. Student Digital Wallet & Canteen POS (GL 2150 + Allergy Auto-Block)
// ------------------------------------------------------------------
export interface StudentWalletAccount {
  walletId: string;
  studentId: string;
  studentNo: string;
  studentNameAr: string;
  studentNameEn: string;
  badgeQrCode: string;
  balanceYer: number;
  dailyCapYer: number;
  spentTodayYer: number;
  allergies: string[];
}

export interface CanteenMenuItem {
  sku: string;
  nameAr: string;
  nameEn: string;
  priceYer: number;
  allergens: string[];
}

export interface CanteenCheckoutResult {
  allowed: boolean;
  blockReason?: 'ALLERGY_BLOCK' | 'DAILY_CAP_EXCEEDED' | 'INSUFFICIENT_BALANCE';
  matchedAllergens?: string[];
  messageEn: string;
  messageAr: string;
  updatedWallet?: StudentWalletAccount;
  glJournal?: BalancedGlJournalEntry;
}

export function buildWalletTopupGlJournal(
  studentNo: string,
  amountYer: number,
): BalancedGlJournalEntry {
  const amt = Math.round(amountYer);
  return {
    journalRef: `JV-WLT-TOP-${studentNo.replace(/[^A-Z0-9]/gi, '').slice(-4)}`,
    memo: `Student prepaid wallet top-up (${studentNo})`,
    currency: 'YER',
    lines: [
      {
        accountCode: '1110',
        accountNameEn: 'Cash & Bank Clearing',
        accountNameAr: 'الصندوق والبنك',
        debit: amt,
        credit: 0,
      },
      {
        accountCode: '2150',
        accountNameEn: 'Student Prepaid Wallet Liability',
        accountNameAr: 'التزامات محافظ الطلاب المسبقة الدفع',
        debit: 0,
        credit: amt,
      },
    ],
    totalDebit: amt,
    totalCredit: amt,
    balanced: true,
  };
}

export function evaluateCanteenPosCheckout(
  wallet: StudentWalletAccount,
  item: CanteenMenuItem,
): CanteenCheckoutResult {
  const studentAllergies = new Set(wallet.allergies.map((a) => a.trim().toUpperCase()));
  const matchedAllergens = item.allergens
    .map((a) => a.trim().toUpperCase())
    .filter((a) => studentAllergies.has(a));

  if (matchedAllergens.length > 0) {
    return {
      allowed: false,
      blockReason: 'ALLERGY_BLOCK',
      matchedAllergens,
      messageEn: `ALLERGY ALERT BLOCKED: '${item.nameEn}' contains ${matchedAllergens.join(', ')} listed on ${wallet.studentNameEn}'s Health profile.`,
      messageAr: `تم الحظر تلقائياً (تنبيه حساسية): الصنف '${item.nameAr}' يحتوي على ${matchedAllergens.join('، ')} المسجل في ملف عيادة الطالب.`,
    };
  }

  if (wallet.spentTodayYer + item.priceYer > wallet.dailyCapYer) {
    return {
      allowed: false,
      blockReason: 'DAILY_CAP_EXCEEDED',
      messageEn: `Daily spend cap exceeded (${wallet.spentTodayYer + item.priceYer} YER > cap ${wallet.dailyCapYer} YER).`,
      messageAr: `تجاوز سقف الإنفاق اليومي (${wallet.spentTodayYer + item.priceYer} ر.ي > الحد ${wallet.dailyCapYer} ر.ي).`,
    };
  }

  if (item.priceYer > wallet.balanceYer) {
    return {
      allowed: false,
      blockReason: 'INSUFFICIENT_BALANCE',
      messageEn: `Insufficient wallet balance (${wallet.balanceYer} YER available, need ${item.priceYer} YER).`,
      messageAr: `رصيد المحفظة غير كافٍ (المتاح ${wallet.balanceYer} ر.ي والمطلوب ${item.priceYer} ر.ي).`,
    };
  }

  const updatedWallet: StudentWalletAccount = {
    ...wallet,
    balanceYer: wallet.balanceYer - item.priceYer,
    spentTodayYer: wallet.spentTodayYer + item.priceYer,
  };

  const glJournal: BalancedGlJournalEntry = {
    journalRef: `JV-POS-${item.sku}-${wallet.studentNo.slice(-4)}`,
    memo: `Canteen POS checkout ${item.sku} via ${wallet.badgeQrCode}`,
    currency: 'YER',
    lines: [
      {
        accountCode: '2150',
        accountNameEn: 'Student Prepaid Wallet Liability',
        accountNameAr: 'التزامات محافظ الطلاب المسبقة الدفع',
        debit: item.priceYer,
        credit: 0,
      },
      {
        accountCode: '4160',
        accountNameEn: 'Campus Canteen POS Revenue',
        accountNameAr: 'إيرادات المقصف المدرسي',
        debit: 0,
        credit: item.priceYer,
      },
    ],
    totalDebit: item.priceYer,
    totalCredit: item.priceYer,
    balanced: true,
  };

  return {
    allowed: true,
    messageEn: `Approved via badge ${wallet.badgeQrCode}: ${item.priceYer} YER posted to GL (DR 2150 / CR 4160).`,
    messageAr: `تمت العملية ببطاقة ${wallet.badgeQrCode}: ترحيل ${item.priceYer} ر.ي محاسبياً (مدين 2150 / دائن 4160).`,
    updatedWallet,
    glJournal,
  };
}

export const INITIAL_STUDENT_WALLETS: StudentWalletAccount[] = [
  {
    walletId: 'wlt-salma',
    studentId: 'child-salma',
    studentNo: 'STU-2026-0412',
    studentNameAr: 'سلمى عبدالله اليافعي',
    studentNameEn: 'Salma Abdullah Al-Yafei',
    badgeQrCode: 'RFID-FA-0412',
    balanceYer: 18500,
    dailyCapYer: 2500,
    spentTodayYer: 700,
    allergies: ['PEANUTS', 'SESAME'],
  },
  {
    walletId: 'wlt-yousef',
    studentId: 'child-yousef',
    studentNo: 'STU-2026-0419',
    studentNameAr: 'يوسف عبدالله اليافعي',
    studentNameEn: 'Yousef Abdullah Al-Yafei',
    badgeQrCode: 'RFID-FA-0419',
    balanceYer: 12000,
    dailyCapYer: 1500,
    spentTodayYer: 500,
    allergies: ['LACTOSE'],
  },
];

export const CANTEEN_MENU_ITEMS: CanteenMenuItem[] = [
  {
    sku: 'CNT-01',
    nameAr: 'ساندويتش دجاج مشوي وخضار',
    nameEn: 'Grilled Chicken & Greens Wrap',
    priceYer: 850,
    allergens: [],
  },
  {
    sku: 'CNT-02',
    nameAr: 'بسكويت زبدة الفول السوداني والسمسم',
    nameEn: 'Peanut Butter & Sesame Energy Bar',
    priceYer: 600,
    allergens: ['PEANUTS', 'SESAME'],
  },
  {
    sku: 'CNT-03',
    nameAr: 'حليب طازج بالفراولة (ألبان)',
    nameEn: 'Fresh Strawberry Milkshake (Dairy)',
    priceYer: 550,
    allergens: ['LACTOSE'],
  },
  {
    sku: 'CNT-04',
    nameAr: 'عصير برتقال طبيعي + تفاح',
    nameEn: 'Fresh Orange Juice & Apple Pack',
    priceYer: 500,
    allergens: [],
  },
  {
    sku: 'CNT-05',
    nameAr: 'وجبة غداء كاملة (أرز ولحم وسلطة)',
    nameEn: 'Full Hot Lunch Tray (Rice & Beef)',
    priceYer: 2100,
    allergens: [],
  },
];

// ------------------------------------------------------------------
// 7. Hostel, Events/PTC (Jitsi meet.<BASE_DOMAIN>), Alumni QR & QA Packs
// ------------------------------------------------------------------
export function buildPtcJitsiUrl(baseDomain: string, tenantSlug: string, conferenceCode: string): string {
  const cleanDomain = (baseDomain || 'eduerp.cloud').trim().toLowerCase().replace(/^https?:\/\//, '').replace(/\/.*$/, '');
  const slug = `${tenantSlug}-${conferenceCode}`.toLowerCase().replace(/[^a-z0-9-]/g, '-');
  return `https://meet.${cleanDomain}/ptc-${slug}`;
}

export interface HostelRoomAllocation {
  id: string;
  buildingAr: string;
  buildingEn: string;
  roomNo: string;
  genderScope: 'MALE' | 'FEMALE';
  studentNameAr: string;
  studentNameEn: string;
  bedNo: string;
  status: 'OCCUPIED' | 'RESERVED';
}

export interface CampusPtcEvent {
  id: string;
  code: string;
  titleAr: string;
  titleEn: string;
  scheduledAt: string;
  mode: 'IN_PERSON' | 'JITSI_HYBRID';
  jitsiRoomUrl: string;
  bookedParents: number;
  capacity: number;
}

export interface AlumniTranscriptRequest {
  id: string;
  requestNo: string;
  alumniNameAr: string;
  alumniNameEn: string;
  graduationYear: string;
  programEn: string;
  status: 'PENDING_REVIEW' | 'ISSUED_WITH_QR';
  verificationToken: string;
}

export interface QaEvidencePack {
  id: string;
  packCode: string;
  standardBody: string;
  titleAr: string;
  titleEn: string;
  evidenceCount: number;
  readinessPct: number;
  status: 'IN_PROGRESS' | 'SEALED_READY';
}

export const INITIAL_HOSTEL_ALLOCATIONS: HostelRoomAllocation[] = [
  {
    id: 'hst-1',
    buildingAr: 'سكن الطلاب الداخلي — الجناح الشرقي',
    buildingEn: 'Boys Boarding Wing — East Hall',
    roomNo: 'B-204',
    genderScope: 'MALE',
    studentNameAr: 'أحمد منصور القحطاني',
    studentNameEn: 'Ahmed Mansour Al-Qahtani',
    bedNo: 'Bed 1',
    status: 'OCCUPIED',
  },
  {
    id: 'hst-2',
    buildingAr: 'سكن الطالبات الداخلي — الجناح الغربي',
    buildingEn: 'Girls Boarding Wing — West Hall',
    roomNo: 'G-108',
    genderScope: 'FEMALE',
    studentNameAr: 'مريم ناصر الشرفي',
    studentNameEn: 'Mariam Nasser Al-Sharafi',
    bedNo: 'Bed 2',
    status: 'RESERVED',
  },
];

export const INITIAL_CAMPUS_PTC_EVENTS: CampusPtcEvent[] = [
  {
    id: 'ptc-1',
    code: 'PTC-2026-T1-G9',
    titleAr: 'لقاء أولياء الأمور والمعلمين — الصف التاسع والعاشر',
    titleEn: 'Term 1 Parent-Teacher Conference — Grades 9 & 10',
    scheduledAt: '2026-12-30 04:00 PM',
    mode: 'JITSI_HYBRID',
    jitsiRoomUrl: buildPtcJitsiUrl('eduerp.cloud', 'future-academy-ye', 'PTC-2026-T1-G9'),
    bookedParents: 28,
    capacity: 40,
  },
  {
    id: 'ptc-2',
    code: 'STEM-EXPO-2027',
    titleAr: 'معرض الابتكار العلمي والروبوتيك السنوي',
    titleEn: 'Annual STEM & Robotics Innovation Expo',
    scheduledAt: '2027-01-12 09:00 AM',
    mode: 'IN_PERSON',
    jitsiRoomUrl: buildPtcJitsiUrl('eduerp.cloud', 'future-academy-ye', 'STEM-EXPO-2027'),
    bookedParents: 112,
    capacity: 150,
  },
];

export const INITIAL_ALUMNI_REQUESTS: AlumniTranscriptRequest[] = [
  {
    id: 'alm-1',
    requestNo: 'ALM-2026-0091',
    alumniNameAr: 'م. زيد عبدالكريم الأغبري',
    alumniNameEn: 'Eng. Zaid Abdulkarim Al-Aghbari',
    graduationYear: '2024',
    programEn: 'Grade 12 Scientific Track (Honors)',
    status: 'ISSUED_WITH_QR',
    verificationToken: 'VRF-DOC-202612-RC101-7D4C9A4F',
  },
  {
    id: 'alm-2',
    requestNo: 'ALM-2026-0092',
    alumniNameAr: 'د. ريم صالح البعداني',
    alumniNameEn: 'Dr. Reem Saleh Al-Baadani',
    graduationYear: '2025',
    programEn: 'BSc Computer Science (COL-Y4)',
    status: 'PENDING_REVIEW',
    verificationToken: 'VRF-ALM-2026-0092-8E2B9A4F',
  },
];

export const INITIAL_QA_EVIDENCE_PACKS: QaEvidencePack[] = [
  {
    id: 'qa-1',
    packCode: 'QA-MOE-2026-01',
    standardBody: 'Ministry of Education Quality Assurance',
    titleAr: 'ملف شواهد الاعتماد الوطني ومعايير الحوكمة 2026–2027',
    titleEn: 'National Accreditation & Governance Evidence Pack 2026–2027',
    evidenceCount: 18,
    readinessPct: 94,
    status: 'SEALED_READY',
  },
  {
    id: 'qa-2',
    packCode: 'QA-STEM-ISO21001',
    standardBody: 'ISO 21001 Educational Organizations',
    titleAr: 'شواهد جودة المختبرات والمناهج والاختبارات عن بُعد',
    titleEn: 'ISO 21001 Curricula, Labs & Proctored Exams Evidence Pack',
    evidenceCount: 11,
    readinessPct: 78,
    status: 'IN_PROGRESS',
  },
];
