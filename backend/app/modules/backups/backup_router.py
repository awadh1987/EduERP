"""Backup Health, Encrypted Off-Site S3/R2 Config, Dry-Run Verify & Systemd Timer Telemetry Router."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.security import AuthenticatedUser, require_permission
from app.core.tenancy import ControlSessionLocal, TenantContext, encrypt_secret, resolve_tenant
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.communications.notification_engine import mask_secret
from backup_and_recovery_manager import (
    BACKUP_ROOT,
    ENCRYPTION_CIPHER,
    backup_full_system,
    backup_single_school,
    restore_school_from_bundle,
    verify_backup_bundle,
    weekly_cleanup,
)
from offsite_s3_r2_sync import (
    load_control_plane_s3_config,
    sync_backups_to_offsite,
    test_s3_r2_connection,
    validate_s3_bucket_name,
    validate_s3_endpoint_url,
)

school_backup_router = APIRouter(
    prefix="/api/v1/system/backups", tags=["School Backup & Recovery"]
)
super_admin_backup_router = APIRouter(
    prefix="/control/v1/super-admin/backups",
    tags=["Platform System Backups"],
    dependencies=[Depends(require_platform_super_admin)],
)
super_admin_backup_v1_router = APIRouter(
    prefix="/api/v1/super-admin/backups",
    tags=["Platform System Backups"],
    dependencies=[Depends(require_platform_super_admin)],
)


def _get_systemd_backup_timer_status() -> dict[str, Any]:
    """Reads live `school-erp-backup.timer` status safely without raising."""
    fallback = {
        "unit": "school-erp-backup.timer",
        "schedule": "*-*-* 02:45:00 UTC",
        "active_state": "unknown",
        "enabled_state": "unknown",
        "next_run": None,
        "last_run": None,
    }
    try:
        proc = subprocess.run(
            [
                "systemctl",
                "show",
                "school-erp-backup.timer",
                "--property=ActiveState,UnitFileState,NextElapseUSecRealtime,LastTriggerUSec",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0:
            return fallback
        kv: dict[str, str] = {}
        for line in (proc.stdout or "").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                kv[k.strip()] = v.strip()
        return {
            "unit": "school-erp-backup.timer",
            "schedule": "*-*-* 02:45:00 UTC",
            "active_state": kv.get("ActiveState") or "inactive",
            "enabled_state": kv.get("UnitFileState") or "disabled",
            "next_run": kv.get("NextElapseUSecRealtime") or None,
            "last_run": kv.get("LastTriggerUSec") or None,
        }
    except Exception:
        return fallback


def _list_bundles_in_dir(base: Path) -> list[dict[str, Any]]:
    if not base.exists():
        return []
    items: list[dict[str, Any]] = []
    for bundle in sorted(base.iterdir(), reverse=True):
        if not bundle.is_dir():
            continue
        manifest_file = bundle / "manifest.json"
        meta: dict[str, Any] = {}
        if manifest_file.exists():
            try:
                meta = json.loads(manifest_file.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        total_bytes = sum(f.stat().st_size for f in bundle.rglob("*") if f.is_file())
        ctrl = meta.get("control_plane") or {}
        schools = meta.get("schools") or []
        db_arch = meta.get("database_archive") or {}
        items.append(
            {
                "bundle_name": bundle.name,
                "bundle_path": str(bundle),
                "size_bytes": total_bytes,
                "size_mb": round(total_bytes / (1024 * 1024), 2),
                "created_at_utc": meta.get("created_at_utc"),
                "tier": meta.get("tier") or meta.get("tiers"),
                "encryption": meta.get("encryption") or ENCRYPTION_CIPHER,
                "control_sha256": ctrl.get("sha256"),
                "control_schema_version": ctrl.get("schema_version") or meta.get("control_schema_version"),
                "database_sha256": db_arch.get("sha256"),
                "schools_total": meta.get("schools_total", len(schools)),
                "schools": [
                    {
                        "slug": s.get("slug"),
                        "status": s.get("status"),
                        "schema_version": s.get("schema_version"),
                        "db_size_bytes": (s.get("database_archive") or {}).get("size_bytes"),
                        "db_sha256": (s.get("database_archive") or {}).get("sha256"),
                        "media_size_bytes": (s.get("media_archive") or {}).get("size_bytes") if s.get("media_archive") else 0,
                    }
                    for s in schools
                    if isinstance(s, dict)
                ],
            }
        )
    return items


def _extract_tenant_system_snapshots(slug: str) -> list[dict[str, Any]]:
    """Extracts read-only snapshot health for `slug` from nightly full-system bundles."""
    snaps: list[dict[str, Any]] = []
    for tier in ("daily", "weekly", "monthly"):
        t_dir = BACKUP_ROOT / tier
        if not t_dir.exists():
            continue
        for bundle in sorted(t_dir.iterdir(), reverse=True)[:10]:
            if not bundle.is_dir():
                continue
            mf = bundle / "manifest.json"
            if not mf.is_file():
                continue
            try:
                meta = json.loads(mf.read_text(encoding="utf-8"))
            except Exception:
                continue
            for sch in meta.get("schools") or []:
                if str(sch.get("slug") or "").lower() == slug.lower():
                    db_arch = sch.get("database_archive") or {}
                    med_arch = sch.get("media_archive") or {}
                    total_b = int(db_arch.get("size_bytes") or 0) + int(med_arch.get("size_bytes") or 0)
                    snaps.append(
                        {
                            "bundle_name": bundle.name,
                            "tier": tier,
                            "created_at_utc": meta.get("created_at_utc"),
                            "status": sch.get("status"),
                            "encryption": meta.get("encryption") or ENCRYPTION_CIPHER,
                            "schema_version": sch.get("schema_version"),
                            "db_sha256": db_arch.get("sha256"),
                            "db_size_mb": round(int(db_arch.get("size_bytes") or 0) / (1024 * 1024), 2),
                            "media_size_mb": round(int(med_arch.get("size_bytes") or 0) / (1024 * 1024), 2),
                            "total_size_mb": round(total_b / (1024 * 1024), 2),
                        }
                    )
                    break
    return snaps[:15]


# ------------------------------------------------------------------
# Tenant Backup Endpoints (`/api/v1/system/backups`)
# ------------------------------------------------------------------
@school_backup_router.get("")
async def list_my_school_backups(
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("admin.backups.read")),
) -> dict[str, Any]:
    per_school_dir = (BACKUP_ROOT / "per_school" / tenant.slug).resolve()
    if not per_school_dir.is_relative_to(BACKUP_ROOT.resolve()):
        raise HTTPException(status_code=400, detail="Invalid tenant backup path.")
    return {
        "school": tenant.slug,
        "encryption": ENCRYPTION_CIPHER,
        "timer": _get_systemd_backup_timer_status(),
        "snapshots": _list_bundles_in_dir(per_school_dir),
        "system_snapshots": _extract_tenant_system_snapshots(tenant.slug),
    }


@school_backup_router.post("/trigger")
async def trigger_my_school_backup(
    background_tasks: BackgroundTasks,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("admin.backups.write")),
) -> dict[str, str]:
    background_tasks.add_task(backup_single_school, tenant.slug, "manual", True)
    return {
        "status": "scheduled",
        "message": f"Encrypted DB + Media backup started for {tenant.slug}.",
    }


@school_backup_router.post("/restore")
async def restore_my_school_snapshot(
    bundle_name: str,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("admin.backups.write")),
) -> dict[str, Any]:
    safe_name = os.path.basename(bundle_name)
    if not safe_name or safe_name in {".", ".."} or safe_name != bundle_name:
        raise HTTPException(status_code=400, detail="Invalid backup snapshot name.")
    tenant_backup_root = (BACKUP_ROOT / "per_school" / tenant.slug).resolve()
    bundle_path = (tenant_backup_root / safe_name).resolve()
    if not bundle_path.is_relative_to(tenant_backup_root):
        raise HTTPException(status_code=400, detail="Backup path escapes tenant directory.")
    if not bundle_path.exists():
        raise HTTPException(status_code=404, detail="Backup snapshot not found.")
    res = await restore_school_from_bundle(slug=tenant.slug, bundle_dir=bundle_path, take_safety_snapshot=True)
    return {"status": "restored", "bundle": safe_name, "safety_snapshot": res.get("safety_snapshot")}


@school_backup_router.get("/{bundle_name}/download")
async def download_my_school_snapshot(
    bundle_name: str,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("admin.backups.read")),
) -> StreamingResponse:
    safe_name = os.path.basename(bundle_name)
    if not safe_name or safe_name in {".", ".."} or safe_name != bundle_name:
        raise HTTPException(status_code=400, detail="Invalid backup snapshot name.")
    tenant_backup_root = (BACKUP_ROOT / "per_school" / tenant.slug).resolve()
    bundle_path = (tenant_backup_root / safe_name).resolve()
    if not bundle_path.is_relative_to(tenant_backup_root) or not bundle_path.is_dir():
        raise HTTPException(status_code=404, detail="Backup snapshot not found.")

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(bundle_path, arcname=safe_name)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{tenant.slug}-{safe_name}.tar.gz"'},
    )


@school_backup_router.delete("/{bundle_name}")
async def delete_my_school_snapshot(
    bundle_name: str,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("admin.backups.write")),
) -> dict[str, str]:
    safe_name = os.path.basename(bundle_name)
    if not safe_name or safe_name in {".", ".."} or safe_name != bundle_name:
        raise HTTPException(status_code=400, detail="Invalid backup snapshot name.")
    tenant_backup_root = (BACKUP_ROOT / "per_school" / tenant.slug).resolve()
    bundle_path = (tenant_backup_root / safe_name).resolve()
    if not bundle_path.is_relative_to(tenant_backup_root) or not bundle_path.is_dir():
        raise HTTPException(status_code=404, detail="Backup snapshot not found.")
    shutil.rmtree(bundle_path)
    return {"status": "deleted", "bundle": safe_name}


# ------------------------------------------------------------------
# Super-Admin Backup Console, S3/R2 Settings & Dry-Run Restore Check
# ------------------------------------------------------------------
class S3R2SettingsUpdatePayload(BaseModel):
    s3_enabled: bool = False
    endpoint_url: str | None = None
    bucket: str = ""
    region: str = "auto"
    prefix: str = "eduerp-backups"
    access_key_id: str | None = None
    secret_access_key: str | None = None
    sse_algorithm: str = "AES256"
    retention_daily_days: int = Field(default=14, ge=1, le=365)
    retention_weekly_weeks: int = Field(default=4, ge=1, le=104)
    retention_monthly_months: int = Field(default=12, ge=1, le=120)
    retention_days: int = Field(default=30, ge=1, le=3650)


async def _get_masked_backup_settings() -> dict[str, Any]:
    row: dict[str, Any] = {}
    try:
        async with ControlSessionLocal() as ctrl_db:
            res = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT s3_enabled, endpoint_url, bucket, region, prefix,
                               access_key_id, secret_access_key_encrypted, sse_algorithm,
                               retention_daily_days, retention_weekly_weeks, retention_monthly_months,
                               retention_days, last_test_at, last_test_status, last_test_message,
                               last_sync_at, last_sync_status, last_sync_summary_json,
                               last_verify_at, last_verify_status, last_verify_summary_json,
                               updated_at
                        FROM platform_backup_settings
                        WHERE singleton_key = 'default'
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()
            if res:
                row = dict(res)
    except Exception:
        row = {}

    has_sec, sec_masked = mask_secret(row.get("secret_access_key_encrypted"))
    env_enabled = os.getenv("OFFSITE_S3_ENABLED", "false").lower() == "true"

    def _iso(v: Any) -> str | None:
        return v.isoformat() if hasattr(v, "isoformat") else None

    return {
        "s3_enabled": bool(row.get("s3_enabled", False)),
        "endpoint_url": row.get("endpoint_url") or "",
        "bucket": row.get("bucket") or "",
        "region": row.get("region") or "auto",
        "prefix": row.get("prefix") or "eduerp-backups",
        "access_key_id": row.get("access_key_id") or "",
        "has_secret": has_sec,
        "secret_masked": sec_masked,
        "sse_algorithm": row.get("sse_algorithm") or "AES256",
        "retention_daily_days": int(row.get("retention_daily_days") or 14),
        "retention_weekly_weeks": int(row.get("retention_weekly_weeks") or 4),
        "retention_monthly_months": int(row.get("retention_monthly_months") or 12),
        "retention_days": int(row.get("retention_days") or 30),
        "env_fallback_enabled": env_enabled,
        "last_test_at": _iso(row.get("last_test_at")),
        "last_test_status": row.get("last_test_status"),
        "last_test_message": row.get("last_test_message"),
        "last_sync_at": _iso(row.get("last_sync_at")),
        "last_sync_status": row.get("last_sync_status"),
        "last_sync_summary": row.get("last_sync_summary_json") or {},
        "last_verify_at": _iso(row.get("last_verify_at")),
        "last_verify_status": row.get("last_verify_status"),
        "last_verify_summary": row.get("last_verify_summary_json") or {},
        "updated_at": _iso(row.get("updated_at")),
    }


@super_admin_backup_router.get("")
@super_admin_backup_v1_router.get("")
async def list_system_backups() -> dict[str, Any]:
    s3_settings = await _get_masked_backup_settings()
    return {
        "backup_root": str(BACKUP_ROOT),
        "encryption": ENCRYPTION_CIPHER,
        "timer": _get_systemd_backup_timer_status(),
        "offsite": s3_settings,
        "daily": _list_bundles_in_dir(BACKUP_ROOT / "daily"),
        "weekly": _list_bundles_in_dir(BACKUP_ROOT / "weekly"),
        "monthly": _list_bundles_in_dir(BACKUP_ROOT / "monthly"),
    }


@super_admin_backup_router.get("/s3-settings")
@super_admin_backup_v1_router.get("/s3-settings")
async def get_s3_r2_settings() -> dict[str, Any]:
    return await _get_masked_backup_settings()


@super_admin_backup_router.put("/s3-settings")
@super_admin_backup_v1_router.put("/s3-settings")
async def update_s3_r2_settings(
    payload: S3R2SettingsUpdatePayload,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    bucket_clean = (payload.bucket or "").strip()
    endpoint_clean = (payload.endpoint_url or "").strip() or None
    if payload.s3_enabled or bucket_clean:
        try:
            bucket_clean = validate_s3_bucket_name(bucket_clean)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if endpoint_clean:
        try:
            endpoint_clean = validate_s3_endpoint_url(endpoint_clean)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    async with ControlSessionLocal() as ctrl_db:
        existing = (
            await ctrl_db.execute(
                text(
                    "SELECT secret_access_key_encrypted FROM platform_backup_settings WHERE singleton_key = 'default' LIMIT 1"
                )
            )
        ).mappings().first()
        new_sec = (payload.secret_access_key or "").strip()
        sec_enc = (
            encrypt_secret(new_sec)
            if new_sec
            else (existing["secret_access_key_encrypted"] if existing else None)
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_backup_settings (
                    singleton_key, s3_enabled, endpoint_url, bucket, region, prefix,
                    access_key_id, secret_access_key_encrypted, sse_algorithm,
                    retention_daily_days, retention_weekly_weeks, retention_monthly_months,
                    retention_days, updated_by, updated_at
                )
                VALUES (
                    'default', :en, :ep, :bkt, :reg, :pref,
                    :ak, :sk, :sse,
                    :rd, :rw, :rm, :r_all, :actor, NOW()
                )
                ON CONFLICT (singleton_key) DO UPDATE SET
                    s3_enabled = EXCLUDED.s3_enabled,
                    endpoint_url = EXCLUDED.endpoint_url,
                    bucket = EXCLUDED.bucket,
                    region = EXCLUDED.region,
                    prefix = EXCLUDED.prefix,
                    access_key_id = EXCLUDED.access_key_id,
                    secret_access_key_encrypted = EXCLUDED.secret_access_key_encrypted,
                    sse_algorithm = EXCLUDED.sse_algorithm,
                    retention_daily_days = EXCLUDED.retention_daily_days,
                    retention_weekly_weeks = EXCLUDED.retention_weekly_weeks,
                    retention_monthly_months = EXCLUDED.retention_monthly_months,
                    retention_days = EXCLUDED.retention_days,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                """
            ),
            {
                "en": bool(payload.s3_enabled and bucket_clean),
                "ep": endpoint_clean,
                "bkt": bucket_clean,
                "reg": (payload.region or "auto").strip(),
                "pref": (payload.prefix or "").strip().strip("/"),
                "ak": (payload.access_key_id or "").strip() or None,
                "sk": sec_enc,
                "sse": (payload.sse_algorithm or "AES256").strip(),
                "rd": payload.retention_daily_days,
                "rw": payload.retention_weekly_weeks,
                "rm": payload.retention_monthly_months,
                "r_all": payload.retention_days,
                "actor": admin_label[:180],
            },
        )
        await ctrl_db.commit()

    return await _get_masked_backup_settings()


