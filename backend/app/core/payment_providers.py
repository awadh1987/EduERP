"""Canonical Payment Provider Catalog, Credential Masking, Config Validation & Proof File Security (Phase P6).

Shared across:
  - Control-Plane Platform Payment Gateways (`/super-admin` & `/api/v1/billing/*`)
  - Tenant-Plane Payment Methods (`/api/v1/finance/payment-methods/*` & `/api/v1/portal/*`)
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal
from uuid import uuid4

ProviderCategory = Literal["MOBILE_WALLET", "BANK_TRANSFER", "CARD_GATEWAY", "CASHIER_POS"]
SettlementFlow = Literal["INSTANT_API", "MANUAL_PROOF", "HYBRID"]

MAX_PROOF_UPLOAD_BYTES: Final[int] = 4 * 1024 * 1024  # 4 MB strict limit
_SAFE_SLUG_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_SAFE_PROOF_FILENAME_RE: Final[re.Pattern[str]] = re.compile(
    r"^proof_[a-f0-9]{32}\.(png|jpg|webp|pdf)$"
)

PROOF_MIME_TO_EXT: Final[dict[str, str]] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}

PROOF_EXT_TO_MIME: Final[dict[str, str]] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}


@dataclass(frozen=True, slots=True)
class ProviderFieldSpec:
    key: str
    label_ar: str
    label_en: str
    placeholder_ar: str = ""
    placeholder_en: str = ""
    field_type: Literal["text", "textarea", "select", "password", "tel"] = "text"
    required: bool = False
    currency: str | None = None
    options: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "key": self.key,
            "label_ar": self.label_ar,
            "label_en": self.label_en,
            "placeholder_ar": self.placeholder_ar,
            "placeholder_en": self.placeholder_en,
            "type": self.field_type,
            "required": self.required,
        }
        if self.currency:
            out["currency"] = self.currency
        if self.options:
            out["options"] = list(self.options)
        return out


@dataclass(frozen=True, slots=True)
class PaymentProviderDefinition:
    code: str
    category: ProviderCategory
    settlement_flow: SettlementFlow
    adapter_type: Literal["STRIPE", "REGIONAL_CARD", "MOBILE_WALLET", "BANK_TRANSFER", "CASH", "CHEQUE"]
    name_ar: str
    name_en: str
    subtitle_ar: str
    subtitle_en: str
    accent_color: str
    default_currencies: tuple[str, ...]
    default_gl_code: str = "1102"
    default_require_proof: bool = True
    public_fields: tuple[ProviderFieldSpec, ...] = field(default_factory=tuple)
    secret_fields: tuple[ProviderFieldSpec, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "category": self.category,
            "settlement_flow": self.settlement_flow,
            "adapter_type": self.adapter_type,
            "name_ar": self.name_ar,
            "name_en": self.name_en,
            "subtitle_ar": self.subtitle_ar,
            "subtitle_en": self.subtitle_en,
            "accent_color": self.accent_color,
            "default_currencies": list(self.default_currencies),
            "default_gl_code": self.default_gl_code,
            "default_require_proof": self.default_require_proof,
            "public_fields": [f.to_dict() for f in self.public_fields],
            "secret_fields": [f.to_dict() for f in self.secret_fields],
        }


_INSTRUCTIONS_FIELDS: Final[tuple[ProviderFieldSpec, ...]] = (
    ProviderFieldSpec(
        key="instructions_ar",
        label_ar="تعليمات السداد للعميل / ولي الأمر (عربي)",
        label_en="Payer Instructions (Arabic)",
        placeholder_ar="مثال: أرسل الحوالة وأرفق صورة الإيصال مع كتابة اسم الطالب والرقم الأكاديمي.",
        placeholder_en="Instructions shown to Arabic-speaking payers",
        field_type="textarea",
    ),
    ProviderFieldSpec(
        key="instructions_en",
        label_ar="تعليمات السداد (إنجليزي)",
        label_en="Payer Instructions (English)",
        placeholder_ar="Transfer exact amount and attach receipt screenshot with student ID.",
        placeholder_en="Transfer exact amount and attach receipt screenshot with student ID.",
        field_type="textarea",
    ),
)

PAYMENT_PROVIDER_CATALOG: Final[tuple[PaymentProviderDefinition, ...]] = (
    # --- Yemeni Wallets & Local Channels ---
    PaymentProviderDefinition(
        code="KURAIMI_MFLOOS",
        category="MOBILE_WALLET",
        settlement_flow="HYBRID",
        adapter_type="MOBILE_WALLET",
        name_ar="بنك الكريمي / ام فلوس",
        name_en="Al-Kuraimi Bank / Mfloos",
        subtitle_ar="حسابات الكريمي متعددة العملات + ام فلوس (YER / SAR / USD)",
        subtitle_en="Kuraimi multi-currency collection accounts & Mfloos API",
        accent_color="#0F766E",
        default_currencies=("YER", "SAR", "USD"),
        default_gl_code="1102",
        default_require_proof=True,
        public_fields=(
            ProviderFieldSpec(
                key="account_yer",
                label_ar="رقم حساب الكريمي (ريال يمني YER)",
                label_en="Kuraimi Account (YER)",
                placeholder_ar="مثال: 3001234567",
                placeholder_en="e.g. 3001234567",
                currency="YER",
            ),
            ProviderFieldSpec(
                key="account_sar",
                label_ar="رقم حساب الكريمي (ريال سعودي SAR)",
                label_en="Kuraimi Account (SAR)",
                placeholder_ar="مثال: 3011234567",
                placeholder_en="e.g. 3011234567",
                currency="SAR",
            ),
            ProviderFieldSpec(
                key="account_usd",
                label_ar="رقم حساب الكريمي (دولار أمريكي USD)",
                label_en="Kuraimi Account (USD)",
                placeholder_ar="مثال: 3021234567",
                placeholder_en="e.g. 3021234567",
                currency="USD",
            ),
            ProviderFieldSpec(
                key="merchant_code",
                label_ar="رمز التاجر / المميز (Merchant Code)",
                label_en="Merchant / Mfloos Code",
                placeholder_ar="KRM-EDU-001",
                placeholder_en="KRM-EDU-001",
            ),
            ProviderFieldSpec(
                key="shortcode",
                label_ar="الرقم المختصر / كود التحصيل (Shortcode)",
                label_en="Collection Shortcode",
                placeholder_ar="مثال: 5510",
                placeholder_en="e.g. 5510",
            ),
            ProviderFieldSpec(
                key="api_username",
                label_ar="اسم مستخدم API (اختياري للربط الفوري)",
                label_en="API Username (optional)",
                placeholder_ar="kuraimi_api_user",
                placeholder_en="kuraimi_api_user",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="api_secret",
                label_ar="كلمة مرور / مفتاح API السري",
                label_en="API Password / Secret",
                placeholder_ar="••••••••••••",
                placeholder_en="••••••••••••",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح توقيع الإشعارات (Webhook Secret)",
                label_en="Webhook Signing Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="JAWALI",
        category="MOBILE_WALLET",
        settlement_flow="HYBRID",
        adapter_type="MOBILE_WALLET",
        name_ar="محفظة جوالي",
        name_en="Jawali Mobile Wallet",
        subtitle_ar="التحصيل عبر محفظة جوالي ووكلاء WeCash",
        subtitle_en="Jawali wallet merchant number & instant API/voucher collection",
        accent_color="#EA580C",
        default_currencies=("YER", "SAR", "USD"),
        default_gl_code="1103",
        default_require_proof=True,
        public_fields=(
            ProviderFieldSpec(
                key="wallet_number",
                label_ar="رقم محفظة / تاجر جوالي",
                label_en="Jawali Wallet / Merchant Number",
                placeholder_ar="77XXXXXXX",
                placeholder_en="77XXXXXXX",
                field_type="tel",
            ),
            ProviderFieldSpec(
                key="agent_code",
                label_ar="كود الوكيل / الجهة (Agent / Org Code)",
                label_en="Agent / Organization Code",
                placeholder_ar="JWL-ORG-100",
                placeholder_en="JWL-ORG-100",
            ),
            ProviderFieldSpec(
                key="account_yer",
                label_ar="رقم التحصيل (YER)",
                label_en="Collection Account (YER)",
                placeholder_ar="اختياري إذا يختلف عن رقم المحفظة",
                placeholder_en="Optional if different from wallet number",
                currency="YER",
            ),
            ProviderFieldSpec(
                key="account_sar",
                label_ar="رقم التحصيل (SAR)",
                label_en="Collection Account (SAR)",
                placeholder_ar="حساب التحصيل بالريال السعودي",
                placeholder_en="SAR collection account",
                currency="SAR",
            ),
            ProviderFieldSpec(
                key="account_usd",
                label_ar="رقم التحصيل (USD)",
                label_en="Collection Account (USD)",
                placeholder_ar="حساب التحصيل بالدولار",
                placeholder_en="USD collection account",
                currency="USD",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="api_key",
                label_ar="مفتاح API (API Key)",
                label_en="API Key",
                placeholder_ar="jwl_live_...",
                placeholder_en="jwl_live_...",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="api_secret",
                label_ar="السر البرمجي (API Secret)",
                label_en="API Secret",
                placeholder_ar="••••••••••••",
                placeholder_en="••••••••••••",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="ONECASH",
        category="MOBILE_WALLET",
        settlement_flow="HYBRID",
        adapter_type="MOBILE_WALLET",
        name_ar="محفظة ون كاش",
        name_en="OneCash Wallet",
        subtitle_ar="الدفع السريع عبر محفظة ون كاش اليمنية",
        subtitle_en="OneCash Yemen merchant terminal & wallet collection",
        accent_color="#2563EB",
        default_currencies=("YER", "SAR", "USD"),
        default_gl_code="1103",
        default_require_proof=True,
        public_fields=(
            ProviderFieldSpec(
                key="merchant_id",
                label_ar="معرّف التاجر (Merchant ID)",
                label_en="Merchant ID",
                placeholder_ar="ONECASH-M-001",
                placeholder_en="ONECASH-M-001",
            ),
            ProviderFieldSpec(
                key="terminal_code",
                label_ar="كود نقطة البيع / المحطة (Terminal Code)",
                label_en="Terminal Code",
                placeholder_ar="TERM-01",
                placeholder_en="TERM-01",
            ),
            ProviderFieldSpec(
                key="wallet_number",
                label_ar="رقم المحفظة للتحويل المباشر",
                label_en="Direct Transfer Wallet Number",
                placeholder_ar="77XXXXXXX",
                placeholder_en="77XXXXXXX",
                field_type="tel",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="api_secret",
                label_ar="مفتاح API السري",
                label_en="API Secret",
                placeholder_ar="••••••••••••",
                placeholder_en="••••••••••••",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="JAIB",
        category="MOBILE_WALLET",
        settlement_flow="HYBRID",
        adapter_type="MOBILE_WALLET",
        name_ar="محفظة جيب",
        name_en="Jaib Wallet",
        subtitle_ar="التحصيل الإلكتروني عبر محفظة جيب (YER / SAR / USD)",
        subtitle_en="Jaib mobile wallet merchant code & multi-currency collection",
        accent_color="#7C3AED",
        default_currencies=("YER", "SAR", "USD"),
        default_gl_code="1103",
        default_require_proof=True,
        public_fields=(
            ProviderFieldSpec(
                key="merchant_code",
                label_ar="كود التاجر (Merchant Code)",
                label_en="Merchant Code",
                placeholder_ar="JAIB-EDU-01",
                placeholder_en="JAIB-EDU-01",
            ),
            ProviderFieldSpec(
                key="account_yer",
                label_ar="حساب التحصيل (YER)",
                label_en="Collection Account (YER)",
                placeholder_ar="رقم محفظة/حساب YER",
                placeholder_en="YER collection number",
                currency="YER",
            ),
            ProviderFieldSpec(
                key="account_sar",
                label_ar="حساب التحصيل (SAR)",
                label_en="Collection Account (SAR)",
                placeholder_ar="رقم محفظة/حساب SAR",
                placeholder_en="SAR collection number",
                currency="SAR",
            ),
            ProviderFieldSpec(
                key="account_usd",
                label_ar="حساب التحصيل (USD)",
                label_en="Collection Account (USD)",
                placeholder_ar="رقم محفظة/حساب USD",
                placeholder_en="USD collection number",
                currency="USD",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="api_secret",
                label_ar="مفتاح API السري",
                label_en="API Secret",
                placeholder_ar="••••••••••••",
                placeholder_en="••••••••••••",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="FLOOSAK",
        category="MOBILE_WALLET",
        settlement_flow="HYBRID",
        adapter_type="MOBILE_WALLET",
        name_ar="محفظة فلوسك",
        name_en="Floosak Wallet",
        subtitle_ar="التحصيل الفوري عبر محفظة فلوسك للاتصالات والبنوك",
        subtitle_en="Floosak merchant wallet & API integration",
        accent_color="#059669",
        default_currencies=("YER", "SAR", "USD"),
        default_gl_code="1103",
        default_require_proof=True,
        public_fields=(
            ProviderFieldSpec(
                key="merchant_wallet_number",
                label_ar="رقم محفظة التاجر (Floosak Wallet)",
                label_en="Merchant Wallet Number",
                placeholder_ar="73XXXXXXX / 77XXXXXXX",
                placeholder_en="73XXXXXXX / 77XXXXXXX",
                field_type="tel",
            ),
            ProviderFieldSpec(
                key="merchant_code",
                label_ar="رمز التاجر (اختياري)",
                label_en="Merchant Code (optional)",
                placeholder_ar="FLK-001",
                placeholder_en="FLK-001",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="api_key",
                label_ar="مفتاح API (API Key)",
                label_en="API Key",
                placeholder_ar="flk_key_...",
                placeholder_en="flk_key_...",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="api_secret",
                label_ar="السر البرمجي (API Secret)",
                label_en="API Secret",
                placeholder_ar="••••••••••••",
                placeholder_en="••••••••••••",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="SABACASH",
        category="MOBILE_WALLET",
        settlement_flow="HYBRID",
        adapter_type="MOBILE_WALLET",
        name_ar="سبأ كاش",
        name_en="SabaCash",
        subtitle_ar="محفظة سبأ كاش — رقم تاجر وتحصيل إلكتروني",
        subtitle_en="SabaCash merchant wallet collection",
        accent_color="#D97706",
        default_currencies=("YER", "SAR", "USD"),
        default_gl_code="1103",
        default_require_proof=True,
        public_fields=(
            ProviderFieldSpec(
                key="merchant_number",
                label_ar="رقم التاجر / محفظة سبأ كاش",
                label_en="SabaCash Merchant Number",
                placeholder_ar="71XXXXXXX",
                placeholder_en="71XXXXXXX",
                field_type="tel",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="api_secret",
                label_ar="مفتاح API السري",
                label_en="API Secret",
                placeholder_ar="••••••••••••",
                placeholder_en="••••••••••••",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="CASH_WALLET",
        category="MOBILE_WALLET",
        settlement_flow="HYBRID",
        adapter_type="MOBILE_WALLET",
        name_ar="محفظة كاش",
        name_en="Cash Wallet",
        subtitle_ar="الدفع عبر محفظة كاش (تمكين) اليمنية",
        subtitle_en="Cash Wallet (Tamkeen) merchant collection",
        accent_color="#0284C7",
        default_currencies=("YER", "SAR", "USD"),
        default_gl_code="1103",
        default_require_proof=True,
        public_fields=(
            ProviderFieldSpec(
                key="merchant_id",
                label_ar="معرّف التاجر (Merchant ID)",
                label_en="Merchant ID",
                placeholder_ar="CASH-M-001",
                placeholder_en="CASH-M-001",
            ),
            ProviderFieldSpec(
                key="wallet_number",
                label_ar="رقم المحفظة للتحويل",
                label_en="Wallet Number",
                placeholder_ar="77XXXXXXX",
                placeholder_en="77XXXXXXX",
                field_type="tel",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="api_secret",
                label_ar="مفتاح API السري",
                label_en="API Secret",
                placeholder_ar="••••••••••••",
                placeholder_en="••••••••••••",
                field_type="password",
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="BANK_EXCHANGE_TRANSFER",
        category="BANK_TRANSFER",
        settlement_flow="MANUAL_PROOF",
        adapter_type="BANK_TRANSFER",
        name_ar="حوالة بنكية أو صرافة محلية",
        name_en="Bank or Local Exchange Transfer",
        subtitle_ar="الكريمي، التضامن، النجم، الحزمي، العمقي، أو تحويل بنكي مباشر",
        subtitle_en="Kuraimi, Tadhamon, Al-Najm, Al-Hazmi exchange or direct wire transfer",
        accent_color="#1E3A8A",
        default_currencies=("YER", "SAR", "USD", "AED"),
        default_gl_code="1102",
        default_require_proof=True,
        public_fields=(
            ProviderFieldSpec(
                key="bank_name",
                label_ar="اسم البنك أو شبكة الصرافة",
                label_en="Bank / Exchange Network Name",
                placeholder_ar="مثال: بنك الكريمي / بنك التضامن / شبكة النجم / الحزمي",
                placeholder_en="e.g. Al-Kuraimi / Tadhamon / Al-Najm / Al-Hazmi",
                required=True,
            ),
            ProviderFieldSpec(
                key="account_name",
                label_ar="اسم صاحب الحساب / المستفيد",
                label_en="Beneficiary / Account Holder Name",
                placeholder_ar="اسم المؤسسة أو الحساب الرسمي",
                placeholder_en="Official institution account name",
                required=True,
            ),
            ProviderFieldSpec(
                key="iban",
                label_ar="رقم الآيبان الدولي IBAN (اختياري)",
                label_en="IBAN (optional)",
                placeholder_ar="YE00XXXX0000000000000000",
                placeholder_en="YE00XXXX0000000000000000",
            ),
            ProviderFieldSpec(
                key="account_yer",
                label_ar="رقم الحساب (ريال يمني YER)",
                label_en="Account Number (YER)",
                placeholder_ar="رقم حساب YER",
                placeholder_en="YER Account Number",
                currency="YER",
            ),
            ProviderFieldSpec(
                key="account_sar",
                label_ar="رقم الحساب (ريال سعودي SAR)",
                label_en="Account Number (SAR)",
                placeholder_ar="رقم حساب SAR",
                placeholder_en="SAR Account Number",
                currency="SAR",
            ),
            ProviderFieldSpec(
                key="account_usd",
                label_ar="رقم الحساب (دولار أمريكي USD)",
                label_en="Account Number (USD)",
                placeholder_ar="رقم حساب USD",
                placeholder_en="USD Account Number",
                currency="USD",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(),
    ),
    PaymentProviderDefinition(
        code="CASHIER_POS",
        category="CASHIER_POS",
        settlement_flow="MANUAL_PROOF",
        adapter_type="CASH",
        name_ar="الدفع المباشر لدى أمين الصندوق / البطاقة",
        name_en="Direct Cashier / Campus POS",
        subtitle_ar="السداد النقدي أو عبر جهاز نقاط البيع في الحرم / الإدارة المالية",
        subtitle_en="In-person cash or POS terminal payment at the bursar desk",
        accent_color="#475569",
        default_currencies=("YER", "SAR", "USD"),
        default_gl_code="1101",
        default_require_proof=False,
        public_fields=(
            ProviderFieldSpec(
                key="pos_terminal_label",
                label_ar="مسمى الصندوق أو جهاز POS",
                label_en="Cashier Desk / POS Terminal Label",
                placeholder_ar="الصندوق الرئيسي — مبنى الإدارة",
                placeholder_en="Main Bursar Desk — Admin Building",
            ),
            ProviderFieldSpec(
                key="counter_location_ar",
                label_ar="موقع وساعات الدوام (عربي)",
                label_en="Counter Location & Hours (Arabic)",
                placeholder_ar="السبت – الخميس، 8:00 صباحاً – 2:00 ظهراً",
                placeholder_en="Sat–Thu, 8:00 AM – 2:00 PM",
            ),
            ProviderFieldSpec(
                key="counter_location_en",
                label_ar="موقع وساعات الدوام (إنجليزي)",
                label_en="Counter Location & Hours (English)",
                placeholder_ar="Main Finance Office, Sat–Thu 08:00–14:00",
                placeholder_en="Main Finance Office, Sat–Thu 08:00–14:00",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(),
    ),
    # --- Regional & Global Online Gateways ---
    PaymentProviderDefinition(
        code="STRIPE",
        category="CARD_GATEWAY",
        settlement_flow="INSTANT_API",
        adapter_type="STRIPE",
        name_ar="سترايب — بطاقات دولية و Apple Pay",
        name_en="Stripe (Global Cards & Apple Pay)",
        subtitle_ar="فيزا، ماستركارد، Apple Pay، Google Pay",
        subtitle_en="Visa, Mastercard, Apple Pay & Google Pay checkout",
        accent_color="#635BFF",
        default_currencies=("USD", "SAR", "AED", "EUR"),
        default_gl_code="1103",
        default_require_proof=False,
        public_fields=(
            ProviderFieldSpec(
                key="publishable_key",
                label_ar="المفتاح العام (Publishable Key)",
                label_en="Publishable Key",
                placeholder_ar="pk_test_... أو pk_live_...",
                placeholder_en="pk_test_... or pk_live_...",
                required=True,
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="secret_key",
                label_ar="المفتاح السري (Secret Key)",
                label_en="Secret Key",
                placeholder_ar="sk_test_... أو sk_live_...",
                placeholder_en="sk_test_... or sk_live_...",
                field_type="password",
                required=True,
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="سر توقيع Webhook (Signing Secret)",
                label_en="Webhook Signing Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="MOYASAR",
        category="CARD_GATEWAY",
        settlement_flow="INSTANT_API",
        adapter_type="REGIONAL_CARD",
        name_ar="مُيسّر — مدى / Apple Pay / فيزا",
        name_en="Moyasar (Mada / Apple Pay / Visa)",
        subtitle_ar="بوابة المدفوعات السعودية والخليجية (مدى، STC Pay، Apple Pay)",
        subtitle_en="Saudi & GCC online payments (Mada, Apple Pay, Visa/MC)",
        accent_color="#0EA5E9",
        default_currencies=("SAR", "USD", "AED"),
        default_gl_code="1103",
        default_require_proof=False,
        public_fields=(
            ProviderFieldSpec(
                key="publishable_key",
                label_ar="المفتاح العام (Publishable Key)",
                label_en="Publishable Key",
                placeholder_ar="pk_test_... أو pk_live_...",
                placeholder_en="pk_test_... or pk_live_...",
                required=True,
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="secret_key",
                label_ar="المفتاح السري (Secret Key)",
                label_en="Secret Key",
                placeholder_ar="sk_test_... أو sk_live_...",
                placeholder_en="sk_test_... or sk_live_...",
                field_type="password",
                required=True,
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="TAP",
        category="CARD_GATEWAY",
        settlement_flow="INSTANT_API",
        adapter_type="REGIONAL_CARD",
        name_ar="Tap Payments (تاب للمدفوعات)",
        name_en="Tap Payments",
        subtitle_ar="بوابة الشرق الأوسط (مدى، كي نت، بنفت، فيزا، ماستركارد)",
        subtitle_en="MENA online cards, Mada, KNET, Benefit & Apple Pay",
        accent_color="#16A34A",
        default_currencies=("SAR", "USD", "AED", "KWD"),
        default_gl_code="1103",
        default_require_proof=False,
        public_fields=(
            ProviderFieldSpec(
                key="public_key",
                label_ar="المفتاح العام (Public Key)",
                label_en="Public Key",
                placeholder_ar="pk_test_... أو pk_live_...",
                placeholder_en="pk_test_... or pk_live_...",
                required=True,
            ),
            ProviderFieldSpec(
                key="merchant_id",
                label_ar="معرّف التاجر (Merchant ID)",
                label_en="Merchant ID",
                placeholder_ar="1234567",
                placeholder_en="1234567",
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="secret_key",
                label_ar="المفتاح السري (Secret Key)",
                label_en="Secret Key",
                placeholder_ar="sk_test_... أو sk_live_...",
                placeholder_en="sk_test_... or sk_live_...",
                field_type="password",
                required=True,
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
    PaymentProviderDefinition(
        code="PAYTABS",
        category="CARD_GATEWAY",
        settlement_flow="INSTANT_API",
        adapter_type="REGIONAL_CARD",
        name_ar="باي تابس (PayTabs)",
        name_en="PayTabs",
        subtitle_ar="بوابة المدفوعات الإقليمية (السعودية، الإمارات، مصر، الأردن)",
        subtitle_en="MENA regional payment gateway (SAU, ARE, EGY, JOR, GLOBAL)",
        accent_color="#1D4ED8",
        default_currencies=("SAR", "USD", "AED", "EGP"),
        default_gl_code="1103",
        default_require_proof=False,
        public_fields=(
            ProviderFieldSpec(
                key="profile_id",
                label_ar="رقم الملف (Profile ID)",
                label_en="Profile ID",
                placeholder_ar="102938",
                placeholder_en="102938",
                required=True,
            ),
            ProviderFieldSpec(
                key="client_key",
                label_ar="مفتاح العميل (Client Key)",
                label_en="Client Key",
                placeholder_ar="CKM...",
                placeholder_en="CKM...",
            ),
            ProviderFieldSpec(
                key="region",
                label_ar="المنطقة (Region)",
                label_en="Region",
                placeholder_ar="SAU",
                placeholder_en="SAU",
                field_type="select",
                options=("SAU", "ARE", "EGY", "JOR", "OMN", "GLOBAL"),
            ),
            *_INSTRUCTIONS_FIELDS,
        ),
        secret_fields=(
            ProviderFieldSpec(
                key="server_key",
                label_ar="مفتاح الخادم السري (Server Key)",
                label_en="Server Key",
                placeholder_ar="S9JN...",
                placeholder_en="S9JN...",
                field_type="password",
                required=True,
            ),
            ProviderFieldSpec(
                key="webhook_secret",
                label_ar="مفتاح Webhook السري",
                label_en="Webhook Secret",
                placeholder_ar="whsec_...",
                placeholder_en="whsec_...",
                field_type="password",
            ),
        ),
    ),
)

PROVIDER_BY_CODE: Final[dict[str, PaymentProviderDefinition]] = {
    p.code: p for p in PAYMENT_PROVIDER_CATALOG
}

# Map legacy provider codes cleanly to canonical catalog entries
LEGACY_PROVIDER_ALIASES: Final[dict[str, str]] = {
    "BANK_TRANSFER": "BANK_EXCHANGE_TRANSFER",
    "BANK_TRANSFER_SLIP": "BANK_EXCHANGE_TRANSFER",
    "CASH": "CASHIER_POS",
    "KURIMI": "KURAIMI_MFLOOS",
    "KURAIMI": "KURAIMI_MFLOOS",
    "MFLOOS": "KURAIMI_MFLOOS",
}


def get_provider_definition(code: str | None) -> PaymentProviderDefinition | None:
    if not code:
        return None
    norm = code.strip().upper()
    if norm in PROVIDER_BY_CODE:
        return PROVIDER_BY_CODE[norm]
    alias = LEGACY_PROVIDER_ALIASES.get(norm)
    return PROVIDER_BY_CODE.get(alias) if alias else None


def list_provider_catalog_dicts() -> list[dict[str, Any]]:
    return [p.to_dict() for p in PAYMENT_PROVIDER_CATALOG]


# ------------------------------------------------------------------
# Secret Masking Helpers (NEVER return plaintext secrets in GET)
# ------------------------------------------------------------------
def mask_secret_value(raw_value: Any) -> str:
    text_val = str(raw_value or "").strip()
    if not text_val:
        return ""
    if len(text_val) <= 4:
        return "••••"
    return f"••••{text_val[-4:]}"


def build_masked_secrets_summary(secrets_dict: dict[str, Any] | None) -> dict[str, Any]:
    """Returns `has_secret`, `secret_masked`, `configured_secret_keys`, and per-key `masked_secrets`."""
    if not secrets_dict or not isinstance(secrets_dict, dict):
        return {
            "has_secret": False,
            "secret_masked": None,
            "configured_secret_keys": [],
            "masked_secrets": {},
        }
    masked_map: dict[str, str] = {}
    for k, v in secrets_dict.items():
        if v is not None and str(v).strip():
            masked_map[str(k)] = mask_secret_value(v)

    keys = sorted(masked_map.keys())
    primary: str | None = None
    for preferred in ("secret_key", "server_key", "api_secret", "api_key", "webhook_secret"):
        if preferred in masked_map:
            primary = masked_map[preferred]
            break
    if primary is None and keys:
        primary = masked_map[keys[0]]

    return {
        "has_secret": bool(keys),
        "secret_masked": primary,
        "configured_secret_keys": keys,
        "masked_secrets": masked_map,
    }


def validate_provider_configuration(
    *,
    provider_code: str,
    public_config: dict[str, Any] | None,
    secrets_dict: dict[str, Any] | None,
    supported_currencies: list[str] | None,
    is_sandbox: bool = True,
) -> dict[str, Any]:
    """Validates gateway public/secret configuration readiness without exposing secret values."""
    defn = get_provider_definition(provider_code)
    pub = public_config if isinstance(public_config, dict) else {}
    sec = secrets_dict if isinstance(secrets_dict, dict) else {}
    currencies = [str(c).strip().upper() for c in (supported_currencies or []) if str(c).strip()]

    checks: list[dict[str, Any]] = []
    warnings: list[str] = []
    errors: list[str] = []

    if not currencies:
        errors.append("At least one supported currency (e.g. YER, SAR, USD) must be selected.")
    else:
        checks.append({"check": "currencies", "ok": True, "detail": ", ".join(currencies)})

    if defn:
        for fld in defn.public_fields:
            val = str(pub.get(fld.key) or "").strip()
            if fld.required and not val:
                errors.append(f"Missing required public field: {fld.label_en} ({fld.key}).")
            elif val:
                checks.append({"check": f"public:{fld.key}", "ok": True, "detail": "configured"})

        for sfld in defn.secret_fields:
            val = str(sec.get(sfld.key) or "").strip()
            if sfld.required and not val:
                if is_sandbox:
                    warnings.append(
                        f"Secret '{sfld.key}' is not set yet (allowed in Sandbox mode, required for Live)."
                    )
                else:
                    errors.append(f"Missing required secret credential for Live mode: {sfld.label_en} ({sfld.key}).")
            elif val:
                checks.append({"check": f"secret:{sfld.key}", "ok": True, "detail": mask_secret_value(val)})

        if defn.category == "MOBILE_WALLET":
            has_collection_target = any(
                str(pub.get(k) or "").strip()
                for k in (
                    "account_yer",
                    "account_sar",
                    "account_usd",
                    "wallet_number",
                    "merchant_wallet_number",
                    "merchant_number",
                    "merchant_code",
                    "merchant_id",
                )
            )
            if not has_collection_target:
                warnings.append(
                    "No wallet number, merchant code, or currency account number configured yet for payers to copy."
                )
            else:
                checks.append({"check": "collection_target", "ok": True, "detail": "ready"})

        if defn.category == "BANK_TRANSFER":
            has_acct = any(
                str(pub.get(k) or "").strip()
                for k in ("iban", "account_yer", "account_sar", "account_usd")
            )
            if not has_acct:
                warnings.append("Configure at least one IBAN or currency account number (YER/SAR/USD).")
            else:
                checks.append({"check": "bank_account", "ok": True, "detail": "ready"})

        if defn.code == "STRIPE":
            pk = str(pub.get("publishable_key") or "").strip()
            sk = str(sec.get("secret_key") or "").strip()
            if pk and not (pk.startswith("pk_test_") or pk.startswith("pk_live_")):
                warnings.append("Stripe publishable_key typically starts with pk_test_ or pk_live_.")
            if sk and not (sk.startswith("sk_test_") or sk.startswith("sk_live_")):
                warnings.append("Stripe secret_key typically starts with sk_test_ or sk_live_.")
            if not is_sandbox and (pk.startswith("pk_test_") or sk.startswith("sk_test_")):
                errors.append("Live mode enabled with Stripe test keys (pk_test_/sk_test_).")
    else:
        checks.append({"check": "custom_provider", "ok": True, "detail": provider_code.upper()})

    ok = len(errors) == 0
    return {
        "ok": ok,
        "provider_code": provider_code.upper(),
        "mode": "SANDBOX" if is_sandbox else "LIVE",
        "checks": checks,
        "warnings": warnings,
        "errors": errors,
        "message_ar": (
            "فحص الإعدادات ناجح — القناة جاهزة للعمل."
            if ok and not warnings
            else "الإعدادات صالحة مع بعض التنبيهات الاختيارية."
            if ok
            else "يوجد نقص في بعض الحقول المطلوبة لتفعيل البوابة."
        ),
        "message_en": (
            "Configuration check passed — payment channel is ready."
            if ok and not warnings
            else "Configuration valid with optional warnings."
            if ok
            else "Configuration check failed — missing required fields."
        ),
    }


# ------------------------------------------------------------------
# Strict Magic-Byte Receipt / Transfer-Proof Upload Validator (<= 4 MB)
# ------------------------------------------------------------------
def detect_proof_mime_from_magic(raw_bytes: bytes) -> str | None:
    """Inspects true file magic bytes — ONLY PNG, JPEG, WEBP, or PDF are accepted."""
    if not raw_bytes or len(raw_bytes) < 8:
        return None
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    if raw_bytes.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def validate_and_store_payment_proof(
    *,
    scope_slug: str,
    subfolder: str,
    raw_bytes: bytes,
    original_filename: str | None = None,
    media_root: Path | str | None = None,
    url_prefix: str | None = None,
) -> dict[str, Any]:
    """Validates magic bytes (PNG/JPEG/WEBP/PDF, <= 4 MB) and stores under isolated UUID filename."""
    clean_scope = (scope_slug or "").strip().lower()
    if not _SAFE_SLUG_RE.fullmatch(clean_scope):
        raise ValueError("Invalid tenant/platform storage scope.")

    clean_sub = (subfolder or "payment_proofs").strip().lower()
    if not _SAFE_SLUG_RE.fullmatch(clean_sub):
        raise ValueError("Invalid media subfolder.")

    if not raw_bytes:
        raise ValueError("Uploaded transfer proof file is empty.")
    if len(raw_bytes) > MAX_PROOF_UPLOAD_BYTES:
        raise ValueError("Transfer proof exceeds maximum allowed size of 4 MB.")

    detected_mime = detect_proof_mime_from_magic(raw_bytes)
    if not detected_mime or detected_mime not in PROOF_MIME_TO_EXT:
        raise ValueError(
            "Invalid or spoofed file content. Only genuine PNG, JPEG, WEBP, or PDF receipts are allowed."
        )

    ext = PROOF_MIME_TO_EXT[detected_mime]
    root = Path(media_root if media_root is not None else os.getenv("MEDIA_ROOT", "/app/media")).resolve()
    dest_dir = (root / clean_scope / clean_sub).resolve()
    if not dest_dir.is_relative_to(root):
        raise ValueError("Resolved proof directory escapes MEDIA_ROOT.")
    dest_dir.mkdir(parents=True, exist_ok=True)

    safe_filename = f"proof_{uuid4().hex}{ext}"
    dest_path = (dest_dir / safe_filename).resolve()
    if not dest_path.is_relative_to(dest_dir):
        raise ValueError("Resolved proof filename escapes confined storage directory.")

    dest_path.write_bytes(raw_bytes)
    checksum = hashlib.sha256(raw_bytes).hexdigest()
    public_url = (
        f"{url_prefix.rstrip('/')}/{safe_filename}"
        if url_prefix
        else f"/media/{clean_scope}/{clean_sub}/{safe_filename}"
    )

    return {
        "filename": safe_filename,
        "original_filename": Path(original_filename or safe_filename).name[:200],
        "mime_type": detected_mime,
        "size_bytes": len(raw_bytes),
        "checksum_sha256": checksum,
        "public_url": public_url,
        "disk_path": str(dest_path),
    }


def resolve_confined_proof_file(
    *,
    scope_slug: str,
    subfolder: str,
    filename: str,
    media_root: Path | str | None = None,
) -> tuple[Path, str]:
    clean_scope = (scope_slug or "").strip().lower()
    clean_sub = (subfolder or "payment_proofs").strip().lower()
    clean_name = (filename or "").strip()
    if not _SAFE_SLUG_RE.fullmatch(clean_scope) or not _SAFE_SLUG_RE.fullmatch(clean_sub):
        raise ValueError("Invalid storage scope.")
    if not _SAFE_PROOF_FILENAME_RE.fullmatch(clean_name):
        raise ValueError("Invalid proof filename.")

    root = Path(media_root if media_root is not None else os.getenv("MEDIA_ROOT", "/app/media")).resolve()
    dest_dir = (root / clean_scope / clean_sub).resolve()
    target = (dest_dir / clean_name).resolve()
    if not target.is_relative_to(dest_dir) or not target.is_file():
        raise FileNotFoundError("Proof file not found.")
    mime = PROOF_EXT_TO_MIME.get(target.suffix.lower(), "application/octet-stream")
    return target, mime
