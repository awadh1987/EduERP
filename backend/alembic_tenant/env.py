"""Alembic migration environment for Isolated School Tenant DBs (`tenant_{school_id}`).

Uses synchronous `psycopg2` for DDL migrations so multi-statement SQL blocks in
`op.execute(...)` execute cleanly without `asyncpg` prepared-statement limits,
while keeping application runtime connections on `asyncpg`.
"""
from __future__ import annotations

import os
from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import Connection, make_url

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = None


def _to_sync_psycopg2_url(raw_url: str) -> str:
    parsed = make_url(raw_url)
    if parsed.drivername in {"postgresql+asyncpg", "postgresql", "postgres"}:
        parsed = parsed.set(drivername="postgresql+psycopg2")
    query = dict(parsed.query)
    if "ssl" in query and "sslmode" not in query:
        ssl_val = str(query.pop("ssl")).lower()
        if ssl_val == "true":
            query["sslmode"] = "require"
        elif ssl_val == "false":
            query["sslmode"] = "disable"
        else:
            query["sslmode"] = ssl_val
        parsed = parsed.set(query=query)
    return parsed.render_as_string(hide_password=False)


def _resolve_tenant_db_url() -> tuple[str, dict[str, Any]]:
    """
    Resolves the target tenant PostgreSQL URL from:
      1. CLI `-x tenant_db_url=...` (used by provisioning & fleet migrator)
      2. `TENANT_DATABASE_URL` or `EDGE_TENANT_DB_URL` environment variable
      3. Fallback `sqlalchemy.url` in alembic_tenant.ini
    Also supports `-x db_ssl_mode=require` for external dedicated PostgreSQL servers.
    """
    x_args = context.get_x_argument(as_dictionary=True)
    raw_url = (
        x_args.get("tenant_db_url")
        or os.getenv("TENANT_DATABASE_URL")
        or os.getenv("EDGE_TENANT_DB_URL")
        or config.get_main_option("sqlalchemy.url")
    )
    url = _to_sync_psycopg2_url(raw_url)
    ssl_mode = (x_args.get("db_ssl_mode") or os.getenv("TENANT_DB_SSL_MODE", "prefer")).lower()
    connect_args: dict[str, Any] = {}
    if ssl_mode in {"require", "verify-ca", "verify-full"}:
        connect_args["sslmode"] = ssl_mode
    return url, connect_args


def run_migrations_offline() -> None:
    url, _ = _resolve_tenant_db_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        version_table=config.get_main_option("version_table", "alembic_version_tenant"),
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def _ensure_version_table_width(connection: Connection, version_table: str) -> None:
    """Ensure Alembic's version_num column can store descriptive revision IDs (>32 chars)."""
    connection.exec_driver_sql(
        f'CREATE TABLE IF NOT EXISTS "{version_table}" ('
        f'version_num VARCHAR(128) NOT NULL, '
        f'CONSTRAINT "{version_table}_pkc" PRIMARY KEY (version_num)'
        f")"
    )
    connection.exec_driver_sql(
        f'ALTER TABLE "{version_table}" ALTER COLUMN version_num TYPE VARCHAR(128)'
    )


def do_run_migrations(connection: Connection) -> None:
    version_table = config.get_main_option("version_table", "alembic_version_tenant")
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table=version_table,
        compare_type=True,
    )

    with context.begin_transaction():
        _ensure_version_table_width(connection, version_table)
        context.run_migrations()


def run_migrations_online() -> None:
    url, connect_args = _resolve_tenant_db_url()
    connectable = create_engine(
        url,
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    with connectable.connect() as connection:
        do_run_migrations(connection)

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
