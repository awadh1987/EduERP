"""
Multi-Type Upload / Download & Tenant-Confined Media Pipeline
=============================================================
Provides:
1. Strict safe extension & category allowlist (`IMAGE`, `PDF`, `DOCUMENT`, `AUDIO`, `VIDEO`, `ARCHIVE`)
   blocking all active/script formats (`.php`, `.js`, `.html`, `.svg`, `.sh`, `.py`, `.exe`, etc.).
2. Strict tenant `/media/<tenant_slug>/` directory confinement rejecting path traversal, null bytes,
   and symlink escapes.
3. Chunked / resumable uploads (`media_upload_sessions`) for large videos and ZIP archives with
   streaming assembly and SHA-256 deduplication against `media_assets`.
4. Thumbnail / preview metadata extraction and HMAC-SHA256 time-limited signed downloads served
   with `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import posixpath
import re
import shutil
import struct
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
try:
    from fastapi.responses import FileResponse
except ImportError:  # pragma: no cover - lightweight unit test stub fallback
    from fastapi.responses import Response as FileResponse  # type: ignore[assignment]
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    _RUNTIME_JWT_SECRET,
    assert_campus_access,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.communications.webhooks_and_chat_service import (
    BLOCKED_ACTIVE_EXTENSIONS,
    SAFE_ATTACHMENT_EXTENSIONS,
)

media_pipeline_router = APIRouter(prefix="/api/v1/media", tags=["Media Pipeline"])

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media")).resolve()

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")
_FOLDER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")
_SHA256_RE = re.compile(r"^[a-fA-F0-9]{64}$")

MIN_CHUNK_BYTES = 64 * 1024  # 64 KB
MAX_CHUNK_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_CHUNKS_PER_UPLOAD = 256
UPLOAD_SESSION_TTL_HOURS = 12

CATEGORY_SIZE_LIMITS: dict[str, int] = {
    "IMAGE": 20 * 1024 * 1024,  # 20 MB
    "PDF": 50 * 1024 * 1024,  # 50 MB
    "DOCUMENT": 50 * 1024 * 1024,  # 50 MB
    "AUDIO": 80 * 1024 * 1024,  # 80 MB
    "VIDEO": 250 * 1024 * 1024,  # 250 MB
    "ARCHIVE": 250 * 1024 * 1024,  # 250 MB
}

SAFE_MIME_BY_EXTENSION: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".zip": "application/zip",
}


def _get_media_signing_secret() -> str:
    return os.getenv("MEDIA_SIGNING_SECRET", "").strip() or _RUNTIME_JWT_SECRET


# ------------------------------------------------------------------
# 1. Pure Validation, Confinement, Preview & Signed URL Helpers
# ------------------------------------------------------------------
def sanitize_media_folder(folder: str) -> str:
    cleaned = (folder or "general").strip().lower()
    if not _FOLDER_RE.match(cleaned):
        raise ValueError("Invalid media folder name; use lowercase alphanumeric, hyphen, or underscore.")
    return cleaned


def validate_safe_media_filename(filename: str) -> tuple[str, str, str]:
    """
    Validates filename against the strict safe allowlist and blocks active/script extensions.
    Returns `(basename, ext, category)`.
    """
    base = os.path.basename((filename or "").strip())
    if not base or "\x00" in base or "/" in base or "\\" in base:
        raise ValueError("Invalid filename.")
    lower = base.lower()
    # Check double extensions like `shell.php.jpg`? Only block if final extension OR embedded script ext
    parts = lower.split(".")
    if len(parts) < 2:
        raise ValueError("File must have a supported extension.")
    ext = f".{parts[-1]}"
    if ext in BLOCKED_ACTIVE_EXTENSIONS:
        raise ValueError(f"Blocked executable or script file extension: {ext}")
    # Also reject double-extension tricks like `exploit.php.txt`
    for mid in parts[1:-1]:
        if f".{mid}" in BLOCKED_ACTIVE_EXTENSIONS:
            raise ValueError(f"Blocked double-extension script filename: {base}")
    if ext not in SAFE_ATTACHMENT_EXTENSIONS:
        raise ValueError(f"Unsupported media file extension: {ext}")
    return base, ext, SAFE_ATTACHMENT_EXTENSIONS[ext]


def resolve_confined_media_path(
    media_root: Path,
    tenant_slug: str,
    relative_subpath: str,
) -> Path:
    """
    Resolves a path strictly inside `<media_root>/<tenant_slug>/` and prevents
    directory traversal (`..`), cross-tenant prefix escapes, or symlink escapes.
    """
    slug = (tenant_slug or "").strip().lower()
    if not _SLUG_RE.match(slug):
        raise ValueError("Invalid tenant slug for media storage.")
    if not relative_subpath or "\x00" in relative_subpath or "\\" in relative_subpath:
        raise ValueError("Invalid relative media path.")
    if relative_subpath.startswith("/") or ".." in relative_subpath.split("/"):
        raise ValueError("Path traversal rejected.")

    root_resolved = media_root.resolve()
    tenant_dir = (root_resolved / slug).resolve()
    if not tenant_dir.is_relative_to(root_resolved):
        raise ValueError("Tenant media directory escapes media root.")

    candidate = (tenant_dir / relative_subpath).resolve()
    if not candidate.is_relative_to(tenant_dir):
        raise ValueError("Media path escapes tenant /media/ boundary.")
    return candidate


def public_url_to_tenant_subpath(tenant_slug: str, public_url: str) -> str:
    """Converts `/media/<tenant_slug>/<folder>/<file>` to `<folder>/<file>` with strict tenant check."""
    slug = (tenant_slug or "").strip().lower()
    expected_prefix = f"/media/{slug}/"
    if not public_url or ".." in public_url or "\\" in public_url or "\x00" in public_url:
        raise ValueError("Invalid media public_url.")
    normalized = posixpath.normpath(public_url)
    if not normalized.startswith(expected_prefix):
        raise ValueError(f"Media URL does not belong to tenant {slug}.")
    subpath = normalized[len(expected_prefix) :]
    if not subpath or subpath.startswith("/"):
        raise ValueError("Empty media subpath.")
    return subpath


def validate_chunked_upload_init(
    *,
    filename: str,
    total_size_bytes: int,
    chunk_size_bytes: int,
    folder: str = "general",
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Validates chunked/resumable upload parameters and computes chunk plan."""
    base, ext, category = validate_safe_media_filename(filename)
    safe_folder = sanitize_media_folder(folder)

    if total_size_bytes <= 0:
        raise ValueError("total_size_bytes must be positive.")
    max_allowed = CATEGORY_SIZE_LIMITS[category]
    if total_size_bytes > max_allowed:
        raise ValueError(
            f"File exceeds {max_allowed // (1024 * 1024)} MB limit for category {category}."
        )

    effective_chunk_size = max(MIN_CHUNK_BYTES, min(MAX_CHUNK_BYTES, int(chunk_size_bytes)))
    if total_size_bytes < MIN_CHUNK_BYTES:
        effective_chunk_size = total_size_bytes
    total_chunks = max(1, math.ceil(total_size_bytes / effective_chunk_size))
    if total_chunks > MAX_CHUNKS_PER_UPLOAD:
        raise ValueError(f"Upload requires too many chunks ({total_chunks} > {MAX_CHUNKS_PER_UPLOAD}). Increase chunk_size_bytes.")

    clean_sha = None
    if expected_sha256:
        if not _SHA256_RE.match(expected_sha256.strip()):
            raise ValueError("expected_sha256 must be a valid 64-character hex digest.")
        clean_sha = expected_sha256.strip().lower()

    return {
        "filename": base,
        "ext": ext,
        "category": category,
        "mime_type": SAFE_MIME_BY_EXTENSION[ext],
        "folder": safe_folder,
        "total_size_bytes": total_size_bytes,
        "chunk_size_bytes": effective_chunk_size,
        "total_chunks": total_chunks,
        "expected_sha256": clean_sha,
    }


