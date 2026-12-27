"""Alembic migration environment for the Control Plane (`erp_control_plane`).

Uses synchronous `psycopg2` for DDL migrations so multi-statement SQL blocks in
`op.execute(...)` execute cleanly without `asyncpg` prepared-statement limits,
while keeping application runtime connections on `asyncpg`.
"""
from __future__ import annotations

import os
from logging.config import fileConfig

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


def _resolve_control_db_url() -> str:
    x_args = context.get_x_argument(as_dictionary=True)
    if x_args.get("control_db_url"):
        return _to_sync_psycopg2_url(x_args["control_db_url"])
    env_url = os.getenv("CONTROL_DATABASE_URL")
    if env_url:
        return _to_sync_psycopg2_url(env_url)
    return _to_sync_psycopg2_url(config.get_main_option("sqlalchemy.url"))


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emits raw SQL without DB connection)."""
    url = _resolve_control_db_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        version_table=config.get_main_option("version_table", "alembic_version_control"),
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
    version_table = config.get_main_option("version_table", "alembic_version_control")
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
    connectable = create_engine(
        _resolve_control_db_url(),
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        do_run_migrations(connection)

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
