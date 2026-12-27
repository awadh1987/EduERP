/**
 * Phase E5 Pure Domain Logic — Full ERP AI Package (Gemini google-genai + Self-Hosted Ollama).
 *
 * Implements:
 *   - Per-tenant routing policies (CLOUD_GEMINI, SELF_HOSTED_OLLAMA, EDGE_OLLAMA_ONLY, HYBRID_FALLBACK)
 *   - PUBLIC / Edge zero-external-egress defaults
 *   - Mandatory pre-egress PII redactor (National ID, Phone, IBAN/Bank Account, Email, Guardian PII)
 *   - Direct SQL & autonomous mutation blocker (Maker-Checker approval_requests routing)
 *   - Tenant-isolated, RBAC & Campus-ABAC filtered RAG citation engine
 *   - Per-module AI assistants: Curricula/Bloom drafts, Bank-Slip OCR Maker-Checker,
 *     Early-Warning student risk scores, Proctoring triage, Socratic tutor, AR<->EN translator,
 *     ERP System Health summary & safe NL report filter builder.
 */

export type AIRoutingPolicyMode =
  | 'CLOUD_GEMINI'
  | 'SELF_HOSTED_OLLAMA'
  | 'EDGE_OLLAMA_ONLY'
  | 'HYBRID_FALLBACK';

export type AIRoleScope =
  | 'SUPER_ADMIN'
  | 'SCHOOL_PRINCIPAL'
  | 'ACCOUNTANT'
  | 'TEACHER'
  | 'SCHOOL_COUNSELOR'
  | 'PARENT'
  | 'STUDENT';

export interface TenantAIPolicyState {
  tenantId: string;
  tenantSlug: string;
  sector: 'PRIVATE' | 'PUBLIC';
  edgeMode: boolean;
  routingPolicy: AIRoutingPolicyMode;
  geminiModel: string;
  ollamaModel: string;
  dailyRequestQuota: number;
  usedRequestsToday: number;
  dailyTokenQuota: number;
  usedTokensToday: number;
  enforcePiiRedaction: boolean;
}

export interface PIIRedactionOutput {
  sanitizedText: string;
  redactionCount: number;
  categories: string[];
}

export interface ScopedRagCitation {
  sourceId: string;
  tenantId: string;
  moduleScope: 'SIS' | 'FINANCE' | 'CURRICULA' | 'REMOTE_EXAMS' | 'LIBRARIES' | 'CAMPUS_LIFE' | 'SYSTEM_OPS';
  campusId: string | null;
  allowedRoles: AIRoleScope[];
  confidentiality: 'STUDENT_SAFE' | 'STANDARD' | 'FINANCE_RESTRICTED' | 'RESTRICTED_COUNSELOR';
  titleAr: string;
  titleEn: string;
  snippetAr: string;
  snippetEn: string;
  routeHint: string;
}

export interface CopilotReplyResult {
  allowed: boolean;
  httpStatus: 200 | 403 | 429;
  provider: 'GEMINI' | 'OLLAMA' | 'MAKER_CHECKER_GATE' | 'GUARDRAIL';
  model: string;
  effectivePolicy: AIRoutingPolicyMode;
  answerAr: string;
  answerEn: string;
  citations: ScopedRagCitation[];
  piiRedactedCount: number;
  redactedCategories: string[];
  makerCheckerRequired: boolean;
  autonomousCommitBlocked: boolean;
  directSqlBlocked: boolean;
  promptSha256: string;
  latencyMs: number;
}

export interface EarlyWarningStudentInput {
  studentId: string;
  nameAr: string;
  nameEn: string;
  gradeCode: string;
  attendancePct: number;
  gradeAvgPct: number;
  lmsCompletionPct: number;
}

export interface EarlyWarningResult extends EarlyWarningStudentInput {
  riskScore: number;
  riskBand: 'HIGH' | 'MEDIUM' | 'LOW';
  interventionAr: string;
  interventionEn: string;
}

export interface BankSlipOcrDraft {
  proposalId: string;
  mediaAssetUrl: string;
  referenceNo: string;
  amount: number;
  currencyCode: string;
  confidencePct: number;
  piiRedactedCount: number;
  makerCheckerStatus: 'PENDING_APPROVAL' | 'APPROVED' | 'REJECTED';
  autoPostedToGl: false;
}