def extract_preview_metadata(
    *,
    filename: str,
    mime_type: str,
    size_bytes: int,
    category: str,
    header_bytes: bytes = b"",
) -> dict[str, Any]:
    """Extracts safe preview/thumbnail metadata (including PNG dimensions when present)."""
    meta: dict[str, Any] = {
        "category": category,
        "mime_type": mime_type,
        "size_bytes": size_bytes,
        "extension": os.path.splitext(filename.lower())[1],
        "preview_kind": (
            "image"
            if category == "IMAGE"
            else (
                "pdf_viewer"
                if category == "PDF"
                else (
                    "video_stream"
                    if category == "VIDEO"
                    else (
                        "audio_player"
                        if category == "AUDIO"
                        else ("archive_bundle" if category == "ARCHIVE" else "document_card")
                    )
                )
            )
        ),
        "inline_preview_safe": category in {"IMAGE", "PDF", "AUDIO", "VIDEO"},
        "download_attachment_enforced": True,
    }

    # Parse PNG IHDR width/height safely without executing external decoders
    if category == "IMAGE" and len(header_bytes) >= 24 and header_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        width, height = struct.unpack(">II", header_bytes[16:24])
        meta["width"] = int(width)
        meta["height"] = int(height)

    return meta


def assemble_chunks_and_hash(
    chunks_dir: Path,
    total_chunks: int,
    dest_path: Path,
) -> tuple[int, str, bytes]:
    """
    Streams ordered chunk files (`0.part` .. `<total_chunks-1>.part`) into `dest_path`,
    returning `(total_bytes, sha256_hex, header_64_bytes)`.
    """
    missing = [
        idx for idx in range(total_chunks) if not (chunks_dir / f"{idx}.part").is_file()
    ]
    if missing:
        raise ValueError(f"Missing chunk(s): {missing[:10]}")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    hasher = hashlib.sha256()
    total_bytes = 0
    header_bytes = b""

    with dest_path.open("wb") as out_f:
        for idx in range(total_chunks):
            part_path = chunks_dir / f"{idx}.part"
            with part_path.open("rb") as in_f:
                while True:
                    block = in_f.read(256 * 1024)
                    if not block:
                        break
                    if len(header_bytes) < 64:
                        header_bytes += block[: 64 - len(header_bytes)]
                    hasher.update(block)
                    out_f.write(block)
                    total_bytes += len(block)

    return total_bytes, hasher.hexdigest(), header_bytes


