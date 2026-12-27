export type DossierEntityKind = 'students' | 'staff';

export type DocumentVerificationStatus = 'PENDING' | 'VERIFIED' | 'REJECTED';

export type DocumentExpiryFlag = 'NONE' | 'VALID' | 'EXPIRING_SOON' | 'EXPIRED';

export type StudentDocumentType =
  | 'BIRTH_CERTIFICATE'
  | 'NATIONAL_ID_PASSPORT'
  | 'PREVIOUS_TRANSCRIPT'
  | 'IMMUNIZATION_MEDICAL'
  | 'TRANSFER_CERTIFICATE'
  | 'CUSTODY_GUARDIAN_PROOF';

export type StaffDocumentType =
  | 'NATIONAL_ID_PASSPORT'
  | 'ACADEMIC_DEGREE'
  | 'TEACHING_LICENSE'
  | 'EMPLOYMENT_CONTRACT'
  | 'BACKGROUND_MEDICAL_CLEARANCE';

export type StaffContractType = 'FULL_TIME' | 'PART_TIME' | 'ADJUNCT' | 'CIVIL_SERVICE';

export interface OfficialDossierDocument {
  id: string;
  documentType: StudentDocumentType | StaffDocumentType | 'OTHER';
  titleAr: string;
  titleEn: string;
  fileUrl: string;
  fileMimeType: string;
  fileSizeKb: number;
  verificationStatus: DocumentVerificationStatus;
  rejectionReason?: string;
  issuedAt?: string;
  expiresAt?: string;
  verifiedBy?: string;
  verifiedAt?: string;
}

export interface EmergencyContactInfo {
  nameAr: string;
  nameEn: string;
  relationAr: string;
  relationEn: string;
  phone: string;
}

export interface Student360Profile {
  id: string;
  admissionNo: string;
  qrBadgeToken: string;
  campusId: string;
  campusAr: string;
  campusEn: string;
  nameAr: string;
  nameEn: string;
  gradeAr: string;
  gradeEn: string;
  dateOfBirth: string;
  gender: 'MALE' | 'FEMALE';
  nationalityAr: string;
  nationalityEn: string;
  bloodGroup: string;
  addressAr: string;
  addressEn: string;
  photoUrl: string;
  photoMediaPath: string;
  status: 'ACTIVE' | 'TRANSFERRED' | 'GRADUATED';
  emergencyContact: EmergencyContactInfo;
  guardians: Array<{
    id: string;
    nameAr: string;
    nameEn: string;
    relationAr: string;
    relationEn: string;
    phone: string;
    whatsapp: string;
    isSponsor: boolean;
  }>;
  siblings: Array<{
    id: string;
    admissionNo: string;
    nameAr: string;
    nameEn: string;
    gradeAr: string;
    gradeEn: string;
  }>;
  enrollmentHistory: Array<{
    academicYear: string;
    gradeAr: string;
    gradeEn: string;
    section: string;
    campusAr: string;
    campusEn: string;
    status: 'ENROLLED' | 'PROMOTED';
  }>;
  attendanceSummary: {
    ratePct: number;
    presentDays: number;
    lateDays: number;
    absentDays: number;
    behaviorNotesAr: string;
    behaviorNotesEn: string;
    meritPoints: number;
  };
  academicSummary: {
    gpa: number;
    termPercent: number;
    lmsCompletionPct: number;
    subjects: Array<{ code: string; nameAr: string; nameEn: string; score: number; lmsPct: number }>;
  };
  financeSummary: {
    totalAnnualYer: number;
    paidYer: number;
    balanceDueYer: number;
    scholarshipPct: number;
    lastReceiptNo: string;
  };
  medicalSummary: {
    allergiesAr: string[];
    allergiesEn: string[];
    chronicConditionsAr: string;
    chronicConditionsEn: string;
    lastClinicVisit: string;
    immunizationUpToDate: boolean;
  };
  documents: OfficialDossierDocument[];
}

export interface Staff360Profile {
  id: string;
  userId: string;
  employeeCode: string;
  campusId: string;
  campusAr: string;
  campusEn: string;
  nameAr: string;
  nameEn: string;
  email: string;
  phone: string;
  designationAr: string;
  designationEn: string;
  departmentAr: string;
  departmentEn: string;
  photoUrl: string;
  photoMediaPath: string;
  contractType: StaffContractType;
  civilServiceGrade: string | null;
  hireDate: string;
  maxWeeklyPeriods: number;
  assignedWeeklyPeriods: number;
  basicSalaryYer: number;
  allowancesYer: number;
  qualifications: Array<{ degreeAr: string; degreeEn: string; institution: string; year: number }>;
  specializationsAr: string[];
  specializationsEn: string[];
  emergencyContact: EmergencyContactInfo;
  teachingAssignments: Array<{
    subjectAr: string;
    subjectEn: string;
    gradeSectionAr: string;
    gradeSectionEn: string;
    weeklyPeriods: number;
    studentsCount: number;
  }>;
  attendanceAndLeaves: {
    attendanceRatePct: number;
    lateCheckIns: number;
    annualLeaveBalanceDays: number;
    sickLeaveUsedDays: number;
    recentLeaves: Array<{
      id: string;
      typeAr: string;
      typeEn: string;
      dateRange: string;
      status: 'APPROVED' | 'PENDING' | 'REJECTED';
    }>;
  };
  documents: OfficialDossierDocument[];
}

