"""Phase E8.1 Tests — Enterprise Approval Engine Schema, Core State Machine & Security Safeguards.

Covers:
  1. Single-head Alembic tenant migration chain (`0013_student_teacher_dossiers` -> `0014_enterprise_approval_engine`)
     and append-only row-level audit triggers on all 4 audited tables.
  2. Router & FastAPI entrypoint registration contracts (`/api/v1/approvals/*`).
  3. Conditional threshold routing (`condition_json` e.g. `amount > 50000`, `discount_percent > 20`).
  4. Multi-stage SEQUENTIAL and PARALLEL_QUORUM step completion & duplicate-reviewer prevention.
  5. Strict Segregation of Duties (SoD) unconditional `403` denial (direct maker & delegated maker).
  6. Tamper-evident `payload_sha256` verification blocking final execution with `409 Conflict`.
  7. Return-to-Maker (`CHANGES_REQUESTED`) revision & resubmission loop resetting step chain and hash.
  8. Valid time-bounded out-of-office delegations vs. expired, not-yet-active, and revoked delegations.
  9. Strict media path confinement under `/media/{tenant_slug}/approvals/` (URL validation & disk writes).
 10. `Idempotency-Key` UUIDv4 enforcement and replay safety (double-click never executes twice).
"""
from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.modules.approvals.service import (  # noqa: E402
    APPROVAL_ENTITY_TYPES,
    ApprovalActor,
    ApprovalEngineError,
    ApprovalEngineService,
    compute_payload_sha256,
    evaluate_step_condition,
    store_approval_attachment,
    validate_approval_attachment_url,
    validate_idempotency_key,
    verify_payload_integrity,
)

VALID_PDF = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"0" * 32


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rev = down = None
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


class TestPhaseE81MigrationAndRouterContracts(unittest.TestCase):
    def test_single_head_alembic_migration_0014_and_audit_triggers(self) -> None:
        heads, revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(heads), 1, f"Expected single tenant Alembic head, found: {heads}")
        self.assertEqual(
            revs["0014_enterprise_approval_engine"],
            "0013_student_teacher_dossiers",
        )

        mig_src = (
            BACKEND_ROOT / "alembic_tenant" / "versions" / "0014_enterprise_approval_engine.py"
        ).read_text(encoding="utf-8")

        for required_token in (
            "CREATE TABLE IF NOT EXISTS approval_workflows",
            "CREATE TABLE IF NOT EXISTS approval_workflow_steps",
            "CREATE TABLE IF NOT EXISTS approval_instances",
            "CREATE TABLE IF NOT EXISTS approval_step_tasks",
            "CREATE TABLE IF NOT EXISTS approval_delegations",
            "SEQUENTIAL",
            "PARALLEL_QUORUM",
            "CHANGES_REQUESTED",
            "payload_snapshot_json",
            "payload_sha256",
            "current_step_order",
            "idempotency_key",
            "uq_approval_step_tasks_idempotency",
            "chk_approval_delegation_distinct_users",
            "chk_approval_delegation_window",
            "trg_audit_approval_workflows",
            "trg_audit_approval_instances",
            "trg_audit_approval_step_tasks",
            "trg_audit_approval_delegations",
            "record_row_audit_event",
        ):
            self.assertIn(required_token, mig_src)

        for entity_type in APPROVAL_ENTITY_TYPES:
            self.assertIn(f"'{entity_type}'", mig_src)

    def test_approvals_router_mounted_and_endpoint_contracts_present(self) -> None:
        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("from app.modules.approvals.router import approvals_router", main_src)
        self.assertIn("app.include_router(approvals_router)", main_src)

        router_src = (BACKEND_ROOT / "app" / "modules" / "approvals" / "router.py").read_text(encoding="utf-8")
        for sig in (
            'prefix="/api/v1/approvals"',
            '"/workflows"',
            '"/workflows/{workflow_id}/steps"',
            '"/delegations"',
            '"/delegations/{delegation_id}/revoke"',
            '"/instances"',
            '"/instances/{instance_id}/approve"',
            '"/instances/{instance_id}/reject"',
            '"/instances/{instance_id}/request-changes"',
            '"/instances/{instance_id}/resubmit"',
            '"/instances/{instance_id}/cancel"',
            '"/instances/{instance_id}/attachments"',
            "FOR UPDATE",
            "assert_campus_access",
            "verify_payload_integrity",
            "validate_idempotency_key",
            "validate_approval_attachment_url",
        ):
            self.assertIn(sig, router_src)


