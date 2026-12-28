import { clientApiFetch } from "./api";
import type {
  InstitutionTypeCatalogItem,
  SectorCatalogItem,
  SectorInstitutionPolicy,
} from "./institutionTerms";

export type NextSaasBillingCycle = "MONTHLY" | "ANNUAL" | "TERM";
export type NextSaasSectorScope = "PRIVATE" | "PUBLIC" | "NON_PROFIT" | "BOTH" | "ALL";
export type NextSubscriptionStatus =
  | "TRIALING"
  | "ACTIVE"
  | "PAST_DUE"
  | "READ_ONLY_GRACE"
  | "SUSPENDED"
  | "CANCELLED";
export type NextDbHostingMode = "MANAGED_CLUSTER" | "EXTERNAL_POSTGRES";
export type NextCustomDomainStatus =
  | "NOT_CONFIGURED"
  | "PENDING_DNS"
  | "DNS_VERIFIED"
  | "TLS_ACTIVE"
  | "FAILED";
export type NextPaymentAdapterType =
  | "STRIPE"
  | "REGIONAL_CARD"
  | "MOBILE_WALLET"
  | "BANK_TRANSFER"
  | "CASH"
  | "CHEQUE";
export type NextStudentPaymentPurpose =
  | "STUDENT_INVOICE"
  | "INSTALLMENT"
  | "CANTEEN_WALLET"
  | "REMOTE_EXAM"
  | "REGISTRATION_FEE";
export type NextStaffPayoutMethodType =
  | "BANK_WPS"
  | "MOBILE_WALLET"
  | "CASH_VOUCHER"
  | "CHEQUE";

export const NEXT_PLATFORM_BASE_DOMAIN = "edu-ye.online";
export const NEXT_PLATFORM_CNAME_TARGET = "cname.edu-ye.online";

export interface NextSaasPlan {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  description_en: string;
  description_ar: string;
  billing_cycle: NextSaasBillingCycle;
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
  sector_scope: NextSaasSectorScope;
  is_active: boolean;
}

export interface NextSaasCoupon {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  discount_type: "PERCENT" | "FIXED";
  discount_value: number;
  currency_code: string;
  max_redemptions: number | null;
  redemptions_count: number;
  valid_until: string | null;
  is_active: boolean;
}

export interface NextTenantSubscription {
  id: string;
  tenant_id: string;
  tenant_slug: string;
  tenant_name_en: string;
  tenant_name_ar: string;
  sector: "PRIVATE" | "PUBLIC" | "NON_PROFIT";
  plan_code: string;
  status: NextSubscriptionStatus;
  auto_renew: boolean;
  current_period_start: string;
  current_period_end: string;
  grace_ends_at: string | null;
  active_students: number;
  active_teachers: number;
  storage_used_mb: number;
  ai_tokens_used: number;
  coupon_code: string | null;
}

export interface NextSaasInvoice {
  id: string;
  invoice_number: string;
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
  status: "DRAFT" | "ISSUED" | "PARTIALLY_PAID" | "PAID" | "OVERDUE" | "VOID";
  qr_digest: string;
}

export interface NextPaymentGateway {
  id: string;
  provider: string;
  adapter_type: NextPaymentAdapterType;
  category?: string;
  settlement_flow?: string;
  accent_color?: string;
  display_name_en: string;
  display_name_ar: string;
  is_enabled: boolean;
  is_sandbox: boolean;
  supported_currencies: string[];
  supported_purposes?: NextStudentPaymentPurpose[];
  gl_clearing_account_code?: string;
  public_config_json: Record<string, string>;
  webhook_url_path?: string;
  has_credentials: boolean;
  has_secret?: boolean;
  secret_masked?: string | null;
  masked_secrets?: Record<string, string>;
  configured_secret_keys?: string[];
}

export interface NextBankSlipApproval {
  payment_id: string;
  invoice_id: string;
  invoice_number: string;
  tenant_slug: string;
  tenant_name_en: string;
  tenant_name_ar: string;
  amount: number;
  currency_code: string;
  payment_method?: string;
  gateway_provider?: string;
  provider_name_ar?: string | null;
  provider_name_en?: string | null;
  bank_reference: string;
  payer_phone_or_account?: string | null;
  proof_attachment_url?: string | null;
  slip_filename: string;
  submitted_at?: string;
  created_at?: string;
  verification_status?: "PENDING_VERIFICATION" | "VERIFIED" | "REJECTED";
  status: "PENDING_VERIFICATION" | "VERIFIED" | "REJECTED" | "PENDING" | "COMPLETED" | "FAILED";
  notes?: string | null;
}

