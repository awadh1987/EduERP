"""Domain Logic, Security Guardrails & Readiness Probes for Tenant Self-Registration (Phase E10.2).

Covers:
  1. Slug normalization, URL-safety validation & reserved subdomain blocking.
  2. Anti-abuse sliding-window rate limiting & CSPRNG 6-digit OTP verification helpers.
  3. E10.1 SaaS plan entitlement gating (`allow_external_db`, `allow_custom_domain`, `sector_scope`).
  4. External PostgreSQL Server Host security & readiness probe:
       - Strict SSRF guard (loopback, RFC1918 private, link-local, cloud-metadata, CGNAT,
         IPv6 ULA/mapped-IPv4, `.local`/`.internal`, plus DNS-resolved IP verification).
       - Mandatory TLS (`require` or `verify-full`) with optional PEM CA certificate validation.
       - PostgreSQL 16+ version verification, `CREATE TABLE` & `CREATE TRIGGER` privilege checks,
         and PgBouncer transaction-mode compatibility (`statement_cache_size=0`).
  5. Custom Domain strict FQDN validation, platform domain rejection (`edu-ye.online`,
     `*.edu-ye.online`), `_sec-verify.<domain>` TXT + CNAME ownership verification,
     `custom_domain_status` lifecycle (`PENDING_DNS` | `DNS_VERIFIED` | `TLS_ACTIVE` | `FAILED`),
     and initial E10.1 subscription/invoice calculation for self-registered tenants.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Final

import asyncpg
from fastapi import HTTPException, status

from app.core.billing_gate import (
    check_infrastructure_feature_gate,
    resolve_effective_entitlements,
)
from app.core.sector_rules import (
    get_sector_institution_policy,
    merge_effective_enabled_modules,
)
from app.core.tenancy import PGBOUNCER_ASYNC_CONNECT_ARGS, decrypt_secret, encrypt_secret
from app.modules.admin_cms.external_db_and_domains_router import (
    ALLOWED_EXTERNAL_SSL_MODES,
    build_pgbouncer_safe_connect_args,
    validate_pem_ca_certificate,
)
from app.modules.billing.service import (
    DEFAULT_PLATFORM_SELLER_EN,
    DEFAULT_PLATFORM_VAT_NO,
    DEFAULT_VAT_RATE_PERCENT,
    calculate_vat_invoice_totals,
    compute_billing_period_end,
    generate_invoice_qr_verification_digest,
    generate_saas_invoice_number,
)

# ------------------------------------------------------------------
# Constants & Canonical Lists
# ------------------------------------------------------------------
DEFAULT_PLATFORM_BASE_DOMAIN: Final[str] = "edu-ye.online"
LATEST_TENANT_SCHEMA_VERSION: Final[str] = "0035_biometrics_attendance_deprivation_and_payroll_sync"

REGISTRATION_OTP_TTL_MINUTES: Final[int] = 15
REGISTRATION_OTP_MAX_ATTEMPTS: Final[int] = 5
REGISTRATION_RATE_LIMIT_MAX: Final[int] = 5
REGISTRATION_RATE_WINDOW_SECONDS: Final[int] = 15 * 60
VERIFY_RATE_LIMIT_MAX: Final[int] = 10
VERIFY_RATE_WINDOW_SECONDS: Final[int] = 15 * 60

MIN_POSTGRES_MAJOR_VERSION: Final[int] = 16
MIN_POSTGRES_VERSION_NUM: Final[int] = 160000

ALLOWED_SECTORS: Final[frozenset[str]] = frozenset({"PRIVATE", "PUBLIC", "NON_PROFIT"})
CANONICAL_INSTITUTION_TYPES: Final[tuple[str, ...]] = (
    "K12_SCHOOL",
    "COLLEGE_UNIVERSITY",
    "MULTI_CAMPUS_GROUP",
    "TRAINING_INSTITUTE",
    "KINDERGARTEN_NURSERY",
)
LEGACY_INSTITUTION_TYPE_ALIASES: Final[dict[str, str]] = {
    "K12": "K12_SCHOOL",
    "COLLEGE": "COLLEGE_UNIVERSITY",
    "MULTI_CAMPUS": "MULTI_CAMPUS_GROUP",
}
ALLOWED_INSTITUTION_TYPES: Final[frozenset[str]] = frozenset(
    {
        *CANONICAL_INSTITUTION_TYPES,
        *LEGACY_INSTITUTION_TYPE_ALIASES.keys(),
    }
)
INSTITUTION_TYPES_CATALOG: Final[tuple[dict[str, Any], ...]] = (
    {
        "code": "K12_SCHOOL",
        "legacy_code": "K12",
        "label_ar": "مدرسة تعليم عام (K-12)",
        "label_en": "K-12 School",
        "description_ar": "مدارس التعليم الأساسي والثانوي (الابتدائية، الإعدادية، الثانوية)",
        "description_en": "Primary, middle, and high schools with grades and sections",
        "example_name_ar": "مدارس الأمل الدولية",
        "example_name_en": "Al-Amal International School",
        "example_slug": "alamal-school",
        "icon": "school",
    },
    {
        "code": "COLLEGE_UNIVERSITY",
        "legacy_code": "COLLEGE",
        "label_ar": "كلية أو جامعة",
        "label_en": "College / University",
        "description_ar": "جامعات وكليات أكاديمية وتخصصات جامعية وساعات معتمدة",
        "description_en": "Higher education colleges, faculties, majors, and academic credits",
        "example_name_ar": "جامعة المستقبل الأهلية",
        "example_name_en": "Al-Mustaqbal University",
        "example_slug": "mustaqbal-uni",
        "icon": "university",
    },
    {
        "code": "MULTI_CAMPUS_GROUP",
        "legacy_code": "MULTI_CAMPUS",
        "label_ar": "مجموعة تعليمية متعددة الفروع",
        "label_en": "Multi-Campus Educational Group",
        "description_ar": "شبكة مدارس أو فروع تعليمية متعددة بإدارة مركزية موحدة",
        "description_en": "Multi-branch educational group with unified central governance",
        "example_name_ar": "مجموعة الرواد التعليمية",
        "example_name_en": "Al-Ruwad Educational Group",
        "example_slug": "alruwad-group",
        "icon": "campuses",
    },
    {
        "code": "TRAINING_INSTITUTE",
        "legacy_code": None,
        "label_ar": "معهد تدريبي أو مهني",
        "label_en": "Training Institute",
        "description_ar": "معاهد اللغات، التدريب التقني والمهني، والبرامج والدبلومات",
        "description_en": "Vocational, language, and professional training centers & bootcamps",
        "example_name_ar": "معهد الإبداع للتدريب التقني",
        "example_name_en": "Ibdaa Technical Training Institute",
        "example_slug": "ibdaa-institute",
        "icon": "institute",
    },
    {
        "code": "KINDERGARTEN_NURSERY",
        "legacy_code": None,
        "label_ar": "روضة أطفال أو حضانة",
        "label_en": "Kindergarten / Nursery",
        "description_ar": "رياض الأطفال والتمهيدي ورعاية الطفولة المبكرة",
        "description_en": "Early childhood education, preschool, kindergarten, and nursery",
        "example_name_ar": "روضة براعم المستقبل",
        "example_name_en": "Future Buds Kindergarten",
        "example_slug": "future-buds-kg",
        "icon": "kindergarten",
    },
)


def get_institution_types_catalog() -> list[dict[str, Any]]:
    """Returns bilingual AR/EN metadata for all supported educational institution types."""
    return [dict(item) for item in INSTITUTION_TYPES_CATALOG]


ALLOWED_DB_HOSTING_MODES: Final[frozenset[str]] = frozenset({"MANAGED_CLUSTER", "EXTERNAL_POSTGRES"})
CUSTOM_DOMAIN_STATUSES: Final[frozenset[str]] = frozenset(
    {"NOT_CONFIGURED", "PENDING_DNS", "DNS_VERIFIED", "TLS_ACTIVE", "FAILED"}
)

RESERVED_SLUGS: Final[frozenset[str]] = frozenset(
    {
        "www",
        "api",
        "meet",
        "admin",
        "mail",
        "static",
        "cdn",
        "app",
        "auth",
        "billing",
        "blog",
        "cloud",
        "cname",
        "control",
        "dashboard",
        "db",
        "demo",
        "dev",
        "dns",
        "docs",
        "edge",
        "email",
        "erp",
        "files",
        "ftp",
        "gateway",
        "help",
        "imap",
        "internal",
        "localhost",
        "login",
        "media",
        "ministry",
        "mx",
        "ns",
        "ns1",
        "ns2",
        "onboarding",
        "platform",
        "pop",
        "portal",
        "prod",
        "public",
        "register",
        "root",
        "signup",
        "smtp",
        "sso",
        "stage",
        "staging",
        "status",
        "super-admin",
        "superadmin",
        "support",
        "system",
        "tenant",
        "test",
        "webmail",
        "ws",
        "wss",
    }
)

_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$")
_DB_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{1,99}$")
_FQDN_RE = re.compile(
    r"^(?=.{4,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$"
)
_TLD_RE = re.compile(r"^[a-z]{2,63}$")
_PG_VERSION_RE = re.compile(r"(?:PostgreSQL\s+)?(\d+)(?:\.\d+)?", re.IGNORECASE)

_BLOCKED_EXACT_HOSTS: Final[frozenset[str]] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
        "169.254.169.254",
        "fd00:ec2::254",
    }
)
_BLOCKED_HOST_SUFFIXES: Final[tuple[str, ...]] = (
    ".local",
    ".localhost",
    ".internal",
    ".localdomain",
    ".home.arpa",
)
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_CLOUD_METADATA_NETWORKS = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fd00:ec2::/32"),
)


def get_platform_base_domain(base_domain: str | None = None) -> str:
    """Returns canonical platform base domain (`edu-ye.online` by default)."""
    if base_domain and base_domain.strip():
        return base_domain.strip().lower().strip(".")
    env_val = (os.getenv("BASE_DOMAIN") or "").strip().lower().strip(".")
    if env_val and env_val != "erpdomain.com":
        return env_val
    return DEFAULT_PLATFORM_BASE_DOMAIN


def build_tenant_live_url(slug: str, *, base_domain: str | None = None) -> str:
    """Returns the canonical HTTPS URL for a provisioned school tenant."""
    clean_slug = slug.strip().lower()
    domain = get_platform_base_domain(base_domain)
    return f"https://{clean_slug}.{domain}"


# ------------------------------------------------------------------
# 1. Slug Validation & Reserved Subdomain Enforcement
# ------------------------------------------------------------------
def validate_and_normalize_slug(raw_slug: str) -> str:
    """Validates URL-safe tenant slug format and rejects reserved platform subdomains."""
    slug = (raw_slug or "").strip().lower()
    if len(slug) < 3 or len(slug) > 63:
        raise ValueError("Slug must be between 3 and 63 characters.")
    if slug.startswith("xn--") or "--" in slug:
        raise ValueError("Slug cannot contain punycode prefixes or consecutive hyphens.")
    if not _SLUG_RE.match(slug):
        raise ValueError(
            "Slug must contain only lowercase letters, numbers, and single hyphens, "
            "starting and ending with an alphanumeric character."
        )
    if slug in RESERVED_SLUGS:
        raise ValueError(f"Slug '{slug}' is reserved for School Education Cloud platform services.")
    return slug


def evaluate_slug_availability(
    raw_slug: str,
    *,
    existing_slugs: set[str] | frozenset[str] | None = None,
    base_domain: str | None = None,
) -> dict[str, Any]:
    """Pure evaluator returning availability, reason code, and preview URL for a candidate slug."""
    cleaned = (raw_slug or "").strip().lower()
    if cleaned in RESERVED_SLUGS:
        return {
            "slug": cleaned,
            "available": False,
            "reason": "RESERVED_SLUG",
            "message_en": f"Subdomain '{cleaned}' is reserved and cannot be registered.",
            "message_ar": f"النطاق الفرعي '{cleaned}' محجوز لخدمات المنصة ولا يمكن تسجيله.",
            "suggested_url": None,
        }
    try:
        normalized = validate_and_normalize_slug(cleaned)
    except ValueError as exc:
        return {
            "slug": cleaned,
            "available": False,
            "reason": "INVALID_SLUG_FORMAT",
            "message_en": str(exc),
            "message_ar": "صيغة النطاق الفرعي غير صالحة. يجب استخدام أحرف إنجليزية صغيرة وأرقام وشرطات فقط (3-63 حرفاً).",
            "suggested_url": None,
        }

    taken = {s.strip().lower() for s in (existing_slugs or set())}
    if normalized in taken:
        return {
            "slug": normalized,
            "available": False,
            "reason": "ALREADY_TAKEN",
            "message_en": f"Subdomain '{normalized}' is already registered by another school.",
            "message_ar": f"النطاق الفرعي '{normalized}' مستخدم بالفعل من قِبل مؤسسة تعليمية أخرى.",
            "suggested_url": None,
        }

    return {
        "slug": normalized,
        "available": True,
        "reason": "AVAILABLE",
        "message_en": "Subdomain is available for registration.",
        "message_ar": "النطاق الفرعي متاح للتسجيل.",
        "suggested_url": build_tenant_live_url(normalized, base_domain=base_domain),
    }


# ------------------------------------------------------------------
# 2. Anti-Abuse Rate Limiter & OTP Verification
# ------------------------------------------------------------------
class OnboardingRateLimiter:
    """Sliding-window anti-abuse rate limiter for public self-registration & OTP verification."""

    def __init__(
        self,
        *,
        max_requests: int = REGISTRATION_RATE_LIMIT_MAX,
        window_seconds: int = REGISTRATION_RATE_WINDOW_SECONDS,
    ) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self._buckets: dict[str, list[float]] = defaultdict(list)

    def check_and_record(
        self,
        key: str,
        *,
        now_ts: float | None = None,
    ) -> tuple[bool, int, int]:
        """Returns `(allowed, remaining_requests, retry_after_seconds)`."""
        now = time.time() if now_ts is None else float(now_ts)
        cutoff = now - self.window_seconds
        normalized_key = key.strip().lower()
        hits = [ts for ts in self._buckets[normalized_key] if ts > cutoff]
        if len(hits) >= self.max_requests:
            self._buckets[normalized_key] = hits
            retry_after = max(1, int(self.window_seconds - (now - hits[0])))
            return False, 0, retry_after
        hits.append(now)
        self._buckets[normalized_key] = hits
        return True, max(0, self.max_requests - len(hits)), 0

    def reset(self) -> None:
        self._buckets.clear()


def hash_onboarding_otp(raw_otp: str) -> str:
    """Returns deterministic SHA-256 hex digest of an onboarding OTP code."""
    return hashlib.sha256((raw_otp or "").strip().encode("utf-8")).hexdigest()


def generate_registration_token() -> str:
    """Generates a CSPRNG registration token without issuing an OTP code."""
    return f"reg_{secrets.token_urlsafe(32)}"


def generate_registration_secrets() -> tuple[str, str, str]:
    """Generates `(registration_token, raw_otp_6_digits, otp_code_hash)` using CSPRNG."""
    registration_token = generate_registration_token()
    raw_otp = f"{secrets.randbelow(1_000_000):06d}"
    return registration_token, raw_otp, hash_onboarding_otp(raw_otp)


def verify_otp_submission(
    *,
    submitted_otp: str,
    expected_otp_hash: str,
    expires_at: datetime,
    attempts: int,
    max_attempts: int = REGISTRATION_OTP_MAX_ATTEMPTS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validates OTP expiry, attempt limit, and constant-time SHA-256 hash match."""
    ts_now = now or datetime.now(timezone.utc)
    if ts_now.tzinfo is None:
        ts_now = ts_now.replace(tzinfo=timezone.utc)
    exp = expires_at if expires_at.tzinfo is not None else expires_at.replace(tzinfo=timezone.utc)

    if int(attempts) >= int(max_attempts):
        return {
            "valid": False,
            "reason": "MAX_ATTEMPTS_EXCEEDED",
            "status_code": status.HTTP_429_TOO_MANY_REQUESTS,
            "message_en": "Maximum OTP verification attempts exceeded. Please submit a new registration.",
            "message_ar": "تم تجاوز الحد الأقصى لمحاولات التحقق من الرمز. يرجى إعادة التسجيل.",
        }

    if ts_now > exp:
        return {
            "valid": False,
            "reason": "OTP_EXPIRED",
            "status_code": status.HTTP_410_GONE,
            "message_en": "Verification code has expired. Please restart registration to receive a new code.",
            "message_ar": "انتهت صلاحية رمز التحقق. يرجى إعادة التسجيل للحصول على رمز جديد.",
        }

    cleaned = (submitted_otp or "").strip()
    if not cleaned.isdigit() or len(cleaned) != 6:
        return {
            "valid": False,
            "reason": "INVALID_OTP_FORMAT",
            "status_code": status.HTTP_400_BAD_REQUEST,
            "message_en": "Verification code must be a 6-digit numeric OTP.",
            "message_ar": "يجب أن يتكون رمز التحقق من 6 أرقام.",
        }

    candidate_hash = hash_onboarding_otp(cleaned)
    if not hmac.compare_digest(candidate_hash, expected_otp_hash.strip()):
        remaining = max(0, int(max_attempts) - (int(attempts) + 1))
        return {
            "valid": False,
            "reason": "OTP_MISMATCH",
            "status_code": status.HTTP_400_BAD_REQUEST,
            "remaining_attempts": remaining,
            "message_en": f"Invalid verification code. {remaining} attempt(s) remaining.",
            "message_ar": f"رمز التحقق غير صحيح. المحاولات المتبقية: {remaining}.",
        }

    return {
        "valid": True,
        "reason": "VERIFIED",
        "status_code": status.HTTP_200_OK,
        "message_en": "Email verification succeeded. School workspace provisioning has started.",
        "message_ar": "تم التحقق من البريد الإلكتروني بنجاح. بدأ الآن تجهيز مساحة عمل المدرسة.",
    }


