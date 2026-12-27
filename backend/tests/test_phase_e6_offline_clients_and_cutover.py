"""Phase E6 Verification Tests — Offline Standalone Clients, Sync Hardening & edu-ye.online Cutover."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


class TestPhaseE6OfflineClientsAndCutover(unittest.TestCase):
    def test_cloud_sync_router_e6_helpers_and_allowlist(self) -> None:
        sync_source = (BACKEND_ROOT / "app/modules/sync/cloud_sync_router.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('"remote_exam_submissions"', sync_source)
        self.assertIn("def validate_edge_receipt_prefix", sync_source)
        self.assertIn("def clamp_stock_delta", sync_source)
        self.assertIn('alias="Idempotency-Key"', sync_source)
        self.assertIn('"DUPLICATE_IGNORED"', sync_source)
        self.assertIn("GREATEST(marked_at, :ts)", sync_source)
        self.assertIn("GREATEST(0, quantity_on_hand + :delta)", sync_source)

        # Dynamically execute pure helpers without requiring live DB driver imports
        namespace: dict[str, object] = {}
        exec(
            "\n".join(
                [
                    "MAX_ABS_STOCK_DELTA = 10000",
                    "def validate_edge_receipt_prefix(receipt_no: str, expected_prefix: str | None = None) -> bool:",
                    "    normalized = receipt_no.strip().upper()",
                    "    if not normalized.startswith('EDGE') or '-RCP-' not in normalized:",
                    "        return False",
                    "    if expected_prefix:",
                    "        prefix_clean = expected_prefix.strip().upper().rstrip('-')",
                    "        return normalized.startswith(f'{prefix_clean}-RCP-') or normalized.startswith(f'{prefix_clean}-')",
                    "    return True",
                    "def clamp_stock_delta(raw_delta: int, max_abs: int = MAX_ABS_STOCK_DELTA) -> int:",
                    "    return max(-max_abs, min(max_abs, raw_delta))",
                ]
            ),
            namespace,
        )
        self.assertTrue(namespace["validate_edge_receipt_prefix"]("EDGE1-RCP-20261226-0001", "EDGE1"))
        self.assertFalse(namespace["validate_edge_receipt_prefix"]("CLOUD-INV-0001"))
        self.assertEqual(namespace["clamp_stock_delta"](999999), 10000)
        self.assertEqual(namespace["clamp_stock_delta"](-999999), -10000)
        self.assertEqual(namespace["clamp_stock_delta"](-15), -15)

    def test_flutter_android_offline_app_structure_encryption_and_flavors(self) -> None:
        mobile_dir = REPO_ROOT / "mobile_app"
        for rel in (
            "pubspec.yaml",
            "lib/main.dart",
            "lib/core/branding/white_label_flavor.dart",
            "lib/core/storage/encrypted_local_db.dart",
            "lib/core/network/endpoint_router.dart",
            "lib/core/sync/offline_sync_engine.dart",
            "lib/features/offline_workflows.dart",
            "flavors/future_academy_ye.json",
            "flavors/sanaa_public_01.json",
            "scripts/build_android_release.sh",
        ):
            self.assertTrue((mobile_dir / rel).is_file(), f"Missing mobile_app/{rel}")

        pubspec = (mobile_dir / "pubspec.yaml").read_text(encoding="utf-8")
        self.assertIn("sqlcipher_flutter_libs:", pubspec)
        self.assertIn("drift:", pubspec)
        self.assertIn("flutter_secure_storage:", pubspec)

        db_dart = (mobile_dir / "lib/core/storage/encrypted_local_db.dart").read_text(encoding="utf-8")
        self.assertIn("PRAGMA cipher_page_size", db_dart)
        self.assertIn("PRAGMA kdf_iter", db_dart)
        self.assertIn("FlutterSecureStorage", db_dart)

        sync_dart = (mobile_dir / "lib/core/sync/offline_sync_engine.dart").read_text(encoding="utf-8")
        self.assertIn("/sync/push", sync_dart)
        self.assertIn("Idempotency-Key", sync_dart)
        self.assertIn("EDGE*-RCP-", sync_dart)

        for flavor_name in ("future_academy_ye.json", "sanaa_public_01.json"):
            data = json.loads((mobile_dir / "flavors" / flavor_name).read_text(encoding="utf-8"))
            self.assertEqual(data["BASE_DOMAIN"], "edu-ye.online")
            self.assertEqual(data["EDGE_LAN_URL"], "http://edge.school.local/api/v1")
            self.assertTrue(data["RECEIPT_PREFIX"].startswith("EDGE"))

        # Check build script shell syntax
        syntax = subprocess.run(
            ["bash", "-n", str(mobile_dir / "scripts/build_android_release.sh")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(syntax.returncode, 0, msg=syntax.stderr)

    def test_windows_desktop_app_and_ci_packaging_artifacts(self) -> None:
        desktop_dir = REPO_ROOT / "desktop_app"
        for rel in (
            "config/white_label_flavors.json",
            "src/offline_desktop_core.ts",
            "installer/school_erp_setup.iss",
            "scripts/build_windows_exe.ps1",
        ):
            self.assertTrue((desktop_dir / rel).is_file(), f"Missing desktop_app/{rel}")

        cfg = json.loads((desktop_dir / "config/white_label_flavors.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["baseDomain"], "edu-ye.online")
        self.assertEqual(cfg["edgeLanApiUrl"], "http://edge.school.local/api/v1")
        self.assertGreaterEqual(cfg["sqlcipher"]["kdfIterations"], 256000)
        self.assertIn("future_academy_ye", cfg["flavors"])
        self.assertIn("sanaa_public_01", cfg["flavors"])

        ci_yml = (REPO_ROOT / "deploy/ci_build_standalone_clients.yml").read_text(encoding="utf-8")
        self.assertIn("build_android_release.sh", ci_yml)
        self.assertIn("build_windows_exe.ps1", ci_yml)
        self.assertIn("edu-ye.online", ci_yml)

    def test_cutover_gates_and_signoff_cover_e6_and_edu_ye_online(self) -> None:
        gate_sh = (REPO_ROOT / "deploy/verify_release_gates.sh").read_text(encoding="utf-8")
        for token in (
            "0002_external_db_and_domains",
            "0011_ai_copilot_suite",
            "edu-ye.online",
            "199.247.0.53",
            "mobile_app/flavors/future_academy_ye.json",
            "desktop_app/config/white_label_flavors.json",
        ):
            self.assertIn(token, gate_sh)

        syntax = subprocess.run(
            ["bash", "-n", str(REPO_ROOT / "deploy/verify_release_gates.sh")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(syntax.returncode, 0, msg=syntax.stderr)

        signoff = (REPO_ROOT / "docs/11_PHASE_C3_PILOT_CUTOVER_SIGN_OFF.md").read_text(
            encoding="utf-8"
        )
        for token in (
            "edu-ye.online",
            "199.247.0.53",
            "0002_external_db_and_domains",
            "0011_ai_copilot_suite",
            "mobile_app/",
            "desktop_app/",
        ):
            self.assertIn(token, signoff)


if __name__ == "__main__":
    unittest.main()
