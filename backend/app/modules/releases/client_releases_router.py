"""Platform Client Releases Registry & Deterministic Campus Edge Server Kit Builder (Phase P8).

Exposes:
  - Super-Admin Release Manager (`/api/v1/super-admin/client-releases`):
      * GET    /api/v1/super-admin/client-releases
      * POST   /api/v1/super-admin/client-releases        (multipart binary upload OR external HTTPS URL)
      * PATCH  /api/v1/super-admin/client-releases/{id}
      * DELETE /api/v1/super-admin/client-releases/{id}
  - Public Downloads Hub & Campus Edge Kit (`/api/v1/public/client-releases`):
      * GET    /api/v1/public/client-releases
      * GET    /api/v1/public/client-releases/campus-edge-kit.zip
      * GET    /api/v1/public/client-releases/{id}/download

Security guarantees:
  - Strict magic-byte validation on binary uploads:
      * WINDOWS_EXE (.exe / .msi): DOS/PE `4D 5A` (`MZ`) or MSI OLE `D0 CF 11 E0`
      * ANDROID_APK (.apk): ZIP `50 4B 03 04` (`PK\\x03\\x04`) + valid ZipFile containing `AndroidManifest.xml`
      * CAMPUS_EDGE_KIT (.zip): ZIP `50 4B 03 04` (`PK\\x03\\x04`) + valid ZipFile
  - Real SHA-256 digest & byte size computation; strict storage confinement under
    `<MEDIA_ROOT>/platform/releases/`.
  - External release URLs must use `https://` and must not target private/loopback addresses.
  - Deterministic, secret-free Campus Edge Kit ZIP builder (never reads `.env` or live credentials).
"""
from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.tenancy import ControlSessionLocal, settings
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin

super_admin_client_releases_router = APIRouter(
    prefix="/api/v1/super-admin/client-releases",
    tags=["Super-Admin Client Releases"],
)
public_client_releases_router = APIRouter(
    prefix="/api/v1/public/client-releases",
    tags=["Public Client Releases & Campus Edge Kit"],
)

VALID_TARGET_PLATFORMS = frozenset({"ANDROID_APK", "WINDOWS_EXE", "CAMPUS_EDGE_KIT"})
VALID_CHANNELS = frozenset({"STABLE", "BETA", "NIGHTLY"})
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
SAFE_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,31}$")
SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
MAX_RELEASE_UPLOAD_BYTES = 250 * 1024 * 1024  # 250 MB

CAMPUS_EDGE_KIT_VERSION = "2.8.0"
CAMPUS_EDGE_KIT_FILENAME = "campus-edge-kit.zip"
_DETERMINISTIC_ZIP_DATE = (2026, 12, 28, 0, 0, 0)

_REPO_ROOT = Path(__file__).resolve().parents[4]


def _get_releases_dir() -> Path:
    media_root = Path(os.getenv("MEDIA_ROOT", "/opt/school-erp/media")).resolve()
    releases_dir = (media_root / "platform" / "releases").resolve()
    if not releases_dir.is_relative_to(media_root):
        raise ValueError("Releases directory escaped MEDIA_ROOT.")
    return releases_dir


def _sanitize_release_filename(raw_name: str, fallback_ext: str) -> str:
    base = Path(raw_name or f"release{fallback_ext}").name.strip()
    cleaned = SAFE_FILENAME_RE.sub("-", base).strip(".-")
    if not cleaned:
        cleaned = f"release{fallback_ext}"
    if "." not in cleaned:
        cleaned = f"{cleaned}{fallback_ext}"
    return cleaned[:180]


def validate_external_release_url(raw_url: str | None) -> str | None:
    if raw_url is None:
        return None
    cleaned = raw_url.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.netloc or not parsed.hostname:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="External release URL must be a valid https:// URL.",
        )
    host = parsed.hostname.lower().strip(".")
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local") or host.endswith(".internal"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="External release URL cannot target loopback or internal hosts.",
        )
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="External release URL cannot target private IP addresses.",
            )
    except ValueError:
        pass
    return cleaned


def validate_release_binary(
    *,
    target_platform: str,
    file_name: str,
    raw_bytes: bytes,
) -> tuple[str, int]:
    """Enforces strict magic-byte & structural integrity checks on uploaded binaries.

    Returns `(sha256_hex, size_bytes)` if valid; raises HTTP 422 on invalid/spoofed files.
    """
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded binary file is empty.",
        )
    if len(raw_bytes) > MAX_RELEASE_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded binary exceeds maximum allowed size (250 MB).",
        )

    lower_name = (file_name or "").strip().lower()

    if target_platform == "WINDOWS_EXE":
        if not (lower_name.endswith(".exe") or lower_name.endswith(".msi")):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="WINDOWS_EXE releases must use a .exe or .msi filename.",
            )
        is_pe = len(raw_bytes) >= 2 and raw_bytes[:2] == b"MZ"  # 4D 5A
        is_msi = len(raw_bytes) >= 4 and raw_bytes[:4] == b"\xd0\xcf\x11\xe0"  # D0 CF 11 E0
        if lower_name.endswith(".exe") and not is_pe:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid Windows .exe binary: DOS/PE magic header (4D 5A / MZ) not found.",
            )
        if lower_name.endswith(".msi") and not is_msi:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid Windows .msi installer: MSI magic header (D0 CF 11 E0) not found.",
            )
        if not (is_pe or is_msi):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid Windows installer magic bytes (expected DOS/PE 4D 5A or MSI D0 CF 11 E0).",
            )

    elif target_platform == "ANDROID_APK":
        if not lower_name.endswith(".apk"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="ANDROID_APK releases must use a .apk filename.",
            )
        if len(raw_bytes) < 4 or raw_bytes[:4] != b"PK\x03\x04":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid Android .apk archive: ZIP magic header (50 4B 03 04) not found.",
            )
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                names = set(zf.namelist())
                if "AndroidManifest.xml" not in names:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="Invalid Android .apk package: missing AndroidManifest.xml entry.",
                    )
        except HTTPException:
            raise
        except zipfile.BadZipFile as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Corrupt Android .apk archive: unable to parse ZIP structure.",
            ) from exc

    elif target_platform == "CAMPUS_EDGE_KIT":
        if not lower_name.endswith(".zip"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="CAMPUS_EDGE_KIT releases must use a .zip filename.",
            )
        if len(raw_bytes) < 4 or raw_bytes[:4] != b"PK\x03\x04":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid Campus Edge Kit .zip: ZIP magic header (50 4B 03 04) not found.",
            )
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                if not zf.namelist():
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="Uploaded .zip archive is empty.",
                    )
        except HTTPException:
            raise
        except zipfile.BadZipFile as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Corrupt .zip archive.",
            ) from exc
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported target_platform: {target_platform}",
        )

    digest = hashlib.sha256(raw_bytes).hexdigest()
    return digest, len(raw_bytes)


