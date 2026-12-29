#!/usr/bin/env python3
"""
Off-Site Object Storage Mirror (AWS S3 / Cloudflare R2 / MinIO) for Encrypted Backups.

- Reads encrypted off-site S3/R2 configuration from `erp_control_plane.platform_backup_settings`
  when enabled, falling back cleanly to `.env` (`OFFSITE_S3_*`).
- Mirrors `daily/`, `weekly/`, `monthly/`, and `per_school/` encrypted archives from
  BACKUP_ROOT to an S3-compatible bucket with optional prefix and AES256 server-side encryption.
- Provides `test_s3_r2_connection()` for live Super-Admin credential verification.
- Prunes remote off-site objects that no longer exist locally (after GFS retention cleanup).
"""
from __future__ import annotations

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
import ipaddress
import logging
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    import boto3
    from botocore.config import Config
except ImportError:  # pragma: no cover - allows pure validation helpers to run without boto3
    boto3 = None  # type: ignore[assignment]
    Config = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

BACKUP_ROOT = Path(os.getenv("BACKUP_ROOT", "/opt/school-erp/backups"))
OFFSITE_ENABLED = os.getenv("OFFSITE_S3_ENABLED", "false").lower() == "true"
S3_ENDPOINT = os.getenv("OFFSITE_S3_ENDPOINT_URL") or None
S3_BUCKET = os.getenv("OFFSITE_S3_BUCKET", "school-erp-backups")
S3_ACCESS_KEY = os.getenv("OFFSITE_S3_ACCESS_KEY_ID", "")
S3_SECRET_KEY = os.getenv("OFFSITE_S3_SECRET_ACCESS_KEY", "")
S3_REGION = os.getenv("OFFSITE_S3_REGION", "auto")
S3_PREFIX = os.getenv("OFFSITE_S3_PREFIX", "").strip("/")
S3_SSE_ALGO = os.getenv("OFFSITE_S3_SSE", "AES256").strip()
ALLOW_PRIVATE_S3_ENDPOINT = (
    os.getenv("OFFSITE_S3_ALLOW_PRIVATE_ENDPOINT", "false").lower() == "true"
)

ALLOWED_BACKUP_SUFFIXES = (".enc", ".sha256", ".json", ".manifest")
MAX_PRUNE_RATIO = 0.50
_S3_BUCKET_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{1,61})[a-z0-9]$")
_SHA256_HEX_RE = re.compile(r"^[a-fA-F0-9]{64}$")


def validate_s3_bucket_name(bucket: str) -> str:
    """Validates AWS S3 / Cloudflare R2 DNS-compliant bucket names."""
    cleaned = (bucket or "").strip()
    if not _S3_BUCKET_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(
            f"Invalid S3/R2 bucket name {cleaned!r}: must be 3-63 lowercase alphanumeric/hyphen characters."
        )
    try:
        ipaddress.ip_address(cleaned)
        raise ValueError("S3/R2 bucket name cannot be formatted as an IP address.")
    except ValueError as exc:
        if "bucket name" in str(exc):
            raise
    return cleaned


