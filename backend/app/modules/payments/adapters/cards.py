"""Global & Regional Card Payment Adapters (Stripe, PayTabs, Moyasar, HyperPay) (Phase E10.3)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from decimal import Decimal
from typing import Any

from app.modules.payments.adapters.base import (
    BasePaymentAdapter,
    CheckoutRequest,
    CheckoutResponse,
    DEFAULT_WEBHOOK_REPLAY_WINDOW_SECONDS,
    PaymentStatusResponse,
    RefundRequest,
    RefundResponse,
    WebhookVerificationResult,
    normalize_headers,
    parse_json_webhook_body,
    quantize_payment_amount,
    verify_hmac_sha256_signature,
)


def _normalize_webhook_status(raw_status: Any, event_type: str = "") -> str:
    st = str(raw_status or "").strip().upper()
    ev = (event_type or "").strip().lower()
    if st in {"SUCCEEDED", "PAID", "CAPTURED", "COMPLETED", "A", "SUCCESS", "000.000.000"} or ev in {
        "checkout.session.completed",
        "payment_intent.succeeded",
        "payment.succeeded",
        "payment.paid",
    }:
        return "SUCCEEDED"
    if st in {"REFUNDED", "REVERSED"} or "refund" in ev:
        return "REFUNDED"
    if st in {"FAILED", "DECLINED", "CANCELLED", "VOIDED", "E", "D"} or "fail" in ev:
        return "FAILED"
    return "PENDING"


class StripeAdapter(BasePaymentAdapter):
    """Global card checkout adapter compatible with Stripe Checkout Sessions & Stripe-Signature HMAC."""

    adapter_type = "STRIPE"

    def create_checkout(self, request: CheckoutRequest) -> CheckoutResponse:
        amt = quantize_payment_amount(request.amount)
        cur = request.currency_code.strip().upper()
        prefix = "cs_test_" if self.config.is_sandbox else "cs_live_"
        session_id = f"{prefix}{secrets.token_hex(12)}"
        base_checkout = (
            self.config.public_config.get("checkout_base_url")
            or ("https://checkout.stripe.com/c/pay" if not self.config.is_sandbox else "https://checkout.stripe.com/test/pay")
        ).rstrip("/")
        checkout_url = f"{base_checkout}/{session_id}"

        return CheckoutResponse(
            provider=self.provider or "STRIPE",
            adapter_type=self.adapter_type,
            checkout_session_id=session_id,
            provider_reference=session_id,
            status="INITIATED",
            amount=amt,
            currency_code=cur,
            checkout_url=checkout_url,
            requires_maker_checker=False,
            instructions_en="Complete your card payment securely via Stripe Checkout.",
            instructions_ar="أكمل الدفع بالبطاقة البنكية بأمان عبر بوابة Stripe.",
            provider_payload={
                "mode": "payment",
                "amount_minor_units": int(amt * Decimal("100")),
                "currency": cur.lower(),
                "client_reference_id": request.reference_id,
                "idempotency_key": request.idempotency_key,
                "success_url": request.return_url,
                "metadata": {
                    **request.metadata,
                    "reference_id": request.reference_id,
                    "payment_purpose": request.payment_purpose,
                },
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
        secret = str(self.config.secret_credentials.get("webhook_secret") or "").strip()
        if not secret:
            return WebhookVerificationResult(
                valid=False,
                reason="Stripe webhook_secret is not configured.",
                provider=self.provider,
            )

        stripe_sig = hdrs.get("stripe-signature")
        if stripe_sig:
            parts: dict[str, list[str]] = {}
            for item in stripe_sig.split(","):
                if "=" in item:
                    k, v = item.split("=", 1)
                    parts.setdefault(k.strip(), []).append(v.strip())
            ts_list = parts.get("t", [])
            v1_list = parts.get("v1", [])
            if not ts_list or not v1_list:
                return WebhookVerificationResult(
                    valid=False,
                    reason="Malformed Stripe-Signature header (missing t or v1).",
                    provider=self.provider,
                )
            ts_str = ts_list[0]
            try:
                req_ts = int(ts_str)
            except ValueError:
                return WebhookVerificationResult(
                    valid=False,
                    reason="Invalid Stripe-Signature timestamp.",
                    provider=self.provider,
                )
            current_ts = int(time.time()) if now_ts is None else int(now_ts)
            if abs(current_ts - req_ts) > DEFAULT_WEBHOOK_REPLAY_WINDOW_SECONDS:
                return WebhookVerificationResult(
                    valid=False,
                    reason="Stripe webhook timestamp outside allowed replay window.",
                    provider=self.provider,
                )
            signed_payload = f"{req_ts}.".encode("utf-8") + raw_body
            expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
            if not any(hmac.compare_digest(expected, cand) for cand in v1_list):
                return WebhookVerificationResult(
                    valid=False,
                    reason="Invalid Stripe-Signature HMAC-SHA256 digest.",
                    provider=self.provider,
                )
        else:
            ok, reason = verify_hmac_sha256_signature(
                secret=secret,
                raw_body=raw_body,
                signature=hdrs.get("x-webhook-signature"),
                timestamp=hdrs.get("x-webhook-timestamp"),
                require_timestamp=bool(hdrs.get("x-webhook-timestamp")),
                now_ts=now_ts,
            )
            if not ok:
                return WebhookVerificationResult(valid=False, reason=reason, provider=self.provider)

        payload = parse_json_webhook_body(raw_body)
        data_obj = payload.get("data", {}).get("object", {}) if isinstance(payload.get("data"), dict) else {}
        metadata = dict(data_obj.get("metadata") or payload.get("metadata") or {})
        event_id = str(payload.get("event_id") or payload.get("id") or "").strip() or None
        event_type = str(payload.get("event_type") or payload.get("type") or "payment.succeeded").strip()

        raw_amount = payload.get("amount")
        if raw_amount is None and data_obj.get("amount_total") is not None:
            raw_amount = Decimal(str(data_obj["amount_total"])) / Decimal("100")
        elif raw_amount is None and data_obj.get("amount") is not None:
            raw_amount = Decimal(str(data_obj["amount"])) / Decimal("100")

        amt = quantize_payment_amount(raw_amount) if raw_amount is not None else None
        currency = str(
            payload.get("currency_code")
            or data_obj.get("currency")
            or payload.get("currency")
            or "USD"
        ).strip().upper()
        ref_id = str(
            payload.get("reference_id")
            or payload.get("invoice_id")
            or data_obj.get("client_reference_id")
            or metadata.get("reference_id")
            or metadata.get("invoice_id")
            or ""
        ).strip() or None
        provider_ref = str(
            payload.get("provider_reference")
            or payload.get("transaction_id")
            or data_obj.get("payment_intent")
            or data_obj.get("id")
            or event_id
            or ""
        ).strip() or None

        return WebhookVerificationResult(
            valid=True,
            reason="OK",
            provider=self.provider,
            event_id=event_id,
            event_type=event_type,
            status=_normalize_webhook_status(payload.get("status") or data_obj.get("payment_status"), event_type),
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
        inferred = "SUCCEEDED" if ref.startswith(("pi_", "cs_paid_", "ch_")) else "PENDING"
        return PaymentStatusResponse(
            provider=self.provider,
            provider_reference=ref,
            status=inferred,
            raw_payload={"sandbox": self.config.is_sandbox, "reference": ref},
        )

    def refund(self, request: RefundRequest) -> RefundResponse:
        amt = quantize_payment_amount(request.amount)
        refund_id = f"re_{secrets.token_hex(10)}"
        return RefundResponse(
            provider=self.provider,
            refund_id=refund_id,
            provider_reference=request.provider_reference,
            amount=amt,
            currency_code=request.currency_code.strip().upper(),
            status="REFUNDED",
            raw_payload={
                "idempotency_key": request.idempotency_key,
                "reason": request.reason,
                "sandbox": self.config.is_sandbox,
            },
        )


class RegionalCardAdapter(BasePaymentAdapter):
    """MENA/GCC Regional Card Adapter compatible with PayTabs, Moyasar, and HyperPay REST + HMAC-SHA256."""

    adapter_type = "REGIONAL_CARD"

    _DEFAULT_ENDPOINTS: dict[str, str] = {
        "PAYTABS": "https://secure.paytabs.sa/payment/request",
        "MOYASAR": "https://api.moyasar.com/v1/invoices",
        "HYPERPAY": "https://eu-prod.oppwa.com/v1/checkouts",
        "REGIONAL_CARD": "https://gateway.regional-cards.example/v1/checkouts",
    }

    def create_checkout(self, request: CheckoutRequest) -> CheckoutResponse:
        amt = quantize_payment_amount(request.amount)
        cur = request.currency_code.strip().upper()
        tran_ref = f"{self.provider[:3].upper()}-{secrets.token_hex(8).upper()}"
        api_base = (
            self.config.public_config.get("api_base_url")
            or self._DEFAULT_ENDPOINTS.get(self.provider, self._DEFAULT_ENDPOINTS["REGIONAL_CARD"])
        ).rstrip("/")
        checkout_url = f"{api_base}/hosted/{tran_ref}"
        profile_id = self.config.public_config.get("profile_id") or self.config.secret_credentials.get("profile_id")

        return CheckoutResponse(
            provider=self.provider,
            adapter_type=self.adapter_type,
            checkout_session_id=tran_ref,
            provider_reference=tran_ref,
            status="INITIATED",
            amount=amt,
            currency_code=cur,
            checkout_url=checkout_url,
            requires_maker_checker=False,
            instructions_en=f"Complete your Mada/Visa/Mastercard payment via {self.provider}.",
            instructions_ar=f"أكمل الدفع ببطاقة مدى أو فيزا أو ماستركارد عبر {self.provider}.",
            provider_payload={
                "profile_id": profile_id,
                "tran_type": "sale",
                "tran_class": "ecom",
                "cart_id": request.reference_id,
                "cart_currency": cur,
                "cart_amount": f"{amt:.2f}",
                "cart_description": request.description_en,
                "callback": request.callback_url,
                "return": request.return_url,
                "idempotency_key": request.idempotency_key,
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
            or self.config.secret_credentials.get("server_key")
            or self.config.secret_credentials.get("secret_key")
            or ""
        ).strip()
        signature = (
            hdrs.get("x-webhook-signature")
            or hdrs.get("signature")
            or hdrs.get("x-paytabs-signature")
            or hdrs.get("x-moyasar-signature")
            or hdrs.get("x-hyperpay-signature")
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
        payment_result = payload.get("payment_result") if isinstance(payload.get("payment_result"), dict) else {}
        metadata = dict(payload.get("metadata") or {})

        event_id = str(
            payload.get("event_id")
            or payload.get("id")
            or payload.get("tran_ref")
            or ""
        ).strip() or None
        event_type = str(payload.get("event_type") or payload.get("type") or "regional_card.payment").strip()
        raw_status = (
            payload.get("status")
            or payment_result.get("response_status")
            or (payload.get("result") or {}).get("code")
        )
        raw_amount = payload.get("amount") or payload.get("cart_amount") or payload.get("tran_total")
        amt = quantize_payment_amount(raw_amount) if raw_amount is not None else None
        currency = str(
            payload.get("currency_code")
            or payload.get("cart_currency")
            or payload.get("currency")
            or "SAR"
        ).strip().upper()
        ref_id = str(
            payload.get("reference_id")
            or payload.get("invoice_id")
            or payload.get("cart_id")
            or metadata.get("reference_id")
            or metadata.get("invoice_id")
            or ""
        ).strip() or None
        provider_ref = str(
            payload.get("provider_reference")
            or payload.get("tran_ref")
            or payload.get("transaction_id")
            or event_id
            or ""
        ).strip() or None

        return WebhookVerificationResult(
            valid=True,
            reason="OK",
            provider=self.provider,
            event_id=event_id,
            event_type=event_type,
            status=_normalize_webhook_status(raw_status, event_type),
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
            raw_payload={"sandbox": self.config.is_sandbox, "tran_ref": ref},
        )

    def refund(self, request: RefundRequest) -> RefundResponse:
        amt = quantize_payment_amount(request.amount)
        refund_id = f"RF-{self.provider[:3].upper()}-{secrets.token_hex(6).upper()}"
        return RefundResponse(
            provider=self.provider,
            refund_id=refund_id,
            provider_reference=request.provider_reference,
            amount=amt,
            currency_code=request.currency_code.strip().upper(),
            status="REFUNDED",
            raw_payload={
                "tran_type": "refund",
                "idempotency_key": request.idempotency_key,
                "reason": request.reason,
            },
        )
