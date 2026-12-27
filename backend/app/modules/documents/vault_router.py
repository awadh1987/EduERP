"""Phase C: Enterprise Document Management System (DMS / Vault),
Multi-File Upload, Bulk ZIP Auto-Match, Parent/Student Portal Docs & Super Admin Global Template Library.

Mounted Routers:
  1. `/api/v1/documents/vault` (`vault_router`):
     - POST   /upload-multi               Up to 20 files with magic-byte validation, SHA-256, quota & versioning
     - POST   /upload-zip-match           ZIP archive auto-matched to students/staff with zip-slip/zip-bomb guard
     - GET    ""                          Scoped document listing with expiry alerts & storage quota usage
     - GET    /checklists                 List requirement checklists
     - POST   /checklists                 Create requirement checklist item
     - PATCH  /checklists/{checklist_id}  Update checklist item
     - DELETE /checklists/{checklist_id}  Delete checklist item
     - GET    /completion-matrix          Required-document completion % matrix per Student or Staff
     - GET    /{doc_id}/file              Authenticated inline stream / attachment download (RBAC/ABAC/Portal)
     - POST   /{doc_id}/decision          Approve / Reject with reason + queue notification to uploader
     - POST   /download-zip               Bundle selected doc_ids[] into a single `.zip` archive
     - POST   /bulk-delete                Bulk delete selected doc_ids[] with safe disk cleanup
     - GET    /template-packs             Browse active Platform Global Template Packs
     - POST   /template-packs/{pack_id}/apply  One-click clone/apply a Platform Template Pack into tenant DB
  2. `/api/v1/portal/documents` (`portal_documents_router`):
     - GET    ""                          Authenticated parent/student vault docs, checklist status & PDF links
     - POST   /upload                     Parent/student multi-file upload strictly scoped to owned students
     - GET    /{doc_id}/file              Ownership-verified document inline stream / download
     - GET    /pdf/{student_id}/{doc_kind} Ownership-verified Tenant-Branded PDF (ID Card, Timetable, Report Card, Tuition Statement, Receipts)
  3. `/api/v1/super-admin/template-packs` (`super_admin_template_packs_router`):
     - GET    ""                          List Platform Global Template Packs
     - POST   ""                          Create Platform Global Template Pack
     - PATCH  /{pack_id}                  Update Platform Global Template Pack
     - DELETE /{pack_id}                  Delete Platform Global Template Pack
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import os
import posixpath
import re
import stat
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import normalize_institution_type, normalize_sector_type
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    resolve_campus_scope,
)
from app.core.tenancy import ControlSessionLocal, TenantContext, get_tenant_db, resolve_tenant
from app.modules.academics.router import _compute_student_term_report_data
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.documents.pdf_engine import render_branded_pdf
from app.modules.finance.tuition_router import _build_student_statement

# ------------------------------------------------------------------
# Configuration & Strict Security Constants
# ------------------------------------------------------------------
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

DEFAULT_STORAGE_QUOTA_MB = 5120
MAX_MULTI_UPLOAD_FILES = 20
MAX_PORTAL_UPLOAD_FILES = 10
MAX_SINGLE_FILE_BYTES = 25 * 1024 * 1024  # 25 MB per file
MAX_ZIP_ARCHIVE_BYTES = 100 * 1024 * 1024  # 100 MB archive
MAX_ZIP_UNCOMPRESSED_TOTAL_BYTES = 200 * 1024 * 1024  # 200 MB zip-bomb ceiling
MAX_ZIP_ENTRIES = 500
MAX_ZIP_COMPRESSION_RATIO = 100.0
MAX_OOXML_UNCOMPRESSED_BYTES = 50 * 1024 * 1024

_TENANT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")
_PACK_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,60}$")

VALID_OWNER_TYPES: frozenset[str] = frozenset(
    {"STUDENT", "STAFF", "GUARDIAN", "SECTION", "CAMPUS", "FINANCE_VOUCHER", "ADMISSION", "GENERAL"}
)
VALID_CATEGORIES: frozenset[str] = frozenset(
    {
        "ID_PASSPORT",
        "BIRTH_CERT",
        "TRANSCRIPT",
        "MEDICAL",
        "CONTRACT",
        "BANK_SLIP",
        "CERTIFICATE",
        "CURRICULUM",
        "POLICY",
        "OTHER",
    }
)
VALID_VISIBILITIES: frozenset[str] = frozenset(
    {"ADMIN_ONLY", "STAFF", "STUDENT_PARENT", "PUBLIC_VERIFIED"}
)
VALID_CHECKLIST_ROLES: frozenset[str] = frozenset({"STUDENT", "ADMISSION", "STAFF"})
VALID_PACK_TYPES: frozenset[str] = frozenset({"COA", "FEE_STRUCTURES", "CHECKLISTS", "CERT_LAYOUTS"})

ALLOWED_VAULT_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

BLOCKED_ACTIVE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".php", ".phtml", ".php3", ".php4", ".php5", ".phar",
        ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx",
        ".html", ".htm", ".xhtml", ".shtml", ".svg", ".xml",
        ".sh", ".bash", ".zsh", ".ksh", ".csh",
        ".py", ".rb", ".pl", ".cgi", ".lua",
        ".exe", ".dll", ".bat", ".cmd", ".com", ".msi", ".ps1", ".vbs", ".scr",
        ".jar", ".war", ".class", ".jsp", ".asp", ".aspx", ".htaccess",
    }
)

DISALLOWED_CLAIMED_MIMES: frozenset[str] = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "application/javascript",
        "text/javascript",
        "application/x-javascript",
        "application/x-httpd-php",
        "text/x-php",
        "image/svg+xml",
        "application/x-msdownload",
        "application/x-sh",
        "text/x-shellscript",
    }
)

CATEGORY_SUFFIX_MAP: list[tuple[str, str]] = [
    ("birth_certificate", "BIRTH_CERT"),
    ("birth_cert", "BIRTH_CERT"),
    ("birth", "BIRTH_CERT"),
    ("id_passport", "ID_PASSPORT"),
    ("national_id", "ID_PASSPORT"),
    ("passport", "ID_PASSPORT"),
    ("id", "ID_PASSPORT"),
    ("transcript", "TRANSCRIPT"),
    ("report_card", "TRANSCRIPT"),
    ("grades", "TRANSCRIPT"),
    ("medical", "MEDICAL"),
    ("health", "MEDICAL"),
    ("vaccine", "MEDICAL"),
    ("contract", "CONTRACT"),
    ("agreement", "CONTRACT"),
    ("bank_slip", "BANK_SLIP"),
    ("receipt", "BANK_SLIP"),
    ("voucher", "BANK_SLIP"),
    ("slip", "BANK_SLIP"),
    ("certificate", "CERTIFICATE"),
    ("degree", "CERTIFICATE"),
    ("diploma", "CERTIFICATE"),
    ("cert", "CERTIFICATE"),
    ("curriculum", "CURRICULUM"),
    ("syllabus", "CURRICULUM"),
    ("policy", "POLICY"),
    ("handbook", "POLICY"),
    ("photo", "OTHER"),
    ("avatar", "OTHER"),
    ("other", "OTHER"),
]

# ------------------------------------------------------------------
# Routers
# ------------------------------------------------------------------
vault_router = APIRouter(
    prefix="/api/v1/documents/vault",
    tags=["Document Management System (DMS / Vault)"],
)

portal_documents_router = APIRouter(
    prefix="/api/v1/portal/documents",
    tags=["Parent & Student Portal Documents"],
)

super_admin_template_packs_router = APIRouter(
    prefix="/api/v1/super-admin/template-packs",
    tags=["Super Admin Global Template Library"],
)


# ------------------------------------------------------------------
# Pure Validation, Magic-Byte & Path-Confinement Helpers
# ------------------------------------------------------------------
def _get_media_root() -> Path:
    return MEDIA_ROOT.resolve()


def validate_tenant_slug(slug: str) -> str:
    cleaned = (slug or "").strip().lower()
    if cleaned == "platform" or not _TENANT_SLUG_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid tenant slug for document vault: {slug!r}")
    return cleaned


def sanitize_display_filename(raw_name: str) -> str:
    """Strips directory components & control characters while keeping readable filename."""
    cleaned = (raw_name or "").replace("\\", "/").split("/")[-1]
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", "", cleaned).strip()
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("Invalid or empty filename.")
    return cleaned[:240]


def validate_vault_file_bytes(
    filename: str,
    raw_bytes: bytes,
    claimed_content_type: str | None = None,
    *,
    max_bytes: int = MAX_SINGLE_FILE_BYTES,
) -> tuple[str, str, str, str]:
    """
    Validates filename extension (blocking active & double-extension scripts), claimed MIME,
    file size, and true binary magic bytes.

    Returns `(safe_display_filename, safe_disk_filename, canonical_mime_type, sha256_hex)`.
    """
    display_name = sanitize_display_filename(filename)
    if ".." in display_name or "/" in display_name or "\\" in display_name or "\x00" in display_name:
        raise ValueError("Path traversal or forbidden characters detected in filename.")

    lower = display_name.lower()
    parts = lower.split(".")
    if len(parts) < 2:
        raise ValueError(f"File '{display_name}' must have a valid extension.")

    ext = f".{parts[-1]}"
    if ext in BLOCKED_ACTIVE_EXTENSIONS:
        raise ValueError(f"Blocked executable/script extension '{ext}'.")
    for mid in parts[1:-1]:
        if f".{mid}" in BLOCKED_ACTIVE_EXTENSIONS:
            raise ValueError(f"Blocked double-extension filename '{display_name}'.")

    canonical_mime = ALLOWED_VAULT_EXTENSIONS.get(ext)
    if not canonical_mime:
        raise ValueError(
            f"Unsupported vault file extension '{ext}'. Allowed: PDF, DOCX, XLSX, CSV, JPG, PNG, WEBP."
        )

    claimed = (claimed_content_type or "").split(";", 1)[0].strip().lower()
    if claimed and claimed in DISALLOWED_CLAIMED_MIMES:
        raise ValueError(f"Disallowed content type '{claimed}'.")

    if not raw_bytes:
        raise ValueError(f"File '{display_name}' is empty (0 bytes).")
    if len(raw_bytes) > max_bytes:
        raise ValueError(
            f"File '{display_name}' exceeds maximum size of {max_bytes // (1024 * 1024)} MB."
        )

    # Strict magic-byte verification
    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError(f"Spoofed PDF rejected: '{display_name}' lacks %PDF- magic header.")
    elif ext == ".png":
        if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"Spoofed PNG rejected: '{display_name}' lacks PNG magic header.")
    elif ext in {".jpg", ".jpeg"}:
        if not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise ValueError(f"Spoofed JPEG rejected: '{display_name}' lacks JPEG magic header.")
    elif ext == ".webp":
        if len(raw_bytes) < 12 or raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WEBP":
            raise ValueError(f"Spoofed WEBP rejected: '{display_name}' lacks RIFF/WEBP magic header.")
    elif ext in {".docx", ".xlsx"}:
        if not raw_bytes.startswith(b"PK\x03\x04"):
            raise ValueError(
                f"Spoofed {ext.upper()} rejected: '{display_name}' lacks ZIP/OOXML magic header."
            )
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                infos = zf.infolist()
                total_uncomp = sum(i.file_size for i in infos)
                if total_uncomp > MAX_OOXML_UNCOMPRESSED_BYTES:
                    raise ValueError(f"OOXML archive '{display_name}' exceeds uncompressed size limit.")
                names = {i.filename for i in infos}
                if "[Content_Types].xml" not in names:
                    raise ValueError(
                        f"Spoofed {ext.upper()} rejected: missing [Content_Types].xml."
                    )
                req_prefix = "word/" if ext == ".docx" else "xl/"
                if not any(n.startswith(req_prefix) for n in names):
                    raise ValueError(
                        f"Spoofed {ext.upper()} rejected: missing '{req_prefix}' package structure."
                    )
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Corrupt or spoofed {ext.upper()} file '{display_name}'.") from exc
    elif ext == ".csv":
        if b"\x00" in raw_bytes:
            raise ValueError(f"Spoofed CSV rejected: binary NUL bytes detected in '{display_name}'.")
        for magic in (b"MZ", b"\x7fELF", b"%PDF-", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff", b"RIFF"):
            if raw_bytes.startswith(magic):
                raise ValueError(f"Spoofed CSV rejected: binary magic header detected in '{display_name}'.")
        try:
            decoded = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(f"CSV file '{display_name}' must be valid UTF-8 text.") from exc
        probe = decoded.lstrip()[:64].lower()
        if probe.startswith(("<script", "<?php", "<!doctype html", "<html", "<svg")):
            raise ValueError(f"Active script/HTML markup rejected inside CSV '{display_name}'.")

    # Build safe disk filename
    raw_stem = Path(display_name).stem
    safe_stem = _SAFE_STEM_RE.sub("_", raw_stem).strip("_")[:80] or "document"
    canonical_ext = ".jpg" if ext == ".jpeg" else ext
    disk_name = f"{uuid.uuid4().hex[:12]}_{safe_stem}{canonical_ext}"
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    return display_name, disk_name, canonical_mime, sha256_hex


def resolve_confined_vault_dir(
    tenant_slug: str,
    owner_type: str,
    owner_id: str | None,
    *,
    media_root: Path | None = None,
) -> tuple[Path, str]:
    """
    Returns `(disk_dir, url_dir_prefix)` confined strictly under:
      `<MEDIA_ROOT>/{tenant_slug}/docs/{owner_type_lower}/{owner_folder}`
    """
    slug = validate_tenant_slug(tenant_slug)
    otype = (owner_type or "").strip().upper()
    if otype not in VALID_OWNER_TYPES:
        raise ValueError(f"Invalid owner_type '{owner_type}'.")
    owner_seg = "general"
    if owner_id:
        owner_seg = str(UUID(str(owner_id)))

    root = (media_root or _get_media_root()).resolve()
    tenant_docs_root = (root / slug / "docs").resolve()
    if not tenant_docs_root.is_relative_to(root):
        raise ValueError("Tenant docs directory escaped MEDIA_ROOT.")

    target_dir = (tenant_docs_root / otype.lower() / owner_seg).resolve()
    if not target_dir.is_relative_to(tenant_docs_root):
        raise ValueError("Vault owner directory escaped tenant docs boundary.")

    url_prefix = f"{MEDIA_BASE_URL.rstrip('/')}/{slug}/docs/{otype.lower()}/{owner_seg}"
    return target_dir, url_prefix


def resolve_confined_vault_file(
    tenant_slug: str,
    storage_path: str,
    *,
    media_root: Path | None = None,
) -> Path:
    """Safely maps a DB `storage_path` (`/media/{slug}/docs/...`) to an on-disk Path with zero traversal."""
    slug = validate_tenant_slug(tenant_slug)
    if not storage_path or "\x00" in storage_path or "\\" in storage_path:
        raise ValueError("Invalid storage_path.")

    expected_prefix = f"{MEDIA_BASE_URL.rstrip('/')}/{slug}/docs/"
    normalized = posixpath.normpath(storage_path.strip())
    if not normalized.startswith(expected_prefix):
        raise ValueError(f"Storage path does not belong to tenant '{slug}' docs namespace.")

    rel_sub = normalized[len(expected_prefix) :]
    if not rel_sub or rel_sub.startswith("/") or ".." in rel_sub.split("/"):
        raise ValueError("Path traversal detected in storage_path.")

    root = (media_root or _get_media_root()).resolve()
    tenant_docs_root = (root / slug / "docs").resolve()
    if not tenant_docs_root.is_relative_to(root):
        raise ValueError("Tenant docs root escaped MEDIA_ROOT.")

    candidate = (tenant_docs_root / rel_sub).resolve()
    if not candidate.is_relative_to(tenant_docs_root):
        raise ValueError("Resolved vault file path escaped tenant docs boundary.")
    return candidate


def _parse_iso_datetime(raw: str | None) -> datetime | None:
    if not raw or not raw.strip():
        return None
    val = raw.strip()
    try:
        if len(val) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
            return datetime.fromisoformat(f"{val}T23:59:59+00:00")
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid expires_at timestamp/date '{raw}'. Use YYYY-MM-DD or ISO-8601.",
        ) from exc


def _infer_category_from_suffix(suffix: str, fallback: str = "OTHER") -> str:
    clean = re.sub(r"[^a-z0-9_]+", "_", (suffix or "").strip().lower()).strip("_")
    if not clean:
        return fallback
    for token, cat in CATEGORY_SUFFIX_MAP:
        if clean == token or clean.endswith(f"_{token}") or token in clean:
            return cat
    return fallback


# ------------------------------------------------------------------
# Per-Tenant Storage Quota & RBAC / Ownership Helpers
# ------------------------------------------------------------------
async def get_tenant_storage_quota_bytes(tenant: TenantContext) -> int:
    """Reads per-tenant `storage_quota_mb` from Control Plane (with safe default fallback)."""
    quota_mb = DEFAULT_STORAGE_QUOTA_MB
    try:
        async with ControlSessionLocal() as ctrl_db:
            val = (
                await ctrl_db.execute(
                    text("SELECT storage_quota_mb FROM tenants WHERE slug = :slug LIMIT 1"),
                    {"slug": tenant.slug},
                )
            ).scalar_one_or_none()
            if val is not None and int(val) > 0:
                quota_mb = int(val)
    except Exception:
        pass
    return quota_mb * 1024 * 1024


async def get_tenant_vault_usage(
    db: AsyncSession,
    tenant: TenantContext,
) -> dict[str, Any]:
    used_bytes = int(
        (
            await db.execute(text("SELECT COALESCE(SUM(size_bytes), 0)::bigint FROM vault_documents"))
        ).scalar_one()
        or 0
    )
    quota_bytes = await get_tenant_storage_quota_bytes(tenant)
    used_mb = round(used_bytes / (1024 * 1024), 2)
    quota_mb = round(quota_bytes / (1024 * 1024), 2)
    used_pct = round((used_bytes / quota_bytes) * 100.0, 2) if quota_bytes > 0 else 0.0
    return {
        "used_bytes": used_bytes,
        "quota_bytes": quota_bytes,
        "used_mb": used_mb,
        "quota_mb": quota_mb,
        "used_pct": min(100.0, used_pct),
    }


async def assert_tenant_storage_quota(
    db: AsyncSession,
    tenant: TenantContext,
    incoming_bytes: int,
) -> dict[str, Any]:
    usage = await get_tenant_vault_usage(db, tenant)
    if usage["used_bytes"] + incoming_bytes > usage["quota_bytes"]:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"Tenant storage quota exceeded: used {usage['used_mb']} MB + "
                f"{round(incoming_bytes / (1024 * 1024), 2)} MB exceeds {usage['quota_mb']} MB limit."
            ),
        )
    return usage


def _is_family_only_user(user: AuthenticatedUser) -> bool:
    roles = {r.upper() for r in (user.roles or [])}
    return bool(roles) and roles.issubset({"PARENT", "STUDENT"})


def _assert_vault_staff_read(user: AuthenticatedUser) -> None:
    if _is_family_only_user(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Family/Student accounts must access documents through /api/v1/portal/documents.",
        )
    allowed_perms = (
        "documents.read",
        "documents.*",
        "sis.students.read",
        "sis.*",
        "hr.staff.read",
        "hr.*",
        "finance.invoices.read",
        "finance.*",
        "academics.*",
        "reports.*",
        "operations.*",
    )
    if any(has_permission(user.permissions, p) for p in allowed_perms):
        return
    if any(r.upper() in {"SUPER_ADMIN", "PRINCIPAL", "REGISTRAR", "HR_MANAGER", "FINANCE_MANAGER", "ACCOUNTANT", "TEACHER", "MINISTRY_AUDITOR"} for r in (user.roles or [])):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Missing permission to access the Document Vault.",
    )


def _assert_vault_staff_write(user: AuthenticatedUser) -> None:
    if _is_family_only_user(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Family/Student accounts must upload via /api/v1/portal/documents/upload.",
        )
    roles = {r.upper() for r in (user.roles or [])}
    if "MINISTRY_AUDITOR" in roles and "*" not in user.permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Read-only auditor role cannot modify Document Vault records.",
        )
    allowed_perms = (
        "documents.write",
        "documents.*",
        "sis.students.write",
        "sis.admissions.write",
        "sis.*",
        "hr.staff.write",
        "hr.*",
        "finance.*",
    )
    if any(has_permission(user.permissions, p) for p in allowed_perms):
        return
    if any(r in {"SUPER_ADMIN", "PRINCIPAL", "REGISTRAR", "HR_MANAGER", "FINANCE_MANAGER", "ACCOUNTANT"} for r in roles):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Missing permission to write to the Document Vault.",
    )


async def _resolve_portal_owned_scope(
    db: AsyncSession,
    current_user: AuthenticatedUser,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Resolves the exact students (and optional staff profile) owned by the authenticated portal user."""
    roles = {r.upper() for r in (current_user.roles or [])}
    students_by_id: dict[str, dict[str, Any]] = {}

    if "PARENT" in roles or not roles:
        parent_rows = (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT s.id::text AS id, s.admission_no, s.full_name_en, s.full_name_ar,
                           s.gender, s.date_of_birth::text AS date_of_birth, s.status, s.photo_url,
                           s.qr_badge_token,
                           se.campus_id::text AS campus_id,
                           se.academic_year_id::text AS academic_year_id,
                           se.program_grade_id::text AS grade_id,
                           se.section_id::text AS section_id,
                           c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                           pg.name_en AS grade_en, pg.name_ar AS grade_ar,
                           sec.name_en AS section_en, sec.name_ar AS section_ar
                    FROM students s
                    JOIN student_guardians sg ON sg.student_id = s.id
                    JOIN guardians g ON g.id = sg.guardian_id
                    LEFT JOIN LATERAL (
                        SELECT campus_id, academic_year_id, program_grade_id, section_id
                        FROM student_enrollments
                        WHERE student_id = s.id
                        ORDER BY enrolled_at DESC
                        LIMIT 1
                    ) se ON TRUE
                    LEFT JOIN campuses c ON c.id = se.campus_id
                    LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                    LEFT JOIN sections sec ON sec.id = se.section_id
                    WHERE g.user_id = CAST(:uid AS uuid)
                    ORDER BY s.admission_no
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().all()
        for r in parent_rows:
            students_by_id[r["id"]] = dict(r)

    if "STUDENT" in roles or not students_by_id:
        self_rows = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, s.admission_no, s.full_name_en, s.full_name_ar,
                           s.gender, s.date_of_birth::text AS date_of_birth, s.status, s.photo_url,
                           s.qr_badge_token,
                           se.campus_id::text AS campus_id,
                           se.academic_year_id::text AS academic_year_id,
                           se.program_grade_id::text AS grade_id,
                           se.section_id::text AS section_id,
                           c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                           pg.name_en AS grade_en, pg.name_ar AS grade_ar,
                           sec.name_en AS section_en, sec.name_ar AS section_ar
                    FROM students s
                    LEFT JOIN LATERAL (
                        SELECT campus_id, academic_year_id, program_grade_id, section_id
                        FROM student_enrollments
                        WHERE student_id = s.id
                        ORDER BY enrolled_at DESC
                        LIMIT 1
                    ) se ON TRUE
                    LEFT JOIN campuses c ON c.id = se.campus_id
                    LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                    LEFT JOIN sections sec ON sec.id = se.section_id
                    WHERE s.user_id = CAST(:uid AS uuid)
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().all()
        for r in self_rows:
            students_by_id[r["id"]] = dict(r)

    staff_row = (
        await db.execute(
            text(
                """
                SELECT sp.id::text AS id, sp.employee_code, sp.campus_id::text AS campus_id,
                       sp.designation_en, sp.designation_ar,
                       u.full_name_en, u.full_name_ar
                FROM staff_profiles sp
                JOIN users u ON u.id = sp.user_id
                WHERE sp.user_id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().first()

    return list(students_by_id.values()), (dict(staff_row) if staff_row else None)


async def _derive_owner_scope(
    db: AsyncSession,
    *,
    owner_type: str,
    owner_id: str | None,
    campus_id: str | None,
    academic_year_id: str | None,
    grade_id: str | None,
    section_id: str | None,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Auto-fills missing campus/year/grade/section from STUDENT, STAFF, SECTION, or CAMPUS owner."""
    eff_campus = campus_id
    eff_year = academic_year_id
    eff_grade = grade_id
    eff_section = section_id

    if not owner_id:
        return eff_campus, eff_year, eff_grade, eff_section

    if owner_type == "STUDENT":
        row = (
            await db.execute(
                text(
                    """
                    SELECT campus_id::text AS campus_id,
                           academic_year_id::text AS academic_year_id,
                           program_grade_id::text AS grade_id,
                           section_id::text AS section_id
                    FROM student_enrollments
                    WHERE student_id = CAST(:oid AS uuid)
                    ORDER BY enrolled_at DESC
                    LIMIT 1
                    """
                ),
                {"oid": owner_id},
            )
        ).mappings().first()
        if row:
            eff_campus = eff_campus or row["campus_id"]
            eff_year = eff_year or row["academic_year_id"]
            eff_grade = eff_grade or row["grade_id"]
            eff_section = eff_section or row["section_id"]
    elif owner_type == "STAFF":
        row = (
            await db.execute(
                text("SELECT campus_id::text AS campus_id FROM staff_profiles WHERE id = CAST(:oid AS uuid) LIMIT 1"),
                {"oid": owner_id},
            )
        ).mappings().first()
        if row:
            eff_campus = eff_campus or row["campus_id"]
    elif owner_type == "SECTION":
        row = (
            await db.execute(
                text(
                    """
                    SELECT sec.id::text AS section_id,
                           sec.program_grade_id::text AS grade_id,
                           sec.academic_year_id::text AS academic_year_id,
                           pg.campus_id::text AS campus_id
                    FROM sections sec
                    JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                    WHERE sec.id = CAST(:oid AS uuid)
                    LIMIT 1
                    """
                ),
                {"oid": owner_id},
            )
        ).mappings().first()
        if row:
            eff_section = eff_section or row["section_id"]
            eff_grade = eff_grade or row["grade_id"]
            eff_year = eff_year or row["academic_year_id"]
            eff_campus = eff_campus or row["campus_id"]
    elif owner_type == "CAMPUS":
        eff_campus = eff_campus or owner_id

    return eff_campus, eff_year, eff_grade, eff_section


async def _resolve_next_version_no(
    db: AsyncSession,
    *,
    parent_doc_id: str | None,
) -> tuple[int, dict[str, Any] | None]:
    """Resolves parent document row and computes the next monotonic version_no."""
    if not parent_doc_id:
        return 1, None
    parent = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, parent_doc_id::text AS parent_doc_id,
                       version_no, owner_type, owner_id::text AS owner_id,
                       campus_id::text AS campus_id, academic_year_id::text AS academic_year_id,
                       grade_id::text AS grade_id, section_id::text AS section_id,
                       category, title, visibility
                FROM vault_documents
                WHERE id = CAST(:pid AS uuid)
                LIMIT 1
                """
            ),
            {"pid": parent_doc_id},
        )
    ).mappings().first()
    if not parent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Parent document (parent_doc_id) not found.",
        )
    max_ver = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(MAX(version_no), 1)
                    FROM vault_documents
                    WHERE id = CAST(:pid AS uuid) OR parent_doc_id = CAST(:pid AS uuid)
                    """
                ),
                {"pid": parent_doc_id},
            )
        ).scalar_one()
        or 1
    )
    return max(int(parent["version_no"]), max_ver) + 1, dict(parent)


