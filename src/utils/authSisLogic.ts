export interface RoleDefinition {
  code: string;
  nameEn: string;
  nameAr: string;
  permissions: string[];
  defaultAllCampuses: boolean;
}

export interface CampusOption {
  id: string;
  code: string;
  nameEn: string;
  nameAr: string;
}

export interface ProgramOption {
  id: string;
  campusId: string;
  nameEn: string;
  nameAr: string;
}

export interface PublicAdmissionInput {
  campusId: string;
  programGradeId: string;
  studentNameEn: string;
  studentNameAr: string;
  dateOfBirth: string;
  gender: 'MALE' | 'FEMALE';
  guardianNameEn: string;
  guardianNameAr: string;
  guardianPhone: string;
  guardianRelationship: 'FATHER' | 'MOTHER' | 'GUARDIAN' | 'SPONSOR';
  publicZoningCode: string;
}

export interface AdmissionApplicationRecord {
  id: string;
  applicationNo: string;
  campusId: string;
  campusCode: string;
  campusNameEn: string;
  academicYearCode: string;
  programGradeId: string;
  programNameEn: string;
  studentNameEn: string;
  studentNameAr: string;
  dateOfBirth: string;
  gender: 'MALE' | 'FEMALE';
  guardianNameEn: string;
  guardianNameAr: string;
  guardianPhone: string;
  guardianRelationship: 'FATHER' | 'MOTHER' | 'GUARDIAN' | 'SPONSOR';
  publicZoningCode: string | null;
  status: 'INQUIRY' | 'APPLIED' | 'DOC_REVIEW' | 'EXAM' | 'ACCEPTED' | 'REJECTED' | 'ENROLLED';
  submittedAt: string;
}

export interface GuardianRecord {
  id: string;
  fullNameEn: string;
  fullNameAr: string;
  phonePrimary: string;
}

export interface StudentRecord {
  id: string;
  admissionNo: string;
  qrBadgeToken: string;
  fullNameEn: string;
  fullNameAr: string;
  dateOfBirth: string;
  gender: 'MALE' | 'FEMALE';
  status: 'ACTIVE' | 'TRANSFERRED' | 'GRADUATED' | 'WITHDRAWN';
  campusId: string;
  campusCode: string;
  campusNameEn: string;
  academicYearCode: string;
  programNameEn: string;
  sectionNameEn: string;
  rollNumber: string;
  guardianId: string;
  guardianNameEn: string;
  guardianPhone: string;
  guardianRelationship: string;
  unpaidBalance: number;
  unreturnedBooks: number;
}

export interface TransferRecord {
  id: string;
  certificateNo: string;
  studentId: string;
  admissionNo: string;
  studentNameEn: string;
  transferType: 'INTERNAL_CAMPUS' | 'EXTERNAL_TC';
  fromCampusNameEn: string;
  toCampusNameEn: string | null;
  destinationSchoolName: string | null;
  financialClearance: boolean;
  libraryClearance: boolean;
  reason: string;
  effectiveDate: string;
}

export const SEEDED_ROLES: RoleDefinition[] = [
  {
    code: 'SUPER_ADMIN',
    nameEn: 'Institution Super Admin',
    nameAr: 'مدير النظام العام للمؤسسة',
    permissions: ['*'],
    defaultAllCampuses: true,
  },
  {
    code: 'PRINCIPAL',
    nameEn: 'Campus Principal / Dean',
    nameAr: 'مدير المدرسة / عميد الكلية',
    permissions: ['sis.*', 'academics.*', 'attendance.*', 'behavior.*', 'hr.attendance.read', 'reports.*'],
    defaultAllCampuses: false,
  },
  {
    code: 'REGISTRAR',
    nameEn: 'Admissions & Registrar',
    nameAr: 'مسؤول القبول والتسجيل',
    permissions: ['sis.admissions.*', 'sis.students.*', 'sis.enrollments.*', 'sis.transfers.*'],
    defaultAllCampuses: false,
  },
  {
    code: 'ACCOUNTANT',
    nameEn: 'Accountant / Bursar',
    nameAr: 'المحاسب / أمين الصندوق',
    permissions: ['finance.invoices.*', 'finance.receipts.*', 'finance.gl.*', 'finance.scholarships.*', 'hr.payroll.read'],
    defaultAllCampuses: false,
  },
  {
    code: 'MINISTRY_AUDITOR',
    nameEn: 'Ministry / District Auditor',
    nameAr: 'مراقب الوزارة / المنطقة التعليمية',
    permissions: ['reports.compliance.read', 'sis.students.read', 'attendance.summary.read', 'finance.grants.read'],
    defaultAllCampuses: true,
  },
  {
    code: 'TEACHER',
    nameEn: 'Teacher / Lecturer',
    nameAr: 'معلم / عضو هيئة تدريس',
    permissions: ['academics.timetable.read', 'academics.lessons.*', 'academics.marks.write', 'lms.*', 'attendance.mark', 'behavior.log.create'],
    defaultAllCampuses: false,
  },
  {
    code: 'PARENT',
    nameEn: 'Parent / Guardian',
    nameAr: 'ولي الأمر',
    permissions: ['portal.children.read', 'portal.invoices.read', 'portal.receipts.upload', 'portal.messages.*'],
    defaultAllCampuses: false,
  },
];