def _serialize_release_row(row: dict[str, Any]) -> dict[str, Any]:
    rid = str(row["id"])
    has_binary = bool(row.get("storage_path"))
    has_external = bool(row.get("external_url"))
    return {
        "id": rid,
        "target_platform": row["target_platform"],
        "version": row["version"],
        "channel": row["channel"],
        "title_ar": row["title_ar"],
        "title_en": row["title_en"],
        "notes_ar": row.get("notes_ar"),
        "notes_en": row.get("notes_en"),
        "file_name": row.get("file_name"),
        "has_local_binary": has_binary,
        "external_url": row.get("external_url"),
        "file_size_bytes": int(row["file_size_bytes"]) if row.get("file_size_bytes") is not None else None,
        "sha256_checksum": row.get("sha256_checksum"),
        "min_os_requirements": row.get("min_os_requirements"),
        "is_published": bool(row["is_published"]),
        "is_latest": bool(row["is_latest"]),
        "requires_active_subscription": bool(row.get("requires_active_subscription", True)),
        "download_count": int(row.get("download_count") or 0),
        "download_url": (
            f"/api/v1/public/client-releases/{rid}/download"
            if (has_binary or has_external) and row["target_platform"] != "CAMPUS_EDGE_KIT"
            else None
        ),
        "created_at": row["created_at"].isoformat() if hasattr(row.get("created_at"), "isoformat") else row.get("created_at"),
        "updated_at": row["updated_at"].isoformat() if hasattr(row.get("updated_at"), "isoformat") else row.get("updated_at"),
    }


# ------------------------------------------------------------------
# Deterministic Secret-Free Campus Edge Server Kit Builder
# ------------------------------------------------------------------
def _build_env_edge_example(
    base_domain: str,
    *,
    watermark: dict[str, Any] | None = None,
) -> str:
    wm = watermark or {}
    slug = str(wm.get("tenant_slug") or "your-school-slug")
    tenant_id = str(wm.get("tenant_id") or "")
    kit_jti = str(wm.get("kit_jti") or "")
    issued_by = str(wm.get("issued_by_email") or "")
    issued_at = str(wm.get("issued_at") or "")
    expires_at = str(wm.get("expires_at") or "")
    lease_token = str(wm.get("lease_token") or "CHANGE_ME_PASTE_EDGE_LICENSE_LEASE_TOKEN")
    wm_block = ""
    if wm:
        wm_block = f"""# Licensed Institution Watermark (DO NOT REDISTRIBUTE):
#   Tenant ID     : {tenant_id}
#   Tenant Slug   : {slug}
#   Issued By     : {issued_by}
#   Issued At UTC : {issued_at}
#   Lease Expires : {expires_at}
#   Kit JTI       : {kit_jti}
# ==============================================================================
"""
    return f"""# ==============================================================================
# EduCloud ERP — Campus Edge Local Server Configuration (.env.edge.example)
# ==============================================================================
{wm_block}# Copy this file to `.env.edge` and replace ALL CHANGE_ME values before starting.
# NEVER commit `.env.edge` or share your EDGE_SYNC_TOKEN or lease token publicly.
# ==============================================================================

# 1. Institution Cloud Identity & 14-Day Offline License Lease
BASE_DOMAIN={base_domain}
EDGE_MODE=true
EDGE_TENANT_SLUG={slug}
EDGE_NODE_ID=campus-01-edge
CLOUD_SYNC_URL=https://{slug}.{base_domain}/api/v1/sync/push
EDGE_LEASE_RENEW_URL=https://{slug}.{base_domain}/api/v1/edge-node/renew-lease
EDGE_LICENSE_LEASE_FILE=./LICENSE_LEASE.json
EDGE_LICENSE_KIT_JTI={kit_jti}
EDGE_LICENSE_LEASE_TOKEN={lease_token}

# Generate this token inside your institution dashboard:
# Dashboard -> Infrastructure / Edge Sync -> Register Edge Node
EDGE_SYNC_TOKEN=CHANGE_ME_PASTE_EDGE_SYNC_TOKEN_FROM_DASHBOARD

# 2. Local Campus PostgreSQL (LAN Only)
EDGE_DB_USER=edge_admin
EDGE_DB_PASSWORD=CHANGE_ME_STRONG_LOCAL_DB_PASSWORD_MIN_16_CHARS
EDGE_DB_NAME=tenant_edge_local
EDGE_TENANT_DB_URL=postgresql+asyncpg://${{EDGE_DB_USER}}:${{EDGE_DB_PASSWORD}}@localhost:5432/${{EDGE_DB_NAME}}

# 3. Sync Frequency & Local State
EDGE_SYNC_BATCH_SIZE=100
EDGE_SYNC_INTERVAL_SECONDS=30
EDGE_SYNC_STATE_FILE=./edge_sync_state.json
EDGE_LAN_DOMAIN=campus.local
EDGE_SOFTWARE_VERSION={CAMPUS_EDGE_KIT_VERSION}
"""