def _serialize_vault_row(row: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    exp = row.get("expires_at")
    expiry_status = "NONE"
    days_to_expiry: int | None = None
    if exp is not None:
        if isinstance(exp, str):
            exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
        else:
            exp_dt = exp
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        days_to_expiry = int((exp_dt - now).total_seconds() // 86400)
        if exp_dt < now:
            expiry_status = "EXPIRED"
        elif days_to_expiry <= 30:
            expiry_status = "EXPIRING_SOON"
        else:
            expiry_status = "VALID"
    return {
        "id": str(row["id"]),
        "campus_id": str(row["campus_id"]) if row.get("campus_id") else None,
        "campus_name_en": row.get("campus_name_en"),
        "campus_name_ar": row.get("campus_name_ar"),
        "academic_year_id": str(row["academic_year_id"]) if row.get("academic_year_id") else None,
        "grade_id": str(row["grade_id"]) if row.get("grade_id") else None,
        "grade_name_en": row.get("grade_name_en"),
        "grade_name_ar": row.get("grade_name_ar"),
        "section_id": str(row["section_id"]) if row.get("section_id") else None,
        "section_name_en": row.get("section_name_en"),
        "section_name_ar": row.get("section_name_ar"),
        "owner_type": row["owner_type"],
        "owner_id": str(row["owner_id"]) if row.get("owner_id") else None,
        "owner_label_en": row.get("owner_label_en"),
        "owner_label_ar": row.get("owner_label_ar"),
        "owner_code": row.get("owner_code"),
        "category": row["category"],
        "title": row["title"],
        "original_filename": row["original_filename"],
        "storage_path": row["storage_path"],
        "mime_type": row["mime_type"],
        "size_bytes": int(row["size_bytes"]),
        "sha256_hash": row["sha256_hash"],
        "version_no": int(row["version_no"]),
        "parent_doc_id": str(row["parent_doc_id"]) if row.get("parent_doc_id") else None,
        "approval_status": row["approval_status"],
        "rejection_reason": row.get("rejection_reason"),
        "expires_at": exp.isoformat() if hasattr(exp, "isoformat") else exp,
        "expiry_status": expiry_status,
        "days_to_expiry": days_to_expiry,
        "visibility": row["visibility"],
        "uploaded_by": str(row["uploaded_by"]) if row.get("uploaded_by") else None,
        "uploaded_by_name": row.get("uploaded_by_name"),
        "approved_by": str(row["approved_by"]) if row.get("approved_by") else None,
        "approved_by_name": row.get("approved_by_name"),
        "file_url": f"/api/v1/documents/vault/{row['id']}/file",
        "created_at": row["created_at"].isoformat() if hasattr(row.get("created_at"), "isoformat") else row.get("created_at"),
        "updated_at": row["updated_at"].isoformat() if hasattr(row.get("updated_at"), "isoformat") else row.get("updated_at"),
    }


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class ChecklistCreateRequest(BaseModel):
    target_role: Literal["STUDENT", "ADMISSION", "STAFF"]
    stage_or_grade_id: UUID | None = None
    category: str = Field(min_length=2, max_length=30)
    title_en: str = Field(min_length=2, max_length=200)
    title_ar: str = Field(min_length=2, max_length=200)
    is_mandatory: bool = True
    is_active: bool = True


class ChecklistUpdateRequest(BaseModel):
    stage_or_grade_id: UUID | None = None
    category: str | None = Field(default=None, min_length=2, max_length=30)
    title_en: str | None = Field(default=None, min_length=2, max_length=200)
    title_ar: str | None = Field(default=None, min_length=2, max_length=200)
    is_mandatory: bool | None = None
    is_active: bool | None = None


class DocumentDecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    rejection_reason: str | None = Field(default=None, max_length=1000)


class VaultDocIdsRequest(BaseModel):
    doc_ids: list[UUID] = Field(min_length=1, max_length=100)


class TemplatePackCreateRequest(BaseModel):
    code: str = Field(min_length=3, max_length=60)
    pack_type: Literal["COA", "FEE_STRUCTURES", "CHECKLISTS", "CERT_LAYOUTS"]
    name_en: str = Field(min_length=2, max_length=200)
    name_ar: str = Field(min_length=2, max_length=200)
    description_en: str | None = Field(default=None, max_length=1000)
    description_ar: str | None = Field(default=None, max_length=1000)
    target_institution_types: list[str] | None = Field(default=None)
    target_sectors: list[str] | None = Field(default=None)
    payload_json: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class TemplatePackUpdateRequest(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    description_en: str | None = Field(default=None, max_length=1000)
    description_ar: str | None = Field(default=None, max_length=1000)
    target_institution_types: list[str] | None = None
    target_sectors: list[str] | None = None
    payload_json: dict[str, Any] | None = None
    is_active: bool | None = None


# ------------------------------------------------------------------
# 1. Multi-File Upload (`POST /api/v1/documents/vault/upload-multi`)
# ------------------------------------------------------------------
@vault_router.post("/upload-multi", status_code=status.HTTP_201_CREATED)
async def upload_multi_vault_documents(
    files: list[UploadFile] = File(...),
    owner_type: str = Form("GENERAL"),
    owner_id: str | None = Form(None),
    category: str = Form("OTHER"),
    title: str | None = Form(None),
    campus_id: str | None = Form(None),
    academic_year_id: str | None = Form(None),
    grade_id: str | None = Form(None),
    section_id: str | None = Form(None),
    parent_doc_id: str | None = Form(None),
    expires_at: str | None = Form(None),
    visibility: str = Form("ADMIN_ONLY"),
    approval_status: str = Form("APPROVED"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads up to 20 documents with strict magic-byte check, SHA-256, quota & versioning."""
    _assert_vault_staff_write(current_user)

    if not files:
        raise HTTPException(status_code=422, detail="At least one file is required.")
    if len(files) > MAX_MULTI_UPLOAD_FILES:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum {MAX_MULTI_UPLOAD_FILES} files allowed per multi-file upload request.",
        )

    otype = (owner_type or "GENERAL").strip().upper()
    cat = (category or "OTHER").strip().upper()
    vis = (visibility or "ADMIN_ONLY").strip().upper()
    appr = (approval_status or "APPROVED").strip().upper()

    if otype not in VALID_OWNER_TYPES:
        raise HTTPException(status_code=422, detail=f"Invalid owner_type '{owner_type}'.")
    if cat not in VALID_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Invalid category '{category}'.")
    if vis not in VALID_VISIBILITIES:
        raise HTTPException(status_code=422, detail=f"Invalid visibility '{visibility}'.")
    if appr not in {"PENDING", "APPROVED", "REJECTED"}:
        raise HTTPException(status_code=422, detail=f"Invalid approval_status '{approval_status}'.")

    clean_owner_id = str(UUID(owner_id.strip())) if owner_id and owner_id.strip() else None
    clean_campus_id = str(UUID(campus_id.strip())) if campus_id and campus_id.strip() else None
    clean_year_id = str(UUID(academic_year_id.strip())) if academic_year_id and academic_year_id.strip() else None
    clean_grade_id = str(UUID(grade_id.strip())) if grade_id and grade_id.strip() else None
    clean_section_id = str(UUID(section_id.strip())) if section_id and section_id.strip() else None
    clean_parent_id = str(UUID(parent_doc_id.strip())) if parent_doc_id and parent_doc_id.strip() else None
    expires_dt = _parse_iso_datetime(expires_at)

    next_version, parent_row = await _resolve_next_version_no(db, parent_doc_id=clean_parent_id)
    if parent_row:
        if parent_row.get("campus_id"):
            assert_campus_access(current_user, parent_row["campus_id"])
        otype = parent_row["owner_type"]
        clean_owner_id = clean_owner_id or parent_row["owner_id"]
        clean_campus_id = clean_campus_id or parent_row["campus_id"]
        clean_year_id = clean_year_id or parent_row["academic_year_id"]
        clean_grade_id = clean_grade_id or parent_row["grade_id"]
        clean_section_id = clean_section_id or parent_row["section_id"]
        if category == "OTHER" and parent_row.get("category"):
            cat = parent_row["category"]

    eff_campus, eff_year, eff_grade, eff_section = await _derive_owner_scope(
        db,
        owner_type=otype,
        owner_id=clean_owner_id,
        campus_id=clean_campus_id,
        academic_year_id=clean_year_id,
        grade_id=clean_grade_id,
        section_id=clean_section_id,
    )
    if eff_campus:
        assert_campus_access(current_user, eff_campus)
    elif not current_user.has_all_campus_access and current_user.campus_ids:
        eff_campus = str(current_user.campus_ids[0])

    # Read and validate ALL files before writing anything to disk or DB
    prepared: list[dict[str, Any]] = []
    total_incoming = 0
    for idx, up in enumerate(files):
        raw = await up.read()
        try:
            display_name, disk_name, mime_type, sha256_hex = validate_vault_file_bytes(
                up.filename or f"file_{idx + 1}",
                raw,
                up.content_type,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        total_incoming += len(raw)
        doc_title = (
            title.strip()
            if (title and title.strip() and len(files) == 1)
            else (f"{title.strip()} — {Path(display_name).stem}" if title and title.strip() else Path(display_name).stem)
        )[:250]
        prepared.append(
            {
                "raw": raw,
                "display_name": display_name,
                "disk_name": disk_name,
                "mime_type": mime_type,
                "sha256_hex": sha256_hex,
                "title": doc_title,
            }
        )

    await assert_tenant_storage_quota(db, tenant, total_incoming)

    try:
        target_dir, url_prefix = resolve_confined_vault_dir(tenant.slug, otype, clean_owner_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    target_dir.mkdir(parents=True, exist_ok=True)
    written_paths: list[Path] = []
    created_docs: list[dict[str, Any]] = []
    cur_ver = next_version

    try:
        for item in prepared:
            dest_file = (target_dir / item["disk_name"]).resolve()
            if not dest_file.is_relative_to(target_dir):
                raise HTTPException(status_code=400, detail="Storage path escaped confined tenant vault directory.")
            dest_file.write_bytes(item["raw"])
            written_paths.append(dest_file)

            storage_path = f"{url_prefix}/{item['disk_name']}"
            inserted = (
                await db.execute(
                    text(
                        """
                        INSERT INTO vault_documents (
                            campus_id, academic_year_id, grade_id, section_id,
                            owner_type, owner_id, category, title, original_filename,
                            storage_path, mime_type, size_bytes, sha256_hash,
                            version_no, parent_doc_id, approval_status, expires_at,
                            visibility, uploaded_by, approved_by
                        )
                        VALUES (
                            CAST(:campus_id AS uuid), CAST(:academic_year_id AS uuid),
                            CAST(:grade_id AS uuid), CAST(:section_id AS uuid),
                            :owner_type, CAST(:owner_id AS uuid), :category, :title, :original_filename,
                            :storage_path, :mime_type, :size_bytes, :sha256_hash,
                            :version_no, CAST(:parent_doc_id AS uuid), :approval_status, :expires_at,
                            :visibility, CAST(:uploaded_by AS uuid), CAST(:approved_by AS uuid)
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "campus_id": eff_campus,
                        "academic_year_id": eff_year,
                        "grade_id": eff_grade,
                        "section_id": eff_section,
                        "owner_type": otype,
                        "owner_id": clean_owner_id,
                        "category": cat,
                        "title": item["title"],
                        "original_filename": item["display_name"],
                        "storage_path": storage_path,
                        "mime_type": item["mime_type"],
                        "size_bytes": len(item["raw"]),
                        "sha256_hash": item["sha256_hex"],
                        "version_no": cur_ver,
                        "parent_doc_id": clean_parent_id,
                        "approval_status": appr,
                        "expires_at": expires_dt,
                        "visibility": vis,
                        "uploaded_by": current_user.user_id,
                        "approved_by": current_user.user_id if appr == "APPROVED" else None,
                    },
                )
            ).mappings().one()
            created_docs.append(_serialize_vault_row(dict(inserted)))
            if clean_parent_id:
                cur_ver += 1

        await db.commit()
    except Exception:
        await db.rollback()
        for wp in written_paths:
            try:
                if wp.is_file():
                    wp.unlink()
            except OSError:
                pass
        raise

    usage = await get_tenant_vault_usage(db, tenant)
    return {
        "uploaded_count": len(created_docs),
        "documents": created_docs,
        "storage_usage": usage,
    }


# ------------------------------------------------------------------
# 2. Bulk ZIP Auto-Match Upload (`POST /api/v1/documents/vault/upload-zip-match`)
# ------------------------------------------------------------------
@vault_router.post("/upload-zip-match", status_code=status.HTTP_201_CREATED)
async def upload_zip_auto_match_documents(
    file: UploadFile = File(...),
    default_owner_type: str = Form("AUTO"),
    default_category: str = Form("OTHER"),
    visibility: str = Form("STUDENT_PARENT"),
    campus_id: str | None = Form(None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """
    Inspects a `.zip` archive (zip-slip & zip-bomb guarded + magic-byte checked per entry),
    auto-matches files named `<admission_no>.jpg`, `<admission_no>_transcript.pdf`, or
    `<employee_code>_contract.pdf` to students/staff in `tenant_<slug>`, and stores matches
    under `/media/{tenant_slug}/docs/{owner_type}/{owner_id}/`.
    """
    _assert_vault_staff_write(current_user)

    mode = (default_owner_type or "AUTO").strip().upper()
    if mode not in {"AUTO", "STUDENT", "STAFF"}:
        raise HTTPException(status_code=422, detail="default_owner_type must be AUTO, STUDENT, or STAFF.")
    fallback_cat = (default_category or "OTHER").strip().upper()
    if fallback_cat not in VALID_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Invalid default_category '{default_category}'.")
    vis = (visibility or "STUDENT_PARENT").strip().upper()
    if vis not in VALID_VISIBILITIES:
        raise HTTPException(status_code=422, detail=f"Invalid visibility '{visibility}'.")

    eff_campus_req, allowed_campuses = resolve_campus_scope(
        current_user, UUID(campus_id.strip()) if campus_id and campus_id.strip() else None
    )

    raw_zip = await file.read()
    if not raw_zip:
        raise HTTPException(status_code=422, detail="Uploaded ZIP archive is empty.")
    if len(raw_zip) > MAX_ZIP_ARCHIVE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"ZIP archive exceeds {MAX_ZIP_ARCHIVE_BYTES // (1024 * 1024)} MB limit.",
        )
    if not (raw_zip.startswith(b"PK\x03\x04") or raw_zip.startswith(b"PK\x05\x06")):
        raise HTTPException(
            status_code=422,
            detail="Invalid ZIP archive: missing PKZIP magic bytes.",
        )

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip), "r")
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=422, detail="Corrupt or malformed ZIP archive.") from exc

    # Load scoped Student & Staff lookup maps from live tenant DB
    student_map: dict[str, dict[str, Any]] = {}
    staff_map: dict[str, dict[str, Any]] = {}

    if mode in {"AUTO", "STUDENT"}:
        st_where = ["1=1"]
        st_params: dict[str, Any] = {}
        if eff_campus_req is not None:
            st_where.append("se.campus_id = CAST(:cid AS uuid)")
            st_params["cid"] = str(eff_campus_req)
        elif allowed_campuses is not None:
            st_where.append("se.campus_id = ANY(CAST(:acids AS uuid[]))")
            st_params["acids"] = [str(c) for c in allowed_campuses]
        st_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT s.id::text AS id, s.admission_no, s.full_name_en, s.full_name_ar,
                           se.campus_id::text AS campus_id,
                           se.academic_year_id::text AS academic_year_id,
                           se.program_grade_id::text AS grade_id,
                           se.section_id::text AS section_id
                    FROM students s
                    LEFT JOIN LATERAL (
                        SELECT campus_id, academic_year_id, program_grade_id, section_id
                        FROM student_enrollments
                        WHERE student_id = s.id
                        ORDER BY enrolled_at DESC
                        LIMIT 1
                    ) se ON TRUE
                    WHERE {' AND '.join(st_where)}
                    """
                ),
                st_params,
            )
        ).mappings().all()
        for r in st_rows:
            if r["admission_no"]:
                student_map[str(r["admission_no"]).strip().upper()] = dict(r)

    if mode in {"AUTO", "STAFF"}:
        sp_where = ["1=1"]
        sp_params: dict[str, Any] = {}
        if eff_campus_req is not None:
            sp_where.append("sp.campus_id = CAST(:cid AS uuid)")
            sp_params["cid"] = str(eff_campus_req)
        elif allowed_campuses is not None:
            sp_where.append("sp.campus_id = ANY(CAST(:acids AS uuid[]))")
            sp_params["acids"] = [str(c) for c in allowed_campuses]
        sp_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT sp.id::text AS id, sp.employee_code, sp.campus_id::text AS campus_id,
                           u.full_name_en, u.full_name_ar
                    FROM staff_profiles sp
                    JOIN users u ON u.id = sp.user_id
                    WHERE {' AND '.join(sp_where)}
                    """
                ),
                sp_params,
            )
        ).mappings().all()
        for r in sp_rows:
            if r["employee_code"]:
                staff_map[str(r["employee_code"]).strip().upper()] = dict(r)

    # Sort codes longest-first so prefix matching works even when codes contain `_` or `-`
    student_codes_desc = sorted(student_map.keys(), key=len, reverse=True)
    staff_codes_desc = sorted(staff_map.keys(), key=len, reverse=True)

    def _match_stem(stem: str) -> tuple[str | None, dict[str, Any] | None, str]:
        upper_stem = stem.strip().upper()
        if upper_stem in student_map:
            return "STUDENT", student_map[upper_stem], fallback_cat
        if upper_stem in staff_map:
            return "STAFF", staff_map[upper_stem], fallback_cat

        for code in student_codes_desc:
            if upper_stem.startswith(f"{code}_") or upper_stem.startswith(f"{code}-"):
                suffix = upper_stem[len(code) + 1 :]
                return "STUDENT", student_map[code], _infer_category_from_suffix(suffix, fallback_cat)
        for code in staff_codes_desc:
            if upper_stem.startswith(f"{code}_") or upper_stem.startswith(f"{code}-"):
                suffix = upper_stem[len(code) + 1 :]
                return "STAFF", staff_map[code], _infer_category_from_suffix(suffix, fallback_cat)
        return None, None, fallback_cat

    matched: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    written_paths: list[Path] = []

    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_ZIP_ENTRIES:
            raise HTTPException(
                status_code=422,
                detail=f"ZIP archive contains too many files ({len(infos)} > {MAX_ZIP_ENTRIES}).",
            )

        total_uncompressed_declared = sum(max(0, int(i.file_size)) for i in infos)
        if total_uncompressed_declared > MAX_ZIP_UNCOMPRESSED_TOTAL_BYTES:
            raise HTTPException(
                status_code=422,
                detail="ZIP archive rejected by zip-bomb guard (declared uncompressed size exceeds 200 MB).",
            )

        running_uncompressed = 0
        await assert_tenant_storage_quota(db, tenant, total_uncompressed_declared)

        try:
            for info in infos:
                raw_entry_name = info.filename
                if raw_entry_name.startswith("__MACOSX/") or Path(raw_entry_name).name.startswith("._"):
                    continue

                # 1. Zip-slip & symlink guard
                unix_mode = (info.external_attr >> 16) & 0o170000
                if unix_mode == stat.S_IFLNK:
                    rejected.append(
                        {
                            "filename": raw_entry_name,
                            "reason_code": "SYMLINK_REJECTED",
                            "reason": "Symlink entries are forbidden in ZIP uploads.",
                        }
                    )
                    continue
                if (
                    raw_entry_name.startswith("/")
                    or raw_entry_name.startswith("\\")
                    or "\\" in raw_entry_name
                    or "\x00" in raw_entry_name
                    or ":" in raw_entry_name
                    or ".." in raw_entry_name.split("/")
                ):
                    rejected.append(
                        {
                            "filename": raw_entry_name,
                            "reason_code": "ZIP_SLIP",
                            "reason": "Zip-slip path traversal entry rejected.",
                        }
                    )
                    continue

                # 2. Per-entry zip-bomb ratio & size guard
                if info.file_size > MAX_SINGLE_FILE_BYTES:
                    rejected.append(
                        {
                            "filename": raw_entry_name,
                            "reason_code": "FILE_TOO_LARGE",
                            "reason": f"Entry exceeds {MAX_SINGLE_FILE_BYTES // (1024 * 1024)} MB limit.",
                        }
                    )
                    continue
                if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO:
                    rejected.append(
                        {
                            "filename": raw_entry_name,
                            "reason_code": "ZIP_BOMB_RATIO",
                            "reason": "Abnormal compression ratio rejected by zip-bomb guard.",
                        }
                    )
                    continue

                # Stream entry with strict ceiling so spoofed headers cannot exhaust RAM
                with zf.open(info, "r") as zstream:
                    entry_bytes = zstream.read(MAX_SINGLE_FILE_BYTES + 1)
                if len(entry_bytes) > MAX_SINGLE_FILE_BYTES:
                    rejected.append(
                        {
                            "filename": raw_entry_name,
                            "reason_code": "FILE_TOO_LARGE",
                            "reason": "Decompressed entry exceeded per-file limit.",
                        }
                    )
                    continue
                running_uncompressed += len(entry_bytes)
                if running_uncompressed > MAX_ZIP_UNCOMPRESSED_TOTAL_BYTES:
                    raise HTTPException(
                        status_code=422,
                        detail="ZIP archive rejected by zip-bomb guard during extraction.",
                    )

                base_name = Path(raw_entry_name).name
                # 3. Magic-byte & extension validation
                try:
                    display_name, disk_name, mime_type, sha256_hex = validate_vault_file_bytes(
                        base_name, entry_bytes
                    )
                except ValueError as exc:
                    rejected.append(
                        {
                            "filename": raw_entry_name,
                            "reason_code": "INVALID_FILE_OR_MAGIC_BYTES",
                            "reason": str(exc),
                        }
                    )
                    continue

                # 4. Auto-match to student or staff
                stem = Path(display_name).stem
                matched_type, record, inferred_cat = _match_stem(stem)
                if not matched_type or not record:
                    unmatched.append(
                        {
                            "filename": raw_entry_name,
                            "parsed_stem": stem,
                            "reason": "No matching student admission_no or staff employee_code found in scope.",
                        }
                    )
                    continue

                owner_id = record["id"]
                rec_campus = record.get("campus_id") or (str(eff_campus_req) if eff_campus_req else None)
                if rec_campus:
                    assert_campus_access(current_user, rec_campus)

                target_dir, url_prefix = resolve_confined_vault_dir(tenant.slug, matched_type, owner_id)
                target_dir.mkdir(parents=True, exist_ok=True)
                dest_file = (target_dir / disk_name).resolve()
                if not dest_file.is_relative_to(target_dir):
                    rejected.append(
                        {
                            "filename": raw_entry_name,
                            "reason_code": "PATH_CONFINEMENT_ERROR",
                            "reason": "Destination escaped tenant docs boundary.",
                        }
                    )
                    continue
                dest_file.write_bytes(entry_bytes)
                written_paths.append(dest_file)

                storage_path = f"{url_prefix}/{disk_name}"
                inserted = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO vault_documents (
                                campus_id, academic_year_id, grade_id, section_id,
                                owner_type, owner_id, category, title, original_filename,
                                storage_path, mime_type, size_bytes, sha256_hash,
                                version_no, approval_status, visibility, uploaded_by, approved_by
                            )
                            VALUES (
                                CAST(:campus_id AS uuid), CAST(:academic_year_id AS uuid),
                                CAST(:grade_id AS uuid), CAST(:section_id AS uuid),
                                :owner_type, CAST(:owner_id AS uuid), :category, :title, :original_filename,
                                :storage_path, :mime_type, :size_bytes, :sha256_hash,
                                1, 'APPROVED', :visibility, CAST(:uploaded_by AS uuid), CAST(:uploaded_by AS uuid)
                            )
                            RETURNING id::text AS id, storage_path, sha256_hash, size_bytes
                            """
                        ),
                        {
                            "campus_id": rec_campus,
                            "academic_year_id": record.get("academic_year_id"),
                            "grade_id": record.get("grade_id"),
                            "section_id": record.get("section_id"),
                            "owner_type": matched_type,
                            "owner_id": owner_id,
                            "category": inferred_cat,
                            "title": Path(display_name).stem[:250],
                            "original_filename": display_name,
                            "storage_path": storage_path,
                            "mime_type": mime_type,
                            "size_bytes": len(entry_bytes),
                            "sha256_hash": sha256_hex,
                            "visibility": vis if matched_type == "STUDENT" else "STAFF",
                            "uploaded_by": current_user.user_id,
                        },
                    )
                ).mappings().one()

                matched.append(
                    {
                        "document_id": inserted["id"],
                        "filename": raw_entry_name,
                        "owner_type": matched_type,
                        "owner_id": owner_id,
                        "owner_code": record.get("admission_no") or record.get("employee_code"),
                        "owner_name_en": record.get("full_name_en"),
                        "owner_name_ar": record.get("full_name_ar"),
                        "category": inferred_cat,
                        "storage_path": inserted["storage_path"],
                        "sha256_hash": inserted["sha256_hash"],
                        "size_bytes": int(inserted["size_bytes"]),
                    }
                )

            await db.commit()
        except Exception:
            await db.rollback()
            for wp in written_paths:
                try:
                    if wp.is_file():
                        wp.unlink()
                except OSError:
                    pass
            raise

    usage = await get_tenant_vault_usage(db, tenant)
    return {
        "matched_count": len(matched),
        "unmatched_count": len(unmatched),
        "rejected_count": len(rejected),
        "matched": matched,
        "unmatched": unmatched,
        "rejected": rejected,
        "storage_usage": usage,
    }


# ------------------------------------------------------------------
# 3. Scoped Vault Listing (`GET /api/v1/documents/vault`)
# ------------------------------------------------------------------
@vault_router.get("")
async def list_vault_documents(
    campus_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    owner_type: str | None = Query(default=None),
    owner_id: UUID | None = Query(default=None),
    category: str | None = Query(default=None),
    approval_status: str | None = Query(default=None),
    visibility: str | None = Query(default=None),
    expiring_within_days: int | None = Query(default=None, ge=0, le=3650),
    expired_only: bool = Query(default=False),
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Lists vault documents with full campus/grade/section/owner/category/status/expiry filtering."""
    _assert_vault_staff_read(current_user)
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)

    where: list[str] = ["1=1"]
    params: dict[str, Any] = {"lim": limit, "off": offset}

    if eff_campus is not None:
        where.append("vd.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(eff_campus)
    elif allowed_campuses is not None:
        where.append("(vd.campus_id IS NULL OR vd.campus_id = ANY(CAST(:acids AS uuid[])))")
        params["acids"] = [str(c) for c in allowed_campuses]

    if academic_year_id is not None:
        where.append("vd.academic_year_id = CAST(:yid AS uuid)")
        params["yid"] = str(academic_year_id)
    if grade_id is not None:
        where.append("vd.grade_id = CAST(:gid AS uuid)")
        params["gid"] = str(grade_id)
    if section_id is not None:
        where.append("vd.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = str(section_id)
    if owner_type:
        otype = owner_type.strip().upper()
        if otype not in VALID_OWNER_TYPES:
            raise HTTPException(status_code=422, detail=f"Invalid owner_type '{owner_type}'.")
        where.append("vd.owner_type = :owner_type")
        params["owner_type"] = otype
    if owner_id is not None:
        where.append("vd.owner_id = CAST(:owner_id AS uuid)")
        params["owner_id"] = str(owner_id)
    if category:
        cat = category.strip().upper()
        if cat not in VALID_CATEGORIES:
            raise HTTPException(status_code=422, detail=f"Invalid category '{category}'.")
        where.append("vd.category = :category")
        params["category"] = cat
    if approval_status:
        appr = approval_status.strip().upper()
        if appr not in {"PENDING", "APPROVED", "REJECTED"}:
            raise HTTPException(status_code=422, detail=f"Invalid approval_status '{approval_status}'.")
        where.append("vd.approval_status = :approval_status")
        params["approval_status"] = appr
    if visibility:
        vis = visibility.strip().upper()
        if vis not in VALID_VISIBILITIES:
            raise HTTPException(status_code=422, detail=f"Invalid visibility '{visibility}'.")
        where.append("vd.visibility = :visibility")
        params["visibility"] = vis
    if expired_only:
        where.append("vd.expires_at IS NOT NULL AND vd.expires_at < NOW()")
    elif expiring_within_days is not None:
        cutoff = datetime.now(timezone.utc) + timedelta(days=int(expiring_within_days))
        where.append("vd.expires_at IS NOT NULL AND vd.expires_at <= :exp_cutoff")
        params["exp_cutoff"] = cutoff
    if search and search.strip():
        where.append(
            """(
                LOWER(vd.title) LIKE :q
                OR LOWER(vd.original_filename) LIKE :q
                OR LOWER(COALESCE(stu.full_name_en, '')) LIKE :q
                OR LOWER(COALESCE(stu.full_name_ar, '')) LIKE :q
                OR LOWER(COALESCE(stu.admission_no, '')) LIKE :q
                OR LOWER(COALESCE(sp.employee_code, '')) LIKE :q
                OR LOWER(COALESCE(su.full_name_en, '')) LIKE :q
                OR LOWER(COALESCE(su.full_name_ar, '')) LIKE :q
            )"""
        )
        params["q"] = f"%{search.strip().lower()}%"

    where_sql = " AND ".join(where)
    base_joins = """
        FROM vault_documents vd
        LEFT JOIN campuses c ON c.id = vd.campus_id
        LEFT JOIN programs_or_grades pg ON pg.id = vd.grade_id
        LEFT JOIN sections sec ON sec.id = vd.section_id
        LEFT JOIN students stu ON vd.owner_type = 'STUDENT' AND stu.id = vd.owner_id
        LEFT JOIN staff_profiles sp ON vd.owner_type = 'STAFF' AND sp.id = vd.owner_id
        LEFT JOIN users su ON su.id = sp.user_id
        LEFT JOIN users upu ON upu.id = vd.uploaded_by
        LEFT JOIN users apu ON apu.id = vd.approved_by
    """

    total = int(
        (
            await db.execute(
                text(f"SELECT COUNT(*) {base_joins} WHERE {where_sql}"),
                params,
            )
        ).scalar_one()
        or 0
    )

    rows = (
        await db.execute(
            text(
                f"""
                SELECT vd.*,
                       c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       COALESCE(stu.full_name_en, su.full_name_en, c.name_en) AS owner_label_en,
                       COALESCE(stu.full_name_ar, su.full_name_ar, c.name_ar) AS owner_label_ar,
                       COALESCE(stu.admission_no, sp.employee_code) AS owner_code,
                       upu.full_name_en AS uploaded_by_name,
                       apu.full_name_en AS approved_by_name
                {base_joins}
                WHERE {where_sql}
                ORDER BY vd.created_at DESC, vd.version_no DESC
                LIMIT :lim OFFSET :off
                """
            ),
            params,
        )
    ).mappings().all()

    # Count docs expiring within 30 days (within user's campus scope)
    exp_where = ["expires_at IS NOT NULL", "expires_at <= :exp30"]
    exp_params: dict[str, Any] = {"exp30": datetime.now(timezone.utc) + timedelta(days=30)}
    if eff_campus is not None:
        exp_where.append("campus_id = CAST(:cid AS uuid)")
        exp_params["cid"] = str(eff_campus)
    elif allowed_campuses is not None:
        exp_where.append("(campus_id IS NULL OR campus_id = ANY(CAST(:acids AS uuid[])))")
        exp_params["acids"] = [str(c) for c in allowed_campuses]
    expiring_soon_count = int(
        (
            await db.execute(
                text(f"SELECT COUNT(*) FROM vault_documents WHERE {' AND '.join(exp_where)}"),
                exp_params,
            )
        ).scalar_one()
        or 0
    )

    usage = await get_tenant_vault_usage(db, tenant)
    return {
        "items": [_serialize_vault_row(dict(r)) for r in rows],
        "total": total,
        "expiring_soon_count": expiring_soon_count,
        "storage_usage": usage,
    }


# ------------------------------------------------------------------
# 4. Requirement Checklists CRUD & Completion Matrix
# ------------------------------------------------------------------
@vault_router.get("/checklists")
async def list_document_checklists(
    target_role: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    _assert_vault_staff_read(current_user)
    where = ["1=1"]
    params: dict[str, Any] = {}
    if target_role:
        role = target_role.strip().upper()
        if role not in VALID_CHECKLIST_ROLES:
            raise HTTPException(status_code=422, detail=f"Invalid target_role '{target_role}'.")
        where.append("c.target_role = :role")
        params["role"] = role
    if not include_inactive:
        where.append("c.is_active = TRUE")

    rows = (
        await db.execute(
            text(
                f"""
                SELECT c.id::text AS id, c.target_role,
                       c.stage_or_grade_id::text AS stage_or_grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       c.category, c.title_en, c.title_ar,
                       c.is_mandatory, c.is_active, c.created_at
                FROM document_requirement_checklists c
                LEFT JOIN programs_or_grades pg ON pg.id = c.stage_or_grade_id
                WHERE {' AND '.join(where)}
                ORDER BY c.target_role, c.is_mandatory DESC, c.created_at ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else r["created_at"],
        }
        for r in rows
    ]


@vault_router.post("/checklists", status_code=status.HTTP_201_CREATED)
async def create_document_checklist(
    payload: ChecklistCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_vault_staff_write(current_user)
    cat = payload.category.strip().upper()
    if cat not in VALID_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Invalid category '{payload.category}'.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO document_requirement_checklists (
                    target_role, stage_or_grade_id, category, title_en, title_ar, is_mandatory, is_active
                )
                VALUES (
                    :role, CAST(:gid AS uuid), :cat, :ten, :tar, :mand, :act
                )
                RETURNING id::text AS id, target_role, stage_or_grade_id::text AS stage_or_grade_id,
                          category, title_en, title_ar, is_mandatory, is_active, created_at
                """
            ),
            {
                "role": payload.target_role,
                "gid": str(payload.stage_or_grade_id) if payload.stage_or_grade_id else None,
                "cat": cat,
                "ten": payload.title_en.strip(),
                "tar": payload.title_ar.strip(),
                "mand": payload.is_mandatory,
                "act": payload.is_active,
            },
        )
    ).mappings().one()
    await db.commit()
    res = dict(row)
    res["created_at"] = res["created_at"].isoformat() if hasattr(res["created_at"], "isoformat") else res["created_at"]
    return res


@vault_router.patch("/checklists/{checklist_id}")
async def update_document_checklist(
    checklist_id: UUID,
    payload: ChecklistUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_vault_staff_write(current_user)
    updates: list[str] = []
    params: dict[str, Any] = {"cid": str(checklist_id)}
    if payload.category is not None:
        cat = payload.category.strip().upper()
        if cat not in VALID_CATEGORIES:
            raise HTTPException(status_code=422, detail=f"Invalid category '{payload.category}'.")
        updates.append("category = :cat")
        params["cat"] = cat
    if payload.title_en is not None:
        updates.append("title_en = :ten")
        params["ten"] = payload.title_en.strip()
    if payload.title_ar is not None:
        updates.append("title_ar = :tar")
        params["tar"] = payload.title_ar.strip()
    if payload.is_mandatory is not None:
        updates.append("is_mandatory = :mand")
        params["mand"] = payload.is_mandatory
    if payload.is_active is not None:
        updates.append("is_active = :act")
        params["act"] = payload.is_active
    if not updates:
        raise HTTPException(status_code=422, detail="No fields provided for update.")

    row = (
        await db.execute(
            text(
                f"""
                UPDATE document_requirement_checklists
                SET {', '.join(updates)}
                WHERE id = CAST(:cid AS uuid)
                RETURNING id::text AS id, target_role, stage_or_grade_id::text AS stage_or_grade_id,
                          category, title_en, title_ar, is_mandatory, is_active, created_at
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Checklist requirement not found.")
    await db.commit()
    res = dict(row)
    res["created_at"] = res["created_at"].isoformat() if hasattr(res["created_at"], "isoformat") else res["created_at"]
    return res


@vault_router.delete("/checklists/{checklist_id}")
async def delete_document_checklist(
    checklist_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_vault_staff_write(current_user)
    deleted = (
        await db.execute(
            text(
                "DELETE FROM document_requirement_checklists WHERE id = CAST(:cid AS uuid) RETURNING id::text"
            ),
            {"cid": str(checklist_id)},
        )
    ).scalar_one_or_none()
    if not deleted:
        raise HTTPException(status_code=404, detail="Checklist requirement not found.")
    await db.commit()
    return {"status": "deleted", "id": deleted}


@vault_router.get("/completion-matrix")
async def get_document_completion_matrix(
    target_role: Literal["STUDENT", "STAFF"] = Query(default="STUDENT"),
    campus_id: UUID | None = Query(default=None),
    grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns required-document completion percentage & missing categories per Student or Staff."""
    _assert_vault_staff_read(current_user)
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)

    checklists = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, stage_or_grade_id::text AS stage_or_grade_id,
                       category, title_en, title_ar, is_mandatory
                FROM document_requirement_checklists
                WHERE target_role = :role AND is_active = TRUE
                ORDER BY is_mandatory DESC, created_at ASC
                """
            ),
            {"role": target_role},
        )
    ).mappings().all()
    checklist_items = [dict(c) for c in checklists]

    entities: list[dict[str, Any]] = []
    if target_role == "STUDENT":
        where = ["s.status = 'ACTIVE'"]
        params: dict[str, Any] = {}
        if eff_campus is not None:
            where.append("se.campus_id = CAST(:cid AS uuid)")
            params["cid"] = str(eff_campus)
        elif allowed_campuses is not None:
            where.append("se.campus_id = ANY(CAST(:acids AS uuid[]))")
            params["acids"] = [str(c) for c in allowed_campuses]
        if grade_id is not None:
            where.append("se.program_grade_id = CAST(:gid AS uuid)")
            params["gid"] = str(grade_id)
        if section_id is not None:
            where.append("se.section_id = CAST(:sec_id AS uuid)")
            params["sec_id"] = str(section_id)
        if search and search.strip():
            where.append("(LOWER(s.full_name_en) LIKE :q OR LOWER(s.full_name_ar) LIKE :q OR LOWER(s.admission_no) LIKE :q)")
            params["q"] = f"%{search.strip().lower()}%"

        rows = (
            await db.execute(
                text(
                    f"""
                    SELECT s.id::text AS id, s.admission_no AS code,
                           s.full_name_en, s.full_name_ar,
                           se.campus_id::text AS campus_id,
                           se.program_grade_id::text AS grade_id,
                           pg.name_en AS grade_en, pg.name_ar AS grade_ar,
                           sec.name_en AS section_en, sec.name_ar AS section_ar
                    FROM students s
                    LEFT JOIN LATERAL (
                        SELECT campus_id, program_grade_id, section_id
                        FROM student_enrollments
                        WHERE student_id = s.id
                        ORDER BY enrolled_at DESC
                        LIMIT 1
                    ) se ON TRUE
                    LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                    LEFT JOIN sections sec ON sec.id = se.section_id
                    WHERE {' AND '.join(where)}
                    ORDER BY s.admission_no
                    LIMIT 500
                    """
                ),
                params,
            )
        ).mappings().all()
        entities = [dict(r) for r in rows]
    else:
        where = ["sp.is_active = TRUE"]
        params = {}
        if eff_campus is not None:
            where.append("sp.campus_id = CAST(:cid AS uuid)")
            params["cid"] = str(eff_campus)
        elif allowed_campuses is not None:
            where.append("sp.campus_id = ANY(CAST(:acids AS uuid[]))")
            params["acids"] = [str(c) for c in allowed_campuses]
        if search and search.strip():
            where.append("(LOWER(u.full_name_en) LIKE :q OR LOWER(u.full_name_ar) LIKE :q OR LOWER(sp.employee_code) LIKE :q)")
            params["q"] = f"%{search.strip().lower()}%"
        rows = (
            await db.execute(
                text(
                    f"""
                    SELECT sp.id::text AS id, sp.employee_code AS code,
                           u.full_name_en, u.full_name_ar,
                           sp.campus_id::text AS campus_id,
                           NULL::text AS grade_id,
                           sp.designation_en AS grade_en, sp.designation_ar AS grade_ar,
                           NULL::text AS section_en, NULL::text AS section_ar
                    FROM staff_profiles sp
                    JOIN users u ON u.id = sp.user_id
                    WHERE {' AND '.join(where)}
                    ORDER BY sp.employee_code
                    LIMIT 500
                    """
                ),
                params,
            )
        ).mappings().all()
        entities = [dict(r) for r in rows]

    entity_ids = [e["id"] for e in entities]
    docs_by_owner: dict[str, list[dict[str, Any]]] = {eid: [] for eid in entity_ids}
    if entity_ids:
        doc_rows = (
            await db.execute(
                text(
                    """
                    SELECT owner_id::text AS owner_id, category, approval_status, expires_at
                    FROM vault_documents
                    WHERE owner_type = :otype
                      AND owner_id = ANY(CAST(:oids AS uuid[]))
                    """
                ),
                {"otype": target_role, "oids": entity_ids},
            )
        ).mappings().all()
        for d in doc_rows:
            docs_by_owner.setdefault(d["owner_id"], []).append(dict(d))

    matrix_rows: list[dict[str, Any]] = []
    fully_compliant = 0
    total_pct_sum = 0.0

    for ent in entities:
        applicable = [
            c
            for c in checklist_items
            if c["is_mandatory"]
            and (c["stage_or_grade_id"] is None or c["stage_or_grade_id"] == ent.get("grade_id"))
        ]
        ent_docs = docs_by_owner.get(ent["id"], [])
        approved_cats = {d["category"] for d in ent_docs if d["approval_status"] == "APPROVED"}
        pending_cats = {d["category"] for d in ent_docs if d["approval_status"] == "PENDING"}
        rejected_cats = {d["category"] for d in ent_docs if d["approval_status"] == "REJECTED"}

        completed: list[str] = []
        pending_list: list[str] = []
        missing: list[dict[str, str]] = []

        for req in applicable:
            cat = req["category"]
            if cat in approved_cats:
                completed.append(cat)
            elif cat in pending_cats:
                pending_list.append(cat)
                missing.append(
                    {"category": cat, "title_en": req["title_en"], "title_ar": req["title_ar"], "status": "PENDING"}
                )
            else:
                missing.append(
                    {
                        "category": cat,
                        "title_en": req["title_en"],
                        "title_ar": req["title_ar"],
                        "status": "REJECTED" if cat in rejected_cats else "MISSING",
                    }
                )

        req_count = len(applicable)
        pct = round((len(completed) / req_count) * 100.0, 1) if req_count > 0 else 100.0
        if req_count == 0 or len(completed) == req_count:
            fully_compliant += 1
        total_pct_sum += pct

        matrix_rows.append(
            {
                "entity_id": ent["id"],
                "owner_type": target_role,
                "code": ent["code"],
                "full_name_en": ent["full_name_en"],
                "full_name_ar": ent["full_name_ar"],
                "grade_en": ent.get("grade_en"),
                "grade_ar": ent.get("grade_ar"),
                "section_en": ent.get("section_en"),
                "section_ar": ent.get("section_ar"),
                "required_count": req_count,
                "approved_count": len(completed),
                "pending_count": len(pending_list),
                "completion_pct": pct,
                "completed_categories": completed,
                "pending_categories": pending_list,
                "missing_requirements": missing,
                "missing_categories": [m["category"] for m in missing],
                "total_uploaded_docs": len(ent_docs),
            }
        )

    avg_pct = round(total_pct_sum / len(entities), 1) if entities else 100.0
    return {
        "target_role": target_role,
        "required_checklists": [c for c in checklist_items if c["is_mandatory"]],
        "summary": {
            "total_entities": len(entities),
            "fully_compliant_count": fully_compliant,
            "incomplete_count": max(0, len(entities) - fully_compliant),
            "average_completion_pct": avg_pct,
        },
        "rows": matrix_rows,
    }


# ------------------------------------------------------------------
# 5. Authenticated File Stream / Download (`GET /api/v1/documents/vault/{doc_id}/file`)
# ------------------------------------------------------------------
async def _load_and_authorize_vault_doc_for_user(
    db: AsyncSession,
    *,
    doc_id: UUID,
    current_user: AuthenticatedUser,
    portal_strict: bool = False,
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("SELECT * FROM vault_documents WHERE id = CAST(:did AS uuid) LIMIT 1"),
            {"did": str(doc_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Vault document not found.")
    doc = dict(row)

    if portal_strict or _is_family_only_user(current_user):
        owned_students, owned_staff = await _resolve_portal_owned_scope(db, current_user)
        owned_student_ids = {s["id"] for s in owned_students}
        owned_staff_id = owned_staff["id"] if owned_staff else None

        is_owner = (
            (doc["owner_type"] == "STUDENT" and str(doc.get("owner_id") or "") in owned_student_ids)
            or (doc["owner_type"] == "STAFF" and owned_staff_id and str(doc.get("owner_id") or "") == owned_staff_id)
        )
        is_visible = (
            doc["visibility"] in {"STUDENT_PARENT", "PUBLIC_VERIFIED"}
            or str(doc.get("uploaded_by") or "") == current_user.user_id
        )
        if not is_owner or not is_visible:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: you do not have permission to view or download this document.",
            )
    else:
        _assert_vault_staff_read(current_user)
        if doc.get("campus_id"):
            assert_campus_access(current_user, doc["campus_id"])

    return doc


def _build_vault_file_response(
    tenant: TenantContext,
    doc: dict[str, Any],
    *,
    download: bool = False,
) -> Response:
    try:
        disk_path = resolve_confined_vault_file(tenant.slug, doc["storage_path"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not disk_path.is_file():
        raise HTTPException(status_code=404, detail="Document file is missing from tenant storage.")

    raw_bytes = disk_path.read_bytes()
    safe_fname = sanitize_display_filename(doc["original_filename"]).replace('"', "")
    inline_safe = doc["mime_type"] in {"application/pdf", "image/png", "image/jpeg", "image/webp"}
    disp_mode = "attachment" if (download or not inline_safe) else "inline"

    return Response(
        content=raw_bytes,
        media_type=doc["mime_type"],
        headers={
            "Content-Disposition": f'{disp_mode}; filename="{safe_fname}"',
            "X-Content-Type-Options": "nosniff",
            "X-Document-SHA256": doc["sha256_hash"],
            "X-Document-Version": str(doc["version_no"]),
            "Cache-Control": "private, max-age=60",
        },
    )


@vault_router.get("/{doc_id}/file")
async def stream_vault_document_file(
    doc_id: UUID,
    download: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Streams or downloads a vault document after strict RBAC, campus ABAC & ownership checks."""
    doc = await _load_and_authorize_vault_doc_for_user(db, doc_id=doc_id, current_user=current_user)
    return _build_vault_file_response(tenant, doc, download=download)


# ------------------------------------------------------------------
# 6. Approve / Reject Document (`POST /api/v1/documents/vault/{doc_id}/decision`)
# ------------------------------------------------------------------
@vault_router.post("/{doc_id}/decision")
async def decide_vault_document(
    doc_id: UUID,
    payload: DocumentDecisionRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approves or rejects a vault document and queues a notification to the uploader."""
    _assert_vault_staff_write(current_user)

    existing = (
        await db.execute(
            text("SELECT * FROM vault_documents WHERE id = CAST(:did AS uuid) LIMIT 1"),
            {"did": str(doc_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Vault document not found.")
    if existing.get("campus_id"):
        assert_campus_access(current_user, existing["campus_id"])

    if payload.decision == "REJECT" and not (payload.rejection_reason and payload.rejection_reason.strip()):
        raise HTTPException(
            status_code=422,
            detail="A rejection_reason is required when rejecting a document.",
        )

    new_status = "APPROVED" if payload.decision == "APPROVE" else "REJECTED"
    reason = payload.rejection_reason.strip() if payload.decision == "REJECT" and payload.rejection_reason else None

    updated = (
        await db.execute(
            text(
                """
                UPDATE vault_documents
                SET approval_status = :st,
                    rejection_reason = :reason,
                    approved_by = CAST(:uid AS uuid),
                    updated_at = NOW()
                WHERE id = CAST(:did AS uuid)
                RETURNING *
                """
            ),
            {
                "st": new_status,
                "reason": reason,
                "uid": current_user.user_id,
                "did": str(doc_id),
            },
        )
    ).mappings().one()

    # Queue notification to uploader in notification_outbox
    notification_queued = False
    uploader_id = existing.get("uploaded_by")
    if uploader_id:
        u_row = (
            await db.execute(
                text(
                    "SELECT email, phone, full_name_en, full_name_ar FROM users WHERE id = CAST(:uid AS uuid) LIMIT 1"
                ),
                {"uid": str(uploader_id)},
            )
        ).mappings().first()
        if u_row and (u_row.get("email") or u_row.get("phone")):
            channel = "EMAIL" if u_row.get("email") else "SMS"
            recipient = u_row.get("email") or u_row.get("phone")
            subject = (
                f"Document Approved: {existing['title']}"
                if new_status == "APPROVED"
                else f"Document Rejected: {existing['title']}"
            )
            body = (
                f"Your uploaded document '{existing['title']}' ({existing['original_filename']}) has been APPROVED.\n"
                f"تم اعتماد الوثيقة المرفوعة: {existing['title']}."
                if new_status == "APPROVED"
                else f"Your uploaded document '{existing['title']}' ({existing['original_filename']}) was REJECTED.\n"
                f"Reason / السبب: {reason}\nPlease re-upload a corrected copy."
            )
            await db.execute(
                text(
                    """
                    INSERT INTO notification_outbox (
                        channel, recipient, subject, body, status, metadata_json
                    )
                    VALUES (
                        :channel, :recipient, :subject, :body, 'QUEUED', CAST(:meta AS jsonb)
                    )
                    """
                ),
                {
                    "channel": channel,
                    "recipient": recipient,
                    "subject": subject[:250],
                    "body": body,
                    "meta": json.dumps(
                        {
                            "event": f"VAULT_DOCUMENT_{new_status}",
                            "document_id": str(doc_id),
                            "decision": payload.decision,
                            "rejection_reason": reason,
                        }
                    ),
                },
            )
            notification_queued = True

    await db.commit()
    return {
        "document": _serialize_vault_row(dict(updated)),
        "notification_queued": notification_queued,
    }


# ------------------------------------------------------------------
# 7. Bulk ZIP Download & Bulk Delete
# ------------------------------------------------------------------
@vault_router.post("/download-zip")
async def download_vault_documents_zip(
    payload: VaultDocIdsRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Downloads selected `doc_ids[]` bundled as a single `.zip` archive with ABAC checks."""
    _assert_vault_staff_read(current_user)
    ids_str = [str(x) for x in payload.doc_ids]

    rows = (
        await db.execute(
            text("SELECT * FROM vault_documents WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": ids_str},
        )
    ).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="No matching vault documents found.")

    zip_buf = io.BytesIO()
    used_names: set[str] = set()
    included = 0
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for r in rows:
            doc = dict(r)
            if doc.get("campus_id"):
                assert_campus_access(current_user, doc["campus_id"])
            disk_path = resolve_confined_vault_file(tenant.slug, doc["storage_path"])
            if not disk_path.is_file():
                continue
            orig = sanitize_display_filename(doc["original_filename"])
            arc_name = f"{doc['owner_type'].lower()}_{doc['category'].lower()}_v{doc['version_no']}_{orig}"
            base_arc = arc_name
            counter = 2
            while arc_name in used_names:
                stem = Path(base_arc).stem
                suf = Path(base_arc).suffix
                arc_name = f"{stem}_{counter}{suf}"
                counter += 1
            used_names.add(arc_name)
            zf.writestr(arc_name, disk_path.read_bytes())
            included += 1

    if included == 0:
        raise HTTPException(status_code=404, detail="Selected document files were not found on disk.")

    zip_bytes = zip_buf.getvalue()
    sha256_hex = hashlib.sha256(zip_bytes).hexdigest()
    fname = f"vault_documents_{tenant.slug}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')}.zip"
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Document-Count": str(included),
            "X-Batch-SHA256": sha256_hex,
            "X-Content-Type-Options": "nosniff",
        },
    )


@vault_router.post("/bulk-delete")
async def bulk_delete_vault_documents(
    payload: VaultDocIdsRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Deletes selected `doc_ids[]` with strict campus ABAC and safe confined disk cleanup."""
    _assert_vault_staff_write(current_user)
    ids_str = [str(x) for x in payload.doc_ids]

    rows = (
        await db.execute(
            text(
                "SELECT id::text AS id, campus_id::text AS campus_id, storage_path FROM vault_documents WHERE id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": ids_str},
        )
    ).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="No matching vault documents found.")

    for r in rows:
        if r.get("campus_id"):
            assert_campus_access(current_user, r["campus_id"])

    deleted_ids = [r["id"] for r in rows]
    paths_to_check = [r["storage_path"] for r in rows]

    await db.execute(
        text("DELETE FROM vault_documents WHERE id = ANY(CAST(:ids AS uuid[]))"),
        {"ids": deleted_ids},
    )
    await db.commit()

    # Clean up unreferenced disk files safely within tenant docs boundary
    for spath in paths_to_check:
        still_used = (
            await db.execute(
                text("SELECT 1 FROM vault_documents WHERE storage_path = :sp LIMIT 1"),
                {"sp": spath},
            )
        ).scalar_one_or_none()
        if not still_used:
            try:
                disk_path = resolve_confined_vault_file(tenant.slug, spath)
                if disk_path.is_file():
                    disk_path.unlink()
            except (ValueError, OSError):
                pass

    return {
        "deleted_count": len(deleted_ids),
        "deleted_ids": deleted_ids,
    }


# ------------------------------------------------------------------
# 8. Parent / Student / Teacher Portal Documents Endpoints
# ------------------------------------------------------------------
@portal_documents_router.get("")
async def get_portal_documents(
    student_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """
    Returns authenticated parent/student's own vault documents, required checklist status,
    and one-click Tenant-Branded PDF download actions. Strict ownership isolation enforced.
    """
    owned_students, owned_staff = await _resolve_portal_owned_scope(db, current_user)
    owned_student_ids = [s["id"] for s in owned_students]

    if student_id is not None and str(student_id) not in set(owned_student_ids):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: requested student does not belong to your account.",
        )

    target_students = (
        [s for s in owned_students if s["id"] == str(student_id)]
        if student_id is not None
        else owned_students
    )
    target_ids = [s["id"] for s in target_students]

    # Fetch documents strictly owned by target_ids (and visible to student/parent or uploaded by user)
    docs: list[dict[str, Any]] = []
    if target_ids:
        doc_rows = (
            await db.execute(
                text(
                    """
                    SELECT vd.*,
                           s.full_name_en AS owner_label_en, s.full_name_ar AS owner_label_ar,
                           s.admission_no AS owner_code
                    FROM vault_documents vd
                    JOIN students s ON s.id = vd.owner_id
                    WHERE vd.owner_type = 'STUDENT'
                      AND vd.owner_id = ANY(CAST(:sids AS uuid[]))
                      AND (vd.visibility IN ('STUDENT_PARENT', 'PUBLIC_VERIFIED') OR vd.uploaded_by = CAST(:uid AS uuid))
                    ORDER BY vd.created_at DESC, vd.version_no DESC
                    """
                ),
                {"sids": target_ids, "uid": current_user.user_id},
            )
        ).mappings().all()
        for r in doc_rows:
            item = _serialize_vault_row(dict(r))
            item["file_url"] = f"/api/v1/portal/documents/{item['id']}/file"
            docs.append(item)

    if owned_staff and student_id is None:
        st_doc_rows = (
            await db.execute(
                text(
                    """
                    SELECT vd.*,
                           u.full_name_en AS owner_label_en, u.full_name_ar AS owner_label_ar,
                           sp.employee_code AS owner_code
                    FROM vault_documents vd
                    JOIN staff_profiles sp ON sp.id = vd.owner_id
                    JOIN users u ON u.id = sp.user_id
                    WHERE vd.owner_type = 'STAFF'
                      AND vd.owner_id = CAST(:spid AS uuid)
                    ORDER BY vd.created_at DESC
                    """
                ),
                {"spid": owned_staff["id"]},
            )
        ).mappings().all()
        for r in st_doc_rows:
            item = _serialize_vault_row(dict(r))
            item["file_url"] = f"/api/v1/portal/documents/{item['id']}/file"
            docs.append(item)

    # Required checklists per student
    checklist_defs = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, stage_or_grade_id::text AS stage_or_grade_id,
                       category, title_en, title_ar, is_mandatory
                FROM document_requirement_checklists
                WHERE target_role = 'STUDENT' AND is_active = TRUE
                ORDER BY is_mandatory DESC, created_at ASC
                """
            )
        )
    ).mappings().all()

    student_checklists: list[dict[str, Any]] = []
    branded_downloads: list[dict[str, Any]] = []

    for st in target_students:
        sid = st["id"]
        st_docs = [d for d in docs if d["owner_type"] == "STUDENT" and d["owner_id"] == sid]
        items_status: list[dict[str, Any]] = []
        mandatory_total = 0
        mandatory_approved = 0
        mandatory_submitted = 0

        for c in checklist_defs:
            if c["stage_or_grade_id"] and c["stage_or_grade_id"] != st.get("grade_id"):
                continue
            matching_docs = [d for d in st_docs if d["category"] == c["category"]]
            latest_doc = matching_docs[0] if matching_docs else None
            if any(d["approval_status"] == "APPROVED" for d in matching_docs):
                item_state = "APPROVED"
                approved_doc = next(d for d in matching_docs if d["approval_status"] == "APPROVED")
                latest_doc = approved_doc
            elif latest_doc:
                item_state = latest_doc["approval_status"]
            else:
                item_state = "MISSING"

            if c["is_mandatory"]:
                mandatory_total += 1
                if item_state == "APPROVED":
                    mandatory_approved += 1
                if item_state in {"APPROVED", "PENDING"}:
                    mandatory_submitted += 1

            items_status.append(
                {
                    "checklist_id": c["id"],
                    "category": c["category"],
                    "title_en": c["title_en"],
                    "title_ar": c["title_ar"],
                    "is_mandatory": bool(c["is_mandatory"]),
                    "status": item_state,
                    "rejection_reason": latest_doc.get("rejection_reason") if latest_doc and item_state == "REJECTED" else None,
                    "latest_document_id": latest_doc["id"] if latest_doc else None,
                    "latest_filename": latest_doc["original_filename"] if latest_doc else None,
                }
            )

        completion_pct = (
            round((mandatory_approved / mandatory_total) * 100.0, 1) if mandatory_total > 0 else 100.0
        )
        submitted_pct = (
            round((mandatory_submitted / mandatory_total) * 100.0, 1) if mandatory_total > 0 else 100.0
        )
        student_checklists.append(
            {
                "student_id": sid,
                "admission_no": st["admission_no"],
                "full_name_en": st["full_name_en"],
                "full_name_ar": st["full_name_ar"],
                "mandatory_total": mandatory_total,
                "mandatory_approved": mandatory_approved,
                "mandatory_submitted": mandatory_submitted,
                "completion_pct": completion_pct,
                "submitted_pct": submitted_pct,
                "items": items_status,
            }
        )

        branded_downloads.append(
            {
                "student_id": sid,
                "admission_no": st["admission_no"],
                "full_name_en": st["full_name_en"],
                "full_name_ar": st["full_name_ar"],
                "actions": [
                    {
                        "key": "ID_CARD",
                        "label_en": "Student ID Card (PDF)",
                        "label_ar": "بطاقة الطالب الرسمية (PDF)",
                        "url": f"/api/v1/portal/documents/pdf/{sid}/id-card",
                    },
                    {
                        "key": "TIMETABLE",
                        "label_en": "Class Timetable (PDF)",
                        "label_ar": "الجدول الدراسي (PDF)",
                        "url": f"/api/v1/portal/documents/pdf/{sid}/timetable",
                    },
                    {
                        "key": "REPORT_CARD",
                        "label_en": "Official Report Card (PDF)",
                        "label_ar": "كشف الدرجات الرسمي (PDF)",
                        "url": f"/api/v1/portal/documents/pdf/{sid}/report-card",
                    },
                    {
                        "key": "TUITION_STATEMENT",
                        "label_en": "Tuition Statement (PDF)",
                        "label_ar": "كشف حساب الرسوم الدراسية (PDF)",
                        "url": f"/api/v1/portal/documents/pdf/{sid}/tuition-statement",
                    },
                    {
                        "key": "RECEIPTS",
                        "label_en": "Payment Receipts Summary (PDF)",
                        "label_ar": "سندات وإيصالات الدفع (PDF)",
                        "url": f"/api/v1/portal/documents/pdf/{sid}/receipts",
                    },
                ],
            }
        )

    return {
        "students": target_students,
        "documents": docs,
        "checklists": student_checklists,
        "branded_downloads": branded_downloads,
    }


@portal_documents_router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_portal_documents(
    files: list[UploadFile] = File(...),
    student_id: UUID = Form(...),
    category: str = Form("OTHER"),
    title: str | None = Form(None),
    parent_doc_id: str | None = Form(None),
    expires_at: str | None = Form(None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """
    Allows authenticated parents/students to upload multiple required documents strictly
    to their own student record(s). Parent A can NEVER upload to Parent B's student.
    """
    owned_students, _ = await _resolve_portal_owned_scope(db, current_user)
    student_rec = next((s for s in owned_students if s["id"] == str(student_id)), None)
    if not student_rec:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: you can only upload documents for your own student account.",
        )

    if not files:
        raise HTTPException(status_code=422, detail="At least one file is required.")
    if len(files) > MAX_PORTAL_UPLOAD_FILES:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum {MAX_PORTAL_UPLOAD_FILES} files allowed per portal upload.",
        )

    cat = (category or "OTHER").strip().upper()
    if cat not in VALID_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Invalid category '{category}'.")

    clean_parent_id = str(UUID(parent_doc_id.strip())) if parent_doc_id and parent_doc_id.strip() else None
    expires_dt = _parse_iso_datetime(expires_at)

    next_version, parent_row = await _resolve_next_version_no(db, parent_doc_id=clean_parent_id)
    if parent_row:
        if parent_row["owner_type"] != "STUDENT" or str(parent_row.get("owner_id") or "") != str(student_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: parent_doc_id does not belong to this student.",
            )

    prepared: list[dict[str, Any]] = []
    total_incoming = 0
    for idx, up in enumerate(files):
        raw = await up.read()
        try:
            display_name, disk_name, mime_type, sha256_hex = validate_vault_file_bytes(
                up.filename or f"portal_doc_{idx + 1}",
                raw,
                up.content_type,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        total_incoming += len(raw)
        doc_title = (
            title.strip()
            if (title and title.strip() and len(files) == 1)
            else (f"{title.strip()} — {Path(display_name).stem}" if title and title.strip() else Path(display_name).stem)
        )[:250]
        prepared.append(
            {
                "raw": raw,
                "display_name": display_name,
                "disk_name": disk_name,
                "mime_type": mime_type,
                "sha256_hex": sha256_hex,
                "title": doc_title,
            }
        )

    await assert_tenant_storage_quota(db, tenant, total_incoming)
    target_dir, url_prefix = resolve_confined_vault_dir(tenant.slug, "STUDENT", str(student_id))
    target_dir.mkdir(parents=True, exist_ok=True)

    written_paths: list[Path] = []
    created_docs: list[dict[str, Any]] = []
    cur_ver = next_version

    try:
        for item in prepared:
            dest_file = (target_dir / item["disk_name"]).resolve()
            if not dest_file.is_relative_to(target_dir):
                raise HTTPException(status_code=400, detail="Storage path escaped confined directory.")
            dest_file.write_bytes(item["raw"])
            written_paths.append(dest_file)

            storage_path = f"{url_prefix}/{item['disk_name']}"
            inserted = (
                await db.execute(
                    text(
                        """
                        INSERT INTO vault_documents (
                            campus_id, academic_year_id, grade_id, section_id,
                            owner_type, owner_id, category, title, original_filename,
                            storage_path, mime_type, size_bytes, sha256_hash,
                            version_no, parent_doc_id, approval_status, expires_at,
                            visibility, uploaded_by
                        )
                        VALUES (
                            CAST(:campus_id AS uuid), CAST(:academic_year_id AS uuid),
                            CAST(:grade_id AS uuid), CAST(:section_id AS uuid),
                            'STUDENT', CAST(:owner_id AS uuid), :category, :title, :original_filename,
                            :storage_path, :mime_type, :size_bytes, :sha256_hash,
                            :version_no, CAST(:parent_doc_id AS uuid), 'PENDING', :expires_at,
                            'STUDENT_PARENT', CAST(:uploaded_by AS uuid)
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "campus_id": student_rec.get("campus_id"),
                        "academic_year_id": student_rec.get("academic_year_id"),
                        "grade_id": student_rec.get("grade_id"),
                        "section_id": student_rec.get("section_id"),
                        "owner_id": str(student_id),
                        "category": cat,
                        "title": item["title"],
                        "original_filename": item["display_name"],
                        "storage_path": storage_path,
                        "mime_type": item["mime_type"],
                        "size_bytes": len(item["raw"]),
                        "sha256_hash": item["sha256_hex"],
                        "version_no": cur_ver,
                        "parent_doc_id": clean_parent_id,
                        "expires_at": expires_dt,
                        "uploaded_by": current_user.user_id,
                    },
                )
            ).mappings().one()
            ser = _serialize_vault_row(dict(inserted))
            ser["file_url"] = f"/api/v1/portal/documents/{ser['id']}/file"
            created_docs.append(ser)
            if clean_parent_id:
                cur_ver += 1

        await db.commit()
    except Exception:
        await db.rollback()
        for wp in written_paths:
            try:
                if wp.is_file():
                    wp.unlink()
            except OSError:
                pass
        raise

    return {
        "uploaded_count": len(created_docs),
        "documents": created_docs,
    }


@portal_documents_router.get("/{doc_id}/file")
async def stream_portal_document_file(
    doc_id: UUID,
    download: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Streams/downloads a student's own vault document with strict portal ownership check."""
    doc = await _load_and_authorize_vault_doc_for_user(
        db, doc_id=doc_id, current_user=current_user, portal_strict=True
    )
    return _build_vault_file_response(tenant, doc, download=download)


@portal_documents_router.get("/pdf/{student_id}/{doc_kind}")
async def download_portal_branded_pdf(
    student_id: UUID,
    doc_kind: Literal["id-card", "timetable", "report-card", "tuition-statement", "receipts"],
    request: Request,
    locale: str | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Generates a QR-verified Tenant-Branded PDF via `pdf_engine.py` for an owned student."""
    owned_students, _ = await _resolve_portal_owned_scope(db, current_user)
    st = next((s for s in owned_students if s["id"] == str(student_id)), None)
    if not st:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: requested student does not belong to your account.",
        )

    eff_locale = (
        locale.strip().lower()
        if locale and locale.strip().lower() in {"ar", "en"}
        else getattr(request.state, "locale", "ar")
    )
    is_ar = eff_locale == "ar"
    student_name = st["full_name_ar"] if is_ar else st["full_name_en"]

    if doc_kind == "id-card":
        rendered = await render_branded_pdf(
            db=db,
            tenant=tenant,
            doc_type="STUDENT_ID_CARD",
            title_en="Official Student Identification Card",
            title_ar="بطاقة الطالب الرسمية",
            locale=eff_locale,
            issued_to=student_name,
            document_no=st["admission_no"],
            entity_id=st["id"],
            campus_id=st.get("campus_id"),
            academic_year_id=st.get("academic_year_id"),
            section_id=st.get("section_id"),
            key_values=[
                ("الرقم الأكاديمي" if is_ar else "Admission No", st["admission_no"]),
                ("اسم الطالب" if is_ar else "Student Name", student_name),
                ("الصف والشعبة" if is_ar else "Grade & Section", f"{st.get('grade_ar' if is_ar else 'grade_en') or '—'} / {st.get('section_ar' if is_ar else 'section_en') or '—'}"),
                ("الفرع" if is_ar else "Campus", st.get("campus_name_ar" if is_ar else "campus_name_en") or "—"),
                ("تاريخ الميلاد" if is_ar else "Date of Birth", str(st.get("date_of_birth") or "—")),
                ("الحالة" if is_ar else "Status", str(st.get("status") or "ACTIVE")),
            ],
            show_accountant_signature=False,
            created_by=current_user.user_id,
        )
    elif doc_kind == "timetable":
        slots: list[dict[str, Any]] = []
        if st.get("section_id"):
            srows = (
                await db.execute(
                    text(
                        """
                        SELECT ts.day_of_week,
                               ROW_NUMBER() OVER (PARTITION BY ts.day_of_week ORDER BY ts.start_time) AS period_number,
                               ts.start_time::text AS start_time, ts.end_time::text AS end_time,
                               COALESCE(ts.room_name, ts.room_code, '—') AS room_name,
                               COALESCE(ts.slot_type, 'LESSON') AS slot_type,
                               sub.name_en AS subject_en, sub.name_ar AS subject_ar
                        FROM timetable_slots ts
                        LEFT JOIN subjects_courses sub ON sub.id = ts.subject_id
                        WHERE ts.section_id = CAST(:sec_id AS uuid)
                        ORDER BY ts.day_of_week, ts.start_time
                        """
                    ),
                    {"sec_id": st["section_id"]},
                )
            ).mappings().all()
            slots = [dict(r) for r in srows]
        day_names_ar = {0: "الأحد", 1: "الإثنين", 2: "الثلاثاء", 3: "الأربعاء", 4: "الخميس", 5: "الجمعة", 6: "السبت"}
        day_names_en = {0: "Sunday", 1: "Monday", 2: "Tuesday", 3: "Wednesday", 4: "Thursday", 5: "Friday", 6: "Saturday"}
        t_rows = [
            [
                (day_names_ar if is_ar else day_names_en).get(int(sl["day_of_week"]), str(sl["day_of_week"])),
                str(sl["period_number"]),
                f"{str(sl['start_time'])[:5]} - {str(sl['end_time'])[:5]}",
                (sl["subject_ar"] if is_ar else sl["subject_en"]) or "—",
                sl["room_name"],
            ]
            for sl in slots
        ] or [["—", "—", "—", "لا توجد حصص مجدولة بعد" if is_ar else "No timetable slots scheduled yet", "—"]]
        rendered = await render_branded_pdf(
            db=db,
            tenant=tenant,
            doc_type="STUDENT_TIMETABLE",
            title_en="Class Weekly Timetable",
            title_ar="الجدول الدراسي الأسبوعي",
            locale=eff_locale,
            issued_to=student_name,
            document_no=f"TT-{st['admission_no']}",
            entity_id=st["id"],
            campus_id=st.get("campus_id"),
            academic_year_id=st.get("academic_year_id"),
            section_id=st.get("section_id"),
            table_columns=(
                ["اليوم", "الحصة", "الوقت", "المادة الدراسية", "القاعة"]
                if is_ar
                else ["Day", "Period", "Time", "Subject", "Room"]
            ),
            table_rows=t_rows,
            show_accountant_signature=False,
            created_by=current_user.user_id,
        )
    elif doc_kind == "report-card":
        term_row = (
            await db.execute(text("SELECT id::text AS id, name_en, name_ar FROM academic_terms ORDER BY start_date DESC LIMIT 1"))
        ).mappings().first()
        table_rows: list[list[Any]] = []
        summary_cards: list[dict[str, str]] = []
        if term_row:
            try:
                rpt = await _compute_student_term_report_data(db, UUID(st["id"]), UUID(term_row["id"]))
                for item in rpt.get("subjects", []):
                    table_rows.append(
                        [
                            item.get("subject_ar" if is_ar else "subject_en") or "—",
                            str(item.get("obtained_marks", 0)),
                            str(item.get("max_marks", 100)),
                            f"{item.get('percentage', 0)}%",
                            str(item.get("grade_letter", "—")),
                        ]
                    )
                summary_cards = [
                    {"label": "النسبة الإجمالية" if is_ar else "Overall %", "value": f"{rpt.get('overall_percentage', 0)}%"},
                    {"label": "التقدير" if is_ar else "Grade", "value": str(rpt.get("overall_grade", "—"))},
                    {"label": "الفصل" if is_ar else "Term", "value": str(term_row["name_ar" if is_ar else "name_en"])},
                ]
            except Exception:
                pass
        if not table_rows:
            table_rows = [["—", "—", "—", "—", "لا توجد درجات منشورة بعد" if is_ar else "No published exam marks yet"]]
        rendered = await render_branded_pdf(
            db=db,
            tenant=tenant,
            doc_type="STUDENT_REPORT_CARD",
            title_en="Official Academic Report Card",
            title_ar="كشف الدرجات الأكاديمي الرسمي",
            locale=eff_locale,
            issued_to=student_name,
            document_no=f"RC-{st['admission_no']}",
            entity_id=st["id"],
            campus_id=st.get("campus_id"),
            academic_year_id=st.get("academic_year_id"),
            section_id=st.get("section_id"),
            summary_cards=summary_cards,
            table_columns=(
                ["المادة", "الدرجة", "العظمى", "النسبة", "التقدير"]
                if is_ar
                else ["Subject", "Marks", "Max", "Percentage", "Grade"]
            ),
            table_rows=table_rows,
            show_accountant_signature=False,
            created_by=current_user.user_id,
        )
    elif doc_kind == "tuition-statement":
        stmt = await _build_student_statement(db, UUID(st["id"]))
        curr = stmt.get("currency_code") or tenant.currency_code or "USD"
        t_rows = [
            [
                str(inv.get("invoice_no") or "—"),
                str(inv.get("status") or "—"),
                f"{float(inv.get('net_amount', 0)):,.2f} {curr}",
                f"{float(inv.get('paid_amount', 0)):,.2f} {curr}",
                str(inv.get("due_date") or "—"),
            ]
            for inv in stmt.get("invoices", [])
        ] or [["—", "—", "0.00", "0.00", "—"]]
        rendered = await render_branded_pdf(
            db=db,
            tenant=tenant,
            doc_type="TUITION_STATEMENT",
            title_en="Official Student Tuition Account Statement",
            title_ar="كشف حساب الرسوم الدراسية الرسمي",
            locale=eff_locale,
            issued_to=student_name,
            document_no=f"STMT-{st['admission_no']}",
            entity_id=st["id"],
            campus_id=st.get("campus_id"),
            academic_year_id=st.get("academic_year_id"),
            section_id=st.get("section_id"),
            summary_cards=[
                {"label": "إجمالي المستحق" if is_ar else "Total Invoiced", "value": f"{float(stmt.get('total_invoiced', 0)):,.2f} {curr}"},
                {"label": "إجمالي المدفوع" if is_ar else "Total Paid", "value": f"{float(stmt.get('total_paid', 0)):,.2f} {curr}"},
                {"label": "الرصيد المتبقي" if is_ar else "Closing Balance", "value": f"{float(stmt.get('closing_ar_balance', 0)):,.2f} {curr}"},
            ],
            table_columns=(
                ["رقم الفاتورة", "الحالة", "الصافي", "المدفوع", "تاريخ الاستحقاق"]
                if is_ar
                else ["Invoice No", "Status", "Net Amount", "Paid", "Due Date"]
            ),
            table_rows=t_rows,
            show_accountant_signature=True,
            created_by=current_user.user_id,
        )
    else:  # receipts
        rc_rows = (
            await db.execute(
                text(
                    """
                    SELECT r.receipt_no, r.payment_method, r.amount::float AS amount,
                           r.currency_code, r.status, r.created_at::date::text AS paid_date,
                           i.invoice_no
                    FROM payment_receipts r
                    JOIN student_invoices i ON i.id = r.invoice_id
                    WHERE i.student_id = CAST(:sid AS uuid)
                    ORDER BY r.created_at DESC
                    LIMIT 50
                    """
                ),
                {"sid": st["id"]},
            )
        ).mappings().all()
        t_rows = [
            [
                str(r["receipt_no"]),
                str(r["invoice_no"]),
                str(r["payment_method"]),
                f"{float(r['amount']):,.2f} {r['currency_code']}",
                str(r["status"]),
                str(r["paid_date"]),
            ]
            for r in rc_rows
        ] or [["—", "—", "—", "0.00", "—", "—"]]
        rendered = await render_branded_pdf(
            db=db,
            tenant=tenant,
            doc_type="PAYMENT_RECEIPTS_SUMMARY",
            title_en="Official Tuition Payment Receipts Summary",
            title_ar="ملخص سندات وإيصالات الدفع الرسمية",
            locale=eff_locale,
            issued_to=student_name,
            document_no=f"RCPT-{st['admission_no']}",
            entity_id=st["id"],
            campus_id=st.get("campus_id"),
            academic_year_id=st.get("academic_year_id"),
            section_id=st.get("section_id"),
            table_columns=(
                ["رقم السند", "الفاتورة", "الطريقة", "المبلغ", "الحالة", "التاريخ"]
                if is_ar
                else ["Receipt No", "Invoice", "Method", "Amount", "Status", "Date"]
            ),
            table_rows=t_rows,
            show_accountant_signature=True,
            created_by=current_user.user_id,
        )

    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{rendered.filename}"',
            "X-Document-SHA256": rendered.sha256_hash,
            "X-Document-Verification-Token": rendered.verification_token or "",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ------------------------------------------------------------------
# 9. Super Admin Global Template Packs (`/api/v1/super-admin/template-packs`)
#    & Tenant Browse / One-Click Apply (`/api/v1/documents/vault/template-packs`)
#    Institution & Sector-Aware Catalog (Zero Cross-Institution Leakage — Phase P1)
# ------------------------------------------------------------------
DEFAULT_PLATFORM_TEMPLATE_PACKS: list[dict[str, Any]] = [
    # ================================================================
    # A. K-12 SCHOOLS & MULTI-CAMPUS EDUCATIONAL GROUPS
    # ================================================================
    {
        "code": "STD_SCHOOL_COA_IFRS",
        "pack_type": "COA",
        "target_institution_types": ["K12_SCHOOL", "MULTI_CAMPUS_GROUP"],
        "target_sectors": None,
        "name_en": "Standard Bilingual K-12 School Chart of Accounts (IFRS)",
        "name_ar": "دليل الحسابات المدرسي الموحد (ثنائي اللغة — IFRS)",
        "description_en": "Ready-to-use K-12 school GL chart covering tuition AR, deferred revenue, payroll, canteen, and fixed assets.",
        "description_ar": "دليل حسابات مدرسي جاهز يشمل ذمم الرسوم والإيرادات المؤجلة والرواتب والمقصف والأصول الثابتة.",
        "payload_json": {
            "accounts": [
                {"code": "1160", "name_en": "School Scholarships Endowment Fund", "name_ar": "صندوق وقف المنح الدراسية", "account_type": "ASSET", "parent_code": "1000"},
                {"code": "4170", "name_en": "Extracurricular & Club Fees Revenue", "name_ar": "إيرادات الأنشطة والنوادي الطلابية", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4180", "name_en": "Exam & Official Transcript Fees", "name_ar": "رسوم الاختبارات والشهادات الرسمية", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "5320", "name_en": "Science & STEM Laboratory Supplies", "name_ar": "مستلزمات مختبرات العلوم والتقنية", "account_type": "EXPENSE", "parent_code": "5000"},
                {"code": "5330", "name_en": "Digital Learning & Software Subscriptions", "name_ar": "اشتراكات التعليم الإلكتروني والبرمجيات", "account_type": "EXPENSE", "parent_code": "5000"},
            ]
        },
    },
    {
        "code": "STD_K12_TUITION_FEES",
        "pack_type": "FEE_STRUCTURES",
        "target_institution_types": ["K12_SCHOOL", "MULTI_CAMPUS_GROUP"],
        "target_sectors": None,
        "name_en": "Standard K-12 Tuition, Registration & Transport Fee Pack",
        "name_ar": "حزمة هياكل الرسوم الدراسية والتسجيل والنقل الموحدة",
        "description_en": "One-click baseline fee items (Annual Tuition, Registration, Books & Uniforms, Two-Way Bus Transport).",
        "description_ar": "بنود رسوم أساسية جاهزة للتطبيق الفوري (الرسوم الدراسية السنوية، التسجيل، الكتب والزي، النقل المدرسي).",
        "payload_json": {
            "fee_items": [
                {"fee_category": "REGISTRATION", "name_en": "Annual Registration & Enrollment Fee", "name_ar": "رسوم التسجيل والقبول السنوية", "amount": 100.0, "is_mandatory": True, "is_deferred_revenue": False, "recognition_months": 1},
                {"fee_category": "TUITION", "name_en": "Annual Standard Tuition Fee", "name_ar": "الرسوم الدراسية السنوية الأساسية", "amount": 1200.0, "is_mandatory": True, "is_deferred_revenue": True, "recognition_months": 10},
                {"fee_category": "BOOKS", "name_en": "Textbooks & Digital Curriculum Bundle", "name_ar": "حزمة الكتب والمناهج الرقمية", "amount": 150.0, "is_mandatory": True, "is_deferred_revenue": False, "recognition_months": 1},
                {"fee_category": "TRANSPORT", "name_en": "Round-Trip School Bus Subscription", "name_ar": "اشتراك النقل المدرسي (ذهاب وعودة)", "amount": 300.0, "is_mandatory": False, "is_deferred_revenue": True, "recognition_months": 10},
            ]
        },
    },
    {
        "code": "STD_DOCUMENT_CHECKLISTS",
        "pack_type": "CHECKLISTS",
        "target_institution_types": ["K12_SCHOOL", "MULTI_CAMPUS_GROUP"],
        "target_sectors": None,
        "name_en": "Official Ministry & School Compliance Document Checklists",
        "name_ar": "قوائم الوثائق الرسمية الإلزامية للطلاب والقبول والموظفين",
        "description_en": "Complete student, admissions, and HR required document checklist definitions for compliance auditing.",
        "description_ar": "قائمة شاملة بالوثائق المطلوبة للطلاب والقبول والموظفين لمتابعة نسبة الاكتمال والتدقيق.",
        "payload_json": {
            "checklists": [
                {"target_role": "STUDENT", "category": "BIRTH_CERT", "title_en": "Birth Certificate", "title_ar": "شهادة الميلاد", "is_mandatory": True},
                {"target_role": "STUDENT", "category": "ID_PASSPORT", "title_en": "Student National ID / Passport", "title_ar": "الهوية الوطنية أو جواز السفر للطالب", "is_mandatory": True},
                {"target_role": "STUDENT", "category": "OTHER", "title_en": "Personal Passport Photo", "title_ar": "صورة شخصية حديثة", "is_mandatory": True},
                {"target_role": "STUDENT", "category": "MEDICAL", "title_en": "Immunization & Health Clearance", "title_ar": "بطاقة التطعيم والخلو الطبي", "is_mandatory": True},
                {"target_role": "ADMISSION", "category": "TRANSCRIPT", "title_en": "Previous Academic Transcript", "title_ar": "الشهادة المدرسية السابقة", "is_mandatory": True},
                {"target_role": "STAFF", "category": "ID_PASSPORT", "title_en": "National ID / Passport Copy", "title_ar": "صورة البطاقة الشخصية / جواز السفر", "is_mandatory": True},
                {"target_role": "STAFF", "category": "CERTIFICATE", "title_en": "University Degree & Teaching License", "title_ar": "الشهادة الجامعية ورخصة التدريس", "is_mandatory": True},
                {"target_role": "STAFF", "category": "CONTRACT", "title_en": "Signed Employment Contract", "title_ar": "عقد العمل الموقع", "is_mandatory": True},
            ]
        },
    },
    {
        "code": "STD_OFFICIAL_CERT_LAYOUTS",
        "pack_type": "CERT_LAYOUTS",
        "target_institution_types": ["K12_SCHOOL", "MULTI_CAMPUS_GROUP"],
        "target_sectors": None,
        "name_en": "Official Bilingual School Certificate & Branded Print Layout Pack",
        "name_ar": "حزمة قوالب الشهادات المدرسية والطباعة الرسمية الموثقة برمز QR",
        "description_en": "Pre-configured bilingual A4 print branding defaults (Principal & Accountant signatory titles, MOE license format, QR verification footer).",
        "description_ar": "إعدادات طباعة رسمية ثنائية اللغة بمقاس A4 تشمل ألقاب التوقيع وترخيص وزارة التربية وتذييل التوثيق الإلكتروني برمز QR.",
        "payload_json": {
            "document_branding": {
                "principal_title_en": "School Principal / Academic Director",
                "principal_title_ar": "مدير المدرسة / المدير الأكاديمي",
                "accountant_title_en": "Chief Financial Accountant",
                "accountant_title_ar": "المحاسب المالي الرئيسي",
                "license_ministry_no": "MOE-2026-441",
                "footer_note_en": "This official document is electronically generated and verifiable via the embedded QR code.",
                "footer_note_ar": "هذه الوثيقة رسمية وصادرة إلكترونياً ويمكن التحقق من صحتها عبر مسح رمز QR المرفق.",
                "watermark_enabled": True,
                "paper_size": "A4",
            }
        },
    },

    # ================================================================
    # B. COLLEGES & UNIVERSITIES (HIGHER EDUCATION — PRIVATE / PUBLIC / NON-PROFIT)
    # ================================================================
    {
        "code": "UNI_COA_IFRS",
        "pack_type": "COA",
        "target_institution_types": ["COLLEGE_UNIVERSITY"],
        "target_sectors": ["PRIVATE"],
        "name_en": "Unified University Chart of Accounts (IFRS — Credit Hours, Labs, Research & Teams)",
        "name_ar": "الدليل المحاسبي الجامعي الموحد (IFRS — الساعات المعتمدة والمختبرات والبحث العلمي وتدريب المؤسسات)",
        "description_en": "Higher-education IFRS GL chart covering credit-hour tuition, labs, scientific research, university housing, zakat/taxes, end-of-service indemnity, and corporate training revenue (4130).",
        "description_ar": "الدليل المحاسبي الجامعي الموحد (رسوم الساعات المعتمدة، المختبرات، البحث العلمي، السكن الجامعي، الزكاة والضرائب، تعويضات نهاية الخدمة، إيرادات تدريب المؤسسات 4130).",
        "payload_json": {
            "accounts": [
                {"code": "4110", "name_en": "Credit-Hour Tuition Revenue", "name_ar": "إيرادات رسوم الساعات المعتمدة", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4120", "name_en": "University Laboratories & Applied Fees", "name_ar": "إيرادات المختبرات والرسوم التطبيقية", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4130", "name_en": "Corporate Training & For Teams Revenue", "name_ar": "إيرادات تدريب المؤسسات وتراخيص الفرق", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4140", "name_en": "University Dormitory & Housing Revenue", "name_ar": "إيرادات السكن الجامعي", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4150", "name_en": "Scientific Research & Consultations Revenue", "name_ar": "إيرادات البحث العلمي والاستشارات", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "2210", "name_en": "Zakat & Tax Payable", "name_ar": "مخصص الزكاة والضرائب المستحقة", "account_type": "LIABILITY", "parent_code": "2000"},
                {"code": "2220", "name_en": "End-of-Service Indemnity Provision", "name_ar": "مخصص تعويضات نهاية الخدمة", "account_type": "LIABILITY", "parent_code": "2000"},
                {"code": "5340", "name_en": "Scientific Research & Academic Publishing", "name_ar": "مصروفات البحث العلمي والنشر الأكاديمي", "account_type": "EXPENSE", "parent_code": "5000"},
                {"code": "5350", "name_en": "University Laboratory Equipment & Supplies", "name_ar": "مستلزمات وتجهيزات المختبرات الجامعية", "account_type": "EXPENSE", "parent_code": "5000"},
                {"code": "5360", "name_en": "University Dormitory Operations", "name_ar": "مصروفات تشغيل السكن الجامعي", "account_type": "EXPENSE", "parent_code": "5000"},
            ]
        },
    },
    {
        "code": "UNI_COA_IPSAS",
        "pack_type": "COA",
        "target_institution_types": ["COLLEGE_UNIVERSITY"],
        "target_sectors": ["PUBLIC"],
        "name_en": "Public University Chart of Accounts (IPSAS — Appropriations, Research & Labs)",
        "name_ar": "الدليل المحاسبي الجامعي للقطاع العام (IPSAS — المخصصات الحكومية والساعات والمختبرات والبحث العلمي)",
        "description_en": "IPSAS public university GL chart covering ministry appropriations (4115), statutory credit hours, research grants, labs, dormitories, end-of-service indemnity, and corporate training (4130).",
        "description_ar": "دليل محاسبي جامعي وفق IPSAS يشمل المخصصات الحكومية، رسوم الساعات المعتمدة، المختبرات، البحث العلمي، السكن الجامعي، تعويضات نهاية الخدمة، وإيرادات تدريب المؤسسات 4130.",
        "payload_json": {
            "accounts": [
                {"code": "4115", "name_en": "Higher Education Government Appropriations", "name_ar": "المخصصات والمنح الحكومية للتعليم العالي", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4110", "name_en": "Credit-Hour & Parallel Program Revenue", "name_ar": "إيرادات الساعات المعتمدة والتعليم الموازي", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4120", "name_en": "University Laboratories & Applied Fees", "name_ar": "إيرادات المختبرات والرسوم التطبيقية", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4130", "name_en": "Corporate Training & For Teams Revenue", "name_ar": "إيرادات تدريب المؤسسات وتراخيص الفرق", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4140", "name_en": "University Dormitory & Housing Revenue", "name_ar": "إيرادات السكن الجامعي", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4150", "name_en": "Scientific Research Grants & Consultations", "name_ar": "منح وإيرادات البحث العلمي والاستشارات", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "2220", "name_en": "End-of-Service Indemnity Provision", "name_ar": "مخصص تعويضات نهاية الخدمة", "account_type": "LIABILITY", "parent_code": "2000"},
                {"code": "5340", "name_en": "Scientific Research & Academic Publishing", "name_ar": "مصروفات البحث العلمي والنشر الأكاديمي", "account_type": "EXPENSE", "parent_code": "5000"},
                {"code": "5350", "name_en": "University Laboratory Equipment & Supplies", "name_ar": "مستلزمات وتجهيزات المختبرات الجامعية", "account_type": "EXPENSE", "parent_code": "5000"},
                {"code": "5360", "name_en": "University Dormitory Operations", "name_ar": "مصروفات تشغيل السكن الجامعي", "account_type": "EXPENSE", "parent_code": "5000"},
            ]
        },
    },
    {
        "code": "UNI_COA_NONPROFIT",
        "pack_type": "COA",
        "target_institution_types": ["COLLEGE_UNIVERSITY"],
        "target_sectors": ["NON_PROFIT"],
        "name_en": "Non-Profit & Endowment University Chart of Accounts (Fund Accounting)",
        "name_ar": "الدليل المحاسبي الجامعي الوقفي والخيري (الأوقاف والمنح والساعات المعتمدة والبحث العلمي)",
        "description_en": "Non-profit university fund GL chart covering endowment balances (3115), donor-sponsored scholarships (4125), credit hours, labs, research, housing, and corporate training (4130).",
        "description_ar": "دليل محاسبي جامعي للصناديق الوقفية والمنح يشمل الأوقاف والرسوم المكفولة والساعات المعتمدة والمختبرات والبحث العلمي والسكن الجامعي وإيرادات تدريب المؤسسات 4130.",
        "payload_json": {
            "accounts": [
                {"code": "3115", "name_en": "University Endowment & Restricted Funds", "name_ar": "الأوقاف الجامعية وأرصدة الصناديق المقيدة", "account_type": "EQUITY", "parent_code": "3000"},
                {"code": "4125", "name_en": "Donor-Sponsored University Scholarships", "name_ar": "المنح الجامعية الممولة من المانحين", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4110", "name_en": "Credit-Hour Tuition Revenue", "name_ar": "إيرادات رسوم الساعات المعتمدة", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4120", "name_en": "University Laboratories & Applied Fees", "name_ar": "إيرادات المختبرات والرسوم التطبيقية", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4130", "name_en": "Corporate Training & For Teams Revenue", "name_ar": "إيرادات تدريب المؤسسات وتراخيص الفرق", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4140", "name_en": "University Dormitory & Housing Revenue", "name_ar": "إيرادات السكن الجامعي", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4150", "name_en": "Scientific Research Grants & Consultations", "name_ar": "إيرادات ومنح البحث العلمي", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "2220", "name_en": "End-of-Service Indemnity Provision", "name_ar": "مخصص تعويضات نهاية الخدمة", "account_type": "LIABILITY", "parent_code": "2000"},
                {"code": "5340", "name_en": "Scientific Research & Academic Publishing", "name_ar": "مصروفات البحث العلمي والنشر الأكاديمي", "account_type": "EXPENSE", "parent_code": "5000"},
                {"code": "5350", "name_en": "University Laboratory Equipment & Supplies", "name_ar": "مستلزمات وتجهيزات المختبرات الجامعية", "account_type": "EXPENSE", "parent_code": "5000"},
            ]
        },
    },
    {
        "code": "UNI_CREDIT_FEE_STRUCTURES",
        "pack_type": "FEE_STRUCTURES",
        "target_institution_types": ["COLLEGE_UNIVERSITY"],
        "target_sectors": None,
        "name_en": "University Credit-Hour, Lab & Semester Registration Fee Pack",
        "name_ar": "حزمة هياكل الرسوم الجامعية والساعات المعتمدة والمختبرات والتسجيل الفصلي",
        "description_en": "Auto-generates credit-hour tuition fee structures linked to active University Programs plus semester registration, lab, and academic library fees.",
        "description_ar": "توليد فوري لهياكل رسوم الساعات المعتمدة المرتبطة ببرامج وتخصصات الجامعة النشطة مع رسوم التسجيل الفصلي والمختبرات والمراجع الجامعية.",
        "payload_json": {
            "link_to_active_programs": True,
            "program_level_types": ["UNIVERSITY_PROGRAM", "COLLEGE_PROGRAM"],
            "per_program_fee_template": {
                "fee_category": "TUITION",
                "default_credit_hours": 15,
                "rate_per_credit": 65.0,
                "name_en_template": "{program_name_en} — Semester Credit-Hour Tuition ({credits} Cr)",
                "name_ar_template": "رسوم الساعات المعتمدة الفصلية — {program_name_ar} ({credits} ساعة)",
                "is_mandatory": True,
                "is_deferred_revenue": True,
                "recognition_months": 4,
            },
            "fee_items": [
                {"fee_category": "REGISTRATION", "name_en": "Semester Registration & Academic Advising Fee", "name_ar": "رسوم التسجيل الفصلي والإرشاد الأكاديمي", "amount": 120.0, "is_mandatory": True, "is_deferred_revenue": False, "recognition_months": 1},
                {"fee_category": "ACTIVITY", "name_en": "University Laboratories & Applied Facilities Fee", "name_ar": "رسوم المختبرات والتجهيزات التطبيقية الجامعية", "amount": 95.0, "is_mandatory": True, "is_deferred_revenue": False, "recognition_months": 4},
                {"fee_category": "BOOKS", "name_en": "Academic References & Digital Library Access", "name_ar": "رسوم المراجع العلمية والمكتبة الرقمية الجامعية", "amount": 60.0, "is_mandatory": False, "is_deferred_revenue": False, "recognition_months": 4},
            ],
        },
    },
    {
        "code": "UNI_ADMISSION_DOC_CHECKLISTS",
        "pack_type": "CHECKLISTS",
        "target_institution_types": ["COLLEGE_UNIVERSITY"],
        "target_sectors": None,
        "name_en": "University Admissions, Student Affairs & Faculty Document Checklists",
        "name_ar": "قوائم وثائق القبول والتنسيق الجامعي وشؤون الطلاب وأعضاء هيئة التدريس",
        "description_en": "Higher-education compliance checklists: original high school certificate, national ID, medical fitness, degree equivalency, and faculty academic credentials.",
        "description_ar": "قوائم الوثائق الجامعية الإلزامية (استمارة الثانوية الأصلية، البطاقة الشخصية، الفحص الطبي، معادلة الشهادات، ومؤهلات أعضاء هيئة التدريس).",
        "payload_json": {
            "checklists": [
                {"target_role": "ADMISSION", "category": "TRANSCRIPT", "title_en": "Original High School Certificate (Thanawiya)", "title_ar": "استمارة الثانوية العامة الأصلية", "is_mandatory": True},
                {"target_role": "ADMISSION", "category": "CERTIFICATE", "title_en": "Foreign Certificate Equivalency (MOHE)", "title_ar": "معادلة الشهادات الأجنبية (وزارة التعليم العالي)", "is_mandatory": False},
                {"target_role": "STUDENT", "category": "ID_PASSPORT", "title_en": "National ID Card or Valid Passport", "title_ar": "البطاقة الشخصية أو جواز السفر", "is_mandatory": True},
                {"target_role": "STUDENT", "category": "MEDICAL", "title_en": "University Medical Fitness Clearance", "title_ar": "شهادة الفحص الطبي والخلو من الأمراض", "is_mandatory": True},
                {"target_role": "STUDENT", "category": "OTHER", "title_en": "Recent Personal Photographs (4x6)", "title_ar": "صور شخصية حديثة (4×6)", "is_mandatory": True},
                {"target_role": "STAFF", "category": "ID_PASSPORT", "title_en": "Faculty National ID / Passport Copy", "title_ar": "البطاقة الشخصية أو جواز السفر لعضو هيئة التدريس", "is_mandatory": True},
                {"target_role": "STAFF", "category": "CERTIFICATE", "title_en": "PhD / Master's Degree & Academic Rank Decree", "title_ar": "شهادة الدكتوراه أو الماجستير وقرار الترقية الأكاديمية", "is_mandatory": True},
                {"target_role": "STAFF", "category": "CONTRACT", "title_en": "Signed Academic Appointment Contract", "title_ar": "عقد التعيين الأكاديمي الموقع", "is_mandatory": True},
            ]
        },
    },
    {
        "code": "UNI_OFFICIAL_CERT_LAYOUTS",
        "pack_type": "CERT_LAYOUTS",
        "target_institution_types": ["COLLEGE_UNIVERSITY"],
        "target_sectors": None,
        "name_en": "Official University Transcripts, Degrees & Enrollment Certificates (QR / MOHE)",
        "name_ar": "حزمة قوالب الشهادات الجامعية وكشوف الدرجات وإفادات القيد الموثقة برمز QR",
        "description_en": "Higher-education A4 print branding defaults with University President / Registrar signatory titles, MOHE license placeholder (MOHE-2026-441), and QR verification footer.",
        "description_ar": "قوالب طباعة جامعية رسمية بمقاس A4 تتضمن ألقاب رئيس الجامعة وعميد القبول والتسجيل وترخيص التعليم العالي (MOHE-2026-441) وتذييل التوثيق برمز QR.",
        "payload_json": {
            "document_branding": {
                "principal_title_en": "University President / Dean of Admissions & Registration",
                "principal_title_ar": "رئيس الجامعة / عميد القبول والتسجيل",
                "accountant_title_en": "Director of Financial Affairs",
                "accountant_title_ar": "المدير المالي / المحاسب الرئيسي",
                "license_ministry_no": "MOHE-2026-441",
                "footer_note_en": "This official university document is electronically generated and verifiable via the embedded QR code.",
                "footer_note_ar": "هذه الوثيقة الجامعية الرسمية صادرة إلكترونياً ويمكن التحقق من صحتها عبر مسح رمز QR المرفق.",
                "watermark_enabled": True,
                "paper_size": "A4",
            }
        },
    },

    # ================================================================
    # C. TRAINING & VOCATIONAL INSTITUTES (TVET / LANGUAGE / BOOTCAMPS)
    # ================================================================
    {
        "code": "INST_COA_IFRS",
        "pack_type": "COA",
        "target_institution_types": ["TRAINING_INSTITUTE"],
        "target_sectors": None,
        "name_en": "Training & Vocational Institute Chart of Accounts (IFRS)",
        "name_ar": "الدليل المحاسبي للمعاهد التدريبية والمهنية (IFRS)",
        "description_en": "Training institute GL chart covering cohort course fees, corporate For Teams training contracts (4130), certification exams, and lab equipment.",
        "description_ar": "دليل محاسبي متخصص للمعاهد يشمل إيرادات الدورات والدفعات، عقود تدريب المؤسسات (4130)، رسوم الاختبارات والشهادات المهنية، ومستلزمات المعامل.",
        "payload_json": {
            "accounts": [
                {"code": "4110", "name_en": "Cohort & Course Training Revenue", "name_ar": "إيرادات الدورات والبرامج التدريبية", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4130", "name_en": "Corporate Training & For Teams Revenue", "name_ar": "إيرادات تدريب المؤسسات وتراخيص الفرق", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4180", "name_en": "Placement Tests & Professional Certification Fees", "name_ar": "رسوم اختبارات تحديد المستوى والشهادات المهنية", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "5320", "name_en": "Training Labs & Workshop Consumables", "name_ar": "مستلزمات معامل التدريب وورش العمل", "account_type": "EXPENSE", "parent_code": "5000"},
                {"code": "5330", "name_en": "LMS & Testing Platform Subscriptions", "name_ar": "اشتراكات منصات التدريب والاختبارات الرقمية", "account_type": "EXPENSE", "parent_code": "5000"},
            ]
        },
    },
    {
        "code": "INST_COHORT_FEE_STRUCTURES",
        "pack_type": "FEE_STRUCTURES",
        "target_institution_types": ["TRAINING_INSTITUTE"],
        "target_sectors": None,
        "name_en": "Training Cohort, Course & Certification Fee Pack",
        "name_ar": "حزمة رسوم الدورات والدفعات التدريبية والاختبارات المهنية",
        "description_en": "Starter fee structures linked to active Training Programs plus placement testing, training kits, and certification exam fees.",
        "description_ar": "هياكل رسوم جاهزة للدورات التدريبية النشطة مع رسوم اختبار تحديد المستوى والحقائب التدريبية وإصدار الشهادات.",
        "payload_json": {
            "link_to_active_programs": True,
            "program_level_types": ["TRAINING_PROGRAM"],
            "per_program_fee_template": {
                "fee_category": "TUITION",
                "default_credit_hours": 1,
                "rate_per_credit": 250.0,
                "name_en_template": "{program_name_en} — Cohort Course Fee",
                "name_ar_template": "رسوم الدورة التدريبية — {program_name_ar}",
                "is_mandatory": True,
                "is_deferred_revenue": True,
                "recognition_months": 3,
            },
            "fee_items": [
                {"fee_category": "REGISTRATION", "name_en": "Placement Test & Cohort Enrollment Fee", "name_ar": "رسوم اختبار تحديد المستوى والتسجيل بالدفعة", "amount": 25.0, "is_mandatory": True, "is_deferred_revenue": False, "recognition_months": 1},
                {"fee_category": "BOOKS", "name_en": "Training Manual & Digital Lab Kit", "name_ar": "الحقيبة التدريبية والوصول للمعمل الرقمي", "amount": 40.0, "is_mandatory": False, "is_deferred_revenue": False, "recognition_months": 1},
                {"fee_category": "ACTIVITY", "name_en": "Accredited Certification Exam Fee", "name_ar": "رسوم اختبار الشهادة المهنية المعتمدة", "amount": 50.0, "is_mandatory": False, "is_deferred_revenue": False, "recognition_months": 1},
            ],
        },
    },
    {
        "code": "INST_TRAINEE_CHECKLISTS",
        "pack_type": "CHECKLISTS",
        "target_institution_types": ["TRAINING_INSTITUTE"],
        "target_sectors": None,
        "name_en": "Trainee Enrollment & Certified Trainer Compliance Checklists",
        "name_ar": "قوائم وثائق المتدربين والمدربين المعتمدين بالمعهد",
        "description_en": "Required compliance documents for trainees, corporate sponsored learners, and accredited trainers.",
        "description_ar": "قائمة الوثائق المطلوبة لتسجيل المتدربين واعتماد المدربين المهنيين في المعهد.",
        "payload_json": {
            "checklists": [
                {"target_role": "STUDENT", "category": "ID_PASSPORT", "title_en": "Trainee National ID / Passport", "title_ar": "البطاقة الشخصية أو جواز السفر للمتدرب", "is_mandatory": True},
                {"target_role": "ADMISSION", "category": "CERTIFICATE", "title_en": "Prior Qualification / Prerequisite Certificate", "title_ar": "المؤهل السابق أو شهادة المتطلب القبلي", "is_mandatory": False},
                {"target_role": "STUDENT", "category": "OTHER", "title_en": "Personal Photo for Certificate & ID", "title_ar": "صورة شخصية لإصدار الشهادة والبطاقة", "is_mandatory": True},
                {"target_role": "STAFF", "category": "CERTIFICATE", "title_en": "Certified Trainer License (TOT / TVET)", "title_ar": "شهادة اعتماد مدرب محترف (TOT / TVET)", "is_mandatory": True},
                {"target_role": "STAFF", "category": "CONTRACT", "title_en": "Signed Training Delivery Contract", "title_ar": "عقد التدريب الموقع", "is_mandatory": True},
            ]
        },
    },
    {
        "code": "INST_CERT_LAYOUTS",
        "pack_type": "CERT_LAYOUTS",
        "target_institution_types": ["TRAINING_INSTITUTE"],
        "target_sectors": None,
        "name_en": "Official Training & TVET Verified Certificate Layouts (QR)",
        "name_ar": "حزمة قوالب الشهادات التدريبية والمهنية الموثقة برمز QR",
        "description_en": "Bilingual A4 training certificate defaults with Institute Director signatory, TVET license format (TVET-2026-441), and QR verification.",
        "description_ar": "قوالب طباعة رسمية للشهادات التدريبية تشمل مسمى مدير المعهد وترخيص التدريب المهني (TVET-2026-441) والتحقق عبر رمز QR.",
        "payload_json": {
            "document_branding": {
                "principal_title_en": "Institute Director / Head of Training",
                "principal_title_ar": "مدير المعهد / مدير التدريب",
                "accountant_title_en": "Financial Controller",
                "accountant_title_ar": "المدير المالي والمحاسب",
                "license_ministry_no": "TVET-2026-441",
                "footer_note_en": "Verified professional training certificate issued electronically and verifiable via QR code.",
                "footer_note_ar": "شهادة تدريبية مهنية موثقة صادرة إلكترونياً ويمكن التحقق منها عبر مسح رمز QR المرفق.",
                "watermark_enabled": True,
                "paper_size": "A4",
            }
        },
    },

    # ================================================================
    # D. KINDERGARTEN & NURSERY (EARLY CHILDHOOD)
    # ================================================================
    {
        "code": "KG_COA_IFRS",
        "pack_type": "COA",
        "target_institution_types": ["KINDERGARTEN_NURSERY"],
        "target_sectors": None,
        "name_en": "Kindergarten & Nursery Chart of Accounts (IFRS)",
        "name_ar": "الدليل المحاسبي لرياض الأطفال والحضانات (IFRS)",
        "description_en": "Early childhood GL chart covering monthly care subscriptions, nutrition & meals, Montessori play kits, and child health & safety.",
        "description_ar": "دليل محاسبي لرياض الأطفال يشمل الاشتراكات الشهرية، الوجبات والتغذية، الألعاب والوسائل التعليمية، ومستلزمات السلامة والرعاية.",
        "payload_json": {
            "accounts": [
                {"code": "4110", "name_en": "Monthly Care & Kindergarten Subscriptions", "name_ar": "إيرادات الاشتراكات الشهرية للروضة والحضانة", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "4170", "name_en": "Child Nutrition & Meals Plan Revenue", "name_ar": "إيرادات برامج التغذية والوجبات الصحية", "account_type": "REVENUE", "parent_code": "4000"},
                {"code": "5320", "name_en": "Montessori Toys & Early Learning Supplies", "name_ar": "مستلزمات الأنشطة والألعاب التعليمية", "account_type": "EXPENSE", "parent_code": "5000"},
                {"code": "5330", "name_en": "Child Safety, Hygiene & Clinic Supplies", "name_ar": "مستلزمات السلامة والنظافة والعيادة", "account_type": "EXPENSE", "parent_code": "5000"},
            ]
        },
    },
    {
        "code": "KG_MONTHLY_CARE_FEES",
        "pack_type": "FEE_STRUCTURES",
        "target_institution_types": ["KINDERGARTEN_NURSERY"],
        "target_sectors": None,
        "name_en": "Kindergarten Monthly Care, Nutrition & Activity Fee Pack",
        "name_ar": "حزمة رسوم الاشتراكات الشهرية والرعاية اليومية للروضة",
        "description_en": "Monthly childcare subscription, enrollment kit, nutrition & activities, and optional nursery transport.",
        "description_ar": "بنود رسوم جاهزة للروضة والحضانة (الاشتراك الشهري للرعاية، التسجيل، التغذية والأنشطة، والنقل الآمن).",
        "payload_json": {
            "fee_items": [
                {"fee_category": "REGISTRATION", "name_en": "Child Enrollment & Care Starter Kit", "name_ar": "رسوم التسجيل وحقيبة الطفل الترحيبية", "amount": 50.0, "is_mandatory": True, "is_deferred_revenue": False, "recognition_months": 1},
                {"fee_category": "TUITION", "name_en": "Monthly Kindergarten Care Subscription", "name_ar": "الاشتراك الشهري للروضة والرعاية اليومية", "amount": 120.0, "is_mandatory": True, "is_deferred_revenue": False, "recognition_months": 1},
                {"fee_category": "ACTIVITY", "name_en": "Healthy Meals & Montessori Activities Plan", "name_ar": "باقة الوجبات الصحية والأنشطة التعليمية", "amount": 35.0, "is_mandatory": False, "is_deferred_revenue": False, "recognition_months": 1},
                {"fee_category": "TRANSPORT", "name_en": "Monthly Nursery Safe Bus Service", "name_ar": "اشتراك النقل الآمن الشهري للروضة", "amount": 40.0, "is_mandatory": False, "is_deferred_revenue": False, "recognition_months": 1},
            ]
        },
    },
    {
        "code": "KG_CHILD_SAFETY_CHECKLISTS",
        "pack_type": "CHECKLISTS",
        "target_institution_types": ["KINDERGARTEN_NURSERY"],
        "target_sectors": None,
        "name_en": "Child Safety, Immunization & Authorized Pickup Checklists",
        "name_ar": "قوائم وثائق سلامة الطفل والتطعيم والمخولين بالاستلام ومربيات الروضة",
        "description_en": "Essential early-childhood documents: birth certificate, vaccination card, allergy/medical form, authorized pickup guardian IDs, and educator certificates.",
        "description_ar": "الوثائق الإلزامية للروضة: شهادة الميلاد، كرت التطعيم، نموذج الحساسية والصحة، هويات المخولين بالاستلام، ومؤهلات المربيات.",
        "payload_json": {
            "checklists": [
                {"target_role": "STUDENT", "category": "BIRTH_CERT", "title_en": "Child Birth Certificate", "title_ar": "شهادة ميلاد الطفل", "is_mandatory": True},
                {"target_role": "STUDENT", "category": "MEDICAL", "title_en": "Immunization Card & Allergy Medical Form", "title_ar": "بطاقة التطعيم ونموذج الحساسية والصحة", "is_mandatory": True},
                {"target_role": "STUDENT", "category": "ID_PASSPORT", "title_en": "Authorized Pickup Guardians ID Copies", "title_ar": "صور هويات ولي الأمر والمخولين بالاستلام", "is_mandatory": True},
                {"target_role": "ADMISSION", "category": "OTHER", "title_en": "Child Recent Passport Photos", "title_ar": "صور شخصية حديثة للطفل", "is_mandatory": True},
                {"target_role": "STAFF", "category": "CERTIFICATE", "title_en": "Early Childhood Educator & First-Aid Certificate", "title_ar": "شهادة تربية الطفولة المبكرة والإسعافات الأولية", "is_mandatory": True},
                {"target_role": "STAFF", "category": "MEDICAL", "title_en": "Educator Health Fitness Clearance", "title_ar": "شهادة الخلو الطبي للمربية", "is_mandatory": True},
            ]
        },
    },
    {
        "code": "KG_CERT_LAYOUTS",
        "pack_type": "CERT_LAYOUTS",
        "target_institution_types": ["KINDERGARTEN_NURSERY"],
        "target_sectors": None,
        "name_en": "Kindergarten Graduation & Care Report Print Layouts (QR)",
        "name_ar": "حزمة قوالب شهادات التمهيدي وتقارير الرعاية الموثقة برمز QR",
        "description_en": "Bilingual A4 print branding tailored for Kindergarten Principal & Care Supervisor with QR verification.",
        "description_ar": "إعدادات طباعة رسمية لرياض الأطفال تشمل مسمى مديرة الروضة ومشرفة الرعاية والتحقق عبر رمز QR.",
        "payload_json": {
            "document_branding": {
                "principal_title_en": "Kindergarten Principal / Care Director",
                "principal_title_ar": "مديرة الروضة / مشرفة الرعاية",
                "accountant_title_en": "Administrative Accountant",
                "accountant_title_ar": "المحاسب الإداري",
                "license_ministry_no": "MOE-KG-2026-441",
                "footer_note_en": "Issued officially by the Kindergarten Administration and verifiable via the embedded QR code.",
                "footer_note_ar": "صادرة رسمياً من إدارة الروضة ويمكن التحقق من صحتها عبر مسح رمز QR المرفق.",
                "watermark_enabled": True,
                "paper_size": "A4",
            }
        },
    },
]


def _normalize_target_list(values: Any, *, kind: Literal["inst", "sector"]) -> list[str] | None:
    if values is None:
        return None
    if isinstance(values, str):
        try:
            values = json.loads(values)
        except Exception:
            values = [values]
    if not isinstance(values, (list, tuple, set)):
        return None
    out: list[str] = []
    for raw in values:
        if not raw:
            continue
        try:
            norm = (
                normalize_institution_type(str(raw))
                if kind == "inst"
                else normalize_sector_type(str(raw))
            )
        except HTTPException:
            continue
        if norm not in out:
            out.append(norm)
    return out or None


def _pack_matches_tenant(
    pack_row: dict[str, Any],
    institution_type: str | None,
    sector_type: str | None,
) -> bool:
    """Strict (institution_type, sector_type) compatibility guard — prevents cross-institution leakage."""
    norm_inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    norm_sec = normalize_sector_type(sector_type or "PRIVATE")

    allowed_insts = _normalize_target_list(pack_row.get("target_institution_types"), kind="inst")
    if allowed_insts is not None and norm_inst not in allowed_insts:
        return False

    allowed_secs = _normalize_target_list(pack_row.get("target_sectors"), kind="sector")
    if allowed_secs is not None and norm_sec not in allowed_secs:
        return False

    return True


async def _ensure_platform_template_packs_table(ctrl_db: AsyncSession) -> None:
    """Idempotently ensures `platform_template_packs` exists in Control Plane DB and seeds all institution packs."""
    await ctrl_db.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS platform_template_packs (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                code VARCHAR(64) UNIQUE NOT NULL,
                pack_type VARCHAR(30) NOT NULL
                    CHECK (pack_type IN ('COA', 'FEE_STRUCTURES', 'CHECKLISTS', 'CERT_LAYOUTS')),
                name_en VARCHAR(200) NOT NULL,
                name_ar VARCHAR(200) NOT NULL,
                description_en TEXT,
                description_ar TEXT,
                target_institution_types JSONB,
                target_sectors JSONB,
                payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_by VARCHAR(160),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
    )
    await ctrl_db.execute(
        text(
            """
            ALTER TABLE platform_template_packs
            ADD COLUMN IF NOT EXISTS target_institution_types JSONB
            """
        )
    )
    await ctrl_db.execute(
        text(
            """
            ALTER TABLE platform_template_packs
            ADD COLUMN IF NOT EXISTS target_sectors JSONB
            """
        )
    )
    for pack in DEFAULT_PLATFORM_TEMPLATE_PACKS:
        t_inst = pack.get("target_institution_types")
        t_sec = pack.get("target_sectors")
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_template_packs (
                    code, pack_type, name_en, name_ar, description_en, description_ar,
                    target_institution_types, target_sectors,
                    payload_json, is_active, created_by
                )
                VALUES (
                    :code, :ptype, :nen, :nar, :den, :dar,
                    CAST(:t_inst AS jsonb), CAST(:t_sec AS jsonb),
                    CAST(:payload AS jsonb), TRUE, 'system_seed'
                )
                ON CONFLICT (code) DO UPDATE SET
                    target_institution_types = COALESCE(
                        platform_template_packs.target_institution_types,
                        EXCLUDED.target_institution_types
                    ),
                    target_sectors = COALESCE(
                        platform_template_packs.target_sectors,
                        EXCLUDED.target_sectors
                    )
                """
            ),
            {
                "code": pack["code"],
                "ptype": pack["pack_type"],
                "nen": pack["name_en"],
                "nar": pack["name_ar"],
                "den": pack["description_en"],
                "dar": pack["description_ar"],
                "t_inst": json.dumps(t_inst) if t_inst is not None else None,
                "t_sec": json.dumps(t_sec) if t_sec is not None else None,
                "payload": json.dumps(pack["payload_json"], ensure_ascii=False),
            },
        )
    await ctrl_db.commit()


def _serialize_pack_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "code": row["code"],
        "pack_type": row["pack_type"],
        "name_en": row["name_en"],
        "name_ar": row["name_ar"],
        "description_en": row.get("description_en"),
        "description_ar": row.get("description_ar"),
        "target_institution_types": _normalize_target_list(row.get("target_institution_types"), kind="inst"),
        "target_sectors": _normalize_target_list(row.get("target_sectors"), kind="sector"),
        "payload_json": row.get("payload_json") or {},
        "is_active": bool(row.get("is_active", True)),
        "created_by": row.get("created_by"),
        "created_at": row["created_at"].isoformat() if hasattr(row.get("created_at"), "isoformat") else row.get("created_at"),
        "updated_at": row["updated_at"].isoformat() if hasattr(row.get("updated_at"), "isoformat") else row.get("updated_at"),
    }


@super_admin_template_packs_router.get("")
async def super_admin_list_template_packs(
    pack_type: str | None = Query(default=None),
    institution_type: str | None = Query(default=None),
    _admin: str = Depends(require_platform_super_admin),
) -> list[dict[str, Any]]:
    async with ControlSessionLocal() as ctrl_db:
        await _ensure_platform_template_packs_table(ctrl_db)
        where = ["1=1"]
        params: dict[str, Any] = {}
        if pack_type:
            pt = pack_type.strip().upper()
            if pt not in VALID_PACK_TYPES:
                raise HTTPException(status_code=422, detail=f"Invalid pack_type '{pack_type}'.")
            where.append("pack_type = :pt")
            params["pt"] = pt
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT * FROM platform_template_packs
                    WHERE {' AND '.join(where)}
                    ORDER BY created_at DESC
                    """
                ),
                params,
            )
        ).mappings().all()
        items = [_serialize_pack_row(dict(r)) for r in rows]
        if isinstance(institution_type, str) and institution_type.strip():
            norm_inst = normalize_institution_type(institution_type)
            items = [
                p for p in items
                if p["target_institution_types"] is None or norm_inst in p["target_institution_types"]
            ]
        return items


@super_admin_template_packs_router.post("", status_code=status.HTTP_201_CREATED)
async def super_admin_create_template_pack(
    payload: TemplatePackCreateRequest,
    admin_actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    code = payload.code.strip().upper()
    if not _PACK_CODE_RE.fullmatch(code):
        raise HTTPException(
            status_code=422,
            detail="Template pack code must be 3-60 uppercase letters, digits, hyphens, or underscores.",
        )
    t_inst = _normalize_target_list(payload.target_institution_types, kind="inst")
    t_sec = _normalize_target_list(payload.target_sectors, kind="sector")
    async with ControlSessionLocal() as ctrl_db:
        await _ensure_platform_template_packs_table(ctrl_db)
        exists = (
            await ctrl_db.execute(
                text("SELECT 1 FROM platform_template_packs WHERE code = :code LIMIT 1"),
                {"code": code},
            )
        ).scalar_one_or_none()
        if exists:
            raise HTTPException(status_code=409, detail=f"Template pack code '{code}' already exists.")
        row = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO platform_template_packs (
                        code, pack_type, name_en, name_ar, description_en, description_ar,
                        target_institution_types, target_sectors,
                        payload_json, is_active, created_by
                    )
                    VALUES (
                        :code, :ptype, :nen, :nar, :den, :dar,
                        CAST(:t_inst AS jsonb), CAST(:t_sec AS jsonb),
                        CAST(:payload AS jsonb), :act, :actor
                    )
                    RETURNING *
                    """
                ),
                {
                    "code": code,
                    "ptype": payload.pack_type,
                    "nen": payload.name_en.strip(),
                    "nar": payload.name_ar.strip(),
                    "den": payload.description_en.strip() if payload.description_en else None,
                    "dar": payload.description_ar.strip() if payload.description_ar else None,
                    "t_inst": json.dumps(t_inst) if t_inst is not None else None,
                    "t_sec": json.dumps(t_sec) if t_sec is not None else None,
                    "payload": json.dumps(payload.payload_json or {}, ensure_ascii=False),
                    "act": payload.is_active,
                    "actor": admin_actor,
                },
            )
        ).mappings().one()
        await ctrl_db.commit()
        return _serialize_pack_row(dict(row))


@super_admin_template_packs_router.patch("/{pack_id}")
async def super_admin_update_template_pack(
    pack_id: UUID,
    payload: TemplatePackUpdateRequest,
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    updates: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"pid": str(pack_id)}
    if payload.name_en is not None:
        updates.append("name_en = :nen")
        params["nen"] = payload.name_en.strip()
    if payload.name_ar is not None:
        updates.append("name_ar = :nar")
        params["nar"] = payload.name_ar.strip()
    if payload.description_en is not None:
        updates.append("description_en = :den")
        params["den"] = payload.description_en.strip()
    if payload.description_ar is not None:
        updates.append("description_ar = :dar")
        params["dar"] = payload.description_ar.strip()
    if payload.target_institution_types is not None:
        t_inst = _normalize_target_list(payload.target_institution_types, kind="inst")
        updates.append("target_institution_types = CAST(:t_inst AS jsonb)")
        params["t_inst"] = json.dumps(t_inst) if t_inst is not None else None
    if payload.target_sectors is not None:
        t_sec = _normalize_target_list(payload.target_sectors, kind="sector")
        updates.append("target_sectors = CAST(:t_sec AS jsonb)")
        params["t_sec"] = json.dumps(t_sec) if t_sec is not None else None
    if payload.payload_json is not None:
        updates.append("payload_json = CAST(:payload AS jsonb)")
        params["payload"] = json.dumps(payload.payload_json, ensure_ascii=False)
    if payload.is_active is not None:
        updates.append("is_active = :act")
        params["act"] = payload.is_active

    async with ControlSessionLocal() as ctrl_db:
        await _ensure_platform_template_packs_table(ctrl_db)
        row = (
            await ctrl_db.execute(
                text(
                    f"""
                    UPDATE platform_template_packs
                    SET {', '.join(updates)}
                    WHERE id = CAST(:pid AS uuid)
                    RETURNING *
                    """
                ),
                params,
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Template pack not found.")
        await ctrl_db.commit()
        return _serialize_pack_row(dict(row))


@super_admin_template_packs_router.delete("/{pack_id}")
async def super_admin_delete_template_pack(
    pack_id: UUID,
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        await _ensure_platform_template_packs_table(ctrl_db)
        deleted = (
            await ctrl_db.execute(
                text("DELETE FROM platform_template_packs WHERE id = CAST(:pid AS uuid) RETURNING id::text"),
                {"pid": str(pack_id)},
            )
        ).scalar_one_or_none()
        if not deleted:
            raise HTTPException(status_code=404, detail="Template pack not found.")
        await ctrl_db.commit()
        return {"status": "deleted", "id": deleted}


# ------------------------------------------------------------------
# Tenant-Side Browse & One-Click Apply of Institution-Aware Template Packs
# ------------------------------------------------------------------
@vault_router.get("/template-packs")
async def tenant_browse_template_packs(
    pack_type: str | None = Query(default=None),
    tenant: TenantContext | None = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Lists active Platform Template Packs strictly filtered for the tenant's `(institution_type, sector_type)`."""
    _assert_vault_staff_read(current_user)
    inst_type = tenant.institution_type if isinstance(tenant, TenantContext) else "K12_SCHOOL"
    sec_type = tenant.institution_sector if isinstance(tenant, TenantContext) else "PRIVATE"
    async with ControlSessionLocal() as ctrl_db:
        await _ensure_platform_template_packs_table(ctrl_db)
        where = ["is_active = TRUE"]
        params: dict[str, Any] = {}
        if pack_type:
            pt = pack_type.strip().upper()
            if pt not in VALID_PACK_TYPES:
                raise HTTPException(status_code=422, detail=f"Invalid pack_type '{pack_type}'.")
            where.append("pack_type = :pt")
            params["pt"] = pt
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT * FROM platform_template_packs
                    WHERE {' AND '.join(where)}
                    ORDER BY pack_type, created_at ASC
                    """
                ),
                params,
            )
        ).mappings().all()
        matched: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            if _pack_matches_tenant(d, inst_type, sec_type):
                matched.append(_serialize_pack_row(d))
        return matched


@vault_router.post("/template-packs/{pack_id}/apply")
async def tenant_apply_template_pack(
    pack_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Clones/applies an institution-compatible Platform Template Pack idempotently into the tenant database."""
    _assert_vault_staff_write(current_user)
    async with ControlSessionLocal() as ctrl_db:
        await _ensure_platform_template_packs_table(ctrl_db)
        pack_row = (
            await ctrl_db.execute(
                text(
                    "SELECT * FROM platform_template_packs WHERE id = CAST(:pid AS uuid) AND is_active = TRUE LIMIT 1"
                ),
                {"pid": str(pack_id)},
            )
        ).mappings().first()
    if not pack_row:
        raise HTTPException(status_code=404, detail="Active platform template pack not found.")

    pack = dict(pack_row)
    if not _pack_matches_tenant(pack, tenant.institution_type, tenant.institution_sector):
        norm_inst = normalize_institution_type(tenant.institution_type)
        norm_sec = normalize_sector_type(tenant.institution_sector)
        raise HTTPException(
            status_code=422,
            detail=(
                f"[TEMPLATE_PACK_INCOMPATIBLE] Template pack '{pack['code']}' is not allowed for "
                f"institution_type='{norm_inst}' / sector='{norm_sec}'."
            ),
        )

    ptype = pack["pack_type"]
    payload = pack.get("payload_json") or {}
    applied = 0
    skipped = 0

    if ptype == "COA":
        for acct in payload.get("accounts", []):
            code = str(acct.get("code") or "").strip()
            if not code:
                continue
            exists = (
                await db.execute(text("SELECT 1 FROM gl_accounts WHERE code = :c LIMIT 1"), {"c": code})
            ).scalar_one_or_none()
            if exists:
                skipped += 1
                continue
            parent_id = None
            if acct.get("parent_code"):
                parent_id = (
                    await db.execute(
                        text("SELECT id::text FROM gl_accounts WHERE code = :pc LIMIT 1"),
                        {"pc": str(acct["parent_code"]).strip()},
                    )
                ).scalar_one_or_none()
            await db.execute(
                text(
                    """
                    INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id, is_active, allow_posting)
                    VALUES (:code, :nen, :nar, :atype, CAST(:pid AS uuid), TRUE, TRUE)
                    """
                ),
                {
                    "code": code,
                    "nen": str(acct.get("name_en") or code)[:150],
                    "nar": str(acct.get("name_ar") or acct.get("name_en") or code)[:150],
                    "atype": str(acct.get("account_type") or "EXPENSE").upper(),
                    "pid": parent_id,
                },
            )
            applied += 1

    elif ptype == "FEE_STRUCTURES":
        campus_id = (
            await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one_or_none()
        ay_id = (
            await db.execute(
                text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1")
            )
        ).scalar_one_or_none()
        if not campus_id or not ay_id:
            raise HTTPException(
                status_code=400,
                detail="Tenant must have at least one Campus and Academic Year before applying Fee Structure packs.",
            )
        rev_acct_id = (
            await db.execute(
                text("SELECT id::text FROM gl_accounts WHERE code = '4100' LIMIT 1")
            )
        ).scalar_one_or_none()

        # Auto-generate real program-linked fee structures for University / Training Institute packs
        if payload.get("link_to_active_programs") and isinstance(payload.get("per_program_fee_template"), dict):
            tmpl = payload["per_program_fee_template"]
            level_types = [str(lt).upper() for lt in (payload.get("program_level_types") or ["UNIVERSITY_PROGRAM"])]
            prog_rows = (
                await db.execute(
                    text(
                        """
                        SELECT id::text AS id, code, name_en, name_ar, required_credit_hours
                        FROM programs_or_grades
                        WHERE level_type = ANY(:ltypes)
                        ORDER BY sequence_order ASC, code ASC
                        """
                    ),
                    {"ltypes": level_types},
                )
            ).mappings().all()
            default_cr = int(tmpl.get("default_credit_hours", 15) or 15)
            rate_cr = float(tmpl.get("rate_per_credit", 65.0) or 65.0)
            p_cat = str(tmpl.get("fee_category") or "TUITION").upper()
            p_mand = bool(tmpl.get("is_mandatory", True))
            p_def = bool(tmpl.get("is_deferred_revenue", True))
            p_months = max(1, min(24, int(tmpl.get("recognition_months", 4))))
            nen_tmpl = str(tmpl.get("name_en_template") or "{program_name_en} — Semester Credit-Hour Tuition ({credits} Cr)")
            nar_tmpl = str(tmpl.get("name_ar_template") or "رسوم الساعات المعتمدة الفصلية — {program_name_ar} ({credits} ساعة)")

            for pr in prog_rows:
                prog_id = str(pr["id"])
                p_name_en = str(pr.get("name_en") or pr.get("code") or "Program").strip()
                p_name_ar = str(pr.get("name_ar") or p_name_en).strip()
                credits_val = default_cr
                amt_val = round(credits_val * rate_cr, 2)
                fee_name_en = nen_tmpl.format(program_name_en=p_name_en, credits=credits_val)[:150]
                fee_name_ar = nar_tmpl.format(program_name_ar=p_name_ar, credits=credits_val)[:150]

                exists = (
                    await db.execute(
                        text(
                            """
                            SELECT 1 FROM fee_structures
                            WHERE campus_id = CAST(:cid AS uuid)
                              AND academic_year_id = CAST(:ayid AS uuid)
                              AND program_grade_id = CAST(:pgid AS uuid)
                              AND fee_category = :cat
                              AND name_en = :nen
                            LIMIT 1
                            """
                        ),
                        {"cid": campus_id, "ayid": ay_id, "pgid": prog_id, "cat": p_cat, "nen": fee_name_en},
                    )
                ).scalar_one_or_none()
                if exists:
                    skipped += 1
                    continue
                await db.execute(
                    text(
                        """
                        INSERT INTO fee_structures (
                            campus_id, academic_year_id, program_grade_id, fee_category, name_en, name_ar,
                            amount, revenue_account_id, is_mandatory, currency_code,
                            is_deferred_revenue, recognition_months, is_active
                        )
                        VALUES (
                            CAST(:cid AS uuid), CAST(:ayid AS uuid), CAST(:pgid AS uuid), :cat, :nen, :nar,
                            :amt, CAST(:rev AS uuid), :mand, :curr, :defrev, :rmonths, TRUE
                        )
                        """
                    ),
                    {
                        "cid": campus_id,
                        "ayid": ay_id,
                        "pgid": prog_id,
                        "cat": p_cat,
                        "nen": fee_name_en,
                        "nar": fee_name_ar,
                        "amt": amt_val,
                        "rev": rev_acct_id,
                        "mand": p_mand,
                        "curr": tenant.currency_code or "USD",
                        "defrev": p_def,
                        "rmonths": p_months,
                    },
                )
                applied += 1

        for item in payload.get("fee_items", []):
            name_en = str(item.get("name_en") or "").strip()
            cat = str(item.get("fee_category") or "TUITION").upper()
            if not name_en:
                continue
            exists = (
                await db.execute(
                    text(
                        """
                        SELECT 1 FROM fee_structures
                        WHERE campus_id = CAST(:cid AS uuid)
                          AND academic_year_id = CAST(:ayid AS uuid)
                          AND program_grade_id IS NULL
                          AND fee_category = :cat
                          AND name_en = :nen
                        LIMIT 1
                        """
                    ),
                    {"cid": campus_id, "ayid": ay_id, "cat": cat, "nen": name_en},
                )
            ).scalar_one_or_none()
            if exists:
                skipped += 1
                continue
            await db.execute(
                text(
                    """
                    INSERT INTO fee_structures (
                        campus_id, academic_year_id, fee_category, name_en, name_ar,
                        amount, revenue_account_id, is_mandatory, currency_code,
                        is_deferred_revenue, recognition_months, is_active
                    )
                    VALUES (
                        CAST(:cid AS uuid), CAST(:ayid AS uuid), :cat, :nen, :nar,
                        :amt, CAST(:rev AS uuid), :mand, :curr, :defrev, :rmonths, TRUE
                    )
                    """
                ),
                {
                    "cid": campus_id,
                    "ayid": ay_id,
                    "cat": cat,
                    "nen": name_en[:150],
                    "nar": str(item.get("name_ar") or name_en)[:150],
                    "amt": float(item.get("amount", 0)),
                    "rev": rev_acct_id,
                    "mand": bool(item.get("is_mandatory", True)),
                    "curr": tenant.currency_code or "USD",
                    "defrev": bool(item.get("is_deferred_revenue", True)),
                    "rmonths": max(1, min(24, int(item.get("recognition_months", 10)))),
                },
            )
            applied += 1

    elif ptype == "CHECKLISTS":
        for item in payload.get("checklists", []):
            role = str(item.get("target_role") or "STUDENT").upper()
            cat = str(item.get("category") or "OTHER").upper()
            ten = str(item.get("title_en") or "").strip()
            tar = str(item.get("title_ar") or ten).strip()
            if role not in VALID_CHECKLIST_ROLES or cat not in VALID_CATEGORIES or not ten:
                continue
            exists = (
                await db.execute(
                    text(
                        """
                        SELECT 1 FROM document_requirement_checklists
                        WHERE target_role = :role AND stage_or_grade_id IS NULL
                          AND category = :cat AND title_en = :ten
                        LIMIT 1
                        """
                    ),
                    {"role": role, "cat": cat, "ten": ten},
                )
            ).scalar_one_or_none()
            if exists:
                skipped += 1
                continue
            await db.execute(
                text(
                    """
                    INSERT INTO document_requirement_checklists (
                        target_role, stage_or_grade_id, category, title_en, title_ar, is_mandatory, is_active
                    )
                    VALUES (:role, NULL, :cat, :ten, :tar, :mand, TRUE)
                    """
                ),
                {
                    "role": role,
                    "cat": cat,
                    "ten": ten[:200],
                    "tar": tar[:200],
                    "mand": bool(item.get("is_mandatory", True)),
                },
            )
            applied += 1

    elif ptype == "CERT_LAYOUTS":
        doc_brand = payload.get("document_branding") or {}
        existing_row = (
            await db.execute(
                text("SELECT id::text FROM tenant_document_branding WHERE campus_id IS NULL LIMIT 1")
            )
        ).scalar_one_or_none()
        if existing_row:
            await db.execute(
                text(
                    """
                    UPDATE tenant_document_branding
                    SET principal_title_en = COALESCE(:pt_en, principal_title_en),
                        principal_title_ar = COALESCE(:pt_ar, principal_title_ar),
                        accountant_title_en = COALESCE(:at_en, accountant_title_en),
                        accountant_title_ar = COALESCE(:at_ar, accountant_title_ar),
                        license_ministry_no = COALESCE(NULLIF(license_ministry_no, ''), :lic_no),
                        footer_note_en = COALESCE(:fn_en, footer_note_en),
                        footer_note_ar = COALESCE(:fn_ar, footer_note_ar),
                        watermark_enabled = COALESCE(:wm_en, watermark_enabled),
                        paper_size = COALESCE(:psize, paper_size),
                        updated_by = CAST(:uid AS uuid),
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_row,
                    "pt_en": doc_brand.get("principal_title_en"),
                    "pt_ar": doc_brand.get("principal_title_ar"),
                    "at_en": doc_brand.get("accountant_title_en"),
                    "at_ar": doc_brand.get("accountant_title_ar"),
                    "lic_no": doc_brand.get("license_ministry_no"),
                    "fn_en": doc_brand.get("footer_note_en"),
                    "fn_ar": doc_brand.get("footer_note_ar"),
                    "wm_en": doc_brand.get("watermark_enabled"),
                    "psize": doc_brand.get("paper_size") if doc_brand.get("paper_size") in {"A4", "LETTER"} else None,
                    "uid": current_user.user_id,
                },
            )
        else:
            await db.execute(
                text(
                    """
                    INSERT INTO tenant_document_branding (
                        campus_id, principal_title_en, principal_title_ar,
                        accountant_title_en, accountant_title_ar,
                        license_ministry_no,
                        footer_note_en, footer_note_ar,
                        watermark_enabled, paper_size, updated_by
                    )
                    VALUES (
                        NULL, :pt_en, :pt_ar, :at_en, :at_ar, :lic_no, :fn_en, :fn_ar, :wm_en, :psize, CAST(:uid AS uuid)
                    )
                    """
                ),
                {
                    "pt_en": doc_brand.get("principal_title_en") or "Institutional Director",
                    "pt_ar": doc_brand.get("principal_title_ar") or "مدير المنشأة",
                    "at_en": doc_brand.get("accountant_title_en") or "Chief Accountant",
                    "at_ar": doc_brand.get("accountant_title_ar") or "المحاسب المالي",
                    "lic_no": doc_brand.get("license_ministry_no"),
                    "fn_en": doc_brand.get("footer_note_en"),
                    "fn_ar": doc_brand.get("footer_note_ar"),
                    "wm_en": bool(doc_brand.get("watermark_enabled", False)),
                    "psize": doc_brand.get("paper_size") if doc_brand.get("paper_size") in {"A4", "LETTER"} else "A4",
                    "uid": current_user.user_id,
                },
            )
        applied += 1

    await db.commit()
    return {
        "status": "applied",
        "pack_id": str(pack["id"]),
        "pack_code": pack["code"],
        "pack_type": ptype,
        "applied_count": applied,
        "skipped_count": skipped,
    }
