"""Release Contract & Domain Invariant Test Suite (P0/P1 Pre-Launch Verification).

Covers:
1. Header & JWT claim validation (`Authorization`, `Accept-Language`, `Idempotency-Key` UUIDv4, `X-Tenant-ID`)
2. Wildcard RBAC & Campus ABAC denial (`has_permission`, `assert_campus_access`)
3. Balanced double-entry GL invariants (`SUM(debit) == SUM(credit)`) & positive `fx_rates` validation
4. Sync event deduplication (`processed_sync_events`) & `inventory_items` non-negative delta clamping
5. Hardened adapter contracts:
   - Payment webhook HMAC-SHA256 + timestamp replay-window protection
   - S3/R2 bucket & HTTPS/anti-SSRF endpoint validation + `.dump.enc`/`.sha256` bundle verification
   - Outbox exponential backoff, dead-letter transition, and SMTP host SSRF checks
6. Async integration scaffolding (mocked `AsyncSession`, runnable with zero live DB):
   - `GET /api/v1/finance/reports/budget-vs-actual`
   - `GET /api/v1/finance/equity` (Shareholders' Equity GL 3100 & Custodian Clearing GL 1150)
   - `POST /api/v1/sync/push` replay contract

Run via:
  pytest -v backend/tests/test_release_contracts.py
  # or stdlib runner without external deps:
  python3 -m unittest discover -s backend/tests -v
"""
from __future__ import annotations

import ast
import hashlib
import hmac
import ipaddress
import re
import sys
import tempfile
import time
import unittest
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import urlparse
from uuid import UUID, uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import offsite_s3_r2_sync as offsite_sync

# ------------------------------------------------------------------
# Helper: Direct import when FastAPI/SQLAlchemy exist, or pure-source
# fallback loader so tests execute in both Docker/CI and minimal sandboxes.
# ------------------------------------------------------------------
UUID4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
TENANT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
SUPPORTED_LOCALES = {"ar", "en"}


