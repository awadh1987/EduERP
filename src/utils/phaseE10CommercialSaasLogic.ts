import {
  createSingleFlightController,
  generateUuidV4,
  type SingleFlightContext,
} from './phaseE73ThemeAndPrimitivesLogic';

export type SaasBillingCycle = 'MONTHLY' | 'ANNUAL' | 'TERM';
export type SaasSectorScope = 'PRIVATE' | 'PUBLIC' | 'BOTH';
export type SubscriptionStatus =
  | 'TRIALING'
  | 'ACTIVE'
  | 'PAST_DUE'
  | 'READ_ONLY_GRACE'
  | 'SUSPENDED'
  | 'CANCELLED';
export type DbHostingMode = 'MANAGED_CLUSTER' | 'EXTERNAL_POSTGRES';
export type CustomDomainStatus =
  | 'NOT_CONFIGURED'
  | 'PENDING_DNS'
  | 'DNS_VERIFIED'
  | 'TLS_ACTIVE'
  | 'FAILED';
export type PaymentAdapterType =
  | 'STRIPE'
  | 'REGIONAL_CARD'
  | 'MOBILE_WALLET'
  | 'BANK_TRANSFER'
  | 'CASH'
  | 'CHEQUE';
export type StudentPaymentPurpose =
  | 'STUDENT_INVOICE'
  | 'INSTALLMENT'
  | 'CANTEEN_WALLET'
  | 'REMOTE_EXAM'
  | 'REGISTRATION_FEE';
export type StaffPayoutMethodType =
  | 'BANK_WPS'
  | 'MOBILE_WALLET'
  | 'CASH_VOUCHER'
  | 'CHEQUE';

export const PLATFORM_BASE_DOMAIN = 'edu-ye.online';
export const PLATFORM_CNAME_TARGET = 'cname.edu-ye.online';
export const DEFAULT_SAAS_VAT_RATE = 15;

export const RESERVED_PLATFORM_SLUGS = new Set<string>([
  'www',
  'api',
  'meet',
  'admin',
  'mail',
  'static',
  'cdn',
  'app',
  'auth',
  'billing',
  'blog',
  'cloud',
  'cname',
  'control',
  'dashboard',
  'db',
  'demo',
  'dev',
  'dns',
  'docs',
  'edge',
  'email',
  'erp',
  'files',
  'ftp',
  'gateway',
  'help',
  'imap',
  'internal',
  'localhost',
  'login',
  'media',
  'ministry',
  'mx',
  'ns',
  'ns1',
  'ns2',
  'onboarding',
  'platform',
  'pop',
  'portal',
  'prod',
  'public',
  'register',
  'root',
  'signup',
  'smtp',
  'sso',
  'stage',
  'staging',
  'status',
  'super-admin',
  'superadmin',
  'support',
  'system',
  'tenant',
  'test',
  'webmail',
  'ws',
  'wss',
]);

export interface SaasPlanRecord {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  description_en: string;
  description_ar: string;
  billing_cycle: SaasBillingCycle;
  currency_code: string;
  base_price: number;
  price_per_student: number;
  price_per_teacher: number;
  included_students: number;
  included_teachers: number;
  allow_overage_billing: boolean;
  storage_quota_mb: number;
  ai_token_quota: number;
  trial_days: number;
  allow_external_db: boolean;
  allow_custom_domain: boolean;
  hide_platform_branding: boolean;
  sector_scope: SaasSectorScope;
  is_active: boolean;
}

export interface SaasCouponRecord {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  discount_type: 'PERCENT' | 'FIXED';
  discount_value: number;
  currency_code: string;
  max_redemptions: number | null;
  redemptions_count: number;
  valid_until: string | null;
  is_active: boolean;
}

export interface TenantSubscriptionRecord {
  id: string;
  tenant_id: string;
  tenant_slug: string;
  tenant_name_en: string;
  tenant_name_ar: string;
  sector: 'PRIVATE' | 'PUBLIC';
  plan_code: string;
  status: SubscriptionStatus;
  auto_renew: boolean;
  current_period_start: string;
  current_period_end: string;
  grace_ends_at: string | null;
  active_students: number;
  active_teachers: number;
  storage_used_mb: number;
  ai_tokens_used: number;
  coupon_code: string | null;
  custom_overrides: {
    included_students?: number;
    included_teachers?: number;
    allow_external_db?: boolean;
    allow_custom_domain?: boolean;
    hide_platform_branding?: boolean;
  };
}

export interface SaasInvoiceRecord {
  id: string;
  invoice_number: string;
  tenant_id: string;
  tenant_slug: string;
  tenant_name_en: string;
  tenant_name_ar: string;
  plan_code: string;
  issued_at: string;
  due_date: string;
  currency_code: string;
  subtotal: number;
  discount_amount: number;
  vat_amount: number;
  total_amount: number;
  amount_paid: number;
  status: 'DRAFT' | 'ISSUED' | 'PARTIALLY_PAID' | 'PAID' | 'OVERDUE' | 'VOID';
  qr_digest: string;
}

export interface BankSlipApprovalRecord {
  payment_id: string;
  invoice_id: string;
  invoice_number: string;
  tenant_slug: string;
  tenant_name_en: string;
  tenant_name_ar: string;
  amount: number;
  currency_code: string;
  bank_reference: string;
  slip_filename: string;
  submitted_at: string;
  status: 'PENDING_VERIFICATION' | 'VERIFIED' | 'REJECTED';
  notes?: string;
}

export interface PaymentGatewayRecord {
  id: string;
  provider: string;
  adapter_type: PaymentAdapterType;
  display_name_en: string;
  display_name_ar: string;
  is_enabled: boolean;
  is_sandbox: boolean;
  supported_currencies: string[];
  supported_purposes?: StudentPaymentPurpose[];
  gl_clearing_account_code?: string;
  public_config: Record<string, string>;
  has_credentials: boolean;
  last_test_status?: 'UNTESTED' | 'PASSED' | 'FAILED';
  last_test_message_en?: string;
  last_test_message_ar?: string;
}

export interface CustomDomainConfigState {
  tenant_slug: string;
  fallback_url: string;
  custom_domain: string | null;
  status: CustomDomainStatus;
  cname_host: string;
  cname_target: string;
  txt_host: string;
  txt_value: string;
  last_checked_at: string | null;
  tls_issuer?: string;
}

