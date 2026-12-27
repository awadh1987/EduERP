"""Phase E10.1 Unit Tests — SaaS Plans, Usage Metering, Automated Billing Gates & Dunning.

Covers:
  1. Single-head Alembic migrations & schema contracts:
     - alembic_control: 0004_platform_landing_motion -> 0005_saas_billing_and_gates
     - alembic_tenant:  0015_tenant_landing_motion
     - Tables & constraints: saas_plans, saas_coupons, tenant_subscriptions,
       saas_usage_snapshots, saas_invoices, saas_payments
  2. Per-student & per-teacher seat limits (402 Payment Required with bilingual guidance,
     and allowance when `allow_overage_billing` is enabled + custom_overrides_json).
  3. Module & infrastructure plan gating (`allow_custom_domain`, `allow_external_db`,
     `hide_platform_branding`, `enabled_modules`, `ai_token_quota`, `storage_quota_mb`).
  4. `READ_ONLY_GRACE` write blocking (402) with read, data export, billing, and
     `/super-admin` non-lockout allowance — plus HTTP middleware verification.
  5. Coupon, usage overage, mid-cycle proration, VAT totals & ZATCA-style QR digest math.
  6. Celery daily metering, renewal invoice generation, and dunning transitions
     (`ACTIVE -> PAST_DUE -> READ_ONLY_GRACE -> SUSPENDED`) with bilingual
     `notification_outbox` reminders.
"""
from __future__ import annotations

import ast
import asyncio
import base64
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.responses import JSONResponse

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.billing_gate import (  # noqa: E402
    SubscriptionEntitlements,
    billing_gate_http_middleware,
    check_ai_token_quota_gate,
    check_infrastructure_feature_gate,
    check_module_entitlement,
    check_storage_quota_gate,
    check_student_seat_gate,
    check_teacher_seat_gate,
    evaluate_subscription_access,
    is_billing_gate_exempt_path,
    is_data_export_request,
    resolve_effective_entitlements,
)
from app.modules.billing.service import (  # noqa: E402
    CouponSpec,
    apply_coupon_discount,
    build_bilingual_dunning_notification,
    calculate_proration,
    calculate_usage_overage,
    calculate_vat_invoice_totals,
    evaluate_dunning_transition,
    evaluate_tenant_metering_and_dunning_cycle,
    generate_invoice_qr_verification_digest,
    validate_subscription_transition,
)


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        rev: str | None = None
        down: str | None = None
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


def _starter_entitlements(**overrides) -> SubscriptionEntitlements:
    base = dict(
        tenant_id="11111111-1111-4111-8111-111111111111",
        subscription_id="22222222-2222-4222-8222-222222222222",
        plan_id="33333333-3333-4333-8333-333333333333",
        plan_code="STARTER",
        plan_name_en="Starter School Cloud",
        plan_name_ar="الباقة الأساسية للمدارس",
        status="ACTIVE",
        included_students=250,
        included_teachers=25,
        allow_overage_billing=False,
        price_per_student=0.0,
        price_per_teacher=0.0,
        storage_quota_mb=5120,
        ai_token_quota=100_000,
        included_modules={
            "sis": True,
            "finance": True,
            "lms": False,
            "ai": False,
        },
        allow_external_db=False,
        allow_custom_domain=False,
        hide_platform_branding=False,
        sector_scope="PRIVATE",
    )
    base.update(overrides)
    return SubscriptionEntitlements(**base)


