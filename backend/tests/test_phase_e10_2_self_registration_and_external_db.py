"""Phase E10.2 Unit & Contract Tests — Public Tenant Self-Registration, External PostgreSQL & Custom Domains.

Covers:
  1. Single-head Alembic migrations & wiring contracts:
       - alembic_control: 0005_saas_billing_and_gates -> 0006_tenant_self_registration
       - alembic_tenant:  0015_tenant_landing_motion
       - Tables: tenant_registrations, notification_outbox, tenants custom domain columns
       - FastAPI router registration, billing_gate exemption, Celery worker task wiring,
         zero `oxengl` brand leakage.
  2. Slug validation & reserved subdomain blocking (`www`, `api`, `meet`, `admin`, `mail`, `static`, `cdn`, etc.).
  3. Anti-abuse rate limiting (HTTP 429 + Retry-After) & UUIDv4 `Idempotency-Key` replay safety.
  4. Email OTP generation, `notification_outbox` enqueueing, expiry/attempt-budget enforcement,
     and verification triggering async Celery provisioning (`provision_self_registered_tenant`).
  5. Async provisioning job & real-time status polling (`GET /api/v1/public/onboarding/status/{token}`):
       - Managed & External PostgreSQL flows, Alembic tenant head `0015_tenant_landing_motion`,
         initial campus/admin/RBAC/workflows seeding, `TRIALING` vs `ACTIVE` E10.1 subscription init,
         DNS instructions generation, and live `{slug}.edu-ye.online` URL return.
  6. External PostgreSQL security & readiness probe:
       - SSRF blocking (loopback, RFC1918 private, link-local, cloud-metadata, CGNAT,
         IPv4-mapped IPv6, `.internal`/`.local`, and DNS-resolved private/metadata IPs).
       - Strict TLS enforcement (`require` or `verify-full` only) & PEM CA cert validation.
       - PostgreSQL 16+ version & `CREATE TABLE` / `CREATE TRIGGER` permission checks.
       - PgBouncer transaction-mode compatibility (`statement_cache_size=0`).
       - `DB_ENCRYPTION_KEY` Fernet encryption, credential rotation, and rollback to `MANAGED_CLUSTER`.
  7. E10.1 plan gating for `allow_external_db`, `allow_custom_domain`, and `sector_scope` (HTTP 402).
  8. Custom Domain validation, platform-domain rejection (`edu-ye.online`, `*.edu-ye.online`),
     cross-tenant deduplication (HTTP 409), `_sec-verify.<domain>` TXT + CNAME ownership verification,
     `custom_domain_status` lifecycle (`PENDING_DNS` | `DNS_VERIFIED` | `TLS_ACTIVE` | `FAILED`),
     and immediate Redis `tenant:meta:*` cache invalidation on activation and removal.
"""
from __future__ import annotations

import ast
import asyncio
import json
import os
import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException, Response

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Configure deterministic test encryption key using DB_ENCRYPTION_KEY
os.environ.setdefault("DB_ENCRYPTION_KEY", "test-e10-2-db-encryption-key-32bytes-minimum!!")

from app.core.billing_gate import (  # noqa: E402
    SubscriptionEntitlements,
    is_billing_gate_exempt_path,
)
from app.core.security import AuthenticatedUser  # noqa: E402
from app.core.tenancy import (  # noqa: E402
    TenantContext,
    decrypt_secret,
    encrypt_secret,
    invalidate_tenant_cache,
    settings as tenancy_settings,
)
from app.modules.onboarding.router import (  # noqa: E402
    ExternalPostgresConfigRequest,
    PublicOnboardingRegisterRequest,
    PublicOnboardingVerifyRequest,
    RotateTenantExternalDbCredentialsRequest,
    TenantCustomDomainUpsertRequest,
    check_slug_availability,
    configure_tenant_external_db,
    delete_tenant_custom_domain,
    list_public_saas_plans,
    poll_public_registration_status,
    register_public_school_tenant,
    register_rate_limiter,
    rollback_tenant_external_db_to_managed,
    rotate_tenant_external_db_credentials,
    set_tenant_custom_domain,
    verify_public_school_registration,
    verify_rate_limiter,
    verify_tenant_custom_domain,
)
from app.modules.onboarding.service import (  # noqa: E402
    CANONICAL_INSTITUTION_TYPES,
    LATEST_TENANT_SCHEMA_VERSION,
    OnboardingRateLimiter,
    RESERVED_SLUGS,
    build_bilingual_onboarding_otp_notification,
    build_custom_domain_dns_instructions,
    build_initial_subscription_spec,
    build_tenant_live_url,
    decrypt_external_db_config_bundle,
    encrypt_external_db_config_bundle,
    evaluate_custom_domain_verification,
    evaluate_external_postgres_readiness_result,
    evaluate_slug_availability,
    generate_domain_verification_token,
    generate_registration_secrets,
    get_institution_types_catalog,
    parse_postgres_major_version,
    probe_external_postgres_readiness,
    provision_self_registered_tenant_async,
    validate_and_normalize_slug,
    validate_custom_domain_strict,
    validate_external_postgres_config,
    validate_external_postgres_host_ssrf,
    validate_onboarding_plan_gates,
    verify_otp_submission,
)

def _build_valid_test_ca_pem() -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test External PG CA")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


SAMPLE_PEM_CA = _build_valid_test_ca_pem()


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


def _plan_dict(
    code: str,
    *,
    allow_external_db: bool,
    allow_custom_domain: bool,
    sector_scope: str = "BOTH",
    trial_days: int = 14,
    base_price: str = "249.00",
    billing_cycle: str = "MONTHLY",
) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "code": code,
        "name_en": f"{code.title()} Plan",
        "name_ar": f"باقة {code}",
        "billing_cycle": billing_cycle,
        "currency_code": "USD",
        "base_price": Decimal(base_price),
        "price_per_student": Decimal("0.5000"),
        "price_per_teacher": Decimal("2.0000"),
        "included_students": 1000,
        "included_teachers": 100,
        "allow_overage_billing": True,
        "storage_quota_mb": 25600,
        "ai_token_quota": 2_000_000,
        "trial_days": trial_days,
        "included_modules_json": {"sis": True, "academics": True, "finance": True, "lms": True},
        "allow_external_db": allow_external_db,
        "allow_custom_domain": allow_custom_domain,
        "hide_platform_branding": allow_custom_domain,
        "sector_scope": sector_scope,
        "is_active": True,
    }


def _fake_request(ip: str = "203.0.113.10") -> SimpleNamespace:
    return SimpleNamespace(
        headers={"X-Forwarded-For": ip},
        client=SimpleNamespace(host=ip),
    )


def _fake_tenant_ctx(slug: str = "alhikma-academy", custom_domain: str | None = None) -> TenantContext:
    return TenantContext(
        tenant_id="11111111-1111-4111-8111-111111111111",
        slug=slug,
        custom_domain=custom_domain,
        institution_type="K12",
        institution_sector="PRIVATE",
        status="ACTIVE",
        db_uri="postgresql+asyncpg://usr:pwd@pgbouncer:6432/tenant_alhikma_academy",
        db_ssl_mode="prefer",
        default_locale="ar",
        currency_code="USD",
        enabled_modules={"sis": True, "finance": True},
        branding_config={},
        hide_platform_branding=False,
    )


def _fake_admin_user() -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id="99999999-9999-4999-8999-999999999999",
        tenant_id="11111111-1111-4111-8111-111111111111",
        username="admin",
        email="admin@alhikma.edu.ye",
        phone="+967771234567",
        full_name_en="School Super Admin",
        full_name_ar="مدير المدرسة",
        preferred_locale="ar",
        roles=["SUPER_ADMIN"],
        campus_ids=[],
        has_all_campus_access=True,
        permissions=["*"],
        token_jti="jti-test-1",
    )


class _ScriptedResult:
    def __init__(self, *, first_val=None, one_val=None, scalar_val=None, all_val=None):
        self._first_val = first_val
        self._one_val = one_val
        self._scalar_val = scalar_val
        self._all_val = list(all_val) if all_val is not None else []

    def mappings(self):
        return self

    def first(self):
        return self._first_val

    def one(self):
        return self._one_val

    def all(self):
        return self._all_val

    def scalar_one(self):
        return self._scalar_val