def _build_start_edge_windows_ps1(base_domain: str) -> str:
    return f"""<#
.SYNOPSIS
  EduCloud ERP — Campus Edge Local Server Launcher for Windows 10/11 & Windows Server
.DESCRIPTION
  Supports two deployment modes on a Campus LAN computer:
    1) Docker Desktop full offline stack (`docker-compose.edge.yml`)
    2) Lightweight Python Sync Agent (`edge_agent.py`) synced with {base_domain}
.EXAMPLE
  .\\start-edge-windows.ps1
  .\\start-edge-windows.ps1 -Mode python
#>
param(
  [ValidateSet("auto", "docker", "python")]
  [string]$Mode = "auto"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " EduCloud ERP — Campus Edge Server Kit v{CAMPUS_EDGE_KIT_VERSION}" -ForegroundColor Cyan
Write-Host " Cloud Base Domain: {base_domain}" -ForegroundColor DarkCyan
Write-Host "============================================================" -ForegroundColor Cyan

$EnvFile = Join-Path $ScriptDir ".env.edge"
$ExampleFile = Join-Path $ScriptDir ".env.edge.example"

if (-not (Test-Path $EnvFile)) {{
  Copy-Item $ExampleFile $EnvFile
  Write-Host "[ACTION REQUIRED] Created .env.edge from template." -ForegroundColor Yellow
  Write-Host "Please edit .env.edge and fill in EDGE_TENANT_SLUG, CLOUD_SYNC_URL, EDGE_SYNC_TOKEN, and EDGE_DB_PASSWORD, then re-run this script." -ForegroundColor Yellow
  exit 1
}}

$EnvContent = Get-Content $EnvFile -Raw
if ($EnvContent -match "CHANGE_ME_") {{
  Write-Host "[ERROR] .env.edge still contains CHANGE_ME_* placeholders. Please configure real values first." -ForegroundColor Red
  exit 1
}}

# Load .env.edge variables into current process
Get-Content $EnvFile | ForEach-Object {{
  $line = $_.Trim()
  if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {{
    $parts = $line.Split("=", 2)
    [System.Environment]::SetEnvironmentVariable($parts[0].Trim(), $parts[1].Trim(), "Process")
  }}
}}

$HasDocker = [bool](Get-Command docker -ErrorAction SilentlyContinue)
$HasPython = [bool](Get-Command python -ErrorAction SilentlyContinue)

if ($Mode -eq "auto") {{
  if ($HasDocker) {{ $Mode = "docker" }}
  elseif ($HasPython) {{ $Mode = "python" }}
  else {{
    Write-Host "[ERROR] Neither Docker Desktop nor Python 3.11+ was found in PATH." -ForegroundColor Red
    exit 1
  }}
}}

if ($Mode -eq "docker") {{
  Write-Host "[INFO] Starting Campus Edge stack via Docker Compose..." -ForegroundColor Green
  docker compose -f docker-compose.edge.yml --env-file .env.edge up -d
  Write-Host "[OK] Campus Edge containers started. Check logs with: docker compose -f docker-compose.edge.yml logs -f sync-agent" -ForegroundColor Green
}} else {{
  Write-Host "[INFO] Starting Campus Edge Python Sync Agent (edge_agent.py)..." -ForegroundColor Green
  if (-not (Test-Path ".venv")) {{
    python -m venv .venv
  }}
  & .\\.venv\\Scripts\\python.exe -m pip install --quiet --upgrade pip httpx sqlalchemy asyncpg
  & .\\.venv\\Scripts\\python.exe edge_agent.py
}}
"""


def _build_start_edge_linux_sh(base_domain: str) -> str:
    return f"""#!/usr/bin/env bash
# ==============================================================================
# EduCloud ERP — Campus Edge Local Server Launcher for Ubuntu / Debian Linux
# ==============================================================================
# Usage:
#   chmod +x start-edge-linux.sh
#   ./start-edge-linux.sh          # auto-detects Docker Compose or Python 3
#   ./start-edge-linux.sh docker   # force Docker Compose stack
#   ./start-edge-linux.sh python   # force lightweight Python sync agent
# ==============================================================================
set -euo pipefail

MODE="${{1:-auto}}"
SCRIPT_DIR="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
cd "${{SCRIPT_DIR}}"

echo "============================================================"
echo " EduCloud ERP — Campus Edge Server Kit v{CAMPUS_EDGE_KIT_VERSION}"
echo " Cloud Base Domain: {base_domain}"
echo "============================================================"

if [[ ! -f ".env.edge" ]]; then
  cp .env.edge.example .env.edge
  echo "[ACTION REQUIRED] Created .env.edge from template."
  echo "Edit .env.edge with your EDGE_TENANT_SLUG, CLOUD_SYNC_URL, EDGE_SYNC_TOKEN, and EDGE_DB_PASSWORD, then re-run."
  exit 1
fi

if grep -q "CHANGE_ME_" .env.edge; then
  echo "[ERROR] .env.edge still contains CHANGE_ME_* placeholders. Please configure it first." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091
source .env.edge
set +a

if [[ "${{MODE}}" == "auto" ]]; then
  if command -v docker >/dev/null 2>&1; then
    MODE="docker"
  elif command -v python3 >/dev/null 2>&1; then
    MODE="python"
  else
    echo "[ERROR] Neither Docker nor Python 3 is installed." >&2
    exit 1
  fi
fi

if [[ "${{MODE}}" == "docker" ]]; then
  echo "[INFO] Starting Campus Edge stack via Docker Compose..."
  docker compose -f docker-compose.edge.yml --env-file .env.edge up -d
  echo "[OK] Campus Edge containers running. Inspect sync logs: docker compose -f docker-compose.edge.yml logs -f sync-agent"
else
  echo "[INFO] Starting Campus Edge Python Sync Agent (edge_agent.py)..."
  if [[ ! -d ".venv" ]]; then
    python3 -m venv .venv
  fi
  .venv/bin/pip install --quiet --upgrade pip httpx sqlalchemy asyncpg
  exec .venv/bin/python edge_agent.py
fi
"""


