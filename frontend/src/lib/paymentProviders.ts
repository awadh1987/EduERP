/**
 * Canonical Payment Provider Catalog (Frontend mirror of `backend/app/core/payment_providers.py`).
 *
 * Used by:
 *   - Platform Super-Admin Payment Gateways (`/super-admin`)
 *   - Tenant Finance Payment Methods (`TenantPaymentMethodsPanel.tsx`)
 *   - Tenant Billing & Infrastructure (`TenantBillingInfraHub.tsx`)
 *   - Student / Guardian Portal Checkout (`ParentStudentPortal.tsx`)
 */

export type PaymentProviderCategory =
  | "MOBILE_WALLET"
  | "BANK_TRANSFER"
  | "CARD_GATEWAY"
  | "CASHIER_POS";

export type PaymentSettlementFlow = "INSTANT_API" | "MANUAL_PROOF" | "HYBRID";

export type PaymentAdapterType =
  | "STRIPE"
  | "REGIONAL_CARD"
  | "MOBILE_WALLET"
  | "BANK_TRANSFER"
  | "CASH"
  | "CHEQUE";

export interface ProviderFieldSpec {
  key: string;
  label_ar: string;
  label_en: string;
  placeholder_ar: string;
  placeholder_en: string;
  type: "text" | "textarea" | "select" | "password" | "tel";
  required?: boolean;
  currency?: string;
  options?: string[];
}

export interface PaymentProviderDefinition {
  code: string;
  category: PaymentProviderCategory;
  settlement_flow: PaymentSettlementFlow;
  adapter_type: PaymentAdapterType;
  name_ar: string;
  name_en: string;
  subtitle_ar: string;
  subtitle_en: string;
  accent_color: string;
  icon: string;
  default_currencies: string[];
  default_gl_code: string;
  default_require_proof: boolean;
  public_fields: ProviderFieldSpec[];
  secret_fields: ProviderFieldSpec[];
}

export const SUPPORTED_CURRENCY_CHIPS = ["YER", "SAR", "USD", "AED", "EGP", "EUR", "KWD"] as const;

const INSTRUCTIONS_FIELDS: ProviderFieldSpec[] = [
  {
    key: "instructions_ar",
    label_ar: "تعليمات السداد للعميل / ولي الأمر (عربي)",
    label_en: "Payer Instructions (Arabic)",
    placeholder_ar: "أرسل الحوالة وأرفق صورة الإيصال مع ذكر اسم الطالب أو رقم الفاتورة.",
    placeholder_en: "Instructions shown to Arabic-speaking payers",
    type: "textarea",
  },
  {
    key: "instructions_en",
    label_ar: "تعليمات السداد (إنجليزي)",
    label_en: "Payer Instructions (English)",
    placeholder_ar: "Transfer exact amount and attach receipt screenshot with student ID.",
    placeholder_en: "Transfer exact amount and attach receipt screenshot with student ID.",
    type: "textarea",
  },
];

