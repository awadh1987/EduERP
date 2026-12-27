"""Phase E8.2 Tests — Cross-Module Approval Wiring, Tenant Seeds & Celery SLA Escalation Automation.

Covers:
  1. Default multi-stage seed workflows for PRIVATE (`future-academy-ye`) & PUBLIC (`sanaa-public-01`) tenants.
  2. End-to-end Finance approval execution (`FEE_DISCOUNT`, `RECEIPT_VOID`, `BANK_RECEIPT_VERIFY`,
     `MANUAL_JOURNAL`, `PAYROLL_RUN`) preserving double-entry GL balance (`SUM(debit) == SUM(credit)`).
  3. End-to-end Academics, Curricula, Remote Exams, HR, Admissions, Documents & AI Copilot
     (`AI_MUTATION_PROPOSAL`) approval execution with SoD, `payload_sha256`, and `Idempotency-Key` safety.
  4. Celery Beat SLA monitoring & auto-escalation (`due_at` approaching vs. breached -> `escalation_role_code`,
     immutable audit record, bilingual AR/EN `notification_outbox`, and signed HMAC-SHA256 `webhook_deliveries`).
  5. Single-head Alembic tenant chain integrity (`0014_enterprise_approval_engine`).
"""
from __future__ import annotations

import ast
import hashlib
import hmac
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.modules.approvals.seed_workflows import (  # noqa: E402
    get_default_workflow_blueprints,
    seed_default_workflows_in_memory,
)
from app.modules.approvals.service import (  # noqa: E402
    APPROVAL_ENTITY_TYPES,
    ApprovalActor,
    ApprovalEngineError,
    ApprovalEngineService,
)
from app.modules.approvals.sla_and_notifications import (  # noqa: E402
    APPROVAL_NOTIFICATION_EVENTS,
    build_bilingual_approval_notification,
    build_signed_approval_webhook_delivery,
    evaluate_approval_sla_state,
    run_approval_sla_sweep_in_memory,
    sign_approval_webhook_payload,
)
from app.modules.approvals.wiring import (  # noqa: E402
    CrossModuleDomainState,
    UnifiedApprovalDispatcher,
    validate_balanced_gl_lines,
)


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


class TestTenantSeedsAndWiringContracts(unittest.TestCase):
    def test_private_and_public_default_workflow_blueprints_and_seed_tenant_contract(self) -> None:
        priv = get_default_workflow_blueprints("PRIVATE")
        pub = get_default_workflow_blueprints("PUBLIC")

        # Private tenant (future-academy-ye) covers all 12 ERP entity types
        priv_entities = {wf["entity_type"] for wf in priv}
        self.assertEqual(priv_entities, set(APPROVAL_ENTITY_TYPES))

        # High-value PRIVATE payroll follows Accountant -> Finance Manager -> Principal
        priv_payroll = next(wf for wf in priv if wf["entity_type"] == "PAYROLL_RUN")
        self.assertEqual(
            [s["target_role_code"] for s in priv_payroll["steps"]],
            ["ACCOUNTANT", "FINANCE_MANAGER", "PRINCIPAL"],
        )

        # Public tenant (sanaa-public-01) includes MINISTRY_AUDITOR stages & escalations
        pub_roles = {
            st["target_role_code"]
            for wf in pub
            for st in wf["steps"]
        }
        pub_escalations = {
            st.get("escalation_role_code")
            for wf in pub
            for st in wf["steps"]
        }
        self.assertIn("MINISTRY_AUDITOR", pub_roles)
        self.assertIn("MINISTRY_AUDITOR", pub_escalations)

        # seed_tenant.py invokes seed_default_approval_workflows_db & defines FINANCE_MANAGER
        seed_src = (BACKEND_ROOT / "seed_tenant.py").read_text(encoding="utf-8")
        self.assertIn('"FINANCE_MANAGER"', seed_src)
        self.assertIn("seed_default_approval_workflows_db", seed_src)

        # Single-head Alembic tenant chain preserves 0014_enterprise_approval_engine cleanly
        heads, revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(heads), 1, f"Expected single tenant Alembic head, found: {heads}")
        self.assertEqual(revs["0014_enterprise_approval_engine"], "0013_student_teacher_dossiers")

    def test_worker_finance_and_ai_router_integration_contracts(self) -> None:
        worker_src = (BACKEND_ROOT / "app" / "worker.py").read_text(encoding="utf-8")
        for token in (
            "monitor-approval-slas-every-10m",
            "app.worker.monitor_and_escalate_approval_slas",
            "_monitor_tenant_approval_slas_async",
            "FOR UPDATE OF i SKIP LOCKED",
            "APPROVAL_SLA_BREACH",
            "APPROVAL_REQUIRED",
            "INSERT INTO audit_logs",
            "enqueue_approval_event_db",
        ):
            self.assertIn(token, worker_src)

        finance_src = (BACKEND_ROOT / "app" / "modules" / "finance" / "router.py").read_text(encoding="utf-8")
        self.assertIn("FROM approval_instances", finance_src)
        self.assertIn("RECEIPT_VOID", finance_src)

        ai_src = (BACKEND_ROOT / "app" / "modules" / "ai" / "router.py").read_text(encoding="utf-8")
        self.assertIn("AI_MUTATION_PROPOSAL", ai_src)
        self.assertIn("approval_instance_id", ai_src)