def _build_readme_ar_en(
    base_domain: str,
    *,
    watermark: dict[str, Any] | None = None,
) -> str:
    wm = watermark or {}
    wm_section = ""
    if wm:
        wm_section = f"""
---

## شهادة الترخيص والعلامة المائية | Commercial License Watermark

- **Tenant ID**: `{wm.get("tenant_id")}`
- **Tenant Slug**: `{wm.get("tenant_slug")}`
- **Plan Code**: `{wm.get("plan_code")}`
- **Subscription Status**: `{wm.get("subscription_status", "ACTIVE")}`
- **Issued By**: `{wm.get("issued_by_email")}`
- **Issued At (UTC)**: `{wm.get("issued_at")}`
- **Offline Lease Expires At (UTC)**: `{wm.get("expires_at")}` (14-day rolling lease)
- **Kit JTI**: `{wm.get("kit_jti")}`

> هذه الحزمة مرخّصة حصرياً للمنشأة المذكورة أعلاه وتتضمن ملف `LICENSE_LEASE.json` موقّعاً رقمياً لمدة 14 يوماً. يتم تجديد الرخصة تلقائياً عبر `POST /api/v1/edge-node/renew-lease` طالما كان الاشتراك السحابي سارياً.
"""
    return f"""# حزمة خادم الحرم المحلي بدون إنترنت | Campus Edge Server Kit (v{CAMPUS_EDGE_KIT_VERSION})

> **نظام سحابة التعليم المؤسسي — EduCloud ERP (`{base_domain}`)**  
> تشغيل محلي مستمر داخل شبكة المدرسة أو الجامعة (LAN) لمدة تصل إلى **14 يوماً بدون إنترنت** مع مزامنة تفاضلية آمنة وموقّعة فور عودة الاتصال.
{wm_section}
---

## المحتويات | Package Contents

1. `docker-compose.edge.yml` — ملف تشغيل حزمة الخادم المحلي (PostgreSQL 16 + Redis + API + Sync Agent + Nginx).
2. `edge_agent.py` — وكيل المزامنة التفاضلية الآمن (`POST /api/v1/sync/push`) مع التحقق من رخصة 14 يوماً وتجديدها عبر `POST /api/v1/edge-node/renew-lease`.
3. `.env.edge.example` — نموذج الإعدادات المحلية (خالٍ تماماً من أي مفاتيح أو أسرار إنتاجية سحابية).
4. `LICENSE_LEASE.json` — رخصة التشغيل المحلي الموقّعة لمدة 14 يوماً (عند التصدير من لوحة إدارة المنشأة).
5. `start-edge-windows.ps1` — سكربت تشغيل سريع لنظام **Windows 10/11 / Server** (يدعم Docker Desktop أو Python).
6. `start-edge-linux.sh` — سكربت تشغيل سريع لنظام **Ubuntu / Debian Linux**.

---

## خطوات التشغيل السريع (العربية)

1. **إنشاء رمز المزامنة من السحابة**:
   - ادخل إلى لوحة إدارة منشأتك على `https://<slug>.{base_domain}/dashboard`.
   - سجّل عقدة الحرم المحلي (Edge Node) واحصل على `EDGE_NODE_ID` و `EDGE_SYNC_TOKEN`.
2. **تهيئة ملف الإعدادات**:
   - انسخ `.env.edge.example` إلى `.env.edge`.
   - أدخل `EDGE_TENANT_SLUG` و `CLOUD_SYNC_URL` و `EDGE_SYNC_TOKEN` وكلمة مرور قاعدة البيانات المحلية `EDGE_DB_PASSWORD`.
3. **التشغيل على Windows**:
   - افتح PowerShell داخل مجلد الحزمة ونفّذ:
     ```powershell
     .\\start-edge-windows.ps1
     ```
4. **التشغيل على Ubuntu / Debian**:
   ```bash
   chmod +x start-edge-linux.sh
   ./start-edge-linux.sh
   ```
5. **المزامنة التلقائية**:
   - يعمل `edge_agent.py` كل 30 ثانية لرفع سجلات الحضور وإيصالات المقصف والمكتبة والدرجات بشكل غير قابل للتكرار (Idempotent) وسحب التحديثات السحابية.

---

## Quick Start Guide (English)

1. **Provision an Edge Node Token**:
   - Sign in to your institution dashboard at `https://<slug>.{base_domain}/dashboard`.
   - Register a new Campus Edge Node and copy its `EDGE_NODE_ID` and `EDGE_SYNC_TOKEN`.
2. **Configure `.env.edge`**:
   - Copy `.env.edge.example` to `.env.edge` and replace all `CHANGE_ME_*` placeholders.
3. **Run on Windows 10/11 or Windows Server**:
   ```powershell
   .\\start-edge-windows.ps1
   ```
   *(Pass `-Mode python` to run only the lightweight Python sync agent against a local PostgreSQL instance.)*
4. **Run on Ubuntu / Debian Linux**:
   ```bash
   chmod +x start-edge-linux.sh
   ./start-edge-linux.sh
   ```
5. **Security Notes**:
   - Keep `.env.edge` restricted to administrator accounts only (`chmod 600 .env.edge` on Linux).
   - Never expose PostgreSQL (5432) or Ollama (11434) ports directly to the public internet.
"""


