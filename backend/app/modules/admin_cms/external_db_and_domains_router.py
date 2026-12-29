"""Super Admin External PostgreSQL Host Wizard & On-Demand Custom Domain Verification Router.

Provides:
  - Guided External PostgreSQL validation (TLS require/verify-full, optional PEM CA cert,
    PgBouncer statement_cache_size=0 enforcement, pool sizing bounds, SSRF host guard)
  - Live TCP/PostgreSQL latency probing & probe audit trail
  - Encrypted external DB configuration & credential rotation (Fernet)
  - Remote Alembic migration execution tracking in tenant_migrations
  - Safe rollback from EXTERNAL_DEDICATED back to MANAGED_CLUSTER
  - On-demand Custom Domain CNAME DNS & TLS certificate verification
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.billing_gate import enforce_infrastructure_feature_for_tenant
from app.core.network_security import validate_public_hostname
from app.core.tenancy import (
    ControlSessionLocal,
    PGBOUNCER_ASYNC_CONNECT_ARGS,
    build_tenant_db_uri,
    decrypt_secret,
    encrypt_secret,
    evict_tenant_engine,
    invalidate_tenant_cache,
    settings,
)
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin

logger = logging.getLogger(__name__)

external_db_router = APIRouter(
    prefix="/api/v1/super-admin/tenants",
    tags=["Super Admin External DB & Custom Domains"],
)

LATEST_TENANT_SCHEMA_VERSION = "0045_yemen_ministry_integration_and_accreditation"
ALLOWED_EXTERNAL_SSL_MODES: frozenset[str] = frozenset({"require", "verify-full"})
_DB_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{1,99}$")
_HOSTNAME_RE = re.compile(
    r"^(?=.{3,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$"
)
_BLOCKED_HOSTNAMES: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
        "169.254.169.254",
    }
)
_PEM_CERT_RE = re.compile(
    r"-----BEGIN CERTIFICATE-----[\sA-Za-z0-9+/=]{32,}-----END CERTIFICATE-----",
    re.MULTILINE,
)


def _is_disallowed_ip_literal(host: str, allow_private_lan: bool) -> bool:
    try:
        validate_public_hostname(host, allow_private_lan=allow_private_lan, resolve_dns=True)
        return False
    except ValueError:
        return True


def validate_pem_ca_certificate(ca_cert_pem: str | None) -> str | None:
    """Validates an optional PEM-encoded X.509 CA certificate."""
    if ca_cert_pem is None or not ca_cert_pem.strip():
        return None
    cleaned = ca_cert_pem.strip()
    if len(cleaned) > 32_768:
        raise ValueError("CA certificate PEM exceeds maximum allowed size (32 KB).")
    if "PRIVATE KEY" in cleaned.upper():
        raise ValueError("CA certificate field must not contain a private key.")
    if not _PEM_CERT_RE.search(cleaned):
        raise ValueError(
            "Invalid PEM CA certificate. Expected -----BEGIN CERTIFICATE----- ... -----END CERTIFICATE-----."
        )
    return cleaned


def validate_external_db_config(
    *,
    db_host: str,
    db_port: int = 5432,
    db_name: str,
    db_user: str,
    db_ssl_mode: str = "require",
    ca_cert_pem: str | None = None,
    pool_size: int = 10,
    max_overflow: int = 10,
    statement_cache_size: int = 0,
    allow_private_lan: bool | None = None,
) -> dict[str, Any]:
    """Validates External PostgreSQL configuration for TLS, PgBouncer safety, and SSRF protection."""
    allow_private = (
        allow_private_lan
        if allow_private_lan is not None
        else os.getenv("ALLOW_PRIVATE_EXTERNAL_DB", "false").strip().lower() in {"1", "true", "yes"}
    )

    host = (db_host or "").strip().lower()
    if not host or any(ch in host for ch in (" ", "/", "@", "?", "#", "\\")):
        raise ValueError("Database host must be a valid hostname or IP address without URI characters.")
    if host in _BLOCKED_HOSTNAMES or host.endswith(".internal") or host.endswith(".local"):
        if not allow_private or host in {"localhost", "169.254.169.254", "metadata.google.internal"}:
            raise ValueError(f"Blocked internal or metadata database host '{host}'.")
    try:
        validate_public_hostname(host, allow_private_lan=allow_private, resolve_dns=True)
    except ValueError as exc:
        raise ValueError(f"Disallowed loopback, link-local, or private IP host '{host}': {exc}") from exc

    if not isinstance(db_port, int) or db_port < 1 or db_port > 65535:
        raise ValueError("Database port must be between 1 and 65535.")

    cleaned_db = (db_name or "").strip()
    if not _DB_IDENT_RE.match(cleaned_db):
        raise ValueError("Database name must be 2-100 safe identifier characters.")

    cleaned_user = (db_user or "").strip()
    if not _DB_IDENT_RE.match(cleaned_user):
        raise ValueError("Database username must be 2-100 safe identifier characters.")

    ssl_mode = (db_ssl_mode or "").strip().lower()
    if ssl_mode not in ALLOWED_EXTERNAL_SSL_MODES:
        raise ValueError(
            "External PostgreSQL connections must enforce TLS ('require' or 'verify-full')."
        )

    validated_ca = validate_pem_ca_certificate(ca_cert_pem)
    if ssl_mode == "verify-full" and ca_cert_pem is not None and not validated_ca:
        raise ValueError("When custom CA certificate is supplied for verify-full, valid PEM is required.")

    if statement_cache_size != 0:
        raise ValueError(
            "PgBouncer transaction-pooling compatibility requires statement_cache_size=0."
        )

    if pool_size < 2 or pool_size > 50:
        raise ValueError("pool_size must be between 2 and 50 connections per tenant.")
    if max_overflow < 0 or max_overflow > 50:
        raise ValueError("max_overflow must be between 0 and 50 connections per tenant.")

    return {
        "db_host": host,
        "db_port": db_port,
        "db_name": cleaned_db,
        "db_user": cleaned_user,
        "db_ssl_mode": ssl_mode,
        "has_custom_ca_cert": bool(validated_ca),
        "ca_cert_pem": validated_ca,
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "statement_cache_size": 0,
        "pgbouncer_compatible": True,
    }


def build_pgbouncer_safe_connect_args(
    ssl_mode: str,
    ca_cert_pem: str | None = None,
    statement_cache_size: int = 0,
) -> dict[str, Any]:
    """Builds asyncpg connect_args enforcing PgBouncer statement_cache_size=0 and TLS."""
    if statement_cache_size != 0:
        raise ValueError("statement_cache_size must be 0 for PgBouncer compatibility.")
    if ssl_mode not in ALLOWED_EXTERNAL_SSL_MODES:
        raise ValueError("ssl_mode must be 'require' or 'verify-full'.")

    args: dict[str, Any] = dict(PGBOUNCER_ASYNC_CONNECT_ARGS)
    if ssl_mode == "verify-full":
        ctx = ssl.create_default_context()
        if ca_cert_pem:
            validated = validate_pem_ca_certificate(ca_cert_pem)
            if validated:
                ctx.load_verify_locations(cadata=validated)
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        args["ssl"] = ctx
    else:
        args["ssl"] = "require"
    return args


def probe_external_postgres_tcp(
    host: str,
    port: int,
    timeout_seconds: float = 3.0,
) -> dict[str, Any]:
    """Performs a bounded TCP reachability and latency probe to an external PostgreSQL host."""
    started = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout_seconds):
            latency_ms = max(1, int((time.perf_counter() - started) * 1000))
            return {
                "reachable": True,
                "latency_ms": latency_ms,
                "error": None,
            }
    except OSError as exc:
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        return {
            "reachable": False,
            "latency_ms": latency_ms,
            "error": str(exc),
        }


def validate_custom_domain_hostname(domain: str) -> str:
    """Validates a custom school domain FQDN (blocks IP literals, schemes, paths, localhost)."""
    cleaned = (domain or "").strip().lower().rstrip(".")
    if not cleaned or "://" in cleaned or "/" in cleaned or ":" in cleaned:
        raise ValueError("Custom domain must be a bare FQDN without scheme, port, or path.")
    try:
        ipaddress.ip_address(cleaned)
        raise ValueError("IP addresses are not permitted as custom domains.")
    except ValueError as exc:
        if "IP addresses are not permitted" in str(exc):
            raise
    if cleaned in _BLOCKED_HOSTNAMES or cleaned.endswith(".local") or cleaned.endswith(".internal"):
        raise ValueError("Internal or localhost hostnames cannot be registered as custom domains.")
    if not _HOSTNAME_RE.match(cleaned):
        raise ValueError("Invalid custom domain hostname format.")
    return cleaned


def evaluate_domain_cname_and_tls(
    domain: str,
    expected_cname_target: str,
    observed_cname: str | None = None,
    tls_valid: bool = False,
    tls_expires_days: int | None = None,
) -> dict[str, Any]:
    """Evaluates CNAME DNS alignment and TLS certificate status for a tenant custom domain."""
    normalized_domain = validate_custom_domain_hostname(domain)
    normalized_expected = expected_cname_target.strip().lower().rstrip(".")
    normalized_observed = (observed_cname or "").strip().lower().rstrip(".") or None

    cname_verified = bool(normalized_observed and normalized_observed == normalized_expected)
    if cname_verified and tls_valid:
        tls_status = "ISSUED"
    elif cname_verified and not tls_valid:
        tls_status = "PENDING"
    else:
        tls_status = "FAILED" if normalized_observed else "PENDING"

    return {
        "domain": normalized_domain,
        "expected_cname": normalized_expected,
        "observed_cname": normalized_observed,
        "cname_verified": cname_verified,
        "tls_status": tls_status,
        "tls_expires_days": tls_expires_days if tls_valid else None,
        "ready_for_traffic": cname_verified and tls_status == "ISSUED",
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def _live_resolve_cname_and_tls(domain: str) -> tuple[str | None, bool, int | None]:
    """Best-effort DNS alias + TLS certificate inspection with strict short timeouts."""
    observed_cname: str | None = None
    try:
        canonical_name, aliases, _ = socket.gethostbyname_ex(domain)
        if canonical_name and canonical_name.lower().rstrip(".") != domain.lower():
            observed_cname = canonical_name.lower().rstrip(".")
        elif aliases:
            observed_cname = aliases[0].lower().rstrip(".")
    except OSError:
        observed_cname = None

    tls_valid = False
    tls_expires_days: int | None = None
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((domain, 443), timeout=2.5) as sock:
            with ctx.wrap_socket(sock, server_hostname=domain) as ssock:
                cert = ssock.getpeercert()
                if cert and cert.get("notAfter"):
                    not_after = datetime.strptime(
                        cert["notAfter"], "%b %d %H:%M:%S %Y %Z"
                    ).replace(tzinfo=timezone.utc)
                    delta = (not_after - datetime.now(timezone.utc)).days
                    tls_expires_days = max(0, delta)
                    tls_valid = delta > 0
    except OSError:
        tls_valid = False
    except ValueError:
        tls_valid = False

    return observed_cname, tls_valid, tls_expires_days


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class ExternalDbWizardRequest(BaseModel):
    db_host: str = Field(min_length=2, max_length=255)
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = Field(min_length=2, max_length=100)
    db_user: str = Field(min_length=2, max_length=100)
    db_password: str = Field(min_length=6, max_length=256)
    db_ssl_mode: str = Field(default="require", pattern="^(require|verify-full)$")
    ca_cert_pem: str | None = None
    pool_size: int = Field(default=10, ge=2, le=50)
    max_overflow: int = Field(default=10, ge=0, le=50)
    statement_cache_size: int = Field(default=0, ge=0, le=0)


class RotateDbCredentialsRequest(BaseModel):
    db_user: str = Field(min_length=2, max_length=100)
    db_password: str = Field(min_length=8, max_length=256)
    ca_cert_pem: str | None = None


class VerifyDomainRequest(BaseModel):
    custom_domain: str | None = Field(default=None, min_length=3, max_length=255)


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------
@external_db_router.post(
    "/{tenant_id}/test-external-db",
    dependencies=[Depends(require_platform_super_admin)],
)
async def test_external_db_connection_wizard(
    tenant_id: str,
    payload: ExternalDbWizardRequest,
) -> dict[str, Any]:
    """Validates TLS/CA/PgBouncer pool configuration and runs a live TCP latency probe."""
    try:
        validated = validate_external_db_config(
            db_host=payload.db_host,
            db_port=payload.db_port,
            db_name=payload.db_name,
            db_user=payload.db_user,
            db_ssl_mode=payload.db_ssl_mode,
            ca_cert_pem=payload.ca_cert_pem,
            pool_size=payload.pool_size,
            max_overflow=payload.max_overflow,
            statement_cache_size=payload.statement_cache_size,
        )
        build_pgbouncer_safe_connect_args(
            ssl_mode=validated["db_ssl_mode"],
            ca_cert_pem=validated["ca_cert_pem"],
            statement_cache_size=validated["statement_cache_size"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    probe = await asyncio.to_thread(probe_external_postgres_tcp, validated["db_host"], validated["db_port"])

    async with ControlSessionLocal() as ctrl_db:
        tenant_exists = (
            await ctrl_db.execute(
                text("SELECT id::text, slug FROM tenants WHERE id = CAST(:tid AS uuid)"),
                {"tid": tenant_id},
            )
        ).mappings().first()
        if not tenant_exists:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        await ctrl_db.execute(
            text(
                """
                INSERT INTO tenant_db_connection_probes (
                    tenant_id, probed_host, probed_port, probed_db_name,
                    ssl_mode, has_custom_ca_cert, pool_size, max_overflow,
                    statement_cache_size, reachable, latency_ms, error_message
                )
                VALUES (
                    CAST(:tid AS uuid), :host, :port, :db_name,
                    :ssl_mode, :has_ca, :pool_size, :max_overflow,
                    0, :reachable, :latency_ms, :error_message
                )
                """
            ),
            {
                "tid": tenant_id,
                "host": validated["db_host"],
                "port": validated["db_port"],
                "db_name": validated["db_name"],
                "ssl_mode": validated["db_ssl_mode"],
                "has_ca": validated["has_custom_ca_cert"],
                "pool_size": validated["pool_size"],
                "max_overflow": validated["max_overflow"],
                "reachable": probe["reachable"],
                "latency_ms": probe["latency_ms"],
                "error_message": probe["error"],
            },
        )
        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET db_last_probe_latency_ms = :latency_ms,
                    db_last_probe_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {"tid": tenant_id, "latency_ms": probe["latency_ms"]},
        )
        await ctrl_db.commit()

    return {
        "tenant_id": tenant_id,
        "slug": tenant_exists["slug"],
        "db_host": validated["db_host"],
        "db_port": validated["db_port"],
        "db_name": validated["db_name"],
        "db_ssl_mode": validated["db_ssl_mode"],
        "has_custom_ca_cert": validated["has_custom_ca_cert"],
        "pool_size": validated["pool_size"],
        "max_overflow": validated["max_overflow"],
        "statement_cache_size": 0,
        "pgbouncer_compatible": True,
        "reachable": probe["reachable"],
        "latency_ms": probe["latency_ms"],
        "error": probe["error"],
    }


@external_db_router.post(
    "/{tenant_id}/configure-external-db",
    dependencies=[Depends(require_platform_super_admin)],
)
async def configure_external_db(
    tenant_id: str,
    payload: ExternalDbWizardRequest,
) -> dict[str, Any]:
    """Switches a tenant to EXTERNAL_DEDICATED while snapshotting managed DB config for safe rollback."""
    await enforce_infrastructure_feature_for_tenant(tenant_id, "allow_external_db")
    try:
        validated = validate_external_db_config(
            db_host=payload.db_host,
            db_port=payload.db_port,
            db_name=payload.db_name,
            db_user=payload.db_user,
            db_ssl_mode=payload.db_ssl_mode,
            ca_cert_pem=payload.ca_cert_pem,
            pool_size=payload.pool_size,
            max_overflow=payload.max_overflow,
            statement_cache_size=payload.statement_cache_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    encrypted_pwd = encrypt_secret(payload.db_password)
    encrypted_ca = encrypt_secret(validated["ca_cert_pem"]) if validated["ca_cert_pem"] else None

    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, db_provisioning_mode,
                           db_host, db_port, db_name, db_user, db_password_encrypted,
                           db_ssl_mode, db_managed_backup_config
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant_id},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        managed_backup = current["db_managed_backup_config"]
        if not managed_backup and current["db_provisioning_mode"] == "MANAGED_CLUSTER":
            managed_backup = {
                "db_host": current["db_host"],
                "db_port": current["db_port"],
                "db_name": current["db_name"],
                "db_user": current["db_user"],
                "db_password_encrypted": current["db_password_encrypted"],
                "db_ssl_mode": current["db_ssl_mode"],
            }

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET db_provisioning_mode = 'EXTERNAL_DEDICATED',
                    db_host = :db_host,
                    db_port = :db_port,
                    db_name = :db_name,
                    db_user = :db_user,
                    db_password_encrypted = :db_password_encrypted,
                    db_ssl_mode = :db_ssl_mode,
                    db_ca_cert_encrypted = :db_ca_cert_encrypted,
                    db_pool_size = :pool_size,
                    db_max_overflow = :max_overflow,
                    db_statement_cache_size = 0,
                    db_managed_backup_config = CAST(:managed_backup AS jsonb),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": tenant_id,
                "db_host": validated["db_host"],
                "db_port": validated["db_port"],
                "db_name": validated["db_name"],
                "db_user": validated["db_user"],
                "db_password_encrypted": encrypted_pwd,
                "db_ssl_mode": validated["db_ssl_mode"],
                "db_ca_cert_encrypted": encrypted_ca,
                "pool_size": validated["pool_size"],
                "max_overflow": validated["max_overflow"],
                "managed_backup": json.dumps(managed_backup) if managed_backup else None,
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, new_values)
                VALUES
                    ('platform_super_admin', CAST(:tid AS uuid), 'EXTERNAL_DB_CONFIGURED', 'tenants', :tid, CAST(:vals AS jsonb))
                """
            ),
            {
                "tid": tenant_id,
                "vals": json.dumps(
                    {
                        "db_provisioning_mode": "EXTERNAL_DEDICATED",
                        "db_host": validated["db_host"],
                        "db_port": validated["db_port"],
                        "db_ssl_mode": validated["db_ssl_mode"],
                        "has_custom_ca_cert": validated["has_custom_ca_cert"],
                        "pool_size": validated["pool_size"],
                        "statement_cache_size": 0,
                    }
                ),
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(current["slug"], current["custom_domain"])
    await evict_tenant_engine(tenant_id)
    return {
        "tenant_id": tenant_id,
        "slug": current["slug"],
        "db_provisioning_mode": "EXTERNAL_DEDICATED",
        "db_host": validated["db_host"],
        "db_port": validated["db_port"],
        "db_ssl_mode": validated["db_ssl_mode"],
        "has_custom_ca_cert": validated["has_custom_ca_cert"],
        "rollback_snapshot_saved": bool(managed_backup),
    }


@external_db_router.post(
    "/{tenant_id}/rotate-db-credentials",
    dependencies=[Depends(require_platform_super_admin)],
)
async def rotate_external_db_credentials(
    tenant_id: str,
    payload: RotateDbCredentialsRequest,
) -> dict[str, Any]:
    """Rotates encrypted database credentials (and optional CA certificate) with immutable audit log."""
    cleaned_user = payload.db_user.strip()
    if not _DB_IDENT_RE.match(cleaned_user):
        raise HTTPException(status_code=400, detail="Invalid database username format.")

    try:
        validated_ca = validate_pem_ca_certificate(payload.ca_cert_pem)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    encrypted_pwd = encrypt_secret(payload.db_password)
    encrypted_ca = encrypt_secret(validated_ca) if validated_ca else None

    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, db_user
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant_id},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET db_user = :db_user,
                    db_password_encrypted = :db_password_encrypted,
                    db_ca_cert_encrypted = COALESCE(:db_ca_cert_encrypted, db_ca_cert_encrypted),
                    db_credentials_rotated_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": tenant_id,
                "db_user": cleaned_user,
                "db_password_encrypted": encrypted_pwd,
                "db_ca_cert_encrypted": encrypted_ca,
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values)
                VALUES
                    ('platform_super_admin', CAST(:tid AS uuid), 'DB_CREDENTIALS_ROTATED', 'tenants', :tid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb))
                """
            ),
            {
                "tid": tenant_id,
                "old_vals": json.dumps({"db_user": current["db_user"]}),
                "new_vals": json.dumps(
                    {
                        "db_user": cleaned_user,
                        "ca_cert_rotated": bool(validated_ca),
                    }
                ),
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(current["slug"], current["custom_domain"])
    await evict_tenant_engine(tenant_id)
    return {
        "tenant_id": tenant_id,
        "slug": current["slug"],
        "db_user": cleaned_user,
        "ca_cert_rotated": bool(validated_ca),
        "rotated_at": datetime.now(timezone.utc).isoformat(),
    }


@external_db_router.post(
    "/{tenant_id}/run-remote-migrations",
    dependencies=[Depends(require_platform_super_admin)],
)
async def run_remote_tenant_migrations(tenant_id: str) -> dict[str, Any]:
    """Executes real Alembic tenant migration upgrade (`upgrade head`) and records result in tenant_migrations."""
    started = time.perf_counter()
    async with ControlSessionLocal() as ctrl_db:
        tenant = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, db_host, db_port, db_name, db_user,
                           db_password_encrypted, COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                           schema_version
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant_id},
            )
        ).mappings().first()
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found.")

    plain_pwd = decrypt_secret(tenant["db_password_encrypted"])
    tenant_db_url = build_tenant_db_uri(
        tenant["db_user"],
        plain_pwd,
        tenant["db_host"],
        int(tenant["db_port"]),
        tenant["db_name"],
    )
    backend_dir = Path(__file__).resolve().parents[3]
    alembic_ini = backend_dir / "alembic_tenant.ini"
    sub_env = os.environ.copy()
    sub_env["TENANT_DATABASE_URL"] = tenant_db_url
    sub_env["TENANT_DB_SSL_MODE"] = str(tenant["db_ssl_mode"] or "prefer")
    sub_env["PYTHONDONTWRITEBYTECODE"] = "1"

    def _exec_alembic() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(alembic_ini), "upgrade", "head"],
            cwd=str(backend_dir),
            env=sub_env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def _sanitize_output(raw: str) -> str:
        text_out = (raw or "").strip()
        if plain_pwd:
            text_out = text_out.replace(plain_pwd, "<REDACTED>")
        return text_out[-1000:]

    try:
        proc = await asyncio.to_thread(_exec_alembic)
    except subprocess.TimeoutExpired as exc:
        duration_ms = int((time.perf_counter() - started) * 1000)
        logger.error("Remote migration timed out for tenant=%s after %dms", tenant["slug"], duration_ms)
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO tenant_migrations
                        (tenant_id, revision, status, duration_ms, executed_by)
                    VALUES
                        (CAST(:tid AS uuid), :revision, 'FAILED', :duration_ms, 'platform_super_admin')
                    """
                ),
                {"tid": tenant_id, "revision": LATEST_TENANT_SCHEMA_VERSION, "duration_ms": duration_ms},
            )
            await ctrl_db.commit()
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Tenant Alembic migration timed out after 120s.",
        ) from exc

    duration_ms = max(1, int((time.perf_counter() - started) * 1000))
    mig_status = "SUCCESS" if proc.returncode == 0 else "FAILED"
    sanitized_stderr = _sanitize_output(proc.stderr)
    sanitized_stdout = _sanitize_output(proc.stdout)

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                INSERT INTO tenant_migrations
                    (tenant_id, revision, status, duration_ms, executed_by)
                VALUES
                    (CAST(:tid AS uuid), :revision, :mig_status, :duration_ms, 'platform_super_admin')
                """
            ),
            {
                "tid": tenant_id,
                "revision": LATEST_TENANT_SCHEMA_VERSION,
                "mig_status": mig_status,
                "duration_ms": duration_ms,
            },
        )
        if proc.returncode == 0:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET schema_version = :revision,
                        updated_at = NOW()
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {"tid": tenant_id, "revision": LATEST_TENANT_SCHEMA_VERSION},
            )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values)
                VALUES
                    ('platform_super_admin', CAST(:tid AS uuid), 'REMOTE_MIGRATIONS_EXECUTED', 'tenants', :tid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb))
                """
            ),
            {
                "tid": tenant_id,
                "old_vals": json.dumps({"schema_version": tenant["schema_version"]}),
                "new_vals": json.dumps(
                    {
                        "schema_version": LATEST_TENANT_SCHEMA_VERSION if proc.returncode == 0 else tenant["schema_version"],
                        "status": mig_status,
                        "returncode": proc.returncode,
                    }
                ),
            },
        )
        await ctrl_db.commit()

    if proc.returncode != 0:
        logger.error(
            "Remote migration failed for tenant=%s rc=%d stderr=%s",
            tenant["slug"],
            proc.returncode,
            sanitized_stderr,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Remote tenant migration failed (exit {proc.returncode}).",
        )

    return {
        "tenant_id": tenant_id,
        "slug": tenant["slug"],
        "previous_revision": tenant["schema_version"],
        "applied_revision": LATEST_TENANT_SCHEMA_VERSION,
        "status": "SUCCESS",
        "duration_ms": duration_ms,
        "output": sanitized_stdout,
    }