class TestPhaseE101MigrationsAndContracts(unittest.TestCase):
    def test_single_head_control_0005_and_tenant_0015(self) -> None:
        ctrl_heads, ctrl_revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_control" / "versions")
        self.assertEqual(len(ctrl_heads), 1, f"Expected single control Alembic head, found: {ctrl_heads}")
        self.assertIn("0005_saas_billing_and_gates", ctrl_revs)
        self.assertEqual(
            ctrl_revs["0005_saas_billing_and_gates"],
            "0004_platform_landing_motion",
        )

        tenant_heads, tenant_revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(tenant_heads), 1, f"Expected single tenant Alembic head, found: {tenant_heads}")
        self.assertIn("0015_tenant_landing_motion", tenant_revs)
        self.assertEqual(
            tenant_revs["0015_tenant_landing_motion"],
            "0014_enterprise_approval_engine",
        )

        mig_src = (
            BACKEND_ROOT / "alembic_control" / "versions" / "0005_saas_billing_and_gates.py"
        ).read_text(encoding="utf-8")
        for required_token in (
            "CREATE TABLE IF NOT EXISTS saas_plans",
            "billing_cycle",
            "price_per_student",
            "price_per_teacher",
            "included_students",
            "included_teachers",
            "storage_quota_mb",
            "ai_token_quota",
            "trial_days",
            "included_modules_json",
            "allow_external_db",
            "allow_custom_domain",
            "hide_platform_branding",
            "sector_scope",
            "CREATE TABLE IF NOT EXISTS saas_coupons",
            "discount_type",
            "max_redemptions",
            "ALTER TABLE tenant_subscriptions",
            "READ_ONLY_GRACE",
            "current_period_start",
            "current_period_end",
            "grace_ends_at",
            "custom_overrides_json",
            "CREATE TABLE IF NOT EXISTS saas_usage_snapshots",
            "active_students_count",
            "active_teachers_count",
            "calculated_overage_amount",
            "CREATE TABLE IF NOT EXISTS saas_invoices",
            "qr_verification_digest",
            "CREATE TABLE IF NOT EXISTS saas_payments",
            "idempotency_key",
        ):
            self.assertIn(required_token, mig_src)

    def test_router_middleware_and_worker_wiring_contracts(self) -> None:
        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        for token in (
            "billing_gate_http_middleware",
            "super_admin_billing_router",
            "tenant_billing_router",
            "app.include_router(super_admin_billing_router)",
            "app.include_router(tenant_billing_router)",
        ):
            self.assertIn(token, main_src)

        sis_src = (BACKEND_ROOT / "app" / "modules" / "sis" / "router.py").read_text(encoding="utf-8")
        self.assertIn("enforce_student_seat_limit", sis_src)

        hr_src = (BACKEND_ROOT / "app" / "modules" / "hr" / "router.py").read_text(encoding="utf-8")
        self.assertIn("enforce_teacher_seat_limit", hr_src)

        ext_src = (
            BACKEND_ROOT / "app" / "modules" / "admin_cms" / "external_db_and_domains_router.py"
        ).read_text(encoding="utf-8")
        self.assertIn('enforce_infrastructure_feature_for_tenant(tenant_id, "allow_external_db")', ext_src)
        self.assertIn('enforce_infrastructure_feature_for_tenant(tenant_id, "allow_custom_domain")', ext_src)

        brand_src = (
            BACKEND_ROOT / "app" / "modules" / "branding" / "branding_router.py"
        ).read_text(encoding="utf-8")
        self.assertIn('enforce_infrastructure_feature_for_tenant(tenant.tenant_id, "hide_platform_branding")', brand_src)

        ai_src = (BACKEND_ROOT / "app" / "modules" / "ai" / "router.py").read_text(encoding="utf-8")
        self.assertIn("enforce_ai_token_quota_for_tenant", ai_src)

        billing_router_src = (
            BACKEND_ROOT / "app" / "modules" / "billing" / "router.py"
        ).read_text(encoding="utf-8")
        self.assertIn("Idempotency-Key", billing_router_src)
        self.assertIn("validate_uuidv4_idempotency_key", billing_router_src)
        self.assertIn("INSERT INTO platform_audit_logs", billing_router_src)

        # Celery Beat schedule & worker contracts for daily metering, renewal & dunning
        worker_src = (BACKEND_ROOT / "app" / "worker.py").read_text(encoding="utf-8")
        ast.parse(worker_src)
        for token in (
            "daily-saas-metering-renewal-and-dunning",
            "app.worker.run_daily_saas_metering_and_dunning",
            "def run_tenant_saas_metering_and_dunning(",
            "def run_daily_saas_metering_and_dunning(",
            "evaluate_tenant_metering_and_dunning_cycle",
            "INSERT INTO saas_usage_snapshots",
            "INSERT INTO saas_invoices",
            "UPDATE tenant_subscriptions",
            "INSERT INTO notification_outbox",
            "INSERT INTO platform_audit_logs",
            "invalidate_billing_entitlements_cache",
        ):
            self.assertIn(token, worker_src)