def generate_signed_download_token(
    *,
    tenant_slug: str,
    asset_id: str,
    public_url: str,
    expires_in_seconds: int = 300,
    secret: str | None = None,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Generates an HMAC-SHA256 time-limited signed download token scoped to tenant + asset."""
    ttl = max(30, min(3600, int(expires_in_seconds)))
    current = int(time.time()) if now_ts is None else int(now_ts)
    expires_at = current + ttl
    key = (secret or _get_media_signing_secret()).encode("utf-8")
    message = f"{tenant_slug.lower()}|{asset_id}|{public_url}|{expires_at}".encode("utf-8")
    sig = hmac.new(key, message, hashlib.sha256).hexdigest()
    return {
        "asset_id": asset_id,
        "expires": expires_at,
        "sig": sig,
        "signed_download_url": f"/api/v1/media/download/{asset_id}?expires={expires_at}&sig={sig}",
    }


def verify_signed_download_token(
    *,
    tenant_slug: str,
    asset_id: str,
    public_url: str,
    expires: int,
    signature: str,
    secret: str | None = None,
    now_ts: int | None = None,
) -> bool:
    """Verifies HMAC-SHA256 signed media download token in constant time and enforces expiry."""
    if not signature or len(signature) != 64:
        return False
    current = int(time.time()) if now_ts is None else int(now_ts)
    if int(expires) < current:
        return False
    key = (secret or _get_media_signing_secret()).encode("utf-8")
    message = f"{tenant_slug.lower()}|{asset_id}|{public_url}|{int(expires)}".encode("utf-8")
    expected = hmac.new(key, message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


# ------------------------------------------------------------------
# 2. Request Schemas
# ------------------------------------------------------------------
class ChunkUploadInitPayload(BaseModel):
    campus_id: str | None = None
    folder: str = Field(default="general", max_length=60)
    filename: str = Field(..., min_length=3, max_length=255)
    total_size_bytes: int = Field(..., gt=0)
    chunk_size_bytes: int = Field(default=2 * 1024 * 1024, gt=0)
    expected_sha256: str | None = Field(default=None, max_length=64)


class ChunkUploadCompletePayload(BaseModel):
    expected_sha256: str | None = Field(default=None, max_length=64)


# ------------------------------------------------------------------
# 3. FastAPI Endpoints (Chunked Uploads + SHA-256 Dedup + Signed Downloads)
# ------------------------------------------------------------------
@media_pipeline_router.post(
    "/uploads/init",
    summary="Initialize a resumable chunked upload session with instant SHA-256 deduplication check",
)
async def init_chunked_upload(
    payload: ChunkUploadInitPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("cms.media.write")),
):
    if payload.campus_id:
        assert_campus_access(current_user, payload.campus_id)

    try:
        plan = validate_chunked_upload_init(
            filename=payload.filename,
            total_size_bytes=payload.total_size_bytes,
            chunk_size_bytes=payload.chunk_size_bytes,
            folder=payload.folder,
            expected_sha256=payload.expected_sha256,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Instant SHA-256 deduplication shortcut (zero duplicate bytes transferred)
    if plan["expected_sha256"]:
        existing = (
            await db.execute(
                text(
                    """
                    UPDATE media_assets
                    SET dedup_hit_count = COALESCE(dedup_hit_count, 0) + 1
                    WHERE checksum_sha256 = :sha
                    RETURNING id::text AS id, folder, original_filename, public_url,
                              mime_type, size_bytes, checksum_sha256, media_category,
                              thumbnail_url, preview_meta_json, dedup_hit_count
                    """
                ),
                {"sha": plan["expected_sha256"]},
            )
        ).mappings().first()
        if existing:
            await db.commit()
            return {
                "deduplicated": True,
                "session": None,
                "asset": dict(existing),
            }

    expires_at = datetime.now(timezone.utc) + timedelta(hours=UPLOAD_SESSION_TTL_HOURS)
    session_row = (
        await db.execute(
            text(
                """
                INSERT INTO media_upload_sessions (
                    campus_id, folder, original_filename, mime_type, media_category,
                    total_size_bytes, chunk_size_bytes, total_chunks, expected_sha256,
                    status, uploaded_by, expires_at
                )
                VALUES (
                    CAST(:cid AS uuid), :folder, :fname, :mime, :cat,
                    :tsize, :csize, :tchunks, :sha,
                    'INITIATED', CAST(:uid AS uuid), :exp
                )
                RETURNING id::text AS id, folder, original_filename, mime_type,
                          media_category, total_size_bytes, chunk_size_bytes,
                          total_chunks, received_chunks_json, status, expires_at
                """
            ),
            {
                "cid": payload.campus_id,
                "folder": plan["folder"],
                "fname": plan["filename"],
                "mime": plan["mime_type"],
                "cat": plan["category"],
                "tsize": plan["total_size_bytes"],
                "csize": plan["chunk_size_bytes"],
                "tchunks": plan["total_chunks"],
                "sha": plan["expected_sha256"],
                "uid": current_user.user_id,
                "exp": expires_at,
            },
        )
    ).mappings().first()
    await db.commit()
    return {
        "deduplicated": False,
        "tenant_slug": tenant.slug,
        "session": dict(session_row),
    }


@media_pipeline_router.put(
    "/uploads/{session_id}/chunks/{chunk_index}",
    summary="Upload a single binary chunk idempotently into tenant-confined staging storage",
)
async def upload_media_chunk(
    session_id: str,
    chunk_index: int,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("cms.media.write")),
):
    sess = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, total_chunks,
                       chunk_size_bytes, received_chunks_json, status, expires_at
                FROM media_upload_sessions
                WHERE id = CAST(:sid AS uuid)
                """
            ),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=404, detail="Upload session not found.")
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])
    if sess["status"] in {"COMPLETED", "ABORTED", "EXPIRED"}:
        raise HTTPException(status_code=400, detail=f"Upload session is already {sess['status']}.")
    if sess["expires_at"] <= datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="Upload session has expired.")
    if chunk_index < 0 or chunk_index >= int(sess["total_chunks"]):
        raise HTTPException(status_code=400, detail="chunk_index out of range.")

    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="Empty chunk payload.")
    if len(body) > int(sess["chunk_size_bytes"]) + 1024:
        raise HTTPException(status_code=413, detail="Chunk exceeds declared chunk_size_bytes.")

    try:
        chunk_file = resolve_confined_media_path(
            MEDIA_ROOT, tenant.slug, f".chunks/{session_id}/{chunk_index}.part"
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    chunk_file.parent.mkdir(parents=True, exist_ok=True)
    chunk_file.write_bytes(body)

    received = (
        list(sess["received_chunks_json"])
        if isinstance(sess["received_chunks_json"], list)
        else json.loads(sess["received_chunks_json"] or "[]")
    )
    if chunk_index not in received:
        received.append(chunk_index)
        received.sort()

    await db.execute(
        text(
            """
            UPDATE media_upload_sessions
            SET received_chunks_json = CAST(:rec AS jsonb),
                status = 'UPLOADING'
            WHERE id = CAST(:sid AS uuid)
            """
        ),
        {"sid": session_id, "rec": json.dumps(received)},
    )
    await db.commit()
    return {
        "session_id": session_id,
        "chunk_index": chunk_index,
        "received_chunks": len(received),
        "total_chunks": int(sess["total_chunks"]),
    }


@media_pipeline_router.post(
    "/uploads/{session_id}/complete",
    summary="Assemble chunks, compute SHA-256 deduplication, extract preview metadata, and finalize asset",
)
async def complete_chunked_upload(
    session_id: str,
    payload: ChunkUploadCompletePayload | None = None,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("cms.media.write")),
):
    sess = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, folder,
                       original_filename, mime_type, media_category,
                       total_chunks, expected_sha256, status
                FROM media_upload_sessions
                WHERE id = CAST(:sid AS uuid)
                """
            ),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=404, detail="Upload session not found.")
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])
    if sess["status"] == "COMPLETED":
        raise HTTPException(status_code=400, detail="Upload session already completed.")

    _, ext, category = validate_safe_media_filename(sess["original_filename"])
    chunks_dir = resolve_confined_media_path(MEDIA_ROOT, tenant.slug, f".chunks/{session_id}")
    stored_filename = f"{uuid.uuid4().hex}{ext}"
    relative_target = f"{sess['folder']}/{stored_filename}"
    dest_path = resolve_confined_media_path(MEDIA_ROOT, tenant.slug, relative_target)

    try:
        total_bytes, sha256_hex, header_bytes = assemble_chunks_and_hash(
            chunks_dir, int(sess["total_chunks"]), dest_path
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if chunks_dir.exists():
            shutil.rmtree(chunks_dir, ignore_errors=True)

    expected_hash = (payload.expected_sha256 if payload and payload.expected_sha256 else sess["expected_sha256"])
    if expected_hash and expected_hash.lower() != sha256_hex:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400,
            detail="SHA-256 integrity mismatch after chunk assembly.",
        )

    # Check tenant-wide SHA-256 deduplication
    existing = (
        await db.execute(
            text(
                """
                UPDATE media_assets
                SET dedup_hit_count = COALESCE(dedup_hit_count, 0) + 1
                WHERE checksum_sha256 = :sha
                RETURNING id::text AS id, folder, original_filename, public_url,
                          mime_type, size_bytes, checksum_sha256, media_category,
                          thumbnail_url, preview_meta_json, dedup_hit_count
                """
            ),
            {"sha": sha256_hex},
        )
    ).mappings().first()

    if existing:
        dest_path.unlink(missing_ok=True)
        await db.execute(
            text(
                """
                UPDATE media_upload_sessions
                SET status = 'COMPLETED', completed_asset_id = CAST(:aid AS uuid)
                WHERE id = CAST(:sid AS uuid)
                """
            ),
            {"sid": session_id, "aid": existing["id"]},
        )
        await db.commit()
        return {"deduplicated": True, "asset": dict(existing)}

    public_url = f"/media/{tenant.slug}/{relative_target}"
    preview_meta = extract_preview_metadata(
        filename=sess["original_filename"],
        mime_type=sess["mime_type"],
        size_bytes=total_bytes,
        category=category,
        header_bytes=header_bytes,
    )
    thumb_url = public_url if category == "IMAGE" else None

    asset = (
        await db.execute(
            text(
                """
                INSERT INTO media_assets (
                    campus_id, folder, original_filename, public_url, mime_type,
                    size_bytes, checksum_sha256, media_category, thumbnail_url,
                    preview_meta_json, uploaded_by
                )
                VALUES (
                    CAST(:cid AS uuid), :folder, :fname, :purl, :mime,
                    :size, :sha, :cat, :thumb,
                    CAST(:meta AS jsonb), CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, folder, original_filename, public_url,
                          mime_type, size_bytes, checksum_sha256, media_category,
                          thumbnail_url, preview_meta_json, dedup_hit_count, created_at
                """
            ),
            {
                "cid": sess["campus_id"],
                "folder": sess["folder"],
                "fname": sess["original_filename"],
                "purl": public_url,
                "mime": sess["mime_type"],
                "size": total_bytes,
                "sha": sha256_hex,
                "cat": category,
                "thumb": thumb_url,
                "meta": json.dumps(preview_meta),
                "uid": current_user.user_id,
            },
        )
    ).mappings().first()

    await db.execute(
        text(
            """
            UPDATE media_upload_sessions
            SET status = 'COMPLETED', completed_asset_id = CAST(:aid AS uuid)
            WHERE id = CAST(:sid AS uuid)
            """
        ),
        {"sid": session_id, "aid": asset["id"]},
    )
    await db.commit()
    return {"deduplicated": False, "asset": dict(asset)}


@media_pipeline_router.get(
    "/{asset_id}/signed-url",
    summary="Generate a time-limited HMAC-SHA256 signed download URL confined to the active tenant",
)
async def create_signed_media_url(
    asset_id: str,
    expires_in_seconds: int = Query(default=300, ge=30, le=3600),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    current_user: AuthenticatedUser = Depends(require_permission("comms.view")),
):
    asset = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       original_filename, public_url, mime_type, size_bytes,
                       media_category, preview_meta_json
                FROM media_assets
                WHERE id = CAST(:aid AS uuid)
                """
            ),
            {"aid": asset_id},
        )
    ).mappings().first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found.")
    if asset["campus_id"]:
        assert_campus_access(current_user, asset["campus_id"])

    try:
        public_url_to_tenant_subpath(tenant.slug, asset["public_url"])
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    token_info = generate_signed_download_token(
        tenant_slug=tenant.slug,
        asset_id=asset["id"],
        public_url=asset["public_url"],
        expires_in_seconds=expires_in_seconds,
    )
    return {
        **token_info,
        "filename": asset["original_filename"],
        "mime_type": asset["mime_type"],
        "size_bytes": asset["size_bytes"],
        "media_category": asset["media_category"],
    }