export const STUDENT_REQUIRED_DOC_SPECS: Array<{
  type: StudentDocumentType;
  labelAr: string;
  labelEn: string;
}> = [
  { type: 'BIRTH_CERTIFICATE', labelAr: 'شهادة الميلاد الرسمية', labelEn: 'Official Birth Certificate' },
  { type: 'NATIONAL_ID_PASSPORT', labelAr: 'الهوية الوطنية / جواز السفر', labelEn: 'National ID / Passport' },
  { type: 'PREVIOUS_TRANSCRIPT', labelAr: 'الشهادة المدرسية السابقة', labelEn: 'Previous Academic Transcript' },
  { type: 'IMMUNIZATION_MEDICAL', labelAr: 'سجل التطعيم واللياقة الطبية', labelEn: 'Immunization & Medical Record' },
  { type: 'TRANSFER_CERTIFICATE', labelAr: 'شهادة الانتقال المعتمدة', labelEn: 'Transfer Certificate (TC)' },
  { type: 'CUSTODY_GUARDIAN_PROOF', labelAr: 'إثبات الولاية / هوية ولي الأمر', labelEn: 'Custody & Guardian Proof' },
];

export const STAFF_REQUIRED_DOC_SPECS: Array<{
  type: StaffDocumentType;
  labelAr: string;
  labelEn: string;
}> = [
  { type: 'NATIONAL_ID_PASSPORT', labelAr: 'الهوية الوطنية / جواز السفر', labelEn: 'National ID / Passport' },
  { type: 'ACADEMIC_DEGREE', labelAr: 'المؤهلات والدرجات العلمية', labelEn: 'Academic Degrees & Certificates' },
  { type: 'TEACHING_LICENSE', labelAr: 'رخصة مزاولة مهنة التعليم', labelEn: 'Teaching License' },
  { type: 'EMPLOYMENT_CONTRACT', labelAr: 'عقد العمل الموقّع', labelEn: 'Signed Employment Contract' },
  { type: 'BACKGROUND_MEDICAL_CLEARANCE', labelAr: 'شهادة الخلو من السوابق واللياقة الطبية', labelEn: 'Background & Medical Clearance' },
];

export const MAX_PHOTO_BYTES = 2 * 1024 * 1024;
export const ALLOWED_PHOTO_MIMES = new Set(['image/png', 'image/jpeg', 'image/jpg', 'image/webp']);

export interface DossierCompletenessSummary {
  entityKind: DossierEntityKind;
  hasPhoto: boolean;
  requiredDocuments: number;
  uploadedRequired: number;
  verifiedRequired: number;
  pendingCount: number;
  rejectedCount: number;
  expiringSoonCount: number;
  expiredCount: number;
  missingTypes: string[];
  completenessPct: number;
  isComplete: boolean;
}

const VALID_VERIFICATION_TRANSITIONS: Record<DocumentVerificationStatus, DocumentVerificationStatus[]> = {
  PENDING: ['VERIFIED', 'REJECTED'],
  REJECTED: ['PENDING', 'VERIFIED'],
  VERIFIED: ['REJECTED'],
};

/** Validates strict tenant + entity `/media/{tenant_slug}/{students|staff}/{id}/...` confinement. */
export function validateEntityMediaPath(
  url: string,
  params: {
    tenantSlug: string;
    entityKind: DossierEntityKind;
    entityId: string;
    subfolder?: 'files';
  },
): { ok: true; path: string } | { ok: false; error: string } {
  const slug = params.tenantSlug.trim().toLowerCase();
  if (!slug || slug === 'platform' || !/^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$/.test(slug)) {
    return { ok: false, error: 'Invalid tenant slug for media path confinement.' };
  }
  const eid = params.entityId.trim();
  if (!eid || eid.includes('..') || eid.includes('/') || eid.includes('\\')) {
    return { ok: false, error: 'Invalid entity identifier.' };
  }
  const cleaned = url.trim();
  const expectedPrefix = params.subfolder
    ? `/media/${slug}/${params.entityKind}/${eid}/files/`
    : `/media/${slug}/${params.entityKind}/${eid}/`;

  if (!cleaned.startsWith(expectedPrefix)) {
    return { ok: false, error: `Media path must remain strictly inside ${expectedPrefix}` };
  }
  const rel = cleaned.slice(expectedPrefix.length);
  if (!rel || rel.includes('/') || rel.includes('\\') || rel.includes('..') || rel.startsWith('.')) {
    return { ok: false, error: 'Path traversal or nested path detected in filename.' };
  }
  return { ok: true, path: cleaned };
}

