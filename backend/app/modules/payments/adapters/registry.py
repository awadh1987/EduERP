"""Pluggable Payment Gateway Adapter Registry & Factory (Phase E10.3)."""
from __future__ import annotations

from typing import Any, Final

from app.modules.payments.adapters.base import BasePaymentAdapter, GatewayConfig
from app.modules.payments.adapters.cards import RegionalCardAdapter, StripeAdapter
from app.modules.payments.adapters.offline import (
    BankTransferAdapter,
    CashAdapter,
    ChequeAdapter,
)
from app.modules.payments.adapters.wallets import MobileWalletAdapter

ADAPTER_CLASSES: Final[dict[str, type[BasePaymentAdapter]]] = {
    "STRIPE": StripeAdapter,
    "REGIONAL_CARD": RegionalCardAdapter,
    "MOBILE_WALLET": MobileWalletAdapter,
    "BANK_TRANSFER": BankTransferAdapter,
    "CASH": CashAdapter,
    "CHEQUE": ChequeAdapter,
}

PROVIDER_DEFAULT_ADAPTER_TYPE: Final[dict[str, str]] = {
    "STRIPE": "STRIPE",
    "PAYTABS": "REGIONAL_CARD",
    "MOYASAR": "REGIONAL_CARD",
    "TAP": "REGIONAL_CARD",
    "HYPERPAY": "REGIONAL_CARD",
    "REGIONAL_CARD": "REGIONAL_CARD",
    "KURAIMI_MFLOOS": "MOBILE_WALLET",
    "JAWALI": "MOBILE_WALLET",
    "FLOOSAK": "MOBILE_WALLET",
    "ONECASH": "MOBILE_WALLET",
    "JAIB": "MOBILE_WALLET",
    "SABACASH": "MOBILE_WALLET",
    "CASH_WALLET": "MOBILE_WALLET",
    "MOBILE_WALLET": "MOBILE_WALLET",
    "BANK_TRANSFER": "BANK_TRANSFER",
    "BANK_EXCHANGE_TRANSFER": "BANK_TRANSFER",
    "CASH": "CASH",
    "CASHIER_POS": "CASH",
    "CHEQUE": "CHEQUE",
}


def resolve_adapter_type(provider: str, adapter_type: str | None = None) -> str:
    """Resolves canonical adapter_type from explicit value or well-known provider code."""
    if adapter_type and adapter_type.strip():
        cand = adapter_type.strip().upper()
        if cand not in ADAPTER_CLASSES:
            raise ValueError(
                f"Unsupported adapter_type '{adapter_type}'. Expected one of {sorted(ADAPTER_CLASSES)}."
            )
        return cand

    prov = (provider or "").strip().upper()
    resolved = PROVIDER_DEFAULT_ADAPTER_TYPE.get(prov)
    if not resolved:
        raise ValueError(
            f"Cannot infer adapter_type for provider '{provider}'. Specify adapter_type explicitly."
        )
    return resolved


def get_payment_adapter(
    *,
    provider: str,
    adapter_type: str | None = None,
    is_sandbox: bool = True,
    public_config: dict[str, Any] | None = None,
    secret_credentials: dict[str, Any] | None = None,
) -> BasePaymentAdapter:
    """Instantiates the concrete BasePaymentAdapter for a configured gateway."""
    norm_provider = (provider or "").strip().upper()
    if not norm_provider:
        raise ValueError("Gateway provider identifier is required.")
    norm_type = resolve_adapter_type(norm_provider, adapter_type)
    adapter_cls = ADAPTER_CLASSES[norm_type]
    cfg = GatewayConfig(
        provider=norm_provider,
        adapter_type=norm_type,
        is_sandbox=bool(is_sandbox),
        public_config=dict(public_config or {}),
        secret_credentials=dict(secret_credentials or {}),
    )
    return adapter_cls(cfg)