def build_bilingual_onboarding_otp_notification(
    *,
    school_name_en: str,
    school_name_ar: str,
    slug: str,
    raw_otp: str,
    expires_minutes: int = REGISTRATION_OTP_TTL_MINUTES,
    base_domain: str | None = None,
) -> dict[str, str]:
    """Constructs bilingual Arabic/English OTP verification email for `notification_outbox`."""
    preview_url = build_tenant_live_url(slug, base_domain=base_domain)
    subject = (
        f"[School Education Cloud] Verify {school_name_en} ({raw_otp}) | "
        f"تأكيد تسجيل {school_name_ar}"
    )[:255]
    body_ar = (
        f"مرحباً بكم في سحابة التعليم المدرسي (School Education Cloud)!\n"
        f"رمز التحقق لتفعيل تسجيل مدرسة ({school_name_ar}) على النطاق ({preview_url}) هو:\n"
        f"رمز التحقق: {raw_otp}\n"
        f"هذا الرمز صالح لمدة {expires_minutes} دقيقة فقط."
    )
    body_en = (
        f"Welcome to School Education Cloud!\n"
        f"Your verification code to activate {school_name_en} ({preview_url}) is:\n"
        f"Verification Code: {raw_otp}\n"
        f"This code expires in {expires_minutes} minutes."
    )
    return {
        "channel": "EMAIL",
        "subject": subject,
        "body_ar": body_ar,
        "body_en": body_en,
        "body": f"{body_ar}\n\n---\n\n{body_en}",
    }