class TestConditionalRoutingAndQuorum(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = ApprovalEngineService(tenant_slug="future-academy-ye")
        self.campus_main = str(uuid4())
        self.maker_id = str(uuid4())
        self.finance_mgr = ApprovalActor(
            user_id=str(uuid4()),
            roles=["FINANCE_MANAGER"],
            campus_ids=[self.campus_main],
        )
        self.principal = ApprovalActor(
            user_id=str(uuid4()),
            roles=["PRINCIPAL"],
            campus_ids=[self.campus_main],
        )
        self.board_a = ApprovalActor(
            user_id=str(uuid4()),
            roles=["BOARD_MEMBER"],
            has_all_campus_access=True,
        )
        self.board_b = ApprovalActor(
            user_id=str(uuid4()),
            roles=["BOARD_MEMBER"],
            has_all_campus_access=True,
        )

    def test_conditional_threshold_routing_skips_high_tier_stages_when_below_threshold(self) -> None:
        wf = self.svc.create_workflow(
            code="FEE_DISC_V1",
            name_en="Fee Discount Approval",
            name_ar="اعتماد خصم الرسوم",
            entity_type="FEE_DISCOUNT",
            sector_scope="PRIVATE",
        )
        # Step 1: Always required (Finance Manager)
        self.svc.add_workflow_step(
            workflow_id=wf.id,
            step_order=1,
            step_name_en="Finance Review",
            step_name_ar="مراجعة المالية",
            execution_mode="SEQUENTIAL",
            required_approvals=1,
            target_role_code="FINANCE_MANAGER",
            sla_hours=12,
            condition_json={},
        )
        # Step 2: Only required when discount_percent > 20 OR amount > 50000
        self.svc.add_workflow_step(
            workflow_id=wf.id,
            step_order=2,
            step_name_en="Principal Sign-off",
            step_name_ar="اعتماد مدير المدرسة",
            execution_mode="SEQUENTIAL",
            required_approvals=1,
            target_role_code="PRINCIPAL",
            sla_hours=24,
            condition_json={
                "any": [
                    {"field": "discount_percent", "op": ">", "value": 20},
                    {"field": "amount", "op": ">", "value": 50000},
                ]
            },
        )

        # Low discount (10%, 15000) -> only Step 1 applies; single approval completes & executes
        low_payload = {"invoice_id": "INV-101", "discount_percent": 10, "amount": 15000}
        low_inst = self.svc.submit_instance(
            entity_type="FEE_DISCOUNT",
            entity_id="INV-101",
            maker_user_id=self.maker_id,
            campus_id=self.campus_main,
            sector="PRIVATE",
            payload_snapshot=low_payload,
        )
        res_low = self.svc.decide_instance(
            instance_id=low_inst.id,
            actor=self.finance_mgr,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=low_payload,
        )
        self.assertEqual(res_low["instance"].status, "APPROVED")
        self.assertTrue(res_low["executed_now"])
        self.assertIsNotNone(res_low["instance"].executed_at)

        # High discount (25%, 20000) -> Step 1 advances to Step 2 (Principal)
        high_payload = {"invoice_id": "INV-102", "discount_percent": 25, "amount": 20000}
        high_inst = self.svc.submit_instance(
            entity_type="FEE_DISCOUNT",
            entity_id="INV-102",
            maker_user_id=self.maker_id,
            campus_id=self.campus_main,
            sector="PRIVATE",
            payload_snapshot=high_payload,
        )
        res_step1 = self.svc.decide_instance(
            instance_id=high_inst.id,
            actor=self.finance_mgr,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=high_payload,
        )
        self.assertEqual(res_step1["instance"].status, "IN_REVIEW")
        self.assertEqual(res_step1["instance"].current_step_order, 2)
        self.assertFalse(res_step1["executed_now"])

        res_step2 = self.svc.decide_instance(
            instance_id=high_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=high_payload,
        )
        self.assertEqual(res_step2["instance"].status, "APPROVED")
        self.assertTrue(res_step2["executed_now"])

    def test_sequential_then_parallel_quorum_requires_distinct_approvers(self) -> None:
        wf = self.svc.create_workflow(
            code="PAYROLL_QUORUM_V1",
            name_en="Payroll Dual Board Approval",
            name_ar="اعتماد مسير الرواتب",
            entity_type="PAYROLL_RUN",
        )
        self.svc.add_workflow_step(
            workflow_id=wf.id,
            step_order=1,
            step_name_en="Finance Manager Check",
            step_name_ar="تدقيق المدير المالي",
            execution_mode="SEQUENTIAL",
            required_approvals=1,
            target_role_code="FINANCE_MANAGER",
        )
        self.svc.add_workflow_step(
            workflow_id=wf.id,
            step_order=2,
            step_name_en="Board Quorum (2 of N)",
            step_name_ar="نصاب مجلس الإدارة",
            execution_mode="PARALLEL_QUORUM",
            required_approvals=2,
            target_role_code="BOARD_MEMBER",
            condition_json={"total_net_pay": {">": 100000}},
        )

        payroll_payload = {"run_id": "PR-2026-12", "total_net_pay": 250000, "currency": "YER"}
        inst = self.svc.submit_instance(
            entity_type="PAYROLL_RUN",
            entity_id="PR-2026-12",
            maker_user_id=self.maker_id,
            campus_id=self.campus_main,
            payload_snapshot=payroll_payload,
        )

        # Stage 1 (Sequential)
        s1 = self.svc.decide_instance(
            instance_id=inst.id,
            actor=self.finance_mgr,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(s1["instance"].status, "IN_REVIEW")
        self.assertEqual(s1["instance"].current_step_order, 2)

        # Stage 2, first quorum approval (1/2) -> still IN_REVIEW
        q1 = self.svc.decide_instance(
            instance_id=inst.id,
            actor=self.board_a,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(q1["instance"].status, "IN_REVIEW")
        self.assertFalse(q1["executed_now"])

        # Same board member trying to cast a second vote with a new Idempotency-Key -> 409 blocked
        with self.assertRaises(ApprovalEngineError) as dup_ctx:
            self.svc.decide_instance(
                instance_id=inst.id,
                actor=self.board_a,
                decision="APPROVED",
                idempotency_key=str(uuid4()),
            )
        self.assertEqual(dup_ctx.exception.status_code, 409)
        self.assertEqual(dup_ctx.exception.code, "DUPLICATE_REVIEWER_DECISION")

        # Second distinct board member satisfies quorum (2/2) -> APPROVED & executed
        q2 = self.svc.decide_instance(
            instance_id=inst.id,
            actor=self.board_b,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=payroll_payload,
        )
        self.assertEqual(q2["instance"].status, "APPROVED")
        self.assertTrue(q2["executed_now"])
        self.assertEqual(len(self.svc.execution_log), 1)


class TestSecuritySafeguards(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = ApprovalEngineService(tenant_slug="al-nour-international")
        self.campus_id = str(uuid4())
        self.wf = self.svc.create_workflow(
            code="RECEIPT_VOID_V1",
            name_en="Receipt Void Governance",
            name_ar="اعتماد إلغاء سند قبض",
            entity_type="RECEIPT_VOID",
        )
        self.svc.add_workflow_step(
            workflow_id=self.wf.id,
            step_order=1,
            step_name_en="Finance Approval",
            step_name_ar="اعتماد المدير المالي",
            execution_mode="SEQUENTIAL",
            required_approvals=1,
            target_role_code="FINANCE_MANAGER",
        )
        self.maker_user_id = str(uuid4())
        self.checker_user_id = str(uuid4())
        self.delegate_user_id = str(uuid4())

    def test_sod_unconditionally_denies_self_approval_with_403(self) -> None:
        payload = {"receipt_number": "RCP-9001", "amount": 45000}
        inst = self.svc.submit_instance(
            entity_type="RECEIPT_VOID",
            entity_id="RCP-9001",
            maker_user_id=self.maker_user_id,
            campus_id=self.campus_id,
            payload_snapshot=payload,
        )

        # Even if the maker holds FINANCE_MANAGER and SUPER_ADMIN roles, self-approval is ALWAYS 403
        maker_as_super_finance = ApprovalActor(
            user_id=self.maker_user_id,
            roles=["FINANCE_MANAGER", "SUPER_ADMIN"],
            has_all_campus_access=True,
        )
        for decision in ("APPROVED", "REJECTED", "CHANGES_REQUESTED"):
            with self.assertRaises(ApprovalEngineError) as ctx:
                self.svc.decide_instance(
                    instance_id=inst.id,
                    actor=maker_as_super_finance,
                    decision=decision,
                    idempotency_key=str(uuid4()),
                )
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertEqual(ctx.exception.code, "SOD_SELF_APPROVAL_FORBIDDEN")

        # Maker also cannot bypass SoD by delegating to a colleague to approve maker's own request!
        now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        self.svc.create_delegation(
            delegator_user_id=self.maker_user_id,
            delegate_user_id=self.delegate_user_id,
            starts_at=now - timedelta(hours=1),
            ends_at=now + timedelta(hours=24),
            delegator_roles=["FINANCE_MANAGER"],
        )
        delegate_actor = ApprovalActor(
            user_id=self.delegate_user_id,
            roles=["ACCOUNTANT"],
            campus_ids=[self.campus_id],
        )
        with self.assertRaises(ApprovalEngineError) as deleg_sod_ctx:
            self.svc.decide_instance(
                instance_id=inst.id,
                actor=delegate_actor,
                decision="APPROVED",
                idempotency_key=str(uuid4()),
                now=now,
            )
        self.assertEqual(deleg_sod_ctx.exception.status_code, 403)
        self.assertEqual(deleg_sod_ctx.exception.code, "SOD_DELEGATED_SELF_APPROVAL_FORBIDDEN")

    def test_payload_tamper_hash_mismatch_rejected_with_409_conflict(self) -> None:
        original_payload = {"receipt_number": "RCP-9002", "amount": 50000, "reason": "Duplicate entry"}
        inst = self.svc.submit_instance(
            entity_type="RECEIPT_VOID",
            entity_id="RCP-9002",
            maker_user_id=self.maker_user_id,
            campus_id=self.campus_id,
            payload_snapshot=original_payload,
        )

        # Simulate database tampering after submission (amount changed from 50000 to 500000)
        tampered_live_payload = {"receipt_number": "RCP-9002", "amount": 500000, "reason": "Duplicate entry"}
        checker = ApprovalActor(
            user_id=self.checker_user_id,
            roles=["FINANCE_MANAGER"],
            campus_ids=[self.campus_id],
        )
        with self.assertRaises(ApprovalEngineError) as ctx:
            self.svc.decide_instance(
                instance_id=inst.id,
                actor=checker,
                decision="APPROVED",
                idempotency_key=str(uuid4()),
                live_payload=tampered_live_payload,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "PAYLOAD_TAMPERED")
        # Instance must remain unexecuted and not APPROVED
        self.assertEqual(inst.status, "PENDING")
        self.assertIsNone(inst.executed_at)
        self.assertEqual(len(self.svc.execution_log), 0)

    def test_changes_requested_return_to_maker_and_resubmit_resets_chain_and_hash(self) -> None:
        # Add a second step to verify the chain resets back to Step 1 on resubmission
        self.svc.add_workflow_step(
            workflow_id=self.wf.id,
            step_order=2,
            step_name_en="Principal Final Sign-off",
            step_name_ar="الاعتماد النهائي للمدير",
            execution_mode="SEQUENTIAL",
            required_approvals=1,
            target_role_code="PRINCIPAL",
        )
        v1_payload = {"receipt_number": "RCP-9003", "amount": 32000, "reason": "Typo"}
        inst = self.svc.submit_instance(
            entity_type="RECEIPT_VOID",
            entity_id="RCP-9003",
            maker_user_id=self.maker_user_id,
            campus_id=self.campus_id,
            payload_snapshot=v1_payload,
        )
        hash_v1 = inst.payload_sha256

        finance_checker = ApprovalActor(
            user_id=self.checker_user_id,
            roles=["FINANCE_MANAGER"],
            campus_ids=[self.campus_id],
        )
        principal_checker = ApprovalActor(
            user_id=str(uuid4()),
            roles=["PRINCIPAL"],
            campus_ids=[self.campus_id],
        )
        maker_actor = ApprovalActor(
            user_id=self.maker_user_id,
            roles=["CASHIER"],
            campus_ids=[self.campus_id],
        )

        # Step 1 approves -> advances to Step 2
        self.svc.decide_instance(
            instance_id=inst.id,
            actor=finance_checker,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(inst.current_step_order, 2)

        # Step 2 returns to maker (`CHANGES_REQUESTED`)
        ret = self.svc.decide_instance(
            instance_id=inst.id,
            actor=principal_checker,
            decision="CHANGES_REQUESTED",
            idempotency_key=str(uuid4()),
            remarks_en="Attach original bank slip reference.",
            remarks_ar="يرجى إرفاق مرجع الإشعار البنكي.",
        )
        self.assertEqual(ret["instance"].status, "CHANGES_REQUESTED")

        # Non-maker cannot resubmit -> 403
        with self.assertRaises(ApprovalEngineError) as non_maker_ctx:
            self.svc.resubmit_instance(
                instance_id=inst.id,
                actor=finance_checker,
                revised_payload={**v1_payload, "bank_ref": "BNK-77"},
            )
        self.assertEqual(non_maker_ctx.exception.status_code, 403)

        # Maker revises & resubmits -> resets to Step 1, increments resubmission_count, updates SHA-256
        v2_payload = {**v1_payload, "bank_ref": "BNK-77"}
        resub = self.svc.resubmit_instance(
            instance_id=inst.id,
            actor=maker_actor,
            revised_payload=v2_payload,
        )
        self.assertEqual(resub.status, "PENDING")
        self.assertEqual(resub.current_step_order, 1)
        self.assertEqual(resub.resubmission_count, 1)
        self.assertNotEqual(resub.payload_sha256, hash_v1)
        self.assertEqual(resub.payload_sha256, compute_payload_sha256(v2_payload))

        # Both Step 1 and Step 2 can now approve cleanly in Cycle 2
        self.svc.decide_instance(
            instance_id=inst.id,
            actor=finance_checker,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        final_res = self.svc.decide_instance(
            instance_id=inst.id,
            actor=principal_checker,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=v2_payload,
        )
        self.assertEqual(final_res["instance"].status, "APPROVED")
        self.assertTrue(final_res["executed_now"])

    def test_valid_vs_expired_and_revoked_delegations(self) -> None:
        base_now = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
        deleg = self.svc.create_delegation(
            delegator_user_id=self.checker_user_id,
            delegate_user_id=self.delegate_user_id,
            workflow_id=self.wf.id,
            campus_id=self.campus_id,
            starts_at=base_now,
            ends_at=base_now + timedelta(hours=8),
            reason_en="Out of office medical leave",
            reason_ar="إجازة مرضية",
            delegator_roles=["FINANCE_MANAGER"],
        )
        delegate_actor = ApprovalActor(
            user_id=self.delegate_user_id,
            roles=["ACCOUNTANT"],
            campus_ids=[self.campus_id],
        )

        # 1. Expired delegation (after ends_at) MUST be rejected with 403
        inst_expired = self.svc.submit_instance(
            entity_type="RECEIPT_VOID",
            entity_id="RCP-EXP",
            maker_user_id=self.maker_user_id,
            campus_id=self.campus_id,
            payload_snapshot={"receipt_number": "RCP-EXP", "amount": 10000},
            now=base_now + timedelta(hours=9),
        )
        with self.assertRaises(ApprovalEngineError) as exp_ctx:
            self.svc.decide_instance(
                instance_id=inst_expired.id,
                actor=delegate_actor,
                decision="APPROVED",
                idempotency_key=str(uuid4()),
                now=base_now + timedelta(hours=9),
            )
        self.assertEqual(exp_ctx.exception.status_code, 403)
        self.assertEqual(exp_ctx.exception.code, "DELEGATION_EXPIRED_OR_INACTIVE")

        # 2. Valid in-window delegation succeeds and records delegated_from_user_id
        inst_valid = self.svc.submit_instance(
            entity_type="RECEIPT_VOID",
            entity_id="RCP-VAL",
            maker_user_id=self.maker_user_id,
            campus_id=self.campus_id,
            payload_snapshot={"receipt_number": "RCP-VAL", "amount": 10000},
            now=base_now + timedelta(hours=2),
        )
        res_valid = self.svc.decide_instance(
            instance_id=inst_valid.id,
            actor=delegate_actor,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            now=base_now + timedelta(hours=2),
        )
        self.assertEqual(res_valid["instance"].status, "APPROVED")
        self.assertEqual(res_valid["task"].delegated_from_user_id, self.checker_user_id)
        self.assertEqual(res_valid["task"].acted_by_user_id, self.delegate_user_id)

        # 3. Revoked delegation immediately fails with 403 even inside original window
        self.svc.revoke_delegation(deleg.id)
        inst_revoked = self.svc.submit_instance(
            entity_type="RECEIPT_VOID",
            entity_id="RCP-REV",
            maker_user_id=self.maker_user_id,
            campus_id=self.campus_id,
            payload_snapshot={"receipt_number": "RCP-REV", "amount": 10000},
            now=base_now + timedelta(hours=3),
        )
        with self.assertRaises(ApprovalEngineError) as rev_ctx:
            self.svc.decide_instance(
                instance_id=inst_revoked.id,
                actor=delegate_actor,
                decision="APPROVED",
                idempotency_key=str(uuid4()),
                now=base_now + timedelta(hours=3),
            )
        self.assertEqual(rev_ctx.exception.status_code, 403)

    def test_attachment_media_confinement_and_disk_storage(self) -> None:
        slug = "al-nour-international"
        valid_url = f"/media/{slug}/approvals/inst-1001/evidence-abcdef1234567890.pdf"
        self.assertEqual(validate_approval_attachment_url(valid_url, tenant_slug=slug), valid_url)

        # Cross-tenant, traversal, wrong folder, and query-smuggling URLs MUST fail with 400
        for bad_url in (
            "/media/other-school/approvals/inst-1001/doc.pdf",
            f"/media/{slug}/students/1234/photo.png",
            f"/media/{slug}/approvals/../branding/logo.png",
            f"/media/{slug}/approvals/inst-1001/doc.pdf?download=1",
            "https://evil.example.com/media/al-nour-international/approvals/a.pdf",
            f"/media/{slug}/approvals/..\\secret.txt",
        ):
            with self.assertRaises(ApprovalEngineError) as ctx:
                validate_approval_attachment_url(bad_url, tenant_slug=slug)
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertEqual(ctx.exception.code, "ATTACHMENT_PATH_CONFINEMENT_VIOLATION")

        # Disk storage confinement test
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            public_url, stored_path, sha_hex = store_approval_attachment(
                root,
                tenant_slug=slug,
                instance_id="inst-9911-aa",
                raw_bytes=VALID_PDF,
                content_type="application/pdf",
            )
            self.assertTrue(public_url.startswith(f"/media/{slug}/approvals/inst-9911-aa/evidence-"))
            self.assertTrue(public_url.endswith(".pdf"))
            self.assertTrue(stored_path.is_file())
            self.assertEqual(len(sha_hex), 64)

            # Spoofed PDF bytes rejected
            with self.assertRaises(ApprovalEngineError) as sig_ctx:
                store_approval_attachment(
                    root,
                    tenant_slug=slug,
                    instance_id="inst-9911-aa",
                    raw_bytes=b"<script>alert(1)</script>",
                    content_type="application/pdf",
                )
            self.assertEqual(sig_ctx.exception.status_code, 400)

        # Decision endpoint also rejects non-confined attachment URLs
        inst = self.svc.submit_instance(
            entity_type="RECEIPT_VOID",
            entity_id="RCP-MEDIA",
            maker_user_id=self.maker_user_id,
            campus_id=self.campus_id,
            payload_snapshot={"receipt_number": "RCP-MEDIA", "amount": 5000},
        )
        checker = ApprovalActor(
            user_id=self.checker_user_id,
            roles=["FINANCE_MANAGER"],
            campus_ids=[self.campus_id],
        )
        with self.assertRaises(ApprovalEngineError) as att_ctx:
            self.svc.decide_instance(
                instance_id=inst.id,
                actor=checker,
                decision="APPROVED",
                idempotency_key=str(uuid4()),
                attachment_urls=["/media/other-tenant/approvals/x/file.pdf"],
            )
        self.assertEqual(att_ctx.exception.status_code, 400)

    def test_idempotency_key_replay_never_executes_twice(self) -> None:
        # Malformed / missing Idempotency-Key rejected with 400
        for bad_key in ("", "not-a-uuid", "12345678-1234-1234-1234-123456789012"):
            with self.assertRaises(ApprovalEngineError) as key_ctx:
                validate_idempotency_key(bad_key)
            self.assertEqual(key_ctx.exception.status_code, 400)

        payload = {"receipt_number": "RCP-IDEM", "amount": 18000}
        inst = self.svc.submit_instance(
            entity_type="RECEIPT_VOID",
            entity_id="RCP-IDEM",
            maker_user_id=self.maker_user_id,
            campus_id=self.campus_id,
            payload_snapshot=payload,
        )
        checker = ApprovalActor(
            user_id=self.checker_user_id,
            roles=["FINANCE_MANAGER"],
            campus_ids=[self.campus_id],
        )

        side_effect_calls = {"count": 0}

        def _execute_hook(_rec):
            side_effect_calls["count"] += 1
            return {"voided": True, "call_no": side_effect_calls["count"]}

        idem_key = str(uuid4())
        first = self.svc.decide_instance(
            instance_id=inst.id,
            actor=checker,
            decision="APPROVED",
            idempotency_key=idem_key,
            live_payload=payload,
            on_execute=_execute_hook,
        )
        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(first["executed_now"])
        self.assertEqual(side_effect_calls["count"], 1)

        # Replay with identical Idempotency-Key (simulated double-click or retry)
        replay = self.svc.decide_instance(
            instance_id=inst.id,
            actor=checker,
            decision="APPROVED",
            idempotency_key=idem_key,
            live_payload=payload,
            on_execute=_execute_hook,
        )
        self.assertTrue(replay["idempotent_replay"])
        self.assertFalse(replay["executed_now"])
        self.assertEqual(replay["task"].id, first["task"].id)
        self.assertEqual(side_effect_calls["count"], 1)
        self.assertEqual(len(self.svc.execution_log), 1)

    def test_condition_evaluator_rejects_unknown_operators(self) -> None:
        self.assertTrue(evaluate_step_condition({"amount": {">=": 100}}, {"amount": "150.00"}))
        self.assertFalse(evaluate_step_condition({"amount": {">=": 100}}, {"amount": "99.99"}))
        with self.assertRaises(ApprovalEngineError) as ctx:
            evaluate_step_condition({"field": "amount", "op": "eval", "value": 1}, {"amount": 1})
        self.assertEqual(ctx.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
