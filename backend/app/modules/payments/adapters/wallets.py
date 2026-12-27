"""Local Mobile Wallet Payment Adapter (Jawali, Floosak, OneCash, Generic OTP/Voucher Wallets) (Phase E10.3)."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from app.modules.payments.adapters.base import (
    BasePaymentAdapter,
    CheckoutRequest,
    CheckoutResponse,
    PaymentStatusResponse,
    RefundRequest,
    RefundResponse,
    WebhookVerificationResult,
    normalize_headers,
    parse_json_webhook_body,
    quantize_payment_amount,
    verify_hmac_sha256_signature,
)


class MobileWalletAdapter(BasePaymentAdapter):
    """Configurable adapter for Jawali, Floosak, OneCash, and generic OTP/voucher mobile wallets."""

    adapter_type = "MOBILE_WALLET"

    _WALLET_LABELS: dict[str, tuple[str, str]] = {
        "JAWALI": ("Jawali Mobile Wallet", "محفظة جوالي"),
        "FLOOSAK": ("Floosak Mobile Wallet", "محفظة فلوسك"),
        "ONECASH": ("OneCash Mobile Wallet", "محفظة ون كاش"),
        "MOBILE_WALLET": ("Local Mobile Wallet", "المحفظة الإلكترونية المحلية"),
    }

    def create_checkout(self, request: CheckoutRequest) -> CheckoutResponse:
        amt = quantize_payment_amount(request.amount)
        cur = request.currency_code.strip().upper()
        wallet_flow = str(self.config.public_config.get("wallet_flow") or "OTP_VOUCHER").strip().upper()
        merchant_code = str(
            self.config.public_config.get("merchant_code")
            or self.config.public_config.get("agent_code")
            or "MERCHANT-DEFAULT"
        ).strip()
        voucher_prefix = self.provider[:3].upper()
        voucher_code = f"{voucher_prefix}-{secrets.randbelow(900000) + 100000}"
        session_id = f"WAL-{voucher_prefix}-{secrets.token_hex(8).upper()}"
        expires_at = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
        label_en, label_ar = self._WALLET_LABELS.get(
            self.provider, (f"{self.provider} Wallet", f"محفظة {self.provider}")
        )
        wallet_phone = request.customer_phone or str(request.metadata.get("wallet_phone") or "").strip() or None

        return CheckoutResponse(
            provider=self.provider,
            adapter_type=self.adapter_type,
            checkout_session_id=session_id,
            provider_reference=voucher_code,
            status="PENDING_OTP",
            amount=amt,
            currency_code=cur,
            checkout_url=None,
            requires_maker_checker=False,
            instructions_en=(
                f"Confirm payment of {amt:.2f} {cur} in {label_en} using voucher/OTP code "
                f"{voucher_code} (Merchant: {merchant_code})."
            ),
            instructions_ar=(
                f"قم بتأكيد سداد مبلغ {amt:.2f} {cur} عبر {label_ar} باستخدام رمز القسيمة/التحقق "
                f"{voucher_code} (التاجر: {merchant_code})."
            ),
            provider_payload={
                "wallet_provider": self.provider,
                "wallet_flow": wallet_flow,
                "merchant_code": merchant_code,
                "voucher_code": voucher_code,
                "otp_required": True,
                "wallet_phone": wallet_phone,
                "expires_at": expires_at,
                "reference_id": request.reference_id,
                "idempotency_key": request.idempotency_key,
                "callback_url": request.callback_url,
                "sandbox": self.config.is_sandbox,
            },
        )

    def verify_webhook(
        self,
        raw_body: bytes,
        headers: dict[str, str],
        *,
        now_ts: int | None = None,
    ) -> WebhookVerificationResult:
        hdrs = normalize_headers(headers)
        secret = str(
            self.config.secret_credentials.get("webhook_secret")
            or self.config.secret_credentials.get("api_secret")
            or ""
        ).strip()
        signature = (
            hdrs.get("x-webhook-signature")
            or hdrs.get("x-wallet-signature")
            or hdrs.get("signature")
        )
        timestamp = hdrs.get("x-webhook-timestamp") or hdrs.get("x-timestamp")

        ok, reason = verify_hmac_sha256_signature(
            secret=secret,
            raw_body=raw_body,
            signature=signature,
            timestamp=timestamp,
            require_timestamp=bool(timestamp),
            now_ts=now_ts,
        )
        if not ok:
            return WebhookVerificationResult(valid=False, reason=reason, provider=self.provider)

        payload = parse_json_webhook_body(raw_body)
        metadata = dict(payload.get("metadata") or {})
        event_id = str(
            payload.get("event_id")
            or payload.get("transaction_id")
            or payload.get("voucher_ref")
            or ""
        ).strip() or None
        event_type = str(payload.get("event_type") or "wallet.payment.completed").strip()
        raw_status = str(payload.get("status") or "SUCCEEDED").strip().upper()
        norm_status = (
            "SUCCEEDED"
            if raw_status in {"SUCCEEDED", "COMPLETED", "PAID", "SUCCESS"}
            else ("REFUNDED" if raw_status == "REFUNDED" else ("FAILED" if raw_status in {"FAILED", "REJECTED", "EXPIRED"} else "PENDING"))
        )

        raw_amount = payload.get("amount")
        amt = quantize_payment_amount(raw_amount) if raw_amount is not None else None
        currency = str(payload.get("currency_code") or payload.get("currency") or "YER").strip().upper()
        ref_id = str(
            payload.get("reference_id")
            or payload.get("invoice_id")
            or metadata.get("reference_id")
            or metadata.get("invoice_id")
            or ""
        ).strip() or None
        provider_ref = str(
            payload.get("provider_reference")
            or payload.get("transaction_id")
            or payload.get("voucher_code")
            or event_id
            or ""
        ).strip() or None

        return WebhookVerificationResult(
            valid=True,
            reason="OK",
            provider=self.provider,
            event_id=event_id,
            event_type=event_type,
            status=norm_status,
            amount=amt,
            currency_code=currency,
            reference_id=ref_id,
            provider_reference=provider_ref,
            payment_purpose=str(
                payload.get("payment_purpose") or metadata.get("payment_purpose") or "STUDENT_INVOICE"
            ).strip().upper(),
            metadata=metadata,
            raw_payload=payload,
        )

    def query_status(self, provider_reference: str) -> PaymentStatusResponse:
        ref = provider_reference.strip()
        if not ref:
            raise ValueError("provider_reference is required.")
        return PaymentStatusResponse(
            provider=self.provider,
            provider_reference=ref,
            status="PENDING",
            raw_payload={"wallet_provider": self.provider, "voucher_or_ref": ref},
        )

    def refund(self, request: RefundRequest) -> RefundResponse:
        amt = quantize_payment_amount(request.amount)
        refund_id = f"WAL-RF-{secrets.token_hex(6).upper()}"
        return RefundResponse(
            provider=self.provider,
            refund_id=refund_id,
            provider_reference=request.provider_reference,
            amount=amt,
            currency_code=request.currency_code.strip().upper(),
            status="REFUNDED",
            raw_payload={
                "wallet_provider": self.provider,
                "idempotency_key": request.idempotency_key,
                "reason": request.reason,
            },
        )