# ------------------------------------------------------------------
# 3. E10.1 Plan Gating for Self-Registration
# ------------------------------------------------------------------
def validate_onboarding_plan_gates(
    *,
    plan: dict[str, Any],
    institution_sector: str,
    db_hosting_mode: str,
    custom_domain: str | None = None,
) -> dict[str, Any]:
    """Enforces E10.1 SaaS plan entitlements (`sector_scope`, `allow_external_db`, `allow_custom_domain`)."""
    sector = (institution_sector or "").strip().upper()
    if sector not in ALLOWED_SECTORS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported institution sector '{institution_sector}'. "
                "Expected PRIVATE, PUBLIC, or NON_PROFIT."
            ),
        )

    plan_scope = str(plan.get("sector_scope") or "BOTH").strip().upper()
    if plan_scope not in {"BOTH", "ALL"} and plan_scope != sector:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Plan '{plan.get('code')}' is restricted to '{plan_scope}' institutions "
                f"and cannot be selected for '{sector}' registration."
            ),
        )

    hosting = (db_hosting_mode or "MANAGED_CLUSTER").strip().upper()
    if hosting not in ALLOWED_DB_HOSTING_MODES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported db_hosting_mode '{db_hosting_mode}'. Expected MANAGED_CLUSTER or EXTERNAL_POSTGRES.",
        )

    entitlements = resolve_effective_entitlements(
        tenant_id="00000000-0000-0000-0000-000000000000",
        plan=plan,
        subscription={
            "id": None,
            "plan_code": plan.get("code"),
            "status": "TRIALING" if int(plan.get("trial_days") or 0) > 0 else "ACTIVE",
            "custom_overrides_json": {},
        },
    )

    if hosting == "EXTERNAL_POSTGRES":
        check_infrastructure_feature_gate(entitlements, "allow_external_db")

    if custom_domain and custom_domain.strip():
        check_infrastructure_feature_gate(entitlements, "allow_custom_domain")

    return {
        "allowed": True,
        "plan_code": entitlements.plan_code,
        "allow_external_db": entitlements.allow_external_db,
        "allow_custom_domain": entitlements.allow_custom_domain,
        "hide_platform_branding": entitlements.hide_platform_branding,
    }


# ------------------------------------------------------------------
# 4. External PostgreSQL Security, SSRF & PG16+ Readiness Probe
# ------------------------------------------------------------------
def _is_ssrf_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Returns True if IP is loopback, private, link-local, metadata, CGNAT, multicast, or reserved."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    if (
        ip_obj.is_loopback
        or ip_obj.is_private
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
        or ip_obj.is_reserved
    ):
        return True

    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        return True

    for net in _CLOUD_METADATA_NETWORKS:
        if ip_obj.version == net.version and ip_obj in net:
            return True

    return False


