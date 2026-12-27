"""Offline & Manual Payment Adapters (Bank Transfer Slip, Cash, Cheque) (Phase E10.3)."""
from __future__ import annotations

import hashlib
import os
import re
import secrets
from pathlib import Path
from typing import Any, Final
from uuid import uuid4

from app.modules.payments.adapters.base import (
    BasePaymentAdapter,
    CheckoutRequest,
    CheckoutResponse,
    PaymentStatusResponse,
    RefundRequest,
    RefundResponse,
    WebhookVerificationResult,
    quantize_payment_amount,
)

ALLOWED_RECEIPT_SLIP_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
)
MAX_RECEIPT_SLIP_BYTES: Final[int] = 10 * 1024 * 1024  # 10 MB
_TENANT_SLUG_SAFE_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


def validate_and_store_confined_bank_slip(
    *,
    tenant_slug: str,
    original_filename: str,
    file_bytes: bytes,
    media_root: Path | str | None = None,
) -> dict[str, Any]:
    """Stores a bank-transfer slip strictly confined to `<MEDIA_ROOT>/{tenant_slug}/receipts/`.

    Rejects:
      - Path traversal (`..`, `/`, `\\`, null bytes) in tenant_slug or filename
      - Disallowed file extensions (only .jpg, .jpeg, .png, .webp, .pdf)
      - Empty or >10MB files
      - Any resolved destination escaping `<MEDIA_ROOT>/{tenant_slug}/receipts/`
    """
    raw_slug = (tenant_slug or "").strip().lower()
    if (
        not raw_slug
        or ".." in raw_slug
        or "/" in raw_slug
        or "\\" in raw_slug
        or "\x00" in raw_slug
        or not _TENANT_SLUG_SAFE_RE.match(raw_slug)
    ):
        raise ValueError(f"Invalid tenant_slug '{tenant_slug}' for bank slip storage confinement.")

    raw_name = (original_filename or "").strip()
    if not raw_name or ".." in raw_name or "/" in raw_name or "\\" in raw_name or "\x00" in raw_name:
        raise ValueError("Invalid slip filename; directory separators and traversal tokens are forbidden.")

    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_RECEIPT_SLIP_EXTENSIONS:
        raise ValueError(
            f"Unsupported bank slip file type '{ext}'. Allowed: {sorted(ALLOWED_RECEIPT_SLIP_EXTENSIONS)}."
        )

    if not file_bytes or len(file_bytes) > MAX_RECEIPT_SLIP_BYTES:
        raise ValueError("Bank transfer slip must be non-empty and at most 10 MB.")

    root_path = Path(media_root if media_root is not None else os.getenv("MEDIA_ROOT", "/app/media")).resolve()
    allowed_dir = (root_path / raw_slug / "receipts").resolve()
    if not allowed_dir.is_relative_to(root_path):
        raise ValueError("Resolved receipts directory escapes MEDIA_ROOT.")
    allowed_dir.mkdir(parents=True, exist_ok=True)

    safe_filename = f"slip_{uuid4().hex}{ext}"
    dest_path = (allowed_dir / safe_filename).resolve()
    if not dest_path.is_relative_to(allowed_dir):
        raise ValueError("Resolved slip file path escapes tenant receipts directory.")

    dest_path.write_bytes(file_bytes)
    checksum = hashlib.sha256(file_bytes).hexdigest()
    public_url = f"/media/{raw_slug}/receipts/{safe_filename}"

    return {
        "tenant_slug": raw_slug,
        "filename": safe_filename,
        "public_url": public_url,
        "disk_path": str(dest_path),
        "size_bytes": len(file_bytes),
        "checksum_sha256": checksum,
    }


def assert_bank_slip_url_confined(public_url: str, tenant_slug: str) -> str:
    """Verifies a submitted bank-slip URL is strictly confined to `/media/{tenant_slug}/receipts/<file>`."""
    raw_slug = (tenant_slug or "").strip().lower()
    if not _TENANT_SLUG_SAFE_RE.match(raw_slug):
        raise ValueError("Invalid tenant_slug for bank slip URL validation.")

    cleaned = (public_url or "").strip()
    expected_prefix = f"/media/{raw_slug}/receipts/"
    if (
        not cleaned.startswith(expected_prefix)
        or ".." in cleaned
        or "\\" in cleaned
        or "\x00" in cleaned
    ):
        raise ValueError(
            f"Bank transfer slip URL must be strictly confined to '{expected_prefix}'."
        )

    tail = cleaned[len(expected_prefix) :]
    if not tail or "/" in tail:
        raise ValueError("Bank transfer slip URL must reference a single file directly under receipts/.")

    ext = Path(tail).suffix.lower()
    if ext not in ALLOWED_RECEIPT_SLIP_EXTENSIONS:
        raise ValueError(
            f"Unsupported bank slip extension '{ext}'. Allowed: {sorted(ALLOWED_RECEIPT_SLIP_EXTENSIONS)}."
        )
    return cleaned