export interface ExternalDbConfigState {
  hosting_mode: DbHostingMode;
  db_host: string;
  db_port: number;
  db_name: string;
  db_user: string;
  db_ssl_mode: 'require' | 'verify-full';
  has_ca_cert: boolean;
  pool_size: number;
  max_overflow: number;
  statement_cache_size: 0;
  last_probe_ok: boolean;
  last_probe_pg_version?: string;
  last_probe_latency_ms?: number;
  last_rotated_at?: string;
}

export interface OnlineCheckoutReceipt {
  checkout_id: string;
  receipt_no: string;
  idempotency_key: string;
  provider: string;
  provider_label_en: string;
  provider_label_ar: string;
  purpose: StudentPaymentPurpose;
  student_name_en: string;
  student_name_ar: string;
  amount: number;
  currency_code: string;
  status: 'SUCCEEDED' | 'PENDING_VERIFICATION';
  paid_at: string;
  qr_verification_code: string;
  bank_reference?: string;
}

export interface StaffPayoutMethodRecord {
  staff_id: string;
  staff_name_en: string;
  staff_name_ar: string;
  payout_method: StaffPayoutMethodType;
  account_holder_name: string;
  currency_code: string;
  bank_code: string;
  bank_name: string;
  iban: string;
  account_number: string;
  wallet_provider: string;
  wallet_number: string;
  national_id: string;
  is_verified: boolean;
  updated_at: string;
}

export interface StaffPayslipRecord {
  id: string;
  period_label_en: string;
  period_label_ar: string;
  gross_salary: number;
  allowances: number;
  deductions: number;
  net_salary: number;
  currency_code: string;
  disbursement_channel: StaffPayoutMethodType;
  status: 'PAID' | 'DISBURSING' | 'SCHEDULED';
  paid_at: string;
}

// ------------------------------------------------------------------
// 1. Deterministic Plan & Overage Calculator
// ------------------------------------------------------------------
export interface PlanOverageQuoteInput {
  plan: Pick<
    SaasPlanRecord,
    | 'base_price'
    | 'price_per_student'
    | 'price_per_teacher'
    | 'included_students'
    | 'included_teachers'
    | 'allow_overage_billing'
    | 'currency_code'
  >;
  activeStudents: number;
  activeTeachers: number;
  coupon?: Pick<SaasCouponRecord, 'code' | 'discount_type' | 'discount_value' | 'is_active'> | null;
  vatRatePercent?: number;
}

export interface PlanOverageQuoteResult {
  currency_code: string;
  base_amount: number;
  overage_students: number;
  overage_teachers: number;
  student_overage_amount: number;
  teacher_overage_amount: number;
  total_overage_amount: number;
  subtotal_before_discount: number;
  discount_amount: number;
  taxable_subtotal: number;
  vat_amount: number;
  total_due: number;
  seat_limit_exceeded_without_overage: boolean;
  warning_en: string | null;
  warning_ar: string | null;
}

function roundMoney2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

export function calculatePlanAndOverageQuote(
  input: PlanOverageQuoteInput,
): PlanOverageQuoteResult {
  const students = Math.max(0, Math.floor(input.activeStudents));
  const teachers = Math.max(0, Math.floor(input.activeTeachers));
  const overageStudents = Math.max(0, students - input.plan.included_students);
  const overageTeachers = Math.max(0, teachers - input.plan.included_teachers);

  const seatBlocked =
    !input.plan.allow_overage_billing && (overageStudents > 0 || overageTeachers > 0);

  const baseAmount = roundMoney2(Math.max(0, input.plan.base_price));
  const studentOverageAmount = input.plan.allow_overage_billing
    ? roundMoney2(overageStudents * Math.max(0, input.plan.price_per_student))
    : 0;
  const teacherOverageAmount = input.plan.allow_overage_billing
    ? roundMoney2(overageTeachers * Math.max(0, input.plan.price_per_teacher))
    : 0;
  const totalOverageAmount = roundMoney2(studentOverageAmount + teacherOverageAmount);
  const subtotalBeforeDiscount = roundMoney2(baseAmount + totalOverageAmount);

  let discountAmount = 0;
  if (input.coupon && input.coupon.is_active && input.coupon.discount_value > 0) {
    if (input.coupon.discount_type === 'PERCENT') {
      const pct = Math.min(100, Math.max(0, input.coupon.discount_value));
      discountAmount = roundMoney2((subtotalBeforeDiscount * pct) / 100);
    } else {
      discountAmount = roundMoney2(Math.min(subtotalBeforeDiscount, input.coupon.discount_value));
    }
  }

  const taxableSubtotal = roundMoney2(Math.max(0, subtotalBeforeDiscount - discountAmount));
  const vatRate = input.vatRatePercent ?? DEFAULT_SAAS_VAT_RATE;
  const vatAmount = roundMoney2((taxableSubtotal * Math.max(0, vatRate)) / 100);
  const totalDue = roundMoney2(taxableSubtotal + vatAmount);

  return {
    currency_code: input.plan.currency_code,
    base_amount: baseAmount,
    overage_students: overageStudents,
    overage_teachers: overageTeachers,
    student_overage_amount: studentOverageAmount,
    teacher_overage_amount: teacherOverageAmount,
    total_overage_amount: totalOverageAmount,
    subtotal_before_discount: subtotalBeforeDiscount,
    discount_amount: discountAmount,
    taxable_subtotal: taxableSubtotal,
    vat_amount: vatAmount,
    total_due: totalDue,
    seat_limit_exceeded_without_overage: seatBlocked,
    warning_en: seatBlocked
      ? `Selected plan includes up to ${input.plan.included_students} students and ${input.plan.included_teachers} teachers without overage billing. Upgrade to a higher plan to add more seats.`
      : null,
    warning_ar: seatBlocked
      ? `الباقة المختارة تشمل حتى ${input.plan.included_students} طالب و ${input.plan.included_teachers} معلم دون فوترة مقاعد إضافية. يرجى الترقية لباقة أعلى.`
      : null,
  };
}

// ------------------------------------------------------------------
// 2. Billing-Gate Read-Only UI Guard
// ------------------------------------------------------------------
export type BillingUiActionKind = 'ERP_WRITE' | 'ERP_READ' | 'DATA_EXPORT' | 'BILLING_PAYMENT';

