"""Master Baseline v2.0 Contract Tests: Explicit State Machines, Sector Rules, BR-001..BR-008 & 35 Grades.

Runs cleanly under both `python3 -m unittest discover -s backend/tests -v` (zero external
packages required) and `pytest backend/tests/test_v2_baseline_state_machines_and_sectors.py -v`.
"""
from __future__ import annotations

import os
import sys
import types
import unittest
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("JWT_SECRET_KEY", "test-v2-baseline-jwt-secret-key-minimum-32-chars")
os.environ.setdefault("PLATFORM_ADMIN_API_KEY", "test-v2-baseline-admin-api-key")
os.environ.setdefault("FIELD_ENCRYPTION_KEY", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")


def _install_minimal_fastapi_stub() -> None:
    """Provides lightweight FastAPI HTTPException/status stubs when running on stdlib-only Python."""
    try:
        import fastapi  # noqa: F401
        return
    except ModuleNotFoundError:
        pass

    fastapi_mod = types.ModuleType("fastapi")

    class _HTTPException(Exception):
        def __init__(self, status_code: int, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

    status_mod = types.ModuleType("fastapi.status")
    status_mod.HTTP_400_BAD_REQUEST = 400
    status_mod.HTTP_401_UNAUTHORIZED = 401
    status_mod.HTTP_403_FORBIDDEN = 403
    status_mod.HTTP_404_NOT_FOUND = 404
    status_mod.HTTP_409_CONFLICT = 409
    status_mod.HTTP_422_UNPROCESSABLE_ENTITY = 422

    fastapi_mod.HTTPException = _HTTPException
    fastapi_mod.status = status_mod
    sys.modules["fastapi"] = fastapi_mod
    sys.modules["fastapi.status"] = status_mod


_install_minimal_fastapi_stub()

from fastapi import HTTPException  # noqa: E402

from app.core.grade_matrix import (  # noqa: E402
    CANONICAL_23_GRADES,
    SEPARATED_35_GRADE_MATRIX,
    validate_section_gender_compatibility,
    validate_stage_code,
)
from app.core.sector_rules import (  # noqa: E402
    get_sector_policy,
    resolve_invoice_funding_source,
    validate_admission_sector_rules,
    validate_civil_service_export_allowed,
    validate_textbook_inventory_sector_rule,
)
from app.core.state_machines import (  # noqa: E402
    normalize_invoice_status,
    validate_admission_transition,
    validate_approval_transition,
    validate_invoice_transition,
    validate_outbox_transition,
    validate_receipt_transition,
    validate_tenant_transition,
    validate_uuidv4_idempotency_key,
)


class TestExplicitStateMachines(unittest.TestCase):
    # 1. Admission Application State Machine
    def test_admission_valid_private_pipeline_and_public_zoning_shortcut(self) -> None:
        self.assertEqual(validate_admission_transition("INQUIRY", "APPLIED"), "APPLIED")
        self.assertEqual(validate_admission_transition("APPLIED", "DOC_REVIEW"), "DOC_REVIEW")
        self.assertEqual(validate_admission_transition("DOC_REVIEW", "EXAM"), "EXAM")
        self.assertEqual(validate_admission_transition("EXAM", "ACCEPTED"), "ACCEPTED")
        self.assertEqual(validate_admission_transition("ACCEPTED", "ENROLLED"), "ENROLLED")
        self.assertEqual(validate_admission_transition("DOC_REVIEW", "REJECTED"), "REJECTED")

        # PUBLIC sector catchment zoning allows DOC_REVIEW -> ACCEPTED without entrance exam
        self.assertEqual(
            validate_admission_transition(
                "DOC_REVIEW", "ACCEPTED", institution_sector="PUBLIC"
            ),
            "ACCEPTED",
        )
        # PRIVATE sector must NOT skip EXAM
        with self.assertRaises(HTTPException) as ctx:
            validate_admission_transition(
                "DOC_REVIEW", "ACCEPTED", institution_sector="PRIVATE"
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_admission_rejects_illegal_skips_and_terminal_mutations(self) -> None:
        illegal_pairs = [
            ("INQUIRY", "ACCEPTED"),
            ("INQUIRY", "ENROLLED"),
            ("APPLIED", "ENROLLED"),
            ("EXAM", "ENROLLED"),
            ("ENROLLED", "REJECTED"),
            ("ENROLLED", "APPLIED"),
            ("REJECTED", "ACCEPTED"),
            ("REJECTED", "ENROLLED"),
        ]
        for curr, nxt in illegal_pairs:
            with self.subTest(transition=f"{curr}->{nxt}"):
                with self.assertRaises(HTTPException) as ctx:
                    validate_admission_transition(curr, nxt)
                self.assertEqual(ctx.exception.status_code, 409)

        with self.assertRaises(HTTPException) as ctx:
            validate_admission_transition("APPLIED", "BOGUS_STATE")
        self.assertEqual(ctx.exception.status_code, 400)

    # 2. Student Invoice State Machine
    def test_student_invoice_lifecycle_and_maker_checker_void_gate(self) -> None:
        self.assertEqual(normalize_invoice_status("UNPAID"), "ISSUED")
        self.assertEqual(normalize_invoice_status("PARTIAL"), "PARTIALLY_PAID")
        self.assertEqual(normalize_invoice_status("CANCELLED"), "VOIDED")

        # Valid forward transitions
        self.assertEqual(validate_invoice_transition("DRAFT", "ISSUED"), "ISSUED")
        self.assertEqual(validate_invoice_transition("ISSUED", "PARTIALLY_PAID"), "PARTIALLY_PAID")
        self.assertEqual(validate_invoice_transition("PARTIALLY_PAID", "PARTIALLY_PAID"), "PARTIALLY_PAID")
        self.assertEqual(validate_invoice_transition("PARTIALLY_PAID", "PAID"), "PAID")
        self.assertEqual(validate_invoice_transition("ISSUED", "PAID"), "PAID")

        # DRAFT -> VOIDED allowed without approval (never posted to GL)
        self.assertEqual(validate_invoice_transition("DRAFT", "VOIDED"), "VOIDED")

        # ISSUED / PARTIALLY_PAID -> VOIDED BLOCKED without approved Maker-Checker request
        for open_state in ("ISSUED", "PARTIALLY_PAID", "UNPAID", "PARTIAL"):
            with self.subTest(void_without_approval=open_state):
                with self.assertRaises(HTTPException) as ctx:
                    validate_invoice_transition(
                        open_state, "VOIDED", has_approved_void_request=False
                    )
                self.assertEqual(ctx.exception.status_code, 409)
                self.assertIn("INVOICE_VOID_APPROVAL_REQUIRED", str(ctx.exception.detail))

        # Allowed once Maker-Checker approval is APPROVED
        self.assertEqual(
            validate_invoice_transition("ISSUED", "VOIDED", has_approved_void_request=True),
            "VOIDED",
        )
        self.assertEqual(
            validate_invoice_transition(
                "PARTIALLY_PAID", "VOIDED", has_approved_void_request=True
            ),
            "VOIDED",
        )

        # Illegal transitions & terminal immutability
        for curr, nxt in [
            ("DRAFT", "PARTIALLY_PAID"),
            ("DRAFT", "PAID"),
            ("PAID", "VOIDED"),
            ("PAID", "ISSUED"),
            ("VOIDED", "ISSUED"),
            ("VOIDED", "PAID"),
        ]:
            with self.subTest(illegal_invoice=f"{curr}->{nxt}"):
                with self.assertRaises(HTTPException) as ctx:
                    validate_invoice_transition(curr, nxt, has_approved_void_request=True)
                self.assertEqual(ctx.exception.status_code, 409)

    # 3. Payment Receipt State Machine
    def test_payment_receipt_transitions(self) -> None:
        self.assertEqual(
            validate_receipt_transition("PENDING_VERIFICATION", "VERIFIED"), "VERIFIED"
        )
        self.assertEqual(
            validate_receipt_transition("PENDING_VERIFICATION", "REJECTED"), "REJECTED"
        )
        for curr, nxt in [
            ("VERIFIED", "REJECTED"),
            ("VERIFIED", "PENDING_VERIFICATION"),
            ("REJECTED", "VERIFIED"),
            ("REJECTED", "PENDING_VERIFICATION"),
        ]:
            with self.subTest(illegal_receipt=f"{curr}->{nxt}"):
                with self.assertRaises(HTTPException) as ctx:
                    validate_receipt_transition(curr, nxt)
                self.assertEqual(ctx.exception.status_code, 409)

    # 4. Maker-Checker Approval State Machine (BR-005 / SoD)
    def test_maker_checker_approval_blocks_self_approval_and_redecision(self) -> None:
        maker = uuid4()
        checker = uuid4()

        self.assertEqual(
            validate_approval_transition(
                "PENDING", "APPROVED", requested_by=maker, reviewed_by=checker
            ),
            "APPROVED",
        )
        self.assertEqual(
            validate_approval_transition(
                "PENDING", "REJECTED", requested_by=maker, reviewed_by=checker
            ),
            "REJECTED",
        )

        # Self-approval MUST fail with 409
        with self.assertRaises(HTTPException) as ctx:
            validate_approval_transition(
                "PENDING", "APPROVED", requested_by=maker, reviewed_by=maker
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("APPROVAL_SELF_APPROVAL_BLOCKED", str(ctx.exception.detail))

        # Terminal approval cannot be re-decided
        for curr, nxt in [("APPROVED", "REJECTED"), ("REJECTED", "APPROVED")]:
            with self.assertRaises(HTTPException) as ctx:
                validate_approval_transition(
                    curr, nxt, requested_by=maker, reviewed_by=checker
                )
            self.assertEqual(ctx.exception.status_code, 409)

    # 5. Notification Outbox State Machine
    def test_notification_outbox_transitions_and_dlq_requeue(self) -> None:
        self.assertEqual(validate_outbox_transition("QUEUED", "SENT"), "SENT")
        self.assertEqual(validate_outbox_transition("SENT", "DELIVERED"), "DELIVERED")
        self.assertEqual(validate_outbox_transition("QUEUED", "QUEUED"), "QUEUED")
        self.assertEqual(validate_outbox_transition("QUEUED", "FAILED"), "FAILED")
        self.assertEqual(validate_outbox_transition("QUEUED", "DEAD_LETTER"), "DEAD_LETTER")
        self.assertEqual(validate_outbox_transition("FAILED", "QUEUED"), "QUEUED")
        self.assertEqual(validate_outbox_transition("FAILED", "DEAD_LETTER"), "DEAD_LETTER")
        self.assertEqual(validate_outbox_transition("DEAD_LETTER", "QUEUED"), "QUEUED")

        for curr, nxt in [
            ("QUEUED", "DELIVERED"),
            ("DELIVERED", "FAILED"),
            ("DELIVERED", "QUEUED"),
            ("SENT", "QUEUED"),
            ("DEAD_LETTER", "DELIVERED"),
        ]:
            with self.subTest(illegal_outbox=f"{curr}->{nxt}"):
                with self.assertRaises(HTTPException) as ctx:
                    validate_outbox_transition(curr, nxt)
                self.assertEqual(ctx.exception.status_code, 409)

    # 6. Tenant Lifecycle State Machine (Control Plane)
    def test_tenant_lifecycle_transitions_and_archived_terminal_guard(self) -> None:
        self.assertEqual(validate_tenant_transition("PROVISIONING", "ACTIVE"), "ACTIVE")
        self.assertEqual(validate_tenant_transition("ACTIVE", "SUSPENDED"), "SUSPENDED")
        self.assertEqual(validate_tenant_transition("SUSPENDED", "ACTIVE"), "ACTIVE")
        self.assertEqual(validate_tenant_transition("ACTIVE", "ARCHIVED"), "ARCHIVED")
        self.assertEqual(validate_tenant_transition("SUSPENDED", "ARCHIVED"), "ARCHIVED")

        for curr, nxt in [
            ("PROVISIONING", "SUSPENDED"),
            ("ACTIVE", "PROVISIONING"),
            ("SUSPENDED", "PROVISIONING"),
            ("ARCHIVED", "ACTIVE"),
            ("ARCHIVED", "SUSPENDED"),
            ("ARCHIVED", "PROVISIONING"),
        ]:
            with self.subTest(illegal_tenant=f"{curr}->{nxt}"):
                with self.assertRaises(HTTPException) as ctx:
                    validate_tenant_transition(curr, nxt)
                self.assertEqual(ctx.exception.status_code, 409)


class TestPrivateVsPublicSectorRules(unittest.TestCase):
    def test_sector_policies_differentiate_private_and_public_behaviors(self) -> None:
        priv = get_sector_policy("PRIVATE")
        pub = get_sector_policy("PUBLIC")

        self.assertEqual(priv.default_funding_source, "PARENT")
        self.assertTrue(priv.allow_sibling_discount)
        self.assertTrue(priv.allow_private_payroll_gl_posting)
        self.assertFalse(priv.allow_civil_service_export)
        self.assertEqual(priv.default_textbook_tx_type, "STUDENT_SALE")

        self.assertEqual(pub.default_funding_source, "MINISTRY_GRANT")
        self.assertFalse(pub.allow_sibling_discount)
        self.assertFalse(pub.allow_private_payroll_gl_posting)
        self.assertTrue(pub.allow_civil_service_export)
        self.assertTrue(pub.require_public_zoning_code_on_enroll)
        self.assertEqual(pub.default_textbook_tx_type, "FREE_ISSUE_CUSTODY")

    def test_finance_funding_source_enforcement(self) -> None:
        # PRIVATE defaults to PARENT and permits SCHOLARSHIP
        self.assertEqual(
            resolve_invoice_funding_source(
                "PRIVATE", requested_funding_source=None, gross_amount=Decimal("250000.00")
            ),
            "PARENT",
        )
        self.assertEqual(
            resolve_invoice_funding_source(
                "PRIVATE", requested_funding_source="SCHOLARSHIP", gross_amount=Decimal("250000.00")
            ),
            "SCHOLARSHIP",
        )

        # PUBLIC defaults to MINISTRY_GRANT and blocks commercial PARENT tuition billing
        self.assertEqual(
            resolve_invoice_funding_source(
                "PUBLIC", requested_funding_source=None, gross_amount=Decimal("50000.00")
            ),
            "MINISTRY_GRANT",
        )
        with self.assertRaises(HTTPException) as ctx:
            resolve_invoice_funding_source(
                "PUBLIC", requested_funding_source="PARENT", gross_amount=Decimal("50000.00")
            )
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("PUBLIC_SECTOR_TUITION_FORBIDDEN", str(ctx.exception.detail))

    def test_admissions_public_zoning_code_enforcement(self) -> None:
        # PRIVATE does not require zoning code
        self.assertIsNone(
            validate_admission_sector_rules("PRIVATE", public_zoning_code=None, require_zoning_now=True)
        )
        # PUBLIC requires zoning code upon enrollment
        with self.assertRaises(HTTPException) as ctx:
            validate_admission_sector_rules("PUBLIC", public_zoning_code="  ", require_zoning_now=True)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("PUBLIC_ZONING_REQUIRED", str(ctx.exception.detail))

        self.assertEqual(
            validate_admission_sector_rules("PUBLIC", public_zoning_code="  sanaa-d3 ", require_zoning_now=True),
            "sanaa-d3",
        )

    def test_hr_civil_service_export_and_operations_textbook_custody(self) -> None:
        # HR civil service export allowed only for PUBLIC
        validate_civil_service_export_allowed("PUBLIC")
        with self.assertRaises(HTTPException) as ctx:
            validate_civil_service_export_allowed("PRIVATE")
        self.assertEqual(ctx.exception.status_code, 400)

        # Operations textbooks: PRIVATE allows STUDENT_SALE; PUBLIC mandates FREE_ISSUE_CUSTODY / TEXTBOOK_LOAN
        validate_textbook_inventory_sector_rule("PRIVATE", item_category="TEXTBOOK", tx_type="STUDENT_SALE")
        validate_textbook_inventory_sector_rule("PUBLIC", item_category="TEXTBOOK", tx_type="TEXTBOOK_LOAN")
        with self.assertRaises(HTTPException) as ctx:
            validate_textbook_inventory_sector_rule("PUBLIC", item_category="TEXTBOOK", tx_type="STUDENT_SALE")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("PUBLIC_TEXTBOOK_SALE_FORBIDDEN", str(ctx.exception.detail))


class Test35SeparatedGradesAndBusinessRules(unittest.TestCase):
    def test_canonical_23_grades_and_35_separated_sections_complete_matrix(self) -> None:
        self.assertEqual(len(CANONICAL_23_GRADES), 23)
        self.assertEqual(len(SEPARATED_35_GRADE_MATRIX), 35)

        grade_codes = [g.code for g in CANONICAL_23_GRADES]
        self.assertEqual(grade_codes[0], "PRE0")
        self.assertEqual(grade_codes[1], "KG1")
        self.assertEqual(grade_codes[2], "KG2")
        for num in range(1, 13):
            self.assertIn(f"G{num}", grade_codes)
            matching = [e for e in SEPARATED_35_GRADE_MATRIX if e.grade_code == f"G{num}"]
            self.assertEqual(len(matching), 2, f"G{num} must have Boys + Girls separated sections")
            self.assertEqual({m.gender_scope for m in matching}, {"MALE", "FEMALE"})
        for higher in ("COL-FOUND", "COL-Y1", "COL-Y2", "COL-Y3", "COL-Y4", "PG-DIP", "PG-MSC", "PG-PHD"):
            self.assertIn(higher, grade_codes)

        # Ensure every entry has bilingual EN + AR names
        for entry in SEPARATED_35_GRADE_MATRIX:
            self.assertTrue(entry.grade_name_en and entry.grade_name_ar)
            self.assertTrue(entry.section_name_en and entry.section_name_ar)

    def test_stage_code_and_section_gender_scope_enforcement(self) -> None:
        self.assertEqual(validate_stage_code("PRIMARY", level_type="K12_GRADE"), "PRIMARY")
        self.assertEqual(validate_stage_code("POSTGRAD", level_type="COLLEGE_PROGRAM"), "POSTGRAD")

        with self.assertRaises(HTTPException) as ctx:
            validate_stage_code("COLLEGE", level_type="K12_GRADE")
        self.assertEqual(ctx.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx:
            validate_stage_code("PRIMARY", level_type="COLLEGE_PROGRAM")
        self.assertEqual(ctx.exception.status_code, 400)

        # Gender scope guard
        validate_section_gender_compatibility("MALE", "MALE")
        validate_section_gender_compatibility("FEMALE", "FEMALE")
        validate_section_gender_compatibility("MALE", "MIXED")
        validate_section_gender_compatibility("FEMALE", "MIXED")

        with self.assertRaises(HTTPException) as ctx:
            validate_section_gender_compatibility("MALE", "FEMALE")
        self.assertEqual(ctx.exception.status_code, 409)

        with self.assertRaises(HTTPException) as ctx:
            validate_section_gender_compatibility("FEMALE", "MALE")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_br_003_uuidv4_idempotency_key_validator(self) -> None:
        valid = str(uuid4())
        self.assertEqual(validate_uuidv4_idempotency_key(valid, required=True), valid)
        self.assertIsNone(validate_uuidv4_idempotency_key("", required=False))

        for bad in ("", "not-a-uuid", "12345678-1234-1234-8234-1234567890ab"):
            with self.subTest(bad_key=bad):
                with self.assertRaises(HTTPException) as ctx:
                    validate_uuidv4_idempotency_key(bad, required=True)
                self.assertEqual(ctx.exception.status_code, 400)

    def test_migration_0005_and_phase_a2_non_regression_contracts(self) -> None:
        mig0005 = (
            BACKEND_ROOT / "alembic_tenant/versions/0005_state_machines_and_35_grades.py"
        ).read_text(encoding="utf-8")
        self.assertIn('revision: str = "0005_state_machines_and_35_grades"', mig0005)
        self.assertIn('down_revision: str | None = "0004_accounting_remediation"', mig0005)
        self.assertIn("chk_student_invoices_status_v2", mig0005)
        self.assertIn("void_approval_request_id", mig0005)
        self.assertIn("chk_notification_outbox_status_v2", mig0005)
        self.assertIn("trg_audit_approval_requests", mig0005)

        # Verify PgBouncer transaction-mode setting remains intact (BR-001 / infra)
        tenancy_src = (BACKEND_ROOT / "app/core/tenancy.py").read_text(encoding="utf-8")
        self.assertIn('"statement_cache_size": 0', tenancy_src)

        # Verify every router wires the v2.0 state-machine / sector guards
        sis_src = (BACKEND_ROOT / "app/modules/sis/router.py").read_text(encoding="utf-8")
        fin_src = (BACKEND_ROOT / "app/modules/finance/router.py").read_text(encoding="utf-8")
        hr_src = (BACKEND_ROOT / "app/modules/hr/router.py").read_text(encoding="utf-8")
        ops_src = (BACKEND_ROOT / "app/modules/operations/router.py").read_text(encoding="utf-8")
        admin_src = (
            BACKEND_ROOT / "app/modules/admin_cms/super_admin_and_cms_router.py"
        ).read_text(encoding="utf-8")
        worker_src = (BACKEND_ROOT / "app/worker.py").read_text(encoding="utf-8")
        comms_src = (
            BACKEND_ROOT / "app/modules/communications/communications_service.py"
        ).read_text(encoding="utf-8")
        acad_src = (BACKEND_ROOT / "app/modules/academics/router.py").read_text(encoding="utf-8")

        self.assertIn("validate_admission_transition", sis_src)
        self.assertIn("validate_section_gender_compatibility", sis_src)
        self.assertIn("validate_invoice_transition", fin_src)
        self.assertIn("validate_receipt_transition", fin_src)
        self.assertIn("validate_approval_transition", fin_src)
        self.assertIn("export-civil-service-sheet", hr_src)
        self.assertIn("validate_civil_service_export_allowed", hr_src)
        self.assertIn("validate_textbook_inventory_sector_rule", ops_src)
        self.assertIn("validate_tenant_transition", admin_src)
        self.assertIn("validate_outbox_transition", worker_src)
        self.assertIn("validate_outbox_transition", comms_src)
        self.assertIn("/grades-matrix", acad_src)
        self.assertIn("validate_stage_code", acad_src)


if __name__ == "__main__":
    unittest.main()