export interface NextCustomDomainState {
  tenant_slug: string;
  fallback_url: string;
  custom_domain: string | null;
  status: NextCustomDomainStatus;
  cname_host: string;
  cname_target: string;
  txt_host: string;
  txt_value: string;
  last_checked_at: string | null;
}

export interface NextExternalDbState {
  hosting_mode: NextDbHostingMode;
  db_host: string;
  db_port: number;
  db_name: string;
  db_user: string;
  db_ssl_mode: "require" | "verify-full";
  has_ca_cert: boolean;
  pool_size: number;
  max_overflow: number;
  statement_cache_size: 0;
  last_probe_ok: boolean;
  last_probe_pg_version?: string;
}

export interface NextStaffPayoutMethod {
  staff_id: string;
  payout_method: NextStaffPayoutMethodType;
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
}

export const NEXT_SEED_SAAS_PLANS: NextSaasPlan[] = [
  {
    id: "plan-starter",
    code: "STARTER",
    name_en: "Starter School Cloud",
    name_ar: "الباقة الأساسية للمدارس",
    description_en: "Core SIS, Admissions, Attendance, Finance, and Parent Portal for growing schools.",
    description_ar: "النظام الأساسي لشؤون الطلاب والقبول والحضور والمالية وبوابة أولياء الأمور.",
    billing_cycle: "MONTHLY",
    currency_code: "USD",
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
    sector_scope: "PRIVATE",
    is_active: true,
  },
  {
    id: "plan-growth",
    code: "GROWTH",
    name_en: "Growth Campus & LMS",
    name_ar: "باقة النمو والتعليم الإلكتروني",
    description_en: "Full ERP + LMS, Live Classrooms, Custom Domain, AI Copilot, and metered overage scaling.",
    description_ar: "نظام ERP متكامل مع التعليم الإلكتروني والنطاق المخصص والمساعد الذكي والتوسع المرن.",
    billing_cycle: "MONTHLY",
    currency_code: "USD",
    base_price: 249,
    price_per_student: 0.5,
    price_per_teacher: 2,
    included_students: 1000,
    included_teachers: 100,
    allow_overage_billing: true,
    storage_quota_mb: 25600,
    ai_token_quota: 2000000,
    trial_days: 14,
    allow_external_db: false,
    allow_custom_domain: true,
    hide_platform_branding: true,
    sector_scope: "BOTH",
    is_active: true,
  },
  {
    id: "plan-enterprise",
    code: "ENTERPRISE",
    name_en: "Enterprise Sovereign Cloud",
    name_ar: "باقة المؤسسات والسحابة السيادية",
    description_en: "Dedicated External PostgreSQL DB support, white-label branding, custom domains, unlimited scaling.",
    description_ar: "دعم قواعد بيانات PostgreSQL الخارجية المستقلة، العلامة البيضاء الكاملة، والنطاقات المخصصة.",
    billing_cycle: "ANNUAL",
    currency_code: "USD",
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
    sector_scope: "BOTH",
    is_active: true,
  },
  {
    id: "plan-public-ministry",
    code: "PUBLIC_MINISTRY",
    name_en: "Public Sector & Ministry Edition",
    name_ar: "إصدار المدارس الحكومية والوزارات",
    description_en: "Tailored for public schools & directorates with civil-service HR, zoning, and sovereign DB hosting.",
    description_ar: "مخصص للمدارس الحكومية ومكاتب التربية مع شؤون الموظفين والتوزيع الجغرافي والاستضافة السيادية.",
    billing_cycle: "TERM",
    currency_code: "USD",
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
    sector_scope: "PUBLIC",
    is_active: true,
  },
];

