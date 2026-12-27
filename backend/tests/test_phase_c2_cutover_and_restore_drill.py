"""Phase C2 Staging Restore Drill, Release Gate & Post-Cutover Audit Verification Suite."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts import post_cutover_audit as pca
from scripts import verify_restore_drill as vrd


class TestEncryptedRestoreDrill(unittest.TestCase):
    """Verify AES-256 encryption/decryption, SHA-256 sidecar checks, parity & GL balance."""

    def test_validate_staging_db_name_blocks_unsafe_and_prod_targets(self) -> None:
        self.assertEqual(
            vrd.validate_staging_db_name("tenant_restore_drill_stage"),
            "tenant_restore_drill_stage",
        )
        with self.assertRaises(ValueError):
            vrd.validate_staging_db_name("tenant_prod_main")
        with self.assertRaises(ValueError):
            vrd.validate_staging_db_name("bad; DROP TABLE students;--")

    def test_sha256_sidecar_verification_detects_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            enc = Path(tmp) / "tenant_future_academy_ye.dump.enc"
            enc.write_bytes(b"encrypted-ciphertext-sample-v1")
            digest = vrd.compute_file_sha256(enc)
            Path(f"{enc}.sha256").write_text(f"{digest}  {enc.name}\n", encoding="utf-8")

            ok, exp, act, err = vrd.verify_sha256_sidecar(enc)
            self.assertTrue(ok)
            self.assertEqual(exp, act)
            self.assertIsNone(err)

            # Tamper a single byte and confirm checksum mismatch is caught
            enc.write_bytes(b"encrypted-ciphertext-sample-v2")
            ok_bad, _, _, err_bad = vrd.verify_sha256_sidecar(enc)
            self.assertFalse(ok_bad)
            self.assertIn("SHA-256 mismatch", err_bad or "")

    def test_evaluate_restore_drill_report_enforces_parity_and_balanced_gl(self) -> None:
        good = vrd.evaluate_restore_drill_report(
            mode="live-staging",
            tenant_slug="future-academy-ye",
            target_db="tenant_restore_drill_stage",
            archive_path="/var/backups/school-erp/daily/future.dump.enc",
            checksum_verified=True,
            expected_sha256="a" * 64,
            actual_sha256="a" * 64,
            decryption_verified=True,
            restore_executed=True,
            source_counts={"students": 420, "student_invoices": 840, "journal_lines": 2520},
            restored_counts={"students": 420, "student_invoices": 840, "journal_lines": 2520},
            gl_total_debit=Decimal("75538000.00"),
            gl_total_credit=Decimal("75538000.00"),
            s3_mirror_verified=True,
        )
        self.assertTrue(good.ready_for_cutover)
        self.assertTrue(good.parity_passed)
        self.assertTrue(good.trial_balance_balanced)
        self.assertEqual(good.gl_imbalance, "0.00")

        bad = vrd.evaluate_restore_drill_report(
            mode="live-staging",
            tenant_slug="future-academy-ye",
            target_db="tenant_restore_drill_stage",
            archive_path="/var/backups/school-erp/daily/future.dump.enc",
            checksum_verified=True,
            expected_sha256="a" * 64,
            actual_sha256="a" * 64,
            decryption_verified=True,
            restore_executed=True,
            source_counts={"students": 420, "student_invoices": 840, "journal_lines": 2520},
            restored_counts={"students": 419, "student_invoices": 840, "journal_lines": 2518},
            gl_total_debit=Decimal("75538000.00"),
            gl_total_credit=Decimal("75537000.00"),
            s3_mirror_verified=False,
        )
        self.assertFalse(bad.ready_for_cutover)
        self.assertFalse(bad.parity_passed)
        self.assertFalse(bad.trial_balance_balanced)
        self.assertEqual(len(bad.parity_mismatches), 2)

    def test_dry_run_aes256_round_trip_and_cli_exit_zero(self) -> None:
        if not shutil.which("openssl"):
            self.skipTest("openssl binary not installed in environment")
        proc = subprocess.run(
            [
                sys.executable,
                str(BACKEND_ROOT / "scripts/verify_restore_drill.py"),
                "--dry-run",
                "--tenant",
                "future-academy-ye",
                "--json",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["checksum_verified"])
        self.assertTrue(payload["decryption_verified"])
        self.assertTrue(payload["parity_passed"])
        self.assertTrue(payload["trial_balance_balanced"])
        self.assertTrue(payload["s3_mirror_verified"])
        self.assertTrue(payload["ready_for_cutover"])


class TestPostCutoverAuditAndCutoverArtifacts(unittest.TestCase):
    """Verify read-only post-cutover audit, DUPLICATE_IGNORED edge replay, and release gate script."""

    def test_edge_replay_contract_requires_duplicate_ignored(self) -> None:
        ok, status_msg = pca.evaluate_edge_replay_contract(
            {
                "results": [
                    {"client_event_id": "evt-001", "status": "DUPLICATE_IGNORED"},
                ]
            },
            expected_event_id="evt-001",
        )
        self.assertTrue(ok)
        self.assertEqual(status_msg, "VERIFIED_DUPLICATE_IGNORED")

        bad_ok, bad_msg = pca.evaluate_edge_replay_contract(
            {
                "results": [
                    {"client_event_id": "evt-001", "status": "APPLIED"},
                ]
            },
            expected_event_id="evt-001",
        )
        self.assertFalse(bad_ok)
        self.assertIn("Expected DUPLICATE_IGNORED", bad_msg)

    def test_post_cutover_audit_fires_rb02_and_replay_rollback_triggers(self) -> None:
        report = pca.evaluate_tenant_audit_snapshot(
            slug="sanaa-public-01",
            db_name="tenant_sanaa_public_01",
            reachable=True,
            ping_ms=250.5,
            alembic_head="0005_state_machines_and_35_grades",
            gl_total_debit=Decimal("1000.00"),
            gl_total_credit=Decimal("900.00"),
            outbox_counts={"QUEUED": 0, "FAILED": 0, "DEAD_LETTER": 3},
            trigger_states={t: "O" for t in pca.REQUIRED_AUDIT_TRIGGERS if t != "trg_audit_logs_immutable"},
            edge_nodes_raw=[],
            edge_replay_verified=False,
            cross_tenant_routing_ok=False,
        )
        self.assertFalse(report.healthy)
        joined = " | ".join(report.rollback_triggers_fired)
        self.assertIn("RB-01", joined)
        self.assertIn("RB-02", joined)
        self.assertIn("RB-03", joined)
        self.assertIn("RB-04", joined)
        self.assertIn("EDGE_SYNC_REPLAY", joined)

    def test_post_cutover_audit_dry_run_verifies_pilot_cohort(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(BACKEND_ROOT / "scripts/post_cutover_audit.py"),
                "--dry-run",
                "--json",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["overall_status"], "HEALTHY")
        self.assertTrue(summary["read_only"])
        slugs = {t["slug"]: t for t in summary["tenants"]}
        self.assertIn("future-academy-ye", slugs)
        self.assertIn("sanaa-public-01", slugs)
        self.assertEqual(slugs["sanaa-public-01"]["edge_replay_status"], "VERIFIED_DUPLICATE_IGNORED")

    def test_release_gate_script_and_runbook_cover_phase_c2_requirements(self) -> None:
        gate_sh = (REPO_ROOT / "deploy/verify_release_gates.sh").read_text(encoding="utf-8")
        self.assertIn("python3 -m unittest discover -s backend/tests -v", gate_sh)
        self.assertIn("tsx --test src/utils/*.test.ts", gate_sh)
        self.assertIn("alembic -c backend/alembic_control.ini heads", gate_sh)
        self.assertIn("alembic -c backend/alembic_tenant.ini heads", gate_sh)
        self.assertIn("0004", gate_sh)
        self.assertIn("npx next typegen && npx tsc --noEmit && npm run build", gate_sh)
        self.assertIn("deploy/docker-compose.prod.yml", gate_sh)
        self.assertIn("deploy/docker-compose.edge.yml", gate_sh)

        # Validate shell syntax via bash -n
        syntax = subprocess.run(
            ["bash", "-n", str(REPO_ROOT / "deploy/verify_release_gates.sh")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(syntax.returncode, 0, msg=syntax.stderr)

        runbook = (REPO_ROOT / "docs/10_LIVE_RELEASE_CUTOVER_RUNBOOK.md").read_text(encoding="utf-8")
        for token in (
            "future-academy-ye",
            "2026-2027",
            "530.00",
            "sanaa-public-01",
            "verify_restore_drill.py",
            "DUPLICATE_IGNORED",
            "POST /api/v1/sync/push",
            "72-hour",
            "200ms",
            "*.erpdomain.com",
            "erp.schoolname.edu.ye",
        ):
            self.assertIn(token, runbook)


if __name__ == "__main__":
    unittest.main()