export const PAYMENT_PROVIDER_CATALOG: PaymentProviderDefinition[] = [
  // --- Yemeni Wallets & Local Channels ---
  {
    code: "KURAIMI_MFLOOS",
    category: "MOBILE_WALLET",
    settlement_flow: "HYBRID",
    adapter_type: "MOBILE_WALLET",
    name_ar: "بنك الكريمي / ام فلوس",
    name_en: "Al-Kuraimi Bank / Mfloos",
    subtitle_ar: "حسابات الكريمي (YER / SAR / USD) + ام فلوس",
    subtitle_en: "Kuraimi multi-currency collection accounts & Mfloos",
    accent_color: "#0F766E",
    icon: "🏦",
    default_currencies: ["YER", "SAR", "USD"],
    default_gl_code: "1102",
    default_require_proof: true,
    public_fields: [
      {
        key: "account_yer",
        label_ar: "رقم حساب الكريمي (ريال يمني YER)",
        label_en: "Kuraimi Account (YER)",
        placeholder_ar: "مثال: 3001234567",
        placeholder_en: "e.g. 3001234567",
        type: "text",
        currency: "YER",
      },
      {
        key: "account_sar",
        label_ar: "رقم حساب الكريمي (ريال سعودي SAR)",
        label_en: "Kuraimi Account (SAR)",
        placeholder_ar: "مثال: 3011234567",
        placeholder_en: "e.g. 3011234567",
        type: "text",
        currency: "SAR",
      },
      {
        key: "account_usd",
        label_ar: "رقم حساب الكريمي (دولار أمريكي USD)",
        label_en: "Kuraimi Account (USD)",
        placeholder_ar: "مثال: 3021234567",
        placeholder_en: "e.g. 3021234567",
        type: "text",
        currency: "USD",
      },
      {
        key: "merchant_code",
        label_ar: "رمز التاجر / ام فلوس (Merchant Code)",
        label_en: "Merchant / Mfloos Code",
        placeholder_ar: "KRM-EDU-001",
        placeholder_en: "KRM-EDU-001",
        type: "text",
      },
      {
        key: "shortcode",
        label_ar: "الرقم المختصر / كود التحصيل (Shortcode)",
        label_en: "Collection Shortcode",
        placeholder_ar: "مثال: 5510",
        placeholder_en: "e.g. 5510",
        type: "text",
      },
      {
        key: "api_username",
        label_ar: "اسم مستخدم API (اختياري للربط المباشر)",
        label_en: "API Username (optional)",
        placeholder_ar: "kuraimi_api_user",
        placeholder_en: "kuraimi_api_user",
        type: "text",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "api_secret",
        label_ar: "كلمة مرور / مفتاح API السري",
        label_en: "API Password / Secret",
        placeholder_ar: "••••••••••••",
        placeholder_en: "••••••••••••",
        type: "password",
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح توقيع الإشعارات (Webhook Secret)",
        label_en: "Webhook Signing Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "JAWALI",
    category: "MOBILE_WALLET",
    settlement_flow: "HYBRID",
    adapter_type: "MOBILE_WALLET",
    name_ar: "محفظة جوالي",
    name_en: "Jawali Mobile Wallet",
    subtitle_ar: "رقم المحفظة / كود الجهة + التحصيل عبر جوالي",
    subtitle_en: "Jawali wallet number, org code & API collection",
    accent_color: "#EA580C",
    icon: "📱",
    default_currencies: ["YER", "SAR", "USD"],
    default_gl_code: "1103",
    default_require_proof: true,
    public_fields: [
      {
        key: "wallet_number",
        label_ar: "رقم محفظة / تاجر جوالي",
        label_en: "Jawali Wallet / Merchant Number",
        placeholder_ar: "77XXXXXXX",
        placeholder_en: "77XXXXXXX",
        type: "tel",
      },
      {
        key: "agent_code",
        label_ar: "كود الوكيل / الجهة (Agent / Org Code)",
        label_en: "Agent / Org Code",
        placeholder_ar: "JWL-ORG-100",
        placeholder_en: "JWL-ORG-100",
        type: "text",
      },
      {
        key: "account_yer",
        label_ar: "رقم التحصيل (YER)",
        label_en: "Collection Account (YER)",
        placeholder_ar: "اختياري إذا يختلف عن رقم المحفظة",
        placeholder_en: "Optional YER account",
        type: "text",
        currency: "YER",
      },
      {
        key: "account_sar",
        label_ar: "رقم التحصيل (SAR)",
        label_en: "Collection Account (SAR)",
        placeholder_ar: "رقم التحصيل بالريال السعودي",
        placeholder_en: "SAR collection account",
        type: "text",
        currency: "SAR",
      },
      {
        key: "account_usd",
        label_ar: "رقم التحصيل (USD)",
        label_en: "Collection Account (USD)",
        placeholder_ar: "رقم التحصيل بالدولار",
        placeholder_en: "USD collection account",
        type: "text",
        currency: "USD",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "api_key",
        label_ar: "مفتاح API (API Key)",
        label_en: "API Key",
        placeholder_ar: "jwl_live_...",
        placeholder_en: "jwl_live_...",
        type: "password",
      },
      {
        key: "api_secret",
        label_ar: "السر البرمجي (API Secret)",
        label_en: "API Secret",
        placeholder_ar: "••••••••••••",
        placeholder_en: "••••••••••••",
        type: "password",
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "ONECASH",
    category: "MOBILE_WALLET",
    settlement_flow: "HYBRID",
    adapter_type: "MOBILE_WALLET",
    name_ar: "محفظة ون كاش",
    name_en: "OneCash Wallet",
    subtitle_ar: "معرّف التاجر وكود المحطة لمحفظة ون كاش",
    subtitle_en: "OneCash Yemen merchant & terminal collection",
    accent_color: "#2563EB",
    icon: "💠",
    default_currencies: ["YER", "SAR", "USD"],
    default_gl_code: "1103",
    default_require_proof: true,
    public_fields: [
      {
        key: "merchant_id",
        label_ar: "معرّف التاجر (Merchant ID)",
        label_en: "Merchant ID",
        placeholder_ar: "ONECASH-M-001",
        placeholder_en: "ONECASH-M-001",
        type: "text",
      },
      {
        key: "terminal_code",
        label_ar: "كود نقطة البيع / المحطة (Terminal Code)",
        label_en: "Terminal Code",
        placeholder_ar: "TERM-01",
        placeholder_en: "TERM-01",
        type: "text",
      },
      {
        key: "wallet_number",
        label_ar: "رقم المحفظة للتحويل المباشر",
        label_en: "Wallet Number",
        placeholder_ar: "77XXXXXXX",
        placeholder_en: "77XXXXXXX",
        type: "tel",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "api_secret",
        label_ar: "مفتاح API السري",
        label_en: "API Secret",
        placeholder_ar: "••••••••••••",
        placeholder_en: "••••••••••••",
        type: "password",
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "JAIB",
    category: "MOBILE_WALLET",
    settlement_flow: "HYBRID",
    adapter_type: "MOBILE_WALLET",
    name_ar: "محفظة جيب",
    name_en: "Jaib Wallet",
    subtitle_ar: "حسابات تحصيل جيب متعددة العملات (YER / SAR / USD)",
    subtitle_en: "Jaib mobile wallet merchant code & collection accounts",
    accent_color: "#7C3AED",
    icon: "👛",
    default_currencies: ["YER", "SAR", "USD"],
    default_gl_code: "1103",
    default_require_proof: true,
    public_fields: [
      {
        key: "merchant_code",
        label_ar: "كود التاجر (Merchant Code)",
        label_en: "Merchant Code",
        placeholder_ar: "JAIB-EDU-01",
        placeholder_en: "JAIB-EDU-01",
        type: "text",
      },
      {
        key: "account_yer",
        label_ar: "حساب التحصيل (YER)",
        label_en: "Collection Account (YER)",
        placeholder_ar: "رقم حساب / محفظة YER",
        placeholder_en: "YER collection number",
        type: "text",
        currency: "YER",
      },
      {
        key: "account_sar",
        label_ar: "حساب التحصيل (SAR)",
        label_en: "Collection Account (SAR)",
        placeholder_ar: "رقم حساب / محفظة SAR",
        placeholder_en: "SAR collection number",
        type: "text",
        currency: "SAR",
      },
      {
        key: "account_usd",
        label_ar: "حساب التحصيل (USD)",
        label_en: "Collection Account (USD)",
        placeholder_ar: "رقم حساب / محفظة USD",
        placeholder_en: "USD collection number",
        type: "text",
        currency: "USD",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "api_secret",
        label_ar: "مفتاح API السري",
        label_en: "API Secret",
        placeholder_ar: "••••••••••••",
        placeholder_en: "••••••••••••",
        type: "password",
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "FLOOSAK",
    category: "MOBILE_WALLET",
    settlement_flow: "HYBRID",
    adapter_type: "MOBILE_WALLET",
    name_ar: "محفظة فلوسك",
    name_en: "Floosak Wallet",
    subtitle_ar: "محفظة فلوسك — رقم تاجر وتحصيل فوري",
    subtitle_en: "Floosak merchant wallet & API collection",
    accent_color: "#059669",
    icon: "💵",
    default_currencies: ["YER", "SAR", "USD"],
    default_gl_code: "1103",
    default_require_proof: true,
    public_fields: [
      {
        key: "merchant_wallet_number",
        label_ar: "رقم محفظة التاجر (Floosak Wallet)",
        label_en: "Merchant Wallet Number",
        placeholder_ar: "73XXXXXXX / 77XXXXXXX",
        placeholder_en: "73XXXXXXX / 77XXXXXXX",
        type: "tel",
      },
      {
        key: "merchant_code",
        label_ar: "رمز التاجر (اختياري)",
        label_en: "Merchant Code (optional)",
        placeholder_ar: "FLK-001",
        placeholder_en: "FLK-001",
        type: "text",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "api_key",
        label_ar: "مفتاح API (API Key)",
        label_en: "API Key",
        placeholder_ar: "flk_key_...",
        placeholder_en: "flk_key_...",
        type: "password",
      },
      {
        key: "api_secret",
        label_ar: "السر البرمجي (API Secret)",
        label_en: "API Secret",
        placeholder_ar: "••••••••••••",
        placeholder_en: "••••••••••••",
        type: "password",
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "SABACASH",
    category: "MOBILE_WALLET",
    settlement_flow: "HYBRID",
    adapter_type: "MOBILE_WALLET",
    name_ar: "سبأ كاش",
    name_en: "SabaCash",
    subtitle_ar: "التحصيل عبر محفظة سبأ كاش",
    subtitle_en: "SabaCash merchant wallet number & API",
    accent_color: "#D97706",
    icon: "⚡",
    default_currencies: ["YER", "SAR", "USD"],
    default_gl_code: "1103",
    default_require_proof: true,
    public_fields: [
      {
        key: "merchant_number",
        label_ar: "رقم التاجر / محفظة سبأ كاش",
        label_en: "SabaCash Merchant Number",
        placeholder_ar: "71XXXXXXX",
        placeholder_en: "71XXXXXXX",
        type: "tel",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "api_secret",
        label_ar: "مفتاح API السري",
        label_en: "API Secret",
        placeholder_ar: "••••••••••••",
        placeholder_en: "••••••••••••",
        type: "password",
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "CASH_WALLET",
    category: "MOBILE_WALLET",
    settlement_flow: "HYBRID",
    adapter_type: "MOBILE_WALLET",
    name_ar: "محفظة كاش",
    name_en: "Cash Wallet",
    subtitle_ar: "التحصيل عبر محفظة كاش (تمكين)",
    subtitle_en: "Cash Wallet (Tamkeen) merchant collection",
    accent_color: "#0284C7",
    icon: "💳",
    default_currencies: ["YER", "SAR", "USD"],
    default_gl_code: "1103",
    default_require_proof: true,
    public_fields: [
      {
        key: "merchant_id",
        label_ar: "معرّف التاجر (Merchant ID)",
        label_en: "Merchant ID",
        placeholder_ar: "CASH-M-001",
        placeholder_en: "CASH-M-001",
        type: "text",
      },
      {
        key: "wallet_number",
        label_ar: "رقم المحفظة للتحويل",
        label_en: "Wallet Number",
        placeholder_ar: "77XXXXXXX",
        placeholder_en: "77XXXXXXX",
        type: "tel",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "api_secret",
        label_ar: "مفتاح API السري",
        label_en: "API Secret",
        placeholder_ar: "••••••••••••",
        placeholder_en: "••••••••••••",
        type: "password",
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "BANK_EXCHANGE_TRANSFER",
    category: "BANK_TRANSFER",
    settlement_flow: "MANUAL_PROOF",
    adapter_type: "BANK_TRANSFER",
    name_ar: "حوالة بنكية أو صرافة محلية",
    name_en: "Bank / Local Exchange Transfer",
    subtitle_ar: "الكريمي، التضامن، النجم، الحزمي، أو تحويل بنكي مباشر",
    subtitle_en: "Kuraimi, Tadhamon, Al-Najm, Al-Hazmi or direct wire",
    accent_color: "#1E3A8A",
    icon: "🏛️",
    default_currencies: ["YER", "SAR", "USD", "AED"],
    default_gl_code: "1102",
    default_require_proof: true,
    public_fields: [
      {
        key: "bank_name",
        label_ar: "اسم البنك أو شبكة الصرافة",
        label_en: "Bank / Exchange Network Name",
        placeholder_ar: "مثال: بنك الكريمي / التضامن / النجم / الحزمي",
        placeholder_en: "e.g. Al-Kuraimi / Tadhamon / Al-Najm / Al-Hazmi",
        type: "text",
        required: true,
      },
      {
        key: "account_name",
        label_ar: "اسم صاحب الحساب / المستفيد",
        label_en: "Beneficiary / Account Holder Name",
        placeholder_ar: "الاسم الرسمي للحساب",
        placeholder_en: "Official account holder name",
        type: "text",
        required: true,
      },
      {
        key: "iban",
        label_ar: "رقم الآيبان الدولي IBAN (اختياري)",
        label_en: "IBAN (optional)",
        placeholder_ar: "YE00XXXX0000000000000000",
        placeholder_en: "YE00XXXX0000000000000000",
        type: "text",
      },
      {
        key: "account_yer",
        label_ar: "رقم الحساب (ريال يمني YER)",
        label_en: "Account Number (YER)",
        placeholder_ar: "رقم حساب YER",
        placeholder_en: "YER Account Number",
        type: "text",
        currency: "YER",
      },
      {
        key: "account_sar",
        label_ar: "رقم الحساب (ريال سعودي SAR)",
        label_en: "Account Number (SAR)",
        placeholder_ar: "رقم حساب SAR",
        placeholder_en: "SAR Account Number",
        type: "text",
        currency: "SAR",
      },
      {
        key: "account_usd",
        label_ar: "رقم الحساب (دولار أمريكي USD)",
        label_en: "Account Number (USD)",
        placeholder_ar: "رقم حساب USD",
        placeholder_en: "USD Account Number",
        type: "text",
        currency: "USD",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [],
  },
  {
    code: "CASHIER_POS",
    category: "CASHIER_POS",
    settlement_flow: "MANUAL_PROOF",
    adapter_type: "CASH",
    name_ar: "الدفع المباشر لدى أمين الصندوق / البطاقة",
    name_en: "Direct Cashier / Campus POS",
    subtitle_ar: "السداد النقدي أو عبر جهاز نقاط البيع في الإدارة المالية",
    subtitle_en: "In-person cash or POS payment at the finance counter",
    accent_color: "#475569",
    icon: "🧾",
    default_currencies: ["YER", "SAR", "USD"],
    default_gl_code: "1101",
    default_require_proof: false,
    public_fields: [
      {
        key: "pos_terminal_label",
        label_ar: "مسمى الصندوق أو جهاز POS",
        label_en: "Cashier Desk / POS Terminal Label",
        placeholder_ar: "الصندوق الرئيسي — مبنى الإدارة",
        placeholder_en: "Main Bursar Desk — Admin Building",
        type: "text",
      },
      {
        key: "counter_location_ar",
        label_ar: "موقع وساعات الدوام (عربي)",
        label_en: "Counter Location & Hours (Arabic)",
        placeholder_ar: "السبت – الخميس، 8:00 صباحاً – 2:00 ظهراً",
        placeholder_en: "Sat–Thu, 8:00 AM – 2:00 PM",
        type: "text",
      },
      {
        key: "counter_location_en",
        label_ar: "موقع وساعات الدوام (إنجليزي)",
        label_en: "Counter Location & Hours (English)",
        placeholder_ar: "Main Finance Office, Sat–Thu 08:00–14:00",
        placeholder_en: "Main Finance Office, Sat–Thu 08:00–14:00",
        type: "text",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [],
  },
  // --- Regional & Global Online Gateways ---
  {
    code: "STRIPE",
    category: "CARD_GATEWAY",
    settlement_flow: "INSTANT_API",
    adapter_type: "STRIPE",
    name_ar: "سترايب — بطاقات دولية و Apple Pay",
    name_en: "Stripe (Global Cards & Apple Pay)",
    subtitle_ar: "فيزا، ماستركارد، Apple Pay، Google Pay",
    subtitle_en: "Visa, Mastercard, Apple Pay & Google Pay",
    accent_color: "#635BFF",
    icon: "🌐",
    default_currencies: ["USD", "SAR", "AED", "EUR"],
    default_gl_code: "1103",
    default_require_proof: false,
    public_fields: [
      {
        key: "publishable_key",
        label_ar: "المفتاح العام (Publishable Key)",
        label_en: "Publishable Key",
        placeholder_ar: "pk_test_... أو pk_live_...",
        placeholder_en: "pk_test_... or pk_live_...",
        type: "text",
        required: true,
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "secret_key",
        label_ar: "المفتاح السري (Secret Key)",
        label_en: "Secret Key",
        placeholder_ar: "sk_test_... أو sk_live_...",
        placeholder_en: "sk_test_... or sk_live_...",
        type: "password",
        required: true,
      },
      {
        key: "webhook_secret",
        label_ar: "سر توقيع Webhook",
        label_en: "Webhook Signing Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "MOYASAR",
    category: "CARD_GATEWAY",
    settlement_flow: "INSTANT_API",
    adapter_type: "REGIONAL_CARD",
    name_ar: "مُيسّر — مدى / Apple Pay / فيزا",
    name_en: "Moyasar (Mada / Apple Pay / Visa)",
    subtitle_ar: "بوابة المدفوعات السعودية والخليجية (مدى و Apple Pay)",
    subtitle_en: "Saudi & GCC Mada, Apple Pay & Visa/Mastercard",
    accent_color: "#0EA5E9",
    icon: "🇸🇦",
    default_currencies: ["SAR", "USD", "AED"],
    default_gl_code: "1103",
    default_require_proof: false,
    public_fields: [
      {
        key: "publishable_key",
        label_ar: "المفتاح العام (Publishable Key)",
        label_en: "Publishable Key",
        placeholder_ar: "pk_test_... أو pk_live_...",
        placeholder_en: "pk_test_... or pk_live_...",
        type: "text",
        required: true,
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "secret_key",
        label_ar: "المفتاح السري (Secret Key)",
        label_en: "Secret Key",
        placeholder_ar: "sk_test_... أو sk_live_...",
        placeholder_en: "sk_test_... or sk_live_...",
        type: "password",
        required: true,
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "TAP",
    category: "CARD_GATEWAY",
    settlement_flow: "INSTANT_API",
    adapter_type: "REGIONAL_CARD",
    name_ar: "Tap Payments (تاب للمدفوعات)",
    name_en: "Tap Payments",
    subtitle_ar: "بوابة الشرق الأوسط (مدى، كي نت، فيزا، ماستركارد)",
    subtitle_en: "MENA online cards, Mada, KNET & Apple Pay",
    accent_color: "#16A34A",
    icon: "⚡",
    default_currencies: ["SAR", "USD", "AED", "KWD"],
    default_gl_code: "1103",
    default_require_proof: false,
    public_fields: [
      {
        key: "public_key",
        label_ar: "المفتاح العام (Public Key)",
        label_en: "Public Key",
        placeholder_ar: "pk_test_... أو pk_live_...",
        placeholder_en: "pk_test_... or pk_live_...",
        type: "text",
        required: true,
      },
      {
        key: "merchant_id",
        label_ar: "معرّف التاجر (Merchant ID)",
        label_en: "Merchant ID",
        placeholder_ar: "1234567",
        placeholder_en: "1234567",
        type: "text",
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "secret_key",
        label_ar: "المفتاح السري (Secret Key)",
        label_en: "Secret Key",
        placeholder_ar: "sk_test_... أو sk_live_...",
        placeholder_en: "sk_test_... or sk_live_...",
        type: "password",
        required: true,
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
  {
    code: "PAYTABS",
    category: "CARD_GATEWAY",
    settlement_flow: "INSTANT_API",
    adapter_type: "REGIONAL_CARD",
    name_ar: "باي تابس (PayTabs)",
    name_en: "PayTabs",
    subtitle_ar: "بوابة المدفوعات الإقليمية (السعودية، الإمارات، مصر)",
    subtitle_en: "MENA regional payment gateway (SAU, ARE, EGY, GLOBAL)",
    accent_color: "#1D4ED8",
    icon: "💳",
    default_currencies: ["SAR", "USD", "AED", "EGP"],
    default_gl_code: "1103",
    default_require_proof: false,
    public_fields: [
      {
        key: "profile_id",
        label_ar: "رقم الملف (Profile ID)",
        label_en: "Profile ID",
        placeholder_ar: "102938",
        placeholder_en: "102938",
        type: "text",
        required: true,
      },
      {
        key: "client_key",
        label_ar: "مفتاح العميل (Client Key)",
        label_en: "Client Key",
        placeholder_ar: "CKM...",
        placeholder_en: "CKM...",
        type: "text",
      },
      {
        key: "region",
        label_ar: "المنطقة (Region)",
        label_en: "Region",
        placeholder_ar: "SAU",
        placeholder_en: "SAU",
        type: "select",
        options: ["SAU", "ARE", "EGY", "JOR", "OMN", "GLOBAL"],
      },
      ...INSTRUCTIONS_FIELDS,
    ],
    secret_fields: [
      {
        key: "server_key",
        label_ar: "مفتاح الخادم السري (Server Key)",
        label_en: "Server Key",
        placeholder_ar: "S9JN...",
        placeholder_en: "S9JN...",
        type: "password",
        required: true,
      },
      {
        key: "webhook_secret",
        label_ar: "مفتاح Webhook السري",
        label_en: "Webhook Secret",
        placeholder_ar: "whsec_...",
        placeholder_en: "whsec_...",
        type: "password",
      },
    ],
  },
];

const LEGACY_ALIASES: Record<string, string> = {
  BANK_TRANSFER: "BANK_EXCHANGE_TRANSFER",
  BANK_TRANSFER_SLIP: "BANK_EXCHANGE_TRANSFER",
  CASH: "CASHIER_POS",
  KURIMI: "KURAIMI_MFLOOS",
  KURAIMI: "KURAIMI_MFLOOS",
  MFLOOS: "KURAIMI_MFLOOS",
};

export function getPaymentProviderDefinition(code?: string | null): PaymentProviderDefinition | undefined {
  if (!code) return undefined;
  const norm = code.trim().toUpperCase();
  const canonical = LEGACY_ALIASES[norm] || norm;
  return PAYMENT_PROVIDER_CATALOG.find((p) => p.code === canonical);
}

export function getProviderCategoryLabel(
  category: PaymentProviderCategory,
  isAr: boolean,
): string {
  switch (category) {
    case "MOBILE_WALLET":
      return isAr ? "محافظ يمنية وإلكترونية" : "Yemeni & Mobile Wallets";
    case "BANK_TRANSFER":
      return isAr ? "حوالات بنكية وصرافة" : "Bank & Exchange Transfers";
    case "CARD_GATEWAY":
      return isAr ? "بوابات بطاقات إقليمية وعالمية" : "MENA & Global Card Gateways";
    case "CASHIER_POS":
      return isAr ? "أمين الصندوق / نقاط البيع" : "Cashier Desk / POS";
  }
}

/**
 * Extracts the best matching collection account/wallet number for a chosen currency (`YER`/`SAR`/`USD`),
 * falling back cleanly to wallet_number, merchant_wallet_number, merchant_number, iban, or merchant_code.
 */
export function resolveCollectionAccountForCurrency(
  publicConfig: Record<string, unknown> | null | undefined,
  currencyCode?: string | null,
): { label_ar: string; label_en: string; value: string } | null {
  if (!publicConfig || typeof publicConfig !== "object") return null;
  const cur = (currencyCode || "YER").trim().toUpperCase();
  const curKey = `account_${cur.toLowerCase()}`;
  const curVal = String(publicConfig[curKey] ?? "").trim();
  if (curVal) {
    return {
      label_ar: `رقم الحساب / التحصيل (${cur})`,
      label_en: `Collection Account (${cur})`,
      value: curVal,
    };
  }
  const fallbacks: Array<[string, string, string]> = [
    ["wallet_number", "رقم المحفظة", "Wallet Number"],
    ["merchant_wallet_number", "رقم محفظة التاجر", "Merchant Wallet"],
    ["merchant_number", "رقم التاجر", "Merchant Number"],
    ["iban", "رقم الآيبان IBAN", "IBAN"],
    ["account_yer", "رقم الحساب (YER)", "Account (YER)"],
    ["account_sar", "رقم الحساب (SAR)", "Account (SAR)"],
    ["account_usd", "رقم الحساب (USD)", "Account (USD)"],
    ["merchant_code", "رمز التاجر", "Merchant Code"],
    ["merchant_id", "معرّف التاجر", "Merchant ID"],
    ["shortcode", "الرقم المختصر", "Shortcode"],
  ];
  for (const [k, ar, en] of fallbacks) {
    const v = String(publicConfig[k] ?? "").trim();
    if (v) return { label_ar: ar, label_en: en, value: v };
  }
  return null;
}