export const SAMPLE_PERMISSIONS: string[] = [
  'sis.admissions.read',
  'sis.admissions.review',
  'sis.admissions.approve',
  'sis.students.read',
  'sis.transfers.create',
  'academics.marks.write',
  'finance.gl.post',
  'hr.payroll.run',
  'reports.compliance.read',
];

export function evaluatePermission(
  grantedPermissions: string[],
  requiredPermission: string,
): { allowed: boolean; matchedRule: string | null } {
  const required = requiredPermission.trim();
  if (!required) {
    return { allowed: false, matchedRule: null };
  }

  for (const rawGrant of grantedPermissions) {
    const grant = rawGrant.trim();
    if (!grant) continue;
    if (grant === '*' || grant === required) {
      return { allowed: true, matchedRule: grant };
    }
    if (grant.endsWith('.*')) {
      const prefix = grant.slice(0, -2);
      if (required === prefix || required.startsWith(`${prefix}.`)) {
        return { allowed: true, matchedRule: grant };
      }
    }
  }

  return { allowed: false, matchedRule: null };
}

export function canAccessCampus(
  campusIds: string[],
  hasAllCampusAccess: boolean,
  targetCampusId: string,
): boolean {
  if (hasAllCampusAccess) return true;
  return campusIds.includes(targetCampusId);
}

export function buildJwtPayloadPreview(params: {
  tenantId: string;
  userId: string;
  campusIds: string[];
  roles: string[];
  locale: 'ar' | 'en';
  tokenType: 'access' | 'refresh';
  nowEpochSec?: number;
}) {
  const iat = params.nowEpochSec ?? Math.floor(Date.now() / 1000);
  const ttl = params.tokenType === 'access' ? 30 * 60 : 14 * 24 * 60 * 60;
  return {
    claims: {
      sub: params.userId,
      user_id: params.userId,
      tenant_id: params.tenantId,
      tid: params.tenantId,
      campus_ids: params.campusIds,
      cid: params.campusIds.length === 1 ? params.campusIds[0] : null,
      roles: params.roles,
      locale: params.locale,
      token_type: params.tokenType,
      jti: `jti-${params.tokenType}-${params.userId.slice(0, 8)}`,
      iat,
      exp: iat + ttl,
    },
    pgAuditSql: `SELECT set_config('app.current_user_id', '${params.userId}', true);`,
  };
}

export function validatePublicAdmissionForm(
  input: PublicAdmissionInput,
): Record<string, string> {
  const errors: Record<string, string> = {};

  if (!input.campusId) errors.campusId = 'Select a target campus.';
  if (!input.programGradeId) errors.programGradeId = 'Select a grade or program.';
  if (input.studentNameEn.trim().length < 2) {
    errors.studentNameEn = 'Student English name is required.';
  }
  if (input.studentNameAr.trim().length < 2) {
    errors.studentNameAr = 'Student Arabic name is required.';
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(input.dateOfBirth.trim())) {
    errors.dateOfBirth = 'Enter a valid date of birth (YYYY-MM-DD).';
  }
  if (input.guardianNameEn.trim().length < 2) {
    errors.guardianNameEn = 'Guardian English name is required.';
  }
  if (input.guardianNameAr.trim().length < 2) {
    errors.guardianNameAr = 'Guardian Arabic name is required.';
  }
  if (input.guardianPhone.trim().length < 6) {
    errors.guardianPhone = 'Valid guardian phone number is required.';
  }

  return errors;
}

export function generateAdmissionNumber(
  academicYearCode: string,
  campusCode: string,
  existingAdmissionNos: string[],
): string {
  const yearPrefix = academicYearCode.split('-')[0].slice(0, 4) || '2026';
  const cleanCampus = campusCode.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 6) || 'MAIN';
  const prefix = `ADM-${yearPrefix}-${cleanCampus}-`;
  const matchingCount = existingAdmissionNos.filter((n) => n.startsWith(prefix)).length;
  let seq = matchingCount + 1;
  while (existingAdmissionNos.includes(`${prefix}${String(seq).padStart(4, '0')}`)) {
    seq += 1;
  }
  return `${prefix}${String(seq).padStart(4, '0')}`;
}

