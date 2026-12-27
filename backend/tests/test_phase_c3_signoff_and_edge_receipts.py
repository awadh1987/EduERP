"""Phase C3 Live Staging Execution, Edge Receipt Prefix & Sign-Off Evidence Verification."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts import post_cutover_audit as pca


class TestPhaseC3EdgeReceiptsAndCutoverPackage(unittest.TestCase):
    """Validate EDGE1-RCP- receipt enforcement, Phase C3 orchestrator, and sign-off package."""

    def test_validate_edge_receipt_prefix_accepts_edge_pattern_and_rejects_malformed(self) -> None:
        ok, invalid = pca.validate_edge_receipt_prefix(
            ["EDGE1-RCP-2026-0001", "EDGE2-RCP-2026-0099"]
        )
        self.assertTrue(ok)
        self.assertEqual(invalid, [])

        bad_ok, bad_list = pca.validate_edge_receipt_prefix(
            ["EDGE1-RCP-2026-0001", "RCP-2026-0002", "EDGE-BAD"]
        )
        self.assertFalse(bad_ok)
        self.assertEqual(bad_list, ["RCP-2026-0002", "EDGE-BAD"])

    def test_post_cutover_audit_flags_invalid_edge_receipt_prefix(self) -> None:
        report = pca.evaluate_tenant_audit_snapshot(
            slug="sanaa-public-01",
            db_name="tenant_sanaa_public_01",
            reachable=True,
            ping_ms=22.0,
            alembic_head="0005_state_machines_and_35_grades",
            gl_total_debit=Decimal("18400000.00"),
            gl_total_credit=Decimal("18400000.00"),
            outbox_counts={"QUEUED": 0, "FAILED": 0, "DEAD_LETTER": 0},
            trigger_states={t: "O" for t in pca.REQUIRED_AUDIT_TRIGGERS},
            edge_nodes_raw=[],
            edge_receipt_prefix_ok=False,
            edge_receipts_sample_count=3,
        )
        self.assertFalse(report.healthy)
        self.assertTrue(
            any("EDGE_RECEIPT_PREFIX" in t for t in report.rollback_triggers_fired)
        )

    def test_dry_run_post_cutover_audit_reports_edge1_rcp_prefix_verified(self) -> None:
        summary = pca.build_dry_run_audit_summary()
        by_slug = {t["slug"]: t for t in summary["tenants"]}
        sanaa = by_slug["sanaa-public-01"]
        self.assertTrue(sanaa["edge_receipt_prefix_ok"])
        self.assertGreaterEqual(sanaa["edge_receipts_sample_count"], 2)
        self.assertEqual(sanaa["edge_replay_status"], "VERIFIED_DUPLICATE_IGNORED")

    def test_phase_c3_orchestrator_syntax_and_live_guardrails(self) -> None:
        script = REPO_ROOT / "deploy/execute_phase_c3_cutover.sh"
        self.assertTrue(script.is_file())
        syntax = subprocess.run(
            ["bash", "-n", str(script)],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(syntax.returncode, 0, msg=syntax.stderr)

        text = script.read_text(encoding="utf-8")
        self.assertIn("validate_production_secrets", text)
        self.assertIn("verify_release_gates.sh", text)
        self.assertIn("verify_restore_drill.py", text)
        self.assertIn("post_cutover_audit.py", text)
        self.assertIn("BACKUP_ENCRYPTION_PASSPHRASE", text)

    def test_phase_c3_signoff_document_covers_all_gates_and_honest_waivers(self) -> None:
        doc = (REPO_ROOT / "docs/11_PHASE_C3_PILOT_CUTOVER_SIGN_OFF.md").read_text(
            encoding="utf-8"
        )
        for required_token in (
            "future-academy-ye",
            "2026-2027",
            "530.000000 YER/USD",
            "sanaa-public-01",
            "EDGE1-RCP-",
            "DUPLICATE_IGNORED",
            "processed_sync_events",
            "trg_audit_logs_immutable",
            "RB-01",
            "RB-02",
            "RB-03",
            "RB-04",
            "200ms",
            "72-hour",
            "WAIVER-01",
            "WAIVER-02",
            "WAIVER-03",
            "WAIVER-04",
            "WAIVER-05",
            "WAIVER-06",
            "execute_phase_c3_cutover.sh",
        ):
            self.assertIn(required_token, doc)


if __name__ == "__main__":
    unittest.main()