export interface BillingGateUiGuardState {
  status: SubscriptionStatus;
  showBanner: boolean;
  severity: 'none' | 'warning' | 'critical';
  isReadOnlyMode: boolean;
  isSuspended: boolean;
  bannerTitleEn: string;
  bannerTitleAr: string;
  bannerBodyEn: string;
  bannerBodyAr: string;
  canMutateErp: boolean;
  canExportData: boolean;
  canPayBilling: boolean;
}

export function evaluateBillingGateUiGuard(
  status: SubscriptionStatus,
  graceEndsAt?: string | null,
): BillingGateUiGuardState {
  if (status === 'PAST_DUE') {
    return {
      status,
      showBanner: true,
      severity: 'warning',
      isReadOnlyMode: false,
      isSuspended: false,
      bannerTitleEn: 'Subscription Invoice Past Due',
      bannerTitleAr: 'فاتورة الاشتراك متأخرة السداد',
      bannerBodyEn:
        'Your SaaS invoice is past due. Settle online or upload a bank slip in Billing & Infrastructure to avoid read-only grace mode.',
      bannerBodyAr:
        'فاتورة الاشتراك متأخرة عن موعد الاستحقاق. يرجى السداد الإلكتروني أو رفع إشعار التحويل البنكي في الفوترة والبنية التحتية لتجنب وضع القراءة فقط.',
      canMutateErp: true,
      canExportData: true,
      canPayBilling: true,
    };
  }
  if (status === 'READ_ONLY_GRACE') {
    const graceHint = graceEndsAt ? ` (${graceEndsAt.slice(0, 10)})` : '';
    return {
      status,
      showBanner: true,
      severity: 'critical',
      isReadOnlyMode: true,
      isSuspended: false,
      bannerTitleEn: `Read-Only Grace Mode Active${graceHint}`,
      bannerTitleAr: `وضع فترة السماح للقراءة فقط نشط${graceHint}`,
      bannerBodyEn:
        'Creating or editing ERP records is temporarily locked (HTTP 402). Viewing records, exporting data, and paying invoices remain fully available.',
      bannerBodyAr:
        'تم تقييد إضافة وتعديل سجلات النظام مؤقتاً (HTTP 402). يظل الاستعراض وتصدير البيانات وسداد الفواتير متاحاً بالكامل.',
      canMutateErp: false,
      canExportData: true,
      canPayBilling: true,
    };
  }
  if (status === 'SUSPENDED' || status === 'CANCELLED') {
    return {
      status,
      showBanner: true,
      severity: 'critical',
      isReadOnlyMode: true,
      isSuspended: true,
      bannerTitleEn:
        status === 'SUSPENDED' ? 'Tenant Subscription Suspended' : 'Subscription Cancelled',
      bannerTitleAr:
        status === 'SUSPENDED' ? 'تم تعليق اشتراك المدرسة' : 'تم إلغاء الاشتراك',
      bannerBodyEn:
        'ERP operations are paused until an overdue invoice is settled or the subscription is reactivated in Billing & Infrastructure.',
      bannerBodyAr:
        'تم إيقاف عمليات النظام مؤقتاً لحين سداد الفاتورة المستحقة أو إعادة تفعيل الاشتراك من لوحة الفوترة والبنية التحتية.',
      canMutateErp: false,
      canExportData: true,
      canPayBilling: true,
    };
  }
  return {
    status,
    showBanner: false,
    severity: 'none',
    isReadOnlyMode: false,
    isSuspended: false,
    bannerTitleEn: '',
    bannerTitleAr: '',
    bannerBodyEn: '',
    bannerBodyAr: '',
    canMutateErp: true,
    canExportData: true,
    canPayBilling: true,
  };
}

export function isActionAllowedByBillingGate(
  status: SubscriptionStatus,
  action: BillingUiActionKind,
): { allowed: boolean; reasonEn?: string; reasonAr?: string } {
  // Non-lockout guarantee: Billing/payment and data export are ALWAYS allowed
  if (action === 'BILLING_PAYMENT' || action === 'DATA_EXPORT' || action === 'ERP_READ') {
    return { allowed: true };
  }
  const guard = evaluateBillingGateUiGuard(status);
  if (!guard.canMutateErp) {
    return {
      allowed: false,
      reasonEn:
        'Blocked by Billing Gate (HTTP 402): settle overdue SaaS invoice to re-enable ERP writes.',
      reasonAr:
        'محجوب بواسطة بوابة الفوترة (HTTP 402): يرجى سداد فاتورة الاشتراك لإعادة تفعيل التعديلات.',
    };
  }
  return { allowed: true };
}