class _ScriptedControlSession:
    """Async SQLAlchemy session double recording executed SQL and yielding scripted responses."""

    def __init__(self, responses: list[_ScriptedResult] | None = None):
        self.responses = list(responses or [])
        self.executed: list[tuple[str, dict | None]] = []
        self.committed = False

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        self.executed.append((sql, dict(params) if isinstance(params, dict) else params))
        if self.responses:
            return self.responses.pop(0)
        return _ScriptedResult()

    async def commit(self):
        self.committed = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _SessionFactory:
    def __init__(self, sessions: list[_ScriptedControlSession]):
        self._sessions = list(sessions)

    def __call__(self):
        if not self._sessions:
            return _ScriptedControlSession()
        return self._sessions.pop(0)


class _FakeAsyncPgTx:
    def __init__(self):
        self.started = False
        self.rolled_back = False

    async def start(self):
        self.started = True

    async def rollback(self):
        self.rolled_back = True


class _FakeAsyncPgConn:
    def __init__(
        self,
        *,
        version_str: str = "PostgreSQL 16.4 (Debian 16.4-1.pgdg120+1) on x86_64-pc-linux-gnu",
        version_num: str = "160004",
        ssl_active: bool = True,
        fail_create_table: bool = False,
        fail_create_trigger: bool = False,
    ):
        self.version_str = version_str
        self.version_num = version_num
        self.ssl_active = ssl_active
        self.fail_create_table = fail_create_table
        self.fail_create_trigger = fail_create_trigger
        self.tx = _FakeAsyncPgTx()
        self.closed = False
        self.executed_sql: list[str] = []

    def transaction(self):
        return self.tx

    async def fetchval(self, query: str, *args):
        q = query.strip().upper()
        if "SELECT VERSION()" in q:
            return self.version_str
        if "SHOW SERVER_VERSION_NUM" in q:
            return self.version_num
        if "PG_STAT_SSL" in q:
            return self.ssl_active
        if "SELECT $1::INT" in q:
            return args[0] if args else 1
        return None

    async def execute(self, query: str, *args):
        self.executed_sql.append(query)
        upper = query.strip().upper()
        if upper.startswith("CREATE TABLE") and self.fail_create_table:
            raise PermissionError("permission denied for schema public")
        if upper.startswith("CREATE TRIGGER") and self.fail_create_trigger:
            raise PermissionError("permission denied to create trigger")
        return "OK"

    async def close(self):
        self.closed = True


# ------------------------------------------------------------------
# 1. Migrations, Contracts & Branding Hygiene
# ------------------------------------------------------------------
class TestPhaseE102MigrationsAndContracts(unittest.TestCase):
    def test_single_head_control_0006_and_tenant_0015(self) -> None:
        ctrl_heads, ctrl_revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_control" / "versions")
        self.assertEqual(len(ctrl_heads), 1, f"Expected single control Alembic head, found: {ctrl_heads}")
        self.assertIn("0006_tenant_self_registration", ctrl_revs)
        self.assertEqual(
            ctrl_revs["0006_tenant_self_registration"],
            "0005_saas_billing_and_gates",
        )

        tenant_heads, tenant_revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(tenant_heads), 1, f"Expected single tenant Alembic head, found: {tenant_heads}")
        self.assertIn("0015_tenant_landing_motion", tenant_revs)
        self.assertEqual(
            tenant_revs["0015_tenant_landing_motion"],
            "0014_enterprise_approval_engine",
        )

        mig_src = (
            BACKEND_ROOT / "alembic_control" / "versions" / "0006_tenant_self_registration.py"
        ).read_text(encoding="utf-8")
        for token in (
            "CREATE TABLE IF NOT EXISTS tenant_registrations",
            "registration_token",
            "idempotency_key",
            "db_hosting_mode",
            "EXTERNAL_POSTGRES",
            "external_db_config_encrypted",
            "otp_code_hash",
            "custom_domain_verification_token",
            "custom_domain_status",
            "PENDING_DNS",
            "DNS_VERIFIED",
            "TLS_ACTIVE",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_tenants_custom_domain_lower",
            "CREATE TABLE IF NOT EXISTS notification_outbox",
        ):
            self.assertIn(token, mig_src)

    def test_main_billing_gate_and_worker_wiring(self) -> None:
        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("app.include_router(public_onboarding_router)", main_src)
        self.assertIn("app.include_router(tenant_infrastructure_router)", main_src)

        self.assertTrue(is_billing_gate_exempt_path("/api/v1/public/onboarding/check-slug", "GET"))
        self.assertTrue(is_billing_gate_exempt_path("/api/v1/public/onboarding/register", "POST"))
        self.assertTrue(is_billing_gate_exempt_path("/api/v1/public/onboarding/verify", "POST"))
        self.assertTrue(is_billing_gate_exempt_path("/api/v1/public/onboarding/status/reg_123", "GET"))

        worker_src = (BACKEND_ROOT / "app" / "worker.py").read_text(encoding="utf-8")
        ast.parse(worker_src)
        for token in (
            'name="app.worker.provision_self_registered_tenant"',
            "def provision_self_registered_tenant(",
            "provision_self_registered_tenant_async",
        ):
            self.assertIn(token, worker_src)

        svc_src = (BACKEND_ROOT / "app" / "modules" / "onboarding" / "service.py").read_text(encoding="utf-8")
        for token in (
            "async def provision_self_registered_tenant_async(",
            "seed_tenant_database",
            "build_initial_subscription_spec",
            "invalidate_tenant_cache",
            "TENANT_SELF_PROVISIONED",
        ):
            self.assertIn(token, svc_src)

        # Ensure zero legacy brand leaks in E10.2 modules
        for rel in (
            "app/modules/onboarding/service.py",
            "app/modules/onboarding/router.py",
            "alembic_control/versions/0006_tenant_self_registration.py",
        ):
            txt = (BACKEND_ROOT / rel).read_text(encoding="utf-8").lower()
            self.assertNotIn("oxengl", txt, f"Unexpected legacy brand string in {rel}")


