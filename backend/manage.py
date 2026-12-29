#!/usr/bin/env python3
"""
Fleet Management & Multi-Tenant Operations CLI (`backend/manage.py`).

Commands:
  1. migrate-all-tenants  — Runs batched `alembic -c alembic_tenant.ini upgrade head`
                            across active tenants and records every execution in
                            `erp_control_plane.tenant_migrations`.
  2. provision-tenant     — Safely creates/verifies an isolated PostgreSQL database,
                            registers the tenant in Control Plane with encrypted
                            credentials, runs tenant migrations, and seeds defaults.
  3. verify-isolation     — Audits Control Plane registry and every active tenant DB
                            to guarantee zero shared databases, zero control-plane
                            table leakage, and healthy Alembic head versions.

Usage:
  python manage.py migrate-all-tenants --batch-size 5
  python manage.py provision-tenant --slug alnoor-academy --name-en "Al-Noor Academy" --name-ar "أكاديمية النور"
  python manage.py verify-isolation
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

import asyncpg
from sqlalchemy import text

from app.core.tenancy import (
    ControlSessionLocal,
    decrypt_secret,
    dispose_all_engines,
    encrypt_secret,
    invalidate_tenant_cache,
    settings,
    verify_external_db_connection,
)
from seed_tenant import build_default_tenant_branding_config, seed_tenant_database

BACKEND_DIR = Path(__file__).resolve().parent
ALEMBIC_TENANT_INI = BACKEND_DIR / "alembic_tenant.ini"

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_PG_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
_VALID_SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
_CONTROL_PLANE_ONLY_TABLES = frozenset(
    {"tenants", "platform_users", "platform_audit_logs", "tenant_migrations", "edge_sync_nodes"}
)


def _direct_pg_target(db_host: str, db_port: int) -> tuple[str, int]:
    """
    Routes managed PgBouncer tenants to the direct PostgreSQL server port so DDL
    and Alembic advisory locks execute safely outside transaction pooling.
    """
    if db_host in {"pgbouncer", "pgbouncer-prod"}:
        parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
        return (parsed.hostname or "postgres", parsed.port or 5432)
    return (db_host, db_port)


def _build_asyncpg_url(
    *,
    db_user: str,
    db_password: str,
    db_host: str,
    db_port: int,
    db_name: str,
) -> str:
    return (
        f"postgresql+asyncpg://{quote_plus(db_user)}:{quote_plus(db_password)}"
        f"@{db_host}:{db_port}/{db_name}"
    )


def _validate_identifier(value: str, label: str) -> str:
    if not _PG_IDENT_RE.match(value):
        raise ValueError(
            f"Invalid PostgreSQL identifier for {label}: {value!r}. "
            "Must match ^[a-z][a-z0-9_]{1,62}$."
        )
    return value


def _validate_slug(slug: str) -> str:
    normalized = slug.strip().lower()
    if not _SLUG_RE.match(normalized):
        raise ValueError(
            f"Invalid tenant slug {slug!r}. Must be 3-63 lowercase alphanumeric/hyphen chars."
        )
    return normalized


async def _fetch_tenant_alembic_version(
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
    ssl_mode: str,
    ca_cert_pem: str | None = None,
) -> str | None:
    from app.core.tenancy import build_asyncpg_ssl_arg

    ssl_arg = build_asyncpg_ssl_arg(ssl_mode, ca_cert_pem)
    conn = await asyncpg.connect(
        host=host,
        port=port,
        database=database,
        user=user,
        password=password,
        ssl=ssl_arg,
        timeout=10.0,
    )
    try:
        exists = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'alembic_version_tenant'
            )
            """
        )
        if not exists:
            return None
        return await conn.fetchval("SELECT version_num FROM alembic_version_tenant LIMIT 1")
    finally:
        await conn.close()


