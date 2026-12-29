#!/usr/bin/env python3
"""
Enterprise System & Per-School Backup, GFS Retention (Daily / Weekly / Monthly),
Non-Destructive Dry-Run Verification (`verify-backup`), Guarded Pre-Snapshot Restore,
and Disaster Recovery CLI.
"""
from __future__ import annotations

import argparse
import asyncio

def _run_cli_async(coro):
    async def _runner():
        try:
            return await coro
        finally:
            import gc
            from sqlalchemy.ext.asyncio import AsyncEngine
            for obj in list(gc.get_objects()):
                if isinstance(obj, AsyncEngine):
                    try:
                        await obj.dispose()
                    except Exception:
                        pass
    return asyncio.run(_runner())

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import text

from app.core.tenancy import ControlSessionLocal, decrypt_secret, settings

BACKUP_ROOT = Path(os.getenv("BACKUP_ROOT", "/opt/school-erp/backups"))
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/opt/school-erp/media"))
ENCRYPTION_PASSPHRASE = os.getenv(
    "BACKUP_ENCRYPTION_PASSPHRASE",
    settings.TENANT_DB_ENCRYPTION_KEY or settings.DB_ENCRYPTION_KEY,
)
ENCRYPTION_CIPHER = "AES-256-CBC-PBKDF2"

DAILY_KEEP_DAYS = int(os.getenv("BACKUP_DAILY_KEEP_DAYS", "14"))
WEEKLY_KEEP_WEEKS = int(os.getenv("BACKUP_WEEKLY_KEEP_WEEKS", "4"))
MONTHLY_KEEP_MONTHS = int(os.getenv("BACKUP_MONTHLY_KEEP_MONTHS", "12"))
WEEKLY_BACKUP_WEEKDAY = int(os.getenv("BACKUP_WEEKLY_WEEKDAY", "6"))  # 6 = Sunday


def _get_passphrase() -> str:
    pw = (
        os.getenv("BACKUP_ENCRYPTION_PASSPHRASE")
        or ENCRYPTION_PASSPHRASE
        or settings.TENANT_DB_ENCRYPTION_KEY
        or settings.DB_ENCRYPTION_KEY
        or ""
    ).strip()
    if not pw:
        raise RuntimeError("Backup encryption passphrase is not configured.")
    return pw


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def encrypt_file_aes256(src_path: Path, dst_enc_path: Path) -> str:
    dst_enc_path.parent.mkdir(parents=True, exist_ok=True)
    passphrase = _get_passphrase()
    env = os.environ.copy()
    env["BACKUP_OPENSSL_PASS"] = passphrase
    subprocess.run(
        [
            "openssl",
            "enc",
            "-aes-256-cbc",
            "-salt",
            "-pbkdf2",
            "-iter",
            "100000",
            "-in",
            str(src_path),
            "-out",
            str(dst_enc_path),
            "-pass",
            "env:BACKUP_OPENSSL_PASS",
        ],
        env=env,
        check=True,
    )
    src_path.unlink(missing_ok=True)
    checksum = sha256_file(dst_enc_path)
    dst_enc_path.with_suffix(dst_enc_path.suffix + ".sha256").write_text(
        f"{checksum}  {dst_enc_path.name}\n", encoding="utf-8"
    )
    return checksum


def _safe_extract_tar(
    tar: tarfile.TarFile,
    dest: Path,
    *,
    expected_top_dir: str | None = None,
) -> None:
    """Safely validates every tar member against traversal/symlink attacks before extraction (SCH-CRIT-007)."""
    dest_resolved = dest.resolve()
    members = tar.getmembers()
    for member in members:
        name = member.name.replace("\\", "/")
        if not name or name.startswith("/") or "\x00" in name:
            raise ValueError(f"Unsafe tar member path rejected: {member.name!r}")
        parts = Path(name).parts
        if any(part == ".." for part in parts):
            raise ValueError(f"Tar path traversal member rejected: {member.name!r}")
        if member.issym() or member.islnk() or member.isdev() or member.isfifo():
            raise ValueError(f"Unsafe tar member type (link/device/fifo) rejected: {member.name!r}")
        if expected_top_dir and parts and parts[0] != expected_top_dir:
            raise ValueError(
                f"Tar member {member.name!r} escapes expected tenant directory {expected_top_dir!r}"
            )
        target_path = (dest_resolved / name).resolve()
        if not target_path.is_relative_to(dest_resolved):
            raise ValueError(f"Tar member resolves outside destination root: {member.name!r}")
    tar.extractall(path=dest_resolved, members=members, filter="data")