# ------------------------------------------------------------------
# 2. Slug Reservation, Rate Limiting & OTP Verification
# ------------------------------------------------------------------
class TestSlugReservationRateLimitingAndOtp(unittest.TestCase):
    def test_reserved_subdomains_and_url_safe_slug_validation(self) -> None:
        for reserved in ("www", "api", "meet", "admin", "mail", "static", "cdn", "super-admin"):
            self.assertIn(reserved, RESERVED_SLUGS)
            res = evaluate_slug_availability(reserved)
            self.assertFalse(res["available"])
            self.assertEqual(res["reason"], "RESERVED_SLUG")
            with self.assertRaises(ValueError):
                validate_and_normalize_slug(reserved)

        for invalid in ("ab", "-leading", "trailing-", "has_underscore", "xn--puny", "bad--double", "a b c"):
            res = evaluate_slug_availability(invalid)
            self.assertFalse(res["available"])
            self.assertEqual(res["reason"], "INVALID_SLUG_FORMAT")

        taken = evaluate_slug_availability("alhikma-school", existing_slugs={"alhikma-school"})
        self.assertFalse(taken["available"])
        self.assertEqual(taken["reason"], "ALREADY_TAKEN")

        ok = evaluate_slug_availability("AlHikma-School")
        self.assertTrue(ok["available"])
        self.assertEqual(ok["slug"], "alhikma-school")
        self.assertEqual(ok["suggested_url"], "https://alhikma-school.edu-ye.online")

    def test_check_slug_endpoint_checks_tenants_and_registrations(self) -> None:
        # Reserved slug returns immediately without hitting DB
        res_reserved = asyncio.run(check_slug_availability(slug="api"))
        self.assertFalse(res_reserved["available"])
        self.assertEqual(res_reserved["reason"], "RESERVED_SLUG")

        # Available slug queries DB and returns live edu-ye.online URL
        sess = _ScriptedControlSession([_ScriptedResult(first_val=None), _ScriptedResult(first_val=None)])
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([sess])):
            res_ok = asyncio.run(check_slug_availability(slug="future-stars-ye"))
        self.assertTrue(res_ok["available"])
        self.assertEqual(res_ok["suggested_url"], "https://future-stars-ye.edu-ye.online")

        # Existing slug in tenants returns ALREADY_TAKEN
        sess_taken = _ScriptedControlSession([_ScriptedResult(first_val=(1,)), _ScriptedResult(first_val=None)])
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([sess_taken])):
            res_taken = asyncio.run(check_slug_availability(slug="future-stars-ye"))
        self.assertFalse(res_taken["available"])
        self.assertEqual(res_taken["reason"], "ALREADY_TAKEN")

    def test_anti_abuse_sliding_window_rate_limiter(self) -> None:
        limiter = OnboardingRateLimiter(max_requests=3, window_seconds=60)
        t0 = 1_700_000_000.0
        for idx in range(3):
            allowed, rem, retry = limiter.check_and_record("ip:203.0.113.5", now_ts=t0 + idx)
            self.assertTrue(allowed)
            self.assertEqual(rem, 2 - idx)
            self.assertEqual(retry, 0)

        allowed4, rem4, retry4 = limiter.check_and_record("ip:203.0.113.5", now_ts=t0 + 10)
        self.assertFalse(allowed4)
        self.assertEqual(rem4, 0)
        self.assertGreater(retry4, 0)

        # After window expires, requests are allowed again
        allowed_after, _, _ = limiter.check_and_record("ip:203.0.113.5", now_ts=t0 + 61)
        self.assertTrue(allowed_after)

    def test_otp_generation_bilingual_outbox_and_verification_edge_cases(self) -> None:
        token, raw_otp, otp_hash = generate_registration_secrets()
        self.assertTrue(token.startswith("reg_"))
        self.assertEqual(len(raw_otp), 6)
        self.assertTrue(raw_otp.isdigit())
        self.assertNotEqual(raw_otp, otp_hash)

        msg = build_bilingual_onboarding_otp_notification(
            school_name_en="Al-Hikma International School",
            school_name_ar="مدرسة الحكمة الدولية",
            slug="alhikma-school",
            raw_otp=raw_otp,
        )
        self.assertEqual(msg["channel"], "EMAIL")
        self.assertIn("School Education Cloud", msg["body"])
        self.assertIn("سحابة التعليم المدرسي", msg["body"])
        self.assertIn(raw_otp, msg["body"])
        self.assertIn("https://alhikma-school.edu-ye.online", msg["body"])

        now = datetime.now(timezone.utc)
        # Valid OTP
        ok = verify_otp_submission(
            submitted_otp=raw_otp,
            expected_otp_hash=otp_hash,
            expires_at=now + timedelta(minutes=10),
            attempts=0,
            now=now,
        )
        self.assertTrue(ok["valid"])

        # Wrong OTP
        wrong = verify_otp_submission(
            submitted_otp="000000" if raw_otp != "000000" else "999999",
            expected_otp_hash=otp_hash,
            expires_at=now + timedelta(minutes=10),
            attempts=1,
            now=now,
        )
        self.assertFalse(wrong["valid"])
        self.assertEqual(wrong["reason"], "OTP_MISMATCH")
        self.assertEqual(wrong["status_code"], 400)
        self.assertEqual(wrong["remaining_attempts"], 3)

        # Expired OTP
        expired = verify_otp_submission(
            submitted_otp=raw_otp,
            expected_otp_hash=otp_hash,
            expires_at=now - timedelta(seconds=1),
            attempts=0,
            now=now,
        )
        self.assertFalse(expired["valid"])
        self.assertEqual(expired["reason"], "OTP_EXPIRED")
        self.assertEqual(expired["status_code"], 410)

        # Max attempts exceeded
        locked = verify_otp_submission(
            submitted_otp=raw_otp,
            expected_otp_hash=otp_hash,
            expires_at=now + timedelta(minutes=10),
            attempts=5,
            max_attempts=5,
            now=now,
        )
        self.assertFalse(locked["valid"])
        self.assertEqual(locked["reason"], "MAX_ATTEMPTS_EXCEEDED")
        self.assertEqual(locked["status_code"], 429)


# ------------------------------------------------------------------
# 3. External PostgreSQL SSRF, TLS, PG16+ Probe & Encryption
# ------------------------------------------------------------------
class TestExternalPostgresSecurityAndProbe(unittest.TestCase):
    def test_ssrf_blocks_private_loopback_link_local_metadata_and_dns_rebinding(self) -> None:
        blocked_hosts = [
            "127.0.0.1",
            "127.0.0.25",
            "::1",
            "localhost",
            "localhost.localdomain",
            "169.254.169.254",
            "169.254.170.2",
            "metadata.google.internal",
            "metadata",
            "10.0.0.5",
            "172.16.0.12",
            "192.168.1.50",
            "100.64.0.10",
            "0.0.0.0",
            "fe80::1",
            "fc00::1",
            "::ffff:127.0.0.1",
            "::ffff:169.254.169.254",
            "::ffff:10.0.0.1",
            "db.cluster.internal",
            "pg.campus.local",
        ]
        for host in blocked_hosts:
            with self.assertRaises(ValueError, msg=f"Expected SSRF block for {host}"):
                validate_external_postgres_host_ssrf(host)

        # DNS rebinding: public-looking FQDN that resolves to metadata or RFC1918 IP
        with self.assertRaisesRegex(ValueError, "SSRF protection blocked"):
            validate_external_postgres_host_ssrf(
                "evil-rebind.school.edu.ye",
                resolve_dns=True,
                dns_resolver=lambda _h: ["169.254.169.254"],
            )

        with self.assertRaisesRegex(ValueError, "SSRF protection blocked"):
            validate_external_postgres_host_ssrf(
                "internal-alias.school.edu.ye",
                resolve_dns=True,
                dns_resolver=lambda _h: ["10.20.30.40"],
            )

        # Valid public host resolving to a globally routable IP passes
        ok = validate_external_postgres_host_ssrf(
            "pg.schoolname.edu.ye",
            resolve_dns=True,
            dns_resolver=lambda _h: ["93.184.216.34"],
        )
        self.assertEqual(ok["host"], "pg.schoolname.edu.ye")
        self.assertEqual(ok["resolved_ips"], ["93.184.216.34"])

    def test_strict_tls_pgbouncer_and_ca_cert_validation(self) -> None:
        # Rejects non-strict TLS modes
        for bad_ssl in ("disable", "allow", "prefer", "verify-ca"):
            with self.assertRaisesRegex(ValueError, "TLS"):
                validate_external_postgres_config(
                    db_host="pg.schoolname.edu.ye",
                    db_port=5432,
                    db_name="tenant_school",
                    db_user="school_app",
                    db_password="StrongDbPassword!2026",
                    db_ssl_mode=bad_ssl,
                )

        # Rejects non-zero statement_cache_size
        with self.assertRaisesRegex(ValueError, "statement_cache_size=0"):
            validate_external_postgres_config(
                db_host="pg.schoolname.edu.ye",
                db_port=6432,
                db_name="tenant_school",
                db_user="school_app",
                db_password="StrongDbPassword!2026",
                db_ssl_mode="require",
                statement_cache_size=64,
            )

        # Accepts verify-full + valid PEM CA + statement_cache_size=0
        valid = validate_external_postgres_config(
            db_host="pg.schoolname.edu.ye",
            db_port=6432,
            db_name="tenant_school",
            db_user="school_app",
            db_password="StrongDbPassword!2026",
            db_ssl_mode="verify-full",
            ca_cert_pem=SAMPLE_PEM_CA,
            statement_cache_size=0,
        )
        self.assertTrue(valid["pgbouncer_compatible"])
        self.assertTrue(valid["has_custom_ca_cert"])
        self.assertEqual(valid["statement_cache_size"], 0)

    def test_pg16_version_and_live_readiness_probe(self) -> None:
        self.assertEqual(parse_postgres_major_version("PostgreSQL 16.4 on x86_64", "160004"), 16)
        self.assertEqual(parse_postgres_major_version("PostgreSQL 17.1", None), 17)

        # PG 15 rejected
        with self.assertRaisesRegex(ValueError, "PostgreSQL 16\\+"):
            evaluate_external_postgres_readiness_result(
                pg_version_str="PostgreSQL 15.8",
                pg_version_num="150008",
                can_create_table=True,
                can_create_trigger=True,
                tls_active=True,
            )

        # Full async readiness probe success (rolled-back CREATE TABLE + CREATE TRIGGER + TLS + PgBouncer)
        good_conn = _FakeAsyncPgConn()
        connect_kwargs_captured: dict = {}

        async def _fake_connect(**kwargs):
            connect_kwargs_captured.update(kwargs)
            return good_conn

        probe = asyncio.run(
            probe_external_postgres_readiness(
                db_host="pg.schoolname.edu.ye",
                db_port=6432,
                db_name="tenant_school",
                db_user="school_app",
                db_password="StrongDbPassword!2026",
                db_ssl_mode="require",
                resolve_dns=True,
                dns_resolver=lambda _h: ["93.184.216.34"],
                asyncpg_connect=_fake_connect,
            )
        )
        self.assertTrue(probe["ok"])
        self.assertEqual(probe["postgres_major_version"], 16)
        self.assertTrue(probe["tls_enforced"])
        self.assertTrue(probe["can_create_table"])
        self.assertTrue(probe["can_create_trigger"])
        self.assertTrue(probe["pgbouncer_compatible"])
        self.assertEqual(connect_kwargs_captured["statement_cache_size"], 0)
        self.assertEqual(connect_kwargs_captured["ssl"], "require")
        self.assertTrue(good_conn.tx.started)
        self.assertTrue(good_conn.tx.rolled_back)
        self.assertTrue(good_conn.closed)

        # Fails if CREATE TRIGGER permission missing
        no_trg_conn = _FakeAsyncPgConn(fail_create_trigger=True)

        async def _fake_connect_no_trg(**_kwargs):
            return no_trg_conn

        with self.assertRaises(PermissionError):
            asyncio.run(
                probe_external_postgres_readiness(
                    db_host="pg.schoolname.edu.ye",
                    db_port=5432,
                    db_name="tenant_school",
                    db_user="limited_user",
                    db_password="StrongDbPassword!2026",
                    db_ssl_mode="require",
                    resolve_dns=True,
                    dns_resolver=lambda _h: ["93.184.216.34"],
                    asyncpg_connect=_fake_connect_no_trg,
                )
            )
        self.assertTrue(no_trg_conn.tx.rolled_back)
        self.assertTrue(no_trg_conn.closed)

        # Fails if TLS is not active on backend
        no_tls_conn = _FakeAsyncPgConn(ssl_active=False)

        async def _fake_connect_no_tls(**_kwargs):
            return no_tls_conn

        with self.assertRaisesRegex(ValueError, "TLS"):
            asyncio.run(
                probe_external_postgres_readiness(
                    db_host="pg.schoolname.edu.ye",
                    db_port=5432,
                    db_name="tenant_school",
                    db_user="school_app",
                    db_password="StrongDbPassword!2026",
                    db_ssl_mode="require",
                    resolve_dns=True,
                    dns_resolver=lambda _h: ["93.184.216.34"],
                    asyncpg_connect=_fake_connect_no_tls,
                )
            )

    def test_db_encryption_key_round_trip(self) -> None:
        with patch.object(tenancy_settings, "TENANT_DB_ENCRYPTION_KEY", ""), patch.object(
            tenancy_settings, "DB_ENCRYPTION_KEY", "test-db-encryption-key-32-chars-minimum!!"
        ):
            ciphertext = encrypt_external_db_config_bundle(
                db_host="pg.schoolname.edu.ye",
                db_port=6432,
                db_name="tenant_school",
                db_user="school_app",
                db_password="SuperSecretPassword#1",
                db_ssl_mode="verify-full",
                ca_cert_pem=SAMPLE_PEM_CA,
            )
            self.assertNotIn("SuperSecretPassword#1", ciphertext)
            self.assertNotIn("pg.schoolname.edu.ye", ciphertext)
            decrypted = decrypt_external_db_config_bundle(ciphertext)
            self.assertEqual(decrypted["db_password"], "SuperSecretPassword#1")
            self.assertEqual(decrypted["db_ssl_mode"], "verify-full")
            self.assertEqual(decrypted["statement_cache_size"], 0)