class BankTransferAdapter(BasePaymentAdapter):
    """Offline Bank Transfer adapter with strict `/media/{tenant_slug}/receipts/` slip confinement & Maker-Checker routing."""

    adapter_type = "BANK_TRANSFER"

    def create_checkout(self, request: CheckoutRequest) -> CheckoutResponse:
        amt = quantize_payment_amount(request.amount)
        cur = request.currency_code.strip().upper()
        tenant_slug = (request.tenant_slug or str(request.metadata.get("tenant_slug") or "")).strip().lower()

        proof_url: str | None = None
        slip_meta: dict[str, Any] = {}

        slip_bytes = request.metadata.get("slip_bytes")
        slip_filename = request.metadata.get("slip_filename")
        media_root = request.metadata.get("media_root")
        submitted_url = request.metadata.get("proof_attachment_url")

        if slip_bytes is not None and slip_filename:
            if not tenant_slug:
                raise ValueError("tenant_slug is required to store bank transfer slips under /media/{tenant_slug}/receipts/.")
            stored = validate_and_store_confined_bank_slip(
                tenant_slug=tenant_slug,
                original_filename=str(slip_filename),
                file_bytes=bytes(slip_bytes),
                media_root=media_root,
            )
            proof_url = stored["public_url"]
            slip_meta = stored
        elif submitted_url:
            if not tenant_slug:
                raise ValueError("tenant_slug is required to verify bank transfer slip confinement.")
            proof_url = assert_bank_slip_url_confined(str(submitted_url), tenant_slug)

        transfer_ref = str(
            request.metadata.get("bank_reference") or f"BNK-{secrets.token_hex(6).upper()}"
        ).strip()
        session_id = f"BTX-{secrets.token_hex(8).upper()}"
        bank_name = self.config.public_config.get("bank_name") or "Designated Bank Account"
        iban = self.config.public_config.get("iban") or self.config.public_config.get("account_number") or ""

        return CheckoutResponse(
            provider=self.provider or "BANK_TRANSFER",
            adapter_type=self.adapter_type,
            checkout_session_id=session_id,
            provider_reference=transfer_ref,
            status="PENDING_VERIFICATION",
            amount=amt,
            currency_code=cur,
            checkout_url=None,
            requires_maker_checker=True,
            proof_attachment_url=proof_url,
            instructions_en=(
                f"Transfer {amt:.2f} {cur} to {bank_name} ({iban}) using reference {transfer_ref}. "
                "Your deposit slip is routed for Maker-Checker finance verification."
            ),
            instructions_ar=(
                f"يرجى تحويل مبلغ {amt:.2f} {cur} إلى {bank_name} ({iban}) بالمرجع {transfer_ref}. "
                "تم تحويل إيصال التحويل للمراجعة والتحقق وفق صلاحيات الصانع والمدقق."
            ),
            provider_payload={
                "bank_name": bank_name,
                "iban": iban,
                "bank_reference": transfer_ref,
                "verification_workflow": "MAKER_CHECKER",
                "verification_status": "PENDING_VERIFICATION",
                "slip": {k: v for k, v in slip_meta.items() if k != "disk_path"},
            },
        )

    def verify_webhook(
        self,
        raw_body: bytes,
        headers: dict[str, str],
        *,
        now_ts: int | None = None,
    ) -> WebhookVerificationResult:
        return WebhookVerificationResult(
            valid=False,
            reason="BankTransferAdapter does not accept automated webhooks; use Maker-Checker slip verification.",
            provider=self.provider,
        )

    def query_status(self, provider_reference: str) -> PaymentStatusResponse:
        return PaymentStatusResponse(
            provider=self.provider,
            provider_reference=provider_reference.strip(),
            status="PENDING_VERIFICATION",
            raw_payload={"requires_maker_checker": True},
        )

    def refund(self, request: RefundRequest) -> RefundResponse:
        amt = quantize_payment_amount(request.amount)
        return RefundResponse(
            provider=self.provider,
            refund_id=f"BTX-RF-{secrets.token_hex(6).upper()}",
            provider_reference=request.provider_reference,
            amount=amt,
            currency_code=request.currency_code.strip().upper(),
            status="PENDING_REFUND",
            raw_payload={"manual_settlement_required": True, "reason": request.reason},
        )


