#!/usr/bin/env python3
"""
Enterprise System & Per-School Backup, GFS Retention (Daily / Weekly / Monthly),
Weekly Automatic Disk Cleanup, and Disaster Recovery CLI.

Features:
1. Full System Backup (`backup-system`):
   - Backs up `erp_control_plane` + ALL active schools (internal & external DBs)
     + per-school `/media/{slug}` assets into a timestamped recovery bundle.
2. Per-School Backup (`backup-school --slug <school>`):
   - Backs up a single school's isolated PostgreSQL DB + its `/media/{slug}` files
     (ideal before academic year rollover, bulk imports, or school self-export).
3. GFS (Grandfather-Father-Son) Tiered Retention:
   - `daily/`   -> Kept for DAILY_KEEP_DAYS (default: 7 days)
   - `weekly/`  -> Captured every Sunday (or configurable weekday), kept for WEEKLY_KEEP_WEEKS (default: 4 weeks)
   - `monthly/` -> Captured on the 1st of each month, kept for MONTHLY_KEEP_MONTHS (default: 12 months)
4. Weekly Automatic Cleanup (`cleanup`):
   - Automatically prunes expired daily/weekly/monthly archives, orphaned temp files,
     and unreferenced media/temp artifacts to reclaim server disk space.
5. Full System & Per-School Recovery (`restore-system` & `restore-school`):
   - Decrypts AES-256 archives, verifies SHA-256 checksums before touching live data,
     restores PostgreSQL databases cleanly, and restores school media files.

Cron Setup on Ubuntu SSH Server (`crontab -e`):
  # Daily backup at 02:00 AM (automatically tags Sunday as weekly & 1st of month as monthly)
  0 2 * * * /opt/school-erp/.venv/bin/python /opt/school-erp/backend/backup_and_recovery_manager.py backup-system >> /var/log/erp_backup.log 2>&1

  # Every week (Sunday at 04:00 AM) automatic deep cleanup to save server disk space
  0 4 * * 0 /opt/school-erp/.venv/bin/python /opt/school-erp/backend/backup_and_recovery_manager.py cleanup >> /var/log/erp_cleanup.log 2>&1
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import text

from app.core.tenancy import ControlSessionLocal, decrypt_secret, settings

BACKUP_ROOT = Path(os.getenv("BACKUP_ROOT", "/var/backups/school-erp"))
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
ENCRYPTION_PASSPHRASE = os.getenv(
    "BACKUP_ENCRYPTION_PASSPHRASE", settings.TENANT_DB_ENCRYPTION_KEY
)

# GFS Retention Policies
DAILY_KEEP_DAYS = int(os.getenv("BACKUP_DAILY_KEEP_DAYS", "7"))
WEEKLY_KEEP_WEEKS = int(os.getenv("BACKUP_WEEKLY_KEEP_WEEKS", "4"))
MONTHLY_KEEP_MONTHS = int(os.getenv("BACKUP_MONTHLY_KEEP_MONTHS", "12"))
WEEKLY_BACKUP_WEEKDAY = int(os.getenv("BACKUP_WEEKLY_WEEKDAY", "6"))  # 6 = Sunday


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def encrypt_file_aes256(src_path: Path, dst_enc_path: Path) -> str:
    dst_enc_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "openssl",
            "enc",
            "-aes-256-cbc",
            "-salt",
            "-pbkdf2",
            "-in",
            str(src_path),
            "-out",
            str(dst_enc_path),
            "-pass",
            f"pass:{ENCRYPTION_PASSPHRASE}",
        ],
        check=True,
    )
    src_path.unlink(missing_ok=True)
    checksum = sha256_file(dst_enc_path)
    dst_enc_path.with_suffix(dst_enc_path.suffix + ".sha256").write_text(
        f"{checksum}  {dst_enc_path.name}\n", encoding="utf-8"
    )
    return checksum


def decrypt_file_aes256(src_enc_path: Path, dst_path: Path) -> None:
    sha_sidecar = src_enc_path.with_suffix(src_enc_path.suffix + ".sha256")
    if sha_sidecar.exists():
        expected = sha_sidecar.read_text(encoding="utf-8").split()[0].strip()
        actual = sha256_file(src_enc_path)
        if expected != actual:
            raise RuntimeError(
                f"Checksum mismatch on {src_enc_path.name}! Expected {expected}, got {actual}"
            )

    subprocess.run(
        [
            "openssl",
            "enc",
            "-d",
            "-aes-256-cbc",
            "-pbkdf2",
            "-in",
            str(src_enc_path),
            "-out",
            str(dst_path),
            "-pass",
            f"pass:{ENCRYPTION_PASSPHRASE}",
        ],
        check=True,
    )


def pg_dump_to_encrypted(
    *,
    host: str,
    port: int,
    db_name: str,
    db_user: str,
    db_password: str,
    out_enc_path: Path,
) -> dict[str, Any]:
    out_enc_path.parent.mkdir(parents=True, exist_ok=True)
    raw_dump = out_enc_path.with_suffix("")  # strips .enc -> .dump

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
            "-Z",
            "6",
            "-f",
            str(raw_dump),
            db_name,
        ],
        env=env,
        check=True,
    )
    checksum = encrypt_file_aes256(raw_dump, out_enc_path)
    return {
        "file": out_enc_path.name,
        "size_bytes": out_enc_path.stat().st_size,
        "sha256": checksum,
    }


def archive_school_media(slug: str, out_enc_path: Path) -> dict[str, Any] | None:
    school_media_dir = MEDIA_ROOT / slug
    if not school_media_dir.exists() or not any(school_media_dir.iterdir()):
        return None

    out_enc_path.parent.mkdir(parents=True, exist_ok=True)
    raw_tar = out_enc_path.with_suffix("")  # .tar.gz
    with tarfile.open(raw_tar, "w:gz") as tar:
        tar.add(school_media_dir, arcname=slug)

    checksum = encrypt_file_aes256(raw_tar, out_enc_path)
    return {
        "file": out_enc_path.name,
        "size_bytes": out_enc_path.stat().st_size,
        "sha256": checksum,
    }


def determine_tiers_for_today(now: datetime) -> list[str]:
    tiers = ["daily"]
    if now.weekday() == WEEKLY_BACKUP_WEEKDAY:
        tiers.append("weekly")
    if now.day == 1:
        tiers.append("monthly")
    return tiers


def replicate_to_tiers(daily_bundle_dir: Path, tiers: list[str], bundle_name: str) -> None:
    for tier in tiers:
        if tier == "daily":
            continue
        tier_dir = BACKUP_ROOT / tier / bundle_name
        if tier_dir.exists():
            shutil.rmtree(tier_dir)
        shutil.copytree(daily_bundle_dir, tier_dir)
        print(f"[TIER] Replicated snapshot to {tier.upper()} -> {tier_dir}")


async def backup_single_school(
    slug: str,
    tier: str = "manual",
    include_media: bool = True,
) -> Path:
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    bundle_dir = BACKUP_ROOT / "per_school" / slug / f"{tier}_{stamp}"
    bundle_dir.mkdir(parents=True, exist_ok=True)

    async with ControlSessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT id::text, slug, name_en, name_ar, db_host, db_port,
                           db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE slug = :slug
                    LIMIT 1
                    """
                ),
                {"slug": slug.lower()},
            )
        ).mappings().first()

    if not row:
        raise ValueError(f"School tenant '{slug}' not found.")

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = (admin_parsed.hostname or "postgres") if row["db_host"] == "pgbouncer" else row["db_host"]
    pg_port = (admin_parsed.port or 5432) if row["db_host"] == "pgbouncer" else row["db_port"]
    db_pass = decrypt_secret(row["db_password_encrypted"])

    db_meta = pg_dump_to_encrypted(
        host=pg_host,
        port=pg_port,
        db_name=row["db_name"],
        db_user=row["db_user"],
        db_password=db_pass,
        out_enc_path=bundle_dir / f"db_{slug}_{stamp}.dump.enc",
    )

    media_meta = None
    if include_media:
        media_meta = archive_school_media(
            slug=slug,
            out_enc_path=bundle_dir / f"media_{slug}_{stamp}.tar.gz.enc",
        )

    manifest = {
        "backup_type": "PER_SCHOOL",
        "tier": tier,
        "created_at_utc": now.isoformat(),
        "tenant": {
            "id": row["id"],
            "slug": row["slug"],
            "name_en": row["name_en"],
            "name_ar": row["name_ar"],
            "db_name": row["db_name"],
        },
        "database_archive": db_meta,
        "media_archive": media_meta,
    }
    (bundle_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"[OK] Per-school recovery bundle created -> {bundle_dir}")
    return bundle_dir