/** Validates personal photo MIME type (PNG/JPG/WebP) and 2 MB cap. */
export function validatePersonalPhotoUpload(file: {
  type: string;
  size: number;
}): { ok: true } | { ok: false; errorAr: string; errorEn: string } {
  const mime = (file.type || '').trim().toLowerCase();
  if (!ALLOWED_PHOTO_MIMES.has(mime)) {
    return {
      ok: false,
      errorAr: 'يُسمح فقط بصور PNG أو JPG أو WebP للصورة الشخصية.',
      errorEn: 'Only PNG, JPG, or WebP images are permitted for personal photos.',
    };
  }
  if (file.size <= 0 || file.size > MAX_PHOTO_BYTES) {
    return {
      ok: false,
      errorAr: 'يجب ألا يتجاوز حجم الصورة الشخصية 2 ميجابايت.',
      errorEn: 'Personal photo size must not exceed 2 MB.',
    };
  }
  return { ok: true };
}

/** Evaluates document expiration flag (`NONE`, `VALID`, `EXPIRING_SOON`, `EXPIRED`). */
export function evaluateDocumentExpiryFlag(
  expiresAt?: string,
  referenceDateIso = '2026-12-26',
  warnDays = 30,
): DocumentExpiryFlag {
  if (!expiresAt || !expiresAt.trim()) return 'NONE';
  const expMs = Date.parse(`${expiresAt.slice(0, 10)}T00:00:00Z`);
  const refMs = Date.parse(`${referenceDateIso.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(expMs) || Number.isNaN(refMs)) return 'NONE';
  const deltaDays = Math.floor((expMs - refMs) / (1000 * 60 * 60 * 24));
  if (deltaDays < 0) return 'EXPIRED';
  if (deltaDays <= warnDays) return 'EXPIRING_SOON';
  return 'VALID';
}

/** Enforces legal verification transitions (`PENDING` -> `VERIFIED`/`REJECTED`, mandatory reason on `REJECTED`). */
export function transitionDocumentVerification(
  doc: OfficialDossierDocument,
  nextStatus: DocumentVerificationStatus,
  verifierName: string,
  rejectionReason?: string,
): { ok: true; updated: OfficialDossierDocument } | { ok: false; error: string } {
  const allowed = VALID_VERIFICATION_TRANSITIONS[doc.verificationStatus] ?? [];
  if (!allowed.includes(nextStatus)) {
    return {
      ok: false,
      error: `Illegal verification transition from ${doc.verificationStatus} to ${nextStatus}.`,
    };
  }
  if (nextStatus === 'REJECTED' && !(rejectionReason ?? '').trim()) {
    return {
      ok: false,
      error: 'A rejection reason is required when marking a document REJECTED.',
    };
  }
  return {
    ok: true,
    updated: {
      ...doc,
      verificationStatus: nextStatus,
      rejectionReason: nextStatus === 'REJECTED' ? (rejectionReason ?? '').trim() : undefined,
      verifiedBy: verifierName,
      verifiedAt: '2026-12-26',
    },
  };
}

/** Computes dossier completeness percentage, verified counts, missing required docs, and expiry alerts. */
export function calculateDossierCompleteness(
  entityKind: DossierEntityKind,
  documents: OfficialDossierDocument[],
  options?: { hasPhoto?: boolean; referenceDateIso?: string },
): DossierCompletenessSummary {
  const hasPhoto = Boolean(options?.hasPhoto);
  const refDate = options?.referenceDateIso ?? '2026-12-26';
  const requiredTypes =
    entityKind === 'students'
      ? STUDENT_REQUIRED_DOC_SPECS.map((s) => s.type)
      : STAFF_REQUIRED_DOC_SPECS.map((s) => s.type);

  let uploadedRequired = 0;
  let verifiedRequired = 0;
  const missingTypes: string[] = [];

  for (const reqType of requiredTypes) {
    const matches = documents.filter((d) => d.documentType === reqType);
    if (matches.length === 0) {
      missingTypes.push(reqType);
      continue;
    }
    uploadedRequired += 1;
    if (matches.some((m) => m.verificationStatus === 'VERIFIED')) {
      verifiedRequired += 1;
    }
  }

  let expiringSoonCount = 0;
  let expiredCount = 0;
  for (const doc of documents) {
    const flag = evaluateDocumentExpiryFlag(doc.expiresAt, refDate);
    if (flag === 'EXPIRING_SOON') expiringSoonCount += 1;
    if (flag === 'EXPIRED') expiredCount += 1;
  }

  const totalSlots = requiredTypes.length + 1;
  const completedSlots = verifiedRequired + (hasPhoto ? 1 : 0);
  const completenessPct = Math.round((completedSlots / totalSlots) * 100);

  return {
    entityKind,
    hasPhoto,
    requiredDocuments: requiredTypes.length,
    uploadedRequired,
    verifiedRequired,
    pendingCount: documents.filter((d) => d.verificationStatus === 'PENDING').length,
    rejectedCount: documents.filter((d) => d.verificationStatus === 'REJECTED').length,
    expiringSoonCount,
    expiredCount,
    missingTypes,
    completenessPct,
    isComplete: hasPhoto && verifiedRequired === requiredTypes.length && expiredCount === 0,
  };
}

/** Pure RBAC + Campus ABAC access check returning 403 error details when denied. */
export function checkDossierRbacCampusAccess(params: {
  actorPermissions: string[];
  actorCampusIds: string[];
  hasAllCampusAccess: boolean;
  targetCampusId: string;
  requiredPermission: string;
  isSelfOwner?: boolean;
  allowSelfRead?: boolean;
}): { allowed: true; statusCode: 200 } | { allowed: false; statusCode: 403; reason: string } {
  if (params.allowSelfRead && params.isSelfOwner) {
    return { allowed: true, statusCode: 200 };
  }
  const domainWildcard = `${params.requiredPermission.split('.')[0]}.*`;
  const hasPermission =
    params.actorPermissions.includes('*') ||
    params.actorPermissions.includes(params.requiredPermission) ||
    params.actorPermissions.includes(domainWildcard);

  if (!hasPermission) {
    return {
      allowed: false,
      statusCode: 403,
      reason: `Missing required permission: ${params.requiredPermission}`,
    };
  }
  if (!params.hasAllCampusAccess && !params.actorCampusIds.includes(params.targetCampusId)) {
    return {
      allowed: false,
      statusCode: 403,
      reason: `Campus ABAC denial: actor cannot access campus ${params.targetCampusId}`,
    };
  }
  return { allowed: true, statusCode: 200 };
}

export function buildSeedStudent360Profiles(
  tenantSlug: string,
  studentPortraitAssetUrl: string,
): Student360Profile[] {
  const slug = tenantSlug || 'future-academy-ye';
  return [
    {
      id: 'st-1',
      admissionNo: 'ADM-2026-0041',
      qrBadgeToken: 'STU-QR-2026-0041-A8F1',
      campusId: 'campus-girls',
      campusAr: 'مبنى البنات',
      campusEn: 'Girls Wing',
      nameAr: 'سلمى عبدالله اليافعي',
      nameEn: 'Salma Abdullah Al-Yafei',
      gradeAr: 'الصف السادس - ب (بنات)',
      gradeEn: 'Grade 6 - B (Girls)',
      dateOfBirth: '2014-04-18',
      gender: 'FEMALE',
      nationalityAr: 'يمنية',
      nationalityEn: 'Yemeni',
      bloodGroup: 'O+',
      addressAr: 'صنعاء، حي حدة، شارع 14، منزل 22',
      addressEn: 'Sanaa, Hadda District, Street 14, House 22',
      photoUrl: studentPortraitAssetUrl,
      photoMediaPath: `/media/${slug}/students/st-1/photo.a8f19c02.jpg`,
      status: 'ACTIVE',
      emergencyContact: {
        nameAr: 'عبدالله سعيد اليافعي',
        nameEn: 'Abdullah Saeed Al-Yafei',
        relationAr: 'الأب',
        relationEn: 'Father',
        phone: '+967 777 412 890',
      },
      guardians: [
        {
          id: 'g-1',
          nameAr: 'عبدالله سعيد اليافعي',
          nameEn: 'Abdullah Saeed Al-Yafei',
          relationAr: 'الأب',
          relationEn: 'Father',
          phone: '+967 777 412 890',
          whatsapp: '+967 777 412 890',
          isSponsor: true,
        },
        {
          id: 'g-2',
          nameAr: 'أمل منصور اليافعي',
          nameEn: 'Amal Mansoor Al-Yafei',
          relationAr: 'الأم',
          relationEn: 'Mother',
          phone: '+967 771 305 119',
          whatsapp: '+967 771 305 119',
          isSponsor: false,
        },
      ],
      siblings: [
        {
          id: 'st-2',
          admissionNo: 'ADM-2026-0089',
          nameAr: 'يوسف عبدالله اليافعي',
          nameEn: 'Yousef Abdullah Al-Yafei',
          gradeAr: 'الصف الرابع - أ (بنين)',
          gradeEn: 'Grade 4 - A (Boys)',
        },
      ],
      enrollmentHistory: [
        {
          academicYear: '2026-2027',
          gradeAr: 'الصف السادس الابتدائي',
          gradeEn: 'Grade 6 Primary',
          section: '6-B (Girls)',
          campusAr: 'مبنى البنات',
          campusEn: 'Girls Wing',
          status: 'ENROLLED',
        },
        {
          academicYear: '2025-2026',
          gradeAr: 'الصف الخامس الابتدائي',
          gradeEn: 'Grade 5 Primary',
          section: '5-B (Girls)',
          campusAr: 'مبنى البنات',
          campusEn: 'Girls Wing',
          status: 'PROMOTED',
        },
      ],
      attendanceSummary: {
        ratePct: 98.2,
        presentDays: 108,
        lateDays: 2,
        absentDays: 0,
        behaviorNotesAr: 'طالبة متميزة ومبادِرة في نادي العلوم والروبوتيك — دون أي مخالفات سلوكية.',
        behaviorNotesEn: 'Exemplary conduct and STEM club lead — zero behavioral incidents.',
        meritPoints: 95,
      },
      academicSummary: {
        gpa: 3.92,
        termPercent: 95.8,
        lmsCompletionPct: 94,
        subjects: [
          { code: 'MATH', nameAr: 'الرياضيات المتقدمة', nameEn: 'Mathematics', score: 96, lmsPct: 96 },
          { code: 'SCI', nameAr: 'العلوم والمختبر', nameEn: 'Integrated Science', score: 95, lmsPct: 92 },
          { code: 'ARB', nameAr: 'اللغة العربية', nameEn: 'Arabic Language', score: 98, lmsPct: 100 },
          { code: 'ENG', nameAr: 'اللغة الإنجليزية', nameEn: 'English Language', score: 93, lmsPct: 88 },
          { code: 'ICT', nameAr: 'الحاسوب والروبوتيك', nameEn: 'Computing & Robotics', score: 97, lmsPct: 95 },
        ],
      },
      financeSummary: {
        totalAnnualYer: 480000,
        paidYer: 335000,
        balanceDueYer: 145000,
        scholarshipPct: 10,
        lastReceiptNo: 'RCP-2026-0419',
      },
      medicalSummary: {
        allergiesAr: ['حساسية خفيفة من الفول السوداني'],
        allergiesEn: ['Mild peanut sensitivity'],
        chronicConditionsAr: 'لا توجد حالات مزمنة',
        chronicConditionsEn: 'No chronic conditions recorded',
        lastClinicVisit: '2026-10-14',
        immunizationUpToDate: true,
      },
      documents: [
        {
          id: 'sdoc-1',
          documentType: 'BIRTH_CERTIFICATE',
          titleAr: 'شهادة الميلاد الرسمية',
          titleEn: 'Official Birth Certificate',
          fileUrl: `/media/${slug}/students/st-1/files/birth-certificate-4a91bc01.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 412,
          verificationStatus: 'VERIFIED',
          issuedAt: '2014-05-02',
          verifiedBy: 'Registrar Office',
          verifiedAt: '2026-08-20',
        },
        {
          id: 'sdoc-2',
          documentType: 'NATIONAL_ID_PASSPORT',
          titleAr: 'جواز السفر / البطاقة العائلية',
          titleEn: 'Passport / Family ID',
          fileUrl: `/media/${slug}/students/st-1/files/national-id-passport-8c23de10.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 620,
          verificationStatus: 'VERIFIED',
          issuedAt: '2022-01-12',
          expiresAt: '2027-01-11',
          verifiedBy: 'Registrar Office',
          verifiedAt: '2026-08-20',
        },
        {
          id: 'sdoc-3',
          documentType: 'PREVIOUS_TRANSCRIPT',
          titleAr: 'شهادة الصف الخامس المصدّقة',
          titleEn: 'Certified Grade 5 Transcript',
          fileUrl: `/media/${slug}/students/st-1/files/previous-transcript-9d12ab44.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 530,
          verificationStatus: 'VERIFIED',
          issuedAt: '2026-06-15',
          verifiedBy: 'Academic Registrar',
          verifiedAt: '2026-08-22',
        },
        {
          id: 'sdoc-4',
          documentType: 'IMMUNIZATION_MEDICAL',
          titleAr: 'سجل التطعيم والفحص الطبي السنوي',
          titleEn: 'Immunization & Annual Medical Record',
          fileUrl: `/media/${slug}/students/st-1/files/immunization-medical-2e77f10a.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 295,
          verificationStatus: 'PENDING',
          issuedAt: '2026-09-01',
          expiresAt: '2027-09-01',
        },
        {
          id: 'sdoc-5',
          documentType: 'CUSTODY_GUARDIAN_PROOF',
          titleAr: 'إثبات هوية ولي الأمر والولاية',
          titleEn: 'Guardian ID & Custody Proof',
          fileUrl: `/media/${slug}/students/st-1/files/custody-guardian-proof-5b44e012.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 380,
          verificationStatus: 'VERIFIED',
          issuedAt: '2023-03-10',
          expiresAt: '2029-03-10',
          verifiedBy: 'Registrar Office',
          verifiedAt: '2026-08-20',
        },
      ],
    },
    {
      id: 'st-2',
      admissionNo: 'ADM-2026-0089',
      qrBadgeToken: 'STU-QR-2026-0089-B2C4',
      campusId: 'campus-boys',
      campusAr: 'مبنى البنين',
      campusEn: 'Boys Wing',
      nameAr: 'يوسف عبدالله اليافعي',
      nameEn: 'Yousef Abdullah Al-Yafei',
      gradeAr: 'الصف الرابع - أ (بنين)',
      gradeEn: 'Grade 4 - A (Boys)',
      dateOfBirth: '2016-09-11',
      gender: 'MALE',
      nationalityAr: 'يمني',
      nationalityEn: 'Yemeni',
      bloodGroup: 'A+',
      addressAr: 'صنعاء، حي حدة، شارع 14، منزل 22',
      addressEn: 'Sanaa, Hadda District, Street 14, House 22',
      photoUrl: '',
      photoMediaPath: '',
      status: 'ACTIVE',
      emergencyContact: {
        nameAr: 'عبدالله سعيد اليافعي',
        nameEn: 'Abdullah Saeed Al-Yafei',
        relationAr: 'الأب',
        relationEn: 'Father',
        phone: '+967 777 412 890',
      },
      guardians: [
        {
          id: 'g-1',
          nameAr: 'عبدالله سعيد اليافعي',
          nameEn: 'Abdullah Saeed Al-Yafei',
          relationAr: 'الأب',
          relationEn: 'Father',
          phone: '+967 777 412 890',
          whatsapp: '+967 777 412 890',
          isSponsor: true,
        },
      ],
      siblings: [
        {
          id: 'st-1',
          admissionNo: 'ADM-2026-0041',
          nameAr: 'سلمى عبدالله اليافعي',
          nameEn: 'Salma Abdullah Al-Yafei',
          gradeAr: 'الصف السادس - ب (بنات)',
          gradeEn: 'Grade 6 - B (Girls)',
        },
      ],
      enrollmentHistory: [
        {
          academicYear: '2026-2027',
          gradeAr: 'الصف الرابع الابتدائي',
          gradeEn: 'Grade 4 Primary',
          section: '4-A (Boys)',
          campusAr: 'مبنى البنين',
          campusEn: 'Boys Wing',
          status: 'ENROLLED',
        },
      ],
      attendanceSummary: {
        ratePct: 96.0,
        presentDays: 105,
        lateDays: 3,
        absentDays: 2,
        behaviorNotesAr: 'منتظم ومتعاون في الأنشطة الرياضية والقرآنية.',
        behaviorNotesEn: 'Well-disciplined and active in athletics and reading circles.',
        meritPoints: 82,
      },
      academicSummary: {
        gpa: 3.62,
        termPercent: 91.0,
        lmsCompletionPct: 87,
        subjects: [
          { code: 'MATH', nameAr: 'الرياضيات', nameEn: 'Mathematics', score: 91, lmsPct: 90 },
          { code: 'SCI', nameAr: 'العلوم', nameEn: 'Science', score: 90, lmsPct: 84 },
          { code: 'ARB', nameAr: 'اللغة العربية', nameEn: 'Arabic Language', score: 94, lmsPct: 92 },
          { code: 'ENG', nameAr: 'اللغة الإنجليزية', nameEn: 'English Language', score: 88, lmsPct: 82 },
        ],
      },
      financeSummary: {
        totalAnnualYer: 420000,
        paidYer: 300000,
        balanceDueYer: 120000,
        scholarshipPct: 10,
        lastReceiptNo: 'RCP-2026-0422',
      },
      medicalSummary: {
        allergiesAr: [],
        allergiesEn: [],
        chronicConditionsAr: 'لا توجد حالات مزمنة',
        chronicConditionsEn: 'No chronic conditions recorded',
        lastClinicVisit: '2026-09-28',
        immunizationUpToDate: true,
      },
      documents: [
        {
          id: 'sdoc-201',
          documentType: 'BIRTH_CERTIFICATE',
          titleAr: 'شهادة الميلاد الرسمية',
          titleEn: 'Official Birth Certificate',
          fileUrl: `/media/${slug}/students/st-2/files/birth-certificate-7f20aa11.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 388,
          verificationStatus: 'VERIFIED',
          issuedAt: '2016-10-01',
          verifiedBy: 'Registrar Office',
          verifiedAt: '2026-08-21',
        },
        {
          id: 'sdoc-202',
          documentType: 'TRANSFER_CERTIFICATE',
          titleAr: 'شهادة الانتقال من المدرسة السابقة',
          titleEn: 'Previous School Transfer Certificate',
          fileUrl: `/media/${slug}/students/st-2/files/transfer-certificate-1c90bb02.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 445,
          verificationStatus: 'PENDING',
          issuedAt: '2026-08-12',
        },
      ],
    },
  ];
}

