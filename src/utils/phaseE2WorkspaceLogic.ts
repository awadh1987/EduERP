/**
 * Phase E2 Pure Workspace Logic:
 *  - External PostgreSQL Host Wizard validation (TLS require/verify-full, PEM CA, PgBouncer statement_cache_size=0)
 *  - Custom Domain CNAME & TLS verification evaluator
 *  - Document Lifecycle State Machine (DRAFT -> REVIEW -> APPROVED -> SIGNED -> ISSUED -> ARCHIVED) + QR Verification
 *  - Multi-Entity Bulk Import/Export (XLSX, CSV, JSON, PDF) with Dry-Run Validation, Formula Neutralization & Atomic Rollback
 *  - Persistent Topbar Command Palette (Ctrl+K) search & campus/year/edge-sync helpers
 */

export type ExternalSslMode = 'require' | 'verify-full';

export interface ExternalDbFormInput {
  dbHost: string;
  dbPort: number;
  dbName: string;
  dbUser: string;
  dbPassword: string;
  dbSslMode: string;
  caCertPem?: string;
  poolSize: number;
  maxOverflow: number;
  statementCacheSize: number;
}

export interface ExternalDbValidationResult {
  valid: boolean;
  errors: string[];
  pgbouncerCompatible: boolean;
  hasCustomCaCert: boolean;
}

const BLOCKED_HOSTS = new Set([
  'localhost',
  'localhost.localdomain',
  '127.0.0.1',
  '::1',
  '0.0.0.0',
  '169.254.169.254',
  'metadata.google.internal',
]);