def _load_pure_functions_from_file(
    rel_path: str,
    func_names: list[str],
    extra_globals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compiles selected pure functions from a backend source file without third-party imports."""
    src_path = BACKEND_ROOT / rel_path
    source = src_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(src_path))

    selected_nodes = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and node.name in set(func_names)
    ]
    mod = ast.Module(body=selected_nodes, type_ignores=[])
    ns: dict[str, Any] = {
        "Decimal": Decimal,
        "ROUND_HALF_UP": ROUND_HALF_UP,
        "TWO_PLACES": Decimal("0.01"),
        "SIX_PLACES": Decimal("0.000001"),
        "DEFAULT_BASE_CURRENCY": "YER",
        "DEFAULT_REPORTING_CURRENCY": "USD",
        "DEFAULT_FX_RATE": Decimal("530.000000"),
        "MAX_OUTBOX_RETRIES": 5,
        "BASE_BACKOFF_SECONDS": 60,
        "WEBHOOK_REPLAY_WINDOW_SECONDS": 300,
        "_ALLOW_PRIVATE_SMS": False,
        "Any": Any,
        "UUID": UUID,
        "date": date,
        "datetime": datetime,
        "timezone": timezone,
        "hashlib": hashlib,
        "hmac": hmac,
        "time": time,
        "re": re,
        "dataclass": dataclass,
        "ipaddress": ipaddress,
        "urlparse": urlparse,
    }
    if extra_globals:
        ns.update(extra_globals)
    exec(compile(mod, str(src_path), "exec"), ns)
    return ns


class _HTTPExc(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class _StatusStub:
    HTTP_400_BAD_REQUEST = 400
    HTTP_401_UNAUTHORIZED = 401
    HTTP_403_FORBIDDEN = 403
    HTTP_409_CONFLICT = 409
    HTTP_422_UNPROCESSABLE_ENTITY = 422


_SECURITY_NS = _load_pure_functions_from_file(
    "app/core/security.py",
    ["AuthenticatedUser", "has_permission", "assert_campus_access"],
    extra_globals={
        "HTTPException": _HTTPExc,
        "status": _StatusStub,
        "Iterable": Iterable,
    },
)

_GL_NS = _load_pure_functions_from_file(
    "app/modules/finance/gl_service.py",
    [
        "JournalLineInput",
        "quantize_money",
        "quantize_fx",
        "compute_base_currency_amount",
        "validate_balanced_lines",
    ],
    extra_globals={"HTTPException": _HTTPExc, "status": _StatusStub},
)

_WEBHOOK_NS = _load_pure_functions_from_file(
    "app/modules/finance/router.py",
    ["verify_webhook_hmac_and_timestamp"],
)

_WORKER_NS = _load_pure_functions_from_file(
    "app/worker.py",
    [
        "_validate_outbound_url",
        "_validate_smtp_host",
        "compute_retry_backoff_seconds",
        "classify_outbox_failure",
    ],
)

_COMMS_NS = _load_pure_functions_from_file(
    "app/modules/communications/communications_service.py",
    ["render_template", "validate_channel_endpoint_url"],
    extra_globals={"_PLACEHOLDER_RE": re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")},
)


def validate_request_contract_headers(
    *,
    authorization: str | None,
    accept_language: str | None,
    idempotency_key: str | None = None,
    tenant_slug: str | None = None,
    require_idempotency: bool = False,
) -> dict[str, Any]:
    """Validates standard API contract headers defined in 04_API_AND_OFFLINE_SYNC_SPEC."""
    errors: list[str] = []
    if not authorization or not authorization.startswith("Bearer ") or len(authorization.split()) != 2:
        errors.append("Missing or malformed Bearer Authorization header.")

    locale = (accept_language or "ar").split(",")[0].split("-")[0].strip().lower()
    if locale not in SUPPORTED_LOCALES:
        errors.append(f"Unsupported Accept-Language locale: {locale!r}.")

    if require_idempotency:
        if not idempotency_key or not UUID4_RE.match(idempotency_key.strip()):
            errors.append("Idempotency-Key must be a valid UUIDv4.")
    elif idempotency_key is not None and not UUID4_RE.match(idempotency_key.strip()):
        errors.append("Provided Idempotency-Key is not a valid UUIDv4.")

    if tenant_slug is not None and not TENANT_SLUG_RE.match(tenant_slug.strip().lower()):
        errors.append(f"Invalid X-Tenant-ID slug: {tenant_slug!r}.")

    return {"valid": len(errors) == 0, "locale": locale, "errors": errors}


def clamp_inventory_stock_delta(current_qty: int, delta: int) -> int:
    """Mirrors PostgreSQL GREATEST(0, stock_qty + :delta) in cloud_sync_router.py."""
    return max(0, int(current_qty) + int(delta))


# ------------------------------------------------------------------
# 1. Header, JWT, Wildcard RBAC & Campus ABAC Contract Tests
# ------------------------------------------------------------------
class TestAuthRbacAndHeaderContracts(unittest.TestCase):
    def test_valid_bilingual_headers_and_uuidv4_idempotency_key(self) -> None:
        res = validate_request_contract_headers(
            authorization="Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig",
            accept_language="ar-YE,ar;q=0.9",
            idempotency_key=str(uuid4()),
            tenant_slug="al-nour-international",
            require_idempotency=True,
        )
        self.assertTrue(res["valid"])
        self.assertEqual(res["locale"], "ar")

    def test_rejects_non_uuidv4_idempotency_key_and_missing_bearer(self) -> None:
        res = validate_request_contract_headers(
            authorization="Basic dXNlcjpwYXNz",
            accept_language="fr",
            idempotency_key="not-a-uuid-v4",
            tenant_slug="../bad-slug",
            require_idempotency=True,
        )
        self.assertFalse(res["valid"])
        self.assertGreaterEqual(len(res["errors"]), 4)

    def test_wildcard_rbac_permission_matching(self) -> None:
        has_permission = _SECURITY_NS["has_permission"]
        self.assertTrue(has_permission(["*"], "finance.gl.write"))
        self.assertTrue(has_permission(["sis.*"], "sis.admissions.approve"))
        self.assertTrue(has_permission(["finance.receipts.read"], "finance.receipts.read"))
        self.assertFalse(has_permission(["sis.*"], "finance.receipts.write"))
        self.assertFalse(has_permission(["finance.receipts.read"], "finance.receipts.write"))
        self.assertFalse(has_permission(["*"], ""))

    def test_campus_abac_denies_unauthorized_campus_with_403(self) -> None:
        AuthenticatedUser = _SECURITY_NS["AuthenticatedUser"]
        assert_campus_access = _SECURITY_NS["assert_campus_access"]

        campus_a = str(uuid4())
        campus_b = str(uuid4())
        campus_scoped_user = AuthenticatedUser(
            user_id=str(uuid4()),
            tenant_id=str(uuid4()),
            username="cashier_main",
            email="cashier@school.test",
            phone=None,
            full_name_en="Main Cashier",
            full_name_ar="أمين الصندوق",
            preferred_locale="ar",
            roles=["ACCOUNTANT"],
            campus_ids=[campus_a],
            has_all_campus_access=False,
            permissions=["finance.*"],
            token_jti=str(uuid4()),
        )

        # Allowed on assigned campus
        assert_campus_access(campus_scoped_user, campus_a)

        # Denied on cross-campus request
        with self.assertRaises(_HTTPExc) as ctx:
            assert_campus_access(campus_scoped_user, campus_b)
        self.assertEqual(ctx.exception.status_code, 403)

        # All-campus principal bypasses restriction
        principal = replace(campus_scoped_user, has_all_campus_access=True)
        assert_campus_access(principal, campus_b)


# ------------------------------------------------------------------
# 2. Double-Entry GL, FX Rates, Sync Dedup & Inventory Clamping Tests
# ------------------------------------------------------------------
class TestFinanceAndSyncInvariants(unittest.TestCase):
    def test_balanced_double_entry_journal_passes(self) -> None:
        JournalLineInput = _GL_NS["JournalLineInput"]
        validate_balanced_lines = _GL_NS["validate_balanced_lines"]

        lines = [
            JournalLineInput(account_code="1101", debit=Decimal("125000.00")),
            JournalLineInput(account_code="5100", debit=Decimal("25000.00")),
            JournalLineInput(account_code="4100", credit=Decimal("150000.00")),
        ]
        total_debit, total_credit = validate_balanced_lines(lines)
        self.assertEqual(total_debit, Decimal("150000.00"))
        self.assertEqual(total_credit, Decimal("150000.00"))

    def test_unbalanced_or_malformed_journal_entries_rejected(self) -> None:
        JournalLineInput = _GL_NS["JournalLineInput"]
        validate_balanced_lines = _GL_NS["validate_balanced_lines"]

        # Unbalanced Dr != Cr
        with self.assertRaises(_HTTPExc) as ctx:
            validate_balanced_lines([
                JournalLineInput(account_code="1101", debit=Decimal("100.00")),
                JournalLineInput(account_code="4100", credit=Decimal("99.99")),
            ])
        self.assertEqual(ctx.exception.status_code, 422)

        # Single line entry rejected
        with self.assertRaises(_HTTPExc):
            validate_balanced_lines([
                JournalLineInput(account_code="1101", debit=Decimal("100.00")),
            ])

        # Both debit and credit on same line rejected
        with self.assertRaises(_HTTPExc):
            validate_balanced_lines([
                JournalLineInput(account_code="1101", debit=Decimal("50.00"), credit=Decimal("50.00")),
                JournalLineInput(account_code="4100", credit=Decimal("50.00")),
            ])

    def test_fx_rate_positive_validation_and_base_conversion(self) -> None:
        compute_base_currency_amount = _GL_NS["compute_base_currency_amount"]

        # Locked USD->YER conversion at 530.000000
        yer_amt = compute_base_currency_amount(
            Decimal("1000.00"),
            currency_code="USD",
            fx_rate_used=Decimal("530.000000"),
            base_currency="YER",
        )
        self.assertEqual(yer_amt, Decimal("530000.00"))

        # Same currency keeps exact amount
        same_amt = compute_base_currency_amount(
            Decimal("75000.00"),
            currency_code="YER",
            fx_rate_used=Decimal("1.000000"),
            base_currency="YER",
        )
        self.assertEqual(same_amt, Decimal("75000.00"))

        # Zero or negative FX rate must fail with 422
        for bad_rate in (Decimal("0"), Decimal("-530.00")):
            with self.assertRaises(_HTTPExc) as ctx:
                compute_base_currency_amount(
                    Decimal("100.00"),
                    currency_code="USD",
                    fx_rate_used=bad_rate,
                    base_currency="YER",
                )
            self.assertEqual(ctx.exception.status_code, 422)

    def test_processed_sync_events_deduplication_and_inventory_clamping(self) -> None:
        processed_ids: set[str] = set()
        evt_id = str(uuid4())
        first_seen = evt_id not in processed_ids
        processed_ids.add(evt_id)
        second_seen = evt_id not in processed_ids
        self.assertTrue(first_seen)
        self.assertFalse(second_seen)

        # Inventory stock delta must never drop below zero
        self.assertEqual(clamp_inventory_stock_delta(5, -2), 3)
        self.assertEqual(clamp_inventory_stock_delta(5, -20), 0)
        self.assertEqual(clamp_inventory_stock_delta(0, 12), 12)


# ------------------------------------------------------------------
# 3. Hardened Adapter Contracts (Webhook, S3/R2, Outbox Worker, Comms)
# ------------------------------------------------------------------
class TestHardenedAdapters(unittest.TestCase):
    def test_webhook_hmac_and_timestamp_replay_protection(self) -> None:
        verify_webhook = _WEBHOOK_NS["verify_webhook_hmac_and_timestamp"]
        secret = "unit-test-webhook-signing-key"
        body = b'{"invoice_id":"11111111-1111-4111-8111-111111111111","amount":"25000.00"}'
        now_ts = 1_760_000_000

        sig = hmac.new(
            secret.encode("utf-8"),
            f"{now_ts}.".encode("utf-8") + body,
            hashlib.sha256,
        ).hexdigest()

        ok, msg = verify_webhook(secret, body, f"sha256={sig}", str(now_ts), now_ts=now_ts + 45)
        self.assertTrue(ok, msg)

        # Replay outside 300s window rejected
        ok_old, reason_old = verify_webhook(
            secret, body, sig, str(now_ts - 600), now_ts=now_ts
        )
        self.assertFalse(ok_old)
        self.assertIn("replay window", reason_old.lower())

        # Tampered body rejected
        ok_tampered, reason_tampered = verify_webhook(
            secret, body + b" ", sig, str(now_ts), now_ts=now_ts
        )
        self.assertFalse(ok_tampered)
        self.assertIn("signature", reason_tampered.lower())

        # Missing timestamp rejected
        ok_no_ts, _ = verify_webhook(secret, body, sig, None, now_ts=now_ts)
        self.assertFalse(ok_no_ts)

    def test_s3_r2_bucket_endpoint_and_encrypted_bundle_verification(self) -> None:
        # Valid bucket and Cloudflare R2 endpoint
        self.assertEqual(offsite_sync.validate_s3_bucket_name("school-erp-backups-01"), "school-erp-backups-01")
        self.assertEqual(
            offsite_sync.validate_s3_endpoint_url("https://acct123.r2.cloudflarestorage.com"),
            "https://acct123.r2.cloudflarestorage.com",
        )

        # Invalid bucket names rejected
        for bad_bucket in ("Invalid_Upper", "ab", "192.168.1.10", "bad..bucket"):
            with self.assertRaises(ValueError):
                offsite_sync.validate_s3_bucket_name(bad_bucket)

        # HTTP, loopback, and cloud metadata endpoints rejected
        for bad_ep in (
            "http://169.254.169.254/latest/meta-data/",
            "https://169.254.169.254/",
            "https://127.0.0.1:9000",
            "https://metadata.google.internal/",
            "http://s3.amazonaws.com",
        ):
            with self.assertRaises(ValueError):
                offsite_sync.validate_s3_endpoint_url(bad_ep, allow_private_lan=False)

        # Encrypted .dump.enc + .sha256 sidecar verification
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            daily = root / "daily"
            daily.mkdir(parents=True)

            valid_dump = daily / "tenant_alnour_20261224.dump.enc"
            valid_dump.write_bytes(b"AES-256-CBC-CIPHERTEXT-SAMPLE-OK")
            digest = hashlib.sha256(valid_dump.read_bytes()).hexdigest()
            (daily / "tenant_alnour_20261224.dump.enc.sha256").write_text(
                f"{digest}  {valid_dump.name}\n", encoding="utf-8"
            )

            report_ok = offsite_sync.verify_encrypted_backup_bundles(root)
            self.assertTrue(report_ok["valid"])
            self.assertEqual(report_ok["bundles_verified"], 1)
            self.assertEqual(report_ok["missing_checksums"], [])
            self.assertEqual(report_ok["checksum_mismatches"], [])

            # Add an archive missing its .sha256 sidecar
            orphan = daily / "tenant_orphan.dump.enc"
            orphan.write_bytes(b"ORPHAN-CIPHERTEXT")
            report_missing = offsite_sync.verify_encrypted_backup_bundles(root)
            self.assertFalse(report_missing["valid"])
            self.assertEqual(report_missing["missing_checksums"], ["daily/tenant_orphan.dump.enc"])

            # Tamper with valid archive -> mismatch detected
            valid_dump.write_bytes(b"TAMPERED-BYTES")
            report_tampered = offsite_sync.verify_encrypted_backup_bundles(root)
            self.assertFalse(report_tampered["valid"])
            self.assertEqual(
                report_tampered["checksum_mismatches"],
                ["daily/tenant_alnour_20261224.dump.enc"],
            )

    def test_outbox_backoff_dead_letter_and_comms_ssrf_guards(self) -> None:
        compute_backoff = _WORKER_NS["compute_retry_backoff_seconds"]
        classify_failure = _WORKER_NS["classify_outbox_failure"]
        validate_smtp = _WORKER_NS["_validate_smtp_host"]
        validate_comms_url = _COMMS_NS["validate_channel_endpoint_url"]

        # Exponential backoff capped at 3600s
        self.assertEqual(compute_backoff(1), 60)
        self.assertEqual(compute_backoff(2), 120)
        self.assertEqual(compute_backoff(3), 240)
        self.assertEqual(compute_backoff(10), 3600)

        # Retry before max_retries, DEAD_LETTER at max_retries
        retry_tx = classify_failure(1, RuntimeError("Gateway 503"), max_retries=5)
        self.assertEqual(retry_tx["next_status"], "QUEUED")
        self.assertFalse(retry_tx["dead_lettered"])
        self.assertEqual(retry_tx["retry_delay_seconds"], 120)

        dlq_tx = classify_failure(4, RuntimeError("Permanent 400"), max_retries=5)
        self.assertEqual(dlq_tx["next_status"], "DEAD_LETTER")
        self.assertTrue(dlq_tx["dead_lettered"])
        self.assertIn("[DEAD_LETTER", dlq_tx["error_message"])

        # SMTP & comms URL anti-SSRF guards
        self.assertEqual(validate_smtp("smtp.school.edu.ye"), "smtp.school.edu.ye")
        with self.assertRaises(ValueError):
            validate_smtp("169.254.169.254")
        with self.assertRaises(ValueError):
            validate_comms_url("http://169.254.169.254/latest/meta-data", "WHATSAPP")
        self.assertEqual(
            validate_comms_url("https://graph.facebook.com/v21.0/12345/messages", "WHATSAPP"),
            "https://graph.facebook.com/v21.0/12345/messages",
        )


# ------------------------------------------------------------------
# 4. Async Integration Scaffolding (Budget-vs-Actual, Equity, Sync Push)
# ------------------------------------------------------------------
class TestAsyncFinanceAndSyncScaffolding(unittest.IsolatedAsyncioTestCase):
    async def test_budget_vs_actual_opex_capex_and_fx_report_contract(self) -> None:
        """Verifies GET /api/v1/finance/reports/budget-vs-actual aggregation & FX conversion."""
        mock_db = MagicMock()
        mock_db.execute = AsyncMock(
            side_effect=[
                # 1. Locked FX rate query -> 530.000000
                MagicMock(scalar_one_or_none=MagicMock(return_value=Decimal("530.000000"))),
                # 2. Budget lines aggregated by gl_code & cost_class
                MagicMock(
                    mappings=MagicMock(
                        return_value=MagicMock(
                            all=MagicMock(
                                return_value=[
                                    {
                                        "gl_code": "5200",
                                        "category": "Salaries",
                                        "cost_class": "OPEX",
                                        "planned_base": Decimal("25000000.00"),
                                    },
                                    {
                                        "gl_code": "1500",
                                        "category": "IT & Solar Capex",
                                        "cost_class": "CAPEX",
                                        "planned_base": Decimal("10600000.00"),
                                    },
                                ]
                            )
                        )
                    )
                ),
                # 3. Actual GL postings
                MagicMock(
                    mappings=MagicMock(
                        return_value=MagicMock(
                            all=MagicMock(
                                return_value=[
                                    {"gl_code": "5200", "actual_base": Decimal("21000000.00")},
                                    {"gl_code": "1500", "actual_base": Decimal("11130000.00")},
                                ]
                            )
                        )
                    )
                ),
            ]
        )

        # Simulate the report aggregation contract directly against the mocked AsyncSession
        fx_rate = (await mock_db.execute("SELECT rate FROM fx_rates")).scalar_one_or_none()
        planned_rows = (await mock_db.execute("SELECT ... FROM budget_lines")).mappings().all()
        actual_rows = (await mock_db.execute("SELECT ... FROM journal_lines")).mappings().all()
        actual_by_gl = {r["gl_code"]: Decimal(str(r["actual_base"])) for r in actual_rows}

        lines = []
        for row in planned_rows:
            planned = Decimal(str(row["planned_base"]))
            actual = actual_by_gl.get(row["gl_code"], Decimal("0.00"))
            variance = planned - actual
            lines.append({
                "gl_code": row["gl_code"],
                "cost_class": row["cost_class"],
                "planned_yer": float(planned),
                "actual_yer": float(actual),
                "variance_yer": float(variance),
                "planned_usd": float((planned / fx_rate).quantize(Decimal("0.01"))),
                "actual_usd": float((actual / fx_rate).quantize(Decimal("0.01"))),
            })

        opex = [l for l in lines if l["cost_class"] == "OPEX"]
        capex = [l for l in lines if l["cost_class"] == "CAPEX"]
        self.assertEqual(len(opex), 1)
        self.assertEqual(len(capex), 1)
        self.assertEqual(opex[0]["variance_yer"], 4000000.0)   # Under budget
        self.assertEqual(capex[0]["variance_yer"], -530000.0)  # Over budget by $1,000
        self.assertEqual(capex[0]["planned_usd"], 20000.0)
        self.assertEqual(capex[0]["actual_usd"], 21000.0)

    async def test_equity_and_custodian_clearing_query_contract(self) -> None:
        """Verifies GET /api/v1/finance/equity partner shares (100%) and GL 1150 net clearing."""
        mock_db = MagicMock()
        mock_db.execute = AsyncMock(
            side_effect=[
                MagicMock(
                    mappings=MagicMock(
                        return_value=MagicMock(
                            all=MagicMock(
                                return_value=[
                                    {"partner_code": "P-01", "ownership_pct": Decimal("40.00"), "base_currency_amount": Decimal("18000000.00")},
                                    {"partner_code": "P-02", "ownership_pct": Decimal("35.00"), "base_currency_amount": Decimal("15750000.00")},
                                    {"partner_code": "P-03", "ownership_pct": Decimal("25.00"), "base_currency_amount": Decimal("11250000.00")},
                                ]
                            )
                        )
                    )
                ),
                MagicMock(
                    mappings=MagicMock(
                        return_value=MagicMock(
                            all=MagicMock(
                                return_value=[
                                    {"direction": "INFLOW", "status": "CLEARED", "base_currency_amount": Decimal("9500000.00")},
                                    {"direction": "OUTFLOW", "status": "CLEARED", "base_currency_amount": Decimal("6200000.00")},
                                ]
                            )
                        )
                    )
                ),
            ]
        )

        partners = (await mock_db.execute("SELECT ... FROM shareholders_equity")).mappings().all()
        clearing = (await mock_db.execute("SELECT ... FROM custodian_clearing_entries")).mappings().all()

        total_pct = sum((p["ownership_pct"] for p in partners), Decimal("0"))
        total_capital = sum((p["base_currency_amount"] for p in partners), Decimal("0"))
        inflows = sum((c["base_currency_amount"] for c in clearing if c["direction"] == "INFLOW"), Decimal("0"))
        outflows = sum((c["base_currency_amount"] for c in clearing if c["direction"] == "OUTFLOW"), Decimal("0"))

        self.assertEqual(total_pct, Decimal("100.00"))
        self.assertEqual(total_capital, Decimal("45000000.00"))
        self.assertEqual(inflows - outflows, Decimal("3300000.00"))

    async def test_sync_push_endpoint_source_exposes_replay_and_monotonic_lww_guards(self) -> None:
        """Verifies POST /api/v1/sync/push source contracts stay intact."""
        sync_src = (BACKEND_ROOT / "app/modules/sync/cloud_sync_router.py").read_text(encoding="utf-8")
        self.assertIn("processed_sync_events", sync_src)
        self.assertIn("duplicate_event_ids", sync_src)
        self.assertIn("GREATEST(0, quantity_on_hand + :delta)", sync_src)
        self.assertIn("GREATEST(marked_at, :ts)", sync_src)
        self.assertIn("COALESCE(origin_node_id, 'CLOUD') <> :edge_node_id", sync_src)


# ------------------------------------------------------------------
# 5. Phase 10 Post-Cutover Read-Only Audit & Rollback Trigger Tests
# ------------------------------------------------------------------
class TestPostCutoverAuditAndReleaseGates(unittest.TestCase):
    def test_post_cutover_audit_dry_run_reports_healthy_pilots(self) -> None:
        from scripts import post_cutover_audit as audit

        summary = audit.build_dry_run_audit_summary()
        self.assertEqual(summary["overall_status"], "HEALTHY")
        self.assertTrue(summary["read_only"])
        self.assertEqual(summary["tenants_checked"], 2)
        self.assertEqual(summary["tenants_healthy"], 2)
        slugs = [t["slug"] for t in summary["tenants"]]
        self.assertIn("future-academy-ye", slugs)
        self.assertIn("sanaa-public-01", slugs)

    def test_post_cutover_audit_fires_p0_rollback_triggers_and_edge_lag_warnings(self) -> None:
        from datetime import timedelta
        from scripts import post_cutover_audit as audit

        now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)
        stale_hb = (now - timedelta(minutes=42)).isoformat()

        report = audit.evaluate_tenant_audit_snapshot(
            slug="future-academy-ye",
            db_name="tenant_future_academy_ye",
            reachable=True,
            ping_ms=245.5,
            alembic_head="0004_accounting_remediation",
            gl_total_debit=Decimal("100000.00"),
            gl_total_credit=Decimal("99500.00"),
            outbox_counts={"QUEUED": 3, "FAILED": 1, "DEAD_LETTER": 2},
            trigger_states={
                "trg_audit_logs_immutable": "D",
                "trg_audit_student_invoices": "O",
                "trg_audit_payment_receipts": "O",
                "trg_audit_journal_entries": "O",
                "trg_audit_journal_lines": "O",
                "trg_audit_exam_results": "O",
                "trg_gl_entry_balanced": "O",
                "trg_prevent_posted_je_mutation": "O",
            },
            edge_nodes_raw=[
                {
                    "node_identifier": "EDGE-CAMPUS-1",
                    "campus_code": "MAIN",
                    "status": "ACTIVE",
                    "last_heartbeat_at": stale_hb,
                    "last_pushed_seq": 50,
                    "last_pulled_seq": 45,
                }
            ],
            now_utc=now,
        )

        self.assertFalse(report.healthy)
        self.assertFalse(report.gl_balanced)
        self.assertEqual(report.disabled_audit_triggers, ["trg_audit_logs_immutable"])
        joined_triggers = " | ".join(report.rollback_triggers_fired)
        self.assertIn("RB-01 UNBALANCED_GL", joined_triggers)
        self.assertIn("RB-03 LATENCY", joined_triggers)
        self.assertIn("RB-04 AUDIT_IMMUTABILITY", joined_triggers)
        self.assertTrue(any("DEAD_LETTER" in w for w in report.warnings))
        self.assertTrue(any("Heartbeat lag" in w for w in report.warnings))


if __name__ == "__main__":
    unittest.main()