@media_pipeline_router.get(
    "/download/{asset_id}",
    summary="Download a tenant-confined media asset using a time-limited signed token (no script execution)",
)
async def download_signed_media_asset(
    asset_id: str,
    expires: int = Query(...),
    sig: str = Query(...),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
):
    asset = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, original_filename, public_url, mime_type
                FROM media_assets
                WHERE id = CAST(:aid AS uuid)
                """
            ),
            {"aid": asset_id},
        )
    ).mappings().first()
    if not asset:
        raise HTTPException(status_code=404, detail="Media asset not found.")

    if not verify_signed_download_token(
        tenant_slug=tenant.slug,
        asset_id=asset["id"],
        public_url=asset["public_url"],
        expires=expires,
        signature=sig,
    ):
        raise HTTPException(status_code=403, detail="Invalid or expired signed download link.")

    try:
        validate_safe_media_filename(asset["original_filename"])
        subpath = public_url_to_tenant_subpath(tenant.slug, asset["public_url"])
        file_path = resolve_confined_media_path(MEDIA_ROOT, tenant.slug, subpath)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Media file not found on storage.")

    safe_name = os.path.basename(asset["original_filename"]).replace('"', "_")
    return FileResponse(
        path=str(file_path),
        media_type=asset["mime_type"] or "application/octet-stream",
        filename=safe_name,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )
