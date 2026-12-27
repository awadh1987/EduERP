"""Pluggable Payment Gateway Adapters Package (Phase E10.3)."""
from __future__ import annotations

from app.modules.payments.adapters.base import (
    BasePaymentAdapter,
    CheckoutRequest,
    CheckoutResponse,
    GatewayConfig,
    PaymentStatusResponse,
    RefundRequest,
    RefundResponse,
    WebhookVerificationResult,
    quantize_payment_amount,
    verify_hmac_sha256_signature,
)
from app.modules.payments.adapters.cards import RegionalCardAdapter, StripeAdapter
from app.modules.payments.adapters.offline import (
    BankTransferAdapter,
    CashAdapter,
    ChequeAdapter,
    assert_bank_slip_url_confined,
    validate_and_store_confined_bank_slip,
)
from app.modules.payments.adapters.registry import (
    ADAPTER_CLASSES,
    PROVIDER_DEFAULT_ADAPTER_TYPE,
    get_payment_adapter,
    resolve_adapter_type,
)
from app.modules.payments.adapters.wallets import MobileWalletAdapter

__all__ = [
    "ADAPTER_CLASSES",
    "PROVIDER_DEFAULT_ADAPTER_TYPE",
    "BasePaymentAdapter",
    "GatewayConfig",
    "CheckoutRequest",
    "CheckoutResponse",
    "WebhookVerificationResult",
    "PaymentStatusResponse",
    "RefundRequest",
    "RefundResponse",
    "StripeAdapter",
    "RegionalCardAdapter",
    "MobileWalletAdapter",
    "BankTransferAdapter",
    "CashAdapter",
    "ChequeAdapter",
    "get_payment_adapter",
    "resolve_adapter_type",
    "quantize_payment_amount",
    "verify_hmac_sha256_signature",
    "validate_and_store_confined_bank_slip",
    "assert_bank_slip_url_confined",
]