def build_campus_edge_kit_zip(
    *,
    license_watermark: dict[str, Any] | None = None,
) -> tuple[bytes, str, list[str]]:
    """Builds a clean, secret-free `campus-edge-kit.zip` archive in memory.

    When `license_watermark` is provided (authenticated Enterprise provisioning),
    embeds watermarked `README_CAMPUS_EDGE_AR_EN.md`, `.env.edge.example`, and
    signed 14-day `LICENSE_LEASE.json` with zero cloud `.env` secrets.
    """
    base_domain = settings.BASE_DOMAIN or "edu-ye.online"
    wm = license_watermark or None
    slug_for_urls = str(wm["tenant_slug"]) if wm and wm.get("tenant_slug") else "your-school-slug"

    compose_path = _REPO_ROOT / "deploy" / "docker-compose.edge.yml"
    edge_agent_path = _REPO_ROOT / "backend" / "edge_agent.py"

    if compose_path.is_file():
        compose_src = compose_path.read_text(encoding="utf-8")
        # Make standalone kit compose self-contained with `.env.edge`
        compose_src = compose_src.replace("../backend/.env", ".env.edge")
        compose_src = compose_src.replace("erpdomain.com", base_domain)
    else:
        compose_src = "# EduCloud Campus Edge Docker Compose\nversion: '3.9'\n"

    if edge_agent_path.is_file():
        edge_agent_src = edge_agent_path.read_text(encoding="utf-8")
        edge_agent_src = edge_agent_src.replace(
            "https://erpdomain.com/api/v1/sync/push",
            f"https://{slug_for_urls}.{base_domain}/api/v1/sync/push",
        )
    else:
        edge_agent_src = "#!/usr/bin/env python3\n# EduCloud Campus Edge Sync Agent\n"

    files: list[tuple[str, bytes, int]] = [
        ("docker-compose.edge.yml", compose_src.encode("utf-8"), 0o644),
        ("edge_agent.py", edge_agent_src.encode("utf-8"), 0o755),
        (".env.edge.example", _build_env_edge_example(base_domain, watermark=wm).encode("utf-8"), 0o644),
        ("start-edge-windows.ps1", _build_start_edge_windows_ps1(base_domain).encode("utf-8"), 0o644),
        ("start-edge-linux.sh", _build_start_edge_linux_sh(base_domain).encode("utf-8"), 0o755),
        ("README_CAMPUS_EDGE_AR_EN.md", _build_readme_ar_en(base_domain, watermark=wm).encode("utf-8"), 0o644),
    ]

    if wm:
        lease_payload = {
            "license_format": "eduerp-campus-edge-lease-v1",
            "tenant_id": wm["tenant_id"],
            "tenant_slug": wm["tenant_slug"],
            "plan_code": wm["plan_code"],
            "subscription_status": wm.get("subscription_status", "ACTIVE"),
            "kit_jti": wm["kit_jti"],
            "issued_by_email": wm.get("issued_by_email"),
            "issued_at": wm["issued_at"],
            "expires_at": wm["expires_at"],
            "lease_duration_days": int(wm.get("lease_duration_days", 14)),
            "renew_url": f"https://{slug_for_urls}.{base_domain}/api/v1/edge-node/renew-lease",
            "lease_token": wm["lease_token"],
            "watermark": {
                "tenant_id": wm["tenant_id"],
                "slug": wm["tenant_slug"],
                "issued_by_email": wm.get("issued_by_email"),
                "timestamp": wm["issued_at"],
                "kit_jti": wm["kit_jti"],
            },
        }
        files.append(
            (
                "LICENSE_LEASE.json",
                json.dumps(lease_payload, indent=2, ensure_ascii=False).encode("utf-8"),
                0o600,
            )
        )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for arcname, payload_bytes, perm in files:
            info = zipfile.ZipInfo(filename=arcname, date_time=_DETERMINISTIC_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (perm & 0xFFFF) << 16
            zf.writestr(info, payload_bytes)

    zip_bytes = buf.getvalue()
    sha256_hex = hashlib.sha256(zip_bytes).hexdigest()
    file_names = [f[0] for f in files]
    return zip_bytes, sha256_hex, file_names


# ------------------------------------------------------------------
# Schemas
# ------------------------------------------------------------------
class ClientReleasePatchRequest(BaseModel):
    version: str | None = Field(default=None, min_length=1, max_length=32)
    channel: str | None = Field(default=None, max_length=16)
    title_ar: str | None = Field(default=None, min_length=2, max_length=200)
    title_en: str | None = Field(default=None, min_length=2, max_length=200)
    notes_ar: str | None = None
    notes_en: str | None = None
    external_url: str | None = None
    sha256_checksum: str | None = None
    min_os_requirements: str | None = Field(default=None, max_length=120)
    is_published: bool | None = None
    is_latest: bool | None = None
    requires_active_subscription: bool | None = None


# ------------------------------------------------------------------
# Super-Admin Client Releases CRUD + Multipart Binary Upload
# ------------------------------------------------------------------
@super_admin_client_releases_router.get("")
async def list_super_admin_client_releases(
    target_platform: str | None = Query(default=None),
    _actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Lists all registered native client releases and live Campus Edge Kit metadata."""
    where_clause = ""
    params: dict[str, Any] = {}
    if target_platform:
        tp = target_platform.strip().upper()
        if tp not in VALID_TARGET_PLATFORMS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid target_platform: {target_platform}",
            )
        where_clause = "WHERE target_platform = :tp"
        params["tp"] = tp

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT id, target_platform, version, channel,
                           title_ar, title_en, notes_ar, notes_en,
                           file_name, storage_path, external_url,
                           file_size_bytes, sha256_checksum, min_os_requirements,
                           is_published, is_latest,
                           COALESCE(requires_active_subscription, TRUE) AS requires_active_subscription,
                           download_count,
                           created_at, updated_at
                    FROM platform_client_releases
                    {where_clause}
                    ORDER BY created_at DESC
                    """
                ),
                params,
            )
        ).mappings().all()

    kit_bytes, kit_sha, kit_files = build_campus_edge_kit_zip()
    return {
        "releases": [_serialize_release_row(dict(r)) for r in rows],
        "built_in_campus_edge_kit": {
            "version": CAMPUS_EDGE_KIT_VERSION,
            "file_name": CAMPUS_EDGE_KIT_FILENAME,
            "file_size_bytes": len(kit_bytes),
            "sha256_checksum": kit_sha,
            "download_url": None,
            "requires_authenticated_provisioning": True,
            "provisioning_endpoint": "/api/v1/tenant-settings/edge-node/provision-kit",
            "contents": kit_files,
        },
    }


