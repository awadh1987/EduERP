"""Alembic async migration environment for Isolated School Tenant DBs (`tenant_{school_id}`)."""
from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = None


def _resolve_tenant_db_url() -> tuple[str, dict[str, Any]]:
    """
    Resolves the target tenant PostgreSQL URL from:
      1. CLI `-x tenant_db_url=...` (used by provisioning & fleet migrator)
      2. `TENANT_DATABASE_URL` or `EDGE_TENANT_DB_URL` environment variable
      3. Fallback `sqlalchemy.url` in alembic_tenant.ini
    Also supports `-x db_ssl_mode=require` for external dedicated PostgreSQL servers.
    """
    x_args = context.get_x_argument(as_dictionary=True)
    url = (
        x_args.get("tenant_db_url")
        or os.getenv("TENANT_DATABASE_URL")
        or os.getenv("EDGE_TENANT_DB_URL")
        or config.get_main_option("sqlalchemy.url")
    )
    ssl_mode = (x_args.get("db_ssl_mode") or os.getenv("TENANT_DB_SSL_MODE", "prefer")).lower()
    connect_args: dict[str, Any] = {}
    if ssl_mode in {"require", "verify-ca", "verify-full"}:
        connect_args["ssl"] = "require"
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


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table=config.get_main_option("version_table", "alembic_version_tenant"),
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    url, connect_args = _resolve_tenant_db_url()
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = url

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