const NEXT_RESERVED_SLUGS = new Set([
  "www", "api", "meet", "admin", "mail", "static", "cdn", "app", "auth",
  "billing", "control", "dashboard", "db", "demo", "dev", "docs", "erp",
  "login", "media", "platform", "portal", "public", "register", "signup",
  "status", "super-admin", "superadmin", "support", "system", "test",
]);
const NEXT_SLUG_RE = /^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$/;
const NEXT_FQDN_RE =
  /^(?=.{4,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$/;

export function validateNextSlugLocal(rawSlug: string): {
  slug: string;
  available: boolean;
  preview_url: string;
  reason?: string;
} {
  const slug = (rawSlug || "").trim().toLowerCase();
  const preview_url = `https://${slug || "your-school"}.${NEXT_PLATFORM_BASE_DOMAIN}`;
  if (slug.length < 3 || slug.length > 63) {
    return { slug, available: false, preview_url, reason: "Slug must be 3–63 characters." };
  }
  if (slug.startsWith("xn--") || slug.includes("--") || !NEXT_SLUG_RE.test(slug)) {
    return { slug, available: false, preview_url, reason: "Use lowercase letters, numbers, and single hyphens." };
  }
  if (NEXT_RESERVED_SLUGS.has(slug)) {
    return { slug, available: false, preview_url, reason: `Subdomain '${slug}' is reserved.` };
  }
  return { slug, available: true, preview_url };
}

export function validateNextCustomDomain(rawDomain: string): {
  valid: boolean;
  domain: string;
  error?: string;
  cnameTarget: string;
  txtHost: string;
  txtValue: string;
} {
  let cleaned = (rawDomain || "").trim().toLowerCase();
  cleaned = cleaned.replace(/^https?:\/\//, "").replace(/\/+$/, "").replace(/\.+$/, "");
  if (!cleaned) {
    return { valid: false, domain: "", error: "Domain is required.", cnameTarget: NEXT_PLATFORM_CNAME_TARGET, txtHost: "", txtValue: "" };
  }
  if (cleaned === NEXT_PLATFORM_BASE_DOMAIN || cleaned.endsWith(`.${NEXT_PLATFORM_BASE_DOMAIN}`)) {
    return {
      valid: false,
      domain: cleaned,
      error: `Cannot use ${NEXT_PLATFORM_BASE_DOMAIN} as a custom domain.`,
      cnameTarget: NEXT_PLATFORM_CNAME_TARGET,
      txtHost: "",
      txtValue: "",
    };
  }
  if (!NEXT_FQDN_RE.test(cleaned) || cleaned.endsWith(".local") || cleaned.endsWith(".internal")) {
    return {
      valid: false,
      domain: cleaned,
      error: "Enter a valid public FQDN (e.g., erp.schoolname.edu.ye).",
      cnameTarget: NEXT_PLATFORM_CNAME_TARGET,
      txtHost: "",
      txtValue: "",
    };
  }
  return {
    valid: true,
    domain: cleaned,
    cnameTarget: NEXT_PLATFORM_CNAME_TARGET,
    txtHost: `_sec-verify.${cleaned}`,
    txtValue: `sec-verify-${cleaned.replace(/[^a-z0-9]/g, "").slice(0, 12)}-e10`,
  };
}

// ------------------------------------------------------------------
// Public Tenant Self-Registration APIs (Phase E10.2)
// ------------------------------------------------------------------
export interface NextPublicOnboardingCatalogResponse {
  plans: NextSaasPlan[];
  require_otp: boolean;
  institution_types: InstitutionTypeCatalogItem[];
  sectors?: SectorCatalogItem[];
  policy_matrix?: Record<string, Record<string, SectorInstitutionPolicy>>;
}

export async function fetchPublicOnboardingCatalogApi(
  locale: "ar" | "en" = "ar",
): Promise<NextPublicOnboardingCatalogResponse> {
  const res = await clientApiFetch<
    NextSaasPlan[] | Partial<NextPublicOnboardingCatalogResponse>
  >("/api/v1/public/onboarding/plans", {
    method: "GET",
    locale,
  });
  if (Array.isArray(res)) {
    return {
      plans: res,
      require_otp: false,
      institution_types: [],
    };
  }
  return {
    plans: Array.isArray(res?.plans) ? res.plans : [],
    require_otp: Boolean(res?.require_otp),
    institution_types: Array.isArray(res?.institution_types) ? res.institution_types : [],
    sectors: Array.isArray(res?.sectors) ? res.sectors : undefined,
    policy_matrix: res?.policy_matrix,
  };
}

export async function checkSchoolSlugApi(slug: string, locale: "ar" | "en" = "ar") {
  return clientApiFetch<{
    slug: string;
    available: boolean;
    live_url?: string;
    suggested_url?: string | null;
    reason?: string;
    message_en?: string;
    message_ar?: string;
  }>(`/api/v1/public/onboarding/check-slug?slug=${encodeURIComponent(slug)}`, {
    method: "GET",
    locale,
  });
}

export async function registerSchoolTenantApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<{
    request_id?: string;
    registration_token: string;
    slug: string;
    institution_type?: string;
    status: string;
    progress_percent?: number;
    current_step?: string;
    otp_required?: boolean;
    celery_task_id?: string | null;
    live_url?: string;
    live_url_preview?: string;
    custom_domain?: string | null;
    dns_instructions?: Record<string, unknown> | null;
    dev_otp_code?: string;
  }>("/api/v1/public/onboarding/register", {
    method: "POST",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function verifySchoolRegistrationOtpApi(
  registrationToken: string,
  otpCode: string,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<{
    registration_token: string;
    status: string;
    progress_percent: number;
    current_step: string;
    live_url?: string;
  }>("/api/v1/public/onboarding/verify", {
    method: "POST",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ registration_token: registrationToken, otp_code: otpCode }),
  });
}

export async function pollSchoolRegistrationStatusApi(
  registrationToken: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<{
    registration_token: string;
    slug: string;
    status: string;
    progress_percent: number;
    current_step: string;
    live_url: string;
    custom_domain?: string | null;
    dns_instructions?: Record<string, string> | null;
  }>(`/api/v1/public/onboarding/status/${encodeURIComponent(registrationToken)}`, {
    method: "GET",
    locale,
  });
}

// ------------------------------------------------------------------
// Super Admin Commercial Billing & Payment Gateway APIs (E10.1 & E10.3)
// ------------------------------------------------------------------
export async function listSuperAdminPlansApi(locale: "ar" | "en" = "ar") {
  return clientApiFetch<{ plans: NextSaasPlan[] }>("/api/v1/super-admin/billing/plans", {
    method: "GET",
    locale,
  });
}

export async function createSuperAdminPlanApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<NextSaasPlan>("/api/v1/super-admin/billing/plans", {
    method: "POST",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function createSuperAdminCouponApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<NextSaasCoupon>("/api/v1/super-admin/billing/coupons", {
    method: "POST",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function assignTenantSubscriptionApi(
  tenantId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/super-admin/billing/tenants/${encodeURIComponent(tenantId)}/subscription`,
    {
      method: "POST",
      locale,
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function upsertPlatformPaymentGatewayApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/super-admin/payment-gateways", {
    method: "PUT",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function verifyPlatformBankSlipApi(
  paymentId: string,
  decision: "VERIFIED" | "REJECTED",
  notes: string,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/super-admin/payment-gateways/bank-slips/${encodeURIComponent(paymentId)}/verify`,
    {
      method: "POST",
      locale,
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ decision, notes }),
    },
  );
}

// ------------------------------------------------------------------
// Tenant Billing, Custom Domain, External DB & Payment Gateways APIs
// ------------------------------------------------------------------
export async function createSaasBillingCheckoutApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/billing/checkout", {
    method: "POST",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function changeTenantPlanApi(
  targetPlanCode: string,
  couponCode: string | null,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/billing/subscription/change-plan", {
    method: "POST",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({
      target_plan_code: targetPlanCode,
      coupon_code: couponCode || undefined,
      auto_renew: true,
    }),
  });
}

export async function setTenantCustomDomainApi(
  customDomain: string,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/tenant/infrastructure/custom-domain", {
    method: "PUT",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ custom_domain: customDomain }),
  });
}