@super_admin_backup_router.post("/s3-settings/test")
@super_admin_backup_v1_router.post("/s3-settings/test")
async def test_s3_r2_settings_endpoint() -> dict[str, Any]:
    db_cfg = await load_control_plane_s3_config()
    st = "OK"
    msg = ""
    res: dict[str, Any] = {}
    try:
        res = await asyncio.to_thread(test_s3_r2_connection, db_cfg)
        msg = f"Connected to s3://{res['bucket']} ({res['endpoint_url']})"
    except Exception as exc:
        st = "FAILED"
        msg = str(exc)[:300]

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE platform_backup_settings
                SET last_test_at = NOW(), last_test_status = :st, last_test_message = :msg, updated_at = NOW()
                WHERE singleton_key = 'default'
                """
            ),
            {"st": st, "msg": msg},
        )
        await ctrl_db.commit()

    if st != "OK":
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"S3/R2 test failed: {msg}")
    return {"status": "ok", "message": msg, **res}


@super_admin_backup_router.post("/verify")
@super_admin_backup_v1_router.post("/verify")
async def verify_backup_dry_run_endpoint(
    bundle_name: str | None = Query(default=None),
    tier: str = Query(default="daily", pattern="^(daily|weekly|monthly)$"),
) -> dict[str, Any]:
    """Non-destructive backup integrity & dry-run restore check (SHA-256 + decrypt + pg_restore --list)."""
    tier_dir = (BACKUP_ROOT / tier).resolve()
    if bundle_name:
        safe = os.path.basename(bundle_name)
        if not safe or safe != bundle_name or safe in {".", ".."}:
            raise HTTPException(status_code=400, detail="Invalid bundle_name.")
        target = (tier_dir / safe).resolve()
        if not target.is_relative_to(tier_dir) or not target.is_dir():
            raise HTTPException(status_code=404, detail="Backup bundle not found.")
    else:
        candidates = sorted([p for p in tier_dir.iterdir() if p.is_dir()], reverse=True) if tier_dir.exists() else []
        if not candidates:
            raise HTTPException(status_code=404, detail=f"No {tier} backup bundles found.")
        target = candidates[0]

    report = await asyncio.to_thread(verify_backup_bundle, target)
    try:
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE platform_backup_settings
                    SET last_verify_at = NOW(),
                        last_verify_status = :st,
                        last_verify_summary_json = CAST(:summary AS jsonb),
                        updated_at = NOW()
                    WHERE singleton_key = 'default'
                    """
                ),
                {
                    "st": "VALID" if report["valid"] else "FAILED",
                    "summary": json.dumps(report, ensure_ascii=False),
                },
            )
            await ctrl_db.commit()
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to persist backup verify status: %s", exc)
    return report