const DB_IDENT_RE = /^[A-Za-z_][A-Za-z0-9_-]{1,99}$/;
const FQDN_RE = /^(?=.{3,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$/;
const PEM_CERT_RE = /-----BEGIN CERTIFICATE-----[\sA-Za-z0-9+/=]{32,}-----END CERTIFICATE-----/;
const FORMULA_PREFIXES = ['=', '+', '-', '@', '\t', '\r'];

export function validateExternalDbForm(input: ExternalDbFormInput): ExternalDbValidationResult {
  const errors: string[] = [];
  const host = (input.dbHost || '').trim().toLowerCase();

  if (!host || /[\s/@?#\\]/.test(host)) {
    errors.push('Database host must be a valid hostname without URI characters.');
  } else if (
    BLOCKED_HOSTS.has(host) ||
    host.endsWith('.internal') ||
    host.endsWith('.local') ||
    host.startsWith('127.') ||
    host.startsWith('169.254.')
  ) {
    errors.push(`Blocked internal, loopback, or metadata host '${host}'.`);
  }

  if (!Number.isInteger(input.dbPort) || input.dbPort < 1 || input.dbPort > 65535) {
    errors.push('Database port must be an integer between 1 and 65535.');
  }

  if (!DB_IDENT_RE.test((input.dbName || '').trim())) {
    errors.push('Database name must be 2–100 alphanumeric/underscore characters.');
  }

  if (!DB_IDENT_RE.test((input.dbUser || '').trim())) {
    errors.push('Database user must be 2–100 alphanumeric/underscore characters.');
  }

  if ((input.dbPassword || '').trim().length < 6) {
    errors.push('Database password must be at least 6 characters.');
  }

  const sslMode = (input.dbSslMode || '').trim().toLowerCase();
  if (sslMode !== 'require' && sslMode !== 'verify-full') {
    errors.push("External PostgreSQL TLS mode must be 'require' or 'verify-full'.");
  }

  const caTrimmed = (input.caCertPem || '').trim();
  let hasCustomCaCert = false;
  if (caTrimmed) {
    if (caTrimmed.toUpperCase().includes('PRIVATE KEY')) {
      errors.push('CA certificate must not contain a private key.');
    } else if (!PEM_CERT_RE.test(caTrimmed)) {
      errors.push('Invalid PEM CA certificate format.');
    } else {
      hasCustomCaCert = true;
    }
  }

  const pgbouncerCompatible = input.statementCacheSize === 0;
  if (!pgbouncerCompatible) {
    errors.push('PgBouncer transaction pooling requires statement_cache_size=0.');
  }

  if (!Number.isInteger(input.poolSize) || input.poolSize < 2 || input.poolSize > 50) {
    errors.push('Pool size must be between 2 and 50.');
  }
  if (!Number.isInteger(input.maxOverflow) || input.maxOverflow < 0 || input.maxOverflow > 50) {
    errors.push('Max overflow must be between 0 and 50.');
  }

  return {
    valid: errors.length === 0,
    errors,
    pgbouncerCompatible,
    hasCustomCaCert,
  };
}

// ------------------------------------------------------------------
// Custom Domain CNAME & TLS Status Evaluator
// ------------------------------------------------------------------
export type DomainTlsStatus = 'ISSUED' | 'PENDING' | 'FAILED' | 'NOT_CONFIGURED';

export interface CustomDomainCheckResult {
  validHostname: boolean;
  domain: string;
  expectedCname: string;
  observedCname: string | null;
  cnameVerified: boolean;
  tlsStatus: DomainTlsStatus;
  readyForTraffic: boolean;
  error?: string;
}

export function evaluateCustomDomainStatus(
  rawDomain: string,
  expectedCnameTarget: string,
  observedCname: string | null,
  tlsValid: boolean,
): CustomDomainCheckResult {
  const domain = (rawDomain || '').trim().toLowerCase().replace(/\.$/, '');
  const expectedCname = (expectedCnameTarget || '').trim().toLowerCase().replace(/\.$/, '');
  const observed = (observedCname || '').trim().toLowerCase().replace(/\.$/, '') || null;

  if (!domain || domain.includes('://') || domain.includes('/') || domain.includes(':')) {
    return {
      validHostname: false,
      domain,
      expectedCname,
      observedCname: observed,
      cnameVerified: false,
      tlsStatus: 'FAILED',
      readyForTraffic: false,
      error: 'Enter a bare domain name without https:// or paths.',
    };
  }
  if (BLOCKED_HOSTS.has(domain) || domain.endsWith('.local') || domain.endsWith('.internal') || !FQDN_RE.test(domain)) {
    return {
      validHostname: false,
      domain,
      expectedCname,
      observedCname: observed,
      cnameVerified: false,
      tlsStatus: 'FAILED',
      readyForTraffic: false,
      error: 'Invalid or internal custom domain hostname.',
    };
  }

  const cnameVerified = Boolean(observed && observed === expectedCname);
  const tlsStatus: DomainTlsStatus =
    cnameVerified && tlsValid ? 'ISSUED' : cnameVerified ? 'PENDING' : observed ? 'FAILED' : 'PENDING';

  return {
    validHostname: true,
    domain,
    expectedCname,
    observedCname: observed,
    cnameVerified,
    tlsStatus,
    readyForTraffic: cnameVerified && tlsStatus === 'ISSUED',
  };
}

// ------------------------------------------------------------------
// Document Lifecycle State Machine & Public QR Verification
// ------------------------------------------------------------------
export type DocumentLifecycleStatus =
  | 'DRAFT'
  | 'REVIEW'
  | 'APPROVED'
  | 'SIGNED'
  | 'ISSUED'
  | 'ARCHIVED';

export type DocumentType =
  | 'REPORT_CARD'
  | 'TRANSCRIPT'
  | 'ENROLLMENT_CERTIFICATE'
  | 'FEE_RECEIPT'
  | 'STAFF_CONTRACT'
  | 'MINISTRY_RETURN'
  | 'EXAM_ADMISSION_PERMIT'
  | 'ALUMNI_TRANSCRIPT'
  | 'QA_EVIDENCE_PACK';

export interface ManagedDocumentRecord {
  id: string;
  documentNo: string;
  docType: DocumentType;
  titleAr: string;
  titleEn: string;
  subjectLabelAr: string;
  subjectLabelEn: string;
  status: DocumentLifecycleStatus;
  stampOverlayUrl?: string;
  signatureOverlayUrl?: string;
  verificationToken: string;
  pdfSha256Prefix: string;
  issuedAt?: string;
  schoolNameAr: string;
  schoolNameEn: string;
}

export const DOCUMENT_TRANSITION_MAP: Record<DocumentLifecycleStatus, DocumentLifecycleStatus[]> = {
  DRAFT: ['REVIEW'],
  REVIEW: ['DRAFT', 'APPROVED'],
  APPROVED: ['SIGNED'],
  SIGNED: ['ISSUED'],
  ISSUED: ['ARCHIVED'],
  ARCHIVED: [],
};

export function canTransitionDocument(
  current: DocumentLifecycleStatus,
  next: DocumentLifecycleStatus,
): boolean {
  return DOCUMENT_TRANSITION_MAP[current].includes(next);
}

export function validateOverlayUrlForTenant(url: string | undefined, tenantSlug: string): boolean {
  if (!url) return true;
  const cleaned = url.trim();
  const prefix = `/media/${tenantSlug.trim().toLowerCase()}/`;
  if (!cleaned.startsWith(prefix)) return false;
  if (cleaned.includes('..') || cleaned.includes('\\') || cleaned.includes('?') || cleaned.includes('#')) {
    return false;
  }
  return /\.(png|jpe?g|webp|svg)$/i.test(cleaned);
}

export function buildDocumentVerificationToken(tenantSlug: string, documentNo: string): string {
  const seed = `${tenantSlug.toLowerCase()}|${documentNo.toUpperCase()}`;
  let hash = 2166136261;
  for (let i = 0; i < seed.length; i += 1) {
    hash ^= seed.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  const hex = (hash >>> 0).toString(16).toUpperCase().padStart(8, '0');
  const cleanNo = documentNo.toUpperCase().replace(/[^A-Z0-9-]/g, '').slice(0, 20);
  return `VRF-${cleanNo}-${hex}9A4F`;
}

export const INITIAL_MANAGED_DOCUMENTS: ManagedDocumentRecord[] = [
  {
    id: 'doc-1',
    documentNo: 'DOC-202612-RC101',
    docType: 'REPORT_CARD',
    titleAr: 'كشف درجات الفصل الأول — الصف العاشر (أ)',
    titleEn: 'Term 1 Official Report Card — Grade 10A',
    subjectLabelAr: 'أحمد منصور القحطاني',
    subjectLabelEn: 'Ahmed Mansour Al-Qahtani',
    status: 'ISSUED',
    stampOverlayUrl: '/media/future-academy-ye/branding/school-stamp.png',
    signatureOverlayUrl: '/media/future-academy-ye/branding/principal-sign.png',
    verificationToken: 'VRF-DOC-202612-RC101-7D4C9A4F',
    pdfSha256Prefix: 'e49c82f1b07d44a9',
    issuedAt: '2026-12-22 10:15 UTC',
    schoolNameAr: 'أكاديمية المستقبل الدولية',
    schoolNameEn: 'Future Academy International',
  },
  {
    id: 'doc-2',
    documentNo: 'DOC-202612-EC204',
    docType: 'ENROLLMENT_CERTIFICATE',
    titleAr: 'شهادة قيد رسمية للطالب',
    titleEn: 'Official Student Enrollment Certificate',
    subjectLabelAr: 'سارة علي الهاشمي',
    subjectLabelEn: 'Sara Ali Al-Hashimi',
    status: 'SIGNED',
    stampOverlayUrl: '/media/future-academy-ye/branding/school-stamp.png',
    signatureOverlayUrl: '/media/future-academy-ye/branding/principal-sign.png',
    verificationToken: 'VRF-DOC-202612-EC204-5A2E9A4F',
    pdfSha256Prefix: '9a21f408c11d8b2e',
    schoolNameAr: 'أكاديمية المستقبل الدولية',
    schoolNameEn: 'Future Academy International',
  },
  {
    id: 'doc-3',
    documentNo: 'DOC-202612-FR309',
    docType: 'FEE_RECEIPT',
    titleAr: 'سند قبض رسوم دراسية معتمد (530.00 YER/USD)',
    titleEn: 'Verified Tuition Receipt (530.00 YER/USD)',
    subjectLabelAr: 'عمر خالد الصالح',
    subjectLabelEn: 'Omar Khalid Al-Saleh',
    status: 'APPROVED',
    verificationToken: 'VRF-DOC-202612-FR309-3B8F9A4F',
    pdfSha256Prefix: '71d4e9a2c8803f1b',
    schoolNameAr: 'أكاديمية المستقبل الدولية',
    schoolNameEn: 'Future Academy International',
  },
  {
    id: 'doc-4',
    documentNo: 'DOC-202612-MR412',
    docType: 'MINISTRY_RETURN',
    titleAr: 'كشف الإحصاء الوزاري الفصلي',
    titleEn: 'Term Ministry Statistical Return',
    subjectLabelAr: 'الفرع الرئيسي — صنعاء',
    subjectLabelEn: 'Main Campus — Sanaa',
    status: 'DRAFT',
    verificationToken: 'VRF-DOC-202612-MR412-1F6A9A4F',
    pdfSha256Prefix: 'c05a22b98e144d77',
    schoolNameAr: 'أكاديمية المستقبل الدولية',
    schoolNameEn: 'Future Academy International',
  },
];

export function resolvePublicVerificationToken(
  token: string,
  documents: ManagedDocumentRecord[] = INITIAL_MANAGED_DOCUMENTS,
): {
  valid: boolean;
  reason?: string;
  record?: ManagedDocumentRecord;
} {
  const cleaned = (token || '').trim();
  const match = documents.find((d) => d.verificationToken === cleaned);
  if (!match) {
    return { valid: false, reason: 'NOT_FOUND' };
  }
  if (match.status !== 'ISSUED' && match.status !== 'ARCHIVED') {
    return { valid: false, reason: 'NOT_ISSUED_YET', record: match };
  }
  return { valid: true, record: match };
}

// ------------------------------------------------------------------
// Multi-Entity Bulk Import / Export Engine (XLSX, CSV, JSON, PDF)
// ------------------------------------------------------------------
export type BulkEntityType =
  | 'STUDENTS'
  | 'GUARDIANS'
  | 'GRADES'
  | 'FEES'
  | 'STAFF'
  | 'TIMETABLES'
  | 'EXAM_ROSTER'
  | 'MINISTRY_INTAKE';
export type BulkImportFormat = 'XLSX' | 'CSV' | 'JSON';
export type BulkExportFormat = 'XLSX' | 'CSV' | 'JSON' | 'PDF';

export interface BulkRowError {
  rowIndex: number;
  field: string;
  messageEn: string;
  messageAr: string;
}

export interface BulkDryRunResult {
  entityType: BulkEntityType;
  totalRows: number;
  validRows: number;
  errorRows: number;
  errors: BulkRowError[];
  invalidRowIndices: number[];
  canCommit: boolean;
  atomicRollbackTriggered: boolean;
}

export const BULK_ENTITY_COLUMNS: Record<BulkEntityType, string[]> = {
  STUDENTS: ['student_no', 'full_name_ar', 'full_name_en', 'grade_code'],
  GUARDIANS: ['guardian_code', 'full_name_ar', 'phone', 'student_no'],
  GRADES: ['student_no', 'subject_code', 'term_code', 'score'],
  FEES: ['student_no', 'fee_code', 'amount', 'currency'],
  STAFF: ['employee_no', 'full_name_ar', 'role_code', 'email'],
  TIMETABLES: ['section_code', 'day_of_week', 'period_no', 'subject_code', 'teacher_no'],
  EXAM_ROSTER: ['exam_code', 'student_no', 'grade_code', 'iep_extra_minutes', 'seat_no'],
  MINISTRY_INTAKE: ['ministry_ref_no', 'student_name_ar', 'student_name_en', 'grade_code', 'public_zoning_code', 'guardian_phone'],
};

export const BULK_ENTITY_SAMPLE_CSV: Record<BulkEntityType, string> = {
  STUDENTS:
    'student_no,full_name_ar,full_name_en,grade_code\nSTU-2026-101,أحمد منصور القحطاني,Ahmed Mansour,G10-A\nSTU-2026-102,سارة علي الهاشمي,Sara Ali,G10-A',
  GUARDIANS:
    'guardian_code,full_name_ar,phone,student_no\nGRD-101,منصور القحطاني,+967771234567,STU-2026-101\nGRD-102,علي الهاشمي,+967772345678,STU-2026-102',
  GRADES:
    'student_no,subject_code,term_code,score\nSTU-2026-101,MATH-10,2026-T1,94\nSTU-2026-102,MATH-10,2026-T1,89',
  FEES:
    'student_no,fee_code,amount,currency\nSTU-2026-101,TUITION-T1,265000,YER\nSTU-2026-102,TUITION-T1,500,USD',
  STAFF:
    'employee_no,full_name_ar,role_code,email\nEMP-041,أ. خالد اليماني,TEACHER,khaled@futureacademy.ye\nEMP-042,أ. ندى العولقي,ACCOUNTANT,nada@futureacademy.ye',
  TIMETABLES:
    'section_code,day_of_week,period_no,subject_code,teacher_no\nG10-A,SUN,1,MATH-10,EMP-041\nG10-A,SUN,2,PHYS-10,EMP-041',
  EXAM_ROSTER:
    'exam_code,student_no,grade_code,iep_extra_minutes,seat_no\nEXM-2026-G10-MATH,STU-2026-101,G10,0,A-01\nEXM-2026-G10-MATH,STU-2026-102,G10,20,A-02',
  MINISTRY_INTAKE:
    'ministry_ref_no,student_name_ar,student_name_en,grade_code,public_zoning_code,guardian_phone\nMOE-2026-9001,حمزة علي المؤيد,Hamza Ali Al-Muayyad,G10,SANAA-TAHRIR-01,+967771122334\nMOE-2026-9002,مريم ناصر الشرفي,Mariam Nasser Al-Sharafi,G10,SANAA-TAHRIR-01,+967772233445',
};

export function sanitizeSpreadsheetFormulaCell(value: unknown): string {
  const raw = value == null ? '' : String(value);
  if (raw.length > 0 && FORMULA_PREFIXES.includes(raw[0])) {
    return `'${raw}`;
  }
  return raw;
}

export function parseImportTextToRows(format: BulkImportFormat, text: string): Record<string, string>[] {
  const trimmed = (text || '').trim();
  if (!trimmed) return [];

  if (format === 'JSON') {
    const parsed = JSON.parse(trimmed);
    if (!Array.isArray(parsed)) {
      throw new Error('JSON import must be an array of row objects.');
    }
    return parsed.map((item) => {
      const out: Record<string, string> = {};
      if (item && typeof item === 'object') {
        for (const [k, v] of Object.entries(item as Record<string, unknown>)) {
          out[k.trim()] = v == null ? '' : String(v).trim();
        }
      }
      return out;
    });
  }

  const lines = trimmed
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length < 2) return [];
  const delimiter = lines[0].includes('\t') ? '\t' : ',';
  const headers = lines[0].split(delimiter).map((h) => h.trim().replace(/^"|"$/g, ''));

  return lines.slice(1).map((line) => {
    const values = line.split(delimiter).map((v) => v.trim().replace(/^"|"$/g, ''));
    const row: Record<string, string> = {};
    headers.forEach((h, idx) => {
      if (h) row[h] = values[idx] ?? '';
    });
    return row;
  });
}

export function validateBulkImportRows(
  entityType: BulkEntityType,
  rows: Record<string, string>[],
): BulkDryRunResult {
  const required = BULK_ENTITY_COLUMNS[entityType];
  const errors: BulkRowError[] = [];
  const invalidSet = new Set<number>();
  const seenKeys = new Set<string>();

  const pushErr = (rowIndex: number, field: string, messageEn: string, messageAr: string) => {
    invalidSet.add(rowIndex);
    errors.push({ rowIndex, field, messageEn, messageAr });
  };

  rows.forEach((row, idx) => {
    const rowNo = idx + 1;
    for (const col of required) {
      if (!row[col] || !row[col].trim()) {
        pushErr(rowNo, col, `Missing required column '${col}'.`, `العمود المطلوب '${col}' فارغ.`);
      }
    }

    if (entityType === 'STUDENTS' && row.student_no) {
      if (seenKeys.has(row.student_no)) {
        pushErr(rowNo, 'student_no', `Duplicate student_no '${row.student_no}'.`, `رقم الطالب '${row.student_no}' مكرر.`);
      }
      seenKeys.add(row.student_no);
    }

    if (entityType === 'GUARDIANS' && row.phone) {
      if (row.phone.replace(/\D/g, '').length < 7) {
        pushErr(rowNo, 'phone', 'Phone must have at least 7 digits.', 'رقم الهاتف يجب أن يحتوي على 7 أرقام على الأقل.');
      }
    }

    if (entityType === 'GRADES' && row.score) {
      const num = Number(row.score);
      if (Number.isNaN(num) || num < 0 || num > 100) {
        pushErr(rowNo, 'score', 'Score must be between 0 and 100.', 'الدرجة يجب أن تكون بين 0 و 100.');
      }
    }

    if (entityType === 'FEES') {
      if (row.amount) {
        const amt = Number(row.amount);
        if (Number.isNaN(amt) || amt <= 0) {
          pushErr(rowNo, 'amount', 'Amount must be greater than 0.', 'المبلغ يجب أن يكون أكبر من صفر.');
        }
      }
      if (row.currency && !['YER', 'USD', 'SAR', 'AED', 'EUR'].includes(row.currency.toUpperCase())) {
        pushErr(rowNo, 'currency', `Unsupported currency '${row.currency}'.`, `العملة '${row.currency}' غير مدعومة.`);
      }
    }

    if (entityType === 'STAFF') {
      if (row.email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(row.email)) {
        pushErr(rowNo, 'email', 'Invalid email address.', 'البريد الإلكتروني غير صالح.');
      }
      if (row.employee_no) {
        if (seenKeys.has(row.employee_no)) {
          pushErr(rowNo, 'employee_no', `Duplicate employee_no '${row.employee_no}'.`, `الرقم الوظيفي '${row.employee_no}' مكرر.`);
        }
        seenKeys.add(row.employee_no);
      }
    }

    if (entityType === 'TIMETABLES') {
      if (row.day_of_week && !['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'].includes(row.day_of_week.toUpperCase())) {
        pushErr(rowNo, 'day_of_week', 'Day must be SUN..SAT.', 'اليوم يجب أن يكون ضمن SUN..SAT.');
      }
      if (row.period_no) {
        const p = Number(row.period_no);
        if (!Number.isInteger(p) || p < 1 || p > 12) {
          pushErr(rowNo, 'period_no', 'Period must be 1..12.', 'الحصة يجب أن تكون بين 1 و 12.');
        }
      }
    }

    if (entityType === 'EXAM_ROSTER') {
      const rosterKey = `${row.exam_code || ''}::${row.student_no || ''}`;
      if (row.exam_code && row.student_no) {
        if (seenKeys.has(rosterKey)) {
          pushErr(
            rowNo,
            'student_no',
            `Duplicate exam roster entry for '${row.student_no}' in '${row.exam_code}'.`,
            `الطالب '${row.student_no}' مكرر في كشف الاختبار '${row.exam_code}'.`,
          );
        }
        seenKeys.add(rosterKey);
      }
      if (row.iep_extra_minutes) {
        const extra = Number(row.iep_extra_minutes);
        if (!Number.isInteger(extra) || extra < 0 || extra > 240) {
          pushErr(
            rowNo,
            'iep_extra_minutes',
            'IEP extended time must be an integer between 0 and 240 minutes.',
            'وقت التسهيلات الإضافي (IEP) يجب أن يكون بين 0 و 240 دقيقة.',
          );
        }
      }
    }

    if (entityType === 'MINISTRY_INTAKE') {
      if (row.ministry_ref_no) {
        if (seenKeys.has(row.ministry_ref_no)) {
          pushErr(
            rowNo,
            'ministry_ref_no',
            `Duplicate ministry_ref_no '${row.ministry_ref_no}'.`,
            `الرقم الوزاري '${row.ministry_ref_no}' مكرر.`,
          );
        }
        seenKeys.add(row.ministry_ref_no);
      }
      if (row.public_zoning_code && row.public_zoning_code.trim().length < 3) {
        pushErr(
          rowNo,
          'public_zoning_code',
          'Mandatory catchment public_zoning_code must be at least 3 characters.',
          'رمز النطاق الجغرافي الإلزامي يجب أن يكون 3 أحرف على الأقل.',
        );
      }
      if (row.guardian_phone && row.guardian_phone.replace(/\D/g, '').length < 7) {
        pushErr(
          rowNo,
          'guardian_phone',
          'Guardian phone must have at least 7 digits.',
          'رقم هاتف ولي الأمر يجب أن يحتوي على 7 أرقام على الأقل.',
        );
      }
    }
  });

  const errorRows = invalidSet.size;
  return {
    entityType,
    totalRows: rows.length,
    validRows: rows.length - errorRows,
    errorRows,
    errors,
    invalidRowIndices: Array.from(invalidSet).sort((a, b) => a - b),
    canCommit: rows.length > 0 && errorRows === 0,
    atomicRollbackTriggered: errorRows > 0,
  };
}

export function serializeExportContent(
  entityType: BulkEntityType,
  rows: Record<string, string>[],
  format: BulkExportFormat,
): { mimeType: string; filename: string; content: string } {
  const cols = BULK_ENTITY_COLUMNS[entityType];
  const ext = format.toLowerCase();
  const filename = `${entityType.toLowerCase()}_export.${ext === 'pdf' ? 'html' : ext}`;

  if (format === 'JSON') {
    const safeRows = rows.map((r) => {
      const out: Record<string, string> = {};
      for (const c of cols) out[c] = sanitizeSpreadsheetFormulaCell(r[c] ?? '');
      return out;
    });
    return {
      mimeType: 'application/json',
      filename,
      content: JSON.stringify(safeRows, null, 2),
    };
  }

  if (format === 'CSV' || format === 'XLSX') {
    const header = cols.join(',');
    const body = rows
      .map((r) =>
        cols
          .map((c) => `"${sanitizeSpreadsheetFormulaCell(r[c] ?? '').replace(/"/g, '""')}"`)
          .join(','),
      )
      .join('\n');
    return {
      mimeType:
        format === 'XLSX'
          ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
          : 'text/csv;charset=utf-8',
      filename: `${entityType.toLowerCase()}_export.${format === 'XLSX' ? 'csv' : 'csv'}`,
      content: `${header}\n${body}`,
    };
  }

  // PDF-ready bilingual HTML printable sheet
  const th = cols.map((c) => `<th style="border:1px solid #cbd5e1;padding:6px;">${c}</th>`).join('');
  const trs = rows
    .map(
      (r) =>
        `<tr>${cols
          .map(
            (c) =>
              `<td style="border:1px solid #cbd5e1;padding:6px;">${sanitizeSpreadsheetFormulaCell(r[c] ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')}</td>`,
          )
          .join('')}</tr>`,
    )
    .join('');

  return {
    mimeType: 'text/html;charset=utf-8',
    filename,
    content: `<!DOCTYPE html><html dir="rtl" lang="ar"><head><meta charset="utf-8"/><title>${entityType}</title></head><body><h2>${entityType}</h2><table style="border-collapse:collapse;width:100%"><thead><tr>${th}</tr></thead><tbody>${trs}</tbody></table></body></html>`,
  };
}

// ------------------------------------------------------------------
// Command Palette (Ctrl+K) Search Helper
// ------------------------------------------------------------------
export interface CommandPaletteItem {
  id: string;
  labelEn: string;
  labelAr: string;
  categoryEn: string;
  categoryAr: string;
  shortcut?: string;
}

export function filterCommandPaletteItems(
  items: CommandPaletteItem[],
  query: string,
): CommandPaletteItem[] {
  const q = (query || '').trim().toLowerCase();
  if (!q) return items;
  return items.filter(
    (item) =>
      item.labelEn.toLowerCase().includes(q) ||
      item.labelAr.toLowerCase().includes(q) ||
      item.categoryEn.toLowerCase().includes(q) ||
      item.categoryAr.toLowerCase().includes(q),
  );
}