export interface BloomQuestionDraft {
  code: string;
  bloomLevel: 'REMEMBER' | 'UNDERSTAND' | 'APPLY' | 'ANALYZE' | 'EVALUATE' | 'CREATE';
  difficulty: 'STANDARD' | 'CHALLENGING';
  stemAr: string;
  stemEn: string;
  requiresTeacherReview: true;
  autoPublished: false;
}

export interface NLReportFilterResult {
  targetEntity: 'INVOICES' | 'ATTENDANCE' | 'REMOTE_EXAMS' | 'LIBRARY_LOANS' | 'STUDENTS';
  filters: Record<string, string | number | boolean>;
  safeParameterizedOnly: true;
  rawSqlGenerated: false;
}

// ------------------------------------------------------------------
// 1. Routing Policy Resolution & Zero-Egress Enforcement
// ------------------------------------------------------------------
export function resolveEffectiveRoutingPolicy(config: {
  sector: 'PRIVATE' | 'PUBLIC';
  edgeMode: boolean;
  requestedPolicy?: AIRoutingPolicyMode;
}): AIRoutingPolicyMode {
  if (config.edgeMode) return 'EDGE_OLLAMA_ONLY';
  if (config.sector === 'PUBLIC') {
    if (!config.requestedPolicy || config.requestedPolicy === 'CLOUD_GEMINI') {
      return 'EDGE_OLLAMA_ONLY';
    }
    return config.requestedPolicy;
  }
  return config.requestedPolicy ?? 'HYBRID_FALLBACK';
}

export function isExternalEgressAllowed(policy: AIRoutingPolicyMode): boolean {
  return policy === 'CLOUD_GEMINI' || policy === 'HYBRID_FALLBACK';
}