@super_admin_client_releases_router.post("", status_code=status.HTTP_201_CREATED)
async def create_super_admin_client_release(
    target_platform: str = Form(...),
    version: str = Form(...),
    title_ar: str = Form(...),
    title_en: str = Form(...),
    channel: str = Form("STABLE"),
    notes_ar: str | None = Form(default=None),
    notes_en: str | None = Form(default=None),
    external_url: str | None = Form(default=None),
    sha256_checksum: str | None = Form(default=None),
    min_os_requirements: str | None = Form(default=None),
    is_published: bool = Form(True),
    is_latest: bool = Form(True),
    requires_active_subscription: bool = Form(True),
    file: UploadFile | None = File(default=None),
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Creates a client release via validated binary upload OR external HTTPS release URL."""
    tp = target_platform.strip().upper()
    if tp not in VALID_TARGET_PLATFORMS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="target_platform must be ANDROID_APK, WINDOWS_EXE, or CAMPUS_EDGE_KIT.",
        )

    ver = version.strip()
    if not SAFE_VERSION_RE.match(ver):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid release version format (e.g. 2.8.0).",
        )

    ch = (channel or "STABLE").strip().upper()
    if ch not in VALID_CHANNELS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="channel must be STABLE, BETA, or NIGHTLY.",
        )

    clean_title_ar = title_ar.strip()
    clean_title_en = title_en.strip()
    if len(clean_title_ar) < 2 or len(clean_title_en) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both title_ar and title_en are required (min 2 chars).",
        )

    validated_ext_url = validate_external_release_url(external_url)
    has_file = file is not None and bool(file.filename)
    if not has_file and not validated_ext_url:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either a valid binary file upload (.apk / .exe / .msi / .zip) or an external https:// URL.",
        )

    stored_file_name: str | None = None
    stored_path_str: str | None = None
    computed_size: int | None = None
    computed_sha256: str | None = None

    if has_file and file is not None:
        raw_bytes = await file.read()
        fallback_ext = (
            ".apk" if tp == "ANDROID_APK" else ".exe" if tp == "WINDOWS_EXE" else ".zip"
        )
        orig_name = _sanitize_release_filename(file.filename or "", fallback_ext)
        computed_sha256, computed_size = validate_release_binary(
            target_platform=tp,
            file_name=orig_name,
            raw_bytes=raw_bytes,
        )

        releases_dir = _get_releases_dir()
        releases_dir.mkdir(parents=True, exist_ok=True)
        unique_name = f"{tp.lower()}-{ver}-{computed_sha256[:12]}-{orig_name}"
        target_path = (releases_dir / unique_name).resolve()
        if not target_path.is_relative_to(releases_dir):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Release file path escaped confined directory.",
            )
        target_path.write_bytes(raw_bytes)
        stored_file_name = orig_name
        stored_path_str = str(target_path)
    else:
        if sha256_checksum and sha256_checksum.strip():
            cand = sha256_checksum.strip().lower()
            if not SHA256_RE.match(cand):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="sha256_checksum must be exactly 64 hexadecimal characters.",
                )
            computed_sha256 = cand
        if validated_ext_url:
            path_leaf = Path(urlparse(validated_ext_url).path).name
            if path_leaf:
                stored_file_name = path_leaf[:180]

    async with ControlSessionLocal() as ctrl_db:
        if is_latest:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE platform_client_releases
                    SET is_latest = FALSE, updated_at = NOW()
                    WHERE target_platform = :tp AND is_latest = TRUE
                    """
                ),
                {"tp": tp},
            )

        inserted = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO platform_client_releases (
                        target_platform, version, channel,
                        title_ar, title_en, notes_ar, notes_en,
                        file_name, storage_path, external_url,
                        file_size_bytes, sha256_checksum, min_os_requirements,
                        is_published, is_latest, requires_active_subscription
                    )
                    VALUES (
                        :tp, :ver, :ch,
                        :title_ar, :title_en, :notes_ar, :notes_en,
                        :file_name, :storage_path, :external_url,
                        :file_size_bytes, :sha256_checksum, :min_os,
                        :is_published, :is_latest, :requires_active_subscription
                    )
                    RETURNING id, target_platform, version, channel,
                              title_ar, title_en, notes_ar, notes_en,
                              file_name, storage_path, external_url,
                              file_size_bytes, sha256_checksum, min_os_requirements,
                              is_published, is_latest, requires_active_subscription,
                              download_count, created_at, updated_at
                    """
                ),
                {
                    "tp": tp,
                    "ver": ver,
                    "ch": ch,
                    "title_ar": clean_title_ar,
                    "title_en": clean_title_en,
                    "notes_ar": notes_ar.strip() if notes_ar else None,
                    "notes_en": notes_en.strip() if notes_en else None,
                    "file_name": stored_file_name,
                    "storage_path": stored_path_str,
                    "external_url": validated_ext_url,
                    "file_size_bytes": computed_size,
                    "sha256_checksum": computed_sha256,
                    "min_os": min_os_requirements.strip() if min_os_requirements else None,
                    "is_published": bool(is_published),
                    "is_latest": bool(is_latest),
                    "requires_active_subscription": bool(requires_active_subscription),
                },
            )
        ).mappings().first()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (:actor, 'CLIENT_RELEASE_PUBLISHED', 'platform_client_releases', :rid, CAST(:vals AS jsonb))
                """
            ),
            {
                "actor": actor,
                "rid": str(inserted["id"]),
                "vals": json.dumps(
                    {
                        "target_platform": tp,
                        "version": ver,
                        "channel": ch,
                        "file_name": stored_file_name,
                        "sha256_checksum": computed_sha256,
                        "file_size_bytes": computed_size,
                        "is_published": bool(is_published),
                        "is_latest": bool(is_latest),
                    }
                ),
            },
        )
        await ctrl_db.commit()

    return {"release": _serialize_release_row(dict(inserted))}