export function approveApplicationWorkflow(params: {
  application: AdmissionApplicationRecord;
  existingStudents: StudentRecord[];
  existingGuardians: GuardianRecord[];
  sectionNameEn?: string;
}): {
  updatedApplication: AdmissionApplicationRecord;
  newStudent: StudentRecord;
  guardian: GuardianRecord;
  guardianReused: boolean;
} {
  const { application, existingStudents, existingGuardians } = params;
  if (application.status === 'ENROLLED' || application.status === 'REJECTED') {
    throw new Error(`Cannot approve application in ${application.status} status.`);
  }

  const admissionNo = generateAdmissionNumber(
    application.academicYearCode,
    application.campusCode,
    existingStudents.map((s) => s.admissionNo),
  );

  const existingGuardian = existingGuardians.find(
    (g) => g.phonePrimary.trim() === application.guardianPhone.trim(),
  );
  const guardian: GuardianRecord = existingGuardian ?? {
    id: `grd-${existingGuardians.length + 1}`,
    fullNameEn: application.guardianNameEn,
    fullNameAr: application.guardianNameAr,
    phonePrimary: application.guardianPhone,
  };

  const sectionCount = existingStudents.filter(
    (s) => s.campusId === application.campusId && s.programNameEn === application.programNameEn,
  ).length;

  const newStudent: StudentRecord = {
    id: `stu-${existingStudents.length + 1}`,
    admissionNo,
    qrBadgeToken: `STU-${admissionNo.replace(/[^A-Z0-9]/g, '')}`,
    fullNameEn: application.studentNameEn,
    fullNameAr: application.studentNameAr,
    dateOfBirth: application.dateOfBirth,
    gender: application.gender,
    status: 'ACTIVE',
    campusId: application.campusId,
    campusCode: application.campusCode,
    campusNameEn: application.campusNameEn,
    academicYearCode: application.academicYearCode,
    programNameEn: application.programNameEn,
    sectionNameEn: params.sectionNameEn || 'Section A',
    rollNumber: String(sectionCount + 1).padStart(2, '0'),
    guardianId: guardian.id,
    guardianNameEn: guardian.fullNameEn,
    guardianPhone: guardian.phonePrimary,
    guardianRelationship: application.guardianRelationship,
    unpaidBalance: 0,
    unreturnedBooks: 0,
  };

  return {
    updatedApplication: { ...application, status: 'ENROLLED' },
    newStudent,
    guardian,
    guardianReused: Boolean(existingGuardian),
  };
}

export function evaluateTransferRequest(params: {
  student: StudentRecord;
  transferType: 'INTERNAL_CAMPUS' | 'EXTERNAL_TC';
  destinationSchoolName?: string;
  toCampus?: CampusOption | null;
  reason?: string;
  overrideClearances?: boolean;
  existingTransfersCount: number;
  effectiveDate?: string;
}): { ok: true; transfer: TransferRecord; updatedStudent: StudentRecord } | { ok: false; error: string } {
  const { student, transferType } = params;
  const financialClearance = student.unpaidBalance <= 0;
  const libraryClearance = student.unreturnedBooks === 0;
  const effDate = params.effectiveDate || '2026-12-24';

  if (transferType === 'EXTERNAL_TC') {
    const dest = (params.destinationSchoolName || '').trim();
    if (dest.length < 2) {
      return { ok: false, error: 'Destination school name is required for External TC.' };
    }
    if ((!financialClearance || !libraryClearance) && !params.overrideClearances) {
      return {
        ok: false,
        error: `Clearance blocked: unpaid balance $${student.unpaidBalance.toFixed(2)}, unreturned books ${student.unreturnedBooks}.`,
      };
    }
    const certNo = `TC-${effDate.slice(0, 4)}-${String(params.existingTransfersCount + 1).padStart(4, '0')}`;
    return {
      ok: true,
      transfer: {
        id: `trf-${params.existingTransfersCount + 1}`,
        certificateNo: certNo,
        studentId: student.id,
        admissionNo: student.admissionNo,
        studentNameEn: student.fullNameEn,
        transferType: 'EXTERNAL_TC',
        fromCampusNameEn: student.campusNameEn,
        toCampusNameEn: null,
        destinationSchoolName: dest,
        financialClearance,
        libraryClearance,
        reason: (params.reason || '').trim() || 'Family relocation',
        effectiveDate: effDate,
      },
      updatedStudent: { ...student, status: 'TRANSFERRED' },
    };
  }

  if (!params.toCampus || params.toCampus.id === student.campusId) {
    return { ok: false, error: 'Select a different destination campus for internal transfer.' };
  }

  const certNo = `TC-${effDate.slice(0, 4)}-${String(params.existingTransfersCount + 1).padStart(4, '0')}`;
  return {
    ok: true,
    transfer: {
      id: `trf-${params.existingTransfersCount + 1}`,
      certificateNo: certNo,
      studentId: student.id,
      admissionNo: student.admissionNo,
      studentNameEn: student.fullNameEn,
      transferType: 'INTERNAL_CAMPUS',
      fromCampusNameEn: student.campusNameEn,
      toCampusNameEn: params.toCampus.nameEn,
      destinationSchoolName: null,
      financialClearance,
      libraryClearance,
      reason: (params.reason || '').trim() || 'Campus transfer approved',
      effectiveDate: effDate,
    },
    updatedStudent: {
      ...student,
      campusId: params.toCampus.id,
      campusCode: params.toCampus.code,
      campusNameEn: params.toCampus.nameEn,
    },
  };
}