@external_db_router.post(
    "/{tenant_id}/rollback-managed-db",
    dependencies=[Depends(require_platform_super_admin)],
)
async def rollback_tenant_to_managed_db(tenant_id: str) -> dict[str, Any]:
    """Safely rolls a tenant back from EXTERNAL_DEDICATED to MANAGED_CLUSTER using saved snapshot."""
    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, db_provisioning_mode,
                           db_host, db_managed_backup_config
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant_id},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        safe_suffix = current["slug"].replace("-", "_")
        backup = current["db_managed_backup_config"] or {}
        restored_host = backup.get("db_host") or "pgbouncer"
        restored_port = int(backup.get("db_port") or 6432)
        restored_db = backup.get("db_name") or f"tenant_{safe_suffix}"
        restored_user = backup.get("db_user") or f"usr_{safe_suffix[:40]}"
        restored_ssl = backup.get("db_ssl_mode") or "prefer"

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET db_provisioning_mode = 'MANAGED_CLUSTER',
                    db_host = :db_host,
                    db_port = :db_port,
                    db_name = :db_name,
                    db_user = :db_user,
                    db_password_encrypted = COALESCE(:db_password_encrypted, db_password_encrypted),
                    db_ssl_mode = :db_ssl_mode,
                    db_ca_cert_encrypted = NULL,
                    db_statement_cache_size = 0,
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": tenant_id,
                "db_host": restored_host,
                "db_port": restored_port,
                "db_name": restored_db,
                "db_user": restored_user,
                "db_password_encrypted": backup.get("db_password_encrypted"),
                "db_ssl_mode": restored_ssl,
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values)
                VALUES
                    ('platform_super_admin', CAST(:tid AS uuid), 'EXTERNAL_DB_ROLLBACK_MANAGED', 'tenants', :tid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb))
                """
            ),
            {
                "tid": tenant_id,
                "old_vals": json.dumps(
                    {
                        "db_provisioning_mode": current["db_provisioning_mode"],
                        "db_host": current["db_host"],
                    }
                ),
                "new_vals": json.dumps(
                    {
                        "db_provisioning_mode": "MANAGED_CLUSTER",
                        "db_host": restored_host,
                        "db_port": restored_port,
                    }
                ),
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(current["slug"], current["custom_domain"])
    await evict_tenant_engine(tenant_id)
    return {
        "tenant_id": tenant_id,
        "slug": current["slug"],
        "db_provisioning_mode": "MANAGED_CLUSTER",
        "db_host": restored_host,
        "db_port": restored_port,
        "db_name": restored_db,
        "restored_from_snapshot": bool(current["db_managed_backup_config"]),
    }


@external_db_router.post(
    "/{tenant_id}/verify-domain",
    dependencies=[Depends(require_platform_super_admin)],
)
async def verify_tenant_custom_domain_on_demand(
    tenant_id: str,
    payload: VerifyDomainRequest | None = None,
) -> dict[str, Any]:
    """On-demand Custom Domain DNS CNAME + TLS certificate verification."""
    await enforce_infrastructure_feature_for_tenant(tenant_id, "allow_custom_domain")
    async with ControlSessionLocal() as ctrl_db:
        tenant = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant_id},
            )
        ).mappings().first()
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        target_domain = (payload.custom_domain if payload and payload.custom_domain else tenant["custom_domain"]) or ""
        try:
            validated_domain = validate_custom_domain_hostname(target_domain)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        expected_cname = f"cname.{settings.BASE_DOMAIN.lower()}"
        observed_cname, tls_valid, tls_expires_days = await asyncio.to_thread(
            _live_resolve_cname_and_tls, validated_domain
        )
        result = evaluate_domain_cname_and_tls(
            domain=validated_domain,
            expected_cname_target=expected_cname,
            observed_cname=observed_cname,
            tls_valid=tls_valid,
            tls_expires_days=tls_expires_days,
        )

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET custom_domain = :domain,
                    custom_domain_cname_target = :expected_cname,
                    custom_domain_verified = :verified,
                    custom_domain_tls_status = :tls_status,
                    custom_domain_checked_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": tenant_id,
                "domain": validated_domain,
                "expected_cname": expected_cname,
                "verified": result["cname_verified"],
                "tls_status": result["tls_status"],
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, new_values)
                VALUES
                    ('platform_super_admin', CAST(:tid AS uuid), 'CUSTOM_DOMAIN_VERIFIED', 'tenants', :tid, CAST(:vals AS jsonb))
                """
            ),
            {"tid": tenant_id, "vals": json.dumps(result)},
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(tenant["slug"], validated_domain)
    return {"tenant_id": tenant_id, "slug": tenant["slug"], **result}