def decrypt_file_aes256(src_enc_path: Path, dst_path: Path, *, require_checksum: bool = True) -> None:
    sha_sidecar = src_enc_path.with_suffix(src_enc_path.suffix + ".sha256")
    if not sha_sidecar.exists():
        if require_checksum:
            raise RuntimeError(
                f"Missing required SHA-256 sidecar for encrypted backup: {sha_sidecar.name}"
            )
    else:
        raw_sidecar = sha_sidecar.read_text(encoding="utf-8").strip()
        expected = raw_sidecar.split()[0].strip() if raw_sidecar else ""
        actual = sha256_file(src_enc_path)
        if not expected or expected.lower() != actual.lower():
            raise RuntimeError(
                f"Checksum mismatch on {src_enc_path.name}! Expected {expected}, got {actual}"
            )

    passphrase = _get_passphrase()
    env = os.environ.copy()
    env["BACKUP_OPENSSL_PASS"] = passphrase
    try:
        subprocess.run(
            [
                "openssl",
                "enc",
                "-d",
                "-aes-256-cbc",
                "-pbkdf2",
                "-iter",
                "100000",
                "-in",
                str(src_enc_path),
                "-out",
                str(dst_path),
                "-pass",
                "env:BACKUP_OPENSSL_PASS",
            ],
            env=env,
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError:
        import logging

        logging.getLogger(__name__).warning(
            "PBKDF2 100k decrypt failed for %s; falling back to legacy 10k iterations.",
            src_enc_path.name,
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
                "env:BACKUP_OPENSSL_PASS",
            ],
            env=env,
            check=True,
            capture_output=True,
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
    env = os.environ.copy()
    env["PGPASSWORD"] = db_password

    # Stage plaintext dump outside BACKUP_ROOT in a private 0700 temp dir with guaranteed cleanup (SCH-CRIT-008).
    with tempfile.TemporaryDirectory(prefix="eduerp_pgdump_") as tmp_dir:
        raw_dump = Path(tmp_dir) / out_enc_path.with_suffix("").name
        try:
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
            if raw_dump.exists():
                os.chmod(raw_dump, 0o600)
            checksum = encrypt_file_aes256(raw_dump, out_enc_path)
            if out_enc_path.exists():
                os.chmod(out_enc_path, 0o600)
        finally:
            raw_dump.unlink(missing_ok=True)
    return {
        "file": out_enc_path.name,
        "size_bytes": out_enc_path.stat().st_size,
        "sha256": checksum,
        "encryption": ENCRYPTION_CIPHER,
    }


def archive_school_media(slug: str, out_enc_path: Path, media_root: Path | None = None) -> dict[str, Any] | None:
    m_root = media_root or MEDIA_ROOT
    school_media_dir = m_root / slug
    if not school_media_dir.exists() or not any(school_media_dir.iterdir()):
        return None

    out_enc_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="eduerp_media_") as tmp_dir:
        raw_tar = Path(tmp_dir) / out_enc_path.with_suffix("").name
        try:
            with tarfile.open(raw_tar, "w:gz") as tar:
                tar.add(school_media_dir, arcname=slug)
            if raw_tar.exists():
                os.chmod(raw_tar, 0o600)
            checksum = encrypt_file_aes256(raw_tar, out_enc_path)
            if out_enc_path.exists():
                os.chmod(out_enc_path, 0o600)
        finally:
            raw_tar.unlink(missing_ok=True)
    return {
        "file": out_enc_path.name,
        "size_bytes": out_enc_path.stat().st_size,
        "sha256": checksum,
        "encryption": ENCRYPTION_CIPHER,
    }


