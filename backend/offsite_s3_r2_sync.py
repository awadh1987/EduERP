#!/usr/bin/env python3
"""
Off-Site Object Storage Mirror (AWS S3 / Cloudflare R2 / MinIO) for Encrypted Backups.

- Mirrors `daily/`, `weekly/`, `monthly/`, and `per_school/` encrypted archives from
  BACKUP_ROOT to an S3-compatible bucket with optional AES256 server-side encryption.
- Prunes remote off-site objects that no longer exist locally (after GFS weekly cleanup)
  so both VPS disk and cloud bucket storage stay lean and cost-effective.

Required env vars in backend/.env:
  OFFSITE_S3_ENABLED=true
  OFFSITE_S3_ENDPOINT_URL=https://<account_id>.r2.cloudflarestorage.com   # Blank for AWS S3
  OFFSITE_S3_BUCKET=school-erp-backups
  OFFSITE_S3_ACCESS_KEY_ID=...
  OFFSITE_S3_SECRET_ACCESS_KEY=...
  OFFSITE_S3_REGION=auto
"""
from __future__ import annotations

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

BACKUP_ROOT = Path(os.getenv("BACKUP_ROOT", "/var/backups/school-erp"))
OFFSITE_ENABLED = os.getenv("OFFSITE_S3_ENABLED", "false").lower() == "true"
S3_ENDPOINT = os.getenv("OFFSITE_S3_ENDPOINT_URL") or None
S3_BUCKET = os.getenv("OFFSITE_S3_BUCKET", "school-erp-backups")
S3_ACCESS_KEY = os.getenv("OFFSITE_S3_ACCESS_KEY_ID", "")
S3_SECRET_KEY = os.getenv("OFFSITE_S3_SECRET_ACCESS_KEY", "")
S3_REGION = os.getenv("OFFSITE_S3_REGION", "auto")
S3_SSE_ALGO = os.getenv("OFFSITE_S3_SSE", "AES256").strip()
ALLOW_PRIVATE_S3_ENDPOINT = (
    os.getenv("OFFSITE_S3_ALLOW_PRIVATE_ENDPOINT", "false").lower() == "true"
)

# Only mirror known backup archive/checksum extensions (never stray temp files)
ALLOWED_BACKUP_SUFFIXES = (".enc", ".sha256", ".json", ".manifest", ".gz", ".dump")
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
    """Validates custom S3/R2 endpoint URLs (HTTPS required; blocks loopback & cloud metadata)."""
    if not endpoint or not endpoint.strip():
        return None
    url = endpoint.strip()
    allow_lan = ALLOW_PRIVATE_S3_ENDPOINT if allow_private_lan is None else allow_private_lan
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
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Blocked link-local or loopback IP in S3/R2 endpoint.")
        if not allow_lan and (ip.is_private or ip.is_reserved):
            raise ValueError("Blocked private IP address in S3/R2 endpoint.")
    except ValueError as exc:
        if "Blocked" in str(exc):
            raise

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

    for enc_path in sorted(root.rglob("*.dump.enc")):
        if enc_path.is_symlink() or not enc_path.is_file():
            continue
        resolved = enc_path.resolve()
        if not resolved.is_relative_to(root):
            continue
        bundles_checked += 1
        rel_key = resolved.relative_to(root).as_posix()

        # Accept either `<file>.dump.enc.sha256` or `<file>.sha256`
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


def _load_runtime_config() -> dict[str, Any]:
    return {
        "backup_root": Path(os.getenv("BACKUP_ROOT", str(BACKUP_ROOT))).resolve(),
        "enabled": os.getenv("OFFSITE_S3_ENABLED", "false").lower() == "true",
        "endpoint": os.getenv("OFFSITE_S3_ENDPOINT_URL") or None,
        "bucket": os.getenv("OFFSITE_S3_BUCKET", S3_BUCKET),
        "access_key": os.getenv("OFFSITE_S3_ACCESS_KEY_ID", S3_ACCESS_KEY),
        "secret_key": os.getenv("OFFSITE_S3_SECRET_ACCESS_KEY", S3_SECRET_KEY),
        "region": os.getenv("OFFSITE_S3_REGION", S3_REGION),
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


def sync_backups_to_offsite(
    prune_remote: bool = True,
    *,
    dry_run: bool = False,
    require_checksum_pairs: bool = True,
) -> dict[str, Any]:
    """Mirrors local encrypted backup bundles to S3/R2 and prunes stale remote keys."""
    cfg = _load_runtime_config()
    backup_root: Path = cfg["backup_root"]
    bucket: str = validate_s3_bucket_name(cfg["bucket"])
    validate_s3_endpoint_url(cfg["endpoint"])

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

    # 1. Fetch existing remote object keys
    remote_keys: set[str] = set()
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            key = obj.get("Key")
            if key:
                remote_keys.add(key)

    # 2. Walk local encrypted archives safely confined within BACKUP_ROOT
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

        rel_key = resolved.relative_to(backup_root).as_posix()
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
            # Standard AWS S3 server-side encryption (R2 encrypts at rest natively)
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

    # 3. Prune expired remote backups that were locally cleaned up by GFS retention
    deleted_remote = 0
    if prune_remote:
        stale_keys = sorted(remote_keys - local_keys)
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