def validate_external_postgres_host_ssrf(
    db_host: str,
    *,
    resolve_dns: bool = False,
    dns_resolver: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    """Blocks private, loopback, link-local, CGNAT, and cloud-metadata hosts/IPs (including DNS resolution)."""
    host = (db_host or "").strip().lower().strip("[]").rstrip(".")
    if not host or any(ch in host for ch in (" ", "\t", "\r", "\n", "/", "@", "?", "#", "\\", ":")):
        # Allow raw IPv6 literals only when strictly valid IPv6 (which will be checked below)
        raw_ipv6 = (db_host or "").strip().strip("[]")
        try:
            ip_v6 = ipaddress.ip_address(raw_ipv6)
            if _is_ssrf_blocked_ip(ip_v6):
                raise ValueError(
                    f"SSRF protection blocked private, loopback, link-local, or metadata IP '{raw_ipv6}'."
                )
            return {"host": str(ip_v6), "resolved_ips": [str(ip_v6)], "is_ip_literal": True}
        except ValueError as exc:
            if "SSRF protection blocked" in str(exc):
                raise
            raise ValueError(
                "Database host must be a valid public hostname or IP address without URI characters."
            ) from exc

    if host in _BLOCKED_EXACT_HOSTS or any(host.endswith(sfx) for sfx in _BLOCKED_HOST_SUFFIXES):
        raise ValueError(f"SSRF protection blocked internal, loopback, or cloud-metadata host '{host}'.")

    # Check literal IPv4 / IPv6
    try:
        ip_literal = ipaddress.ip_address(host)
        if _is_ssrf_blocked_ip(ip_literal):
            raise ValueError(
                f"SSRF protection blocked private, loopback, link-local, or cloud-metadata IP '{host}'."
            )
        return {"host": str(ip_literal), "resolved_ips": [str(ip_literal)], "is_ip_literal": True}
    except ValueError as exc:
        if "SSRF protection blocked" in str(exc):
            raise

    # Validate FQDN structure for non-IP hostnames
    if not _FQDN_RE.match(host):
        raise ValueError(f"External PostgreSQL host '{host}' must be a valid public FQDN or public IP.")

    resolved_ips: list[str] = []
    if resolve_dns:
        try:
            if dns_resolver is not None:
                raw_ips = dns_resolver(host)
            else:
                addrinfos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
                raw_ips = list({info[4][0] for info in addrinfos if info and info[4]})
        except OSError as exc:
            raise ValueError(f"Unable to resolve external PostgreSQL host '{host}': {exc}") from exc

        if not raw_ips:
            raise ValueError(f"External PostgreSQL host '{host}' did not resolve to any IP address.")

        for raw_ip in raw_ips:
            ip_obj = ipaddress.ip_address(str(raw_ip).split("%")[0])
            if _is_ssrf_blocked_ip(ip_obj):
                raise ValueError(
                    f"SSRF protection blocked external PostgreSQL host '{host}' because it resolves to "
                    f"disallowed private/loopback/link-local/metadata IP '{ip_obj}'."
                )
            resolved_ips.append(str(ip_obj))

    return {"host": host, "resolved_ips": resolved_ips, "is_ip_literal": False}


def validate_external_postgres_config(
    *,
    db_host: str,
    db_port: int = 5432,
    db_name: str,
    db_user: str,
    db_password: str,
    db_ssl_mode: str = "require",
    ca_cert_pem: str | None = None,
    pool_size: int = 10,
    max_overflow: int = 10,
    statement_cache_size: int = 0,
    resolve_dns: bool = False,
    dns_resolver: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    """Validates external PostgreSQL config: SSRF, strict TLS (`require`/`verify-full`), CA PEM, PgBouncer."""
    host_info = validate_external_postgres_host_ssrf(
        db_host,
        resolve_dns=resolve_dns,
        dns_resolver=dns_resolver,
    )

    if not isinstance(db_port, int) or db_port < 1 or db_port > 65535:
        raise ValueError("Database port must be an integer between 1 and 65535.")

    cleaned_db = (db_name or "").strip()
    if not _DB_IDENT_RE.match(cleaned_db):
        raise ValueError("Database name must be 2-100 safe identifier characters.")

    cleaned_user = (db_user or "").strip()
    if not _DB_IDENT_RE.match(cleaned_user):
        raise ValueError("Database username must be 2-100 safe identifier characters.")

    if not isinstance(db_password, str) or len(db_password) < 6 or len(db_password) > 256:
        raise ValueError("Database password must be between 6 and 256 characters.")

    ssl_mode = (db_ssl_mode or "").strip().lower()
    if ssl_mode not in ALLOWED_EXTERNAL_SSL_MODES:
        raise ValueError(
            "External PostgreSQL requires strict TLS mode: 'require' or 'verify-full'."
        )

    validated_ca = validate_pem_ca_certificate(ca_cert_pem)

    if statement_cache_size != 0:
        raise ValueError(
            "PgBouncer transaction-mode compatibility requires statement_cache_size=0."
        )

    if not isinstance(pool_size, int) or pool_size < 2 or pool_size > 50:
        raise ValueError("pool_size must be between 2 and 50.")
    if not isinstance(max_overflow, int) or max_overflow < 0 or max_overflow > 50:
        raise ValueError("max_overflow must be between 0 and 50.")

    # Verify connect_args construction (raises if CA cert fails ssl context validation when verify-full)
    connect_args = build_pgbouncer_safe_connect_args(
        ssl_mode=ssl_mode,
        ca_cert_pem=validated_ca,
        statement_cache_size=0,
    )

    return {
        "db_host": host_info["host"],
        "resolved_ips": host_info["resolved_ips"],
        "db_port": db_port,
        "db_name": cleaned_db,
        "db_user": cleaned_user,
        "db_ssl_mode": ssl_mode,
        "has_custom_ca_cert": bool(validated_ca),
        "ca_cert_pem": validated_ca,
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "statement_cache_size": 0,
        "pgbouncer_compatible": (
            connect_args.get("statement_cache_size") == 0
            and connect_args.get("prepared_statement_cache_size") == 0
        ),
    }


def parse_postgres_major_version(version_str: str | None, version_num: int | str | None = None) -> int:
    """Extracts PostgreSQL major version integer (e.g., 16 from `PostgreSQL 16.4 ...` or `160004`)."""
    if version_num is not None:
        try:
            num = int(str(version_num).strip())
            if num >= 100000:
                return num // 10000
        except (TypeError, ValueError):
            pass

    if version_str:
        match = _PG_VERSION_RE.search(version_str.strip())
        if match:
            return int(match.group(1))
    raise ValueError(f"Unable to parse PostgreSQL server version from '{version_str}'.")


def evaluate_external_postgres_readiness_result(
    *,
    pg_version_str: str,
    pg_version_num: int | str | None = None,
    can_create_table: bool,
    can_create_trigger: bool,
    tls_active: bool,
    statement_cache_size: int = 0,
    latency_ms: int = 1,
) -> dict[str, Any]:
    """Validates live PostgreSQL 16+, TLS active, CREATE TABLE/TRIGGER, and PgBouncer readiness."""
    if not tls_active:
        raise ValueError("External PostgreSQL server did not negotiate an active TLS connection.")

    major = parse_postgres_major_version(pg_version_str, pg_version_num)
    if major < MIN_POSTGRES_MAJOR_VERSION:
        raise ValueError(
            f"External PostgreSQL version {major} is unsupported. PostgreSQL {MIN_POSTGRES_MAJOR_VERSION}+ is required."
        )

    if not can_create_table:
        raise ValueError("External PostgreSQL user lacks CREATE TABLE permission on target schema.")

    if not can_create_trigger:
        raise ValueError("External PostgreSQL user lacks CREATE TRIGGER permission on target schema.")

    if statement_cache_size != 0:
        raise ValueError("PgBouncer transaction-mode compatibility requires statement_cache_size=0.")

    return {
        "ok": True,
        "reachable": True,
        "latency_ms": max(1, int(latency_ms)),
        "postgres_version": pg_version_str,
        "postgres_major_version": major,
        "tls_enforced": True,
        "can_create_table": True,
        "can_create_trigger": True,
        "pgbouncer_compatible": True,
        "statement_cache_size": 0,
    }


async def probe_external_postgres_readiness(
    *,
    db_host: str,
    db_port: int = 5432,
    db_name: str,
    db_user: str,
    db_password: str,
    db_ssl_mode: str = "require",
    ca_cert_pem: str | None = None,
    pool_size: int = 10,
    max_overflow: int = 10,
    statement_cache_size: int = 0,
    timeout_seconds: float = 8.0,
    resolve_dns: bool = True,
    dns_resolver: Callable[[str], list[str]] | None = None,
    asyncpg_connect: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Full security & readiness probe for an external PostgreSQL 16+ host.

    Checks:
      1. SSRF host + resolved-IP blocking.
      2. Strict TLS (`require` or `verify-full`) + optional CA PEM certificate.
      3. PgBouncer transaction-pooling compatibility (`statement_cache_size=0`).
      4. PostgreSQL 16+ server version.
      5. `CREATE TABLE` and `CREATE TRIGGER` permissions via rolled-back DDL probe transaction.
    """
    validated = validate_external_postgres_config(
        db_host=db_host,
        db_port=db_port,
        db_name=db_name,
        db_user=db_user,
        db_password=db_password,
        db_ssl_mode=db_ssl_mode,
        ca_cert_pem=ca_cert_pem,
        pool_size=pool_size,
        max_overflow=max_overflow,
        statement_cache_size=statement_cache_size,
        resolve_dns=resolve_dns,
        dns_resolver=dns_resolver,
    )

    connect_args = build_pgbouncer_safe_connect_args(
        ssl_mode=validated["db_ssl_mode"],
        ca_cert_pem=validated["ca_cert_pem"],
        statement_cache_size=0,
    )
    connector = asyncpg_connect or asyncpg.connect

    started = time.perf_counter()
    conn = await connector(
        host=validated["db_host"],
        port=validated["db_port"],
        database=validated["db_name"],
        user=validated["db_user"],
        password=db_password,
        ssl=connect_args["ssl"],
        statement_cache_size=0,
        timeout=timeout_seconds,
    )
    try:
        pg_version_str = str(await conn.fetchval("SELECT version()") or "")
        pg_version_num = await conn.fetchval("SHOW server_version_num")

        # Verify TLS is genuinely active on the backend socket
        try:
            ssl_flag = await conn.fetchval(
                "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
            )
            tls_active = bool(ssl_flag) if ssl_flag is not None else bool(connect_args.get("ssl"))
        except Exception:
            tls_active = bool(connect_args.get("ssl"))

        # Verify PgBouncer transaction-mode parameterized execution with statement_cache_size=0
        pgbouncer_ping = await conn.fetchval("SELECT $1::int", 1)
        if int(pgbouncer_ping or 0) != 1:
            raise ValueError("PgBouncer parameterized query probe failed.")

        # Verify CREATE TABLE and CREATE TRIGGER inside a rolled-back transaction (leaves zero artifacts)
        can_create_table = False
        can_create_trigger = False
        probe_suffix = secrets.token_hex(6)
        probe_table = f"_sec_probe_tbl_{probe_suffix}"
        probe_fn = f"_sec_probe_fn_{probe_suffix}"
        probe_trg = f"_sec_probe_trg_{probe_suffix}"

        tx = conn.transaction()
        await tx.start()
        try:
            await conn.execute(
                f"CREATE TABLE {probe_table} (id INT PRIMARY KEY, probe_ts TIMESTAMPTZ DEFAULT NOW())"
            )
            can_create_table = True

            await conn.execute(
                f"CREATE FUNCTION {probe_fn}() RETURNS TRIGGER AS $$ BEGIN RETURN NEW; END; $$ LANGUAGE plpgsql"
            )
            await conn.execute(
                f"CREATE TRIGGER {probe_trg} BEFORE INSERT ON {probe_table} "
                f"FOR EACH ROW EXECUTE FUNCTION {probe_fn}()"
            )
            can_create_trigger = True
        finally:
            await tx.rollback()

        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        readiness = evaluate_external_postgres_readiness_result(
            pg_version_str=pg_version_str,
            pg_version_num=pg_version_num,
            can_create_table=can_create_table,
            can_create_trigger=can_create_trigger,
            tls_active=tls_active,
            statement_cache_size=0,
            latency_ms=latency_ms,
        )
        return {
            **validated,
            **readiness,
            "ca_cert_pem": validated["ca_cert_pem"],
        }
    finally:
        await conn.close()


def encrypt_external_db_config_bundle(
    *,
    db_host: str,
    db_port: int,
    db_name: str,
    db_user: str,
    db_password: str,
    db_ssl_mode: str,
    ca_cert_pem: str | None = None,
    pool_size: int = 10,
    max_overflow: int = 10,
) -> str:
    """Encrypts validated external DB credentials JSON with `DB_ENCRYPTION_KEY`/`TENANT_DB_ENCRYPTION_KEY`."""
    payload = {
        "db_host": db_host,
        "db_port": int(db_port),
        "db_name": db_name,
        "db_user": db_user,
        "db_password": db_password,
        "db_ssl_mode": db_ssl_mode,
        "ca_cert_pem": ca_cert_pem,
        "pool_size": int(pool_size),
        "max_overflow": int(max_overflow),
        "statement_cache_size": 0,
    }
    return encrypt_secret(json.dumps(payload))


def decrypt_external_db_config_bundle(token: str) -> dict[str, Any]:
    """Decrypts an encrypted external DB config bundle."""
    raw = decrypt_secret(token)
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Corrupted encrypted external DB configuration payload.")
    return parsed


# ------------------------------------------------------------------
# 5. Custom Domain Validation, Ownership Token & DNS/TLS Verification
# ------------------------------------------------------------------
def validate_custom_domain_strict(
    domain: str,
    *,
    base_domain: str | None = None,
) -> str:
    """Strict FQDN validator rejecting platform domains (`edu-ye.online`), localhost, and IPs."""
    cleaned = (domain or "").strip().lower().rstrip(".")
    if not cleaned:
        raise ValueError("Custom domain cannot be empty.")
    if any(tok in cleaned for tok in ("://", "/", ":", "?", "#", "@", " ", "\t", "\r", "\n", "*")):
        raise ValueError(
            "Custom domain must be a bare FQDN without scheme, port, wildcard, path, or whitespace."
        )

    # Reject IP literals (IPv4 & IPv6)
    try:
        ipaddress.ip_address(cleaned.strip("[]"))
        raise ValueError("IP addresses are not permitted as custom domains.")
    except ValueError as exc:
        if "IP addresses are not permitted" in str(exc):
            raise

    if cleaned in _BLOCKED_EXACT_HOSTS or any(
        cleaned.endswith(sfx) for sfx in _BLOCKED_HOST_SUFFIXES
    ):
        raise ValueError("Localhost and internal hostnames cannot be registered as custom domains.")

    if not _FQDN_RE.match(cleaned):
        raise ValueError(
            "Invalid FQDN format for custom domain (example: erp.schoolname.edu.ye)."
        )

    tld = cleaned.rsplit(".", 1)[-1]
    if not _TLD_RE.match(tld):
        raise ValueError("Custom domain must end with a valid top-level domain.")

    # Reject platform domains (`edu-ye.online`, `*.edu-ye.online`, plus configured BASE_DOMAIN)
    protected_bases = {DEFAULT_PLATFORM_BASE_DOMAIN, get_platform_base_domain(base_domain)}
    env_base = (os.getenv("BASE_DOMAIN") or "").strip().lower().strip(".")
    if env_base:
        protected_bases.add(env_base)

    for pbase in protected_bases:
        if cleaned == pbase or cleaned.endswith(f".{pbase}"):
            raise ValueError(
                f"Platform domain '{pbase}' and its subdomains cannot be registered as a custom domain."
            )

    return cleaned


def generate_domain_verification_token() -> str:
    """Generates a cryptographically random per-tenant DNS TXT verification token."""
    return f"sec-verify={secrets.token_hex(16)}"


def build_custom_domain_dns_instructions(
    *,
    custom_domain: str,
    slug: str,
    verification_token: str,
    base_domain: str | None = None,
) -> dict[str, Any]:
    """Builds per-tenant `_sec-verify.<domain>` TXT + `CNAME` DNS onboarding instructions."""
    normalized_domain = validate_custom_domain_strict(custom_domain, base_domain=base_domain)
    clean_slug = slug.strip().lower()
    pbase = get_platform_base_domain(base_domain)
    primary_cname = f"{clean_slug}.{pbase}"
    txt_host = f"_sec-verify.{normalized_domain}"

    return {
        "custom_domain": normalized_domain,
        "txt_record": {
            "type": "TXT",
            "host": txt_host,
            "value": verification_token,
            "ttl": 300,
        },
        "cname_record": {
            "type": "CNAME",
            "host": normalized_domain,
            "target": primary_cname,
            "accepted_targets": [primary_cname, pbase, f"cname.{pbase}"],
            "ttl": 300,
        },
        "instructions_en": (
            f"1) Add a TXT record at '{txt_host}' with value '{verification_token}'. "
            f"2) Add a CNAME record pointing '{normalized_domain}' to '{primary_cname}' (or '{pbase}'). "
            f"3) Trigger DNS verification once records propagate."
        ),
        "instructions_ar": (
            f"1) أضف سجل TXT على '{txt_host}' بالقيمة '{verification_token}'. "
            f"2) أضف سجل CNAME يوجّه '{normalized_domain}' إلى '{primary_cname}' (أو '{pbase}'). "
            f"3) اضغط على التحقق من النطاق بعد انتشار سجلات DNS."
        ),
    }


def evaluate_custom_domain_verification(
    *,
    custom_domain: str,
    slug: str,
    expected_txt_token: str,
    observed_txt_records: list[str] | tuple[str, ...] | None = None,
    observed_cname: str | None = None,
    tls_valid: bool = False,
    tls_expires_days: int | None = None,
    base_domain: str | None = None,
) -> dict[str, Any]:
    """Evaluates TXT ownership, CNAME routing target, and TLS readiness for a custom domain."""
    normalized_domain = validate_custom_domain_strict(custom_domain, base_domain=base_domain)
    clean_slug = slug.strip().lower()
    pbase = get_platform_base_domain(base_domain)
    accepted_cnames = {f"{clean_slug}.{pbase}", pbase, f"cname.{pbase}"}

    cleaned_txt = [str(r).strip().strip('"').strip() for r in (observed_txt_records or []) if str(r).strip()]
    txt_verified = any(
        hmac.compare_digest(rec, expected_txt_token.strip()) for rec in cleaned_txt
    )

    norm_cname = (observed_cname or "").strip().lower().rstrip(".") or None
    cname_verified = bool(norm_cname and norm_cname in accepted_cnames)

    error_reason: str | None = None
    if txt_verified and cname_verified and tls_valid:
        custom_domain_status = "TLS_ACTIVE"
        legacy_tls_status = "ISSUED"
    elif txt_verified and cname_verified:
        custom_domain_status = "DNS_VERIFIED"
        legacy_tls_status = "PENDING"
    elif cleaned_txt or norm_cname:
        custom_domain_status = "FAILED"
        legacy_tls_status = "FAILED"
        missing_parts: list[str] = []
        if not txt_verified:
            missing_parts.append(f"TXT record at _sec-verify.{normalized_domain} did not match expected token")
        if not cname_verified:
            missing_parts.append(
                f"CNAME target '{norm_cname or 'missing'}' did not match {clean_slug}.{pbase} or {pbase}"
            )
        error_reason = "; ".join(missing_parts)
    else:
        custom_domain_status = "PENDING_DNS"
        legacy_tls_status = "PENDING"

    dns_verified = txt_verified and cname_verified
    return {
        "custom_domain": normalized_domain,
        "txt_host": f"_sec-verify.{normalized_domain}",
        "txt_verified": txt_verified,
        "observed_txt_count": len(cleaned_txt),
        "expected_cname_targets": sorted(accepted_cnames),
        "observed_cname": norm_cname,
        "cname_verified": cname_verified,
        "dns_verified": dns_verified,
        "tls_valid": bool(tls_valid),
        "tls_expires_days": tls_expires_days if tls_valid else None,
        "custom_domain_status": custom_domain_status,
        "custom_domain_tls_status": legacy_tls_status,
        "ready_for_routing": custom_domain_status in {"DNS_VERIFIED", "TLS_ACTIVE"},
        "error": error_reason,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def live_lookup_domain_dns_and_tls(custom_domain: str) -> tuple[list[str], str | None, bool, int | None]:
    """Best-effort bounded DNS TXT + CNAME + TLS inspection (graceful when offline)."""
    txt_records: list[str] = []
    txt_host = f"_sec-verify.{custom_domain}"

    # 1. TXT lookup (dnspython if installed, otherwise bounded `dig` fallback)
    try:
        import dns.resolver  # type: ignore

        resolver = dns.resolver.Resolver()
        resolver.lifetime = 2.5
        answers = resolver.resolve(txt_host, "TXT")
        for rdata in answers:
            txt_records.append("".join(s.decode("utf-8", errors="ignore") for s in rdata.strings))
    except Exception:
        try:
            proc = subprocess.run(
                ["dig", "+short", "+time=2", "+tries=1", "TXT", txt_host],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    cleaned = line.strip().strip('"').strip()
                    if cleaned:
                        txt_records.append(cleaned)
        except Exception:
            pass

    # 2. CNAME lookup
    observed_cname: str | None = None
    try:
        import dns.resolver  # type: ignore

        resolver = dns.resolver.Resolver()
        resolver.lifetime = 2.5
        cname_ans = resolver.resolve(custom_domain, "CNAME")
        for rdata in cname_ans:
            observed_cname = str(rdata.target).strip().lower().rstrip(".")
            break
    except Exception:
        try:
            canonical_name, aliases, _ = socket.gethostbyname_ex(custom_domain)
            if canonical_name and canonical_name.lower().rstrip(".") != custom_domain.lower():
                observed_cname = canonical_name.lower().rstrip(".")
            elif aliases:
                observed_cname = aliases[0].lower().rstrip(".")
        except OSError:
            observed_cname = None

    # 3. TLS certificate check
    tls_valid = False
    tls_expires_days: int | None = None
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((custom_domain, 443), timeout=2.5) as sock:
            with ctx.wrap_socket(sock, server_hostname=custom_domain) as ssock:
                cert = ssock.getpeercert()
                if cert and cert.get("notAfter"):
                    not_after = datetime.strptime(
                        cert["notAfter"], "%b %d %H:%M:%S %Y %Z"
                    ).replace(tzinfo=timezone.utc)
                    delta = (not_after - datetime.now(timezone.utc)).days
                    tls_expires_days = max(0, delta)
                    tls_valid = delta > 0
    except (OSError, ValueError):
        tls_valid = False

    return txt_records, observed_cname, tls_valid, tls_expires_days


# ------------------------------------------------------------------
# 6. Initial E10.1 Subscription & Invoice Builder for Self-Registered Tenants
# ------------------------------------------------------------------
def build_initial_subscription_spec(
    *,
    plan: dict[str, Any],
    coupon: dict[str, Any] | None = None,
    now: datetime | None = None,
    vat_rate_percent: Decimal | float | int | str = DEFAULT_VAT_RATE_PERCENT,
) -> dict[str, Any]:
    """Computes `TRIALING` or `ACTIVE` initial subscription + optional NEW_SUBSCRIPTION invoice."""
    ts_now = now or datetime.now(timezone.utc)
    if ts_now.tzinfo is None:
        ts_now = ts_now.replace(tzinfo=timezone.utc)

    trial_days = max(0, int(plan.get("trial_days") or 0))
    billing_cycle = str(plan.get("billing_cycle") or "MONTHLY").upper()
    currency_code = str(plan.get("currency_code") or "USD").upper()
    base_price = Decimal(str(plan.get("base_price") or "0.00"))

    if trial_days > 0:
        sub_status = "TRIALING"
        legacy_status = "TRIAL"
        period_end = ts_now + timedelta(days=trial_days)
        invoice_spec = None
    else:
        sub_status = "ACTIVE"
        legacy_status = "ACTIVE"
        period_end = compute_billing_period_end(ts_now, billing_cycle)
        line_items = [
            {
                "item_type": "PLAN_SUBSCRIPTION",
                "description_en": f"Initial subscription: {plan.get('name_en', plan.get('code'))} ({billing_cycle})",
                "description_ar": f"اشتراك مبدئي: {plan.get('name_ar', plan.get('code'))} ({billing_cycle})",
                "quantity": 1,
                "unit_price": float(base_price),
                "amount": float(base_price),
                "currency_code": currency_code,
            }
        ]
        totals = calculate_vat_invoice_totals(
            line_items,
            coupon=coupon,
            vat_rate_percent=vat_rate_percent,
            now=ts_now,
        )
        inv_no = generate_saas_invoice_number(ts_now)
        qr = generate_invoice_qr_verification_digest(
            invoice_number=inv_no,
            seller_name=DEFAULT_PLATFORM_SELLER_EN,
            seller_vat_number=DEFAULT_PLATFORM_VAT_NO,
            issued_at=ts_now,
            total_amount=totals["total_amount"],
            vat_amount=totals["vat_amount"],
            currency_code=currency_code,
        )
        invoice_spec = {
            "invoice_number": inv_no,
            "invoice_type": "NEW_SUBSCRIPTION",
            "status": "ISSUED",
            "currency_code": currency_code,
            "billing_period_start": ts_now,
            "billing_period_end": period_end,
            "due_date": (ts_now + timedelta(days=7)).date(),
            "subtotal_amount": totals["subtotal_amount"],
            "discount_amount": totals["discount_amount"],
            "tax_rate_percent": totals["tax_rate_percent"],
            "vat_amount": totals["vat_amount"],
            "total_amount": totals["total_amount"],
            "line_items_json": line_items,
            "seller_vat_number": DEFAULT_PLATFORM_VAT_NO,
            "qr_verification_digest": qr["qr_verification_digest"],
            "qr_payload_base64": qr["qr_payload_base64"],
        }

    return {
        "status": sub_status,
        "legacy_billing_status": legacy_status,
        "current_period_start": ts_now,
        "current_period_end": period_end,
        "valid_until": period_end.date(),
        "auto_renew": True,
        "invoice": invoice_spec,
    }


# ------------------------------------------------------------------
# 7. Async Self-Registration Provisioning Orchestrator (Called by Celery Worker)
# ------------------------------------------------------------------
async def _update_registration_progress(
    registration_token: str,
    *,
    status_val: str,
    progress_percent: int,
    current_step: str,
    tenant_id: str | None = None,
    subscription_status: str | None = None,
    live_url: str | None = None,
    dns_instructions: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> None:
    from sqlalchemy import text

    from app.core.tenancy import ControlSessionLocal

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE tenant_registrations
                SET status = :st,
                    progress_percent = :pct,
                    current_step = :step,
                    tenant_id = COALESCE(CAST(:tid AS uuid), tenant_id),
                    subscription_status = COALESCE(:sub_st, subscription_status),
                    live_url = COALESCE(:live_url, live_url),
                    dns_instructions_json = COALESCE(CAST(:dns_json AS jsonb), dns_instructions_json),
                    error_message = :err,
                    updated_at = NOW()
                WHERE registration_token = :token
                """
            ),
            {
                "st": status_val,
                "pct": max(0, min(100, int(progress_percent))),
                "step": current_step,
                "tid": tenant_id,
                "sub_st": subscription_status,
                "live_url": live_url,
                "dns_json": json.dumps(dns_instructions) if dns_instructions is not None else None,
                "err": error_message[:500] if error_message else None,
                "token": registration_token,
            },
        )
        await ctrl_db.commit()


async def seed_initial_school_super_admin(
    *,
    tenant_db_url: str,
    ssl_mode: str,
    admin_email: str,
    admin_phone: str | None,
    admin_full_name_en: str,
    admin_full_name_ar: str,
    admin_password_hash: str,
    default_locale: str,
) -> str:
    """Creates the initial school SUPER_ADMIN account inside the newly seeded tenant DB."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    connect_args: dict[str, Any] = dict(PGBOUNCER_ASYNC_CONNECT_ARGS)
    if ssl_mode in {"require", "verify-ca", "verify-full"}:
        connect_args["ssl"] = "require"

    engine = create_async_engine(tenant_db_url, connect_args=connect_args)
    try:
        async with engine.begin() as conn:
            username_base = re.sub(r"[^a-z0-9._-]", "", admin_email.split("@")[0].lower()) or "admin"
            username = username_base[:64]

            user_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO users (
                            username, email, phone, password_hash,
                            full_name_en, full_name_ar, preferred_locale, is_active
                        )
                        VALUES (
                            :username, :email, :phone, :pwd_hash,
                            :name_en, :name_ar, :locale, TRUE
                        )
                        ON CONFLICT (email) DO UPDATE
                        SET full_name_en = EXCLUDED.full_name_en,
                            full_name_ar = EXCLUDED.full_name_ar,
                            is_active = TRUE
                        RETURNING id::text
                        """
                    ),
                    {
                        "username": username,
                        "email": admin_email,
                        "phone": admin_phone,
                        "pwd_hash": admin_password_hash,
                        "name_en": admin_full_name_en,
                        "name_ar": admin_full_name_ar,
                        "locale": default_locale,
                    },
                )
            ).scalar_one()

            role_id = (
                await conn.execute(text("SELECT id FROM roles WHERE code = 'SUPER_ADMIN' LIMIT 1"))
            ).scalar_one()

            existing_assign = (
                await conn.execute(
                    text(
                        """
                        SELECT 1 FROM user_role_assignments
                        WHERE user_id = CAST(:uid AS uuid)
                          AND role_id = :rid
                          AND campus_id IS NULL
                        LIMIT 1
                        """
                    ),
                    {"uid": user_id, "rid": role_id},
                )
            ).first()
            if not existing_assign:
                await conn.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                        VALUES (CAST(:uid AS uuid), :rid, NULL)
                        """
                    ),
                    {"uid": user_id, "rid": role_id},
                )
        return str(user_id)
    finally:
        await engine.dispose()


async def provision_self_registered_tenant_async(
    registration_token: str,
    *,
    provision_db_fn: Any | None = None,
    migrate_tenant_fn: Any | None = None,
    seed_tenant_fn: Any | None = None,
    seed_admin_fn: Any | None = None,
) -> dict[str, Any]:
    """End-to-end async provisioning orchestrator for verified self-registered tenants (Phase E10.2).

    Steps:
      1. Validate verified registration row & plan/coupon in Control Plane.
      2. Provision isolated PostgreSQL DB (managed cluster OR verified external PostgreSQL).
      3. Register tenant in `erp_control_plane.tenants` (`PROVISIONING`).
      4. Run `alembic_tenant` single-head migrations (`0015_tenant_landing_motion`) and log in `tenant_migrations`.
      5. Seed initial campus, branding, Chart of Accounts, RBAC roles, default approval workflows,
         and initial school `SUPER_ADMIN` user + Control Plane `global_user_directory`.
      6. Initialize `TRIALING` or `ACTIVE` subscription via E10.1 billing service.
      7. Generate DNS verification instructions if `custom_domain` was supplied, activate tenant,
         invalidate Redis `tenant:meta:*` caches, and return live `{slug}.edu-ye.online` URL.
    """
    import asyncio as _asyncio
    import logging as _logging
    from urllib.parse import quote_plus as _quote_plus, urlparse as _urlparse

    from sqlalchemy import text

    from app.core.billing_gate import invalidate_billing_entitlements_cache
    from app.core.tenancy import ControlSessionLocal, invalidate_tenant_cache, settings
    from manage import _direct_pg_target, _fetch_tenant_alembic_version, _run_alembic_upgrade_head
    from seed_tenant import build_default_tenant_branding_config, seed_tenant_database

    _logger = _logging.getLogger("eduerp.onboarding.provisioning")

    async with ControlSessionLocal() as ctrl_db:
        reg = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, registration_token, school_name_en, school_name_ar,
                           slug, institution_sector, institution_type, default_locale, currency_code,
                           admin_full_name_en, admin_full_name_ar, admin_email, admin_phone,
                           admin_password_hash, saas_plan_code, coupon_code,
                           db_hosting_mode, external_db_config_encrypted,
                           custom_domain, custom_domain_verification_token,
                           status, verified_at, tenant_id::text AS tenant_id, live_url,
                           dns_instructions_json
                    FROM tenant_registrations
                    WHERE registration_token = :token
                    LIMIT 1
                    """
                ),
                {"token": registration_token},
            )
        ).mappings().first()

        if not reg:
            return {"status": "NOT_FOUND", "registration_token": registration_token}

        if reg["status"] == "COMPLETED" and reg["tenant_id"]:
            return {
                "status": "COMPLETED",
                "registration_token": registration_token,
                "tenant_id": reg["tenant_id"],
                "slug": reg["slug"],
                "live_url": reg["live_url"] or build_tenant_live_url(reg["slug"]),
                "dns_instructions": reg["dns_instructions_json"],
            }

        if not reg["verified_at"] and reg["status"] == "PENDING_VERIFICATION":
            return {
                "status": "PENDING_VERIFICATION",
                "registration_token": registration_token,
                "error": "Registration email OTP has not been verified yet.",
            }

        plan_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, billing_cycle, currency_code,
                           base_price, price_per_student, price_per_teacher,
                           included_students, included_teachers, allow_overage_billing,
                           storage_quota_mb, ai_token_quota, trial_days,
                           COALESCE(included_modules_json, '{}'::jsonb) AS included_modules_json,
                           allow_external_db, allow_custom_domain, hide_platform_branding,
                           sector_scope
                    FROM saas_plans
                    WHERE UPPER(code) = :code AND is_active = TRUE
                    LIMIT 1
                    """
                ),
                {"code": str(reg["saas_plan_code"]).upper()},
            )
        ).mappings().first()

        if not plan_row:
            await _update_registration_progress(
                registration_token,
                status_val="FAILED",
                progress_percent=100,
                current_step="PLAN_LOOKUP_FAILED",
                error_message=f"Selected SaaS plan '{reg['saas_plan_code']}' is unavailable.",
            )
            return {"status": "FAILED", "error": "Selected SaaS plan unavailable."}

        coupon_row = None
        if reg["coupon_code"]:
            c_rec = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, code, discount_type, discount_value,
                               max_redemptions, redemptions_count, valid_until, is_active
                        FROM saas_coupons
                        WHERE UPPER(code) = :code
                        LIMIT 1
                        """
                    ),
                    {"code": str(reg["coupon_code"]).upper()},
                )
            ).mappings().first()
            if c_rec:
                coupon_row = dict(c_rec)

    slug = str(reg["slug"]).strip().lower()
    base_domain = get_platform_base_domain()
    live_url = build_tenant_live_url(slug, base_domain=base_domain)
    custom_domain = reg["custom_domain"]
    domain_verify_token = reg["custom_domain_verification_token"]
    dns_instructions = reg["dns_instructions_json"]
    if custom_domain:
        if not domain_verify_token:
            domain_verify_token = generate_domain_verification_token()
        if not dns_instructions:
            dns_instructions = build_custom_domain_dns_instructions(
                custom_domain=custom_domain,
                slug=slug,
                verification_token=domain_verify_token,
                base_domain=base_domain,
            )

    try:
        # 2. Provision isolated PostgreSQL DB
        await _update_registration_progress(
            registration_token,
            status_val="PROVISIONING_DB",
            progress_percent=35,
            current_step="PROVISIONING_ISOLATED_DATABASE",
        )

        db_ca_cert_encrypted: str | None = None
        pool_size = 10
        max_overflow = 10

        if reg["db_hosting_mode"] == "EXTERNAL_POSTGRES":
            ext_cfg = decrypt_external_db_config_bundle(reg["external_db_config_encrypted"])
            if provision_db_fn is not None:
                await provision_db_fn(mode="EXTERNAL_POSTGRES", config=ext_cfg)
            else:
                await probe_external_postgres_readiness(
                    db_host=ext_cfg["db_host"],
                    db_port=int(ext_cfg["db_port"]),
                    db_name=ext_cfg["db_name"],
                    db_user=ext_cfg["db_user"],
                    db_password=ext_cfg["db_password"],
                    db_ssl_mode=ext_cfg["db_ssl_mode"],
                    ca_cert_pem=ext_cfg.get("ca_cert_pem"),
                    pool_size=int(ext_cfg.get("pool_size", 10)),
                    max_overflow=int(ext_cfg.get("max_overflow", 10)),
                    statement_cache_size=0,
                )
            db_provisioning_mode = "EXTERNAL_DEDICATED"
            db_host = ext_cfg["db_host"]
            db_port = int(ext_cfg["db_port"])
            db_name = ext_cfg["db_name"]
            db_user = ext_cfg["db_user"]
            db_password = ext_cfg["db_password"]
            db_ssl_mode = ext_cfg["db_ssl_mode"]
            pool_size = int(ext_cfg.get("pool_size", 10))
            max_overflow = int(ext_cfg.get("max_overflow", 10))
            if ext_cfg.get("ca_cert_pem"):
                db_ca_cert_encrypted = encrypt_secret(ext_cfg["ca_cert_pem"])
        else:
            safe_ident = slug.replace("-", "_")
            db_provisioning_mode = "MANAGED_CLUSTER"
            db_name = f"tenant_{safe_ident}"[:63]
            db_user = f"usr_{safe_ident}"[:63]
            db_password = secrets.token_urlsafe(24)
            ctrl_parsed = _urlparse(settings.CONTROL_DATABASE_URL.replace("+asyncpg", ""))
            db_host = (os.getenv("MANAGED_TENANT_DB_HOST") or ctrl_parsed.hostname or "pgbouncer").strip()
            db_port = int(os.getenv("MANAGED_TENANT_DB_PORT") or ctrl_parsed.port or 6432)
            db_ssl_mode = "prefer"

            if provision_db_fn is not None:
                await provision_db_fn(
                    mode="MANAGED_CLUSTER",
                    config={"db_name": db_name, "db_user": db_user, "db_password": db_password},
                )
            else:
                admin_parsed = _urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
                admin_user = admin_parsed.username or "erp_admin"
                admin_conn = await asyncpg.connect(
                    host=admin_parsed.hostname or "postgres",
                    port=admin_parsed.port or 5432,
                    database=(admin_parsed.path or "/postgres").lstrip("/") or "postgres",
                    user=admin_user,
                    password=admin_parsed.password or "",
                    timeout=15.0,
                )
                try:
                    role_exists = await admin_conn.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname = $1)", db_user
                    )
                    if not role_exists:
                        escaped_pwd = db_password.replace("'", "''")
                        await admin_conn.execute(
                            f"CREATE ROLE {db_user} WITH LOGIN PASSWORD '{escaped_pwd}'"
                        )
                    if admin_user != db_user:
                        await admin_conn.execute(f"GRANT {db_user} TO {admin_user}")
                    db_exists = await admin_conn.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname = $1)", db_name
                    )
                    if not db_exists:
                        await admin_conn.execute(f"CREATE DATABASE {db_name} OWNER {db_user}")
                finally:
                    await admin_conn.close()

        db_password_encrypted = encrypt_secret(db_password)
        policy = get_sector_institution_policy(reg["institution_type"], reg["institution_sector"])
        plan_modules = merge_effective_enabled_modules(
            reg["institution_type"],
            reg["institution_sector"],
            plan_modules=dict(plan_row["included_modules_json"] or {}),
        )
        initial_workspace_policy = {
            **policy.to_dict(),
            "enabled_modules": plan_modules,
        }
        initial_branding_cfg = build_default_tenant_branding_config(
            name_en=reg["school_name_en"],
            name_ar=reg["school_name_ar"],
            tenant_slug=slug,
            hide_platform_branding=bool(plan_row["hide_platform_branding"]),
        )

        # 3. Create Control-Plane Tenant Record
        async with ControlSessionLocal() as ctrl_db:
            tenant_id = (
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, custom_domain, custom_domain_verification_token,
                            custom_domain_cname_target, custom_domain_status,
                            custom_domain_verified, custom_domain_tls_status,
                            name_en, name_ar, institution_type, institution_sector,
                            deployment_mode, db_provisioning_mode,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            db_ssl_mode, db_ca_cert_encrypted, db_pool_size, db_max_overflow,
                            db_statement_cache_size, status, enabled_modules,
                            workspace_policy_json, branding_config,
                            default_locale, currency_code, hide_platform_branding,
                            storage_quota_mb
                        )
                        VALUES (
                            :slug, :custom_domain, :dom_token,
                            :cname_target, :dom_status,
                            FALSE, :tls_status,
                            :name_en, :name_ar, :inst_type, :sector,
                            'CLOUD', :db_mode,
                            :db_host, :db_port, :db_name, :db_user, :db_pwd_enc,
                            :db_ssl, :db_ca_enc, :pool_size, :max_overflow,
                            0, 'PROVISIONING', CAST(:enabled_modules AS jsonb),
                            CAST(:workspace_policy_json AS jsonb), CAST(:branding_config AS jsonb),
                            :locale, :currency, :hide_branding, :storage_quota
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": slug,
                        "custom_domain": custom_domain,
                        "dom_token": domain_verify_token,
                        "cname_target": f"{slug}.{base_domain}" if custom_domain else None,
                        "dom_status": "PENDING_DNS" if custom_domain else "NOT_CONFIGURED",
                        "tls_status": "PENDING" if custom_domain else "NOT_CONFIGURED",
                        "name_en": reg["school_name_en"],
                        "name_ar": reg["school_name_ar"],
                        "inst_type": reg["institution_type"],
                        "sector": reg["institution_sector"],
                        "db_mode": db_provisioning_mode,
                        "db_host": db_host,
                        "db_port": db_port,
                        "db_name": db_name,
                        "db_user": db_user,
                        "db_pwd_enc": db_password_encrypted,
                        "db_ssl": db_ssl_mode,
                        "db_ca_enc": db_ca_cert_encrypted,
                        "pool_size": pool_size,
                        "max_overflow": max_overflow,
                        "enabled_modules": json.dumps(plan_modules),
                        "workspace_policy_json": json.dumps(initial_workspace_policy),
                        "branding_config": json.dumps(initial_branding_cfg, ensure_ascii=False),
                        "locale": reg["default_locale"],
                        "currency": reg["currency_code"],
                        "hide_branding": bool(plan_row["hide_platform_branding"]),
                        "storage_quota": int(plan_row["storage_quota_mb"] or 5120),
                    },
                )
            ).scalar_one()
            await ctrl_db.commit()

        # 4. Run `alembic_tenant` to head (`0015_tenant_landing_motion`)
        await _update_registration_progress(
            registration_token,
            status_val="MIGRATING_SCHEMA",
            progress_percent=55,
            current_step="RUNNING_ALEMBIC_TENANT_HEAD",
            tenant_id=tenant_id,
        )

        direct_host, direct_port = _direct_pg_target(db_host, db_port)
        direct_tenant_url = (
            f"postgresql+asyncpg://{_quote_plus(db_user)}:{_quote_plus(db_password)}"
            f"@{direct_host}:{direct_port}/{db_name}"
        )

        mig_started = time.perf_counter()
        if migrate_tenant_fn is not None:
            applied_rev = await migrate_tenant_fn(direct_tenant_url, db_ssl_mode)
        else:
            proc = await _asyncio.to_thread(_run_alembic_upgrade_head, direct_tenant_url, db_ssl_mode)
            if proc.returncode != 0:
                err_txt = (proc.stderr or proc.stdout or "Alembic tenant upgrade failed").strip()
                raise RuntimeError(f"Tenant schema migration failed: {err_txt[:300]}")
            applied_rev = (
                await _fetch_tenant_alembic_version(
                    host=direct_host,
                    port=direct_port,
                    database=db_name,
                    user=db_user,
                    password=db_password,
                    ssl_mode=db_ssl_mode,
                )
                or LATEST_TENANT_SCHEMA_VERSION
            )
        mig_duration_ms = max(1, int((time.perf_counter() - mig_started) * 1000))

        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO tenant_migrations (
                        tenant_id, from_revision, to_revision, status, duration_ms, finished_at
                    )
                    VALUES (CAST(:tid AS uuid), NULL, :to_rev, 'SUCCEEDED', :dur, NOW())
                    """
                ),
                {"tid": tenant_id, "to_rev": applied_rev, "dur": mig_duration_ms},
            )
            await ctrl_db.execute(
                text("UPDATE tenants SET schema_version = :rev, updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
                {"rev": applied_rev, "tid": tenant_id},
            )
            await ctrl_db.commit()

        # 5. Seed initial campus, RBAC roles, default approval workflows & initial SUPER_ADMIN
        await _update_registration_progress(
            registration_token,
            status_val="SEEDING_TENANT",
            progress_percent=72,
            current_step="SEEDING_CAMPUS_ADMIN_RBAC_WORKFLOWS",
            tenant_id=tenant_id,
        )

        if seed_tenant_fn is not None:
            await seed_tenant_fn(
                tenant_db_url=direct_tenant_url,
                institution_sector=reg["institution_sector"],
                institution_type=reg["institution_type"],
                name_en=reg["school_name_en"],
                name_ar=reg["school_name_ar"],
                tenant_slug=slug,
            )
        else:
            await seed_tenant_database(
                tenant_db_url=direct_tenant_url,
                institution_sector=reg["institution_sector"],
                institution_type=reg["institution_type"],
                name_en=reg["school_name_en"],
                name_ar=reg["school_name_ar"],
                tenant_slug=slug,
            )

        admin_seeder = seed_admin_fn or seed_initial_school_super_admin
        await admin_seeder(
            tenant_db_url=direct_tenant_url,
            ssl_mode=db_ssl_mode,
            admin_email=reg["admin_email"],
            admin_phone=reg["admin_phone"],
            admin_full_name_en=reg["admin_full_name_en"],
            admin_full_name_ar=reg["admin_full_name_ar"],
            admin_password_hash=reg["admin_password_hash"],
            default_locale=reg["default_locale"],
        )

        # 6. Initialize E10.1 SaaS Subscription (`TRIALING` or `ACTIVE`) & Global Directory
        await _update_registration_progress(
            registration_token,
            status_val="INITIALIZING_BILLING",
            progress_percent=88,
            current_step="INITIALIZING_SAAS_SUBSCRIPTION",
            tenant_id=tenant_id,
        )

        sub_spec = build_initial_subscription_spec(plan=dict(plan_row), coupon=coupon_row)
        async with ControlSessionLocal() as ctrl_db:
            sub_id = (
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO tenant_subscriptions (
                            tenant_id, plan_id, plan_code, max_students, max_campuses,
                            custom_domain_allowed, external_db_allowed, white_label_allowed,
                            valid_until, billing_status, status,
                            current_period_start, current_period_end,
                            auto_renew, coupon_id, custom_overrides_json
                        )
                        VALUES (
                            CAST(:tid AS uuid), CAST(:pid AS uuid), :pcode, :max_stu, 5,
                            :allow_dom, :allow_ext, :allow_wl,
                            :valid_until, :legacy_st, :st,
                            :p_start, :p_end,
                            TRUE, CAST(:cid AS uuid), '{}'::jsonb
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "tid": tenant_id,
                        "pid": plan_row["id"],
                        "pcode": plan_row["code"],
                        "max_stu": max(1, int(plan_row["included_students"] or 250)),
                        "allow_dom": bool(plan_row["allow_custom_domain"]),
                        "allow_ext": bool(plan_row["allow_external_db"]),
                        "allow_wl": bool(plan_row["hide_platform_branding"]),
                        "valid_until": sub_spec["valid_until"],
                        "legacy_st": sub_spec["legacy_billing_status"],
                        "st": sub_spec["status"],
                        "p_start": sub_spec["current_period_start"],
                        "p_end": sub_spec["current_period_end"],
                        "cid": coupon_row["id"] if coupon_row else None,
                    },
                )
            ).scalar_one()

            inv = sub_spec.get("invoice")
            if inv is not None:
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO saas_invoices (
                            invoice_number, tenant_id, subscription_id, plan_id, coupon_id,
                            invoice_type, status, currency_code,
                            billing_period_start, billing_period_end, due_date,
                            subtotal_amount, discount_amount, tax_rate_percent, vat_amount, total_amount,
                            line_items_json, seller_vat_number, qr_verification_digest, qr_payload_base64
                        )
                        VALUES (
                            :inv_no, CAST(:tid AS uuid), CAST(:sid AS uuid), CAST(:pid AS uuid), CAST(:cid AS uuid),
                            'NEW_SUBSCRIPTION', 'ISSUED', :cur,
                            :p_start, :p_end, :due_date,
                            :sub, :disc, :tax_rate, :vat, :tot,
                            CAST(:items AS jsonb), :seller_vat, :qr_digest, :qr_b64
                        )
                        """
                    ),
                    {
                        "inv_no": inv["invoice_number"],
                        "tid": tenant_id,
                        "sid": sub_id,
                        "pid": plan_row["id"],
                        "cid": coupon_row["id"] if coupon_row else None,
                        "cur": inv["currency_code"],
                        "p_start": inv["billing_period_start"],
                        "p_end": inv["billing_period_end"],
                        "due_date": inv["due_date"],
                        "sub": inv["subtotal_amount"],
                        "disc": inv["discount_amount"],
                        "tax_rate": inv["tax_rate_percent"],
                        "vat": inv["vat_amount"],
                        "tot": inv["total_amount"],
                        "items": json.dumps(inv["line_items_json"]),
                        "seller_vat": inv["seller_vat_number"],
                        "qr_digest": inv["qr_verification_digest"],
                        "qr_b64": inv["qr_payload_base64"],
                    },
                )

            if coupon_row:
                await ctrl_db.execute(
                    text(
                        """
                        UPDATE saas_coupons
                        SET redemptions_count = redemptions_count + 1, updated_at = NOW()
                        WHERE id = CAST(:cid AS uuid)
                        """
                    ),
                    {"cid": coupon_row["id"]},
                )

            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO global_user_directory (identifier, tenant_id, role_summary)
                    VALUES (:ident, CAST(:tid AS uuid), 'SUPER_ADMIN')
                    ON CONFLICT (identifier, tenant_id) DO NOTHING
                    """
                ),
                {"ident": reg["admin_email"].lower(), "tid": tenant_id},
            )

            # 7. Activate Tenant & Record Immutable Control-Plane Audit Event
            await ctrl_db.execute(
                text("UPDATE tenants SET status = 'ACTIVE', updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
                {"tid": tenant_id},
            )
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO platform_audit_logs (
                        actor_label, tenant_id, action, resource_type, resource_id, new_values
                    )
                    VALUES (
                        'celery_onboarding_worker', CAST(:tid AS uuid), 'TENANT_SELF_PROVISIONED',
                        'tenants', :tid, CAST(:vals AS jsonb)
                    )
                    """
                ),
                {
                    "tid": tenant_id,
                    "vals": json.dumps(
                        {
                            "slug": slug,
                            "live_url": live_url,
                            "db_provisioning_mode": db_provisioning_mode,
                            "saas_plan_code": plan_row["code"],
                            "subscription_status": sub_spec["status"],
                            "custom_domain": custom_domain,
                            "schema_version": applied_rev,
                        }
                    ),
                },
            )
            await ctrl_db.commit()

        await _update_registration_progress(
            registration_token,
            status_val="COMPLETED",
            progress_percent=100,
            current_step="READY",
            tenant_id=tenant_id,
            subscription_status=sub_spec["status"],
            live_url=live_url,
            dns_instructions=dns_instructions,
        )

        await invalidate_tenant_cache(slug, custom_domain)
        await invalidate_billing_entitlements_cache(tenant_id, slug=slug, custom_domain=custom_domain)

        return {
            "status": "COMPLETED",
            "registration_token": registration_token,
            "tenant_id": tenant_id,
            "slug": slug,
            "live_url": live_url,
            "schema_version": applied_rev,
            "subscription_status": sub_spec["status"],
            "custom_domain": custom_domain,
            "dns_instructions": dns_instructions,
        }
    except Exception as exc:
        safe_err = re.sub(r"://[^@\s]+@", "://***:***@", str(exc))[:450]
        _logger.exception(
            "[ONBOARDING WORKER] Provisioning failed for token=%s: %s", registration_token, safe_err
        )
        await _update_registration_progress(
            registration_token,
            status_val="FAILED",
            progress_percent=100,
            current_step="PROVISIONING_FAILED",
            error_message=safe_err,
        )
        return {
            "status": "FAILED",
            "registration_token": registration_token,
            "slug": slug,
            "error": safe_err,
        }