def determine_tiers_for_today(now: datetime) -> list[str]:
    tiers = ["daily"]
    if now.weekday() == WEEKLY_BACKUP_WEEKDAY:
        tiers.append("weekly")
    if now.day == 1:
        tiers.append("monthly")
    return tiers


def replicate_to_tiers(
    daily_bundle_dir: Path,
    tiers: list[str],
    bundle_name: str,
    backup_root: Path | None = None,
) -> None:
    b_root = backup_root or BACKUP_ROOT
    for tier in tiers:
        if tier == "daily":
            continue
        tier_dir = b_root / tier / bundle_name
        if tier_dir.exists():
            shutil.rmtree(tier_dir)
        shutil.copytree(daily_bundle_dir, tier_dir)
        print(f"[TIER] Replicated snapshot to {tier.upper()} -> {tier_dir}")


async def _fetch_control_schema_version() -> str | None:
    try:
        async with ControlSessionLocal() as session:
            return (
                await session.execute(
                    text("SELECT version_num FROM alembic_version_control LIMIT 1")
                )
            ).scalar_one_or_none()
    except Exception:
        return None


async def backup_single_school(
    slug: str,
    tier: str = "manual",
    include_media: bool = True,
    *,
    backup_root: Path | None = None,
    media_root: Path | None = None,
) -> Path:
    b_root = backup_root or BACKUP_ROOT
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    bundle_dir = b_root / "per_school" / slug / f"{tier}_{stamp}"
    bundle_dir.mkdir(parents=True, exist_ok=True)

    async with ControlSessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT id::text, slug, name_en, name_ar, db_host, db_port,
                           db_name, db_user, db_password_encrypted, schema_version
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
    pg_host = (admin_parsed.hostname or "127.0.0.1") if row["db_host"] in {"pgbouncer", "pgbouncer-prod"} else row["db_host"]
    pg_port = (admin_parsed.port or 5432) if row["db_host"] in {"pgbouncer", "pgbouncer-prod"} else row["db_port"]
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
            media_root=media_root,
        )

    manifest = {
        "manifest_version": 2,
        "backup_type": "PER_SCHOOL",
        "tier": tier,
        "encryption": ENCRYPTION_CIPHER,
        "created_at_utc": now.isoformat(),
        "tenant": {
            "id": row["id"],
            "slug": row["slug"],
            "name_en": row["name_en"],
            "name_ar": row["name_ar"],
            "db_name": row["db_name"],
            "schema_version": row.get("schema_version"),
        },
        "database_archive": db_meta,
        "media_archive": media_meta,
    }
    (bundle_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"[OK] Per-school recovery bundle created -> {bundle_dir}")
    return bundle_dir