export async function verifyTenantCustomDomainApi(
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>(
    "/api/v1/tenant/infrastructure/custom-domain/verify",
    {
      method: "POST",
      locale,
      headers: { "Idempotency-Key": idempotencyKey },
    },
  );
}

export async function deleteTenantCustomDomainApi(
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/tenant/infrastructure/custom-domain", {
    method: "DELETE",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
  });
}

export async function probeTenantExternalDbApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>(
    "/api/v1/tenant/infrastructure/external-db/probe",
    {
      method: "POST",
      locale,
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function configureTenantExternalDbApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/tenant/infrastructure/external-db", {
    method: "PUT",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function rotateTenantExternalDbApi(
  payload: { db_user: string; db_password: string; ca_cert_pem?: string | null },
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>(
    "/api/v1/tenant/infrastructure/external-db/rotate-credentials",
    {
      method: "POST",
      locale,
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function rollbackTenantExternalDbApi(
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>(
    "/api/v1/tenant/infrastructure/external-db/rollback",
    {
      method: "POST",
      locale,
      headers: { "Idempotency-Key": idempotencyKey },
    },
  );
}

export async function upsertTenantPaymentGatewayApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/finance/payment-gateways", {
    method: "PUT",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

// ------------------------------------------------------------------
// Portal Online Checkout & Teacher Payout Method APIs (Phase E10.3)
// ------------------------------------------------------------------
export async function createStudentOnlineCheckoutApi(
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>("/api/v1/finance/online-checkout", {
    method: "POST",
    locale,
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function upsertStaffPayoutMethodApi(
  staffId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
  locale: "ar" | "en" = "ar",
) {
  return clientApiFetch<Record<string, unknown>>(
    `/api/v1/hr/staff/${encodeURIComponent(staffId)}/payout-method`,
    {
      method: "PUT",
      locale,
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}