class TestEndToEndCrossModuleApprovalExecution(unittest.TestCase):
    def setUp(self) -> None:
        self.campus_main = str(uuid4())
        self.service = ApprovalEngineService(tenant_slug="future-academy-ye")
        seed_default_workflows_in_memory(
            self.service,
            institution_sector="PRIVATE",
            campus_id=self.campus_main,
        )
        self.state = CrossModuleDomainState()
        self.dispatcher = UnifiedApprovalDispatcher(self.service, self.state)

        self.maker_cashier = str(uuid4())
        self.maker_teacher = str(uuid4())
        self.accountant = ApprovalActor(
            user_id=str(uuid4()),
            roles=["ACCOUNTANT"],
            campus_ids=[self.campus_main],
        )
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
        self.hr_mgr = ApprovalActor(
            user_id=str(uuid4()),
            roles=["HR_MANAGER"],
            campus_ids=[self.campus_main],
        )
        self.registrar = ApprovalActor(
            user_id=str(uuid4()),
            roles=["REGISTRAR"],
            campus_ids=[self.campus_main],
        )

    def test_finance_workflows_preserve_double_entry_gl_balance_on_final_execution(self) -> None:
        # 1. Unbalanced manual journal is rejected immediately with 422 before workflow submission
        with self.assertRaises(ApprovalEngineError) as unbal_ctx:
            self.dispatcher.submit_module_action(
                entity_type="MANUAL_JOURNAL",
                entity_id="JE-BAD-01",
                maker_user_id=self.maker_cashier,
                campus_id=self.campus_main,
                sector="PRIVATE",
                payload={
                    "total_amount": 10000,
                    "lines": [
                        {"account_code": "1101", "debit": "10000.00", "credit": "0.00"},
                        {"account_code": "4100", "debit": "0.00", "credit": "9500.00"},
                    ],
                },
            )
        self.assertEqual(unbal_ctx.exception.status_code, 422)
        self.assertEqual(unbal_ctx.exception.code, "GL_UNBALANCED_ENTRY")

        # 2. High fee discount (30% > 25%) traverses all 3 stages: Accountant -> Finance Manager -> Principal
        self.assertTrue(self.dispatcher.requires_fee_discount_approval(30))
        disc_payload = {"invoice_id": "INV-801", "discount_percent": 30, "discount_amount": "45000.00"}
        disc_inst = self.dispatcher.submit_module_action(
            entity_type="FEE_DISCOUNT",
            entity_id="INV-801",
            maker_user_id=self.maker_cashier,
            campus_id=self.campus_main,
            sector="PRIVATE",
            payload=disc_payload,
        )
        r1 = self.dispatcher.decide_and_execute(
            instance_id=disc_inst.id,
            actor=self.accountant,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertFalse(r1["executed_now"])
        self.assertEqual(len(self.state.posted_journals), 0)  # Must NOT post before final stage

        r2 = self.dispatcher.decide_and_execute(
            instance_id=disc_inst.id,
            actor=self.finance_mgr,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertFalse(r2["executed_now"])
        self.assertEqual(len(self.state.posted_journals), 0)

        r3 = self.dispatcher.decide_and_execute(
            instance_id=disc_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=disc_payload,
        )
        self.assertTrue(r3["executed_now"])
        self.assertEqual(self.state.invoices["INV-801"]["discount_applied"], "45000.00")

        # 3. Receipt void + Bank receipt verification + Balanced Manual Journal + 3-stage Payroll Run
        void_payload = {"amount": "25000.00", "asset_account_code": "1101"}
        void_inst = self.dispatcher.submit_module_action(
            entity_type="RECEIPT_VOID",
            entity_id="INV-802",
            maker_user_id=self.maker_cashier,
            campus_id=self.campus_main,
            sector="PRIVATE",
            payload=void_payload,
        )
        self.dispatcher.decide_and_execute(
            instance_id=void_inst.id,
            actor=self.finance_mgr,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=void_payload,
        )
        self.assertEqual(self.state.invoices["INV-802"]["status"], "VOIDED")

        bank_payload = {"amount": "75000.00", "bank_ref": "KRM-2026-88"}
        bank_inst = self.dispatcher.submit_module_action(
            entity_type="BANK_RECEIPT_VERIFY",
            entity_id="BNK-803",
            maker_user_id=self.maker_cashier,
            campus_id=self.campus_main,
            sector="PRIVATE",
            payload=bank_payload,
        )
        self.dispatcher.decide_and_execute(
            instance_id=bank_inst.id,
            actor=self.accountant,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=bank_payload,
        )
        self.assertEqual(self.state.bank_receipts["BNK-803"]["status"], "VERIFIED")

        je_payload = {
            "total_amount": 40000,
            "lines": [
                {"account_code": "5300", "debit": "40000.00", "credit": "0.00"},
                {"account_code": "1101", "debit": "0.00", "credit": "40000.00"},
            ],
        }
        je_inst = self.dispatcher.submit_module_action(
            entity_type="MANUAL_JOURNAL",
            entity_id="JE-804",
            maker_user_id=self.maker_cashier,
            campus_id=self.campus_main,
            sector="PRIVATE",
            payload=je_payload,
        )
        self.dispatcher.decide_and_execute(
            instance_id=je_inst.id,
            actor=self.finance_mgr,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            live_payload=je_payload,
        )

        payroll_payload = {"gross_pay": "500000.00", "tax_withheld": "35000.00", "total_net_pay": "465000.00"}
        pr_inst = self.dispatcher.submit_module_action(
            entity_type="PAYROLL_RUN",
            entity_id="PR-2026-12",
            maker_user_id=self.maker_cashier,
            campus_id=self.campus_main,
            sector="PRIVATE",
            payload=payroll_payload,
        )
        for approver in (self.accountant, self.finance_mgr, self.principal):
            self.dispatcher.decide_and_execute(
                instance_id=pr_inst.id,
                actor=approver,
                decision="APPROVED",
                idempotency_key=str(uuid4()),
                live_payload=payroll_payload,
            )
        self.assertEqual(self.state.payroll_runs["PR-2026-12"]["status"], "APPROVED")

        # Verify ALL 5 posted journals and overall Trial Balance are strictly balanced (Dr == Cr)
        self.assertEqual(len(self.state.posted_journals), 5)
        for je in self.state.posted_journals:
            dr, cr = validate_balanced_gl_lines(je["lines"])
            self.assertEqual(dr, cr)
        total_dr, total_cr = self.state.total_gl_debits_and_credits()
        self.assertEqual(total_dr, total_cr)
        self.assertEqual(total_dr, Decimal("685000.00"))

    def test_academics_hr_admissions_documents_and_ai_copilot_approval_wiring(self) -> None:
        # 1. Academics: GRADE_PUBLISH & REMOTE_EXAM_ADJUDICATION
        gp_inst = self.dispatcher.submit_module_action(
            entity_type="GRADE_PUBLISH",
            entity_id="TERM1-G10",
            maker_user_id=self.maker_teacher,
            campus_id=self.campus_main,
            payload={"term_code": "TERM-1", "grade_code": "G10", "students": 42},
        )
        self.dispatcher.decide_and_execute(
            instance_id=gp_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(self.state.grade_batches["TERM1-G10"]["status"], "PUBLISHED")

        re_inst = self.dispatcher.submit_module_action(
            entity_type="REMOTE_EXAM_ADJUDICATION",
            entity_id="ATTEMPT-551",
            maker_user_id=self.maker_teacher,
            campus_id=self.campus_main,
            payload={"attempt_id": "ATTEMPT-551", "ruling": "PENALIZED", "deduction_pct": 15},
        )
        self.dispatcher.decide_and_execute(
            instance_id=re_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(self.state.proctoring_incidents["ATTEMPT-551"]["adjudication_status"], "PENALIZED")

        # 2. HR Multi-level STAFF_LEAVE (> 3 days requires HR_MANAGER -> PRINCIPAL)
        leave_inst = self.dispatcher.submit_module_action(
            entity_type="STAFF_LEAVE",
            entity_id="LV-901",
            maker_user_id=self.maker_teacher,
            campus_id=self.campus_main,
            payload={"days": 5, "leave_balance_before": 21, "leave_type": "ANNUAL"},
        )
        l1 = self.dispatcher.decide_and_execute(
            instance_id=leave_inst.id,
            actor=self.hr_mgr,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertFalse(l1["executed_now"])
        l2 = self.dispatcher.decide_and_execute(
            instance_id=leave_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertTrue(l2["executed_now"])
        self.assertEqual(self.state.staff_leaves["LV-901"]["leave_balance_after"], 16)

        # 3. Admissions Override & Official Document Signing (Registrar -> Principal)
        adm_inst = self.dispatcher.submit_module_action(
            entity_type="ADMISSION_OVERRIDE",
            entity_id="APP-2026-44",
            maker_user_id=self.maker_cashier,
            campus_id=self.campus_main,
            payload={"reason": "Sibling priority capacity exception", "grade": "G4"},
        )
        self.dispatcher.decide_and_execute(
            instance_id=adm_inst.id,
            actor=self.registrar,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.dispatcher.decide_and_execute(
            instance_id=adm_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(self.state.admissions["APP-2026-44"]["status"], "ACCEPTED")

        doc_inst = self.dispatcher.submit_module_action(
            entity_type="DOCUMENT_SIGN",
            entity_id="DOC-CERT-77",
            maker_user_id=self.maker_cashier,
            campus_id=self.campus_main,
            payload={"document_type": "OFFICIAL_TRANSCRIPT", "student_code": "ADM-2026-0041"},
        )
        self.dispatcher.decide_and_execute(
            instance_id=doc_inst.id,
            actor=self.registrar,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.dispatcher.decide_and_execute(
            instance_id=doc_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(self.state.document_records["DOC-CERT-77"]["status"], "ISSUED")
        self.assertEqual(len(self.state.document_records["DOC-CERT-77"]["signature_sha256"]), 64)

        # 4. AI Copilot Proposal (`AI_MUTATION_PROPOSAL`) stays blocked until human checker approves
        ai_inst = self.dispatcher.submit_module_action(
            entity_type="AI_MUTATION_PROPOSAL",
            entity_id="AI-PROP-12",
            maker_user_id=self.maker_teacher,
            campus_id=self.campus_main,
            payload={"provider": "GEMINI", "action": "PROPOSE_BANK_SLIP_RECONCILIATION", "amount": "55000.00"},
        )
        self.assertEqual(self.state.ai_proposed_actions["AI-PROP-12"]["status"], "PENDING_APPROVAL")

        idem_ai = str(uuid4())
        ai_res = self.dispatcher.decide_and_execute(
            instance_id=ai_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=idem_ai,
        )
        self.assertTrue(ai_res["executed_now"])
        self.assertEqual(self.state.ai_proposed_actions["AI-PROP-12"]["status"], "EXECUTED")

        # Replaying same Idempotency-Key returns safe replay without re-executing
        ai_replay = self.dispatcher.decide_and_execute(
            instance_id=ai_inst.id,
            actor=self.principal,
            decision="APPROVED",
            idempotency_key=idem_ai,
        )
        self.assertTrue(ai_replay["idempotent_replay"])
        self.assertFalse(ai_replay["executed_now"])

    def test_public_sector_curriculum_sign_off_routes_through_ministry_auditor(self) -> None:
        pub_campus = str(uuid4())
        pub_svc = ApprovalEngineService(tenant_slug="sanaa-public-01")
        seed_default_workflows_in_memory(pub_svc, institution_sector="PUBLIC", campus_id=pub_campus)
        pub_state = CrossModuleDomainState()
        pub_disp = UnifiedApprovalDispatcher(pub_svc, pub_state)

        inst = pub_disp.submit_module_action(
            entity_type="CURRICULUM_SIGN_OFF",
            entity_id="CURR-SCI-G9",
            maker_user_id=str(uuid4()),
            campus_id=pub_campus,
            sector="PUBLIC",
            payload={"subject": "Science", "grade": "G9", "framework": "NATIONAL"},
        )
        pub_principal = ApprovalActor(user_id=str(uuid4()), roles=["PRINCIPAL"], campus_ids=[pub_campus])
        ministry = ApprovalActor(user_id=str(uuid4()), roles=["MINISTRY_AUDITOR"], has_all_campus_access=True)

        step1 = pub_disp.decide_and_execute(
            instance_id=inst.id,
            actor=pub_principal,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(step1["instance"].status, "IN_REVIEW")
        self.assertEqual(step1["instance"].current_step_order, 2)

        step2 = pub_disp.decide_and_execute(
            instance_id=inst.id,
            actor=ministry,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
        )
        self.assertTrue(step2["executed_now"])
        self.assertEqual(pub_state.curricula_units["CURR-SCI-G9"]["approval_status"], "APPROVED")


class TestCelerySlaEscalationAndBilingualEvents(unittest.TestCase):
    def test_sla_breach_auto_escalates_and_emits_bilingual_outbox_and_signed_hmac_webhooks(self) -> None:
        campus_id = str(uuid4())
        svc = ApprovalEngineService(tenant_slug="sanaa-public-01")
        seed_default_workflows_in_memory(svc, institution_sector="PUBLIC", campus_id=campus_id)

        t0 = datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)
        maker_id = str(uuid4())

        # Instance A: PUBLIC curriculum sign-off (SLA 24h, target PRINCIPAL, escalation MINISTRY_AUDITOR)
        breached_inst = svc.submit_instance(
            entity_type="CURRICULUM_SIGN_OFF",
            entity_id="CURR-MATH-G8",
            maker_user_id=maker_id,
            campus_id=campus_id,
            sector="PUBLIC",
            payload_snapshot={"subject": "Math", "grade": "G8"},
            now=t0,
        )
        # Instance B: PUBLIC staff leave submitted later so it is APPROACHING_DUE (2h left)
        approaching_inst = svc.submit_instance(
            entity_type="STAFF_LEAVE",
            entity_id="LV-PUB-12",
            maker_user_id=maker_id,
            campus_id=campus_id,
            sector="PUBLIC",
            payload_snapshot={"days": 2},
            now=t0 + timedelta(hours=23),
        )

        # Sweep at t0 + 25h: Instance A is breached by 1h; Instance B has 22h left (HEALTHY) -> set check time to t0 + 45h?
        # Instead set approaching_inst.due_at to t0 + 27h so at t0 + 25h it has 2h remaining (APPROACHING_DUE <= 4h)
        approaching_inst.due_at = t0 + timedelta(hours=27)
        check_now = t0 + timedelta(hours=25)

        self.assertEqual(evaluate_approval_sla_state(breached_inst.due_at, now=check_now), "BREACHED")
        self.assertEqual(evaluate_approval_sla_state(approaching_inst.due_at, now=check_now), "APPROACHING_DUE")

        webhook_secret = "whsec_live_phase_e8_2_signing_key"
        sweep = run_approval_sla_sweep_in_memory(
            svc,
            now=check_now,
            warning_window_hours=4,
            recipient_resolver={
                "MINISTRY_AUDITOR": "auditor@moe.gov.ye",
                "PRINCIPAL": "principal@sanaa-public-01.edu.ye",
            },
            webhook_subscriptions=[
                {
                    "id": str(uuid4()),
                    "is_active": True,
                    "subscribed_events": ["APPROVAL_SLA_BREACH", "APPROVAL_DECIDED"],
                    "secret": webhook_secret,
                }
            ],
            fallback_escalation_role="MINISTRY_AUDITOR",
        )

        # 1. Breached instance auto-escalated to MINISTRY_AUDITOR with immutable audit entry
        self.assertEqual(sweep["escalated_count"], 1)
        self.assertEqual(sweep["approaching_count"], 1)
        self.assertEqual(sweep["escalated"][0]["instance_id"], breached_inst.id)
        self.assertEqual(sweep["escalated"][0]["escalated_to_role"], "MINISTRY_AUDITOR")
        self.assertEqual(len(sweep["audit_entries"]), 1)
        self.assertEqual(sweep["audit_entries"][0]["action"], "ESCALATE")
        self.assertEqual(sweep["audit_entries"][0]["new_values"]["escalated_to_role"], "MINISTRY_AUDITOR")

        # 2. Bilingual Arabic + English outbox rows emitted for both BREACH and APPROACHING_DUE
        breach_outbox = [r for r in sweep["outbox_rows"] if r["event_type"] == "APPROVAL_SLA_BREACH"]
        req_outbox = [r for r in sweep["outbox_rows"] if r["event_type"] == "APPROVAL_REQUIRED"]
        self.assertEqual({r["locale"] for r in breach_outbox}, {"ar", "en"})
        self.assertEqual({r["locale"] for r in req_outbox}, {"ar", "en"})
        self.assertTrue(any("تصعيد" in r["subject"] for r in breach_outbox if r["locale"] == "ar"))
        self.assertTrue(any("SLA Breach" in r["subject"] for r in breach_outbox if r["locale"] == "en"))

        # 3. Signed HMAC-SHA256 webhook delivery matches constant-time verification
        self.assertEqual(len(sweep["webhook_deliveries"]), 1)
        wh = sweep["webhook_deliveries"][0]
        self.assertEqual(wh["event_type"], "APPROVAL_SLA_BREACH")
        self.assertTrue(wh["signature_header"].startswith("sha256="))
        expected_sig = sign_approval_webhook_payload(webhook_secret, wh["timestamp_header"], wh["raw_body"])
        self.assertTrue(hmac.compare_digest(expected_sig, wh["signature_header"]))

        # Verify independent HMAC-SHA256 calculation over `<timestamp>.<raw_body>`
        manual_digest = hmac.new(
            webhook_secret.encode("utf-8"),
            f"{wh['timestamp_header']}.{wh['raw_body']}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(wh["signature_header"], f"sha256={manual_digest}")

        # 4. Escalated MINISTRY_AUDITOR can immediately approve the breached instance!
        ministry_actor = ApprovalActor(
            user_id=str(uuid4()),
            roles=["MINISTRY_AUDITOR"],
            has_all_campus_access=True,
        )
        res = svc.decide_instance(
            instance_id=breached_inst.id,
            actor=ministry_actor,
            decision="APPROVED",
            idempotency_key=str(uuid4()),
            now=check_now + timedelta(minutes=15),
        )
        self.assertEqual(res["task"].decision, "APPROVED")

    def test_all_four_bilingual_approval_events_and_signed_webhooks_render_cleanly(self) -> None:
        for ev in APPROVAL_NOTIFICATION_EVENTS:
            rendered = build_bilingual_approval_notification(
                event_type=ev,
                entity_type="PAYROLL_RUN",
                entity_id="PR-2026-12",
                instance_id=str(uuid4()),
                step_order=1,
                target_role="FINANCE_MANAGER",
                escalated_to_role="PRINCIPAL",
                decision="APPROVED",
                due_at_iso="2026-12-27T12:00:00+00:00",
                remarks_en="Verified payroll ledger.",
                remarks_ar="تمت مراجعة كشف الرواتب.",
            )
            self.assertTrue(rendered["ar"]["subject"] and rendered["ar"]["body"])
            self.assertTrue(rendered["en"]["subject"] and rendered["en"]["body"])

            wh = build_signed_approval_webhook_delivery(
                subscription_id=str(uuid4()),
                event_type=ev,
                payload={"event_type": ev, "entity_id": "PR-2026-12"},
                signing_secret="test-secret-key",
                now_ts=1766700000,
            )
            self.assertTrue(wh["signature_header"].startswith("sha256="))


if __name__ == "__main__":
    unittest.main()