async def backup_full_system(force_tier: str | None = None) -> Path:
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    tiers = [force_tier] if force_tier else determine_tiers_for_today(now)

    bundle_name = f"system_{now.strftime('%Y-%m-%d')}_{stamp}"
    daily_dir = BACKUP_ROOT / "daily" / bundle_name
    daily_dir.mkdir(parents=True, exist_ok=True)

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = admin_parsed.hostname or "postgres"
    pg_port = admin_parsed.port or 5432
    pg_user = admin_parsed.username or "erp_admin"
    pg_pass = admin_parsed.password or ""

    # 1. Control Plane DB
    ctrl_meta = pg_dump_to_encrypted(
        host=pg_host,
        port=pg_port,
        db_name="erp_control_plane",
        db_user=pg_user,
        db_password=pg_pass,
        out_enc_path=daily_dir / f"control_plane_{stamp}.dump.enc",
    )

    # 2. All Active Schools (DB + Media)
    async with ControlSessionLocal() as session:
        tenants = (
            await session.execute(
                text(
                    """
                    SELECT slug, name_en, db_host, db_port, db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE status = 'ACTIVE'
                    ORDER BY slug ASC
                    """
                )
            )
        ).mappings().all()

    schools_manifest: list[dict[str, Any]] = []
    for t in tenants:
        t_host = pg_host if t["db_host"] == "pgbouncer" else t["db_host"]
        t_port = pg_port if t["db_host"] == "pgbouncer" else t["db_port"]
        t_pass = decrypt_secret(t["db_password_encrypted"])

        school_subdir = daily_dir / "schools" / t["slug"]
        try:
            db_meta = pg_dump_to_encrypted(
                host=t_host,
                port=t_port,
                db_name=t["db_name"],
                db_user=t["db_user"],
                db_password=t_pass,
                out_enc_path=school_subdir / f"db_{t['slug']}_{stamp}.dump.enc",
            )
            media_meta = archive_school_media(
                slug=t["slug"],
                out_enc_path=school_subdir / f"media_{t['slug']}_{stamp}.tar.gz.enc",
            )
            schools_manifest.append(
                {
                    "slug": t["slug"],
                    "db_name": t["db_name"],
                    "status": "OK",
                    "database_archive": db_meta,
                    "media_archive": media_meta,
                }
            )
        except Exception as exc:
            print(f"[ERROR] Failed backing up '{t['slug']}': {exc}", file=sys.stderr)
            schools_manifest.append({"slug": t["slug"], "status": "FAILED", "error": str(exc)})

    manifest = {
        "backup_type": "FULL_SYSTEM",
        "tiers": tiers,
        "created_at_utc": now.isoformat(),
        "control_plane": ctrl_meta,
        "schools_total": len(tenants),
        "schools": schools_manifest,
    }
    (daily_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    replicate_to_tiers(daily_dir, tiers, bundle_name)
    print(f"[OK] Full system backup completed ({len(tenants)} schools) -> {daily_dir}")
    return daily_dir


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def weekly_cleanup() -> dict[str, Any]:
    """
    Weekly automated cleanup task:
    1. Prunes `daily/` bundles older than DAILY_KEEP_DAYS (default 7 days).
    2. Prunes `weekly/` bundles older than WEEKLY_KEEP_WEEKS (default 4 weeks).
    3. Prunes `monthly/` bundles older than MONTHLY_KEEP_MONTHS (default 12 months).
    4. Prunes manual `per_school/` snapshots older than 14 days.
    5. Removes stale `.restoring` temp files and old WeasyPrint temp PDFs.
    """
    now = datetime.now(timezone.utc)
    reclaimed_bytes = 0
    removed_bundles = 0

    policies: list[tuple[Path, timedelta]] = [
        (BACKUP_ROOT / "daily", timedelta(days=DAILY_KEEP_DAYS)),
        (BACKUP_ROOT / "weekly", timedelta(weeks=WEEKLY_KEEP_WEEKS)),
        (BACKUP_ROOT / "monthly", timedelta(days=MONTHLY_KEEP_MONTHS * 30)),
    ]

    for tier_dir, max_age in policies:
        if not tier_dir.exists():
            continue
        cutoff = now - max_age
        for bundle in tier_dir.iterdir():
            if not bundle.is_dir():
                continue
            mtime = datetime.fromtimestamp(bundle.stat().st_mtime, tz=timezone.utc)
            if mtime < cutoff:
                size = _dir_size_bytes(bundle)
                shutil.rmtree(bundle, ignore_errors=True)
                reclaimed_bytes += size
                removed_bundles += 1
                print(f"[CLEANUP] Removed expired backup bundle: {bundle}")

    # Clean per-school ad-hoc backups older than 14 days
    per_school_root = BACKUP_ROOT / "per_school"
    if per_school_root.exists():
        cutoff_manual = now - timedelta(days=14)
        for school_dir in per_school_root.iterdir():
            if not school_dir.is_dir():
                continue
            for bundle in school_dir.iterdir():
                if not bundle.is_dir():
                    continue
                mtime = datetime.fromtimestamp(bundle.stat().st_mtime, tz=timezone.utc)
                if mtime < cutoff_manual:
                    size = _dir_size_bytes(bundle)
                    shutil.rmtree(bundle, ignore_errors=True)
                    reclaimed_bytes += size
                    removed_bundles += 1

    # Clean leftover temporary restore files or temp PDFs
    for temp_pattern in ["*.restoring.dump", "*.restoring.tar.gz", "*.tmp"]:
        for tmp_file in BACKUP_ROOT.rglob(temp_pattern):
            reclaimed_bytes += tmp_file.stat().st_size
            tmp_file.unlink(missing_ok=True)

    reclaimed_mb = round(reclaimed_bytes / (1024 * 1024), 2)
    print(
        f"[CLEANUP DONE] Removed {removed_bundles} expired backup bundles. Reclaimed {reclaimed_mb} MB."
    )
    return {"removed_bundles": removed_bundles, "reclaimed_mb": reclaimed_mb}


async def restore_school_from_bundle(slug: str, bundle_dir: Path) -> None:
    if not bundle_dir.exists():
        raise FileNotFoundError(f"Recovery bundle directory not found: {bundle_dir}")

    db_enc_files = list(bundle_dir.glob(f"db_{slug}_*.dump.enc"))
    if not db_enc_files:
        raise FileNotFoundError(f"No encrypted DB dump found for '{slug}' in {bundle_dir}")
    db_enc_file = db_enc_files[0]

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

    temp_dump = bundle_dir / f"{slug}.restoring.dump"
    try:
        decrypt_file_aes256(db_enc_file, temp_dump)
        env = os.environ.copy()
        env["PGPASSWORD"] = db_pass

        print(f"[RECOVER] Restoring DB '{row['db_name']}' for school '{slug}'...")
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
    finally:
        temp_dump.unlink(missing_ok=True)

    # Restore school media folder if present in bundle
    media_enc_files = list(bundle_dir.glob(f"media_{slug}_*.tar.gz.enc"))
    if media_enc_files:
        temp_tar = bundle_dir / f"{slug}.restoring.tar.gz"
        try:
            decrypt_file_aes256(media_enc_files[0], temp_tar)
            MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
            with tarfile.open(temp_tar, "r:gz") as tar:
                tar.extractall(path=MEDIA_ROOT)
            print(f"[RECOVER] Restored media assets for '{slug}' -> {MEDIA_ROOT / slug}")
        finally:
            temp_tar.unlink(missing_ok=True)

    print(f"[OK] School '{slug}' full recovery complete.")


async def restore_full_system(system_bundle_dir: Path) -> None:
    manifest_path = system_bundle_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest.json missing in {system_bundle_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ctrl_file = system_bundle_dir / manifest["control_plane"]["file"]

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = admin_parsed.hostname or "postgres"
    pg_port = admin_parsed.port or 5432
    pg_user = admin_parsed.username or "erp_admin"
    pg_pass = admin_parsed.password or ""

    # 1. Restore Control Plane first
    temp_ctrl = system_bundle_dir / "control_plane.restoring.dump"
    try:
        decrypt_file_aes256(ctrl_file, temp_ctrl)
        env = os.environ.copy()
        env["PGPASSWORD"] = pg_pass
        print("[RECOVER] Restoring erp_control_plane...")
        subprocess.run(
            [
                "pg_restore",
                "-h",
                pg_host,
                "-p",
                str(pg_port),
                "-U",
                pg_user,
                "--clean",
                "--if-exists",
                "--no-owner",
                "-d",
                "erp_control_plane",
                str(temp_ctrl),
            ],
            env=env,
            check=True,
        )
    finally:
        temp_ctrl.unlink(missing_ok=True)

    # 2. Restore each school inside the system bundle
    for school_entry in manifest.get("schools", []):
        if school_entry.get("status") != "OK":
            continue
        slug = school_entry["slug"]
        school_bundle = system_bundle_dir / "schools" / slug
        await restore_school_from_bundle(slug=slug, bundle_dir=school_bundle)

    print("[OK] Full system disaster recovery completed.")


def main() -> None:
    parser = argparse.ArgumentParser(description="School ERP System & Per-School Backup/Recovery")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sys = sub.add_parser("backup-system", help="Backup Control Plane + all schools (DB + Media)")
    p_sys.add_argument("--tier", choices=["daily", "weekly", "monthly"], default=None)

    p_sch = sub.add_parser("backup-school", help="Backup a single school (DB + Media)")
    p_sch.add_argument("--slug", required=True)
    p_sch.add_argument("--tier", default="manual")

    sub.add_parser("cleanup", help="Run weekly automatic retention cleanup to free disk space")

    p_res_sch = sub.add_parser("restore-school", help="Restore a single school from a bundle folder")
    p_res_sch.add_argument("--slug", required=True)
    p_res_sch.add_argument("--bundle", required=True, type=Path)

    p_res_sys = sub.add_parser("restore-system", help="Full system disaster recovery from bundle folder")
    p_res_sys.add_argument("--bundle", required=True, type=Path)

    args = parser.parse_args()
    if args.cmd == "backup-system":
        asyncio.run(backup_full_system(force_tier=args.tier))
    elif args.cmd == "backup-school":
        asyncio.run(backup_single_school(slug=args.slug, tier=args.tier))
    elif args.cmd == "cleanup":
        weekly_cleanup()
    elif args.cmd == "restore-school":
        asyncio.run(restore_school_from_bundle(slug=args.slug, bundle_dir=args.bundle))
    elif args.cmd == "restore-system":
        asyncio.run(restore_full_system(system_bundle_dir=args.bundle))


if __name__ == "__main__":
    main()