def validate_s3_endpoint_url(
    endpoint: str | None,
    *,
    allow_private_lan: bool | None = None,
) -> str | None:
    """Validates custom S3/R2 endpoint URLs (HTTPS required; blocks loopback, metadata & DNS-resolved private IPs)."""
    if not endpoint or not endpoint.strip():
        return None
    url = endpoint.strip()
    allow_lan = ALLOW_PRIVATE_S3_ENDPOINT if allow_private_lan is None else allow_private_lan
    try:
        from app.core.network_security import validate_outbound_http_url as _validate_url

        return _validate_url(url, allow_private_lan=allow_lan, resolve_dns=True)
    except ImportError:
        import socket

        parsed = urlparse(url)
        allowed_schemes = {"https", "http"} if allow_lan else {"https"}
        if parsed.scheme not in allowed_schemes or not parsed.hostname:
            raise ValueError(f"Invalid S3/R2 endpoint URL scheme or host: {url!r}")
        host = parsed.hostname.lower()
        if host in {"169.254.169.254", "metadata.google.internal", "localhost", "127.0.0.1", "::1"}:
            raise ValueError("Blocked loopback or cloud metadata S3 endpoint URL.")
        if not allow_lan and (host.endswith(".local") or host.endswith(".internal")):
            raise ValueError("Blocked internal hostname for off-site S3/R2 endpoint.")
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            for info in infos:
                ip = ipaddress.ip_address(info[4][0].split("%")[0])
                if ip.is_link_local or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
                    raise ValueError("Blocked link-local or loopback IP in S3/R2 endpoint.")
                if not allow_lan and (ip.is_private or ip.is_reserved):
                    raise ValueError("Blocked private IP address in S3/R2 endpoint.")
        except socket.gaierror:
            pass
        return url


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_encrypted_backup_bundles(backup_root: Path) -> dict[str, Any]:
    """Verifies that every `.dump.enc` archive has a valid matching `.sha256` sidecar."""
    root = backup_root.resolve()
    bundles_checked = 0
    bundles_verified = 0
    missing_checksums: list[str] = []
    checksum_mismatches: list[str] = []

    if not root.exists():
        return {
            "bundles_checked": 0,
            "bundles_verified": 0,
            "missing_checksums": [],
            "checksum_mismatches": [],
            "valid": True,
        }

    enc_candidates = sorted(
        p for p in (*root.rglob("*.dump.enc"), *root.rglob("*.tar.gz.enc"))
    )
    for enc_path in enc_candidates:
        if enc_path.is_symlink() or not enc_path.is_file():
            continue
        resolved = enc_path.resolve()
        if not resolved.is_relative_to(root):
            continue
        bundles_checked += 1
        rel_key = resolved.relative_to(root).as_posix()

        sidecar_candidates = [
            resolved.with_name(f"{resolved.name}.sha256"),
            resolved.with_suffix(".sha256"),
        ]
        sidecar = next(
            (p for p in sidecar_candidates if p.is_file() and not p.is_symlink()),
            None,
        )
        if sidecar is None:
            missing_checksums.append(rel_key)
            continue

        raw_sidecar = sidecar.read_text(encoding="utf-8", errors="ignore").strip()
        expected_hex = raw_sidecar.split()[0] if raw_sidecar else ""
        if not _SHA256_HEX_RE.match(expected_hex):
            checksum_mismatches.append(rel_key)
            continue

        actual_hex = _sha256_file(resolved)
        if actual_hex.lower() != expected_hex.lower():
            checksum_mismatches.append(rel_key)
            continue

        bundles_verified += 1

    return {
        "bundles_checked": bundles_checked,
        "bundles_verified": bundles_verified,
        "missing_checksums": missing_checksums,
        "checksum_mismatches": checksum_mismatches,
        "valid": len(missing_checksums) == 0 and len(checksum_mismatches) == 0,
    }


async def load_control_plane_s3_config() -> dict[str, Any] | None:
    """Loads encrypted S3/R2 config from Control Plane `platform_backup_settings` if configured."""
    try:
        from sqlalchemy import text
        from app.core.tenancy import ControlSessionLocal, decrypt_secret

        async with ControlSessionLocal() as ctrl_db:
            row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT s3_enabled, endpoint_url, bucket, region, prefix,
                               access_key_id, secret_access_key_encrypted, sse_algorithm,
                               retention_days
                        FROM platform_backup_settings
                        WHERE singleton_key = 'default'
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()
            if not row:
                return None
            if not row["s3_enabled"] or not (row["bucket"] or "").strip():
                return None
            secret = ""
            if row["secret_access_key_encrypted"]:
                secret = decrypt_secret(row["secret_access_key_encrypted"])
            return {
                "source": "control_plane_db",
                "backup_root": Path(os.getenv("BACKUP_ROOT", str(BACKUP_ROOT))).resolve(),
                "enabled": True,
                "endpoint": (row["endpoint_url"] or "").strip() or None,
                "bucket": str(row["bucket"]).strip(),
                "access_key": str(row["access_key_id"] or "").strip(),
                "secret_key": secret,
                "region": str(row["region"] or "auto").strip(),
                "prefix": str(row["prefix"] or "").strip().strip("/"),
                "sse": str(row["sse_algorithm"] or "AES256").strip(),
                "retention_days": int(row["retention_days"] or 30),
            }
    except Exception as exc:
        logger.debug("Control-plane S3 settings fallback to .env: %s", exc)
        return None


def _load_runtime_config(override: dict[str, Any] | None = None) -> dict[str, Any]:
    if override:
        return {
            "backup_root": Path(override.get("backup_root") or os.getenv("BACKUP_ROOT", str(BACKUP_ROOT))).resolve(),
            "enabled": bool(override.get("enabled", True)),
            "endpoint": (override.get("endpoint") or override.get("endpoint_url") or None),
            "bucket": str(override.get("bucket") or S3_BUCKET),
            "access_key": str(override.get("access_key") or override.get("access_key_id") or ""),
            "secret_key": str(override.get("secret_key") or override.get("secret_access_key") or ""),
            "region": str(override.get("region") or S3_REGION),
            "prefix": str(override.get("prefix") or "").strip().strip("/"),
            "sse": str(override.get("sse") or override.get("sse_algorithm") or S3_SSE_ALGO).strip(),
        }
    return {
        "backup_root": Path(os.getenv("BACKUP_ROOT", str(BACKUP_ROOT))).resolve(),
        "enabled": os.getenv("OFFSITE_S3_ENABLED", "false").lower() == "true",
        "endpoint": os.getenv("OFFSITE_S3_ENDPOINT_URL") or None,
        "bucket": os.getenv("OFFSITE_S3_BUCKET", S3_BUCKET),
        "access_key": os.getenv("OFFSITE_S3_ACCESS_KEY_ID", S3_ACCESS_KEY),
        "secret_key": os.getenv("OFFSITE_S3_SECRET_ACCESS_KEY", S3_SECRET_KEY),
        "region": os.getenv("OFFSITE_S3_REGION", S3_REGION),
        "prefix": os.getenv("OFFSITE_S3_PREFIX", S3_PREFIX).strip().strip("/"),
        "sse": os.getenv("OFFSITE_S3_SSE", S3_SSE_ALGO).strip(),
    }