async def backup_full_system(
    force_tier: str | None = None,
    *,
    backup_root: Path | None = None,
    media_root: Path | None = None,
) -> Path:
    b_root = backup_root or BACKUP_ROOT
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    tiers = [force_tier] if force_tier else determine_tiers_for_today(now)

    bundle_name = f"system_{now.strftime('%Y-%m-%d')}_{stamp}"
    daily_dir = b_root / "daily" / bundle_name
    daily_dir.mkdir(parents=True, exist_ok=True)

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    ctrl_parsed = urlparse(settings.CONTROL_DATABASE_URL.replace("+asyncpg", ""))
    pg_host = admin_parsed.hostname or ctrl_parsed.hostname or "127.0.0.1"
    pg_port = admin_parsed.port or ctrl_parsed.port or 5432
    pg_user = admin_parsed.username or "erp_admin"
    pg_pass = admin_parsed.password or ""
    ctrl_db_name = (ctrl_parsed.path or "/erp_control_plane").lstrip("/") or "erp_control_plane"

    control_schema_ver = await _fetch_control_schema_version()

    ctrl_meta = pg_dump_to_encrypted(
        host=pg_host,
        port=pg_port,
        db_name=ctrl_db_name,
        db_user=pg_user,
        db_password=pg_pass,
        out_enc_path=daily_dir / f"control_plane_{stamp}.dump.enc",
    )
    ctrl_meta["schema_version"] = control_schema_ver

    async with ControlSessionLocal() as session:
        tenants = (
            await session.execute(
                text(
                    """
                    SELECT slug, name_en, db_host, db_port, db_name, db_user,
                           db_password_encrypted, schema_version
                    FROM tenants
                    WHERE status NOT IN ('ARCHIVED', 'DELETED')
                    ORDER BY slug ASC
                    """
                )
            )
        ).mappings().all()

    schools_manifest: list[dict[str, Any]] = []
    for t in tenants:
        t_host = pg_host if t["db_host"] in {"pgbouncer", "pgbouncer-prod"} else t["db_host"]
        t_port = pg_port if t["db_host"] in {"pgbouncer", "pgbouncer-prod"} else t["db_port"]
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
                media_root=media_root,
            )
            schools_manifest.append(
                {
                    "slug": t["slug"],
                    "db_name": t["db_name"],
                    "schema_version": t.get("schema_version"),
                    "status": "OK",
                    "database_archive": db_meta,
                    "media_archive": media_meta,
                }
            )
        except Exception as exc:
            print(f"[ERROR] Failed backing up '{t['slug']}': {exc}", file=sys.stderr)
            schools_manifest.append(
                {
                    "slug": t["slug"],
                    "db_name": t["db_name"],
                    "schema_version": t.get("schema_version"),
                    "status": "FAILED",
                    "error": str(exc),
                }
            )

    manifest = {
        "manifest_version": 2,
        "backup_type": "FULL_SYSTEM",
        "encryption": ENCRYPTION_CIPHER,
        "tiers": tiers,
        "created_at_utc": now.isoformat(),
        "control_schema_version": control_schema_ver,
        "control_plane": ctrl_meta,
        "schools_total": len(tenants),
        "schools": schools_manifest,
    }
    (daily_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    replicate_to_tiers(daily_dir, tiers, bundle_name, backup_root=b_root)
    print(f"[OK] Full system backup completed ({len(tenants)} schools) -> {daily_dir}")
    return daily_dir


def _verify_single_encrypted_archive(
    enc_path: Path,
    *,
    expected_sha256: str | None,
    archive_kind: str,  # "pg_dump" | "tar_gz"
) -> dict[str, Any]:
    """Verifies SHA-256 against sidecar + manifest, decrypts to temp dir, and inspects TOC non-destructively."""
    result: dict[str, Any] = {
        "file": enc_path.name,
        "kind": archive_kind,
        "exists": enc_path.is_file(),
        "size_bytes": enc_path.stat().st_size if enc_path.is_file() else 0,
        "sha256_valid": False,
        "decryption_valid": False,
        "toc_valid": False,
        "toc_entries": 0,
        "error": None,
    }
    if not enc_path.is_file():
        result["error"] = f"Archive missing: {enc_path.name}"
        return result

    actual_sha = sha256_file(enc_path)
    result["sha256"] = actual_sha

    # Check .sha256 sidecar
    sidecar = enc_path.with_suffix(enc_path.suffix + ".sha256")
    if sidecar.is_file():
        sidecar_hex = (sidecar.read_text(encoding="utf-8", errors="ignore").strip().split() or [""])[0]
        if sidecar_hex.lower() != actual_sha.lower():
            result["error"] = (
                f"SHA-256 sidecar mismatch on {enc_path.name}: expected {sidecar_hex}, got {actual_sha}"
            )
            return result

    # Check manifest SHA-256
    if expected_sha256 and expected_sha256.lower() != actual_sha.lower():
        result["error"] = (
            f"SHA-256 manifest mismatch on {enc_path.name}: expected {expected_sha256}, got {actual_sha}"
        )
        return result

    result["sha256_valid"] = True

    with tempfile.TemporaryDirectory(prefix="eduerp_verify_") as tmpdir:
        tmp_out = Path(tmpdir) / enc_path.stem
        try:
            decrypt_file_aes256(enc_path, tmp_out)
            result["decryption_valid"] = True
        except Exception as exc:
            result["error"] = f"Decryption failed for {enc_path.name}: {exc}"
            return result

        if archive_kind == "pg_dump":
            proc = subprocess.run(
                ["pg_restore", "--list", str(tmp_out)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                result["error"] = f"pg_restore --list failed: {(proc.stderr or proc.stdout).strip()[:300]}"
                return result
            toc_lines = [
                ln for ln in (proc.stdout or "").splitlines()
                if ln.strip() and not ln.strip().startswith(";")
            ]
            result["toc_valid"] = len(toc_lines) > 0
            result["toc_entries"] = len(toc_lines)
            if not result["toc_valid"]:
                result["error"] = f"Empty PostgreSQL archive TOC in {enc_path.name}."
        elif archive_kind == "tar_gz":
            try:
                with tarfile.open(tmp_out, "r:gz") as tar:
                    members = tar.getnames()
                result["toc_valid"] = True
                result["toc_entries"] = len(members)
            except Exception as exc:
                result["error"] = f"Tar archive inspection failed: {exc}"

    return result


def verify_backup_bundle(bundle_dir: Path) -> dict[str, Any]:
    """Non-destructive backup integrity & dry-run restore check (ZERO mutations to live DBs)."""
    bundle_dir = Path(bundle_dir).resolve()
    checked_at = datetime.now(timezone.utc).isoformat()
    manifest_path = bundle_dir / "manifest.json"
    if not manifest_path.is_file():
        return {
            "valid": False,
            "bundle_name": bundle_dir.name,
            "checked_at_utc": checked_at,
            "errors": [f"manifest.json missing in {bundle_dir}"],
            "archives": [],
        }

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "valid": False,
            "bundle_name": bundle_dir.name,
            "checked_at_utc": checked_at,
            "errors": [f"Invalid manifest.json: {exc}"],
            "archives": [],
        }

    backup_type = str(manifest.get("backup_type") or "FULL_SYSTEM")
    archives: list[dict[str, Any]] = []
    errors: list[str] = []

    if backup_type == "FULL_SYSTEM":
        ctrl = manifest.get("control_plane") or {}
        if ctrl.get("file"):
            res = _verify_single_encrypted_archive(
                bundle_dir / ctrl["file"],
                expected_sha256=ctrl.get("sha256"),
                archive_kind="pg_dump",
            )
            res["scope"] = "control_plane"
            res["schema_version"] = ctrl.get("schema_version") or manifest.get("control_schema_version")
            archives.append(res)
            if res.get("error"):
                errors.append(res["error"])

        for sch in manifest.get("schools", []):
            slug = str(sch.get("slug") or "")
            if sch.get("status") != "OK":
                errors.append(f"School '{slug}' recorded backup status={sch.get('status')}")
                continue
            sch_dir = bundle_dir / "schools" / slug
            db_arch = sch.get("database_archive") or {}
            if db_arch.get("file"):
                res = _verify_single_encrypted_archive(
                    sch_dir / db_arch["file"],
                    expected_sha256=db_arch.get("sha256"),
                    archive_kind="pg_dump",
                )
                res["scope"] = f"tenant:{slug}:db"
                res["schema_version"] = sch.get("schema_version")
                archives.append(res)
                if res.get("error"):
                    errors.append(res["error"])
            media_arch = sch.get("media_archive")
            if isinstance(media_arch, dict) and media_arch.get("file"):
                res = _verify_single_encrypted_archive(
                    sch_dir / media_arch["file"],
                    expected_sha256=media_arch.get("sha256"),
                    archive_kind="tar_gz",
                )
                res["scope"] = f"tenant:{slug}:media"
                archives.append(res)
                if res.get("error"):
                    errors.append(res["error"])
    else:
        tenant_meta = manifest.get("tenant") or {}
        slug = str(tenant_meta.get("slug") or "tenant")
        db_arch = manifest.get("database_archive") or {}
        if db_arch.get("file"):
            res = _verify_single_encrypted_archive(
                bundle_dir / db_arch["file"],
                expected_sha256=db_arch.get("sha256"),
                archive_kind="pg_dump",
            )
            res["scope"] = f"tenant:{slug}:db"
            res["schema_version"] = tenant_meta.get("schema_version")
            archives.append(res)
            if res.get("error"):
                errors.append(res["error"])
        media_arch = manifest.get("media_archive")
        if isinstance(media_arch, dict) and media_arch.get("file"):
            res = _verify_single_encrypted_archive(
                bundle_dir / media_arch["file"],
                expected_sha256=media_arch.get("sha256"),
                archive_kind="tar_gz",
            )
            res["scope"] = f"tenant:{slug}:media"
            archives.append(res)
            if res.get("error"):
                errors.append(res["error"])

    valid = len(errors) == 0 and len(archives) > 0 and all(
        a["sha256_valid"] and a["decryption_valid"] and a["toc_valid"] for a in archives
    )
    return {
        "valid": valid,
        "bundle_name": bundle_dir.name,
        "backup_type": backup_type,
        "encryption": manifest.get("encryption") or ENCRYPTION_CIPHER,
        "created_at_utc": manifest.get("created_at_utc"),
        "checked_at_utc": checked_at,
        "archives_checked": len(archives),
        "archives_passed": sum(
            1 for a in archives if a["sha256_valid"] and a["decryption_valid"] and a["toc_valid"]
        ),
        "errors": errors,
        "archives": archives,
    }


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def weekly_cleanup(
    *,
    backup_root: Path | None = None,
    daily_keep_days: int | None = None,
    weekly_keep_weeks: int | None = None,
    monthly_keep_months: int | None = None,
) -> dict[str, Any]:
    b_root = backup_root or BACKUP_ROOT
    now = datetime.now(timezone.utc)
    reclaimed_bytes = 0
    removed_bundles = 0

    d_keep = DAILY_KEEP_DAYS if daily_keep_days is None else int(daily_keep_days)
    w_keep = WEEKLY_KEEP_WEEKS if weekly_keep_weeks is None else int(weekly_keep_weeks)
    m_keep = MONTHLY_KEEP_MONTHS if monthly_keep_months is None else int(monthly_keep_months)

    policies: list[tuple[Path, timedelta]] = [
        (b_root / "daily", timedelta(days=d_keep)),
        (b_root / "weekly", timedelta(weeks=w_keep)),
        (b_root / "monthly", timedelta(days=m_keep * 30)),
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

    per_school_root = b_root / "per_school"
    if per_school_root.exists():
        cutoff_manual = now - timedelta(days=max(d_keep, 14))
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

    for temp_pattern in ["*.restoring.dump", "*.restoring.tar.gz", "*.tmp"]:
        for tmp_file in b_root.rglob(temp_pattern):
            reclaimed_bytes += tmp_file.stat().st_size
            tmp_file.unlink(missing_ok=True)

    reclaimed_mb = round(reclaimed_bytes / (1024 * 1024), 2)
    return {
        "removed_bundles": removed_bundles,
        "reclaimed_mb": reclaimed_mb,
        "policy": {
            "daily_keep_days": d_keep,
            "weekly_keep_weeks": w_keep,
            "monthly_keep_months": m_keep,
        },
    }


async def restore_school_from_bundle(
    slug: str,
    bundle_dir: Path,
    *,
    take_safety_snapshot: bool = True,
) -> dict[str, Any]:
    if not bundle_dir.exists():
        raise FileNotFoundError(f"Recovery bundle directory not found: {bundle_dir}")

    # Support passing either the school subdir directly OR a FULL_SYSTEM bundle root
    effective_dir = bundle_dir
    if not list(effective_dir.glob(f"db_{slug}_*.dump.enc")) and (bundle_dir / "schools" / slug).is_dir():
        effective_dir = bundle_dir / "schools" / slug

    db_enc_files = list(effective_dir.glob(f"db_{slug}_*.dump.enc"))
    if not db_enc_files:
        raise FileNotFoundError(f"No encrypted DB dump found for '{slug}' in {bundle_dir}")
    db_enc_file = db_enc_files[0]

    safety_snapshot_path: str | None = None
    if take_safety_snapshot:
        snap = await backup_single_school(slug=slug, tier="pre_restore", include_media=True)
        safety_snapshot_path = str(snap)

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
    pg_host = (admin_parsed.hostname or "127.0.0.1") if row["db_host"] in {"pgbouncer", "pgbouncer-prod"} else row["db_host"]
    pg_port = (admin_parsed.port or 5432) if row["db_host"] in {"pgbouncer", "pgbouncer-prod"} else row["db_port"]
    db_pass = decrypt_secret(row["db_password_encrypted"])

    temp_dump = effective_dir / f"{slug}.restoring.dump"
    try:
        decrypt_file_aes256(db_enc_file, temp_dump)
        env = os.environ.copy()
        env["PGPASSWORD"] = db_pass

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

    media_enc_files = list(effective_dir.glob(f"media_{slug}_*.tar.gz.enc"))
    if media_enc_files:
        temp_tar = effective_dir / f"{slug}.restoring.tar.gz"
        try:
            decrypt_file_aes256(media_enc_files[0], temp_tar)
            MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
            with tarfile.open(temp_tar, "r:gz") as tar:
                _safe_extract_tar(tar, MEDIA_ROOT, expected_top_dir=slug)
        finally:
            temp_tar.unlink(missing_ok=True)

    return {
        "status": "restored",
        "slug": slug,
        "bundle": str(effective_dir),
        "safety_snapshot": safety_snapshot_path,
    }


async def restore_full_system(system_bundle_dir: Path) -> None:
    manifest_path = system_bundle_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest.json missing in {system_bundle_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ctrl_file = system_bundle_dir / manifest["control_plane"]["file"]

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = admin_parsed.hostname or "127.0.0.1"
    pg_port = admin_parsed.port or 5432
    pg_user = admin_parsed.username or "erp_admin"
    pg_pass = admin_parsed.password or ""

    temp_ctrl = system_bundle_dir / "control_plane.restoring.dump"
    try:
        decrypt_file_aes256(ctrl_file, temp_ctrl)
        env = os.environ.copy()
        env["PGPASSWORD"] = pg_pass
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
                (urlparse(settings.CONTROL_DATABASE_URL.replace("+asyncpg", "")).path.lstrip("/") or "erp_control_plane"),
                str(temp_ctrl),
            ],
            env=env,
            check=True,
        )
    finally:
        temp_ctrl.unlink(missing_ok=True)

    for school_entry in manifest.get("schools", []):
        if school_entry.get("status") != "OK":
            continue
        slug = school_entry["slug"]
        school_bundle = system_bundle_dir / "schools" / slug
        await restore_school_from_bundle(slug=slug, bundle_dir=school_bundle, take_safety_snapshot=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="School ERP System & Per-School Backup/Recovery")
    parser.add_argument("--restore-tenant", dest="restore_tenant_slug", default=None, help="Guarded tenant restore slug")
    parser.add_argument("--bundle", dest="top_bundle", type=Path, default=None, help="Bundle directory for --restore-tenant")
    parser.add_argument("--confirm", dest="top_confirm", action="store_true", help="Confirm destructive restore")
    sub = parser.add_subparsers(dest="cmd", required=False)

    p_sys = sub.add_parser("backup-system", help="Backup Control Plane + all schools (DB + Media)")
    p_sys.add_argument("--tier", choices=["daily", "weekly", "monthly"], default=None)
    p_sys.add_argument("--with-offsite", action="store_true", help="Also run off-site S3/R2 mirror after backup")
    p_sys.add_argument("--with-cleanup", action="store_true", help="Also run retention cleanup after backup")

    p_sch = sub.add_parser("backup-school", help="Backup a single school (DB + Media)")
    p_sch.add_argument("--slug", required=True)
    p_sch.add_argument("--tier", default="manual")

    p_ver = sub.add_parser("verify-backup", help="Non-destructive SHA-256 + decryption + pg_restore --list dry-run")
    p_ver.add_argument("--bundle", type=Path, default=None, help="Specific bundle dir (defaults to latest daily)")

    sub.add_parser("cleanup", help="Run automatic retention cleanup to free disk space")

    p_res_sch = sub.add_parser("restore-school", help="Guarded restore of a single school from a bundle folder")
    p_res_sch.add_argument("--slug", required=True)
    p_res_sch.add_argument("--bundle", required=True, type=Path)
    p_res_sch.add_argument("--confirm", action="store_true", help="Required flag confirming restore after pre-restore snapshot")

    p_res_sys = sub.add_parser("restore-system", help="Full system disaster recovery from bundle folder")
    p_res_sys.add_argument("--bundle", required=True, type=Path)
    p_res_sys.add_argument("--confirm", action="store_true", help="Required confirmation flag")

    args = parser.parse_args()

    if args.restore_tenant_slug:
        if not args.top_confirm:
            print("[ABORT] Refusing to restore tenant without --confirm flag.", file=sys.stderr)
            sys.exit(2)
        if not args.top_bundle:
            print("[ABORT] --bundle <path> is required with --restore-tenant.", file=sys.stderr)
            sys.exit(2)
        res = _run_cli_async(restore_school_from_bundle(slug=args.restore_tenant_slug, bundle_dir=args.top_bundle))
        print(json.dumps(res, indent=2))
        return

    if args.cmd == "backup-system":
        bundle_dir = _run_cli_async(backup_full_system(force_tier=args.tier))
        ver = verify_backup_bundle(bundle_dir)
        print(f"[VERIFY] valid={ver['valid']} archives={ver['archives_passed']}/{ver['archives_checked']}")
        if not ver["valid"]:
            print(json.dumps(ver, indent=2), file=sys.stderr)
            sys.exit(1)
        if args.with_cleanup:
            cleanup_res = weekly_cleanup()
            print(f"[CLEANUP] {cleanup_res}")
        if args.with_offsite:
            try:
                from offsite_s3_r2_sync import sync_backups_to_offsite

                sync_res = sync_backups_to_offsite(prune_remote=True)
                print(f"[OFFSITE] {sync_res}")
            except Exception as exc:
                print(f"[OFFSITE ERROR] {exc}", file=sys.stderr)
                sys.exit(1)
    elif args.cmd == "backup-school":
        _run_cli_async(backup_single_school(slug=args.slug, tier=args.tier))
    elif args.cmd == "verify-backup":
        target = args.bundle
        if target is None:
            daily_dir = BACKUP_ROOT / "daily"
            candidates = sorted([p for p in daily_dir.iterdir() if p.is_dir()], reverse=True) if daily_dir.exists() else []
            if not candidates:
                print("[ERROR] No daily backup bundle found to verify.", file=sys.stderr)
                sys.exit(1)
            target = candidates[0]
        ver = verify_backup_bundle(target)
        print(json.dumps(ver, indent=2, ensure_ascii=False))
        if not ver["valid"]:
            sys.exit(1)
    elif args.cmd == "cleanup":
        print(json.dumps(weekly_cleanup(), indent=2))
    elif args.cmd == "restore-school":
        if not args.confirm:
            print("[ABORT] Refusing to restore school without --confirm flag.", file=sys.stderr)
            sys.exit(2)
        res = _run_cli_async(restore_school_from_bundle(slug=args.slug, bundle_dir=args.bundle))
        print(json.dumps(res, indent=2))
    elif args.cmd == "restore-system":
        if not args.confirm:
            print("[ABORT] Refusing to restore full system without --confirm flag.", file=sys.stderr)
            sys.exit(2)
        _run_cli_async(restore_full_system(system_bundle_dir=args.bundle))
    else:
        parser.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main()
