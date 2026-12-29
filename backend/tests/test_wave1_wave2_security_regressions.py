"""Negative security & regression tests for Wave 1–3 fixes (zero live DB/Redis required)."""
from __future__ import annotations

import io
import os
import socket
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("CONTROL_DATABASE_URL", "postgresql+asyncpg://dummy:dummy@127.0.0.1:1/dummy")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")
os.environ.setdefault("JWT_SECRET_KEY", "wave3-regression-test-jwt-secret-key-0123456789abcdef")
os.environ.setdefault("TENANT_DB_ENCRYPTION_KEY", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")


class TestWave1To3SecurityRegressions(unittest.TestCase):
    def test_sch_crit_001_billing_routes_require_rbac(self) -> None:
        from app.modules.payments.router import saas_billing_checkout_router

        routes = [r for r in saas_billing_checkout_router.routes if getattr(r, "methods", None)]
        self.assertGreaterEqual(len(routes), 4)
        for route in routes:
            dependant = getattr(route, "dependant", None)
            deps = getattr(dependant, "dependencies", []) if dependant else []
            self.assertTrue(len(deps) > 0, f"Route {getattr(route, 'path', '?')} has zero auth dependencies")

    def test_sch_crit_002_self_settlement_blocked(self) -> None:
        import asyncio
        from app.modules.billing.router import pay_tenant_saas_invoice

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(pay_tenant_saas_invoice(invoice_id="00000000-0000-0000-0000-000000000001", payload=None, request=None))  # type: ignore[arg-type]
        self.assertEqual(ctx.exception.status_code, 403)

    def test_sch_crit_006_edge_agent_rejects_alg_none_and_tampered_jwt(self) -> None:
        import base64
        import json
        import edge_agent

        def _b64(obj: dict) -> str:
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

        forged = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64({'tenant_slug': 'demo', 'exp': 9999999999})}."
        with self.assertRaises(Exception):
            edge_agent.verify_offline_lease_token(forged)

        tampered = f"{_b64({'alg': 'HS256', 'typ': 'JWT'})}.{_b64({'tenant_slug': 'demo', 'exp': 9999999999})}.invalidsig"
        with self.assertRaises(Exception):
            edge_agent.verify_offline_lease_token(tampered)

    def test_sch_crit_007_safe_extract_tar_blocks_traversal_and_symlink(self) -> None:
        import backup_and_recovery_manager as brm

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "out"
            dest.mkdir()
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                ti = tarfile.TarInfo(name="../escape.txt")
                data = b"evil"
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            buf.seek(0)
            with tarfile.open(fileobj=buf, mode="r:gz") as tf:
                with self.assertRaises(ValueError):
                    brm._safe_extract_tar(tf, dest)

            buf2 = io.BytesIO()
            with tarfile.open(fileobj=buf2, mode="w:gz") as tf:
                ti = tarfile.TarInfo(name="link")
                ti.type = tarfile.SYMTYPE
                ti.linkname = "/etc/passwd"
                tf.addfile(ti)
            buf2.seek(0)
            with tarfile.open(fileobj=buf2, mode="r:gz") as tf:
                with self.assertRaises(ValueError):
                    brm._safe_extract_tar(tf, dest)

    def test_sch_crit_008_009_offsite_suffixes_and_empty_prune_guard(self) -> None:
        import offsite_s3_r2_sync as s3_sync

        self.assertNotIn(".dump", s3_sync.ALLOWED_BACKUP_SUFFIXES)
        self.assertNotIn(".gz", s3_sync.ALLOWED_BACKUP_SUFFIXES)
        with tempfile.TemporaryDirectory() as td:
            empty_root = Path(td)
            res = s3_sync.verify_encrypted_backup_bundles(empty_root)
            self.assertEqual(res["bundles_verified"], 0)

    def test_sch_high_004_dns_rebinding_ssrf_blocked(self) -> None:
        from app.core.network_security import validate_outbound_http_url

        with patch.object(
            socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))],
        ):
            with self.assertRaises(ValueError):
                validate_outbound_http_url("https://rebind-test.example.com/hook")

    def test_sch_med_017_ai_quota_tracker_resets_across_utc_days(self) -> None:
        from app.modules.ai.providers import (
            AIQuotaExceededError,
            TenantAIPolicyConfig,
            TenantQuotaTracker,
        )

        qt = TenantQuotaTracker()
        pol = TenantAIPolicyConfig(tenant_id="tenant-a", daily_request_quota=1, daily_token_quota=500)
        qt.record_usage("tenant-a", 100, day_override="2026-12-28")
        with self.assertRaises(AIQuotaExceededError):
            qt.check_and_reserve(pol, 10, day_override="2026-12-28")
        qt.check_and_reserve(pol, 10, day_override="2026-12-29")
        self.assertEqual(qt.get_usage("tenant-a", day_override="2026-12-29")["requests"], 0)

    def test_sch_low_004_tts_cache_key_scoped_by_tenant(self) -> None:
        from app.modules.ai.tts_service import build_tts_cache_key

        k1 = build_tts_cache_key("ar-YE-SalehNeural", "hello", tenant_id="tenant-1")
        k2 = build_tts_cache_key("ar-YE-SalehNeural", "hello", tenant_id="tenant-2")
        self.assertNotEqual(k1, k2)
        self.assertIn("tenant-1", k1)
        self.assertIn("tenant-2", k2)


if __name__ == "__main__":
    unittest.main()
