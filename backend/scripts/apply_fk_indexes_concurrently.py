#!/usr/bin/env python3
"""Zero-Lock Foreign-Key Index Generator & Applier (SCH-MED-001).

Discovers unindexed foreign-key columns in a PostgreSQL tenant database via
`pg_constraint` / `pg_index` and either prints (`--dry-run`, default) or
applies (`--apply`, autocommit=True) `CREATE INDEX CONCURRENTLY IF NOT EXISTS`.

Usage:
  PYTHONDONTWRITEBYTECODE=1 python3 backend/scripts/apply_fk_indexes_concurrently.py --dsn "$TENANT_DB_URL"
  PYTHONDONTWRITEBYTECODE=1 python3 backend/scripts/apply_fk_indexes_concurrently.py --dsn "$TENANT_DB_URL" --apply
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys

DISCOVERY_SQL = """
WITH fk_cols AS (
    SELECT
        con.oid AS constraint_oid,
        ns.nspname AS schema_name,
        rel.relname AS table_name,
        con.conname AS constraint_name,
        con.conrelid AS table_oid,
        con.conkey AS fk_attnums,
        ARRAY(
            SELECT a.attname::text
            FROM unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord)
            JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
            ORDER BY k.ord
        ) AS col_names
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace ns ON ns.oid = rel.relnamespace
    WHERE con.contype = 'f'
      AND ns.nspname = 'public'
      AND rel.relkind = 'r'
)
SELECT
    fk.schema_name,
    fk.table_name,
    fk.constraint_name,
    fk.col_names
FROM fk_cols fk
WHERE NOT EXISTS (
    SELECT 1
    FROM pg_index idx
    WHERE idx.indrelid = fk.table_oid
      AND idx.indisvalid
      AND idx.indpred IS NULL
      AND (idx.indkey::int2[])[0:array_length(fk.fk_attnums, 1) - 1] = fk.fk_attnums
)
ORDER BY fk.table_name, fk.constraint_name;
"""

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def build_index_name(table_name: str, col_names: list[str]) -> str:
    raw = f"ix_fk_{table_name}_{'_'.join(col_names)}"
    if len(raw) <= 63:
        return raw
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    return f"{raw[:54]}_{digest}"


def build_create_index_sql(schema: str, table: str, cols: list[str], *, concurrently: bool = True) -> str:
    for ident in (schema, table, *cols):
        if not _SAFE_IDENT_RE.match(ident):
            raise ValueError(f"Unsafe SQL identifier rejected: {ident!r}")
    idx_name = build_index_name(table, cols)
    col_list = ", ".join(f'"{c}"' for c in cols)
    mode = "CONCURRENTLY " if concurrently else ""
    return f'CREATE INDEX {mode}IF NOT EXISTS "{idx_name}" ON "{schema}"."{table}" ({col_list});'


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply missing FK indexes concurrently (zero-lock).")
    parser.add_argument("--dsn", default=os.getenv("TENANT_DATABASE_URL", ""), help="PostgreSQL DSN")
    parser.add_argument("--apply", action="store_true", help="Execute DDL (default is --dry-run)")
    args = parser.parse_args()

    if not args.dsn:
        print("ERROR: --dsn or TENANT_DATABASE_URL is required.", file=sys.stderr)
        return 2

    import psycopg2

    dsn = args.dsn.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg2://", "postgresql://")
    conn = psycopg2.connect(dsn)
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(DISCOVERY_SQL)
            rows = cur.fetchall()

        print(f"Discovered {len(rows)} unindexed foreign key constraint(s).")
        statements = [build_create_index_sql(r[0], r[1], list(r[3]), concurrently=True) for r in rows]
        if not args.apply:
            for stmt in statements:
                print(stmt)
            print("DRY-RUN complete. Pass --apply during a maintenance window to create indexes.")
            return 0

        applied = 0
        with conn.cursor() as cur:
            for stmt in statements:
                cur.execute(stmt)
                applied += 1
        print(f"Applied {applied} concurrent FK index(es).")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
