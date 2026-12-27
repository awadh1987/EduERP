"""Phase E3 Unit & Contract Tests:
  - Single-head tenant Alembic migration 0009 (Curricula + Remote Exams + audit triggers)
  - Role-scoped Scientific Curricula Control Panels (Ministry/Auditor, Principal/HoD, Teacher, Parent/Student)
  - Grade-tiered Remote Exam Proctoring across ALL 23 grades / 35 separated entries (PRE0..PG-PHD)
  - Server-authoritative exam timers, IEP extra time, disconnect grace window, deterministic shuffling
  - UUIDv4 Idempotency-Key submission guard & fee/MINISTRY_GRANT eligibility
  - Maker-Checker review separation before invalidation or gradebook sync
  - Official QR Exam Admission Permits (/verify/[token]), EXAM_ROSTER bulk import/export, and signed webhooks
"""
from __future__ import annotations

import ast
import os
import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("DOCUMENT_QR_SIGNING_SECRET", "unit-test-qr-signing-secret-32chars-min")

from app.core.grade_matrix import CANONICAL_23_GRADES, SEPARATED_35_GRADE_MATRIX  # noqa: E402
from app.modules.curricula.router import (  # noqa: E402
    compute_ministry_compliance_heatmap,
    resolve_curriculum_panel_permissions,
    validate_curriculum_grade_code,
    validate_curriculum_unit_signoff,
    validate_study_packet_media_url,
)
from app.modules.documents.router import (  # noqa: E402
    execute_atomic_bulk_import,
    parse_bulk_import_payload,
    verify_document_qr_token,
)
from app.modules.remote_exams.router import (  # noqa: E402
    build_deterministic_question_order,
    build_exam_admission_permit_document,
    build_exam_webhook_envelope,
    evaluate_exam_fee_eligibility,
    evaluate_server_exam_timer,
    resolve_default_proctoring_policy,
    validate_maker_checker_exam_review,
    validate_proctoring_preflight,
    validate_submission_idempotency_key,
)


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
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


class TestPhaseE3MigrationsAndRegistration(unittest.TestCase):
    def test_tenant_single_head_migration_0009_and_audit_triggers(self) -> None:
        heads, revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(heads), 1)
        self.assertEqual(
            revs["0009_curricula_and_remote_exams"],
            "0008_document_lifecycle_and_import_jobs",
        )

        sql = (
            BACKEND_ROOT / "alembic_tenant" / "versions" / "0009_curricula_and_remote_exams.py"
        ).read_text(encoding="utf-8")
        for expected in (
            "CREATE TABLE IF NOT EXISTS curriculum_frameworks",
            "CREATE TABLE IF NOT EXISTS curricula",
            "CREATE TABLE IF NOT EXISTS curriculum_units",
            "CREATE TABLE IF NOT EXISTS learning_outcomes",
            "CREATE TABLE IF NOT EXISTS pacing_guides",
            "CREATE TABLE IF NOT EXISTS remote_exam_policies",
            "CREATE TABLE IF NOT EXISTS remote_exam_sessions",
            "CREATE TABLE IF NOT EXISTS remote_exam_submissions",
            "CREATE TABLE IF NOT EXISTS remote_exam_events",
            "trg_audit_remote_exam_sessions",
            "trg_audit_remote_exam_submissions",
            "trg_audit_remote_exam_events",
            "EXAM_ADMISSION_PERMIT",
            "EXAM_ROSTER",
        ):
            self.assertIn(expected, sql)

    def test_routers_registered_in_main_app(self) -> None:
        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("app.include_router(curricula_router)", main_src)
        self.assertIn("app.include_router(remote_exams_router)", main_src)