export function buildSeedStaff360Profiles(
  tenantSlug: string,
  teacherPortraitAssetUrl: string,
): Staff360Profile[] {
  const slug = tenantSlug || 'future-academy-ye';
  return [
    {
      id: 'emp-1',
      userId: 'usr-teacher-omar',
      employeeCode: 'EMP-2021-014',
      campusId: 'campus-boys',
      campusAr: 'مبنى البنين والمختبرات',
      campusEn: 'Boys Wing & STEM Labs',
      nameAr: 'أ. عمر باوزير',
      nameEn: 'Mr. Omar Bawazir',
      email: 'o.bawazir@future-academy.edu.ye',
      phone: '+967 773 880 412',
      designationAr: 'معلم أول رياضيات وروبوتيك',
      designationEn: 'Senior Mathematics & Robotics Teacher',
      departmentAr: 'قسم العلوم والرياضيات (STEM)',
      departmentEn: 'STEM & Mathematics Department',
      photoUrl: teacherPortraitAssetUrl,
      photoMediaPath: `/media/${slug}/staff/emp-1/photo.c4d90a12.jpg`,
      contractType: 'FULL_TIME',
      civilServiceGrade: 'Grade 4 — Step 3',
      hireDate: '2021-08-15',
      maxWeeklyPeriods: 24,
      assignedWeeklyPeriods: 18,
      basicSalaryYer: 285000,
      allowancesYer: 65000,
      qualifications: [
        {
          degreeAr: 'ماجستير مناهج وطرق تدريس الرياضيات',
          degreeEn: 'M.Ed. Mathematics Curriculum & Instruction',
          institution: 'Sanaa University',
          year: 2019,
        },
        {
          degreeAr: 'بكالوريوس علوم رياضية وحاسوب',
          degreeEn: 'B.Sc. Mathematics & Computing',
          institution: 'Aden University',
          year: 2015,
        },
      ],
      specializationsAr: ['الرياضيات المتقدمة', 'الروبوتيك التعليمي', 'أولمبياد الرياضيات'],
      specializationsEn: ['Advanced Mathematics', 'Educational Robotics', 'Math Olympiad Coaching'],
      emergencyContact: {
        nameAr: 'سالم باوزير',
        nameEn: 'Salem Bawazir',
        relationAr: 'الأخ',
        relationEn: 'Brother',
        phone: '+967 770 118 224',
      },
      teachingAssignments: [
        {
          subjectAr: 'الرياضيات المتقدمة',
          subjectEn: 'Advanced Mathematics',
          gradeSectionAr: 'الصف السادس - ب (بنات)',
          gradeSectionEn: 'Grade 6 - B (Girls)',
          weeklyPeriods: 6,
          studentsCount: 28,
        },
        {
          subjectAr: 'الرياضيات',
          subjectEn: 'Mathematics',
          gradeSectionAr: 'الصف التاسع - أ (بنين)',
          gradeSectionEn: 'Grade 9 - A (Boys)',
          weeklyPeriods: 6,
          studentsCount: 31,
        },
        {
          subjectAr: 'الروبوتيك والحاسوب',
          subjectEn: 'Robotics & ICT',
          gradeSectionAr: 'الصف العاشر - أ/ب',
          gradeSectionEn: 'Grade 10 - A/B',
          weeklyPeriods: 6,
          studentsCount: 44,
        },
      ],
      attendanceAndLeaves: {
        attendanceRatePct: 99.1,
        lateCheckIns: 1,
        annualLeaveBalanceDays: 18,
        sickLeaveUsedDays: 2,
        recentLeaves: [
          {
            id: 'lv-1',
            typeAr: 'إجازة مرضية',
            typeEn: 'Sick Leave',
            dateRange: '2026-11-04 → 2026-11-05',
            status: 'APPROVED',
          },
          {
            id: 'lv-2',
            typeAr: 'إجازة طارئة',
            typeEn: 'Emergency Leave',
            dateRange: '2027-01-03 → 2027-01-04',
            status: 'PENDING',
          },
        ],
      },
      documents: [
        {
          id: 'empdoc-1',
          documentType: 'NATIONAL_ID_PASSPORT',
          titleAr: 'البطاقة الشخصية / جواز السفر',
          titleEn: 'National ID / Passport',
          fileUrl: `/media/${slug}/staff/emp-1/files/national-id-passport-2a80f911.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 510,
          verificationStatus: 'VERIFIED',
          issuedAt: '2022-04-01',
          expiresAt: '2028-04-01',
          verifiedBy: 'HR Director',
          verifiedAt: '2026-08-10',
        },
        {
          id: 'empdoc-2',
          documentType: 'ACADEMIC_DEGREE',
          titleAr: 'شهادة الماجستير والبكالوريوس المصدّقة',
          titleEn: 'Certified M.Ed. & B.Sc. Degrees',
          fileUrl: `/media/${slug}/staff/emp-1/files/academic-degree-9b14de03.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 840,
          verificationStatus: 'VERIFIED',
          issuedAt: '2019-07-20',
          verifiedBy: 'HR Director',
          verifiedAt: '2026-08-10',
        },
        {
          id: 'empdoc-3',
          documentType: 'TEACHING_LICENSE',
          titleAr: 'رخصة مزاولة مهنة التعليم الوزارية',
          titleEn: 'Ministry Teaching License',
          fileUrl: `/media/${slug}/staff/emp-1/files/teaching-license-6c33fa20.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 365,
          verificationStatus: 'VERIFIED',
          issuedAt: '2024-01-10',
          expiresAt: '2027-01-10',
          verifiedBy: 'HR Director',
          verifiedAt: '2026-08-11',
        },
        {
          id: 'empdoc-4',
          documentType: 'EMPLOYMENT_CONTRACT',
          titleAr: 'عقد العمل السنوي الموقّع (2026–2027)',
          titleEn: 'Signed Annual Employment Contract (2026–2027)',
          fileUrl: `/media/${slug}/staff/emp-1/files/employment-contract-4d98ca19.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 472,
          verificationStatus: 'VERIFIED',
          issuedAt: '2026-08-01',
          expiresAt: '2027-07-31',
          verifiedBy: 'HR Director',
          verifiedAt: '2026-08-12',
        },
        {
          id: 'empdoc-5',
          documentType: 'BACKGROUND_MEDICAL_CLEARANCE',
          titleAr: 'شهادة الفحص الطبي والخلو من السوابق',
          titleEn: 'Background & Medical Clearance Certificate',
          fileUrl: `/media/${slug}/staff/emp-1/files/background-medical-clearance-3e19ab72.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 310,
          verificationStatus: 'PENDING',
          issuedAt: '2025-12-10',
          expiresAt: '2026-12-20',
        },
      ],
    },
    {
      id: 'emp-2',
      userId: 'usr-teacher-huda',
      employeeCode: 'EMP-2023-039',
      campusId: 'campus-girls',
      campusAr: 'مبنى البنات',
      campusEn: 'Girls Wing',
      nameAr: 'أ. هدى الشريف',
      nameEn: 'Ms. Huda Al-Sharif',
      email: 'h.alsharif@future-academy.edu.ye',
      phone: '+967 771 540 993',
      designationAr: 'معلمة علوم تطبيقية ومختبرات',
      designationEn: 'Applied Science & Laboratory Specialist',
      departmentAr: 'قسم العلوم والرياضيات (STEM)',
      departmentEn: 'STEM & Mathematics Department',
      photoUrl: '',
      photoMediaPath: '',
      contractType: 'PART_TIME',
      civilServiceGrade: null,
      hireDate: '2023-09-01',
      maxWeeklyPeriods: 16,
      assignedWeeklyPeriods: 14,
      basicSalaryYer: 195000,
      allowancesYer: 35000,
      qualifications: [
        {
          degreeAr: 'بكالوريوس كيمياء حيوية ومختبرات',
          degreeEn: 'B.Sc. Biochemistry & Lab Sciences',
          institution: 'Sanaa University',
          year: 2018,
        },
      ],
      specializationsAr: ['العلوم التطبيقية', 'سلامة المختبرات المدرسية'],
      specializationsEn: ['Applied Science', 'School Laboratory Safety'],
      emergencyContact: {
        nameAr: 'فهد الشريف',
        nameEn: 'Fahd Al-Sharif',
        relationAr: 'الأب',
        relationEn: 'Father',
        phone: '+967 777 910 331',
      },
      teachingAssignments: [
        {
          subjectAr: 'العلوم التطبيقية',
          subjectEn: 'Applied Science',
          gradeSectionAr: 'الصف السادس - ب (بنات)',
          gradeSectionEn: 'Grade 6 - B (Girls)',
          weeklyPeriods: 8,
          studentsCount: 28,
        },
        {
          subjectAr: 'الكيمياء العملية',
          subjectEn: 'Practical Chemistry',
          gradeSectionAr: 'الصف العاشر - ب (بنات)',
          gradeSectionEn: 'Grade 10 - B (Girls)',
          weeklyPeriods: 6,
          studentsCount: 24,
        },
      ],
      attendanceAndLeaves: {
        attendanceRatePct: 97.5,
        lateCheckIns: 2,
        annualLeaveBalanceDays: 12,
        sickLeaveUsedDays: 1,
        recentLeaves: [],
      },
      documents: [
        {
          id: 'empdoc-201',
          documentType: 'NATIONAL_ID_PASSPORT',
          titleAr: 'الهوية الوطنية',
          titleEn: 'National ID Card',
          fileUrl: `/media/${slug}/staff/emp-2/files/national-id-passport-7c11bc80.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 420,
          verificationStatus: 'VERIFIED',
          issuedAt: '2023-01-15',
          expiresAt: '2029-01-15',
          verifiedBy: 'HR Director',
          verifiedAt: '2026-08-18',
        },
        {
          id: 'empdoc-202',
          documentType: 'ACADEMIC_DEGREE',
          titleAr: 'شهادة البكالوريوس',
          titleEn: 'B.Sc. Degree Certificate',
          fileUrl: `/media/${slug}/staff/emp-2/files/academic-degree-8e20aa14.pdf`,
          fileMimeType: 'application/pdf',
          fileSizeKb: 615,
          verificationStatus: 'VERIFIED',
          issuedAt: '2018-06-30',
          verifiedBy: 'HR Director',
          verifiedAt: '2026-08-18',
        },
      ],
    },
  ];
}