def get_s3_client(config_dict: dict[str, Any] | None = None):
    if boto3 is None or Config is None:
        raise RuntimeError("boto3 is required for off-site S3/R2 mirroring.")
    cfg = config_dict or _load_runtime_config()
    validated_endpoint = validate_s3_endpoint_url(cfg.get("endpoint"))
    validate_s3_bucket_name(cfg.get("bucket", ""))
    return boto3.client(
        "s3",
        endpoint_url=validated_endpoint,
        aws_access_key_id=cfg["access_key"],
        aws_secret_access_key=cfg["secret_key"],
        region_name=cfg["region"],
        config=Config(
            signature_version="s3v4",
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=10,
            read_timeout=60,
        ),
    )


def test_s3_r2_connection(config_override: dict[str, Any] | None = None) -> dict[str, Any]:
    """Tests S3 / Cloudflare R2 connectivity & bucket access (non-destructive)."""
    cfg = _load_runtime_config(config_override)
    bucket = validate_s3_bucket_name(cfg["bucket"])
    endpoint = validate_s3_endpoint_url(cfg.get("endpoint"))
    if not cfg.get("access_key") or not cfg.get("secret_key"):
        raise ValueError("S3/R2 access_key_id and secret_access_key are required.")
    s3 = get_s3_client(cfg)
    try:
        s3.head_bucket(Bucket=bucket)
    except Exception:
        # Some R2/S3 IAM policies permit ListBucket without HeadBucket
        s3.list_objects_v2(Bucket=bucket, MaxKeys=1)
    return {
        "ok": True,
        "bucket": bucket,
        "endpoint_url": endpoint or "https://s3.amazonaws.com",
        "region": cfg["region"],
        "prefix": cfg.get("prefix") or "",
    }