class TestScientificCurriculaControlPanels(unittest.TestCase):
    def test_role_scoped_panel_permissions(self) -> None:
        ministry = resolve_curriculum_panel_permissions("MINISTRY_AUDITOR")
        self.assertEqual(ministry["panel"], "MINISTRY_AUDITOR")
        self.assertTrue(ministry["read_only"])
        self.assertTrue(ministry["can_view_compliance_heatmap"])
        self.assertFalse(ministry["can_approve_units"])

        principal = resolve_curriculum_panel_permissions("PRINCIPAL")
        self.assertEqual(principal["panel"], "PRINCIPAL_HOD")
        self.assertTrue(principal["can_approve_units"])
        self.assertFalse(principal["read_only"])

        teacher = resolve_curriculum_panel_permissions("TEACHER")
        self.assertEqual(teacher["panel"], "TEACHER")
        self.assertTrue(teacher["can_edit_pacing"])
        self.assertTrue(teacher["can_tag_outcomes"])
        self.assertFalse(teacher["can_approve_units"])

        parent = resolve_curriculum_panel_permissions("PARENT")
        self.assertEqual(parent["panel"], "PARENT_STUDENT")
        self.assertTrue(parent["read_only"])
        self.assertTrue(parent["can_download_study_packets"])

    def test_maker_checker_unit_signoff_and_media_confinement(self) -> None:
        with self.assertRaises(PermissionError):
            validate_curriculum_unit_signoff(
                current_status="SUBMITTED",
                submitted_by_user_id="user-1",
                approver_user_id="user-1",
                approver_role="PRINCIPAL",
            )
        with self.assertRaises(PermissionError):
            validate_curriculum_unit_signoff(
                current_status="SUBMITTED",
                submitted_by_user_id="user-1",
                approver_user_id="user-2",
                approver_role="TEACHER",
            )
        ok = validate_curriculum_unit_signoff(
            current_status="SUBMITTED",
            submitted_by_user_id="user-1",
            approver_user_id="user-2",
            approver_role="PRINCIPAL",
        )
        self.assertEqual(ok["next_status"], "SIGNED_OFF")

        self.assertEqual(
            validate_study_packet_media_url(
                "/media/future-academy-ye/lms/grade10_math_packet.pdf",
                "future-academy-ye",
            ),
            "/media/future-academy-ye/lms/grade10_math_packet.pdf",
        )
        with self.assertRaises(ValueError):
            validate_study_packet_media_url(
                "/media/other-school/lms/packet.pdf", "future-academy-ye"
            )

    def test_ministry_compliance_heatmap_covers_35_separated_entries(self) -> None:
        self.assertEqual(validate_curriculum_grade_code("PRE0"), "PRE0")
        self.assertEqual(validate_curriculum_grade_code("PG-PHD"), "PG-PHD")
        with self.assertRaises(ValueError):
            validate_curriculum_grade_code("G99")

        heatmap = compute_ministry_compliance_heatmap(
            [
                {
                    "grade_code": "G6",
                    "signed_off_units": 4,
                    "total_units": 4,
                    "ministry_outcomes_covered": 18,
                    "ministry_outcomes_total": 20,
                },
                {
                    "grade_code": "COL-Y2",
                    "signed_off_units": 3,
                    "total_units": 4,
                    "ministry_outcomes_covered": 10,
                    "ministry_outcomes_total": 12,
                },
            ]
        )
        self.assertEqual(heatmap["total_separated_grade_entries"], 35)
        self.assertEqual(len(heatmap["stages"]), 6)
        primary = next(s for s in heatmap["stages"] if s["stage_code"] == "PRIMARY")
        self.assertEqual(primary["coverage_pct"], 90.0)
        self.assertEqual(primary["compliance_band"], "COMPLIANT")


