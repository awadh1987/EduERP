#!/usr/bin/env python3
"""
Off-Site Object Storage Mirror (AWS S3 / Cloudflare R2 / MinIO) for Encrypted Backups.
- Mirrors `daily/`, `weekly/`, `monthly/`, and `per_school/` encrypted archives from
  BACKUP_ROOT to an S3-compatible bucket with server-side encryption.
- Prunes remote off-site objects that no longer exist locally (after weekly_cleanup)
  so both VPS disk and cloud bucket storage stay lean and cost-effective.

Required env vars in backend/.env:
  OFFSITE_S3_ENABLED=true
  OFFSITE_S3_ENDPOINT_URL=https://<account_id>.r2.cloudflarestorage.com   # Leave blank for AWS S3
  OFFSITE_S3_BUCKET=school-erp-backups
  OFFSITE_S3_ACCESS_KEY_ID=...
  OFFSITE_S3_SECRET_ACCESS_KEY=...
  OFFSITE_S3_REGION=auto
"""
from __future__ import annotations

import os
from pathlib import Path

import boto3
from botocore.config import Config

BACKUP_ROOT = Path(os.getenv("BACKUP_ROOT", "/var/backups/school-erp"))
OFFSITE_ENABLED = os.getenv("OFFSITE_S3_ENABLED", "false").lower() == "true"
S3_ENDPOINT = os.getenv("OFFSITE_S3_ENDPOINT_URL") or None
S3_BUCKET = os.getenv("OFFSITE_S3_BUCKET", "school-erp-backups")
S3_ACCESS_KEY = os.getenv("OFFSITE_S3_ACCESS_KEY_ID", "")
S3_SECRET_KEY = os.getenv("OFFSITE_S3_SECRET_ACCESS_KEY", "")
S3_REGION = os.getenv("OFFSITE_S3_REGION", "auto")


def get_s3_client():
    return boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name=S3_REGION,
        config=Config(signature_version="s3v4", retries={"max_attempts": 3}),
    )


def sync_backups_to_offsite(prune_remote: bool = True) -> dict[str, int]:
    if not OFFSITE_ENABLED:
        print("[OFFSITE] Skipping S3/R2 sync (OFFSITE_S3_ENABLED is false).")
        return {"uploaded": 0, "deleted_remote": 0}

    if not BACKUP_ROOT.exists():
        return {"uploaded": 0, "deleted_remote": 0}

    s3 = get_s3_client()

    # Fetch existing remote object keys
    remote_keys: set[str] = set()
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=S3_BUCKET):
        for obj in page.get("Contents", []):
            remote_keys.add(obj["Key"])

    local_keys: set[str] = set()
    uploaded = 0

    for file_path in BACKUP_ROOT.rglob("*"):
        if not file_path.is_file():
            continue
        rel_key = file_path.relative_to(BACKUP_ROOT).as_posix()
        local_keys.add(rel_key)

        if rel_key not in remote_keys:
            print(f"[OFFSITE UPLOAD] {rel_key} -> s3://{S3_BUCKET}/{rel_key}")
            s3.upload_file(
                Filename=str(file_path),
                Bucket=S3_BUCKET,
                Key=rel_key,
            )
            uploaded += 1

    deleted_remote = 0
    if prune_remote:
        stale_keys = sorted(remote_keys - local_keys)
        for i in range(0, len(stale_keys), 1000):
            batch = [{"Key": k} for k in stale_keys[i : i + 1000]]
            s3.delete_objects(Bucket=S3_BUCKET, Delete={"Objects": batch})
            deleted_remote += len(batch)
            print(f"[OFFSITE PRUNE] Deleted {len(batch)} expired remote backup objects.")

    print(
        f"[OFFSITE DONE] Uploaded {uploaded} new files; pruned {deleted_remote} expired remote files."
    )
    return {"uploaded": uploaded, "deleted_remote": deleted_remote}


if __name__ == "__main__":
    sync_backups_to_offsite(prune_remote=True)