// ------------------------------------------------------------------
// 3. Slug, Custom Domain FQDN & External DB Validators
// ------------------------------------------------------------------
const SLUG_RE = /^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$/;
const FQDN_RE =
  /^(?=.{4,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$/;
const TLD_RE = /^[a-z]{2,63}$/;
const IPV4_RE = /^(?:\d{1,3}\.){3}\d{1,3}$/;
const PRIVATE_HOST_SUFFIXES = ['.local', '.localhost', '.internal', '.localdomain', '.home.arpa'];

export interface SlugValidationResult {
  slug: string;
  available: boolean;
  previewUrl: string;
  reasonCode: 'OK' | 'TOO_SHORT' | 'INVALID_FORMAT' | 'RESERVED' | 'TAKEN';
  messageEn: string;
  messageAr: string;
}

export function validateSchoolSlug(
  rawSlug: string,
  existingSlugs: Iterable<string> = [],
): SlugValidationResult {
  const slug = (rawSlug || '').trim().toLowerCase();
  const previewUrl = `https://${slug || 'your-school'}.${PLATFORM_BASE_DOMAIN}`;
  if (slug.length < 3 || slug.length > 63) {
    return {
      slug,
      available: false,
      previewUrl,
      reasonCode: 'TOO_SHORT',
      messageEn: 'Subdomain slug must be 3–63 characters.',
      messageAr: 'يجب أن يكون المعرف بين 3 و 63 حرفاً.',
    };
  }
  if (slug.startsWith('xn--') || slug.includes('--') || !SLUG_RE.test(slug)) {
    return {
      slug,
      available: false,
      previewUrl,
      reasonCode: 'INVALID_FORMAT',
      messageEn: 'Use lowercase letters, numbers, and single hyphens only.',
      messageAr: 'استخدم أحرف إنجليزية صغيرة وأرقام وشرطة واحدة فقط.',
    };
  }
  if (RESERVED_PLATFORM_SLUGS.has(slug)) {
    return {
      slug,
      available: false,
      previewUrl,
      reasonCode: 'RESERVED',
      messageEn: `'${slug}' is reserved for School Education Cloud infrastructure.`,
      messageAr: `المعرف '${slug}' محجوز لخدمات منصة سحابة التعليم المدرسي.`,
    };
  }
  const taken = new Set(Array.from(existingSlugs, (s) => s.trim().toLowerCase()));
  if (taken.has(slug)) {
    return {
      slug,
      available: false,
      previewUrl,
      reasonCode: 'TAKEN',
      messageEn: `'${slug}.${PLATFORM_BASE_DOMAIN}' is already registered.`,
      messageAr: `النطاق '${slug}.${PLATFORM_BASE_DOMAIN}' مستخدم بالفعل.`,
    };
  }
  return {
    slug,
    available: true,
    previewUrl: `https://${slug}.${PLATFORM_BASE_DOMAIN}`,
    reasonCode: 'OK',
    messageEn: `Available! Live URL will be https://${slug}.${PLATFORM_BASE_DOMAIN}`,
    messageAr: `متاح! سيكون الرابط المباشر https://${slug}.${PLATFORM_BASE_DOMAIN}`,
  };
}

export interface CustomDomainValidationResult {
  valid: boolean;
  normalizedDomain: string;
  reasonCode: 'OK' | 'EMPTY' | 'INVALID_FQDN' | 'PLATFORM_DOMAIN_FORBIDDEN' | 'PRIVATE_HOST_FORBIDDEN';
  messageEn: string;
  messageAr: string;
  dnsPreview?: {
    cnameHost: string;
    cnameTarget: string;
    txtHost: string;
    txtValue: string;
  };
}

export function validateCustomDomainFqdn(
  rawDomain: string,
  verificationToken?: string,
): CustomDomainValidationResult {
  let cleaned = (rawDomain || '').trim().toLowerCase();
  if (cleaned.startsWith('https://')) cleaned = cleaned.slice(8);
  if (cleaned.startsWith('http://')) cleaned = cleaned.slice(7);
  cleaned = cleaned.replace(/\/+$/, '').replace(/\.+$/, '');

  if (!cleaned) {
    return {
      valid: false,
      normalizedDomain: '',
      reasonCode: 'EMPTY',
      messageEn: 'Enter a custom domain such as erp.schoolname.edu.ye.',
      messageAr: 'أدخل نطاقاً مخصصاً مثل erp.schoolname.edu.ye.',
    };
  }
  if (cleaned === PLATFORM_BASE_DOMAIN || cleaned.endsWith(`.${PLATFORM_BASE_DOMAIN}`)) {
    return {
      valid: false,
      normalizedDomain: cleaned,
      reasonCode: 'PLATFORM_DOMAIN_FORBIDDEN',
      messageEn: `Custom domain cannot use ${PLATFORM_BASE_DOMAIN}; your default subdomain is already provisioned automatically.`,
      messageAr: `لا يمكن استخدام نطاق ${PLATFORM_BASE_DOMAIN} كنطاق مخصص؛ يتم تفعيل النطاق الفرعي تلقائياً.`,
    };
  }
  if (
    cleaned === 'localhost' ||
    IPV4_RE.test(cleaned) ||
    cleaned.includes(':') ||
    PRIVATE_HOST_SUFFIXES.some((s) => cleaned.endsWith(s))
  ) {
    return {
      valid: false,
      normalizedDomain: cleaned,
      reasonCode: 'PRIVATE_HOST_FORBIDDEN',
      messageEn: 'Localhost, IP addresses, and internal hostnames are not permitted.',
      messageAr: 'لا يُسمح بالعناوين المحلية أو عناوين IP أو النطاقات الداخلية.',
    };
  }
  const labels = cleaned.split('.');
  const tld = labels[labels.length - 1] || '';
  if (!FQDN_RE.test(cleaned) || !TLD_RE.test(tld) || labels.length < 2) {
    return {
      valid: false,
      normalizedDomain: cleaned,
      reasonCode: 'INVALID_FQDN',
      messageEn: 'Enter a valid FQDN (e.g., erp.schoolname.edu.ye).',
      messageAr: 'أدخل اسم نطاق مؤهل بالكامل وصالح (مثال: erp.schoolname.edu.ye).',
    };
  }
  const token =
    verificationToken ||
    `sec-verify-${cleaned.replace(/[^a-z0-9]/g, '').slice(0, 12)}-${cleaned.length}x9f`;
  return {
    valid: true,
    normalizedDomain: cleaned,
    reasonCode: 'OK',
    messageEn: 'Valid custom domain FQDN. Configure CNAME and _sec-verify TXT records below.',
    messageAr: 'نطاق مخصص صالح. يرجى إعداد سجل CNAME وسجل التحقق TXT (_sec-verify) أدناه.',
    dnsPreview: {
      cnameHost: cleaned,
      cnameTarget: PLATFORM_CNAME_TARGET,
      txtHost: `_sec-verify.${cleaned}`,
      txtValue: token,
    },
  };
}

export interface ExternalDbValidationResult {
  valid: boolean;
  errorEn?: string;
  errorAr?: string;
}

export function validateExternalDbHostConfig(cfg: {
  db_host: string;
  db_port: number;
  db_name: string;
  db_user: string;
  db_password?: string;
  db_ssl_mode: string;
}): ExternalDbValidationResult {
  const host = (cfg.db_host || '').trim().toLowerCase();
  if (!host || host.length < 3) {
    return {
      valid: false,
      errorEn: 'External PostgreSQL host is required.',
      errorAr: 'عنوان خادم PostgreSQL الخارجي مطلوب.',
    };
  }
  if (
    host === 'localhost' ||
    host === '127.0.0.1' ||
    host === '0.0.0.0' ||
    host === '::1' ||
    host === '169.254.169.254' ||
    host.startsWith('10.') ||
    host.startsWith('192.168.') ||
    /^172\.(1[6-9]|2\d|3[0-1])\./.test(host) ||
    /^100\.(6[4-9]|[7-9]\d|1[0-1]\d|12[0-7])\./.test(host) ||
    PRIVATE_HOST_SUFFIXES.some((s) => host.endsWith(s))
  ) {
    return {
      valid: false,
      errorEn:
        'SSRF Protection: loopback, RFC1918 private, link-local, metadata, and internal hosts are blocked.',
      errorAr:
        'حماية SSRF: يُمنع استخدام عناوين الشبكة المحلية أو الخاصة أو الداخلية.',
    };
  }
  if (!Number.isInteger(cfg.db_port) || cfg.db_port < 1 || cfg.db_port > 65535) {
    return {
      valid: false,
      errorEn: 'Database port must be between 1 and 65535.',
      errorAr: 'يجب أن يكون رقم المنفذ بين 1 و 65535.',
    };
  }
  if (!/^[A-Za-z_][A-Za-z0-9_-]{1,99}$/.test((cfg.db_name || '').trim())) {
    return {
      valid: false,
      errorEn: 'Database name must be a valid PostgreSQL identifier.',
      errorAr: 'يجب أن يكون اسم قاعدة البيانات معرف PostgreSQL صالحاً.',
    };
  }
  if (!/^[A-Za-z_][A-Za-z0-9_-]{1,99}$/.test((cfg.db_user || '').trim())) {
    return {
      valid: false,
      errorEn: 'Database user must be a valid PostgreSQL identifier.',
      errorAr: 'يجب أن يكون اسم مستخدم قاعدة البيانات صالحاً.',
    };
  }
  if (cfg.db_ssl_mode !== 'require' && cfg.db_ssl_mode !== 'verify-full') {
    return {
      valid: false,
      errorEn: 'External PostgreSQL requires TLS mode "require" or "verify-full".',
      errorAr: 'يتطلب خادم PostgreSQL الخارجي تشفير TLS بوضع require أو verify-full.',
    };
  }
  return { valid: true };
}

// ------------------------------------------------------------------
// 4. Single-Flight Checkout ActionButton Locking Guard
// ------------------------------------------------------------------
export interface CheckoutFlightResult<T> {
  accepted: boolean;
  idempotencyKey: string | null;
  value?: T;
}

export function createCheckoutFlightGuard(options?: {
  cooldownMs?: number;
  now?: () => number;
}) {
  const controller = createSingleFlightController({
    cooldownMs: options?.cooldownMs ?? 350,
    nowFn: options?.now,
  });
  const issuedKeys: string[] = [];

  return {
    isLocked(): boolean {
      return controller.isBusy();
    },
    getIssuedIdempotencyKeys(): string[] {
      return [...issuedKeys];
    },
    async submitCheckout<T>(
      handler: (ctx: SingleFlightContext) => Promise<T> | T,
    ): Promise<CheckoutFlightResult<T>> {
      const result = await controller.run(
        async (ctx) => {
          const key = ctx.idempotencyKey || generateUuidV4();
          issuedKeys.push(key);
          return handler({ ...ctx, idempotencyKey: key });
        },
        { method: 'POST' },
      );
      if (!result.executed) {
        return { accepted: false, idempotencyKey: null };
      }
      return {
        accepted: true,
        idempotencyKey: result.idempotencyKey,
        value: result.value,
      };
    },
  };
}

// ------------------------------------------------------------------
// 5. Usage Metering & Super Admin Commercial Analytics
// ------------------------------------------------------------------
export interface UsageMeterItem {
  key: 'students' | 'teachers' | 'storage' | 'ai_tokens';
  labelEn: string;
  labelAr: string;
  used: number;
  quota: number;
  unitEn: string;
  unitAr: string;
  percent: number;
  severity: 'normal' | 'warning' | 'exceeded';
}

export function buildUsageMeterItems(
  sub: Pick<
    TenantSubscriptionRecord,
    'active_students' | 'active_teachers' | 'storage_used_mb' | 'ai_tokens_used' | 'custom_overrides'
  >,
  plan: Pick<
    SaasPlanRecord,
    'included_students' | 'included_teachers' | 'storage_quota_mb' | 'ai_token_quota'
  >,
): UsageMeterItem[] {
  const studentsQuota = sub.custom_overrides.included_students ?? plan.included_students;
  const teachersQuota = sub.custom_overrides.included_teachers ?? plan.included_teachers;

  const mk = (
    key: UsageMeterItem['key'],
    labelEn: string,
    labelAr: string,
    used: number,
    quota: number,
    unitEn: string,
    unitAr: string,
  ): UsageMeterItem => {
    const pct = quota > 0 ? Math.min(100, Math.round((used / quota) * 100)) : used > 0 ? 100 : 0;
    const rawPct = quota > 0 ? (used / quota) * 100 : used > 0 ? 100 : 0;
    const severity: UsageMeterItem['severity'] =
      rawPct >= 100 ? 'exceeded' : rawPct >= 80 ? 'warning' : 'normal';
    return { key, labelEn, labelAr, used, quota, unitEn, unitAr, percent: pct, severity };
  };

  return [
    mk('students', 'Active Students', 'الطلاب النشطون', sub.active_students, studentsQuota, 'seats', 'مقعد'),
    mk('teachers', 'Teachers & Staff', 'المعلمون والكادر', sub.active_teachers, teachersQuota, 'seats', 'مقعد'),
    mk('storage', 'Cloud Storage', 'مساحة التخزين', sub.storage_used_mb, plan.storage_quota_mb, 'MB', 'م.ب'),
    mk('ai_tokens', 'AI Copilot Tokens', 'رموز الذكاء الاصطناعي', sub.ai_tokens_used, plan.ai_token_quota, 'tokens', 'رمز'),
  ];
}

export interface PlatformCommercialAnalytics {
  mrrUsd: number;
  arrUsd: number;
  totalActiveStudents: number;
  totalActiveTeachers: number;
  activeTenants: number;
  pastDueOrGraceTenants: number;
}

export function computePlatformCommercialAnalytics(
  subscriptions: TenantSubscriptionRecord[],
  plans: SaasPlanRecord[],
): PlatformCommercialAnalytics {
  const planMap = new Map(plans.map((p) => [p.code, p]));
  let mrrUsd = 0;
  let totalActiveStudents = 0;
  let totalActiveTeachers = 0;
  let activeTenants = 0;
  let pastDueOrGraceTenants = 0;

  for (const sub of subscriptions) {
    totalActiveStudents += sub.active_students;
    totalActiveTeachers += sub.active_teachers;
    if (sub.status === 'ACTIVE' || sub.status === 'TRIALING') {
      activeTenants += 1;
    }
    if (sub.status === 'PAST_DUE' || sub.status === 'READ_ONLY_GRACE') {
      pastDueOrGraceTenants += 1;
    }
    if (sub.status === 'CANCELLED' || sub.status === 'SUSPENDED') continue;

    const plan = planMap.get(sub.plan_code);
    if (!plan) continue;
    const quote = calculatePlanAndOverageQuote({
      plan,
      activeStudents: sub.active_students,
      activeTeachers: sub.active_teachers,
      vatRatePercent: 0,
    });
    const monthlyDivisor =
      plan.billing_cycle === 'ANNUAL' ? 12 : plan.billing_cycle === 'TERM' ? 4 : 1;
    mrrUsd += quote.taxable_subtotal / monthlyDivisor;
  }

  const roundedMrr = roundMoney2(mrrUsd);
  return {
    mrrUsd: roundedMrr,
    arrUsd: roundMoney2(roundedMrr * 12),
    totalActiveStudents,
    totalActiveTeachers,
    activeTenants,
    pastDueOrGraceTenants,
  };
}

// ------------------------------------------------------------------
// 6. Seed Catalogs Matching Phase E10.1–E10.3 Migrations
// ------------------------------------------------------------------
export const INITIAL_SAAS_PLANS: SaasPlanRecord[] = [
  {
    id: 'plan-starter',
    code: 'STARTER',
    name_en: 'Starter School Cloud',
    name_ar: 'الباقة الأساسية للمدارس',
    description_en: 'Core SIS, Admissions, Attendance, Finance, and Parent Portal for growing schools.',
    description_ar: 'النظام الأساسي لشؤون الطلاب والقبول والحضور والمالية وبوابة أولياء الأمور للمدارس الناشئة.',
    billing_cycle: 'MONTHLY',
    currency_code: 'USD',
    base_price: 99,
    price_per_student: 0,
    price_per_teacher: 0,
    included_students: 250,
    included_teachers: 25,
    allow_overage_billing: false,
    storage_quota_mb: 5120,
    ai_token_quota: 100000,
    trial_days: 14,
    allow_external_db: false,
    allow_custom_domain: false,
    hide_platform_branding: false,
    sector_scope: 'PRIVATE',
    is_active: true,
  },
  {
    id: 'plan-growth',
    code: 'GROWTH',
    name_en: 'Growth Campus & LMS',
    name_ar: 'باقة النمو والتعليم الإلكتروني',
    description_en: 'Full ERP + LMS, Live Classrooms, Custom Domain, AI Copilot, and metered overage scaling.',
    description_ar: 'نظام ERP متكامل مع التعليم الإلكتروني والفصول المباشرة والنطاق المخصص والمساعد الذكي والتوسع المرن.',
    billing_cycle: 'MONTHLY',
    currency_code: 'USD',
    base_price: 249,
    price_per_student: 0.5,
    price_per_teacher: 2.0,
    included_students: 1000,
    included_teachers: 100,
    allow_overage_billing: true,
    storage_quota_mb: 25600,
    ai_token_quota: 2000000,
    trial_days: 14,
    allow_external_db: false,
    allow_custom_domain: true,
    hide_platform_branding: true,
    sector_scope: 'BOTH',
    is_active: true,
  },
  {
    id: 'plan-enterprise',
    code: 'ENTERPRISE',
    name_en: 'Enterprise Sovereign Cloud',
    name_ar: 'باقة المؤسسات والسحابة السيادية',
    description_en: 'Dedicated External PostgreSQL DB support, full white-label branding, custom domains, unlimited scaling.',
    description_ar: 'دعم قواعد بيانات PostgreSQL الخارجية المستقلة، العلامة البيضاء الكاملة، النطاقات المخصصة، وتوسع مؤسسي شامل.',
    billing_cycle: 'ANNUAL',
    currency_code: 'USD',
    base_price: 5990,
    price_per_student: 0.35,
    price_per_teacher: 1.5,
    included_students: 5000,
    included_teachers: 400,
    allow_overage_billing: true,
    storage_quota_mb: 102400,
    ai_token_quota: 20000000,
    trial_days: 30,
    allow_external_db: true,
    allow_custom_domain: true,
    hide_platform_branding: true,
    sector_scope: 'BOTH',
    is_active: true,
  },
  {
    id: 'plan-public-ministry',
    code: 'PUBLIC_MINISTRY',
    name_en: 'Public Sector & Ministry Edition',
    name_ar: 'إصدار المدارس الحكومية والوزارات',
    description_en: 'Tailored for public schools & directorates with civil-service HR, catchment zoning, and sovereign DB hosting.',
    description_ar: 'مخصص للمدارس الحكومية ومكاتب التربية مع شؤون الموظفين الحكوميين والتوزيع الجغرافي والاستضافة السيادية.',
    billing_cycle: 'TERM',
    currency_code: 'USD',
    base_price: 450,
    price_per_student: 0.1,
    price_per_teacher: 0.5,
    included_students: 2000,
    included_teachers: 150,
    allow_overage_billing: true,
    storage_quota_mb: 51200,
    ai_token_quota: 5000000,
    trial_days: 30,
    allow_external_db: true,
    allow_custom_domain: true,
    hide_platform_branding: true,
    sector_scope: 'PUBLIC',
    is_active: true,
  },
];

export const INITIAL_SAAS_COUPONS: SaasCouponRecord[] = [
  {
    id: 'cpn-launch20',
    code: 'LAUNCH20',
    name_en: '20% Academic Launch Promo',
    name_ar: 'خصم إطلاق العام الدراسي 20%',
    discount_type: 'PERCENT',
    discount_value: 20,
    currency_code: 'USD',
    max_redemptions: 100,
    redemptions_count: 14,
    valid_until: '2027-09-01',
    is_active: true,
  },
  {
    id: 'cpn-ministry50',
    code: 'MINISTRY50',
    name_en: 'Public School Grant ($50 Off)',
    name_ar: 'منحة المدارس الحكومية (خصم 50 دولار)',
    discount_type: 'FIXED',
    discount_value: 50,
    currency_code: 'USD',
    max_redemptions: 50,
    redemptions_count: 6,
    valid_until: '2027-12-31',
    is_active: true,
  },
];

export const INITIAL_TENANT_SUBSCRIPTIONS: TenantSubscriptionRecord[] = [
  {
    id: 'sub-future-ye',
    tenant_id: 't-future-academy',
    tenant_slug: 'future-academy-ye',
    tenant_name_en: 'Future Model Academy',
    tenant_name_ar: 'أكاديمية المستقبل النموذجية',
    sector: 'PRIVATE',
    plan_code: 'ENTERPRISE',
    status: 'ACTIVE',
    auto_renew: true,
    current_period_start: '2026-09-01',
    current_period_end: '2027-09-01',
    grace_ends_at: null,
    active_students: 1840,
    active_teachers: 142,
    storage_used_mb: 34200,
    ai_tokens_used: 4820000,
    coupon_code: null,
    custom_overrides: {},
  },
  {
    id: 'sub-alnoor',
    tenant_id: 't-alnoor',
    tenant_slug: 'alnoor-academy',
    tenant_name_en: 'Al-Noor International Academy',
    tenant_name_ar: 'أكاديمية النور الدولية',
    sector: 'PRIVATE',
    plan_code: 'GROWTH',
    status: 'PAST_DUE',
    auto_renew: true,
    current_period_start: '2026-11-27',
    current_period_end: '2026-12-27',
    grace_ends_at: '2027-01-03',
    active_students: 1085,
    active_teachers: 94,
    storage_used_mb: 19400,
    ai_tokens_used: 1620000,
    coupon_code: 'LAUNCH20',
    custom_overrides: {},
  },
  {
    id: 'sub-sanaa-pub',
    tenant_id: 't-sanaa-public',
    tenant_slug: 'sanaa-public-01',
    tenant_name_en: 'Sanaa Public Secondary School 01',
    tenant_name_ar: 'مدرسة صنعاء الثانوية الحكومية 01',
    sector: 'PUBLIC',
    plan_code: 'PUBLIC_MINISTRY',
    status: 'ACTIVE',
    auto_renew: true,
    current_period_start: '2026-09-01',
    current_period_end: '2027-01-01',
    grace_ends_at: null,
    active_students: 1620,
    active_teachers: 118,
    storage_used_mb: 14800,
    ai_tokens_used: 1120000,
    coupon_code: 'MINISTRY50',
    custom_overrides: {},
  },
];

export const INITIAL_SAAS_INVOICES: SaasInvoiceRecord[] = [
  {
    id: 'inv-saas-2026-1201',
    invoice_number: 'SEC-INV-202612-A19F4B',
    tenant_id: 't-future-academy',
    tenant_slug: 'future-academy-ye',
    tenant_name_en: 'Future Model Academy',
    tenant_name_ar: 'أكاديمية المستقبل النموذجية',
    plan_code: 'ENTERPRISE',
    issued_at: '2026-12-01',
    due_date: '2026-12-15',
    currency_code: 'USD',
    subtotal: 5990,
    discount_amount: 0,
    vat_amount: 898.5,
    total_amount: 6888.5,
    amount_paid: 6888.5,
    status: 'PAID',
    qr_digest: 'ZATCA-TLV-SHA256-9F8A21C04E7B',
  },
  {
    id: 'inv-saas-2026-1202',
    invoice_number: 'SEC-INV-202612-B72D1E',
    tenant_id: 't-alnoor',
    tenant_slug: 'alnoor-academy',
    tenant_name_en: 'Al-Noor International Academy',
    tenant_name_ar: 'أكاديمية النور الدولية',
    plan_code: 'GROWTH',
    issued_at: '2026-12-10',
    due_date: '2026-12-24',
    currency_code: 'USD',
    subtotal: 291.5,
    discount_amount: 58.3,
    vat_amount: 34.98,
    total_amount: 268.18,
    amount_paid: 0,
    status: 'OVERDUE',
    qr_digest: 'ZATCA-TLV-SHA256-3D4C88E91A02',
  },
];

export const INITIAL_BANK_SLIP_APPROVALS: BankSlipApprovalRecord[] = [
  {
    payment_id: 'pay-slip-9001',
    invoice_id: 'inv-saas-2026-1202',
    invoice_number: 'SEC-INV-202612-B72D1E',
    tenant_slug: 'alnoor-academy',
    tenant_name_en: 'Al-Noor International Academy',
    tenant_name_ar: 'أكاديمية النور الدولية',
    amount: 268.18,
    currency_code: 'USD',
    bank_reference: 'KUR-SAAS-882419',
    slip_filename: 'kuraimi_wire_alnoor_dec2026.pdf',
    submitted_at: '2026-12-26 14:20',
    status: 'PENDING_VERIFICATION',
  },
];

export const INITIAL_PLATFORM_GATEWAYS: PaymentGatewayRecord[] = [
  {
    id: 'pg-stripe',
    provider: 'STRIPE',
    adapter_type: 'STRIPE',
    display_name_en: 'Stripe Global Cards',
    display_name_ar: 'سترايب للبطاقات العالمية',
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ['USD', 'SAR'],
    public_config: { publishable_key_hint: 'pk_test_sec_****9102' },
    has_credentials: true,
    last_test_status: 'PASSED',
  },
  {
    id: 'pg-paytabs',
    provider: 'PAYTABS',
    adapter_type: 'REGIONAL_CARD',
    display_name_en: 'PayTabs MENA (Mada / Visa / MC)',
    display_name_ar: 'باي تابس الإقليمية (مدى / فيزا)',
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ['USD', 'SAR', 'YER'],
    public_config: { profile_id: 'PT-YE-44012' },
    has_credentials: true,
    last_test_status: 'PASSED',
  },
  {
    id: 'pg-jawali',
    provider: 'JAWALI',
    adapter_type: 'MOBILE_WALLET',
    display_name_en: 'Jawali Mobile Wallet',
    display_name_ar: 'محفظة جوالي الإلكترونية',
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ['YER', 'SAR'],
    public_config: { merchant_code: 'SEC-JWL-001' },
    has_credentials: true,
    last_test_status: 'PASSED',
  },
  {
    id: 'pg-bank',
    provider: 'BANK_TRANSFER',
    adapter_type: 'BANK_TRANSFER',
    display_name_en: 'Bank Wire / Al-Kuraimi Slip',
    display_name_ar: 'تحويل بنكي / إشعار الكريمي',
    is_enabled: true,
    is_sandbox: false,
    supported_currencies: ['USD', 'SAR', 'YER'],
    public_config: {
      bank_name: 'Al-Kuraimi Islamic Microfinance Bank',
      iban: 'YE18KURI0000123456789012',
      account_holder: 'School Education Cloud LLC',
    },
    has_credentials: true,
    last_test_status: 'PASSED',
  },
];

export const INITIAL_TENANT_GATEWAYS: PaymentGatewayRecord[] = [
  {
    id: 'tg-stripe',
    provider: 'STRIPE',
    adapter_type: 'STRIPE',
    display_name_en: 'Online Card (Stripe / PayTabs)',
    display_name_ar: 'البطاقات البنكية (سترايب / باي تابس)',
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ['USD', 'SAR', 'YER'],
    supported_purposes: [
      'STUDENT_INVOICE',
      'INSTALLMENT',
      'CANTEEN_WALLET',
      'REMOTE_EXAM',
      'REGISTRATION_FEE',
    ],
    gl_clearing_account_code: '1103',
    public_config: { publishable_key_hint: 'pk_test_school_****4021' },
    has_credentials: true,
    last_test_status: 'PASSED',
  },
  {
    id: 'tg-jawali',
    provider: 'JAWALI',
    adapter_type: 'MOBILE_WALLET',
    display_name_en: 'Jawali Wallet',
    display_name_ar: 'محفظة جوالي',
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ['YER', 'SAR'],
    supported_purposes: ['INSTALLMENT', 'CANTEEN_WALLET', 'REMOTE_EXAM', 'REGISTRATION_FEE'],
    gl_clearing_account_code: '1104',
    public_config: { merchant_code: 'SCH-JWL-774' },
    has_credentials: true,
    last_test_status: 'PASSED',
  },
  {
    id: 'tg-floosak',
    provider: 'FLOOSAK',
    adapter_type: 'MOBILE_WALLET',
    display_name_en: 'Floosak Mobile Wallet',
    display_name_ar: 'محفظة فلوسك',
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ['YER'],
    supported_purposes: ['INSTALLMENT', 'CANTEEN_WALLET', 'REGISTRATION_FEE'],
    gl_clearing_account_code: '1104',
    public_config: { merchant_code: 'SCH-FLK-309' },
    has_credentials: true,
    last_test_status: 'UNTESTED',
  },
  {
    id: 'tg-onecash',
    provider: 'ONECASH',
    adapter_type: 'MOBILE_WALLET',
    display_name_en: 'OneCash Wallet',
    display_name_ar: 'محفظة ون كاش (OneCash)',
    is_enabled: false,
    is_sandbox: true,
    supported_currencies: ['YER', 'SAR'],
    supported_purposes: ['INSTALLMENT', 'CANTEEN_WALLET'],
    gl_clearing_account_code: '1104',
    public_config: { merchant_code: 'SCH-ONE-118' },
    has_credentials: false,
    last_test_status: 'UNTESTED',
  },
  {
    id: 'tg-bank',
    provider: 'BANK_TRANSFER',
    adapter_type: 'BANK_TRANSFER',
    display_name_en: 'Bank Transfer & Slip Upload',
    display_name_ar: 'تحويل بنكي وإرفاق الإشعار',
    is_enabled: true,
    is_sandbox: false,
    supported_currencies: ['YER', 'SAR', 'USD'],
    supported_purposes: ['STUDENT_INVOICE', 'INSTALLMENT', 'REGISTRATION_FEE'],
    gl_clearing_account_code: '1102',
    public_config: {
      bank_name: 'Al-Kuraimi Islamic Bank',
      account_number: '3019-448820-1',
      instructions: 'Include student admission number in transfer memo.',
    },
    has_credentials: true,
    last_test_status: 'PASSED',
  },
  {
    id: 'tg-cash',
    provider: 'CASH',
    adapter_type: 'CASH',
    display_name_en: 'Cashier Desk / Cheque',
    display_name_ar: 'الصندوق النقدي / شيكات',
    is_enabled: true,
    is_sandbox: false,
    supported_currencies: ['YER', 'SAR', 'USD'],
    supported_purposes: ['STUDENT_INVOICE', 'INSTALLMENT', 'CANTEEN_WALLET', 'REGISTRATION_FEE'],
    gl_clearing_account_code: '1101',
    public_config: { desk_hours: 'Sun–Thu 07:30–13:30' },
    has_credentials: true,
    last_test_status: 'PASSED',
  },
];

export const INITIAL_STAFF_PAYOUT_METHOD: StaffPayoutMethodRecord = {
  staff_id: 'staff-omar-stem',
  staff_name_en: 'Omar Bawazir',
  staff_name_ar: 'أ. عمر باوزير',
  payout_method: 'BANK_WPS',
  account_holder_name: 'Omar Salem Bawazir',
  currency_code: 'YER',
  bank_code: 'KURIYEAA',
  bank_name: 'Al-Kuraimi Islamic Bank',
  iban: 'YE18KURI0000441122334455',
  account_number: '441122334455',
  wallet_provider: 'JAWALI',
  wallet_number: '+967771223344',
  national_id: '01019944221',
  is_verified: true,
  updated_at: '2026-12-20',
};

export const INITIAL_STAFF_PAYSLIPS: StaffPayslipRecord[] = [
  {
    id: 'ps-2026-12',
    period_label_en: 'December 2026',
    period_label_ar: 'ديسمبر 2026',
    gross_salary: 320000,
    allowances: 45000,
    deductions: 15000,
    net_salary: 350000,
    currency_code: 'YER',
    disbursement_channel: 'BANK_WPS',
    status: 'PAID',
    paid_at: '2026-12-25',
  },
  {
    id: 'ps-2026-11',
    period_label_en: 'November 2026',
    period_label_ar: 'نوفمبر 2026',
    gross_salary: 320000,
    allowances: 45000,
    deductions: 12000,
    net_salary: 353000,
    currency_code: 'YER',
    disbursement_channel: 'BANK_WPS',
    status: 'PAID',
    paid_at: '2026-11-25',
  },
  {
    id: 'ps-2026-10',
    period_label_en: 'October 2026',
    period_label_ar: 'أكتوبر 2026',
    gross_salary: 320000,
    allowances: 35000,
    deductions: 10000,
    net_salary: 345000,
    currency_code: 'YER',
    disbursement_channel: 'MOBILE_WALLET',
    status: 'PAID',
    paid_at: '2026-10-25',
  },
];