@super_admin_client_releases_router.patch("/{release_id}")
async def update_super_admin_client_release(
    release_id: UUID,
    payload: ClientReleasePatchRequest,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Updates release publication status, latest pointer, or metadata."""
    async with ControlSessionLocal() as ctrl_db:
        existing = (
            await ctrl_db.execute(
                text(
                    "SELECT id, target_platform FROM platform_client_releases WHERE id = :rid LIMIT 1"
                ),
                {"rid": str(release_id)},
            )
        ).mappings().first()
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client release not found.")

        updates: list[str] = []
        params: dict[str, Any] = {"rid": str(release_id)}

        if payload.version is not None:
            ver = payload.version.strip()
            if not SAFE_VERSION_RE.match(ver):
                raise HTTPException(status_code=422, detail="Invalid version format.")
            updates.append("version = :ver")
            params["ver"] = ver
        if payload.channel is not None:
            ch = payload.channel.strip().upper()
            if ch not in VALID_CHANNELS:
                raise HTTPException(status_code=422, detail="Invalid channel.")
            updates.append("channel = :ch")
            params["ch"] = ch
        if payload.title_ar is not None:
            updates.append("title_ar = :title_ar")
            params["title_ar"] = payload.title_ar.strip()
        if payload.title_en is not None:
            updates.append("title_en = :title_en")
            params["title_en"] = payload.title_en.strip()
        if payload.notes_ar is not None:
            updates.append("notes_ar = :notes_ar")
            params["notes_ar"] = payload.notes_ar.strip()
        if payload.notes_en is not None:
            updates.append("notes_en = :notes_en")
            params["notes_en"] = payload.notes_en.strip()
        if payload.external_url is not None:
            updates.append("external_url = :ext_url")
            params["ext_url"] = validate_external_release_url(payload.external_url)
        if payload.sha256_checksum is not None:
            cand = payload.sha256_checksum.strip().lower()
            if cand and not SHA256_RE.match(cand):
                raise HTTPException(status_code=422, detail="sha256_checksum must be 64 hex chars.")
            updates.append("sha256_checksum = :sha")
            params["sha"] = cand or None
        if payload.min_os_requirements is not None:
            updates.append("min_os_requirements = :min_os")
            params["min_os"] = payload.min_os_requirements.strip() or None
        if payload.is_published is not None:
            updates.append("is_published = :is_published")
            params["is_published"] = bool(payload.is_published)
        if payload.requires_active_subscription is not None:
            updates.append("requires_active_subscription = :requires_active_subscription")
            params["requires_active_subscription"] = bool(payload.requires_active_subscription)
        if payload.is_latest is not None:
            if payload.is_latest:
                await ctrl_db.execute(
                    text(
                        """
                        UPDATE platform_client_releases
                        SET is_latest = FALSE, updated_at = NOW()
                        WHERE target_platform = :tp AND id <> :rid
                        """
                    ),
                    {"tp": existing["target_platform"], "rid": str(release_id)},
                )
            updates.append("is_latest = :is_latest")
            params["is_latest"] = bool(payload.is_latest)

        if not updates:
            row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id, target_platform, version, channel,
                               title_ar, title_en, notes_ar, notes_en,
                               file_name, storage_path, external_url,
                               file_size_bytes, sha256_checksum, min_os_requirements,
                               is_published, is_latest,
                               COALESCE(requires_active_subscription, TRUE) AS requires_active_subscription,
                               download_count, created_at, updated_at
                        FROM platform_client_releases
                        WHERE id = :rid
                        """
                    ),
                    {"rid": str(release_id)},
                )
            ).mappings().first()
            return {"release": _serialize_release_row(dict(row))}

        updates.append("updated_at = NOW()")
        updated = (
            await ctrl_db.execute(
                text(
                    f"""
                    UPDATE platform_client_releases
                    SET {", ".join(updates)}
                    WHERE id = :rid
                    RETURNING id, target_platform, version, channel,
                              title_ar, title_en, notes_ar, notes_en,
                              file_name, storage_path, external_url,
                              file_size_bytes, sha256_checksum, min_os_requirements,
                              is_published, is_latest, requires_active_subscription,
                              download_count, created_at, updated_at
                    """
                ),
                params,
            )
        ).mappings().first()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (:actor, 'CLIENT_RELEASE_UPDATED', 'platform_client_releases', :rid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": actor, "rid": str(release_id), "vals": json.dumps(params, default=str)},
        )
        await ctrl_db.commit()

    return {"release": _serialize_release_row(dict(updated))}


