#!/usr/bin/env python3
"""
Automated Nightly Backup & Restore CLI for Multi-Tenant School ERP.
- Dumps `erp_control_plane` and every isolated school PostgreSQL database
  (both internal managed DBs and external dedicated DB hosts).
- Compresses with custom pg_dump format (-Fc), encrypts via AES-256 (Fernet/OpenSSL),
  and prunes backups older than RETENTION_DAYS.
- Supports single-school point-in-time restore (`restore --slug ... --file ...`).

Cron example (run daily at 02:30 AM):
30 2 * * * /opt/school-erp/.venv/bin/python /opt/school-erp/backend/backup_all_tenants.py backup >> /var/log/erp_backup.log 2>&1
"""
from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import text

from app.core.tenancy import ControlSessionLocal, decrypt_secret, settings

BACKUP_ROOT = Path(os.getenv("BACKUP_ROOT", "/var/backups/school-erp"))
RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "14"))
BACKUP_ENCRYPTION_PASSPHRASE = os.getenv(
    "BACKUP_ENCRYPTION_PASSPHRASE", settings.TENANT_DB_ENCRYPTION_KEY
)


def run_pg_dump_encrypted(
    *,
    host: str,
    port: int,
    db_name: str,
    db_user: str,
    db_password: str,
    output_enc_path: Path,
) -> None:
    output_enc_path.parent.mkdir(parents=True, exist_ok=True)
    raw_dump_path = output_enc_path.with_suffix("")  # .dump before .enc

    env = os.environ.copy()
    env["PGPASSWORD"] = db_password

    subprocess.run(
        [
            "pg_dump",
            "-h",
            host,
            "-p",
            str(port),
            "-U",
            db_user,
            "-Fc",
            "-f",
            str(raw_dump_path),
            db_name,
        ],
        env=env,
        check=True,
    )

    # Encrypt dump with AES-256-CBC + PBKDF2 via OpenSSL
    subprocess.run(
        [
            "openssl",
            "enc",
            "-aes-256-cbc",
            "-salt",
            "-pbkdf2",
            "-in",
            str(raw_dump_path),
            "-out",
            str(output_enc_path),
            "-pass",
            f"pass:{BACKUP_ENCRYPTION_PASSPHRASE}",
        ],
        check=True,
    )
    raw_dump_path.unlink(missing_ok=True)


def prune_old_backups(base_dir: Path, retention_days: int) -> int:
    if not base_dir.exists():
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    removed = 0
    for file_path in base_dir.rglob("*.dump.enc"):
        mtime = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc)
        if mtime < cutoff:
            file_path.unlink(missing_ok=True)
            removed += 1
    return removed


async def backup_all() -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    day_folder = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    target_dir = BACKUP_ROOT / day_folder

    # 1. Backup Control Plane DB (direct port 5432, bypassing PgBouncer)
    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = admin_parsed.hostname or "postgres"
    pg_port = admin_parsed.port or 5432
    pg_user = admin_parsed.username or "erp_admin"
    pg_pass = admin_parsed.password or ""

    ctrl_out = target_dir / f"erp_control_plane_{stamp}.dump.enc"
    print(f"[BACKUP] Control Plane -> {ctrl_out}")
    run_pg_dump_encrypted(
        host=pg_host,
        port=pg_port,
        db_name="erp_control_plane",
        db_user=pg_user,
        db_password=pg_pass,
        output_enc_path=ctrl_out,
    )

    # 2. Query all ACTIVE tenants (both internal and external DB servers)
    async with ControlSessionLocal() as session:
        tenants = (
            await session.execute(
                text(
                    """
                    SELECT slug, db_host, db_port, db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE status = 'ACTIVE'
                    ORDER BY slug ASC
                    """
                )
            )
        ).mappings().all()

    success_count = 0
    for t in tenants:
        # Route internal pgbouncer tenants to direct postgres host for pg_dump
        t_host = pg_host if t["db_host"] == "pgbouncer" else t["db_host"]
        t_port = pg_port if t["db_host"] == "pgbouncer" else t["db_port"]
        t_pass = decrypt_secret(t["db_password_encrypted"])

        out_file = target_dir / f"tenant_{t['slug']}_{stamp}.dump.enc"
        try:
            print(f"[BACKUP] School '{t['slug']}' ({t['db_name']}@{t_host}) -> {out_file}")
            run_pg_dump_encrypted(
                host=t_host,
                port=t_port,
                db_name=t["db_name"],
                db_user=t["db_user"],
                db_password=t_pass,
                output_enc_path=out_file,
            )
            success_count += 1
        except Exception as exc:
            print(f"[ERROR] Failed backing up '{t['slug']}': {exc}", file=sys.stderr)

    pruned = prune_old_backups(BACKUP_ROOT, RETENTION_DAYS)
    print(
        f"[DONE] Backed up {success_count}/{len(tenants)} schools. Pruned {pruned} expired files."
    )


async def restore_tenant(slug: str, encrypted_file: Path) -> None:
    if not encrypted_file.exists():
        raise FileNotFoundError(f"Backup file not found: {encrypted_file}")

    async with ControlSessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT db_host, db_port, db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE slug = :slug
                    LIMIT 1
                    """
                ),
                {"slug": slug.lower()},
            )
        ).mappings().first()

    if not row:
        raise ValueError(f"Tenant '{slug}' not found in Control Plane.")

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = (admin_parsed.hostname or "postgres") if row["db_host"] == "pgbouncer" else row["db_host"]
    pg_port = (admin_parsed.port or 5432) if row["db_host"] == "pgbouncer" else row["db_port"]
    db_pass = decrypt_secret(row["db_password_encrypted"])

    temp_dump = encrypted_file.with_suffix(".restoring.dump")
    try:
        subprocess.run(
            [
                "openssl",
                "enc",
                "-d",
                "-aes-256-cbc",
                "-pbkdf2",
                "-in",
                str(encrypted_file),
                "-out",
                str(temp_dump),
                "-pass",
                f"pass:{BACKUP_ENCRYPTION_PASSPHRASE}",
            ],
            check=True,
        )

        env = os.environ.copy()
        env["PGPASSWORD"] = db_pass

        print(f"[RESTORE] Restoring '{slug}' into {row['db_name']}@{pg_host}...")
        subprocess.run(
            [
                "pg_restore",
                "-h",
                pg_host,
                "-p",
                str(pg_port),
                "-U",
                row["db_user"],
                "--clean",
                "--if-exists",
                "--no-owner",
                "-d",
                row["db_name"],
                str(temp_dump),
            ],
            env=env,
            check=True,
        )
        print(f"[OK] Restore completed for '{slug}'.")
    finally:
        temp_dump.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="School ERP Backup & Restore Tool")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("backup", help="Encrypted backup of Control Plane + all school DBs")

    p_restore = sub.add_parser("restore", help="Decrypt and restore a single school DB")
    p_restore.add_argument("--slug", required=True, help="School slug")
    p_restore.add_argument("--file", required=True, type=Path, help="Path to .dump.enc file")

    args = parser.parse_args()
    if args.cmd == "backup":
        asyncio.run(backup_all())
    elif args.cmd == "restore":
        asyncio.run(restore_tenant(args.slug, args.file))


if __name__ == "__main__":
    main()