class TestPhaseE101SeatAndFeatureGates(unittest.TestCase):
    def test_student_and_teacher_seat_limits_and_overage_bypass(self) -> None:
        starter = _starter_entitlements(included_students=250, included_teachers=25, allow_overage_billing=False)

        # Below limit passes
        ok_stu = check_student_seat_gate(starter, active_students_count=249, adding=1)
        self.assertTrue(ok_stu["allowed"])
        self.assertFalse(ok_stu["overage_billable"])

        # At limit raises 402 Payment Required with bilingual guidance
        with self.assertRaises(HTTPException) as stu_ctx:
            check_student_seat_gate(starter, active_students_count=250, adding=1)
        self.assertEqual(stu_ctx.exception.status_code, 402)
        detail = stu_ctx.exception.detail
        self.assertEqual(detail["error_code"], "STUDENT_SEAT_LIMIT_EXCEEDED")
        self.assertEqual(detail["current_usage"], 250)
        self.assertEqual(detail["limit"], 250)
        self.assertEqual(detail["upgrade_url"], "/billing")
        self.assertIn("250/250", detail["message_en"])
        self.assertIn("الحد الأقصى لمقاعد الطلاب", detail["message_ar"])
        self.assertTrue(detail["upgrade_guidance_en"])
        self.assertTrue(detail["upgrade_guidance_ar"])

        # Teacher seat gate at limit raises 402
        with self.assertRaises(HTTPException) as tch_ctx:
            check_teacher_seat_gate(starter, active_teachers_count=25, adding=1)
        self.assertEqual(tch_ctx.exception.status_code, 402)
        self.assertEqual(tch_ctx.exception.detail["error_code"], "TEACHER_SEAT_LIMIT_EXCEEDED")
        self.assertIn("المعلمين", tch_ctx.exception.detail["message_ar"])

        # With overage billing enabled, exceeding included seats is permitted & flagged billable
        growth = _starter_entitlements(
            plan_code="GROWTH",
            included_students=1000,
            included_teachers=100,
            allow_overage_billing=True,
            price_per_student=0.5,
            price_per_teacher=2.0,
        )
        over_stu = check_student_seat_gate(growth, active_students_count=1005, adding=1)
        self.assertTrue(over_stu["allowed"])
        self.assertTrue(over_stu["overage_billable"])
        self.assertEqual(over_stu["overage_seats"], 6)

        over_tch = check_teacher_seat_gate(growth, active_teachers_count=102, adding=1)
        self.assertTrue(over_tch["allowed"])
        self.assertTrue(over_tch["overage_billable"])
        self.assertEqual(over_tch["overage_seats"], 3)

    def test_custom_domain_external_db_white_label_and_quota_gates(self) -> None:
        starter = _starter_entitlements()
        for feat in ("allow_custom_domain", "allow_external_db", "hide_platform_branding"):
            with self.assertRaises(HTTPException) as ctx:
                check_infrastructure_feature_gate(starter, feat)
            self.assertEqual(ctx.exception.status_code, 402)
            self.assertEqual(ctx.exception.detail["error_code"], "FEATURE_NOT_IN_PLAN")
            self.assertEqual(ctx.exception.detail["feature"], feat)
            self.assertIn("/billing", ctx.exception.detail["upgrade_guidance_ar"])

        # Growth plan allows custom_domain & hide_platform_branding, still gates external_db
        growth = _starter_entitlements(
            plan_code="GROWTH",
            allow_custom_domain=True,
            hide_platform_branding=True,
            allow_external_db=False,
            included_modules={"lms": True, "ai": True},
            ai_token_quota=50_000,
        )
        self.assertTrue(check_infrastructure_feature_gate(growth, "allow_custom_domain")["allowed"])
        self.assertTrue(check_infrastructure_feature_gate(growth, "hide_platform_branding")["allowed"])
        with self.assertRaises(HTTPException) as ext_ctx:
            check_infrastructure_feature_gate(growth, "allow_external_db")
        self.assertEqual(ext_ctx.exception.status_code, 402)

        # Enterprise plan allows external_db as well
        enterprise = resolve_effective_entitlements(
            tenant_id="11111111-1111-4111-8111-111111111111",
            plan={
                "id": "p-ent",
                "code": "ENTERPRISE",
                "name_en": "Enterprise",
                "name_ar": "المؤسسات",
                "included_students": 5000,
                "included_teachers": 400,
                "allow_external_db": True,
                "allow_custom_domain": True,
                "hide_platform_branding": True,
                "included_modules_json": {"lms": True, "ai": True},
                "ai_token_quota": 500_000,
                "storage_quota_mb": 102400,
            },
            subscription={
                "id": "s-1",
                "status": "ACTIVE",
                "custom_overrides_json": {"included_students": 7500},
            },
        )
        self.assertEqual(enterprise.included_students, 7500)
        self.assertTrue(check_infrastructure_feature_gate(enterprise, "allow_external_db")["allowed"])

        # Module & AI token & Storage quota gates
        with self.assertRaises(HTTPException) as mod_ctx:
            check_module_entitlement(starter, "lms")
        self.assertEqual(mod_ctx.exception.status_code, 402)
        self.assertEqual(mod_ctx.exception.detail["error_code"], "MODULE_NOT_IN_PLAN")

        self.assertTrue(check_ai_token_quota_gate(growth, tokens_used=49_000, requested_tokens=500)["allowed"])
        with self.assertRaises(HTTPException) as ai_ctx:
            check_ai_token_quota_gate(growth, tokens_used=49_800, requested_tokens=500)
        self.assertEqual(ai_ctx.exception.status_code, 402)
        self.assertEqual(ai_ctx.exception.detail["error_code"], "AI_TOKEN_QUOTA_EXCEEDED")

        with self.assertRaises(HTTPException) as st_ctx:
            check_storage_quota_gate(starter, storage_used_mb=5100.0, adding_mb=50.0)
        self.assertEqual(st_ctx.exception.status_code, 402)
        self.assertEqual(st_ctx.exception.detail["error_code"], "STORAGE_QUOTA_EXCEEDED")


