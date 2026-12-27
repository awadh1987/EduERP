"""Unified BasePaymentAdapter interface, DTOs, and HMAC-SHA256 webhook verification primitives (Phase E10.3)."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Final

MONEY_QUANT: Final[Decimal] = Decimal("0.01")
DEFAULT_WEBHOOK_REPLAY_WINDOW_SECONDS: Final[int] = max(
    30, int(os.getenv("PAYMENT_WEBHOOK_REPLAY_WINDOW_SECONDS", "300"))
)


def quantize_payment_amount(value: Decimal | float | int | str) -> Decimal:
    """Rounds monetary amounts deterministically to 2 decimal places using ROUND_HALF_UP."""
    amt = Decimal(str(value)).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    if amt <= Decimal("0.00"):
        raise ValueError("Payment amount must be strictly positive.")
    return amt


def normalize_headers(headers: dict[str, str] | None) -> dict[str, str]:
    """Returns a lowercase-keyed header dictionary for case-insensitive lookup."""
    if not headers:
        return {}
    return {str(k).strip().lower(): str(v).strip() for k, v in headers.items() if k is not None and v is not None}


def verify_hmac_sha256_signature(
    *,
    secret: str,
    raw_body: bytes,
    signature: str | None,
    timestamp: str | None = None,
    require_timestamp: bool = False,
    now_ts: int | None = None,
    max_skew_seconds: int = DEFAULT_WEBHOOK_REPLAY_WINDOW_SECONDS,
) -> tuple[bool, str]:
    """Verifies constant-time HMAC-SHA256 webhook signatures with optional replay-window validation.

    When `timestamp` is provided, verifies `HMAC_SHA256(secret, f"{timestamp}.".encode() + raw_body)`
    and enforces `abs(now_ts - req_ts) <= max_skew_seconds`.
    When `timestamp` is omitted and `require_timestamp` is False, verifies `HMAC_SHA256(secret, raw_body)`.
    """
    clean_secret = (secret or "").strip()
    if not clean_secret:
        return False, "Gateway webhook secret is not configured."

    clean_sig = (signature or "").strip()
    if not clean_sig:
        return False, "Missing webhook signature header."
    if clean_sig.lower().startswith("sha256="):
        clean_sig = clean_sig[7:].strip()

    clean_ts = (timestamp or "").strip()
    if clean_ts:
        try:
            req_ts = int(clean_ts)
        except ValueError:
            return False, "Invalid webhook timestamp header (must be Unix epoch seconds)."
        current_ts = int(time.time()) if now_ts is None else int(now_ts)
        if abs(current_ts - req_ts) > max(1, int(max_skew_seconds)):
            return False, "Webhook timestamp outside allowed replay window."
        signed_payload = f"{req_ts}.".encode("utf-8") + raw_body
    else:
        if require_timestamp:
            return False, "Missing webhook timestamp header."
        signed_payload = raw_body

    expected = hmac.new(
        clean_secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected.lower(), clean_sig.lower()):
        return False, "Invalid HMAC-SHA256 webhook signature."
    return True, "OK"


@dataclass(slots=True)
class GatewayConfig:
    provider: str
    adapter_type: str
    is_sandbox: bool = True
    public_config: dict[str, Any] = field(default_factory=dict)
    secret_credentials: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class CheckoutRequest:
    amount: Decimal
    currency_code: str
    reference_id: str
    idempotency_key: str
    description_en: str = "School Education Cloud Payment"
    description_ar: str = "دفعة عبر سحابة التعليم المدرسي"
    customer_name: str | None = None
    customer_email: str | None = None
    customer_phone: str | None = None
    return_url: str | None = None
    callback_url: str | None = None
    tenant_slug: str | None = None
    payment_purpose: str = "STUDENT_INVOICE"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class CheckoutResponse:
    provider: str
    adapter_type: str
    checkout_session_id: str
    provider_reference: str
    status: str  # INITIATED | PENDING_OTP | PENDING_VERIFICATION | COMPLETED
    amount: Decimal
    currency_code: str
    checkout_url: str | None = None
    requires_maker_checker: bool = False
    proof_attachment_url: str | None = None
    instructions_en: str | None = None
    instructions_ar: str | None = None
    provider_payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "adapter_type": self.adapter_type,
            "checkout_session_id": self.checkout_session_id,
            "provider_reference": self.provider_reference,
            "status": self.status,
            "amount": float(self.amount),
            "currency_code": self.currency_code,
            "checkout_url": self.checkout_url,
            "requires_maker_checker": self.requires_maker_checker,
            "proof_attachment_url": self.proof_attachment_url,
            "instructions_en": self.instructions_en,
            "instructions_ar": self.instructions_ar,
            "provider_payload": self.provider_payload,
        }


@dataclass(slots=True)
class WebhookVerificationResult:
    valid: bool
    reason: str
    provider: str
    event_id: str | None = None
    event_type: str | None = None
    status: str | None = None  # SUCCEEDED | FAILED | PENDING | REFUNDED
    amount: Decimal | None = None
    currency_code: str | None = None
    reference_id: str | None = None
    provider_reference: str | None = None
    payment_purpose: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PaymentStatusResponse:
    provider: str
    provider_reference: str
    status: str  # PENDING | SUCCEEDED | FAILED | REFUNDED | PENDING_VERIFICATION
    amount: Decimal | None = None
    currency_code: str | None = None
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RefundRequest:
    provider_reference: str
    amount: Decimal
    currency_code: str
    idempotency_key: str
    reason: str = "Customer requested refund"


@dataclass(slots=True)
class RefundResponse:
    provider: str
    refund_id: str
    provider_reference: str
    amount: Decimal
    currency_code: str
    status: str  # REFUNDED | PENDING_REFUND
    raw_payload: dict[str, Any] = field(default_factory=dict)


def parse_json_webhook_body(raw_body: bytes) -> dict[str, Any]:
    """Safely decodes a JSON webhook body into a dictionary."""
    if not raw_body:
        return {}
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except (UnicodeDecodeError, ValueError):
        return {}


class BasePaymentAdapter(ABC):
    """Unified payment gateway adapter contract for SaaS billing and per-tenant collections."""

    adapter_type: str = "BASE"

    def __init__(self, config: GatewayConfig) -> None:
        self.config = config
        self.provider = config.provider.strip().upper()

    @abstractmethod
    def create_checkout(self, request: CheckoutRequest) -> CheckoutResponse:
        """Initiates a checkout session, wallet voucher/OTP prompt, or manual payment record."""

    @abstractmethod
    def verify_webhook(
        self,
        raw_body: bytes,
        headers: dict[str, str],
        *,
        now_ts: int | None = None,
    ) -> WebhookVerificationResult:
        """Validates inbound webhook authenticity and normalizes event metadata."""

    @abstractmethod
    def query_status(self, provider_reference: str) -> PaymentStatusResponse:
        """Queries current settlement status for a provider transaction reference."""

    @abstractmethod
    def refund(self, request: RefundRequest) -> RefundResponse:
        """Issues a full or partial refund against a settled provider reference."""