# ------------------------------------------------------------------
# 4. Plan Gating (`allow_external_db`, `allow_custom_domain`) & Custom Domains
# ------------------------------------------------------------------
class TestPlanGatingAndCustomDomains(unittest.TestCase):
    def test_e10_1_plan_gating_for_external_db_custom_domain_and_sector(self) -> None:
        starter = _plan_dict(
            "STARTER", allow_external_db=False, allow_custom_domain=False, sector_scope="PRIVATE"
        )
        growth = _plan_dict(
            "GROWTH", allow_external_db=False, allow_custom_domain=True, sector_scope="BOTH"
        )
        enterprise = _plan_dict(
            "ENTERPRISE", allow_external_db=True, allow_custom_domain=True, sector_scope="BOTH"
        )
        public_ministry = _plan_dict(
            "PUBLIC_MINISTRY", allow_external_db=True, allow_custom_domain=True, sector_scope="PUBLIC"
        )

        # STARTER blocks EXTERNAL_POSTGRES with 402
        with self.assertRaises(HTTPException) as ctx1:
            validate_onboarding_plan_gates(
                plan=starter,
                institution_sector="PRIVATE",
                db_hosting_mode="EXTERNAL_POSTGRES",
            )
        self.assertEqual(ctx1.exception.status_code, 402)
        self.assertEqual(ctx1.exception.detail["feature"], "allow_external_db")

        # STARTER blocks custom_domain with 402
        with self.assertRaises(HTTPException) as ctx2:
            validate_onboarding_plan_gates(
                plan=starter,
                institution_sector="PRIVATE",
                db_hosting_mode="MANAGED_CLUSTER",
                custom_domain="erp.schoolname.edu.ye",
            )
        self.assertEqual(ctx2.exception.status_code, 402)
        self.assertEqual(ctx2.exception.detail["feature"], "allow_custom_domain")

        # GROWTH allows custom_domain, blocks EXTERNAL_POSTGRES
        ok_growth = validate_onboarding_plan_gates(
            plan=growth,
            institution_sector="PRIVATE",
            db_hosting_mode="MANAGED_CLUSTER",
            custom_domain="erp.schoolname.edu.ye",
        )
        self.assertTrue(ok_growth["allowed"])
        with self.assertRaises(HTTPException) as ctx3:
            validate_onboarding_plan_gates(
                plan=growth,
                institution_sector="PRIVATE",
                db_hosting_mode="EXTERNAL_POSTGRES",
            )
        self.assertEqual(ctx3.exception.status_code, 402)

        # ENTERPRISE allows both
        ok_ent = validate_onboarding_plan_gates(
            plan=enterprise,
            institution_sector="PRIVATE",
            db_hosting_mode="EXTERNAL_POSTGRES",
            custom_domain="erp.schoolname.edu.ye",
        )
        self.assertTrue(ok_ent["allow_external_db"])
        self.assertTrue(ok_ent["allow_custom_domain"])

        # Sector scope mismatch blocked with 400
        with self.assertRaises(HTTPException) as ctx4:
            validate_onboarding_plan_gates(
                plan=public_ministry,
                institution_sector="PRIVATE",
                db_hosting_mode="MANAGED_CLUSTER",
            )
        self.assertEqual(ctx4.exception.status_code, 400)

    def test_custom_domain_strict_validation_platform_rejection_and_dns_verification(self) -> None:
        self.assertEqual(
            validate_custom_domain_strict("ERP.SchoolName.EDU.YE."),
            "erp.schoolname.edu.ye",
        )

        # Rejects platform domains, localhost, IPs, wildcards, schemes
        for bad in (
            "edu-ye.online",
            "school.edu-ye.online",
            "a.b.edu-ye.online",
            "localhost",
            "portal.localhost",
            "school.local",
            "school.internal",
            "127.0.0.1",
            "198.51.100.10",
            "https://erp.schoolname.edu.ye",
            "erp.schoolname.edu.ye:443",
            "erp.schoolname.edu.ye/login",
            "*.schoolname.edu.ye",
            "notadomain",
        ):
            with self.assertRaises(ValueError, msg=f"Expected rejection for '{bad}'"):
                validate_custom_domain_strict(bad)

        token = generate_domain_verification_token()
        self.assertTrue(token.startswith("sec-verify="))
        dns = build_custom_domain_dns_instructions(
            custom_domain="erp.schoolname.edu.ye",
            slug="schoolname",
            verification_token=token,
        )
        self.assertEqual(dns["txt_record"]["host"], "_sec-verify.erp.schoolname.edu.ye")
        self.assertEqual(dns["txt_record"]["type"], "TXT")
        self.assertEqual(dns["txt_record"]["value"], token)
        self.assertEqual(dns["cname_record"]["target"], "schoolname.edu-ye.online")
        self.assertIn("edu-ye.online", dns["cname_record"]["accepted_targets"])

        # PENDING_DNS (nothing propagated yet)
        pending = evaluate_custom_domain_verification(
            custom_domain="erp.schoolname.edu.ye",
            slug="schoolname",
            expected_txt_token=token,
            observed_txt_records=[],
            observed_cname=None,
            tls_valid=False,
        )
        self.assertEqual(pending["custom_domain_status"], "PENDING_DNS")
        self.assertFalse(pending["ready_for_routing"])

        # DNS_VERIFIED (TXT + CNAME valid, TLS pending)
        dns_ok = evaluate_custom_domain_verification(
            custom_domain="erp.schoolname.edu.ye",
            slug="schoolname",
            expected_txt_token=token,
            observed_txt_records=[token],
            observed_cname="schoolname.edu-ye.online.",
            tls_valid=False,
        )
        self.assertEqual(dns_ok["custom_domain_status"], "DNS_VERIFIED")
        self.assertTrue(dns_ok["dns_verified"])
        self.assertTrue(dns_ok["ready_for_routing"])

        # TLS_ACTIVE (TXT + root CNAME edu-ye.online + TLS valid)
        tls_ok = evaluate_custom_domain_verification(
            custom_domain="erp.schoolname.edu.ye",
            slug="schoolname",
            expected_txt_token=token,
            observed_txt_records=[token],
            observed_cname="edu-ye.online",
            tls_valid=True,
            tls_expires_days=88,
        )
        self.assertEqual(tls_ok["custom_domain_status"], "TLS_ACTIVE")
        self.assertEqual(tls_ok["custom_domain_tls_status"], "ISSUED")
        self.assertTrue(tls_ok["ready_for_routing"])

        # FAILED (wrong TXT token or wrong CNAME)
        failed = evaluate_custom_domain_verification(
            custom_domain="erp.schoolname.edu.ye",
            slug="schoolname",
            expected_txt_token=token,
            observed_txt_records=["sec-verify=wrong"],
            observed_cname="wrong.example.com",
            tls_valid=False,
        )
        self.assertEqual(failed["custom_domain_status"], "FAILED")
        self.assertFalse(failed["ready_for_routing"])
        self.assertIsNotNone(failed["error"])