@super_admin_backup_router.post("/sync-offsite")
@super_admin_backup_v1_router.post("/sync-offsite")
async def trigger_offsite_sync_now() -> dict[str, Any]:
    db_cfg = await load_control_plane_s3_config()
    st = "OK"
    try:
        res = await asyncio.to_thread(sync_backups_to_offsite, True, dry_run=False, config_override=db_cfg)
        if not res.get("enabled"):
            st = "DISABLED"
    except Exception as exc:
        st = "FAILED"
        res = {"enabled": True, "error": str(exc)[:300]}

    try:
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE platform_backup_settings
                    SET last_sync_at = NOW(),
                        last_sync_status = :st,
                        last_sync_summary_json = CAST(:summary AS jsonb),
                        updated_at = NOW()
                    WHERE singleton_key = 'default'
                    """
                ),
                {"st": st, "summary": json.dumps(res, ensure_ascii=False)},
            )
            await ctrl_db.commit()
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to persist offsite backup sync status: %s", exc)

    if st == "FAILED":
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=res.get("error", "Off-site sync failed"))
    return {"status": st.lower(), **res}


@super_admin_backup_router.post("/trigger-system")
@super_admin_backup_v1_router.post("/trigger-system")
async def trigger_full_system_backup(
    background_tasks: BackgroundTasks,
    tier: str | None = None,
) -> dict[str, str]:
    background_tasks.add_task(backup_full_system, tier)
    return {"status": "scheduled", "tier": tier or "auto-gfs"}


@super_admin_backup_router.post("/cleanup-now")
@super_admin_backup_v1_router.post("/cleanup-now")
async def run_weekly_disk_cleanup_now() -> dict[str, Any]:
    s3_cfg = await _get_masked_backup_settings()
    result = weekly_cleanup(
        daily_keep_days=s3_cfg.get("retention_daily_days", 14),
        weekly_keep_weeks=s3_cfg.get("retention_weekly_weeks", 4),
        monthly_keep_months=s3_cfg.get("retention_monthly_months", 12),
    )
    return {"status": "cleaned", **result}
