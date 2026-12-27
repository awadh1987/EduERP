from __future__ import annotations

import io
import json
import os
import shutil
import tarfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.core.security import AuthenticatedUser, require_permission
from app.core.tenancy import TenantContext, resolve_tenant
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from backup_and_recovery_manager import (
    BACKUP_ROOT,
    backup_full_system,
    backup_single_school,
    restore_school_from_bundle,
    weekly_cleanup,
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


def _list_bundles_in_dir(base: Path) -> list[dict[str, Any]]:
    if not base.exists():
        return []
    items: list[dict[str, Any]] = []
    for bundle in sorted(base.iterdir(), reverse=True):
        if not bundle.is_dir():
            continue
        manifest_file = bundle / "manifest.json"
        meta = {}
        if manifest_file.exists():
            meta = json.loads(manifest_file.read_text(encoding="utf-8"))
        total_bytes = sum(f.stat().st_size for f in bundle.rglob("*") if f.is_file())
        items.append(
            {
                "bundle_name": bundle.name,
                "bundle_path": str(bundle),
                "size_mb": round(total_bytes / (1024 * 1024), 2),
                "created_at_utc": meta.get("created_at_utc"),
                "tier": meta.get("tier") or meta.get("tiers"),
            }
        )
    return items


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
        "snapshots": _list_bundles_in_dir(per_school_dir),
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
) -> dict[str, str]:
    safe_name = os.path.basename(bundle_name)
    if not safe_name or safe_name in {".", ".."} or safe_name != bundle_name:
        raise HTTPException(status_code=400, detail="Invalid backup snapshot name.")
    tenant_backup_root = (BACKUP_ROOT / "per_school" / tenant.slug).resolve()
    bundle_path = (tenant_backup_root / safe_name).resolve()
    if not bundle_path.is_relative_to(tenant_backup_root):
        raise HTTPException(status_code=400, detail="Backup path escapes tenant directory.")
    if not bundle_path.exists():
        raise HTTPException(status_code=404, detail="Backup snapshot not found.")
    await restore_school_from_bundle(slug=tenant.slug, bundle_dir=bundle_path)
    return {"status": "restored", "bundle": safe_name}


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


@super_admin_backup_router.get("")
@super_admin_backup_v1_router.get("")
async def list_system_backups() -> dict[str, Any]:
    return {
        "daily": _list_bundles_in_dir(BACKUP_ROOT / "daily"),
        "weekly": _list_bundles_in_dir(BACKUP_ROOT / "weekly"),
        "monthly": _list_bundles_in_dir(BACKUP_ROOT / "monthly"),
    }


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
    result = weekly_cleanup()
    return {"status": "cleaned", **result}