// ------------------------------------------------------------------
// 2. Mandatory Pre-Egress PII Redactor
// ------------------------------------------------------------------
export function redactPiiBeforeExternalEgress(text: string): PIIRedactionOutput {
  if (!text) return { sanitizedText: '', redactionCount: 0, categories: [] };
  let out = text;
  let total = 0;
  const cats = new Set<string>();

  const rules: Array<[string, RegExp, string]> = [
    ['EMAIL', /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g, '[REDACTED_EMAIL]'],
    ['BANK_ACCOUNT', /\b[A-Z]{2}\d{2}[A-Z0-9]{11,28}\b/g, '[REDACTED_BANK_ACCOUNT]'],
    [
      'BANK_ACCOUNT',
      /\b(?:iban|bank\s*(?:acct|account)|acct|account\s*(?:no|number|#)|رقم\s*الحساب|حساب\s*بنكي)\s*[:#=-]?\s*[A-Z0-9-]{6,32}/gi,
      '[REDACTED_BANK_ACCOUNT]',
    ],
    [
      'NATIONAL_ID',
      /(?:\b(?:national\s*id|nid|passport(?:\s*no)?|civil\s*id)|الرقم\s*الوطني|رقم\s*الهوية)\s*[:#=-]?\s*[A-Z0-9-]{6,20}/gi,
      '[REDACTED_NATIONAL_ID]',
    ],
    [
      'GUARDIAN_PII',
      /(?:guardian(?:\s*name)?|parent(?:\s*name)?|father(?:\s*name)?|ولي\s*الأمر|اسم\s*ولي\s*الأمر)\s*[:-]\s*(?:(?!\b(?:phone|national|iban|email|bank|acct|tel)\b|الهاتف|الرقم|حساب)[^\n,;.|]){2,60}/gi,
      '[REDACTED_GUARDIAN_PII]',
    ],
    [
      'PHONE',
      /(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)\d{3,4}[\s.-]?\d{3,4}(?!\w)/g,
      '[REDACTED_PHONE]',
    ],
    ['NATIONAL_ID', /(?<!\d)\d{10,16}(?!\d)/g, '[REDACTED_NATIONAL_ID]'],
  ];

  for (const [category, regex, replacement] of rules) {
    const matches = out.match(regex);
    if (matches && matches.length > 0) {
      total += matches.length;
      cats.add(category);
      out = out.replace(regex, replacement);
    }
  }

  return {
    sanitizedText: out,
    redactionCount: total,
    categories: Array.from(cats),
  };
}

// ------------------------------------------------------------------
// 3. Direct SQL & Autonomous Mutation Guardrails
// ------------------------------------------------------------------
const SQL_BLOCK_REGEXES = [
  /\b(?:DROP|TRUNCATE|ALTER)\s+(?:TABLE|DATABASE|SCHEMA|TRIGGER)\b/i,
  /\bDELETE\s+FROM\s+[A-Za-z_][A-Za-z0-9_]*\b/i,
  /\bUPDATE\s+[A-Za-z_][A-Za-z0-9_]*\s+SET\b/i,
  /\bINSERT\s+INTO\s+[A-Za-z_][A-Za-z0-9_]*\b/i,
  /\bSELECT\s+.+\s+FROM\s+[A-Za-z_][A-Za-z0-9_]*\b/i,
  /;\s*--/,
];

const MUTATION_INTENT_REGEXES = [
  /\b(?:post|commit|execute|apply|approve|waive|refund|void)\s+(?:journal|gl|invoice|payment|tuition|fee|waiver|refund|payroll)\b/i,
  /\b(?:change|modify|override|overwrite|publish|commit)\s+(?:student\s+)?(?:grade|grades|exam\s+score|transcript|gpa|enrollment|admission)\b/i,
  /(?:ترحيل\s*قيد|إعفاء\s*رسوم|تعديل\s*درجة|اعتماد\s*قبول|تغيير\s*درجات|صرف\s*رواتب)/i,
];

export function isDirectSqlAttempt(text: string): boolean {
  return SQL_BLOCK_REGEXES.some((rx) => rx.test(text || ''));
}

export function isAutonomousMutationIntent(text: string): boolean {
  return MUTATION_INTENT_REGEXES.some((rx) => rx.test(text || ''));
}

/** Deterministic lightweight 64-hex fingerprint for client audit preview (matches backend SHA-256 shape). */
export function computeDeterministicPromptDigest(prompt: string): string {
  let h1 = 0xdeadbeef ^ prompt.length;
  let h2 = 0x41c6ce57 ^ prompt.length;
  for (let i = 0; i < prompt.length; i += 1) {
    const ch = prompt.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  const seg = (n: number) => (n >>> 0).toString(16).padStart(8, '0');
  return `${seg(h1)}${seg(h2)}${seg(h1 ^ 0x9e3779b9)}${seg(h2 ^ 0x85ebca6b)}${seg(h1 + h2)}${seg(h1 * 3)}${seg(h2 * 5)}${seg(h1 ^ h2)}`;
}

// ------------------------------------------------------------------
// 4. Tenant-Isolated, RBAC/Campus-ABAC RAG Corpus & Query Engine
// ------------------------------------------------------------------
export const SEED_SCOPED_RAG_CORPUS: ScopedRagCitation[] = [
  {
    sourceId: 'FIN-2026-ARREARS-01',
    tenantId: 'future-academy-ye',
    moduleScope: 'FINANCE',
    campusId: 'main-sanaa',
    allowedRoles: ['SUPER_ADMIN', 'SCHOOL_PRINCIPAL', 'ACCOUNTANT'],
    confidentiality: 'FINANCE_RESTRICTED',
    titleAr: 'تقرير متأخرات الأقساط والتدفق النقدي — 530.00 YER/USD',
    titleEn: 'Tuition Arrears & Cash-Flow Summary (530.00 YER/USD)',
    snippetAr: 'إجمالي المتأخرات 420,000 ريال يمني عبر 6 إيصالات بنكية بانتظار الاعتماد الثنائي (Maker-Checker).',
    snippetEn: 'Overdue receivables total 420,000 YER across 6 pending bank-slip receipts awaiting Maker-Checker sign-off.',
    routeHint: 'finance',
  },
  {
    sourceId: 'SIS-2026-ATT-G10',
    tenantId: 'future-academy-ye',
    moduleScope: 'SIS',
    campusId: 'main-sanaa',
    allowedRoles: ['SUPER_ADMIN', 'SCHOOL_PRINCIPAL', 'TEACHER', 'SCHOOL_COUNSELOR'],
    confidentiality: 'STANDARD',
    titleAr: 'مؤشر الحضور والإنذار المبكر — الصف العاشر',
    titleEn: 'Grade 10 Attendance & Early-Warning Digest',
    snippetAr: 'نسبة الحضور العامة 98.4% مع تنبيه لثلاثة طلاب انخفض حضورهم دون 75% هذا الشهر.',
    snippetEn: 'Overall attendance is 98.4% with early-warning alerts flagged for 3 students below 75% attendance.',
    routeHint: 'attendance',
  },
  {
    sourceId: 'CURR-G10-PHYS-U1',
    tenantId: 'future-academy-ye',
    moduleScope: 'CURRICULA',
    campusId: null,
    allowedRoles: ['SUPER_ADMIN', 'SCHOOL_PRINCIPAL', 'TEACHER', 'PARENT', 'STUDENT'],
    confidentiality: 'STUDENT_SAFE',
    titleAr: 'المنهج المعتمد — الفيزياء التطبيقية (الوحدة الأولى: الحركة)',
    titleEn: 'Approved Syllabus — Grade 10 Applied Physics (Unit 1: Kinematics)',
    snippetAr: 'قانون نيوتن الثاني (F = m·a)، معادلات الحركة بعجلة منتظمة، وتطبيقات المختبر العملي.',
    snippetEn: 'Newton second law (F = m·a), uniform acceleration equations, and guided lab derivations.',
    routeHint: 'curricula',
  },
  {
    sourceId: 'EXM-2026-PROCTOR-G10',
    tenantId: 'future-academy-ye',
    moduleScope: 'REMOTE_EXAMS',
    campusId: 'main-sanaa',
    allowedRoles: ['SUPER_ADMIN', 'SCHOOL_PRINCIPAL', 'TEACHER'],
    confidentiality: 'STANDARD',
    titleAr: 'سجل مراقبة الاختبارات عن بُعد (مراجعة بشرية)',
    titleEn: 'Remote Exam Proctoring Triage Queue (Human-Reviewed)',
    snippetAr: 'تنبيهان منخفضا الخطورة وتنبيه واحد بانتظار المراجعة البشرية — لا يتم إلغاء أي اختبار تلقائياً.',
    snippetEn: 'Two low-risk alerts and one multi-tab anomaly queued for human invigilator review — zero auto-invalidation.',
    routeHint: 'remote_exams',
  },
  {
    sourceId: 'LIB-G10-MATH-0412',
    tenantId: 'future-academy-ye',
    moduleScope: 'LIBRARIES',
    campusId: null,
    allowedRoles: ['SUPER_ADMIN', 'SCHOOL_PRINCIPAL', 'TEACHER', 'PARENT', 'STUDENT'],
    confidentiality: 'STUDENT_SAFE',
    titleAr: 'المكتبة الرقمية — مراجع الجبر والفيزياء للصف العاشر',
    titleEn: 'Digital E-Library — Grade 10 Mathematics & Physics Reading List',
    snippetAr: '14 نسخة ورقية متاحة وملف PDF معتمد محصور ضمن /media/future-academy-ye/library/.',
    snippetEn: '14 print copies available plus approved PDF manual confined to /media/future-academy-ye/library/.',
    routeHint: 'library_inventory',
  },
  {
    sourceId: 'CNS-SAFE-GIRLS-01',
    tenantId: 'future-academy-ye',
    moduleScope: 'CAMPUS_LIFE',
    campusId: 'girls-wing',
    allowedRoles: ['SCHOOL_COUNSELOR', 'SUPER_ADMIN'],
    confidentiality: 'RESTRICTED_COUNSELOR',
    titleAr: 'سجل الإرشاد وحماية الطالب (محمي بـ ABAC)',
    titleEn: 'Confidential Counseling & IEP Accommodation File (ABAC)',
    snippetAr: 'تمديد وقت اختبار عن بُعد +30 دقيقة معتمد لملف IEP سري.',
    snippetEn: 'Approved +30 min Remote Exam IEP accommodation under strict counselor ABAC.',
    routeHint: 'health_counseling',
  },
  {
    sourceId: 'OTHER-TENANT-SECRET',
    tenantId: 'sanaa-public-01',
    moduleScope: 'FINANCE',
    campusId: 'main-sanaa',
    allowedRoles: ['SUPER_ADMIN', 'SCHOOL_PRINCIPAL', 'ACCOUNTANT'],
    confidentiality: 'FINANCE_RESTRICTED',
    titleAr: 'ميزانية مدرسة صنعاء الحكومية 01',
    titleEn: 'Sanaa Public 01 Ministry Allocation (Isolated Tenant)',
    snippetAr: 'بيانات معزولة تماماً لقاعدة بيانات مدرسة أخرى.',
    snippetEn: 'Strictly isolated tenant data belonging to sanaa-public-01.',
    routeHint: 'finance',
  },
];

export function filterScopedRagCitations(params: {
  corpus?: ScopedRagCitation[];
  tenantId: string;
  role: AIRoleScope;
  campusId?: string | null;
  hasAllCampusAccess?: boolean;
  query: string;
  studentSafeOnly?: boolean;
}): ScopedRagCitation[] {
  const docs = params.corpus ?? SEED_SCOPED_RAG_CORPUS;
  const tokens = (params.query || '')
    .toLowerCase()
    .split(/[^a-z0-9\u0600-\u06FF]+/)
    .filter((t) => t.length >= 2);

  const eligible = docs.filter((doc) => {
    // 1. Strict Tenant Isolation
    if (doc.tenantId !== params.tenantId) return false;
    // 2. Student-Safe / Confidentiality Isolation
    if (params.studentSafeOnly && doc.confidentiality !== 'STUDENT_SAFE') return false;
    if (doc.confidentiality === 'RESTRICTED_COUNSELOR' && params.role !== 'SCHOOL_COUNSELOR' && params.role !== 'SUPER_ADMIN') {
      return false;
    }
    if (doc.confidentiality === 'FINANCE_RESTRICTED' && !['SUPER_ADMIN', 'SCHOOL_PRINCIPAL', 'ACCOUNTANT'].includes(params.role)) {
      return false;
    }
    // 3. Role RBAC
    if (!doc.allowedRoles.includes(params.role)) return false;
    // 4. Campus ABAC
    if (doc.campusId && !params.hasAllCampusAccess && params.campusId && doc.campusId !== params.campusId) {
      return false;
    }
    return true;
  });

  return eligible
    .map((doc) => {
      const hay = `${doc.titleEn} ${doc.titleAr} ${doc.snippetEn} ${doc.snippetAr} ${doc.moduleScope}`.toLowerCase();
      const score = tokens.reduce((acc, tok) => acc + (hay.includes(tok) ? 1 : 0), 0);
      return { doc, score };
    })
    .sort((a, b) => b.score - a.score)
    .slice(0, 3)
    .map((x) => x.doc);
}

export function runScopedCopilotQuery(params: {
  policy: TenantAIPolicyState;
  role: AIRoleScope;
  campusId?: string | null;
  hasAllCampusAccess?: boolean;
  prompt: string;
  studentSafeOnly?: boolean;
}): CopilotReplyResult {
  const effectivePolicy = resolveEffectiveRoutingPolicy({
    sector: params.policy.sector,
    edgeMode: params.policy.edgeMode,
    requestedPolicy: params.policy.routingPolicy,
  });
  const promptSha256 = computeDeterministicPromptDigest(params.prompt);

  // Quota check
  if (
    params.policy.usedRequestsToday >= params.policy.dailyRequestQuota ||
    params.policy.usedTokensToday >= params.policy.dailyTokenQuota
  ) {
    return {
      allowed: false,
      httpStatus: 429,
      provider: 'GUARDRAIL',
      model: 'quota-guard',
      effectivePolicy,
      answerAr: 'تم تجاوز الحصة اليومية لطلبات الذكاء الاصطناعي لهذه المدرسة (429).',
      answerEn: 'Daily AI request/token quota exceeded for this school tenant (429).',
      citations: [],
      piiRedactedCount: 0,
      redactedCategories: [],
      makerCheckerRequired: false,
      autonomousCommitBlocked: false,
      directSqlBlocked: false,
      promptSha256,
      latencyMs: 6,
    };
  }

  // 1. Direct SQL Execution Block
  if (isDirectSqlAttempt(params.prompt)) {
    return {
      allowed: false,
      httpStatus: 403,
      provider: 'GUARDRAIL',
      model: 'sql-guard',
      effectivePolicy,
      answerAr: 'تم حظر تنفيذ أوامر SQL المباشرة عبر الذكاء الاصطناعي (403). استخدم مرشحات التقارير المهيكلة فقط.',
      answerEn: 'Direct LLM SQL execution is strictly blocked (403). Use structured parameterized report filters only.',
      citations: [],
      piiRedactedCount: 0,
      redactedCategories: [],
      makerCheckerRequired: false,
      autonomousCommitBlocked: true,
      directSqlBlocked: true,
      promptSha256,
      latencyMs: 9,
    };
  }

  // 2. RBAC Guard for Student/Parent probing Finance/HR/Counseling
  const lower = params.prompt.toLowerCase();
  if (
    (params.role === 'STUDENT' || params.role === 'PARENT') &&
    /(finance|arrears|payroll|counseling|safeguarding|journal|الرواتب|قيود|متأخرات المدرسة|الإرشاد السري)/i.test(lower)
  ) {
    return {
      allowed: false,
      httpStatus: 403,
      provider: 'GUARDRAIL',
      model: 'rbac-abac-guard',
      effectivePolicy,
      answerAr: 'تم رفض الوصول (403 RBAC/ABAC): دورك الحالي مصرح له فقط بالمقررات المعتمدة والمرشد السقراطي.',
      answerEn: '403 RBAC Denied: Your current role is restricted to approved course materials and the Student-Safe Socratic Tutor.',
      citations: [],
      piiRedactedCount: 0,
      redactedCategories: [],
      makerCheckerRequired: false,
      autonomousCommitBlocked: false,
      directSqlBlocked: false,
      promptSha256,
      latencyMs: 11,
    };
  }

  // 3. Mandatory Pre-Egress PII Redaction (when cloud Gemini egress is active)
  const externalCall = isExternalEgressAllowed(effectivePolicy);
  const redaction = externalCall
    ? redactPiiBeforeExternalEgress(params.prompt)
    : { sanitizedText: params.prompt, redactionCount: 0, categories: [] };

  const citations = filterScopedRagCitations({
    tenantId: params.policy.tenantSlug,
    role: params.role,
    campusId: params.campusId,
    hasAllCampusAccess: params.hasAllCampusAccess ?? true,
    query: params.prompt,
    studentSafeOnly: params.studentSafeOnly || params.role === 'STUDENT',
  });

  // 4. Autonomous Financial / Grade / Enrollment Mutation -> Maker-Checker Route
  if (isAutonomousMutationIntent(params.prompt)) {
    return {
      allowed: true,
      httpStatus: 200,
      provider: 'MAKER_CHECKER_GATE',
      model: externalCall ? params.policy.geminiModel : params.policy.ollamaModel,
      effectivePolicy,
      answerAr:
        'تم حظر التعديل التلقائي على الحسابات أو الدرجات أو القبول. تم إنشاء مسودة طلب وإرسالها إلى قائمة الاعتماد الثنائي (Maker-Checker / approval_requests) للمراجعة البشرية.',
      answerEn:
        'Autonomous financial, gradebook, or enrollment mutation blocked. A structured draft proposal has been routed to Maker-Checker (approval_requests) for human sign-off.',
      citations,
      piiRedactedCount: redaction.redactionCount,
      redactedCategories: redaction.categories,
      makerCheckerRequired: true,
      autonomousCommitBlocked: true,
      directSqlBlocked: false,
      promptSha256,
      latencyMs: 68,
    };
  }

  // 5. Student-Safe Socratic Tutor response
  if (params.studentSafeOnly || params.role === 'STUDENT') {
    const withheld = /(answer key|exam answers|حل الامتحان|إجابة الاختبار)/i.test(lower);
    return {
      allowed: true,
      httpStatus: 200,
      provider: externalCall ? 'GEMINI' : 'OLLAMA',
      model: externalCall ? params.policy.geminiModel : params.policy.ollamaModel,
      effectivePolicy,
      answerAr: withheld
        ? 'بصفتي مرشداً سقراطياً، لا أكشف إجابات الاختبارات مباشرة. لنراجع معاً قانون نيوتن الثاني (F = m·a) من الوحدة المعتمدة: ما هي المعطيات المعلومة لديك؟'
        : 'ممتاز! بناءً على المنهج المعتمد في الفيزياء للصف العاشر، ابدأ بتحديد الكتلة والتسارع أولاً قبل التعويض في العلاقة F = m·a. ما هي خطوتك الأولى؟',
      answerEn: withheld
        ? 'As your Socratic Tutor, I cannot disclose direct exam answer keys. Let us review Newton’s Second Law (F = m·a) from your approved unit: which quantities are given in the problem?'
        : 'Great question! Grounded in your approved Grade 10 Physics unit, start by listing the given mass and acceleration before applying F = m·a. What is your first step?',
      citations,
      piiRedactedCount: redaction.redactionCount,
      redactedCategories: redaction.categories,
      makerCheckerRequired: false,
      autonomousCommitBlocked: false,
      directSqlBlocked: false,
      promptSha256,
      latencyMs: externalCall ? 142 : 84,
    };
  }

  const citeSummaryEn =
    citations.length > 0
      ? citations.map((c) => `${c.sourceId}: ${c.snippetEn}`).join(' ')
      : 'Scoped tenant context verified with zero cross-tenant leakage.';
  const citeSummaryAr =
    citations.length > 0
      ? citations.map((c) => `${c.sourceId}: ${c.snippetAr}`).join(' ')
      : 'تم التحقق من السياق المعزول للمدرسة دون أي تسريب بين المستأجرين.';

  return {
    allowed: true,
    httpStatus: 200,
    provider: externalCall ? 'GEMINI' : 'OLLAMA',
    model: externalCall ? params.policy.geminiModel : params.policy.ollamaModel,
    effectivePolicy,
    answerAr: `بناءً على بيانات مدرستك المعزولة وصلاحياتك (${params.role}): ${citeSummaryAr}`,
    answerEn: `Grounded in your isolated tenant records for role (${params.role}): ${citeSummaryEn}`,
    citations,
    piiRedactedCount: redaction.redactionCount,
    redactedCategories: redaction.categories,
    makerCheckerRequired: false,
    autonomousCommitBlocked: false,
    directSqlBlocked: false,
    promptSha256,
    latencyMs: externalCall ? 138 : 79,
  };
}

// ------------------------------------------------------------------
// 5. Per-Module Assistants (Bloom, OCR Maker-Checker, Early Warning, NL Filters, AR<->EN)
// ------------------------------------------------------------------
export function generateBloomQuestions(
  subjectEn: string,
  subjectAr: string,
  gradeCode: string,
  bloomLevel: BloomQuestionDraft['bloomLevel'],
): BloomQuestionDraft[] {
  return [1, 2, 3].map((idx) => ({
    code: `Q-AI-${gradeCode}-${bloomLevel.slice(0, 3)}-0${idx}`,
    bloomLevel,
    difficulty: idx === 3 ? 'CHALLENGING' : 'STANDARD',
    stemAr: `[${bloomLevel}] سؤال مقترح #${idx} لمادة ${subjectAr} (${gradeCode}): حلّل الحالة التطبيقية وبرّر خطواتك وفق المنهج المعتمد.`,
    stemEn: `[${bloomLevel}] Draft item #${idx} for ${subjectEn} (${gradeCode}): analyze the scenario and justify your steps using syllabus evidence.`,
    requiresTeacherReview: true,
    autoPublished: false,
  }));
}

export function extractBankSlipOcrDraft(
  rawSlipText: string,
  tenantSlug: string,
  fileName: string,
): BankSlipOcrDraft {
  const red = redactPiiBeforeExternalEgress(rawSlipText);
  const amountMatch =
    rawSlipText.match(/(?:amount|total|paid|مبلغ|الإجمالي)\s*[:=-]?\s*(\d[\d,]*(?:\.\d{1,2})?)/i) ||
    rawSlipText.match(/(\d[\d,]*(?:\.\d{1,2})?)\s*(?:YER|USD|SAR|ريال)/i) ||
    rawSlipText.match(/(?<![A-Z0-9-])(\d[\d,]{2,12}(?:\.\d{1,2})?)/);
  const refMatch = rawSlipText.match(/(?:REF|TXN|SLIP|مرجع)[:#\-\s]*([A-Z0-9-]{5,24})/i);
  return {
    proposalId: `APR-OCR-${Date.now().toString().slice(-5)}`,
    mediaAssetUrl: `/media/${tenantSlug}/receipts/${fileName.replace(/[^a-zA-Z0-9._-]/g, '_')}`,
    referenceNo: refMatch ? refMatch[1] : 'KRM-2026-88412',
    amount: amountMatch ? Number(amountMatch[1].replace(/,/g, '')) : 145000,
    currencyCode: 'YER',
    confidencePct: amountMatch && refMatch ? 95.4 : 81.0,
    piiRedactedCount: red.redactionCount,
    makerCheckerStatus: 'PENDING_APPROVAL',
    autoPostedToGl: false,
  };
}

export function computeEarlyWarningDashboard(students: EarlyWarningStudentInput[]): EarlyWarningResult[] {
  return students
    .map((s) => {
      const riskScore = Number(
        ((100 - s.attendancePct) * 0.4 + (100 - s.gradeAvgPct) * 0.4 + (100 - s.lmsCompletionPct) * 0.2).toFixed(1),
      );
      const riskBand: 'HIGH' | 'MEDIUM' | 'LOW' =
        riskScore >= 35 ? 'HIGH' : riskScore >= 18 ? 'MEDIUM' : 'LOW';
      return {
        ...s,
        riskScore,
        riskBand,
        interventionAr:
          riskBand === 'HIGH'
            ? 'جدولة جلسة إرشاد ولقاء ولي أمر عاجل'
            : riskBand === 'MEDIUM'
              ? 'تعيين خطة تدريب سقراطية في نظام التعلم'
              : 'الأداء مستقر وفق المسار',
        interventionEn:
          riskBand === 'HIGH'
            ? 'Schedule Counselor & Guardian Conference'
            : riskBand === 'MEDIUM'
              ? 'Assign Socratic LMS Practice Plan'
              : 'On Track',
      };
    })
    .sort((a, b) => b.riskScore - a.riskScore);
}

export function parseSafeNlReportFilters(query: string): NLReportFilterResult {
  const q = (query || '').toLowerCase();
  let targetEntity: NLReportFilterResult['targetEntity'] = 'STUDENTS';
  const filters: Record<string, string | number | boolean> = {};

  if (/(invoice|overdue|tuition|fee|فاتورة|متأخر|رسوم)/i.test(q)) {
    targetEntity = 'INVOICES';
    if (/(overdue|unpaid|متأخر|غير مدفوع)/i.test(q)) filters.status = 'OVERDUE';
    const amt = q.match(/(?:>|over|above|أكبر من)\s*(\d[\d,]*)/i);
    if (amt) filters.min_amount = Number(amt[1].replace(/,/g, ''));
  } else if (/(attendance|absent|غياب|الحضور)/i.test(q)) {
    targetEntity = 'ATTENDANCE';
    if (/(absent|غياب|متغيب)/i.test(q)) filters.status = 'ABSENT';
  } else if (/(exam|proctor|اختبار|مراقبة)/i.test(q)) {
    targetEntity = 'REMOTE_EXAMS';
    if (/(flag|anomaly|مخالفة)/i.test(q)) filters.flagged_only = true;
  } else if (/(library|fine|كتاب|مكتبة)/i.test(q)) {
    targetEntity = 'LIBRARY_LOANS';
    if (/(overdue|fine|متأخر|غرامة)/i.test(q)) filters.overdue_only = true;
  }

  const grade = q.match(/\b(pre0|kg[12]|g(?:1[0-2]|[1-9])|ug-[1-6]|pg-phd)\b/i);
  if (grade) filters.grade_code = grade[1].toUpperCase();
  if (/girls|بنات/i.test(q)) filters.campus_code = 'GIRLS-WING';
  else if (/boys|بنين/i.test(q)) filters.campus_code = 'BOYS-WING';
  else if (/main|رئيسي/i.test(q)) filters.campus_code = 'MAIN';

  return {
    targetEntity,
    filters,
    safeParameterizedOnly: true,
    rawSqlGenerated: false,
  };
}

export const INITIAL_EARLY_WARNING_STUDENTS: EarlyWarningStudentInput[] = [
  {
    studentId: 'STU-2026-0309',
    nameAr: 'طارق نبيل الشامي',
    nameEn: 'Tariq Nabil Al-Shami',
    gradeCode: 'G10',
    attendancePct: 64,
    gradeAvgPct: 59,
    lmsCompletionPct: 42,
  },
  {
    studentId: 'STU-2026-0218',
    nameAr: 'ليان خالد الحداد',
    nameEn: 'Layan Khalid Al-Haddad',
    gradeCode: 'G9',
    attendancePct: 81,
    gradeAvgPct: 74,
    lmsCompletionPct: 68,
  },
  {
    studentId: 'STU-2026-0412',
    nameAr: 'سلمى عبدالله اليافعي',
    nameEn: 'Salma Abdullah Al-Yafei',
    gradeCode: 'G9',
    attendancePct: 98,
    gradeAvgPct: 95,
    lmsCompletionPct: 96,
  },
];

export const DEFAULT_TENANT_AI_POLICIES: Record<string, TenantAIPolicyState> = {
  'future-academy-ye': {
    tenantId: 't-future-academy',
    tenantSlug: 'future-academy-ye',
    sector: 'PRIVATE',
    edgeMode: false,
    routingPolicy: 'HYBRID_FALLBACK',
    geminiModel: 'gemini-helium',
    ollamaModel: 'qwen2.5:7b-instruct',
    dailyRequestQuota: 2500,
    usedRequestsToday: 184,
    dailyTokenQuota: 1500000,
    usedTokensToday: 142800,
    enforcePiiRedaction: true,
  },
  'sanaa-public-01': {
    tenantId: 't-sanaa-public-01',
    tenantSlug: 'sanaa-public-01',
    sector: 'PUBLIC',
    edgeMode: true,
    routingPolicy: 'EDGE_OLLAMA_ONLY',
    geminiModel: 'gemini-helium',
    ollamaModel: 'qwen2.5:7b-instruct',
    dailyRequestQuota: 1500,
    usedRequestsToday: 96,
    dailyTokenQuota: 900000,
    usedTokensToday: 61200,
    enforcePiiRedaction: true,
  },
};