class TestRemoteExamsProctoringAndCrossModuleWiring(unittest.TestCase):
    def test_grade_tiered_proctoring_across_all_23_grades_and_35_entries(self) -> None:
        self.assertEqual(len(SEPARATED_35_GRADE_MATRIX), 35)
        for grade in CANONICAL_23_GRADES:
            pol = resolve_default_proctoring_policy(grade.code, institution_sector="PRIVATE")
            if grade.stage_code in {"PRE_K", "PRIMARY"}:
                self.assertEqual(pol["proctoring_tier"], "LIGHT_GUIDED")
                self.assertFalse(pol["require_seb_token"])
            elif grade.stage_code in {"PREP", "SECONDARY"}:
                self.assertEqual(pol["proctoring_tier"], "BROWSER_LOCK_TELEMETRY")
                self.assertTrue(pol["require_fullscreen"])
                self.assertTrue(pol["track_tab_focus"])
                self.assertFalse(pol["require_seb_token"])
            else:
                self.assertEqual(pol["proctoring_tier"], "STRICT_IDENTITY_SEB")
                self.assertTrue(pol["require_identity_check"])
                self.assertTrue(pol["require_webcam_snapshot"])
                self.assertTrue(pol["require_seb_token"])

        public_pol = resolve_default_proctoring_policy("G10", institution_sector="PUBLIC")
        self.assertTrue(public_pol["public_ministry_exempt"])
        self.assertFalse(public_pol["require_fee_clearance"])
        self.assertEqual(public_pol["retake_fee_amount"], 0.0)

    def test_preflight_enforcement_for_strict_college_tier(self) -> None:
        strict_pol = resolve_default_proctoring_policy("COL-Y3", institution_sector="PRIVATE")
        failed = validate_proctoring_preflight(strict_pol, {"fullscreen_ready": True})
        self.assertFalse(failed["passed"])
        self.assertGreaterEqual(len(failed["failures"]), 3)

        passed = validate_proctoring_preflight(
            strict_pol,
            {
                "fullscreen_ready": True,
                "identity_verified": True,
                "webcam_ready": True,
                "screen_guard_ready": True,
                "seb_config_token": "SEB-KEY-2026-ABCDEF123456",
            },
        )
        self.assertTrue(passed["passed"])

    def test_server_timer_iep_grace_deterministic_shuffle_and_idempotency(self) -> None:
        start = datetime(2026, 12, 26, 8, 0, 0, tzinfo=timezone.utc)
        # 60 min + 30 min IEP = 90 min base, + 180s grace = 93 min hard deadline
        within_iep = evaluate_server_exam_timer(
            started_at=start,
            duration_minutes=60,
            iep_extra_minutes=30,
            disconnect_grace_seconds=180,
            now_utc=start + timedelta(minutes=85),
        )
        self.assertFalse(within_iep["is_expired"])
        self.assertEqual(within_iep["remaining_seconds"], 300)

        in_grace = evaluate_server_exam_timer(
            started_at=start,
            duration_minutes=60,
            iep_extra_minutes=30,
            disconnect_grace_seconds=180,
            now_utc=start + timedelta(minutes=91),
        )
        self.assertTrue(in_grace["within_grace"])
        self.assertFalse(in_grace["is_expired"])

        expired = evaluate_server_exam_timer(
            started_at=start,
            duration_minutes=60,
            iep_extra_minutes=30,
            disconnect_grace_seconds=180,
            now_utc=start + timedelta(minutes=95),
        )
        self.assertTrue(expired["is_expired"])

        qids = ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6"]
        order_a1 = build_deterministic_question_order("seed-1", "stu-1", qids)
        order_a2 = build_deterministic_question_order("seed-1", "stu-1", qids)
        order_b = build_deterministic_question_order("seed-1", "stu-2", qids)
        self.assertEqual(order_a1, order_a2)
        self.assertEqual(sorted(order_a1), sorted(qids))
        self.assertNotEqual(order_a1, order_b)

        valid_uuid = str(uuid.uuid4())
        self.assertEqual(validate_submission_idempotency_key(valid_uuid), valid_uuid)
        with self.assertRaises(ValueError):
            validate_submission_idempotency_key("not-a-uuid")

    def test_fee_eligibility_maker_checker_qr_permit_roster_and_webhooks(self) -> None:
        # Public / ministry grant exempt
        pub = evaluate_exam_fee_eligibility(
            institution_sector="PUBLIC",
            require_fee_clearance=True,
            unpaid_invoice_balance=150000.0,
            has_ministry_grant=False,
        )
        self.assertTrue(pub["eligible"])
        self.assertEqual(pub["fee_clearance_status"], "MINISTRY_GRANT_EXEMPT")

        # Private unpaid blocked
        blocked = evaluate_exam_fee_eligibility(
            institution_sector="PRIVATE",
            require_fee_clearance=True,
            unpaid_invoice_balance=50000.0,
            has_ministry_grant=False,
        )
        self.assertFalse(blocked["eligible"])
        self.assertEqual(blocked["fee_clearance_status"], "BLOCKED")

        # Retake fee gate
        retake = evaluate_exam_fee_eligibility(
            institution_sector="PRIVATE",
            require_fee_clearance=False,
            unpaid_invoice_balance=0.0,
            has_ministry_grant=False,
            attempt_no=2,
            retake_fee_amount=2500.0,
            retake_fee_paid=False,
        )
        self.assertFalse(retake["eligible"])
        self.assertEqual(retake["fee_clearance_status"], "RETAKE_FEE_REQUIRED")

        # Maker-Checker invalidation blocks self-review
        with self.assertRaises(PermissionError):
            validate_maker_checker_exam_review(
                flagged_by_user_id="proctor-1",
                reviewer_user_id="proctor-1",
                decision="INVALIDATED",
            )
        mc_ok = validate_maker_checker_exam_review(
            flagged_by_user_id="proctor-1",
            reviewer_user_id="principal-2",
            decision="INVALIDATED",
        )
        self.assertEqual(mc_ok["next_submission_status"], "INVALIDATED")

        # Official QR Exam Admission Permit via document_records HMAC verification
        permit = build_exam_admission_permit_document(
            tenant_slug="future-academy-ye",
            exam_code="EXM-2026-MATH-G10",
            student_no="STU-2026-101",
            student_name_en="Ahmed Mansour",
            student_name_ar="أحمد منصور",
            grade_code="G10",
            seat_no="B-14",
            proctoring_tier="BROWSER_LOCK_TELEMETRY",
        )
        self.assertEqual(permit["doc_type"], "EXAM_ADMISSION_PERMIT")
        self.assertTrue(
            verify_document_qr_token(
                token=permit["verification_token"],
                tenant_slug="future-academy-ye",
                document_no=permit["document_no"],
                pdf_sha256=permit["pdf_sha256"],
            )
        )

        # EXAM_ROSTER bulk import dry-run + atomic rollback
        csv_bad = (
            "exam_code,student_no,grade_code,iep_extra_minutes,seat_no\n"
            "EXM-2026-MATH-G10,STU-2026-101,G10,30,A-01\n"
            "EXM-2026-MATH-G10,STU-2026-102,G10,999,A-02\n"
        )
        rows = parse_bulk_import_payload("CSV", csv_bad)
        rollback_res = execute_atomic_bulk_import("EXAM_ROSTER", rows, mode="COMMIT")
        self.assertTrue(rollback_res["rolled_back"])
        self.assertEqual(rollback_res["committed_rows"], 0)

        # Signed HMAC-SHA256 exam webhooks
        for ev in ("EXAM_SCHEDULED", "EXAM_WINDOW_OPEN", "EXAM_FLAGGED", "EXAM_RESULT_PUBLISHED"):
            env = build_exam_webhook_envelope(
                event_name=ev,
                tenant_slug="future-academy-ye",
                payload={"exam_code": "EXM-2026-MATH-G10"},
            )
            self.assertTrue(env["signature_header"].startswith("sha256="))


if __name__ == "__main__":
    unittest.main()