@super_admin_client_releases_router.delete("/{release_id}")
async def delete_super_admin_client_release(
    release_id: UUID,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Deletes a client release record and cleans up its confined local binary if present."""
    async with ControlSessionLocal() as ctrl_db:
        existing = (
            await ctrl_db.execute(
                text(
                    """
                    DELETE FROM platform_client_releases
                    WHERE id = :rid
                    RETURNING id, target_platform, version, storage_path
                    """
                ),
                {"rid": str(release_id)},
            )
        ).mappings().first()
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client release not found.")

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (:actor, 'CLIENT_RELEASE_DELETED', 'platform_client_releases', :rid, CAST(:vals AS jsonb))
                """
            ),
            {
                "actor": actor,
                "rid": str(release_id),
                "vals": json.dumps(
                    {"target_platform": existing["target_platform"], "version": existing["version"]}
                ),
            },
        )
        await ctrl_db.commit()

    storage_path_raw = existing.get("storage_path")
    if storage_path_raw:
        try:
            releases_dir = _get_releases_dir()
            candidate = Path(storage_path_raw).resolve()
            if candidate.is_relative_to(releases_dir) and candidate.is_file():
                candidate.unlink(missing_ok=True)
        except OSError:
            pass

    return {"status": "deleted", "id": str(release_id)}


# ------------------------------------------------------------------
# Public Client Releases & Deterministic Campus Edge Kit Endpoints
# ------------------------------------------------------------------
@public_client_releases_router.get("")
async def list_public_client_releases() -> dict[str, Any]:
    """Public endpoint listing published native client apps (ANDROID_APK, WINDOWS_EXE).

    Campus Edge Server Kit downloads and internal server filenames are strictly excluded
    from public unauthenticated endpoints (Enterprise Institution Admin provisioning only).
    """
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id, target_platform, version, channel,
                           title_ar, title_en, notes_ar, notes_en,
                           file_name, storage_path, external_url,
                           file_size_bytes, sha256_checksum, min_os_requirements,
                           is_published, is_latest,
                           COALESCE(requires_active_subscription, TRUE) AS requires_active_subscription,
                           download_count, created_at, updated_at
                    FROM platform_client_releases
                    WHERE is_published = TRUE
                      AND target_platform <> 'CAMPUS_EDGE_KIT'
                    ORDER BY is_latest DESC, created_at DESC
                    """
                )
            )
        ).mappings().all()

    serialized = [_serialize_release_row(dict(r)) for r in rows]
    latest_by_platform: dict[str, dict[str, Any] | None] = {
        "ANDROID_APK": None,
        "WINDOWS_EXE": None,
        "CAMPUS_EDGE_KIT": None,
    }
    for item in serialized:
        tp = item["target_platform"]
        if tp in ("ANDROID_APK", "WINDOWS_EXE") and latest_by_platform[tp] is None:
            latest_by_platform[tp] = item

    return {
        "base_domain": settings.BASE_DOMAIN,
        "latest": latest_by_platform,
        "releases": serialized,
        "campus_edge_kit": {
            "enterprise_only": True,
            "requires_active_subscription": True,
            "public_download_disabled": True,
            "lease_duration_days": 14,
            "provision_portal_path": "/dashboard",
        },
    }


@public_client_releases_router.get("/campus-edge-kit.zip")
async def download_campus_edge_kit_zip() -> Response:
    """Strictly rejects anonymous public downloads of the Campus Edge Server Kit (Phase P9.1)."""
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=(
            "Campus Edge Server Kit requires an authenticated Institution Admin session "
            "with an active Enterprise subscription."
        ),
    )


@public_client_releases_router.get("/{release_id}/download")
async def download_public_client_release(release_id: UUID) -> Response:
    """Atomically increments `download_count` and streams local binary or redirects to HTTPS URL."""
    async with ControlSessionLocal() as ctrl_db:
        existing = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id, target_platform
                    FROM platform_client_releases
                    WHERE id = :rid AND is_published = TRUE
                    LIMIT 1
                    """
                ),
                {"rid": str(release_id)},
            )
        ).mappings().first()
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Published client release not found.",
            )
        if existing["target_platform"] == "CAMPUS_EDGE_KIT":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Campus Edge Server Kit requires an authenticated Institution Admin session "
                    "with an active Enterprise subscription."
                ),
            )

        row = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE platform_client_releases
                    SET download_count = download_count + 1, updated_at = NOW()
                    WHERE id = :rid AND is_published = TRUE AND target_platform <> 'CAMPUS_EDGE_KIT'
                    RETURNING id, target_platform, file_name, storage_path, external_url, sha256_checksum
                    """
                ),
                {"rid": str(release_id)},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Published client release not found.",
            )
        await ctrl_db.commit()

    storage_path_raw = row.get("storage_path")
    if storage_path_raw:
        releases_dir = _get_releases_dir()
        candidate = Path(storage_path_raw).resolve()
        if not candidate.is_relative_to(releases_dir) or not candidate.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Release binary file is missing on storage.",
            )
        tp = row["target_platform"]
        media_type = (
            "application/vnd.android.package-archive"
            if tp == "ANDROID_APK"
            else "application/zip"
            if tp == "CAMPUS_EDGE_KIT"
            else "application/octet-stream"
        )
        safe_download_name = _sanitize_release_filename(
            row.get("file_name") or candidate.name,
            ".apk" if tp == "ANDROID_APK" else ".zip" if tp == "CAMPUS_EDGE_KIT" else ".exe",
        )
        headers = {
            "Content-Disposition": f'attachment; filename="{safe_download_name}"',
            "X-Content-Type-Options": "nosniff",
        }
        if row.get("sha256_checksum"):
            headers["X-Checksum-SHA256"] = str(row["sha256_checksum"])
        return FileResponse(path=str(candidate), media_type=media_type, headers=headers)

    ext_url = validate_external_release_url(row.get("external_url"))
    if ext_url:
        return RedirectResponse(url=ext_url, status_code=status.HTTP_302_FOUND)

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Release has neither an uploaded binary nor a valid external URL.",
    )