class TestPhaseE101ReadOnlyGraceAndNonLockout(unittest.TestCase):
    def test_read_only_grace_allows_reads_exports_billing_and_blocks_writes_with_402(self) -> None:
        grace_ent = _starter_entitlements(
            status="READ_ONLY_GRACE",
            grace_ends_at="2027-01-05T00:00:00+00:00",
        )

        # GET reads allowed
        for path in ("/api/v1/sis/students", "/api/v1/finance/invoices", "/api/v1/hr/staff"):
            res = evaluate_subscription_access(grace_ent, method="GET", path=path)
            self.assertTrue(res["allowed"])
            self.assertTrue(res["read_only_grace"])

        # Data exports allowed (both GET and POST export routes)
        for method, path in (
            ("GET", "/api/v1/sis/students/123/id-card-pdf"),
            ("POST", "/api/v1/hr/payroll/runs/123/export-ministry"),
            ("POST", "/api/v1/hr/payroll/runs/123/export-civil-service-sheet"),
            ("POST", "/api/v1/backups/export"),
        ):
            self.assertTrue(is_data_export_request(path, method))
            res = evaluate_subscription_access(grace_ent, method=method, path=path)
            self.assertTrue(res["allowed"])

        # Billing, payments, and Super Admin routes are NEVER locked out
        for method, path in (
            ("GET", "/api/v1/billing/invoices"),
            ("POST", "/api/v1/billing/invoices/abc/pay"),
            ("POST", "/api/v1/billing/subscription/change-plan"),
            ("GET", "/super-admin"),
            ("POST", "/api/v1/super-admin/billing/plans"),
            ("POST", "/control/v1/super-admin/tenants"),
        ):
            self.assertTrue(is_billing_gate_exempt_path(path, method))
            res = evaluate_subscription_access(grace_ent, method=method, path=path)
            self.assertTrue(res["allowed"])

        # Mutating ERP writes MUST return 402 Payment Required
        for method, path in (
            ("POST", "/api/v1/sis/admissions/123/approve"),
            ("POST", "/api/v1/hr/staff"),
            ("PUT", "/api/v1/branding"),
            ("PATCH", "/api/v1/sis/students/123/profile"),
            ("DELETE", "/api/v1/cms/media/123"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                evaluate_subscription_access(grace_ent, method=method, path=path)
            self.assertEqual(ctx.exception.status_code, 402)
            self.assertEqual(ctx.exception.detail["error_code"], "READ_ONLY_GRACE_ACTIVE")
            self.assertIn("وضع القراءة فقط", ctx.exception.detail["message_ar"])

    def test_suspended_blocks_erp_but_never_locks_out_billing_or_super_admin(self) -> None:
        suspended_ent = _starter_entitlements(status="SUSPENDED")

        with self.assertRaises(HTTPException) as ctx:
            evaluate_subscription_access(suspended_ent, method="GET", path="/api/v1/sis/students")
        self.assertEqual(ctx.exception.status_code, 402)
        self.assertEqual(ctx.exception.detail["error_code"], "SUBSCRIPTION_SUSPENDED")

        # Still allows billing settlement & super-admin
        self.assertTrue(
            evaluate_subscription_access(
                suspended_ent, method="POST", path="/api/v1/billing/invoices/inv-1/pay"
            )["allowed"]
        )
        self.assertTrue(
            evaluate_subscription_access(
                suspended_ent, method="GET", path="/api/v1/super-admin/billing/invoices"
            )["allowed"]
        )

    def test_http_middleware_enforces_read_only_grace_and_adds_status_header(self) -> None:
        grace_ent = _starter_entitlements(
            status="READ_ONLY_GRACE",
            grace_ends_at="2027-01-05T00:00:00+00:00",
        )

        async def _next(_req):
            return JSONResponse({"ok": True}, status_code=200)

        def _make_req(method: str, path: str):
            return SimpleNamespace(
                method=method,
                url=SimpleNamespace(path=path),
                headers={"X-Tenant-Slug": "future-academy-ye"},
                state=SimpleNamespace(),
            )

        async def _run() -> None:
            with patch(
                "app.core.billing_gate.load_tenant_entitlements",
                new=AsyncMock(return_value=grace_ent),
            ):
                # Write blocked with 402
                resp_write = await billing_gate_http_middleware(
                    _make_req("POST", "/api/v1/hr/staff"), _next
                )
                self.assertEqual(resp_write.status_code, 402)
                body = json.loads(resp_write.body.decode("utf-8"))
                self.assertEqual(body["detail"]["error_code"], "READ_ONLY_GRACE_ACTIVE")

                # Read allowed with X-Billing-Status header
                resp_read = await billing_gate_http_middleware(
                    _make_req("GET", "/api/v1/hr/staff"), _next
                )
                self.assertEqual(resp_read.status_code, 200)
                self.assertEqual(resp_read.headers.get("X-Billing-Status"), "READ_ONLY_GRACE")

                # Billing payment always allowed
                resp_pay = await billing_gate_http_middleware(
                    _make_req("POST", "/api/v1/billing/invoices/123/pay"), _next
                )
                self.assertEqual(resp_pay.status_code, 200)

        asyncio.run(_run())


class TestPhaseE101CouponProrationAndVatQrMath(unittest.TestCase):
    def test_usage_overage_coupon_proration_and_vat_qr_digest(self) -> None:
        # 1. Per-student & per-teacher overage math
        ov = calculate_usage_overage(
            active_students_count=1120,
            active_teachers_count=115,
            included_students=1000,
            included_teachers=100,
            price_per_student=Decimal("0.5000"),
            price_per_teacher=Decimal("2.0000"),
            currency_code="USD",
        )
        self.assertEqual(ov["billable_overage_students"], 120)
        self.assertEqual(ov["billable_overage_teachers"], 15)
        self.assertEqual(ov["student_overage_amount"], Decimal("60.00"))
        self.assertEqual(ov["teacher_overage_amount"], Decimal("30.00"))
        self.assertEqual(ov["calculated_overage_amount"], Decimal("90.00"))
        self.assertEqual(len(ov["line_items"]), 2)

        # 2. Coupons: PERCENT, FIXED, expired, and exhausted
        now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        pct_coupon = CouponSpec(
            code="SCHOOL20",
            discount_type="PERCENT",
            discount_value=Decimal("20.00"),
            max_redemptions=100,
            redemptions_count=12,
            valid_until=now + timedelta(days=30),
            is_active=True,
        )
        pct_res = apply_coupon_discount(Decimal("250.00"), pct_coupon, now=now)
        self.assertEqual(pct_res["discount_amount"], Decimal("50.00"))
        self.assertEqual(pct_res["net_amount"], Decimal("200.00"))

        fixed_coupon = CouponSpec(
            code="GRANT500",
            discount_type="FIXED",
            discount_value=Decimal("500.00"),
            is_active=True,
        )
        fixed_res = apply_coupon_discount(Decimal("300.00"), fixed_coupon, now=now)
        self.assertEqual(fixed_res["discount_amount"], Decimal("300.00"))
        self.assertEqual(fixed_res["net_amount"], Decimal("0.00"))

        expired_coupon = CouponSpec(
            code="OLD10",
            discount_type="PERCENT",
            discount_value=Decimal("10.00"),
            valid_until=now - timedelta(days=1),
            is_active=True,
        )
        with self.assertRaises(ValueError):
            apply_coupon_discount(Decimal("100.00"), expired_coupon, now=now)

        exhausted_coupon = CouponSpec(
            code="MAXED",
            discount_type="FIXED",
            discount_value=Decimal("25.00"),
            max_redemptions=5,
            redemptions_count=5,
            is_active=True,
        )
        with self.assertRaises(ValueError):
            apply_coupon_discount(Decimal("100.00"), exhausted_coupon, now=now)

        # 3. Mid-cycle proration (exact halfway upgrade $100 -> $300 => credit -$50, charge +$150, net +$100)
        p_start = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
        p_end = datetime(2026, 12, 31, 0, 0, tzinfo=timezone.utc)
        mid = datetime(2026, 12, 16, 0, 0, tzinfo=timezone.utc)
        prorated = calculate_proration(
            old_plan_code="STARTER",
            old_plan_price=Decimal("100.00"),
            new_plan_code="GROWTH",
            new_plan_price=Decimal("300.00"),
            period_start=p_start,
            period_end=p_end,
            change_at=mid,
        )
        self.assertEqual(prorated["unused_credit_amount"], Decimal("50.00"))
        self.assertEqual(prorated["prorated_charge_amount"], Decimal("150.00"))
        self.assertEqual(prorated["net_proration_amount"], Decimal("100.00"))
        self.assertEqual(prorated["amount_due_now"], Decimal("100.00"))
        self.assertEqual(prorated["credit_carry_forward"], Decimal("0.00"))

        # Downgrade yields zero amount_due_now and positive credit_carry_forward
        downgrade = calculate_proration(
            old_plan_code="GROWTH",
            old_plan_price=Decimal("300.00"),
            new_plan_code="STARTER",
            new_plan_price=Decimal("100.00"),
            period_start=p_start,
            period_end=p_end,
            change_at=mid,
        )
        self.assertEqual(downgrade["amount_due_now"], Decimal("0.00"))
        self.assertEqual(downgrade["credit_carry_forward"], Decimal("100.00"))

        # 4. VAT invoice totals + deterministic ZATCA-style QR verification digest
        totals = calculate_vat_invoice_totals(
            prorated["line_items"],
            coupon=pct_coupon,
            vat_rate_percent=Decimal("15.000"),
            now=now,
        )
        # Subtotal 100.00 - 20% (20.00) = 80.00 taxable; 15% VAT = 12.00; Total = 92.00
        self.assertEqual(totals["subtotal_amount"], Decimal("100.00"))
        self.assertEqual(totals["discount_amount"], Decimal("20.00"))
        self.assertEqual(totals["vat_amount"], Decimal("12.00"))
        self.assertEqual(totals["total_amount"], Decimal("92.00"))

        qr = generate_invoice_qr_verification_digest(
            invoice_number="SEC-INV-202612-ABCDEF",
            issued_at=now,
            total_amount=totals["total_amount"],
            vat_amount=totals["vat_amount"],
            currency_code="USD",
        )
        self.assertEqual(len(qr["qr_verification_digest"]), 64)
        decoded_tlv = base64.b64decode(qr["qr_payload_base64"])
        self.assertIn(b"School Education Cloud", decoded_tlv)
        self.assertIn(b"92.00", decoded_tlv)
        self.assertIn(b"12.00", decoded_tlv)


class TestPhaseE101CeleryDunningTransitions(unittest.TestCase):
    def test_full_dunning_progression_and_bilingual_outbox_reminders(self) -> None:
        plan = {
            "code": "GROWTH",
            "name_en": "Growth Campus & LMS",
            "name_ar": "باقة النمو والتعليم الإلكتروني",
            "billing_cycle": "MONTHLY",
            "currency_code": "USD",
            "base_price": Decimal("249.00"),
            "price_per_student": Decimal("0.5000"),
            "price_per_teacher": Decimal("2.0000"),
            "included_students": 1000,
            "included_teachers": 100,
            "allow_overage_billing": True,
        }
        p_start = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc)
        p_end = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
        usage = {
            "active_students_count": 1040,
            "active_teachers_count": 105,
            "storage_used_mb": 1420.5,
            "ai_tokens_used": 85000,
        }

        # Step 1: Period end reached -> issues renewal invoice (249 + 20 + 10 = 279 + 15% VAT = 320.85)
        # and transitions ACTIVE -> PAST_DUE with bilingual dunning reminder
        t1 = datetime(2026, 12, 27, 2, 0, tzinfo=timezone.utc)
        res1 = evaluate_tenant_metering_and_dunning_cycle(
            tenant_name_en="Future Academy",
            tenant_name_ar="أكاديمية المستقبل",
            plan=plan,
            subscription={
                "status": "ACTIVE",
                "current_period_start": p_start,
                "current_period_end": p_end,
                "grace_ends_at": None,
                "auto_renew": True,
            },
            usage_counts=usage,
            now=t1,
            past_due_grace_days=7,
            read_only_grace_days=7,
        )
        self.assertEqual(res1["usage_snapshot"]["calculated_overage_amount"], Decimal("30.00"))
        self.assertIsNotNone(res1["renewal_invoice"])
        self.assertEqual(res1["renewal_invoice"]["subtotal_amount"], Decimal("279.00"))
        self.assertEqual(res1["renewal_invoice"]["total_amount"], Decimal("320.85"))
        self.assertTrue(res1["dunning"]["changed"])
        self.assertEqual(res1["dunning"]["previous_status"], "ACTIVE")
        self.assertEqual(res1["dunning"]["new_status"], "PAST_DUE")
        self.assertEqual(len(res1["outbox_notifications"]), 1)
        self.assertIn("متأخرة السداد", res1["outbox_notifications"][0]["body"])
        self.assertIn("PAST DUE", res1["outbox_notifications"][0]["body"])

        unpaid_inv = {
            "invoice_number": res1["renewal_invoice"]["invoice_number"],
            "amount_due": res1["renewal_invoice"]["total_amount"],
            "currency_code": "USD",
        }

        # Step 2: 7 days past due -> PAST_DUE -> READ_ONLY_GRACE
        t2 = p_end + timedelta(days=7, hours=1)
        res2 = evaluate_tenant_metering_and_dunning_cycle(
            tenant_name_en="Future Academy",
            tenant_name_ar="أكاديمية المستقبل",
            plan=plan,
            subscription={
                "status": "PAST_DUE",
                "current_period_start": p_start,
                "current_period_end": p_end,
                "grace_ends_at": res1["dunning"]["grace_ends_at"],
                "auto_renew": True,
            },
            usage_counts=usage,
            unpaid_overdue_invoice=unpaid_inv,
            now=t2,
            past_due_grace_days=7,
            read_only_grace_days=7,
        )
        self.assertTrue(res2["dunning"]["changed"])
        self.assertEqual(res2["dunning"]["previous_status"], "PAST_DUE")
        self.assertEqual(res2["dunning"]["new_status"], "READ_ONLY_GRACE")
        self.assertIsNotNone(res2["dunning"]["grace_ends_at"])
        self.assertIn("READ_ONLY_GRACE", res2["outbox_notifications"][0]["body"])
        self.assertIn("وضع القراءة فقط", res2["outbox_notifications"][0]["body"])

        # Step 3: Read-only grace expired (+7 days) -> READ_ONLY_GRACE -> SUSPENDED
        t3 = res2["dunning"]["grace_ends_at"] + timedelta(hours=1)
        res3 = evaluate_tenant_metering_and_dunning_cycle(
            tenant_name_en="Future Academy",
            tenant_name_ar="أكاديمية المستقبل",
            plan=plan,
            subscription={
                "status": "READ_ONLY_GRACE",
                "current_period_start": p_start,
                "current_period_end": p_end,
                "grace_ends_at": res2["dunning"]["grace_ends_at"],
                "auto_renew": True,
            },
            usage_counts=usage,
            unpaid_overdue_invoice=unpaid_inv,
            now=t3,
            past_due_grace_days=7,
            read_only_grace_days=7,
        )
        self.assertTrue(res3["dunning"]["changed"])
        self.assertEqual(res3["dunning"]["previous_status"], "READ_ONLY_GRACE")
        self.assertEqual(res3["dunning"]["new_status"], "SUSPENDED")
        self.assertIn("SUSPENDED", res3["outbox_notifications"][0]["body"])
        self.assertIn("تم تعليق الاشتراك", res3["outbox_notifications"][0]["subject"])
        self.assertIn("تم تعليق اشتراك النظام", res3["outbox_notifications"][0]["body"])
        self.assertIn("/billing", res3["outbox_notifications"][0]["body"])

        # Illegal subscription state transition check (e.g., SUSPENDED -> READ_ONLY_GRACE rejected with 409)
        self.assertEqual(validate_subscription_transition("SUSPENDED", "ACTIVE"), "ACTIVE")
        with self.assertRaises(HTTPException) as tr_ctx:
            validate_subscription_transition("SUSPENDED", "READ_ONLY_GRACE")
        self.assertEqual(tr_ctx.exception.status_code, 409)

        # Direct helper smoke checks
        direct = evaluate_dunning_transition(
            current_status="ACTIVE",
            current_period_end=p_end,
            grace_ends_at=None,
            has_unpaid_overdue_invoice=False,
            now=p_start + timedelta(days=5),
        )
        self.assertFalse(direct["changed"])
        notif = build_bilingual_dunning_notification(
            stage="RENEWAL_INVOICE_ISSUED",
            tenant_name_en="Future Academy",
            tenant_name_ar="أكاديمية المستقبل",
            invoice_number="SEC-INV-202612-0001",
            amount_due=Decimal("115.00"),
        )
        self.assertIn("فاتورة تجديد الاشتراك", notif["body_ar"])
        self.assertIn("renewal invoice", notif["body_en"])


if __name__ == "__main__":
    unittest.main()
