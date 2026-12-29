"""Phase E10.3 Verification Suite: Pluggable Payment Gateways, Scoped Credential Vaults & Payroll Disbursements.

Validates:
  1. Single-head Alembic migrations:
       - alembic_control: 0006_tenant_self_registration -> 0007_platform_payment_gateways
       - alembic_tenant:  0015_tenant_landing_motion -> 0016_tenant_payment_gateways_and_payouts
  2. Router registration in `main.py`, public webhook exemptions in `billing_gate.py`, and zero `oxengl` brand refs.
  3. Pluggable Payment Gateway Adapters (`StripeAdapter`, `RegionalCardAdapter`, `MobileWalletAdapter`,
     `BankTransferAdapter`, `CashAdapter`, `ChequeAdapter`) including `create_checkout`, `verify_webhook`,
     `query_status`, and `refund`.
  4. Scoped Fernet credential encryption (`DB_ENCRYPTION_KEY`) for platform gateways, per-school gateways,
     and staff payout methods with strict secret masking on read/list responses.
  5. Bank-transfer slip confinement strictly under `/media/{tenant_slug}/receipts/` (blocking traversal,
     cross-tenant paths, and unsafe file extensions) and routing to Maker-Checker verification.
  6. SaaS Invoice Checkout & HMAC-SHA256 Webhook settling `saas_invoices`, recording `saas_payments`,
     immediately lifting `READ_ONLY_GRACE` -> `ACTIVE`, invalidating Redis caches, rejecting invalid signatures
     (`401`), and ignoring duplicate `event_id` replays (`DUPLICATE_IGNORED`).
  7. Per-Tenant Student Online Checkout & Webhook (`STUDENT_INVOICE`, `INSTALLMENT`, `CANTEEN_WALLET`,
     `REMOTE_EXAM`, `REGISTRATION_FEE`) posting strictly balanced Double-Entry GL (`SUM(debit) == SUM(credit)`),
     enforcing `401` on invalid/missing HMAC, and returning `DUPLICATE_IGNORED` on duplicate `event_id`.
  8. Per-Teacher/Staff Payout Methods (`BANK_WPS`, `MOBILE_WALLET`, `CASH_VOUCHER`, `CHEQUE`) &
     Payroll Disbursement Exports (formula-neutralized WPS CSV + grouped wallet batch payloads +
     balanced Payroll GL `DR 2100 / CR Cash/Bank/Wallet`).
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Configure deterministic test encryption key before importing tenancy/payments modules
os.environ.setdefault("DB_ENCRYPTION_KEY", "test-e10-3-db-encryption-key-super-strong-32chars!")
os.environ.setdefault("TENANT_DB_ENCRYPTION_KEY", "test-e10-3-db-encryption-key-super-strong-32chars!")

from app.core.billing_gate import (  # noqa: E402
    SubscriptionEntitlements,
    evaluate_subscription_access,
    is_billing_gate_exempt_path,
)
from app.core.tenancy import TenantContext, settings  # noqa: E402
from app.modules.payments.adapters import (  # noqa: E402
    BankTransferAdapter,
    CashAdapter,
    CheckoutRequest,
    ChequeAdapter,
    GatewayConfig,
    MobileWalletAdapter,
    RefundRequest,
    RegionalCardAdapter,
    StripeAdapter,
    assert_bank_slip_url_confined,
    get_payment_adapter,
    validate_and_store_confined_bank_slip,
)
from app.modules.payments.service import (  # noqa: E402
    build_payroll_disbursement_gl_lines,
    build_student_payment_gl_lines,
    decrypt_vault_payload,
    disburse_payroll_run_with_payouts,
    encrypt_vault_payload,
    generate_wallet_batch_payload,
    generate_wps_bank_csv,
    get_staff_payout_method,
    initiate_saas_invoice_checkout,
    initiate_student_online_checkout,
    mask_destination_account,
    neutralize_csv_cell,
    process_saas_payment_webhook,
    process_tenant_payment_webhook,
    upsert_platform_payment_gateway,
    upsert_staff_payout_method,
    upsert_tenant_payment_gateway,
    verify_saas_bank_transfer_slip,
)

# Ensure settings reflects the test key
if not settings.DB_ENCRYPTION_KEY:
    settings.DB_ENCRYPTION_KEY = os.environ["DB_ENCRYPTION_KEY"]
if not settings.TENANT_DB_ENCRYPTION_KEY:
    settings.TENANT_DB_ENCRYPTION_KEY = os.environ["TENANT_DB_ENCRYPTION_KEY"]


# ------------------------------------------------------------------
# Scripted Async DB Mocks (Zero Live Postgres Required)
# ------------------------------------------------------------------
class _ScriptedMappings:
    def __init__(self, *, first_val: Any = None, all_vals: list[Any] | None = None) -> None:
        self._first = first_val
        self._all = list(all_vals) if all_vals is not None else ([] if first_val is None else [first_val])

    def first(self) -> Any:
        return self._first

    def one(self) -> Any:
        if self._first is None:
            raise AssertionError("Scripted query expected one row but first_val was None.")
        return self._first

    def all(self) -> list[Any]:
        return list(self._all)


class _ScriptedResult:
    def __init__(
        self,
        *,
        first_val: Any = None,
        all_vals: list[Any] | None = None,
        scalar_val: Any = None,
    ) -> None:
        self._first = first_val
        self._all = all_vals
        self._scalar = scalar_val

    def mappings(self) -> _ScriptedMappings:
        return _ScriptedMappings(first_val=self._first, all_vals=self._all)

    def scalar_one(self) -> Any:
        return self._scalar

    def scalar_one_or_none(self) -> Any:
        return self._scalar


class _ScriptedSession:
    def __init__(self, results: list[_ScriptedResult]) -> None:
        self._results = list(results)
        self.executed: list[tuple[str, dict[str, Any]]] = []
        self.committed = False
        self.rolled_back = False

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _ScriptedResult:
        self.executed.append((str(stmt), dict(params or {})))
        if not self._results:
            return _ScriptedResult()
        return self._results.pop(0)

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        rev = None
        down = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "revision":
                        rev = ast.literal_eval(node.value)
                    elif isinstance(target, ast.Name) and target.id == "down_revision":
                        down = ast.literal_eval(node.value)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id == "revision" and node.value is not None:
                    rev = ast.literal_eval(node.value)
                elif node.target.id == "down_revision" and node.value is not None:
                    down = ast.literal_eval(node.value)
        if rev:
            revs[str(rev)] = str(down) if down is not None else None
    referenced = {d for d in revs.values() if d is not None}
    heads = [r for r in revs if r not in referenced]
    return heads, revs


def _sample_tenant(slug: str = "alnoor-academy") -> TenantContext:
    return TenantContext(
        tenant_id=str(uuid4()),
        slug=slug,
        custom_domain=f"erp.{slug}.edu.ye",
        institution_type="K12",
        institution_sector="PRIVATE",
        status="ACTIVE",
        db_uri="postgresql+asyncpg://test:test@localhost:5432/tenant_alnoor",
        db_ssl_mode="disable",
        default_locale="ar",
        currency_code="YER",
        enabled_modules={"finance": True, "hr": True, "campus_life": True, "remote_exams": True},
        branding_config={},
        hide_platform_branding=False,
    )


def _sign_hmac(secret: str, raw_body: bytes, *, ts: int | None = None) -> tuple[str, str | None]:
    if ts is not None:
        signed = f"{ts}.".encode("utf-8") + raw_body
        sig = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
        return f"sha256={sig}", str(ts)
    sig = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return sig, None


# ------------------------------------------------------------------
# 1. Alembic Single-Head Migrations, Wiring & Brand Hygiene
# ------------------------------------------------------------------
class TestPhaseE103MigrationsAndContracts(unittest.TestCase):
    def test_single_head_control_0007_and_tenant_0016(self) -> None:
        ctrl_heads, ctrl_revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_control" / "versions")
        self.assertEqual(ctrl_heads, ["0014_edge_kit_entitlement_and_release_subscription_gate"])
        self.assertEqual(
            ctrl_revs["0014_edge_kit_entitlement_and_release_subscription_gate"],
            "0013_oxengl_custom_domains_and_extended_branding",
        )
        self.assertEqual(
            ctrl_revs["0013_oxengl_custom_domains_and_extended_branding"],
            "0012_platform_client_releases",
        )
        self.assertEqual(
            ctrl_revs["0012_platform_client_releases"],
            "0011_platform_notification_and_backup_settings",
        )
        self.assertEqual(
            ctrl_revs["0011_platform_notification_and_backup_settings"],
            "0010_global_credential_registry",
        )
        self.assertEqual(
            ctrl_revs["0010_global_credential_registry"],
            "0009_sector_policy_and_nonprofit",
        )
        self.assertEqual(
            ctrl_revs["0009_sector_policy_and_nonprofit"],
            "0008_expanded_institution_types",
        )
        self.assertEqual(
            ctrl_revs["0008_expanded_institution_types"],
            "0007_platform_payment_gateways",
        )
        self.assertEqual(
            ctrl_revs["0007_platform_payment_gateways"],
            "0006_tenant_self_registration",
        )

        tenant_heads, tenant_revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(tenant_heads, ["0046_add_missing_fk_indexes"])
        self.assertEqual(
            tenant_revs["0046_add_missing_fk_indexes"],
            "0045_yemen_ministry_integration_and_accreditation",
        )
        self.assertEqual(
            tenant_revs["0045_yemen_ministry_integration_and_accreditation"],
            "0044_fixed_assets_custody_store_and_qr_maintenance",
        )
        self.assertEqual(
            tenant_revs["0044_fixed_assets_custody_store_and_qr_maintenance"],
            "0043_academic_hr_workload_and_payroll_gl",
        )
        self.assertEqual(
            tenant_revs["0043_academic_hr_workload_and_payroll_gl"],
            "0042_transport_library_dorms_and_clinic",
        )
        self.assertEqual(
            tenant_revs["0042_transport_library_dorms_and_clinic"],
            "0041_digital_clearance_and_document_release",
        )
        self.assertEqual(
            tenant_revs["0041_digital_clearance_and_document_release"],
            "0040_timetabling_and_exam_seating",
        )
        self.assertEqual(
            tenant_revs["0040_timetabling_and_exam_seating"],
            "0039_facilities_and_campus_security",
        )
        self.assertEqual(
            tenant_revs["0038_oxengl_org_hierarchy_and_api_keys"],
            "0037_tenant_payment_methods_and_payment_submissions",
        )
        self.assertEqual(
            tenant_revs["0037_tenant_payment_methods_and_payment_submissions"],
            "0036_user_profiles_avatars_and_password_recovery",
        )
        self.assertEqual(
            tenant_revs["0036_user_profiles_avatars_and_password_recovery"],
            "0035_biometrics_attendance_deprivation_and_payroll_sync",
        )
        self.assertEqual(
            tenant_revs["0034_multi_sheet_annual_budget_and_capex_recovery"],
            "0033_cefr_language_tests_and_team_seats",
        )
        self.assertEqual(
            tenant_revs["0033_cefr_language_tests_and_team_seats"],
            "0032_stackable_programs_and_verifiable_credentials",
        )
        self.assertEqual(
            tenant_revs["0032_stackable_programs_and_verifiable_credentials"],
            "0031_self_paced_chapters_audio_and_mastery",
        )
        self.assertEqual(
            tenant_revs["0031_self_paced_chapters_audio_and_mastery"],
            "0030_higher_ed_admissions_and_student_affairs",
        )
        self.assertEqual(
            tenant_revs["0030_higher_ed_admissions_and_student_affairs"],
            "0029_institution_program_level_types",
        )
        self.assertEqual(
            tenant_revs["0029_institution_program_level_types"],
            "0028_phase_s2_nursery_care_and_group_ops",
        )
        self.assertEqual(
            tenant_revs["0028_phase_s2_nursery_care_and_group_ops"],
            "0027_sector_institution_workspace_settings",
        )
        self.assertEqual(
            tenant_revs["0027_sector_institution_workspace_settings"],
            "0026_edu_phase4_library_and_textbooks_inventory",
        )
        self.assertEqual(
            tenant_revs["0026_edu_phase4_library_and_textbooks_inventory"],
            "0025_edu_phase3_exams_ai_proctoring_gradebook",
        )
        self.assertEqual(
            tenant_revs["0025_edu_phase3_exams_ai_proctoring_gradebook"],
            "0024_edu_phase2_lms_live_video_studio",
        )
        self.assertEqual(
            tenant_revs["0024_edu_phase2_lms_live_video_studio"],
            "0023_edu_phase1_curriculum_subjects_timetable",
        )
        self.assertEqual(
            tenant_revs["0023_edu_phase1_curriculum_subjects_timetable"],
            "0022_phase_c_document_vault",
        )
        self.assertEqual(
            tenant_revs["0022_phase_c_document_vault"],
            "0021_phase_a_docs_and_bulk_jobs",
        )
        self.assertEqual(
            tenant_revs["0021_phase_a_docs_and_bulk_jobs"],
            "0020_phase3_cost_centers_and_core_accounting",
        )
        self.assertEqual(
            tenant_revs["0020_phase3_cost_centers_and_core_accounting"],
            "0019_phase2_cash_bank_closing_reconciliation",
        )
        self.assertEqual(
            tenant_revs["0019_phase2_cash_bank_closing_reconciliation"],
            "0018_phase1_tuition_installments_ifrs15",
        )
        self.assertEqual(
            tenant_revs["0018_phase1_tuition_installments_ifrs15"],
            "0017_accounting_phase0_controls",
        )
        self.assertEqual(
            tenant_revs["0017_accounting_phase0_controls"],
            "0016_tenant_payment_gateways_and_payouts",
        )
        self.assertEqual(
            tenant_revs["0016_tenant_payment_gateways_and_payouts"],
            "0015_tenant_landing_motion",
        )

        ctrl_src = (
            BACKEND_ROOT / "alembic_control" / "versions" / "0007_platform_payment_gateways.py"
        ).read_text(encoding="utf-8")
        for token in (
            "CREATE TABLE IF NOT EXISTS platform_payment_gateways",
            "encrypted_credentials",
            "CREATE TABLE IF NOT EXISTS saas_webhook_events",
            "UNIQUE (provider, event_id)",
            "proof_attachment_url",
            "verification_status",
        ):
            self.assertIn(token, ctrl_src)

        tenant_src = (
            BACKEND_ROOT / "alembic_tenant" / "versions" / "0016_tenant_payment_gateways_and_payouts.py"
        ).read_text(encoding="utf-8")
        for token in (
            "CREATE TABLE IF NOT EXISTS tenant_payment_gateways",
            "CREATE TABLE IF NOT EXISTS tenant_payment_webhook_events",
            "CREATE TABLE IF NOT EXISTS staff_payout_methods",
            "CREATE TABLE IF NOT EXISTS payroll_disbursement_batches",
            "UNIQUE (provider, event_id)",
            "encrypted_account_details",
            "record_row_audit_event",
        ):
            self.assertIn(token, tenant_src)

    def test_main_wiring_billing_gate_exemptions_and_brand_hygiene(self) -> None:
        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        for router_sym in (
            "super_admin_payment_gateways_router",
            "saas_billing_checkout_router",
            "finance_payment_gateways_router",
            "hr_payouts_router",
            "public_payment_webhooks_router",
        ):
            self.assertIn(router_sym, main_src)

        # Public webhook paths MUST be exempt even when a tenant is in READ_ONLY_GRACE or SUSPENDED
        self.assertTrue(is_billing_gate_exempt_path("/api/v1/webhooks/saas-payments/stripe", "POST"))
        self.assertTrue(is_billing_gate_exempt_path("/api/v1/webhooks/tenant-payments/alnoor/paytabs", "POST"))
        self.assertTrue(is_billing_gate_exempt_path("/api/v1/billing/checkout", "POST"))

        grace_ent = SubscriptionEntitlements(
            tenant_id=str(uuid4()),
            subscription_id=str(uuid4()),
            plan_id=str(uuid4()),
            plan_code="GROWTH",
            plan_name_en="Growth",
            plan_name_ar="النمو",
            status="READ_ONLY_GRACE",
        )
        res_saas = evaluate_subscription_access(
            grace_ent, method="POST", path="/api/v1/webhooks/saas-payments/stripe"
        )
        res_tenant = evaluate_subscription_access(
            grace_ent, method="POST", path="/api/v1/webhooks/tenant-payments/alnoor/jawali"
        )
        self.assertTrue(res_saas["allowed"] and res_saas["exempt"])
        self.assertTrue(res_tenant["allowed"] and res_tenant["exempt"])

        # Brand hygiene: 0 oxengl references in new Phase E10.3 files
        for rel in (
            "alembic_control/versions/0007_platform_payment_gateways.py",
            "alembic_tenant/versions/0016_tenant_payment_gateways_and_payouts.py",
            "app/modules/payments/__init__.py",
            "app/modules/payments/service.py",
            "app/modules/payments/router.py",
            "app/modules/payments/adapters/base.py",
            "app/modules/payments/adapters/cards.py",
            "app/modules/payments/adapters/wallets.py",
            "app/modules/payments/adapters/offline.py",
            "app/modules/payments/adapters/registry.py",
        ):
            content = (BACKEND_ROOT / rel).read_text(encoding="utf-8").lower()
            self.assertNotIn("oxengl", content, f"Forbidden legacy brand token found in {rel}")


# ------------------------------------------------------------------
# 2. Pluggable Adapter Layer & Bank-Slip Confinement
# ------------------------------------------------------------------
class TestPluggableAdaptersAndBankSlipConfinement(unittest.TestCase):
    def test_stripe_regional_card_and_mobile_wallet_adapters(self) -> None:
        # 1. StripeAdapter
        stripe_secret = "whsec_test_stripe_secret_987654321"
        stripe = get_payment_adapter(
            provider="STRIPE",
            adapter_type="STRIPE",
            is_sandbox=True,
            secret_credentials={"api_key": "sk_test_123", "webhook_secret": stripe_secret},
        )
        self.assertIsInstance(stripe, StripeAdapter)
        chk = stripe.create_checkout(
            CheckoutRequest(
                amount=Decimal("249.00"),
                currency_code="USD",
                reference_id=str(uuid4()),
                idempotency_key=str(uuid4()),
            )
        )
        self.assertEqual(chk.status, "INITIATED")
        self.assertTrue(chk.checkout_session_id.startswith("cs_test_"))
        self.assertIn("checkout.stripe.com", chk.checkout_url or "")

        now_ts = int(time.time())
        body = json.dumps(
            {
                "id": "evt_stripe_001",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": chk.checkout_session_id,
                        "client_reference_id": str(uuid4()),
                        "amount_total": 24900,
                        "currency": "usd",
                        "payment_status": "paid",
                    }
                },
            }
        ).encode("utf-8")
        v1 = hmac.new(stripe_secret.encode("utf-8"), f"{now_ts}.".encode("utf-8") + body, hashlib.sha256).hexdigest()
        ok = stripe.verify_webhook(body, {"Stripe-Signature": f"t={now_ts},v1={v1}"}, now_ts=now_ts)
        self.assertTrue(ok.valid)
        self.assertEqual(ok.event_id, "evt_stripe_001")
        self.assertEqual(ok.status, "SUCCEEDED")
        self.assertEqual(ok.amount, Decimal("249.00"))

        bad = stripe.verify_webhook(body, {"Stripe-Signature": f"t={now_ts},v1=deadbeef"}, now_ts=now_ts)
        self.assertFalse(bad.valid)

        rf = stripe.refund(
            RefundRequest(
                provider_reference=chk.provider_reference,
                amount=Decimal("50.00"),
                currency_code="USD",
                idempotency_key=str(uuid4()),
            )
        )
        self.assertEqual(rf.status, "REFUNDED")
        self.assertTrue(rf.refund_id.startswith("re_"))

        # 2. RegionalCardAdapter (PayTabs / Moyasar / HyperPay)
        pt_secret = "paytabs_server_key_hmac_123456"
        paytabs = get_payment_adapter(
            provider="PAYTABS",
            public_config={"profile_id": "109822"},
            secret_credentials={"webhook_secret": pt_secret},
        )
        self.assertIsInstance(paytabs, RegionalCardAdapter)
        pt_chk = paytabs.create_checkout(
            CheckoutRequest(
                amount=Decimal("1500.00"),
                currency_code="SAR",
                reference_id="INV-100",
                idempotency_key=str(uuid4()),
            )
        )
        self.assertEqual(pt_chk.provider, "PAYTABS")
        self.assertEqual(pt_chk.provider_payload["profile_id"], "109822")
        pt_body = json.dumps(
            {
                "event_id": "pt_evt_55",
                "tran_ref": pt_chk.provider_reference,
                "cart_id": "INV-100",
                "cart_amount": "1500.00",
                "cart_currency": "SAR",
                "payment_result": {"response_status": "A"},
            }
        ).encode("utf-8")
        pt_sig, pt_ts = _sign_hmac(pt_secret, pt_body, ts=now_ts)
        pt_ok = paytabs.verify_webhook(
            pt_body, {"X-Webhook-Signature": pt_sig, "X-Webhook-Timestamp": pt_ts or ""}, now_ts=now_ts
        )
        self.assertTrue(pt_ok.valid)
        self.assertEqual(pt_ok.status, "SUCCEEDED")
        self.assertEqual(pt_ok.amount, Decimal("1500.00"))

        # 3. MobileWalletAdapter (Jawali / Floosak / OneCash)
        jw_secret = "jawali_wallet_hmac_secret_777"
        jawali = get_payment_adapter(
            provider="JAWALI",
            public_config={"merchant_code": "SCH-JAW-01", "wallet_flow": "OTP_VOUCHER"},
            secret_credentials={"webhook_secret": jw_secret},
        )
        self.assertIsInstance(jawali, MobileWalletAdapter)
        jw_chk = jawali.create_checkout(
            CheckoutRequest(
                amount=Decimal("45000.00"),
                currency_code="YER",
                reference_id="STU-INV-9",
                idempotency_key=str(uuid4()),
                customer_phone="+967771234567",
            )
        )
        self.assertEqual(jw_chk.status, "PENDING_OTP")
        self.assertTrue(jw_chk.provider_payload["otp_required"])
        self.assertEqual(jw_chk.provider_payload["merchant_code"], "SCH-JAW-01")

        # 4. CashAdapter & ChequeAdapter
        cash = get_payment_adapter(provider="CASH")
        cheque = get_payment_adapter(provider="CHEQUE")
        self.assertIsInstance(cash, CashAdapter)
        self.assertIsInstance(cheque, ChequeAdapter)
        chq_chk = cheque.create_checkout(
            CheckoutRequest(
                amount=Decimal("25000.00"),
                currency_code="YER",
                reference_id="INV-CHQ-1",
                idempotency_key=str(uuid4()),
                metadata={"cheque_number": "CHQ-88991", "drawer_bank": "CAC Bank"},
            )
        )
        self.assertEqual(chq_chk.status, "PENDING_VERIFICATION")
        self.assertTrue(chq_chk.requires_maker_checker)

    def test_bank_slip_strict_confinement_to_tenant_receipts_and_maker_checker(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            media_root = Path(tmpdir)
            bank_adapter = get_payment_adapter(
                provider="BANK_TRANSFER",
                public_config={"bank_name": "Al-Kuraimi Islamic Bank", "iban": "YE09KRM000123456789"},
            )
            self.assertIsInstance(bank_adapter, BankTransferAdapter)

            # Valid slip saved strictly inside /media/{tenant_slug}/receipts/
            res = bank_adapter.create_checkout(
                CheckoutRequest(
                    amount=Decimal("300.00"),
                    currency_code="USD",
                    reference_id="SAAS-INV-1",
                    idempotency_key=str(uuid4()),
                    tenant_slug="alnoor-school",
                    metadata={
                        "slip_filename": "transfer_receipt.png",
                        "slip_bytes": b"\x89PNG\r\n\x1a\nfakepngpayload",
                        "media_root": media_root,
                    },
                )
            )
            self.assertEqual(res.status, "PENDING_VERIFICATION")
            self.assertTrue(res.requires_maker_checker)
            self.assertIsNotNone(res.proof_attachment_url)
            self.assertTrue(res.proof_attachment_url.startswith("/media/alnoor-school/receipts/slip_"))
            self.assertTrue(res.proof_attachment_url.endswith(".png"))

            stored_file = media_root / "alnoor-school" / "receipts" / Path(res.proof_attachment_url).name
            self.assertTrue(stored_file.exists())

            # Reject path traversal in tenant_slug and filename
            with self.assertRaises(ValueError):
                validate_and_store_confined_bank_slip(
                    tenant_slug="../other-school",
                    original_filename="slip.pdf",
                    file_bytes=b"%PDF-1.4",
                    media_root=media_root,
                )
            with self.assertRaises(ValueError):
                validate_and_store_confined_bank_slip(
                    tenant_slug="alnoor-school",
                    original_filename="../../etc/passwd.png",
                    file_bytes=b"png",
                    media_root=media_root,
                )
            # Reject disallowed executable/script extension
            with self.assertRaises(ValueError):
                validate_and_store_confined_bank_slip(
                    tenant_slug="alnoor-school",
                    original_filename="shell.php",
                    file_bytes=b"<?php echo 1; ?>",
                    media_root=media_root,
                )
            # Reject cross-tenant URL confinement mismatch
            with self.assertRaises(ValueError):
                assert_bank_slip_url_confined("/media/other-school/receipts/slip_123.pdf", "alnoor-school")
            with self.assertRaises(ValueError):
                assert_bank_slip_url_confined("/media/alnoor-school/avatars/photo.png", "alnoor-school")


# ------------------------------------------------------------------
# 3. Scoped Credential Encryption (`DB_ENCRYPTION_KEY`)
# ------------------------------------------------------------------
class TestEncryptedCredentialVaults(unittest.TestCase):
    def test_credential_vault_encryption_and_secret_masking(self) -> None:
        raw_creds = {
            "api_key": "sk_live_secret_do_not_expose",
            "webhook_secret": "whsec_live_very_secret_value",
        }
        ciphertext = encrypt_vault_payload(raw_creds)
        self.assertNotIn("sk_live_secret_do_not_expose", ciphertext)
        self.assertNotIn("whsec_live_very_secret_value", ciphertext)
        self.assertEqual(decrypt_vault_payload(ciphertext), raw_creds)

        # Upserting platform gateway stores encrypted ciphertext and NEVER returns plaintext secrets
        gw_id = str(uuid4())
        now = datetime.now(timezone.utc)
        sess = _ScriptedSession(
            [
                _ScriptedResult(first_val=None),  # existing lookup
                _ScriptedResult(
                    first_val={
                        "id": gw_id,
                        "provider": "STRIPE",
                        "adapter_type": "STRIPE",
                        "display_name_en": "Stripe Global Cards",
                        "display_name_ar": "بوابة سترايب العالمية",
                        "is_enabled": True,
                        "is_sandbox": False,
                        "supported_currencies": ["USD", "SAR"],
                        "public_config_json": {"publishable_key": "pk_live_123"},
                        "encrypted_credentials": ciphertext,
                        "webhook_url_path": "/api/v1/webhooks/saas-payments/stripe",
                        "updated_at": now,
                    }
                ),
                _ScriptedResult(),  # platform_audit_logs
            ]
        )
        out = asyncio.run(
            upsert_platform_payment_gateway(
                sess,
                provider="stripe",
                adapter_type="STRIPE",
                display_name_en="Stripe Global Cards",
                display_name_ar="بوابة سترايب العالمية",
                is_enabled=True,
                is_sandbox=False,
                supported_currencies=["USD", "SAR"],
                public_config_json={"publishable_key": "pk_live_123"},
                credentials=raw_creds,
                updated_by="platform_super_admin",
            )
        )
        self.assertTrue(sess.committed)
        self.assertTrue(out["has_credentials"])
        self.assertEqual(out["configured_secret_keys"], ["api_key", "webhook_secret"])
        serialized_out = json.dumps(out)
        self.assertNotIn("sk_live_secret_do_not_expose", serialized_out)
        self.assertNotIn("whsec_live_very_secret_value", serialized_out)

        # Verify SQL params actually sent Fernet ciphertext, not plaintext
        insert_params = sess.executed[1][1]
        self.assertNotIn("sk_live_secret_do_not_expose", insert_params["enc_creds"])
        self.assertEqual(decrypt_vault_payload(insert_params["enc_creds"]), raw_creds)

        # Masking IBAN and mobile wallet numbers
        self.assertEqual(mask_destination_account("SA0380000000608010167519"), "SA******************7519")
        self.assertEqual(mask_destination_account("771234567"), "*****4567")


# ------------------------------------------------------------------
# 4. SaaS Invoice Checkout & Webhook Unlocking READ_ONLY_GRACE Tenant
# ------------------------------------------------------------------
class TestSaasBillingCheckoutAndWebhookUnlock(unittest.TestCase):
    def test_saas_checkout_and_webhook_unlocks_read_only_grace_and_rejects_bad_hmac_and_replay(self) -> None:
        tenant_id = str(uuid4())
        inv_id = str(uuid4())
        sub_id = str(uuid4())
        pay_id = str(uuid4())
        webhook_secret = "whsec_saas_platform_secret_e10_3"
        enc_creds = encrypt_vault_payload({"api_key": "sk_test_platform", "webhook_secret": webhook_secret})

        # Step A: Tenant initiates online checkout for overdue SaaS invoice
        checkout_sess = _ScriptedSession(
            [
                _ScriptedResult(first_val=None),  # idempotency lookup
                _ScriptedResult(
                    first_val={
                        "id": inv_id,
                        "invoice_number": "SEC-INV-202612-AA11BB",
                        "tenant_id": tenant_id,
                        "status": "OVERDUE",
                        "currency_code": "USD",
                        "total_amount": Decimal("286.35"),
                        "amount_paid": Decimal("0.00"),
                    }
                ),
                _ScriptedResult(
                    first_val={
                        "provider": "STRIPE",
                        "adapter_type": "STRIPE",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "public_config_json": {},
                        "encrypted_credentials": enc_creds,
                    }
                ),
                _ScriptedResult(first_val={"id": pay_id}),  # INSERT saas_payments
                _ScriptedResult(),  # INSERT platform_audit_logs
            ]
        )
        checkout_res = asyncio.run(
            initiate_saas_invoice_checkout(
                checkout_sess,
                tenant_id=tenant_id,
                tenant_slug="alnoor-academy",
                invoice_id=inv_id,
                provider="STRIPE",
                idempotency_key=str(uuid4()),
            )
        )
        self.assertEqual(checkout_res["status"], "INITIATED")
        self.assertEqual(checkout_res["amount"], 286.35)
        self.assertTrue(checkout_sess.committed)

        # Step B: Invalid HMAC webhook -> HTTP 401 Unauthorized
        raw_payload = json.dumps(
            {
                "event_id": "evt_saas_unlock_001",
                "event_type": "checkout.session.completed",
                "status": "SUCCEEDED",
                "invoice_id": inv_id,
                "amount": "286.35",
                "currency_code": "USD",
                "provider_reference": "pi_saas_001",
            }
        ).encode("utf-8")
        bad_sig_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "provider": "STRIPE",
                        "adapter_type": "STRIPE",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "public_config_json": {},
                        "encrypted_credentials": enc_creds,
                    }
                )
            ]
        )
        with self.assertRaises(HTTPException) as ctx_401:
            asyncio.run(
                process_saas_payment_webhook(
                    bad_sig_sess,
                    provider="STRIPE",
                    raw_body=raw_payload,
                    headers={"X-Webhook-Signature": "sha256=invalid_tampered_hex"},
                )
            )
        self.assertEqual(ctx_401.exception.status_code, 401)

        # Step C: Valid HMAC-SHA256 webhook settles invoice, lifts READ_ONLY_GRACE -> ACTIVE & invalidates caches
        now_ts = int(time.time())
        sig, ts_str = _sign_hmac(webhook_secret, raw_payload, ts=now_ts)
        valid_wh_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "provider": "STRIPE",
                        "adapter_type": "STRIPE",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "public_config_json": {},
                        "encrypted_credentials": enc_creds,
                    }
                ),
                _ScriptedResult(first_val=None),  # saas_webhook_events dedup check (not seen)
                _ScriptedResult(
                    first_val={
                        "id": inv_id,
                        "invoice_number": "SEC-INV-202612-AA11BB",
                        "tenant_id": tenant_id,
                        "subscription_id": sub_id,
                        "status": "OVERDUE",
                        "currency_code": "USD",
                        "total_amount": Decimal("286.35"),
                        "amount_paid": Decimal("0.00"),
                        "tenant_slug": "alnoor-academy",
                        "tenant_custom_domain": "erp.alnoor.edu.ye",
                    }
                ),
                _ScriptedResult(first_val={"id": pay_id}),  # INSERT saas_payments
                _ScriptedResult(scalar_val="evt-1"),  # INSERT saas_webhook_events
                _ScriptedResult(),  # UPDATE saas_invoices -> PAID
                _ScriptedResult(
                    first_val={
                        "id": sub_id,
                        "status": "READ_ONLY_GRACE",
                        "billing_cycle": "MONTHLY",
                    }
                ),
                _ScriptedResult(),  # UPDATE tenant_subscriptions -> ACTIVE
                _ScriptedResult(),  # INSERT platform_audit_logs
            ]
        )
        with (
            patch(
                "app.modules.payments.service.invalidate_billing_entitlements_cache",
                new_callable=AsyncMock,
            ) as mock_inv_billing,
            patch(
                "app.modules.payments.service.invalidate_tenant_cache",
                new_callable=AsyncMock,
            ) as mock_inv_tenant,
        ):
            wh_res = asyncio.run(
                process_saas_payment_webhook(
                    valid_wh_sess,
                    provider="STRIPE",
                    raw_body=raw_payload,
                    headers={"X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts_str or ""},
                    now_ts=now_ts,
                )
            )
        self.assertEqual(wh_res["status"], "PROCESSED")
        self.assertEqual(wh_res["invoice_status"], "PAID")
        self.assertTrue(wh_res["billing_gate_lifted"])
        self.assertEqual(wh_res["previous_subscription_status"], "READ_ONLY_GRACE")
        self.assertEqual(wh_res["new_subscription_status"], "ACTIVE")
        self.assertTrue(valid_wh_sess.committed)
        mock_inv_billing.assert_awaited_once_with(
            tenant_id, slug="alnoor-academy", custom_domain="erp.alnoor.edu.ye"
        )
        mock_inv_tenant.assert_awaited_once_with("alnoor-academy", "erp.alnoor.edu.ye")

        # Step D: Duplicate event_id replay returns DUPLICATE_IGNORED without mutating state
        dup_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "provider": "STRIPE",
                        "adapter_type": "STRIPE",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "public_config_json": {},
                        "encrypted_credentials": enc_creds,
                    }
                ),
                _ScriptedResult(
                    first_val={
                        "id": str(uuid4()),
                        "payment_id": pay_id,
                        "processing_status": "PROCESSED",
                    }
                ),
            ]
        )
        dup_res = asyncio.run(
            process_saas_payment_webhook(
                dup_sess,
                provider="STRIPE",
                raw_body=raw_payload,
                headers={"X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts_str or ""},
                now_ts=now_ts,
            )
        )
        self.assertEqual(dup_res["status"], "DUPLICATE_IGNORED")
        self.assertTrue(dup_res["idempotent_replay"])
        self.assertFalse(dup_sess.committed)

    def test_saas_bank_slip_verification_enforces_maker_checker_and_lifts_past_due(self) -> None:
        tenant_id = str(uuid4())
        inv_id = str(uuid4())
        sub_id = str(uuid4())
        pay_id = str(uuid4())

        # Self-verification blocked with 403
        self_verify_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": pay_id,
                        "invoice_id": inv_id,
                        "tenant_id": tenant_id,
                        "amount": Decimal("100.00"),
                        "status": "PENDING",
                        "verification_status": "PENDING_VERIFICATION",
                        "recorded_by": "platform_super_admin",
                        "invoice_number": "SEC-INV-01",
                        "subscription_id": sub_id,
                        "currency_code": "USD",
                        "total_amount": Decimal("100.00"),
                        "amount_paid": Decimal("0.00"),
                        "tenant_slug": "alnoor",
                        "tenant_custom_domain": None,
                    }
                )
            ]
        )
        with self.assertRaises(HTTPException) as ctx_403:
            asyncio.run(
                verify_saas_bank_transfer_slip(
                    self_verify_sess,
                    payment_id=pay_id,
                    decision="VERIFIED",
                    actor_label="platform_super_admin",
                )
            )
        self.assertEqual(ctx_403.exception.status_code, 403)

        # Independent Super Admin verification unlocks PAST_DUE tenant
        ok_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": pay_id,
                        "invoice_id": inv_id,
                        "tenant_id": tenant_id,
                        "amount": Decimal("100.00"),
                        "status": "PENDING",
                        "verification_status": "PENDING_VERIFICATION",
                        "recorded_by": "tenant:alnoor",
                        "invoice_number": "SEC-INV-01",
                        "subscription_id": sub_id,
                        "currency_code": "USD",
                        "total_amount": Decimal("100.00"),
                        "amount_paid": Decimal("0.00"),
                        "tenant_slug": "alnoor",
                        "tenant_custom_domain": None,
                    }
                ),
                _ScriptedResult(),  # UPDATE saas_payments
                _ScriptedResult(),  # UPDATE saas_invoices
                _ScriptedResult(first_val={"id": sub_id, "status": "PAST_DUE", "billing_cycle": "MONTHLY"}),
                _ScriptedResult(),  # UPDATE tenant_subscriptions
                _ScriptedResult(),  # INSERT platform_audit_logs
            ]
        )
        with (
            patch("app.modules.payments.service.invalidate_billing_entitlements_cache", new_callable=AsyncMock),
            patch("app.modules.payments.service.invalidate_tenant_cache", new_callable=AsyncMock),
        ):
            res = asyncio.run(
                verify_saas_bank_transfer_slip(
                    ok_sess,
                    payment_id=pay_id,
                    decision="VERIFIED",
                    actor_label="platform_super_admin",
                    notes="Bank statement matched",
                )
            )
        self.assertEqual(res["verification_status"], "VERIFIED")
        self.assertEqual(res["invoice_status"], "PAID")
        self.assertTrue(res["billing_gate_lifted"])


# ------------------------------------------------------------------
# 5. Per-Tenant Student Online Checkout, Balanced GL, 401 HMAC & Replay Dedup
# ------------------------------------------------------------------
class TestTenantStudentPaymentsAndBalancedGL(unittest.TestCase):
    def test_student_payment_gl_lines_for_all_purposes(self) -> None:
        inv_gl = build_student_payment_gl_lines(payment_purpose="STUDENT_INVOICE", amount=Decimal("120000.00"))
        self.assertTrue(inv_gl["balanced"])
        self.assertEqual(inv_gl["debit_account"], "1103")
        self.assertEqual(inv_gl["credit_account"], "1200")

        wallet_gl = build_student_payment_gl_lines(payment_purpose="CANTEEN_WALLET", amount=Decimal("15000.00"))
        self.assertTrue(wallet_gl["balanced"])
        self.assertEqual(wallet_gl["debit_account"], "1103")
        self.assertEqual(wallet_gl["credit_account"], "2310")

        exam_gl = build_student_payment_gl_lines(payment_purpose="REMOTE_EXAM", amount=Decimal("5000.00"))
        self.assertTrue(exam_gl["balanced"])
        self.assertEqual(exam_gl["debit_account"], "1103")
        self.assertEqual(exam_gl["credit_account"], "4100")

        reg_gl = build_student_payment_gl_lines(payment_purpose="REGISTRATION_FEE", amount=Decimal("25000.00"))
        self.assertTrue(reg_gl["balanced"])
        self.assertEqual(reg_gl["credit_account"], "4100")

    def test_student_checkout_and_webhook_posts_balanced_gl_rejects_401_and_ignores_duplicate(self) -> None:
        tenant = _sample_tenant("alhikma-school")
        student_id = str(uuid4())
        invoice_id = str(uuid4())
        campus_id = str(uuid4())
        receipt_id = str(uuid4())
        je_id = str(uuid4())
        school_secret = "school_alhikma_paytabs_webhook_secret_42"
        enc_creds = encrypt_vault_payload({"server_key": "pt_live_school_key", "webhook_secret": school_secret})

        # 1. Student online checkout via school's own PayTabs config
        chk_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "provider": "PAYTABS",
                        "adapter_type": "REGIONAL_CARD",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "supported_purposes": ["STUDENT_INVOICE", "INSTALLMENT", "CANTEEN_WALLET"],
                        "public_config_json": {"profile_id": "school-pt-99"},
                        "encrypted_credentials": enc_creds,
                        "gl_clearing_account_code": "1103",
                    }
                ),
                _ScriptedResult(
                    first_val={
                        "id": invoice_id,
                        "student_id": student_id,
                        "campus_id": campus_id,
                        "net_amount": Decimal("500.00"),
                        "paid_amount": Decimal("0.00"),
                        "status": "UNPAID",
                        "currency_code": "SAR",
                    }
                ),
            ]
        )
        chk = asyncio.run(
            initiate_student_online_checkout(
                chk_sess,
                tenant=tenant,
                provider="PAYTABS",
                payment_purpose="STUDENT_INVOICE",
                amount=Decimal("500.00"),
                currency_code="SAR",
                idempotency_key=str(uuid4()),
                invoice_id=invoice_id,
            )
        )
        self.assertEqual(chk["status"], "INITIATED")
        self.assertEqual(chk["tenant_slug"], "alhikma-school")
        self.assertEqual(chk["provider"], "PAYTABS")

        # 2. Missing/invalid HMAC signature -> HTTP 401
        raw_body = json.dumps(
            {
                "event_id": "pt_student_evt_7001",
                "event_type": "payment.paid",
                "status": "SUCCEEDED",
                "payment_purpose": "STUDENT_INVOICE",
                "invoice_id": invoice_id,
                "student_id": student_id,
                "amount": "500.00",
                "currency_code": "SAR",
                "tran_ref": "PAY-TRX-7001",
            }
        ).encode("utf-8")

        bad_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "provider": "PAYTABS",
                        "adapter_type": "REGIONAL_CARD",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "public_config_json": {},
                        "encrypted_credentials": enc_creds,
                        "gl_clearing_account_code": "1103",
                    }
                )
            ]
        )
        with self.assertRaises(HTTPException) as ctx_401:
            asyncio.run(
                process_tenant_payment_webhook(
                    bad_sess,
                    tenant=tenant,
                    provider="PAYTABS",
                    raw_body=raw_body,
                    headers={},  # missing signature
                )
            )
        self.assertEqual(ctx_401.exception.status_code, 401)

        # 3. Valid HMAC webhook posts balanced Double-Entry GL (DR 1103 / CR 1200)
        now_ts = int(time.time())
        sig, ts_str = _sign_hmac(school_secret, raw_body, ts=now_ts)
        ok_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "provider": "PAYTABS",
                        "adapter_type": "REGIONAL_CARD",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "public_config_json": {},
                        "encrypted_credentials": enc_creds,
                        "gl_clearing_account_code": "1103",
                    }
                ),
                _ScriptedResult(first_val=None),  # dedup check
                _ScriptedResult(
                    first_val={
                        "id": invoice_id,
                        "student_id": student_id,
                        "campus_id": campus_id,
                        "funding_source": "PARENT",
                        "net_amount": Decimal("500.00"),
                        "paid_amount": Decimal("0.00"),
                        "status": "UNPAID",
                        "currency_code": "SAR",
                        "fx_rate_used": Decimal("140.000000"),
                    }
                ),
                _ScriptedResult(scalar_val=Decimal("140.000000")),  # SELECT rate FROM fx_rates
                _ScriptedResult(first_val={"id": receipt_id}),  # INSERT payment_receipts
                _ScriptedResult(),  # UPDATE student_invoices
                _ScriptedResult(scalar_val="evt-1"),  # INSERT tenant_payment_webhook_events
            ]
        )

        captured_gl_lines: list[Any] = []

        async def _fake_post_je(_db, **kwargs):
            captured_gl_lines.extend(kwargs["lines"])
            total_dr = sum(l.debit for l in kwargs["lines"])
            total_cr = sum(l.credit for l in kwargs["lines"])
            assert total_dr == total_cr and total_dr > Decimal("0.00")
            return {
                "journal_entry_id": je_id,
                "entry_no": "PG-JE-202612-ABCDEF",
                "total_debit": float(total_dr),
                "total_credit": float(total_cr),
            }

        with patch("app.modules.payments.service.post_journal_entry", side_effect=_fake_post_je):
            wh_res = asyncio.run(
                process_tenant_payment_webhook(
                    ok_sess,
                    tenant=tenant,
                    provider="PAYTABS",
                    raw_body=raw_body,
                    headers={"X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts_str or ""},
                    now_ts=now_ts,
                )
            )
        self.assertEqual(wh_res["status"], "PROCESSED")
        self.assertTrue(wh_res["gl_balanced"])
        self.assertEqual(wh_res["receipt_id"], receipt_id)
        self.assertEqual(wh_res["journal_entry"]["journal_entry_id"], je_id)
        self.assertEqual(len(captured_gl_lines), 2)
        self.assertEqual(captured_gl_lines[0].account_code, "1103")
        self.assertEqual(captured_gl_lines[0].debit, Decimal("500.00"))
        self.assertEqual(captured_gl_lines[1].account_code, "1200")
        self.assertEqual(captured_gl_lines[1].credit, Decimal("500.00"))
        self.assertTrue(ok_sess.committed)

        # 4. Duplicate event_id replay -> DUPLICATE_IGNORED & zero GL calls
        dup_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "provider": "PAYTABS",
                        "adapter_type": "REGIONAL_CARD",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "public_config_json": {},
                        "encrypted_credentials": enc_creds,
                        "gl_clearing_account_code": "1103",
                    }
                ),
                _ScriptedResult(
                    first_val={
                        "id": str(uuid4()),
                        "receipt_id": receipt_id,
                        "journal_entry_id": je_id,
                        "processing_status": "PROCESSED",
                    }
                ),
            ]
        )
        with patch("app.modules.payments.service.post_journal_entry", new_callable=AsyncMock) as mock_gl:
            dup_res = asyncio.run(
                process_tenant_payment_webhook(
                    dup_sess,
                    tenant=tenant,
                    provider="PAYTABS",
                    raw_body=raw_body,
                    headers={"X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts_str or ""},
                    now_ts=now_ts,
                )
            )
        self.assertEqual(dup_res["status"], "DUPLICATE_IGNORED")
        self.assertTrue(dup_res["idempotent_replay"])
        mock_gl.assert_not_awaited()


# ------------------------------------------------------------------
# 6. Teacher/Staff Encrypted Payouts, WPS CSV Neutralization, Wallet Batch & Balanced Payroll GL
# ------------------------------------------------------------------
class TestStaffPayoutsAndPayrollDisbursement(unittest.TestCase):
    def test_csv_formula_neutralization_and_wps_export(self) -> None:
        self.assertEqual(neutralize_csv_cell("=CMD|' /C calc'!A0"), "'=CMD|' /C calc'!A0")
        self.assertEqual(neutralize_csv_cell("+2+5+cmd|' /C calc'!A0"), "'+2+5+cmd|' /C calc'!A0")
        self.assertEqual(neutralize_csv_cell("-10+20"), "'-10+20")
        self.assertEqual(neutralize_csv_cell("@SUM(A1:A10)"), "'@SUM(A1:A10)")
        self.assertEqual(neutralize_csv_cell("  =HYPERLINK(\"http://evil\")"), "'  =HYPERLINK(\"http://evil\")")
        self.assertEqual(neutralize_csv_cell("Ahmed Ali"), "Ahmed Ali")

        wps = generate_wps_bank_csv(
            [
                {
                    "employee_code": "EMP-001",
                    "account_holder_name": "=HYPERLINK(\"http://bad.example\",\"Click\")",
                    "bank_code": "KRM",
                    "iban": "YE09KRM000123456789",
                    "currency_code": "YER",
                    "net_salary": Decimal("180000.00"),
                    "allowances_total": Decimal("20000.00"),
                    "deductions_total": Decimal("5000.00"),
                }
            ],
            pay_period="2026-12",
            batch_reference="PAY-202612-ABC123",
            currency_code="YER",
        )
        self.assertEqual(wps["record_count"], 1)
        self.assertEqual(wps["total_amount"], 180000.0)
        self.assertIn("'=HYPERLINK", wps["csv_content"])
        self.assertIn("SCR,PAY-202612-ABC123,1,,,YER,180000.00", wps["csv_content"])

    def test_staff_payout_encryption_and_mixed_channel_payroll_disbursement_with_balanced_gl(self) -> None:
        staff_bank = str(uuid4())
        staff_wallet_1 = str(uuid4())
        staff_wallet_2 = str(uuid4())
        staff_cash = str(uuid4())
        run_id = str(uuid4())
        campus_id = str(uuid4())
        je_id = str(uuid4())
        batch_id = str(uuid4())
        now = datetime.now(timezone.utc)

        # 1. Upsert staff payout method encrypts IBAN and returns only masked destination
        enc_bank = encrypt_vault_payload({"iban": "SA4420000001234567891234", "account_number": None, "wallet_number": None, "national_id": None})
        upsert_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": str(uuid4()),
                        "staff_id": staff_bank,
                        "payout_method": "BANK_WPS",
                        "bank_code": "NCB",
                        "bank_name": "SNB AlAhli",
                        "wallet_provider": None,
                        "account_holder_name": "Fatima Hassan",
                        "masked_destination": "SA******************1234",
                        "currency_code": "YER",
                        "is_verified": True,
                        "updated_at": now,
                    }
                )
            ]
        )
        saved_pm = asyncio.run(
            upsert_staff_payout_method(
                upsert_sess,
                staff_id=staff_bank,
                payout_method="BANK_WPS",
                account_holder_name="Fatima Hassan",
                bank_code="NCB",
                bank_name="SNB AlAhli",
                iban="SA4420000001234567891234",
                currency_code="YER",
                is_verified=True,
                updated_by_user_id=str(uuid4()),
            )
        )
        self.assertEqual(saved_pm["masked_destination"], "SA******************1234")
        self.assertNotIn("SA4420000001234567891234", json.dumps(saved_pm))
        sql_enc_param = upsert_sess.executed[0][1]["enc_details"]
        self.assertNotIn("SA4420000001234567891234", sql_enc_param)
        self.assertEqual(decrypt_vault_payload(sql_enc_param)["iban"], "SA4420000001234567891234")

        # 2. Mixed-channel payroll disbursement (BANK_WPS + JAWALI + FLOOSAK + CASH_VOUCHER)
        enc_w1 = encrypt_vault_payload({"wallet_number": "771001122"})
        enc_w2 = encrypt_vault_payload({"wallet_number": "733998877"})
        enc_cash = encrypt_vault_payload({"national_id": "01010123456"})

        disb_sess = _ScriptedSession(
            [
                _ScriptedResult(first_val=None),  # idempotency batch lookup
                _ScriptedResult(
                    first_val={
                        "id": run_id,
                        "campus_id": campus_id,
                        "period_month": date(2026, 12, 1),
                        "status": "APPROVED",
                        "total_net": Decimal("500000.00"),
                        "journal_entry_id": str(uuid4()),
                    }
                ),
                _ScriptedResult(
                    all_vals=[
                        {
                            "staff_id": staff_bank,
                            "basic_salary": Decimal("200000.00"),
                            "allowances_total": Decimal("20000.00"),
                            "overtime_amount": Decimal("0.00"),
                            "deductions_total": Decimal("10000.00"),
                            "net_salary": Decimal("210000.00"),
                            "employee_code": "TCH-001",
                            "legacy_bank_iban": None,
                            "full_name_en": "=CMD|Fatima",
                            "full_name_ar": "فاطمة حسن",
                            "payout_method": "BANK_WPS",
                            "bank_code": "NCB",
                            "bank_name": "SNB",
                            "wallet_provider": None,
                            "account_holder_name": "=CMD|Fatima",
                            "encrypted_account_details": enc_bank,
                            "currency_code": "YER",
                        },
                        {
                            "staff_id": staff_wallet_1,
                            "basic_salary": Decimal("120000.00"),
                            "allowances_total": Decimal("10000.00"),
                            "overtime_amount": Decimal("0.00"),
                            "deductions_total": Decimal("0.00"),
                            "net_salary": Decimal("130000.00"),
                            "employee_code": "TCH-002",
                            "legacy_bank_iban": None,
                            "full_name_en": "Omar Saleh",
                            "full_name_ar": "عمر صالح",
                            "payout_method": "MOBILE_WALLET",
                            "bank_code": None,
                            "bank_name": None,
                            "wallet_provider": "JAWALI",
                            "account_holder_name": "Omar Saleh",
                            "encrypted_account_details": enc_w1,
                            "currency_code": "YER",
                        },
                        {
                            "staff_id": staff_wallet_2,
                            "basic_salary": Decimal("90000.00"),
                            "allowances_total": Decimal("0.00"),
                            "overtime_amount": Decimal("0.00"),
                            "deductions_total": Decimal("0.00"),
                            "net_salary": Decimal("90000.00"),
                            "employee_code": "TCH-003",
                            "legacy_bank_iban": None,
                            "full_name_en": "Nadia Ali",
                            "full_name_ar": "نادية علي",
                            "payout_method": "MOBILE_WALLET",
                            "bank_code": None,
                            "bank_name": None,
                            "wallet_provider": "FLOOSAK",
                            "account_holder_name": "Nadia Ali",
                            "encrypted_account_details": enc_w2,
                            "currency_code": "YER",
                        },
                        {
                            "staff_id": staff_cash,
                            "basic_salary": Decimal("70000.00"),
                            "allowances_total": Decimal("0.00"),
                            "overtime_amount": Decimal("0.00"),
                            "deductions_total": Decimal("0.00"),
                            "net_salary": Decimal("70000.00"),
                            "employee_code": "STF-004",
                            "legacy_bank_iban": None,
                            "full_name_en": "Khaled Naser",
                            "full_name_ar": "خالد ناصر",
                            "payout_method": "CASH_VOUCHER",
                            "bank_code": None,
                            "bank_name": None,
                            "wallet_provider": None,
                            "account_holder_name": "Khaled Naser",
                            "encrypted_account_details": enc_cash,
                            "currency_code": "YER",
                        },
                    ]
                ),
                _ScriptedResult(first_val={"id": batch_id}),  # INSERT payroll_disbursement_batches
                _ScriptedResult(),  # UPDATE payroll_runs -> PAID
            ]
        )

        posted_gl_lines: list[Any] = []

        async def _fake_payroll_gl(_db, **kwargs):
            posted_gl_lines.extend(kwargs["lines"])
            total_dr = sum(l.debit for l in kwargs["lines"])
            total_cr = sum(l.credit for l in kwargs["lines"])
            assert total_dr == total_cr
            return {
                "journal_entry_id": je_id,
                "entry_no": "PAYD-JE-202612-001",
                "total_debit": float(total_dr),
                "total_credit": float(total_cr),
            }

        with patch("app.modules.payments.service.post_journal_entry", side_effect=_fake_payroll_gl):
            disb = asyncio.run(
                disburse_payroll_run_with_payouts(
                    disb_sess,
                    tenant=_sample_tenant(),
                    run_id=run_id,
                    idempotency_key=str(uuid4()),
                    disbursement_date=date(2026, 12, 27),
                    actor_user_id=str(uuid4()),
                )
            )

        self.assertEqual(disb["status"], "PAID")
        self.assertEqual(disb["staff_count"], 4)
        self.assertEqual(disb["total_amount"], 500000.0)
        self.assertTrue(disb["gl_balanced"])
        self.assertTrue(disb_sess.committed)

        # WPS CSV generated with formula neutralization
        self.assertIsNotNone(disb["wps_csv_export"])
        self.assertEqual(disb["wps_csv_export"]["record_count"], 1)
        self.assertIn("'=CMD|Fatima", disb["wps_csv_export"]["csv_content"])
        self.assertIn("SA4420000001234567891234", disb["wps_csv_export"]["csv_content"])

        # Wallet batch payload grouped by provider (JAWALI + FLOOSAK)
        wb = disb["wallet_batch_payload"]
        self.assertEqual(wb["total_recipients"], 2)
        self.assertEqual(wb["total_amount"], 220000.0)
        providers_map = {b["wallet_provider"]: b for b in wb["provider_batches"]}
        self.assertEqual(providers_map["JAWALI"]["total_amount"], 130000.0)
        self.assertEqual(providers_map["FLOOSAK"]["total_amount"], 90000.0)

        # Cash voucher generated
        self.assertEqual(len(disb["cash_vouchers"]), 1)
        self.assertEqual(disb["cash_vouchers"][0]["amount"], 70000.0)

        # Balanced Payroll GL: DR 2150 Salaries Payable = 500,000 | CR 1101 = 70,000, CR 1102 = 210,000, CR 1103 = 220,000
        dr_lines = [l for l in posted_gl_lines if l.debit > Decimal("0.00")]
        cr_lines = {l.account_code: l.credit for l in posted_gl_lines if l.credit > Decimal("0.00")}
        self.assertEqual(len(dr_lines), 1)
        self.assertEqual(dr_lines[0].account_code, "2150")
        self.assertEqual(dr_lines[0].debit, Decimal("500000.00"))
        self.assertEqual(cr_lines["1101"], Decimal("70000.00"))
        self.assertEqual(cr_lines["1102"], Decimal("210000.00"))
        self.assertEqual(cr_lines["1103"], Decimal("220000.00"))
        self.assertEqual(sum(l.debit for l in posted_gl_lines), sum(l.credit for l in posted_gl_lines))

    def test_canteen_wallet_webhook_router_mounting_and_payroll_idempotency(self) -> None:
        from fastapi import FastAPI
        from app.modules.payments import (
            finance_payment_gateways_router,
            hr_payouts_router,
            public_payment_webhooks_router,
            saas_billing_checkout_router,
            super_admin_payment_gateways_router,
        )

        app = FastAPI()
        for rtr in (
            super_admin_payment_gateways_router,
            saas_billing_checkout_router,
            finance_payment_gateways_router,
            hr_payouts_router,
            public_payment_webhooks_router,
        ):
            app.include_router(rtr)

        mounted = {(tuple(sorted(r.methods)), r.path) for r in app.routes if hasattr(r, "methods")}
        for expected in (
            (("POST",), "/api/v1/billing/checkout"),
            (("GET",), "/api/v1/super-admin/payment-gateways"),
            (("PUT",), "/api/v1/super-admin/payment-gateways"),
            (("POST",), "/api/v1/webhooks/saas-payments/{provider}"),
            (("GET",), "/api/v1/finance/payment-gateways"),
            (("PUT",), "/api/v1/finance/payment-gateways"),
            (("POST",), "/api/v1/finance/online-checkout"),
            (("POST",), "/api/v1/webhooks/tenant-payments/{tenant_slug}/{provider}"),
            (("GET",), "/api/v1/hr/staff/{staff_id}/payout-method"),
            (("PUT",), "/api/v1/hr/staff/{staff_id}/payout-method"),
            (("POST",), "/api/v1/hr/payroll/{run_id}/disburse"),
        ):
            self.assertIn(expected, mounted)

        # Canteen Digital Wallet top-up via Jawali mobile wallet webhook posts DR 1103 / CR 2150
        tenant = _sample_tenant("alhikma-school")
        student_id = str(uuid4())
        wallet_id = str(uuid4())
        campus_id = str(uuid4())
        je_id = str(uuid4())
        jw_secret = "school_jawali_secret_999"
        enc_jw = encrypt_vault_payload({"webhook_secret": jw_secret})
        now_ts = int(time.time())
        raw_body = json.dumps(
            {
                "event_id": "jw_wallet_topup_001",
                "event_type": "wallet.payment.completed",
                "status": "SUCCEEDED",
                "payment_purpose": "CANTEEN_WALLET",
                "student_id": student_id,
                "amount": "15000.00",
                "currency_code": "YER",
            }
        ).encode("utf-8")
        sig, ts_str = _sign_hmac(jw_secret, raw_body, ts=now_ts)

        wallet_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "provider": "JAWALI",
                        "adapter_type": "MOBILE_WALLET",
                        "is_enabled": True,
                        "is_sandbox": True,
                        "public_config_json": {"merchant_code": "SCH-01"},
                        "encrypted_credentials": enc_jw,
                        "gl_clearing_account_code": "1103",
                    }
                ),
                _ScriptedResult(first_val=None),  # dedup
                _ScriptedResult(
                    first_val={
                        "id": wallet_id,
                        "liability_gl_code": "2150",
                        "campus_id": campus_id,
                    }
                ),
                _ScriptedResult(),  # UPDATE student_wallets
                _ScriptedResult(),  # INSERT canteen_pos_transactions
                _ScriptedResult(scalar_val="evt-1"),  # INSERT tenant_payment_webhook_events
            ]
        )
        captured: list[Any] = []

        async def _fake_wallet_gl(_db, **kwargs):
            captured.extend(kwargs["lines"])
            return {"journal_entry_id": je_id, "entry_no": "PG-JE-WAL-1"}

        with patch("app.modules.payments.service.post_journal_entry", side_effect=_fake_wallet_gl):
            w_res = asyncio.run(
                process_tenant_payment_webhook(
                    wallet_sess,
                    tenant=tenant,
                    provider="JAWALI",
                    raw_body=raw_body,
                    headers={"X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts_str or ""},
                    now_ts=now_ts,
                )
            )
        self.assertEqual(w_res["status"], "PROCESSED")
        self.assertEqual(w_res["payment_purpose"], "CANTEEN_WALLET")
        self.assertTrue(w_res["gl_balanced"])
        self.assertEqual(captured[0].account_code, "1103")
        self.assertEqual(captured[0].debit, Decimal("15000.00"))
        self.assertEqual(captured[1].account_code, "2150")
        self.assertEqual(captured[1].credit, Decimal("15000.00"))

        # Payroll disbursement idempotency replay returns cached batch without double-posting GL
        replay_sess = _ScriptedSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": str(uuid4()),
                        "payroll_run_id": str(uuid4()),
                        "total_amount": Decimal("500000.00"),
                        "staff_count": 4,
                        "channel_breakdown_json": {"BANK_WPS": 210000.0},
                        "wps_csv_checksum_sha256": "abc123",
                        "wallet_batch_payload_json": {},
                        "journal_entry_id": je_id,
                    }
                )
            ]
        )
        with patch("app.modules.payments.service.post_journal_entry", new_callable=AsyncMock) as mock_gl:
            replay = asyncio.run(
                disburse_payroll_run_with_payouts(
                    replay_sess,
                    tenant=tenant,
                    run_id=str(uuid4()),
                    idempotency_key=str(uuid4()),
                )
            )
        self.assertTrue(replay["idempotent_replay"])
        mock_gl.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
