"""Add missing foreign-key indexes dynamically across public tenant tables (SCH-MED-001).

Note: For zero-lock execution on large live production databases, prefer running
`backend/scripts/apply_fk_indexes_concurrently.py --apply` first; this migration
uses `IF NOT EXISTS` so it is a fast idempotent no-op once indexes are present.

Revision ID: 0046_add_missing_fk_indexes
Revises: 0045_yemen_ministry_integration_and_accreditation
Create Date: 2026-12-29
"""
from __future__ import annotations

from alembic import op

revision = "0046_add_missing_fk_indexes"
down_revision = "0045_yemen_ministry_integration_and_accreditation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE
            rec RECORD;
            idx_name TEXT;
            col_list TEXT;
            raw_name TEXT;
        BEGIN
            FOR rec IN
                WITH fk_cols AS (
                    SELECT
                        ns.nspname AS schema_name,
                        rel.relname AS table_name,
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
                SELECT fk.schema_name, fk.table_name, fk.col_names
                FROM fk_cols fk
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM pg_index idx
                    WHERE idx.indrelid = fk.table_oid
                      AND idx.indisvalid
                      AND idx.indpred IS NULL
                      AND (idx.indkey::int2[])[0:array_length(fk.fk_attnums, 1) - 1] = fk.fk_attnums
                )
                ORDER BY fk.table_name
            LOOP
                raw_name := 'ix_fk_' || rec.table_name || '_' || array_to_string(rec.col_names, '_');
                IF length(raw_name) <= 63 THEN
                    idx_name := raw_name;
                ELSE
                    idx_name := left(raw_name, 54) || '_' || left(md5(raw_name), 8);
                END IF;
                SELECT string_agg(quote_ident(c), ', ') INTO col_list FROM unnest(rec.col_names) AS c;
                EXECUTE format(
                    'CREATE INDEX IF NOT EXISTS %I ON %I.%I (%s)',
                    idx_name,
                    rec.schema_name,
                    rec.table_name,
                    col_list
                );
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    # Intentionally non-destructive: FK indexes are safe additive performance structures.
    pass