def _run_alembic_upgrade_head(tenant_async_url: str, ssl_mode: str) -> subprocess.CompletedProcess[str]:
    """
    Executes `alembic -c alembic_tenant.ini upgrade head` passing credentials strictly
    via environment variables (never on argv) and with shell=False.
    """
    env = os.environ.copy()
    env["TENANT_DATABASE_URL"] = tenant_async_url
    env["TENANT_DB_SSL_MODE"] = ssl_mode if ssl_mode in _VALID_SSL_MODES else "prefer"
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_TENANT_INI), "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


async def _migrate_single_tenant(
    row: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    tenant_id: str = row["id"]
    slug: str = row["slug"]
    from_revision: str | None = row.get("schema_version")
    ssl_mode: str = row.get("db_ssl_mode") or "prefer"
    direct_host, direct_port = _direct_pg_target(row["db_host"], int(row["db_port"]))
    db_password = decrypt_secret(row["db_password_encrypted"])

    tenant_url = _build_asyncpg_url(
        db_user=row["db_user"],
        db_password=db_password,
        db_host=direct_host,
        db_port=direct_port,
        db_name=row["db_name"],
    )

    if dry_run:
        print(f"[DRY-RUN] Would migrate tenant '{slug}' ({row['db_name']}@{direct_host}:{direct_port})")
        return {"slug": slug, "status": "DRY_RUN", "to_revision": "head"}

    # Insert RUNNING log entry into control_plane.tenant_migrations
    async with ControlSessionLocal() as ctrl_db:
        mig_id = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO tenant_migrations (
                        tenant_id, from_revision, to_revision, status
                    )
                    VALUES (CAST(:tid AS uuid), :from_rev, 'head', 'RUNNING')
                    RETURNING id::text
                    """
                ),
                {"tid": tenant_id, "from_rev": from_revision},
            )
        ).scalar_one()
        await ctrl_db.commit()

    started = time.monotonic()
    print(f"[MIGRATE] Applying alembic_tenant head -> {slug} ({row['db_name']}@{direct_host})")
    proc = await asyncio.to_thread(_run_alembic_upgrade_head, tenant_url, ssl_mode)
    duration_ms = int((time.monotonic() - started) * 1000)

    if proc.returncode == 0:
        to_rev = (
            await _fetch_tenant_alembic_version(
                host=direct_host,
                port=direct_port,
                database=row["db_name"],
                user=row["db_user"],
                password=db_password,
                ssl_mode=ssl_mode,
            )
            or "head"
        )
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenant_migrations
                    SET status = 'SUCCEEDED',
                        to_revision = :to_rev,
                        duration_ms = :dur,
                        finished_at = NOW()
                    WHERE id = CAST(:mig_id AS uuid)
                    """
                ),
                {"to_rev": to_rev, "dur": duration_ms, "mig_id": mig_id},
            )
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET schema_version = :to_rev, updated_at = NOW()
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {"to_rev": to_rev, "tid": tenant_id},
            )
            await ctrl_db.commit()
        print(f"[OK] Tenant '{slug}' migrated to '{to_rev}' in {duration_ms}ms.")
        return {"slug": slug, "status": "SUCCEEDED", "to_revision": to_rev, "duration_ms": duration_ms}

    err_msg = (proc.stderr or proc.stdout or f"alembic exited with code {proc.returncode}").strip()
    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE tenant_migrations
                SET status = 'FAILED',
                    duration_ms = :dur,
                    error_message = :err,
                    finished_at = NOW()
                WHERE id = CAST(:mig_id AS uuid)
                """
            ),
            {"dur": duration_ms, "err": err_msg[:2000], "mig_id": mig_id},
        )
        await ctrl_db.commit()
    print(f"[ERROR] Tenant '{slug}' failed after {duration_ms}ms: {err_msg}", file=sys.stderr)
    return {"slug": slug, "status": "FAILED", "error": err_msg, "duration_ms": duration_ms}


async def migrate_all_tenants(
    *,
    batch_size: int = 5,
    only_slug: str | None = None,
    dry_run: bool = False,
) -> int:
    batch_size = max(1, min(25, batch_size))
    async with ControlSessionLocal() as ctrl_db:
        if only_slug:
            slug = _validate_slug(only_slug)
            rows = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text, slug, db_host, db_port, db_name, db_user,
                               db_password_encrypted, COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                               schema_version
                        FROM tenants
                        WHERE status NOT IN ('ARCHIVED', 'DELETED') AND slug = :slug
                        ORDER BY slug ASC
                        """
                    ),
                    {"slug": slug},
                )
            ).mappings().all()
        else:
            rows = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text, slug, db_host, db_port, db_name, db_user,
                               db_password_encrypted, COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                               schema_version
                        FROM tenants
                        WHERE status NOT IN ('ARCHIVED', 'DELETED')
                        ORDER BY slug ASC
                        """
                    )
                )
            ).mappings().all()

    if not rows:
        print("[MIGRATE] No active tenants matched.")
        return 0

    results: list[dict[str, Any]] = []
    for i in range(0, len(rows), batch_size):
        chunk = [dict(r) for r in rows[i : i + batch_size]]
        batch_num = (i // batch_size) + 1
        print(f"[MIGRATE] Running batch {batch_num} ({len(chunk)} tenant(s))...")
        batch_results = await asyncio.gather(
            *(_migrate_single_tenant(r, dry_run=dry_run) for r in chunk)
        )
        results.extend(batch_results)

    failed = [r for r in results if r["status"] == "FAILED"]
    succeeded = [r for r in results if r["status"] == "SUCCEEDED"]
    print(
        f"[SUMMARY] Fleet migration complete: {len(succeeded)} succeeded, "
        f"{len(failed)} failed, {len(results)} total."
    )
    return 1 if failed else 0


async def provision_tenant_cli(args: argparse.Namespace) -> int:
    slug = _validate_slug(args.slug)
    custom_domain = args.custom_domain.strip().lower() if args.custom_domain else None
    is_external = bool(args.external_db_host)

    if is_external:
        db_host = args.external_db_host.strip()
        db_port = int(args.external_db_port)
        db_name = _validate_identifier(args.external_db_name.strip().lower(), "external_db_name")
        db_user = _validate_identifier(args.external_db_user.strip().lower(), "external_db_user")
        db_password = args.external_db_password or os.getenv("EXTERNAL_TENANT_DB_PASSWORD", "")
        if not db_password:
            raise ValueError("Provide --external-db-password or EXTERNAL_TENANT_DB_PASSWORD env var.")
        db_ssl_mode = args.external_db_ssl_mode
        if db_ssl_mode not in _VALID_SSL_MODES:
            raise ValueError(f"Unsupported db_ssl_mode: {db_ssl_mode}")
        provisioning_mode = "EXTERNAL_DEDICATED"

        print(f"[PROVISION] Verifying external PostgreSQL server {db_name}@{db_host}:{db_port}...")
        await verify_external_db_connection(
            db_host=db_host,
            db_port=db_port,
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
            ssl_mode=db_ssl_mode,
        )
    else:
        safe_ident = slug.replace("-", "_")
        db_name = _validate_identifier(f"tenant_{safe_ident}"[:63], "db_name")
        db_user = _validate_identifier(f"usr_{safe_ident}"[:63], "db_user")
        db_password = secrets.token_urlsafe(24)
        ctrl_parsed = urlparse(settings.CONTROL_DATABASE_URL.replace("+asyncpg", ""))
        db_host = (os.getenv("MANAGED_TENANT_DB_HOST") or ctrl_parsed.hostname or "pgbouncer").strip()
        db_port = int(os.getenv("MANAGED_TENANT_DB_PORT") or ctrl_parsed.port or 6432)
        db_ssl_mode = "prefer"
        provisioning_mode = "MANAGED_CLUSTER"

        admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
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
                "SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname = $1)",
                db_user,
            )
            if not role_exists:
                # Identifiers are strictly regex-validated via _validate_identifier above
                escaped_pwd = db_password.replace("'", "''")
                await admin_conn.execute(f"CREATE ROLE {db_user} WITH LOGIN PASSWORD '{escaped_pwd}'")
            if admin_user != db_user:
                await admin_conn.execute(f"GRANT {db_user} TO {admin_user}")
            db_exists = await admin_conn.fetchval(
                "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname = $1)",
                db_name,
            )
            if not db_exists:
                await admin_conn.execute(f"CREATE DATABASE {db_name} OWNER {db_user}")
            print(f"[PROVISION] Provisioned isolated PostgreSQL DB '{db_name}' owned by '{db_user}'.")
        finally:
            await admin_conn.close()

    encrypted_pwd = encrypt_secret(db_password)
    enabled_modules = {
        "lms": True,
        "transport": True,
        "library": True,
        "inventory": True,
        "hr": True,
        "public_school_mode": args.sector == "PUBLIC",
    }
    initial_branding_cfg = build_default_tenant_branding_config(
        name_en=args.name_en.strip(),
        name_ar=args.name_ar.strip(),
        tenant_slug=slug,
        hide_platform_branding=bool(args.hide_platform_branding),
    )

    async with ControlSessionLocal() as ctrl_db:
        tenant_id = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO tenants (
                        slug, custom_domain, name_en, name_ar,
                        institution_type, institution_sector, deployment_mode,
                        db_provisioning_mode, db_host, db_port, db_name,
                        db_user, db_password_encrypted, db_ssl_mode,
                        status, enabled_modules, branding_config,
                        default_locale, currency_code,
                        hide_platform_branding, storage_quota_mb
                    )
                    VALUES (
                        :slug, :custom_domain, :name_en, :name_ar,
                        :institution_type, :institution_sector, :deployment_mode,
                        :db_provisioning_mode, :db_host, :db_port, :db_name,
                        :db_user, :db_password_encrypted, :db_ssl_mode,
                        'PROVISIONING', CAST(:enabled_modules AS jsonb),
                        CAST(:branding_config AS jsonb),
                        :default_locale, :currency_code,
                        :hide_platform_branding, :storage_quota_mb
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "slug": slug,
                    "custom_domain": custom_domain,
                    "name_en": args.name_en.strip(),
                    "name_ar": args.name_ar.strip(),
                    "institution_type": args.institution_type,
                    "institution_sector": args.sector,
                    "deployment_mode": args.deployment_mode,
                    "db_provisioning_mode": provisioning_mode,
                    "db_host": db_host,
                    "db_port": db_port,
                    "db_name": db_name,
                    "db_user": db_user,
                    "db_password_encrypted": encrypted_pwd,
                    "db_ssl_mode": db_ssl_mode,
                    "enabled_modules": json.dumps(enabled_modules),
                    "branding_config": json.dumps(initial_branding_cfg, ensure_ascii=False),
                    "default_locale": args.locale,
                    "currency_code": args.currency.upper(),
                    "hide_platform_branding": bool(args.hide_platform_branding),
                    "storage_quota_mb": int(args.storage_quota_mb),
                },
            )
        ).scalar_one()
        await ctrl_db.commit()

    # Run Alembic tenant migrations and log into tenant_migrations
    mig_result = await _migrate_single_tenant(
        {
            "id": tenant_id,
            "slug": slug,
            "db_host": db_host,
            "db_port": db_port,
            "db_name": db_name,
            "db_user": db_user,
            "db_password_encrypted": encrypted_pwd,
            "db_ssl_mode": db_ssl_mode,
            "schema_version": None,
        }
    )
    if mig_result["status"] != "SUCCEEDED":
        return 1

    # Seed default campuses, bilingual Chart of Accounts, RBAC roles, and academic year
    direct_host, direct_port = _direct_pg_target(db_host, db_port)
    direct_url = _build_asyncpg_url(
        db_user=db_user,
        db_password=db_password,
        db_host=direct_host,
        db_port=direct_port,
        db_name=db_name,
    )
    await seed_tenant_database(
        tenant_db_url=direct_url,
        institution_sector=args.sector,
        institution_type=args.institution_type,
        name_en=args.name_en.strip(),
        name_ar=args.name_ar.strip(),
        tenant_slug=slug,
    )

    async with ControlSessionLocal() as ctrl_db:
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
                    'cli:manage.py', CAST(:tid AS uuid), 'TENANT_PROVISIONED',
                    'tenant', :slug, CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "tid": tenant_id,
                "slug": slug,
                "vals": json.dumps(
                    {
                        "db_name": db_name,
                        "db_host": db_host,
                        "provisioning_mode": provisioning_mode,
                        "sector": args.sector,
                    }
                ),
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(slug, custom_domain)
    print(f"[OK] Provisioned & activated tenant '{slug}' (id={tenant_id}, db={db_name}).")
    return 0


async def verify_isolation() -> int:
    """
    Audits strict Database-per-Tenant isolation:
      1. Every tenant has a unique (db_host, db_port, db_name) tuple.
      2. No tenant points to `erp_control_plane`.
      3. Each active tenant DB is reachable using its own encrypted credentials,
         contains `alembic_version_tenant`, and contains zero control-plane-only tables.
    """
    violations: list[str] = []
    seen_targets: dict[tuple[str, int, str], str] = {}

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, status, db_host, db_port, db_name, db_user,
                           db_password_encrypted, COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                           schema_version
                    FROM tenants
                    ORDER BY slug ASC
                    """
                )
            )
        ).mappings().all()

    if not rows:
        print("[VERIFY] No tenants registered in Control Plane.")
        return 0

    for r in rows:
        slug = r["slug"]
        direct_host, direct_port = _direct_pg_target(r["db_host"], int(r["db_port"]))
        target_key = (direct_host.lower(), direct_port, r["db_name"].lower())

        if r["db_name"].lower() == "erp_control_plane":
            violations.append(f"{slug}: points directly to erp_control_plane")

        if target_key in seen_targets:
            violations.append(
                f"{slug}: shares isolated database {target_key} with '{seen_targets[target_key]}'"
            )
        else:
            seen_targets[target_key] = slug

        if r["status"] != "ACTIVE":
            continue

        try:
            password = decrypt_secret(r["db_password_encrypted"])
            ssl_mode = r["db_ssl_mode"] or "prefer"
            from app.core.tenancy import build_asyncpg_ssl_arg

            ca_pem = decrypt_secret(r["db_ca_cert_encrypted"]) if r.get("db_ca_cert_encrypted") else None
            ssl_arg = build_asyncpg_ssl_arg(ssl_mode, ca_pem)
            conn = await asyncpg.connect(
                host=direct_host,
                port=direct_port,
                database=r["db_name"],
                user=r["db_user"],
                password=password,
                ssl=ssl_arg,
                timeout=10.0,
            )
            try:
                table_rows = await conn.fetch(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    """
                )
                tables = {tr["table_name"] for tr in table_rows}
                leaked = sorted(tables.intersection(_CONTROL_PLANE_ONLY_TABLES))
                if leaked:
                    violations.append(f"{slug}: control-plane tables found in tenant DB: {leaked}")
                if "alembic_version_tenant" not in tables:
                    violations.append(f"{slug}: missing alembic_version_tenant table")
                else:
                    ver = await conn.fetchval("SELECT version_num FROM alembic_version_tenant LIMIT 1")
                    print(
                        f"[PASS] {slug} -> {r['db_name']}@{direct_host}:{direct_port} "
                        f"(tables={len(tables)}, rev={ver})"
                    )
            finally:
                await conn.close()
        except Exception as exc:
            violations.append(f"{slug}: connectivity/audit error -> {exc}")

    if violations:
        print("\n[FAIL] Tenant isolation violations detected:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 1

    print(f"\n[OK] Verified strict database isolation across {len(rows)} tenant(s).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="manage.py",
        description="School ERP SaaS Fleet Operations CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_mig = sub.add_parser(
        "migrate-all-tenants",
        help="Run batched alembic_tenant upgrade head across active tenants",
    )
    p_mig.add_argument("--batch-size", type=int, default=5, help="Concurrent tenants per batch (1-25)")
    p_mig.add_argument("--slug", default=None, help="Optionally migrate a single tenant slug")
    p_mig.add_argument("--dry-run", action="store_true", help="Print targets without executing DDL")

    p_prov = sub.add_parser(
        "provision-tenant",
        help="Provision an isolated PostgreSQL DB, migrate, seed, and activate a tenant",
    )
    p_prov.add_argument("--slug", required=True, help="Subdomain slug (e.g. alnoor-academy)")
    p_prov.add_argument("--name-en", required=True, help="English institution name")
    p_prov.add_argument("--name-ar", required=True, help="Arabic institution name")
    p_prov.add_argument("--sector", choices=["PRIVATE", "PUBLIC"], default="PRIVATE")
    p_prov.add_argument(
        "--type",
        dest="institution_type",
        choices=[
            "K12",
            "K12_SCHOOL",
            "COLLEGE",
            "COLLEGE_UNIVERSITY",
            "MULTI_CAMPUS",
            "MULTI_CAMPUS_GROUP",
            "TRAINING_INSTITUTE",
            "KINDERGARTEN_NURSERY",
        ],
        default="K12",
    )
    p_prov.add_argument(
        "--deployment-mode",
        choices=["CLOUD", "SELF_HOSTED", "HYBRID_EDGE"],
        default="CLOUD",
    )
    p_prov.add_argument("--custom-domain", default=None)
    p_prov.add_argument("--locale", choices=["ar", "en"], default="ar")
    p_prov.add_argument("--currency", default="YER")
    p_prov.add_argument("--hide-platform-branding", action="store_true")
    p_prov.add_argument("--storage-quota-mb", type=int, default=5120)
    p_prov.add_argument("--external-db-host", default=None)
    p_prov.add_argument("--external-db-port", type=int, default=5432)
    p_prov.add_argument("--external-db-name", default=None)
    p_prov.add_argument("--external-db-user", default=None)
    p_prov.add_argument("--external-db-password", default=None)
    p_prov.add_argument("--external-db-ssl-mode", default="require")

    sub.add_parser(
        "verify-isolation",
        help="Audit unique DB ownership, connectivity, and zero control-plane table leakage",
    )

    p_vb = sub.add_parser(
        "verify-backup",
        help="Non-destructive SHA-256 + decrypt + pg_restore --list verification of a backup bundle",
    )
    p_vb.add_argument("--bundle", type=Path, default=None, help="Backup bundle path (defaults to latest daily)")

    p_rt = sub.add_parser(
        "restore-tenant",
        help="Guarded tenant restore (requires --confirm and takes pre-restore safety snapshot first)",
    )
    p_rt.add_argument("--slug", required=True, help="Target tenant slug")
    p_rt.add_argument("--bundle", required=True, type=Path, help="Backup bundle directory")
    p_rt.add_argument("--confirm", action="store_true", help="Explicit confirmation flag")
    return parser


async def _dispatch(args: argparse.Namespace) -> int:
    try:
        if args.command == "migrate-all-tenants":
            return await migrate_all_tenants(
                batch_size=args.batch_size,
                only_slug=args.slug,
                dry_run=args.dry_run,
            )
        if args.command == "provision-tenant":
            return await provision_tenant_cli(args)
        if args.command == "verify-isolation":
            return await verify_isolation()
        if args.command == "verify-backup":
            from backup_and_recovery_manager import BACKUP_ROOT, verify_backup_bundle

            target = args.bundle
            if target is None:
                daily_dir = BACKUP_ROOT / "daily"
                candidates = (
                    sorted([p for p in daily_dir.iterdir() if p.is_dir()], reverse=True)
                    if daily_dir.exists()
                    else []
                )
                if not candidates:
                    print("[ERROR] No daily backup bundle found.", file=sys.stderr)
                    return 1
                target = candidates[0]
            res = verify_backup_bundle(target)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0 if res["valid"] else 1
        if args.command == "restore-tenant":
            if not args.confirm:
                print("[ABORT] Refusing to restore tenant without --confirm.", file=sys.stderr)
                return 2
            from backup_and_recovery_manager import restore_school_from_bundle

            res = await restore_school_from_bundle(slug=args.slug, bundle_dir=args.bundle, take_safety_snapshot=True)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        return 1
    finally:
        await dispose_all_engines()


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    exit_code = asyncio.run(_dispatch(args))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