class CashAdapter(BasePaymentAdapter):
    """Offline Cash Counter Adapter generating counter vouchers for cashier / Maker-Checker receipting."""

    adapter_type = "CASH"

    def create_checkout(self, request: CheckoutRequest) -> CheckoutResponse:
        amt = quantize_payment_amount(request.amount)
        cur = request.currency_code.strip().upper()
        voucher = f"CASH-{secrets.token_hex(6).upper()}"
        requires_mc = bool(self.config.public_config.get("require_maker_checker", False))

        return CheckoutResponse(
            provider=self.provider or "CASH",
            adapter_type=self.adapter_type,
            checkout_session_id=voucher,
            provider_reference=voucher,
            status="PENDING_VERIFICATION" if requires_mc else "INITIATED",
            amount=amt,
            currency_code=cur,
            checkout_url=None,
            requires_maker_checker=requires_mc,
            instructions_en=f"Present cash payment voucher {voucher} ({amt:.2f} {cur}) at the finance counter.",
            instructions_ar=f"قدم قسيمة الدفع النقدي {voucher} بمبلغ {amt:.2f} {cur} لدى صندوق المالية.",
            provider_payload={"voucher_code": voucher, "counter_method": "CASH"},
        )

    def verify_webhook(
        self,
        raw_body: bytes,
        headers: dict[str, str],
        *,
        now_ts: int | None = None,
    ) -> WebhookVerificationResult:
        return WebhookVerificationResult(
            valid=False,
            reason="CashAdapter is an offline method and does not accept external webhooks.",
            provider=self.provider,
        )

    def query_status(self, provider_reference: str) -> PaymentStatusResponse:
        return PaymentStatusResponse(
            provider=self.provider,
            provider_reference=provider_reference.strip(),
            status="PENDING",
            raw_payload={"counter_method": "CASH"},
        )

    def refund(self, request: RefundRequest) -> RefundResponse:
        amt = quantize_payment_amount(request.amount)
        return RefundResponse(
            provider=self.provider,
            refund_id=f"CASH-RF-{secrets.token_hex(6).upper()}",
            provider_reference=request.provider_reference,
            amount=amt,
            currency_code=request.currency_code.strip().upper(),
            status="PENDING_REFUND",
            raw_payload={"counter_disbursement_required": True, "reason": request.reason},
        )


class ChequeAdapter(BasePaymentAdapter):
    """Offline Cheque Adapter capturing cheque number, bank drawer & maturity date for Maker-Checker clearance."""

    adapter_type = "CHEQUE"

    def create_checkout(self, request: CheckoutRequest) -> CheckoutResponse:
        amt = quantize_payment_amount(request.amount)
        cur = request.currency_code.strip().upper()
        cheque_number = str(
            request.metadata.get("cheque_number") or f"CHQ-{secrets.token_hex(5).upper()}"
        ).strip()
        drawer_bank = str(request.metadata.get("drawer_bank") or "").strip() or None
        maturity_date = str(request.metadata.get("maturity_date") or "").strip() or None

        return CheckoutResponse(
            provider=self.provider or "CHEQUE",
            adapter_type=self.adapter_type,
            checkout_session_id=f"CHQ-SES-{secrets.token_hex(6).upper()}",
            provider_reference=cheque_number,
            status="PENDING_VERIFICATION",
            amount=amt,
            currency_code=cur,
            checkout_url=None,
            requires_maker_checker=True,
            instructions_en=(
                f"Cheque {cheque_number} for {amt:.2f} {cur} logged and queued for bank clearance verification."
            ),
            instructions_ar=(
                f"تم تسجيل الشيك رقم {cheque_number} بمبلغ {amt:.2f} {cur} وإحالته للتحصيل البنكي والتحقق."
            ),
            provider_payload={
                "cheque_number": cheque_number,
                "drawer_bank": drawer_bank,
                "maturity_date": maturity_date,
                "verification_workflow": "MAKER_CHECKER",
            },
        )

    def verify_webhook(
        self,
        raw_body: bytes,
        headers: dict[str, str],
        *,
        now_ts: int | None = None,
    ) -> WebhookVerificationResult:
        return WebhookVerificationResult(
            valid=False,
            reason="ChequeAdapter is an offline method and does not accept external webhooks.",
            provider=self.provider,
        )

    def query_status(self, provider_reference: str) -> PaymentStatusResponse:
        return PaymentStatusResponse(
            provider=self.provider,
            provider_reference=provider_reference.strip(),
            status="PENDING_VERIFICATION",
            raw_payload={"requires_maker_checker": True, "instrument": "CHEQUE"},
        )

    def refund(self, request: RefundRequest) -> RefundResponse:
        amt = quantize_payment_amount(request.amount)
        return RefundResponse(
            provider=self.provider,
            refund_id=f"CHQ-RF-{secrets.token_hex(6).upper()}",
            provider_reference=request.provider_reference,
            amount=amt,
            currency_code=request.currency_code.strip().upper(),
            status="PENDING_REFUND",
            raw_payload={"cheque_reversal_required": True, "reason": request.reason},
        )