def sync_backups_to_offsite(
    prune_remote: bool = True,
    *,
    dry_run: bool = False,
    require_checksum_pairs: bool = True,
    config_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Mirrors local encrypted backup bundles to S3/R2 and prunes stale remote keys."""
    cfg = _load_runtime_config(config_override)
    if config_override is None and not cfg["enabled"]:
        # Try Control Plane DB settings when env flag is off
        try:
            loop = asyncio.get_running_loop()
            db_cfg = None  # Don't nest event loops; callers in async contexts pass config_override
        except RuntimeError:
            db_cfg = _run_cli_async(load_control_plane_s3_config())
        if db_cfg:
            cfg = _load_runtime_config(db_cfg)

    backup_root: Path = cfg["backup_root"]
    bucket: str = validate_s3_bucket_name(cfg["bucket"])
    validate_s3_endpoint_url(cfg["endpoint"])
    prefix: str = str(cfg.get("prefix") or "").strip().strip("/")

    if not cfg["enabled"]:
        logger.info("[OFFSITE] Skipping S3/R2 sync (OFFSITE_S3_ENABLED is false).")
        return {
            "enabled": False,
            "bucket": bucket,
            "uploaded": 0,
            "skipped_existing": 0,
            "deleted_remote": 0,
            "total_local": 0,
            "bundles_verified": 0,
            "missing_checksums": [],
            "checksum_mismatches": [],
            "dry_run": dry_run,
        }

    if not backup_root.exists():
        logger.warning("[OFFSITE] BACKUP_ROOT does not exist: %s", backup_root)
        return {
            "enabled": True,
            "bucket": bucket,
            "uploaded": 0,
            "skipped_existing": 0,
            "deleted_remote": 0,
            "total_local": 0,
            "bundles_verified": 0,
            "missing_checksums": [],
            "checksum_mismatches": [],
            "dry_run": dry_run,
        }

    bundle_report = verify_encrypted_backup_bundles(backup_root)
    if bundle_report["checksum_mismatches"]:
        raise RuntimeError(
            "Aborting off-site sync: SHA-256 checksum mismatch detected on "
            f"{bundle_report['checksum_mismatches']}"
        )
    if require_checksum_pairs and bundle_report["missing_checksums"]:
        raise RuntimeError(
            "Aborting off-site sync: encrypted dumps missing .sha256 sidecars: "
            f"{bundle_report['missing_checksums']}"
        )

    s3 = get_s3_client(cfg)

    remote_keys: set[str] = set()
    paginator = s3.get_paginator("list_objects_v2")
    paginate_kwargs: dict[str, Any] = {"Bucket": bucket}
    if prefix:
        paginate_kwargs["Prefix"] = f"{prefix}/"
    for page in paginator.paginate(**paginate_kwargs):
        for obj in page.get("Contents", []):
            key = obj.get("Key")
            if key:
                remote_keys.add(key)

    local_keys: set[str] = set()
    uploaded = 0
    skipped_existing = 0

    for file_path in sorted(backup_root.rglob("*")):
        if file_path.is_symlink() or not file_path.is_file():
            continue
        resolved = file_path.resolve()
        if not resolved.is_relative_to(backup_root):
            logger.warning("[OFFSITE] Skipping path escaping BACKUP_ROOT: %s", file_path)
            continue
        if not resolved.name.endswith(ALLOWED_BACKUP_SUFFIXES):
            continue

        rel_part = resolved.relative_to(backup_root).as_posix()
        rel_key = f"{prefix}/{rel_part}" if prefix else rel_part
        local_keys.add(rel_key)

        if rel_key in remote_keys:
            skipped_existing += 1
            continue

        if dry_run:
            logger.info("[OFFSITE DRY-RUN UPLOAD] %s -> s3://%s/%s", rel_key, bucket, rel_key)
            uploaded += 1
            continue

        extra_args: dict[str, Any] = {}
        if cfg["sse"] and not cfg["endpoint"]:
            extra_args["ServerSideEncryption"] = cfg["sse"]

        logger.info("[OFFSITE UPLOAD] %s -> s3://%s/%s", rel_key, bucket, rel_key)
        if extra_args:
            s3.upload_file(
                Filename=str(resolved),
                Bucket=bucket,
                Key=rel_key,
                ExtraArgs=extra_args,
            )
        else:
            s3.upload_file(
                Filename=str(resolved),
                Bucket=bucket,
                Key=rel_key,
            )
        uploaded += 1

    deleted_remote = 0
    if prune_remote:
        # SCH-CRIT-009: Refuse destructive pruning when BACKUP_ROOT is empty/unmounted
        # or when pruning would delete an abnormal share of remote backups.
        if bundle_report.get("bundles_verified", 0) < 1 or len(local_keys) < 1:
            logger.error(
                "[OFFSITE PRUNE ABORTED] Refusing to prune remote backups: "
                "bundles_verified=%d local_keys=%d (possible empty/unmounted BACKUP_ROOT).",
                bundle_report.get("bundles_verified", 0),
                len(local_keys),
            )
            stale_keys = []
        else:
            stale_keys = sorted(remote_keys - local_keys)
            if (
                len(remote_keys) >= 4
                and (len(stale_keys) / len(remote_keys)) > MAX_PRUNE_RATIO
                and not cfg.get("allow_mass_prune", False)
            ):
                logger.error(
                    "[OFFSITE PRUNE ABORTED] Stale key ratio %.1f%% (%d/%d) exceeds %.0f%% safety threshold.",
                    (len(stale_keys) / len(remote_keys)) * 100.0,
                    len(stale_keys),
                    len(remote_keys),
                    MAX_PRUNE_RATIO * 100.0,
                )
                stale_keys = []
        for idx in range(0, len(stale_keys), 1000):
            batch_keys = stale_keys[idx : idx + 1000]
            if dry_run:
                logger.info(
                    "[OFFSITE DRY-RUN PRUNE] Would delete %d expired remote keys.",
                    len(batch_keys),
                )
                deleted_remote += len(batch_keys)
                continue

            batch = [{"Key": k} for k in batch_keys]
            s3.delete_objects(Bucket=bucket, Delete={"Objects": batch})
            deleted_remote += len(batch)
            logger.info("[OFFSITE PRUNE] Deleted %d expired remote backup objects.", len(batch))

    logger.info(
        "[OFFSITE DONE] bucket=%s uploaded=%d skipped=%d deleted_remote=%d total_local=%d bundles_verified=%d",
        bucket,
        uploaded,
        skipped_existing,
        deleted_remote,
        len(local_keys),
        bundle_report["bundles_verified"],
    )
    return {
        "enabled": True,
        "bucket": bucket,
        "prefix": prefix,
        "uploaded": uploaded,
        "skipped_existing": skipped_existing,
        "deleted_remote": deleted_remote,
        "total_local": len(local_keys),
        "bundles_verified": bundle_report["bundles_verified"],
        "missing_checksums": bundle_report["missing_checksums"],
        "checksum_mismatches": bundle_report["checksum_mismatches"],
        "dry_run": dry_run,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sync_backups_to_offsite(prune_remote=True)