# ------------------------------------------------------------------
# 5. End-to-End Router Flows, Async Provisioning & Redis Cache Invalidation
# ------------------------------------------------------------------
class TestEndToEndSelfRegistrationAndTenantInfra(unittest.TestCase):
    def setUp(self) -> None:
        register_rate_limiter.reset()
        verify_rate_limiter.reset()

    def test_register_idempotency_otp_outbox_rate_limit_and_verify_dispatch(self) -> None:
        ikey = str(uuid.uuid4())
        growth_plan = _plan_dict("GROWTH", allow_external_db=False, allow_custom_domain=True)
        reg_id = str(uuid.uuid4())

        payload = PublicOnboardingRegisterRequest(
            school_name_en="Al-Hikma Academy",
            school_name_ar="أكاديمية الحكمة",
            slug="alhikma-academy",
            sector="PRIVATE",
            institution_type="K12",
            admin_email="founder@alhikma.edu.ye",
            admin_phone="+967771234567",
            admin_password="StrongPassword#2026!",
            saas_plan_code="GROWTH",
            db_hosting_mode="MANAGED_CLUSTER",
            custom_domain="erp.alhikma.edu.ye",
        )

        # Session 1: idempotency check (none)
        s1 = _ScriptedControlSession([_ScriptedResult(first_val=None)])
        # Session 2: plan lookup, slug uniqueness (none), domain uniqueness (none)
        s2 = _ScriptedControlSession(
            [
                _ScriptedResult(first_val=growth_plan),
                _ScriptedResult(first_val=None),
                _ScriptedResult(first_val=None),
            ]
        )
        # Session 3: insert tenant_registrations, insert notification_outbox, insert platform_audit_logs
        s3 = _ScriptedControlSession(
            [
                _ScriptedResult(
                    one_val={
                        "id": reg_id,
                        "registration_token": "reg_test_token_1234567890",
                        "slug": "alhikma-academy",
                        "status": "PENDING_VERIFICATION",
                        "progress_percent": 15,
                        "current_step": "AWAITING_OTP_VERIFICATION",
                    }
                ),
                _ScriptedResult(),
                _ScriptedResult(),
            ]
        )

        resp = Response()
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([s1, s2, s3])), patch.object(
            tenancy_settings, "ONBOARDING_REQUIRE_OTP", True
        ):
            reg_out = asyncio.run(
                register_public_school_tenant(
                    payload=payload,
                    request=_fake_request("203.0.113.10"),
                    response=resp,
                    idempotency_key=ikey,
                )
            )

        self.assertEqual(reg_out["status"], "PENDING_VERIFICATION")
        self.assertTrue(reg_out["otp_required"])
        self.assertEqual(reg_out["request_id"], reg_id)
        self.assertEqual(reg_out["live_url_preview"], "https://alhikma-academy.edu-ye.online")
        self.assertEqual(reg_out["custom_domain"], "erp.alhikma.edu.ye")
        self.assertEqual(reg_out["dns_instructions"]["txt_record"]["host"], "_sec-verify.erp.alhikma.edu.ye")
        self.assertFalse(reg_out["idempotent_replay"])

        # Confirm OTP was enqueued into notification_outbox & platform_audit_logs written
        outbox_calls = [c for c in s3.executed if "INSERT INTO notification_outbox" in c[0]]
        self.assertEqual(len(outbox_calls), 1)
        self.assertEqual(outbox_calls[0][1]["recipient"], "founder@alhikma.edu.ye")
        audit_calls = [c for c in s3.executed if "INSERT INTO platform_audit_logs" in c[0]]
        self.assertEqual(len(audit_calls), 1)

        # Idempotent replay returns HTTP 200 without re-inserting
        replay_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": reg_id,
                        "registration_token": "reg_test_token_1234567890",
                        "slug": "alhikma-academy",
                        "status": "PENDING_VERIFICATION",
                        "progress_percent": 15,
                        "current_step": "AWAITING_OTP_VERIFICATION",
                        "custom_domain": "erp.alhikma.edu.ye",
                        "dns_instructions_json": reg_out["dns_instructions"],
                        "live_url": "https://alhikma-academy.edu-ye.online",
                        "otp_expires_at": datetime.now(timezone.utc) + timedelta(minutes=15),
                        "celery_task_id": None,
                    }
                )
            ]
        )
        replay_resp = Response()
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([replay_sess])), patch.object(
            tenancy_settings, "ONBOARDING_REQUIRE_OTP", True
        ):
            replayed = asyncio.run(
                register_public_school_tenant(
                    payload=payload,
                    request=_fake_request("203.0.113.10"),
                    response=replay_resp,
                    idempotency_key=ikey,
                )
            )
        self.assertEqual(replay_resp.status_code, 200)
        self.assertTrue(replayed["idempotent_replay"])
        self.assertTrue(replayed["otp_required"])

        # Rate-limit enforcement on repeated new registration attempts from same IP
        for _ in range(4):
            register_rate_limiter.check_and_record("ip:203.0.113.10")
        s_rl = _ScriptedControlSession([_ScriptedResult(first_val=None)])
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([s_rl])):
            with self.assertRaises(HTTPException) as rl_ctx:
                asyncio.run(
                    register_public_school_tenant(
                        payload=payload,
                        request=_fake_request("203.0.113.10"),
                        response=Response(),
                        idempotency_key=str(uuid.uuid4()),
                    )
                )
        self.assertEqual(rl_ctx.exception.status_code, 429)
        self.assertIn("Retry-After", rl_ctx.exception.headers)

        # OTP verification triggers Celery task `provision_self_registered_tenant`
        _, raw_otp, otp_hash = generate_registration_secrets()
        verify_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": reg_id,
                        "registration_token": "reg_test_token_1234567890",
                        "slug": "alhikma-academy",
                        "status": "PENDING_VERIFICATION",
                        "otp_code_hash": otp_hash,
                        "otp_expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
                        "otp_attempts": 0,
                        "celery_task_id": None,
                        "live_url": "https://alhikma-academy.edu-ye.online",
                    }
                ),
                _ScriptedResult(),
                _ScriptedResult(),
            ]
        )
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([verify_sess])), patch(
            "app.modules.onboarding.router._enqueue_self_registration_provisioning_task",
            return_value="celery-task-abc123",
        ) as mock_enqueue:
            ver_out = asyncio.run(
                verify_public_school_registration(
                    payload=PublicOnboardingVerifyRequest(
                        registration_token="reg_test_token_1234567890",
                        otp_code=raw_otp,
                    ),
                    request=_fake_request("203.0.113.10"),
                )
            )
        mock_enqueue.assert_called_once_with("reg_test_token_1234567890")
        self.assertEqual(ver_out["status"], "QUEUED")
        self.assertEqual(ver_out["celery_task_id"], "celery-task-abc123")
        self.assertEqual(ver_out["live_url"], "https://alhikma-academy.edu-ye.online")

    def test_onboarding_otp_bypass_and_expanded_institution_types(self) -> None:
        """Verifies ONBOARDING_REQUIRE_OTP=False skips OTP/outbox, dispatches Celery immediately,
        and GET /plans + POST /register support all 5 bilingual institution types + legacy aliases."""
        growth_plan = _plan_dict("GROWTH", allow_external_db=False, allow_custom_domain=True)

        # 1. GET /plans returns require_otp flag and all 5 bilingual institution types
        plans_sess_false = _ScriptedControlSession([_ScriptedResult(all_val=[growth_plan])])
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([plans_sess_false])), patch.object(
            tenancy_settings, "ONBOARDING_REQUIRE_OTP", False
        ):
            catalog_false = asyncio.run(list_public_saas_plans(sector=None))
        self.assertFalse(catalog_false["require_otp"])
        self.assertEqual(len(catalog_false["plans"]), 1)
        codes = [item["code"] for item in catalog_false["institution_types"]]
        self.assertEqual(
            codes,
            [
                "K12_SCHOOL",
                "COLLEGE_UNIVERSITY",
                "MULTI_CAMPUS_GROUP",
                "TRAINING_INSTITUTE",
                "KINDERGARTEN_NURSERY",
            ],
        )
        for item in catalog_false["institution_types"]:
            self.assertTrue(item["label_ar"])
            self.assertTrue(item["label_en"])
            self.assertTrue(item["description_ar"])
            self.assertTrue(item["description_en"])

        # Confirm reversible flag flips require_otp=True when enabled
        plans_sess_true = _ScriptedControlSession([_ScriptedResult(all_val=[growth_plan])])
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([plans_sess_true])), patch.object(
            tenancy_settings, "ONBOARDING_REQUIRE_OTP", True
        ):
            catalog_true = asyncio.run(list_public_saas_plans(sector=None))
        self.assertTrue(catalog_true["require_otp"])

        # 2. All 5 canonical institution types + 3 legacy aliases validate in PublicOnboardingRegisterRequest
        for idx, inst_type in enumerate(
            (*CANONICAL_INSTITUTION_TYPES, "K12", "COLLEGE", "MULTI_CAMPUS")
        ):
            req = PublicOnboardingRegisterRequest(
                school_name_en=f"Institution {idx}",
                school_name_ar=f"منشأة تعليمية {idx}",
                slug=f"inst-demo-{idx}",
                sector="PRIVATE",
                institution_type=inst_type,
                admin_email=f"admin{idx}@inst.edu.ye",
                admin_password="StrongPassword#2026!",
                saas_plan_code="GROWTH",
            )
            self.assertEqual(req.institution_type, inst_type)

        # Reject invalid institution type
        with self.assertRaises(Exception):
            PublicOnboardingRegisterRequest(
                school_name_en="Bad Inst",
                school_name_ar="منشأة",
                slug="bad-inst",
                sector="PRIVATE",
                institution_type="UNKNOWN_TYPE",
                admin_email="admin@bad.edu.ye",
                admin_password="StrongPassword#2026!",
                saas_plan_code="GROWTH",
            )

        # 3. POST /register with ONBOARDING_REQUIRE_OTP=False skips OTP & dispatches Celery right away
        reg_id = str(uuid.uuid4())
        ikey = str(uuid.uuid4())
        payload = PublicOnboardingRegisterRequest(
            school_name_en="Al-Mustaqbal University",
            school_name_ar="جامعة المستقبل الأهلية",
            slug="mustaqbal-uni",
            sector="PRIVATE",
            institution_type="COLLEGE_UNIVERSITY",
            admin_email="dean@mustaqbal.edu.ye",
            admin_phone="+967771234567",
            admin_password="StrongPassword#2026!",
            saas_plan_code="GROWTH",
            db_hosting_mode="MANAGED_CLUSTER",
        )
        s1 = _ScriptedControlSession([_ScriptedResult(first_val=None)])
        s2 = _ScriptedControlSession(
            [
                _ScriptedResult(first_val=growth_plan),
                _ScriptedResult(first_val=None),
            ]
        )
        s3 = _ScriptedControlSession(
            [
                _ScriptedResult(
                    one_val={
                        "id": reg_id,
                        "registration_token": "reg_no_otp_token_9876543210",
                        "slug": "mustaqbal-uni",
                        "status": "QUEUED",
                        "progress_percent": 25,
                        "current_step": "QUEUED_FOR_PROVISIONING",
                    }
                ),
                _ScriptedResult(),  # platform_audit_logs
            ]
        )
        s4 = _ScriptedControlSession([_ScriptedResult()])  # UPDATE celery_task_id

        resp = Response()
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([s1, s2, s3, s4])), patch.object(
            tenancy_settings, "ONBOARDING_REQUIRE_OTP", False
        ), patch(
            "app.modules.onboarding.router._enqueue_self_registration_provisioning_task",
            return_value="celery-immediate-task-777",
        ) as mock_enqueue:
            out = asyncio.run(
                register_public_school_tenant(
                    payload=payload,
                    request=_fake_request("203.0.113.55"),
                    response=resp,
                    idempotency_key=ikey,
                )
            )

        self.assertFalse(out["otp_required"])
        self.assertEqual(out["request_id"], reg_id)
        self.assertEqual(out["registration_token"], "reg_no_otp_token_9876543210")
        self.assertEqual(out["institution_type"], "COLLEGE_UNIVERSITY")
        self.assertEqual(out["status"], "QUEUED")
        self.assertEqual(out["celery_task_id"], "celery-immediate-task-777")
        mock_enqueue.assert_called_once_with("reg_no_otp_token_9876543210")

        # Ensure NO OTP email was inserted into notification_outbox and otp_code_hash was None
        outbox_calls = [c for c in s3.executed if "INSERT INTO notification_outbox" in c[0]]
        self.assertEqual(len(outbox_calls), 0)
        insert_reg_call = [c for c in s3.executed if "INSERT INTO tenant_registrations" in c[0]][0]
        self.assertIsNone(insert_reg_call[1]["otp_hash"])
        self.assertIsNotNone(insert_reg_call[1]["verified_at"])
        self.assertEqual(insert_reg_call[1]["init_status"], "QUEUED")
        self.assertEqual(insert_reg_call[1]["inst_type"], "COLLEGE_UNIVERSITY")

        # 4. Verify /api/v1/tenant/bootstrap includes institution_type
        from app.main import tenant_bootstrap

        uni_ctx = _fake_tenant_ctx(slug="mustaqbal-uni")
        uni_ctx.institution_type = "COLLEGE_UNIVERSITY"
        bootstrap_resp = asyncio.run(tenant_bootstrap(tenant=uni_ctx))
        bootstrap_body = json.loads(bootstrap_resp.body.decode("utf-8"))
        self.assertEqual(bootstrap_body["institution_type"], "COLLEGE_UNIVERSITY")

    def test_async_provisioning_worker_and_status_polling(self) -> None:
        reg_token = "reg_async_worker_test_001"
        tenant_id = str(uuid.uuid4())
        sub_id = str(uuid.uuid4())
        plan = _plan_dict(
            "GROWTH",
            allow_external_db=False,
            allow_custom_domain=True,
            trial_days=14,
        )

        # Verify initial subscription spec for both TRIALING and ACTIVE plans
        trial_spec = build_initial_subscription_spec(plan=plan)
        self.assertEqual(trial_spec["status"], "TRIALING")
        self.assertIsNone(trial_spec["invoice"])

        no_trial_plan = _plan_dict(
            "ENTERPRISE",
            allow_external_db=True,
            allow_custom_domain=True,
            trial_days=0,
            base_price="500.00",
        )
        active_spec = build_initial_subscription_spec(
            plan=no_trial_plan,
            coupon={"code": "LAUNCH20", "discount_type": "PERCENT", "discount_value": Decimal("20.00"), "is_active": True},
        )
        self.assertEqual(active_spec["status"], "ACTIVE")
        self.assertIsNotNone(active_spec["invoice"])
        self.assertEqual(active_spec["invoice"]["discount_amount"], Decimal("100.00"))
        self.assertEqual(active_spec["invoice"]["total_amount"], Decimal("460.00"))  # 400 + 15% VAT

        # End-to-end `_provision_self_registered_tenant_async` with scripted Control Plane sessions
        s_load = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": str(uuid.uuid4()),
                        "registration_token": reg_token,
                        "school_name_en": "Al-Hikma Academy",
                        "school_name_ar": "أكاديمية الحكمة",
                        "slug": "alhikma-academy",
                        "institution_sector": "PRIVATE",
                        "institution_type": "K12",
                        "default_locale": "ar",
                        "currency_code": "USD",
                        "admin_full_name_en": "Founder Admin",
                        "admin_full_name_ar": "المدير المؤسس",
                        "admin_email": "founder@alhikma.edu.ye",
                        "admin_phone": "+967771234567",
                        "admin_password_hash": "$2b$12$hashedpasswordplaceholder",
                        "saas_plan_code": "GROWTH",
                        "coupon_code": None,
                        "db_hosting_mode": "MANAGED_CLUSTER",
                        "external_db_config_encrypted": None,
                        "custom_domain": "erp.alhikma.edu.ye",
                        "custom_domain_verification_token": "sec-verify=abcdef0123456789",
                        "status": "QUEUED",
                        "verified_at": datetime.now(timezone.utc),
                        "tenant_id": None,
                        "live_url": "https://alhikma-academy.edu-ye.online",
                        "dns_instructions_json": None,
                    }
                ),
                _ScriptedResult(first_val=plan),
            ]
        )
        s_prog1 = _ScriptedControlSession()
        s_insert_tenant = _ScriptedControlSession([_ScriptedResult(scalar_val=tenant_id)])
        s_prog2 = _ScriptedControlSession()
        s_record_mig = _ScriptedControlSession([_ScriptedResult(), _ScriptedResult()])
        s_prog3 = _ScriptedControlSession()
        s_prog4 = _ScriptedControlSession()
        s_init_billing = _ScriptedControlSession(
            [
                _ScriptedResult(scalar_val=sub_id),  # tenant_subscriptions
                _ScriptedResult(),  # global_user_directory
                _ScriptedResult(),  # tenants ACTIVE
                _ScriptedResult(),  # platform_audit_logs
            ]
        )
        s_prog_done = _ScriptedControlSession()

        provision_db_mock = AsyncMock()
        migrate_mock = AsyncMock(return_value=LATEST_TENANT_SCHEMA_VERSION)
        seed_tenant_mock = AsyncMock()
        seed_admin_mock = AsyncMock(return_value="admin-uid-1")
        inv_tenant_cache = AsyncMock()
        inv_billing_cache = AsyncMock()

        factory = _SessionFactory(
            [
                s_load,
                s_prog1,
                s_insert_tenant,
                s_prog2,
                s_record_mig,
                s_prog3,
                s_prog4,
                s_init_billing,
                s_prog_done,
            ]
        )

        with patch("app.core.tenancy.ControlSessionLocal", factory), patch(
            "app.core.tenancy.invalidate_tenant_cache", inv_tenant_cache
        ), patch("app.core.billing_gate.invalidate_billing_entitlements_cache", inv_billing_cache):
            result = asyncio.run(
                provision_self_registered_tenant_async(
                    reg_token,
                    provision_db_fn=provision_db_mock,
                    migrate_tenant_fn=migrate_mock,
                    seed_tenant_fn=seed_tenant_mock,
                    seed_admin_fn=seed_admin_mock,
                )
            )

        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(result["tenant_id"], tenant_id)
        self.assertEqual(result["live_url"], "https://alhikma-academy.edu-ye.online")
        self.assertEqual(result["schema_version"], LATEST_TENANT_SCHEMA_VERSION)
        self.assertEqual(result["subscription_status"], "TRIALING")
        self.assertEqual(
            result["dns_instructions"]["txt_record"]["host"], "_sec-verify.erp.alhikma.edu.ye"
        )
        provision_db_mock.assert_awaited_once()
        migrate_mock.assert_awaited_once()
        seed_tenant_mock.assert_awaited_once()
        seed_admin_mock.assert_awaited_once()
        inv_tenant_cache.assert_awaited_once_with("alhikma-academy", "erp.alhikma.edu.ye")

        # Status polling returns clean non-secret status
        now = datetime.now(timezone.utc)
        poll_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "registration_token": reg_token,
                        "slug": "alhikma-academy",
                        "school_name_en": "Al-Hikma Academy",
                        "school_name_ar": "أكاديمية الحكمة",
                        "institution_sector": "PRIVATE",
                        "institution_type": "K12",
                        "saas_plan_code": "GROWTH",
                        "db_hosting_mode": "MANAGED_CLUSTER",
                        "custom_domain": "erp.alhikma.edu.ye",
                        "status": "COMPLETED",
                        "progress_percent": 100,
                        "current_step": "READY",
                        "verified_at": now,
                        "tenant_id": tenant_id,
                        "subscription_status": "TRIALING",
                        "live_url": "https://alhikma-academy.edu-ye.online",
                        "dns_instructions_json": result["dns_instructions"],
                        "error_message": None,
                        "celery_task_id": "celery-task-abc123",
                        "created_at": now,
                        "updated_at": now,
                        "custom_domain_status": "PENDING_DNS",
                        "tenant_status": "ACTIVE",
                        "schema_version": "0015_tenant_landing_motion",
                    }
                )
            ]
        )
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([poll_sess])):
            polled = asyncio.run(poll_public_registration_status(reg_token))
        self.assertTrue(polled["ready"])
        self.assertEqual(polled["progress_percent"], 100)
        self.assertEqual(polled["live_url"], "https://alhikma-academy.edu-ye.online")
        self.assertNotIn("admin_password_hash", polled)
        self.assertNotIn("otp_code_hash", polled)

    def test_custom_domain_deduplication_verify_delete_and_redis_cache_invalidation(self) -> None:
        tenant = _fake_tenant_ctx(slug="alhikma-academy", custom_domain=None)
        user = _fake_admin_user()

        # 1. Duplicate custom domain across another tenant returns HTTP 409 Conflict
        dup_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={"id": tenant.tenant_id, "slug": tenant.slug, "custom_domain": None}
                ),
                _ScriptedResult(first_val=(1,)),  # duplicate found
            ]
        )
        with patch(
            "app.modules.onboarding.router.enforce_infrastructure_feature_for_tenant",
            AsyncMock(return_value={"allowed": True}),
        ), patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([dup_sess])):
            with self.assertRaises(HTTPException) as dup_ctx:
                asyncio.run(
                    set_tenant_custom_domain(
                        payload=TenantCustomDomainUpsertRequest(custom_domain="erp.taken.edu.ye"),
                        tenant=tenant,
                        current_user=user,
                    )
                )
        self.assertEqual(dup_ctx.exception.status_code, 409)

        # 2. Verify custom domain updates status to TLS_ACTIVE and immediately invalidates Redis tenant:meta:*
        token = "sec-verify=deadbeef0123456789abcdef01234567"
        ver_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": tenant.tenant_id,
                        "slug": "alhikma-academy",
                        "custom_domain": "erp.alhikma.edu.ye",
                        "custom_domain_verification_token": token,
                    }
                ),
                _ScriptedResult(),  # UPDATE tenants
                _ScriptedResult(),  # INSERT platform_audit_logs
            ]
        )
        deleted_redis_keys: list[str] = []

        async def _fake_redis_delete(key: str):
            deleted_redis_keys.append(key)
            return 1

        with patch(
            "app.modules.onboarding.router.enforce_infrastructure_feature_for_tenant",
            AsyncMock(return_value={"allowed": True}),
        ), patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([ver_sess])), patch(
            "app.modules.onboarding.router.live_lookup_domain_dns_and_tls",
            return_value=([token], "alhikma-academy.edu-ye.online", True, 85),
        ), patch("app.core.tenancy.redis_client.delete", side_effect=_fake_redis_delete), patch(
            "app.core.billing_gate.redis_client.delete", side_effect=_fake_redis_delete
        ):
            ver_res = asyncio.run(verify_tenant_custom_domain(tenant=tenant, current_user=user))

        self.assertEqual(ver_res["custom_domain_status"], "TLS_ACTIVE")
        self.assertTrue(ver_res["ready_for_routing"])
        self.assertIn("tenant:meta:slug:alhikma-academy", deleted_redis_keys)
        self.assertIn("tenant:meta:domain:erp.alhikma.edu.ye", deleted_redis_keys)
        self.assertIn("tenant:slug:alhikma-academy", deleted_redis_keys)
        self.assertIn("tenant:domain:erp.alhikma.edu.ye", deleted_redis_keys)

        # 3. Delete custom domain immediately invalidates Redis tenant:meta:* keys
        deleted_redis_keys.clear()
        del_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": tenant.tenant_id,
                        "slug": "alhikma-academy",
                        "custom_domain": "erp.alhikma.edu.ye",
                    }
                ),
                _ScriptedResult(),
                _ScriptedResult(),
            ]
        )
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([del_sess])), patch(
            "app.core.tenancy.redis_client.delete", side_effect=_fake_redis_delete
        ), patch("app.core.billing_gate.redis_client.delete", side_effect=_fake_redis_delete):
            del_res = asyncio.run(delete_tenant_custom_domain(tenant=tenant, current_user=user))

        self.assertEqual(del_res["removed_custom_domain"], "erp.alhikma.edu.ye")
        self.assertEqual(del_res["custom_domain_status"], "NOT_CONFIGURED")
        self.assertIn("tenant:meta:domain:erp.alhikma.edu.ye", deleted_redis_keys)
        self.assertIn("tenant:meta:slug:alhikma-academy", deleted_redis_keys)

    def test_post_signup_external_db_configure_rotate_and_rollback(self) -> None:
        tenant = _fake_tenant_ctx(slug="alhikma-academy", custom_domain="erp.alhikma.edu.ye")
        user = _fake_admin_user()

        probe_ok = {
            "ok": True,
            "reachable": True,
            "db_host": "pg.alhikma.edu.ye",
            "db_port": 6432,
            "db_name": "tenant_alhikma_ext",
            "db_user": "alhikma_app",
            "db_ssl_mode": "verify-full",
            "has_custom_ca_cert": True,
            "ca_cert_pem": SAMPLE_PEM_CA,
            "pool_size": 10,
            "max_overflow": 10,
            "statement_cache_size": 0,
            "pgbouncer_compatible": True,
            "postgres_version": "PostgreSQL 16.4",
            "postgres_major_version": 16,
            "tls_enforced": True,
            "can_create_table": True,
            "can_create_trigger": True,
            "latency_ms": 14,
        }

        cfg_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": tenant.tenant_id,
                        "slug": tenant.slug,
                        "custom_domain": tenant.custom_domain,
                        "db_provisioning_mode": "MANAGED_CLUSTER",
                        "db_host": "pgbouncer",
                        "db_port": 6432,
                        "db_name": "tenant_alhikma_academy",
                        "db_user": "usr_alhikma_academy",
                        "db_password_encrypted": "enc-managed-pwd",
                        "db_ssl_mode": "prefer",
                        "db_managed_backup_config": None,
                    }
                ),
                _ScriptedResult(),
                _ScriptedResult(),
            ]
        )
        evict_mock = AsyncMock()
        inv_mock = AsyncMock()

        with patch(
            "app.modules.onboarding.router.enforce_infrastructure_feature_for_tenant",
            AsyncMock(return_value={"allowed": True}),
        ), patch(
            "app.modules.onboarding.router.probe_external_postgres_readiness",
            AsyncMock(return_value=probe_ok),
        ), patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([cfg_sess])), patch(
            "app.modules.onboarding.router.evict_tenant_engine", evict_mock
        ), patch("app.modules.onboarding.router.invalidate_tenant_cache", inv_mock):
            cfg_res = asyncio.run(
                configure_tenant_external_db(
                    payload=ExternalPostgresConfigRequest(
                        db_host="pg.alhikma.edu.ye",
                        db_port=6432,
                        db_name="tenant_alhikma_ext",
                        db_user="alhikma_app",
                        db_password="StrongExternalDb#2026",
                        db_ssl_mode="verify-full",
                        ca_cert_pem=SAMPLE_PEM_CA,
                    ),
                    tenant=tenant,
                    current_user=user,
                )
            )
        self.assertEqual(cfg_res["db_hosting_mode"], "EXTERNAL_POSTGRES")
        self.assertTrue(cfg_res["rollback_snapshot_saved"])
        self.assertEqual(cfg_res["statement_cache_size"], 0)
        evict_mock.assert_awaited_once_with(tenant.tenant_id)
        inv_mock.assert_awaited_once_with(tenant.slug, tenant.custom_domain)

        # Rotate credentials
        rot_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": tenant.tenant_id,
                        "slug": tenant.slug,
                        "custom_domain": tenant.custom_domain,
                        "db_provisioning_mode": "EXTERNAL_DEDICATED",
                        "db_host": "pg.alhikma.edu.ye",
                        "db_port": 6432,
                        "db_name": "tenant_alhikma_ext",
                        "db_user": "alhikma_app",
                        "db_ssl_mode": "verify-full",
                        "db_pool_size": 10,
                        "db_max_overflow": 10,
                    }
                ),
                _ScriptedResult(),
                _ScriptedResult(),
            ]
        )
        evict_mock.reset_mock()
        inv_mock.reset_mock()
        with patch(
            "app.modules.onboarding.router.enforce_infrastructure_feature_for_tenant",
            AsyncMock(return_value={"allowed": True}),
        ), patch(
            "app.modules.onboarding.router.probe_external_postgres_readiness",
            AsyncMock(return_value={**probe_ok, "db_user": "alhikma_app_v2"}),
        ), patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([rot_sess])), patch(
            "app.modules.onboarding.router.evict_tenant_engine", evict_mock
        ), patch("app.modules.onboarding.router.invalidate_tenant_cache", inv_mock):
            rot_res = asyncio.run(
                rotate_tenant_external_db_credentials(
                    payload=RotateTenantExternalDbCredentialsRequest(
                        db_user="alhikma_app_v2",
                        db_password="RotatedStrongPassword#2027",
                        ca_cert_pem=SAMPLE_PEM_CA,
                    ),
                    tenant=tenant,
                    current_user=user,
                )
            )
        self.assertEqual(rot_res["db_user"], "alhikma_app_v2")
        self.assertTrue(rot_res["ca_cert_rotated"])
        evict_mock.assert_awaited_once()
        inv_mock.assert_awaited_once()

        # Rollback safely to MANAGED_CLUSTER
        rb_sess = _ScriptedControlSession(
            [
                _ScriptedResult(
                    first_val={
                        "id": tenant.tenant_id,
                        "slug": tenant.slug,
                        "custom_domain": tenant.custom_domain,
                        "db_provisioning_mode": "EXTERNAL_DEDICATED",
                        "db_host": "pg.alhikma.edu.ye",
                        "db_managed_backup_config": {
                            "db_host": "pgbouncer",
                            "db_port": 6432,
                            "db_name": "tenant_alhikma_academy",
                            "db_user": "usr_alhikma_academy",
                            "db_password_encrypted": "enc-managed-pwd",
                            "db_ssl_mode": "prefer",
                        },
                    }
                ),
                _ScriptedResult(),
                _ScriptedResult(),
            ]
        )
        evict_mock.reset_mock()
        inv_mock.reset_mock()
        with patch("app.modules.onboarding.router.ControlSessionLocal", _SessionFactory([rb_sess])), patch(
            "app.modules.onboarding.router.evict_tenant_engine", evict_mock
        ), patch("app.modules.onboarding.router.invalidate_tenant_cache", inv_mock):
            rb_res = asyncio.run(rollback_tenant_external_db_to_managed(tenant=tenant, current_user=user))
        self.assertEqual(rb_res["db_hosting_mode"], "MANAGED_CLUSTER")
        self.assertEqual(rb_res["db_host"], "pgbouncer")
        self.assertTrue(rb_res["restored_from_snapshot"])
        evict_mock.assert_awaited_once()
        inv_mock.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
