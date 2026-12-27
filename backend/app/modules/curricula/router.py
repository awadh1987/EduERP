"""Scientific Curricula & Frameworks Studio Router (Phase E3 + Education Upgrade Phase 1).

Covers:
  - Full CRUD for Frameworks (NATIONAL, IGCSE, IB, BRITISH, AMERICAN, UNIVERSITY, CUSTOM),
    Curricula (mapped to Grade & Subject), hierarchical Units/Chapters tree, Learning Outcomes,
    and Weekly Pacing Plans.
  - Multi-file Resource Library (PDF textbooks, teacher guides, DOCX/PPTX slides, EPUB, audio,
    cover images, external HTTPS links) with strict magic-byte validation, SHA-256 integrity,
    PDF page count detection, and strict path confinement under `/media/{tenant_slug}/curricula/`.
  - Authenticated inline streaming (`GET /api/v1/curricula/resources/{id}/stream`) for browser
    textbook & document preview without forcing downloads.
  - Tenant-Branded Curriculum Map & Syllabus PDF export via `pdf_engine.py`.
  - Role-scoped per-party Control Panels (Ministry/Auditor, Principal/HoD, Teacher, Parent/Student)
    and Maker-Checker unit sign-off across all 23 canonical grades / 35 separated entries.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import os
import posixpath
import re
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grade_matrix import GRADE_BY_CODE, SEPARATED_35_GRADE_MATRIX
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.pdf_engine import render_branded_pdf

curricula_router = APIRouter(
    prefix="/api/v1/curricula",
    tags=["Scientific Curricula & Frameworks Studio"],
)

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

MAX_CURRICULUM_UPLOAD_FILES = 20
MAX_CURRICULUM_FILE_BYTES = 50 * 1024 * 1024  # 50 MB per textbook/resource
MAX_COVER_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MB cover image
MAX_OOXML_UNCOMPRESSED_BYTES = 80 * 1024 * 1024

_TENANT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page\b(?!s)")

VALID_FRAMEWORK_TYPES: frozenset[str] = frozenset(
    {"NATIONAL", "IGCSE", "IB", "BRITISH", "AMERICAN", "UNIVERSITY", "CUSTOM"}
)
VALID_BLOOM_LEVELS: frozenset[str] = frozenset(
    {"REMEMBER", "UNDERSTAND", "APPLY", "ANALYZE", "EVALUATE", "CREATE"}
)
VALID_PACING_STATUSES: frozenset[str] = frozenset(
    {"ON_TRACK", "AHEAD", "DELAYED", "COMPLETED"}
)
VALID_RESOURCE_TYPES: frozenset[str] = frozenset(
    {
        "TEXTBOOK",
        "TEACHER_GUIDE",
        "SLIDES",
        "WORKSHEET",
        "SYLLABUS",
        "AUDIO",
        "VIDEO",
        "EXTERNAL_LINK",
        "COVER_IMAGE",
        "OTHER",
    }
)
VALID_RESOURCE_VISIBILITIES: frozenset[str] = frozenset(
    {"ADMIN_ONLY", "TEACHER_ONLY", "STUDENT_PARENT", "PUBLIC"}
)

ALLOWED_CURRICULUM_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".epub": "application/epub+zip",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
}

ALLOWED_IMAGE_EXTENSIONS: dict[str, str] = {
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


# ------------------------------------------------------------------
# Permission & Scope Helpers
# ------------------------------------------------------------------
def _primary_role(user: AuthenticatedUser) -> str:
    return (user.roles[0] if user.roles else "SCHOOL_ADMIN").strip().upper()


def _default_campus_id(user: AuthenticatedUser) -> str | None:
    if user.campus_ids:
        return str(user.campus_ids[0])
    return None


def _is_parent_or_student_only(user: AuthenticatedUser) -> bool:
    roles = {r.strip().upper() for r in (user.roles or [])}
    return bool(roles) and roles.issubset({"PARENT", "GUARDIAN", "STUDENT"})


def _is_teacher_only(user: AuthenticatedUser) -> bool:
    roles = {r.strip().upper() for r in (user.roles or [])}
    return bool(roles) and roles.issubset({"TEACHER", "INSTRUCTOR", "FACULTY"})


def _require_curricula_access(mode: Literal["read", "write", "approve"]):
    async def _guard(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if mode == "read":
            candidates = (
                "academics.curricula.read",
                "academics:curricula:read",
                "curricula.read",
                "academics.structure.read",
                "academics.timetable.read",
                "portal.self.read",
                "portal.children.read",
                "portal.documents.read",
            )
        elif mode == "write":
            candidates = (
                "academics.curricula.write",
                "academics:curricula:write",
                "curricula.write",
                "academics.structure.write",
                "academics.lessons.write",
            )
        else:
            candidates = (
                "academics.curricula.approve",
                "academics:curricula:approve",
                "academics.curricula.write",
                "academics.structure.write",
            )
        if any(has_permission(user.permissions, p) for p in candidates):
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required curricula '{mode}' permission.",
        )

    return _guard


# ------------------------------------------------------------------
# Pure Domain, Magic-Byte & Path-Confinement Helpers (Reusable & Unit-Testable)
# ------------------------------------------------------------------
def resolve_curriculum_panel_permissions(role: str) -> dict[str, Any]:
    """Maps institutional RBAC roles to exact per-party Curriculum Control Panel capabilities."""
    norm = (role or "").strip().upper()
    if norm in {"MINISTRY_AUDITOR", "AUDITOR", "INSPECTOR", "MINISTRY"}:
        return {
            "panel": "MINISTRY_AUDITOR",
            "read_only": True,
            "can_view_compliance_heatmap": True,
            "can_approve_units": False,
            "can_edit_pacing": False,
            "can_tag_outcomes": False,
            "can_download_study_packets": True,
        }
    if norm in {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "HOD", "ACADEMIC_DIRECTOR"}:
        return {
            "panel": "PRINCIPAL_HOD",
            "read_only": False,
            "can_view_compliance_heatmap": True,
            "can_approve_units": True,
            "can_edit_pacing": True,
            "can_tag_outcomes": True,
            "can_download_study_packets": True,
        }
    if norm in {"TEACHER", "INSTRUCTOR", "FACULTY"}:
        return {
            "panel": "TEACHER",
            "read_only": False,
            "can_view_compliance_heatmap": False,
            "can_approve_units": False,
            "can_edit_pacing": True,
            "can_tag_outcomes": True,
            "can_download_study_packets": True,
        }
    if norm in {"PARENT", "GUARDIAN", "STUDENT"}:
        return {
            "panel": "PARENT_STUDENT",
            "read_only": True,
            "can_view_compliance_heatmap": False,
            "can_approve_units": False,
            "can_edit_pacing": False,
            "can_tag_outcomes": False,
            "can_download_study_packets": True,
        }
    raise ValueError(f"Unsupported role '{role}' for Curriculum Control Panel access.")


def validate_curriculum_grade_code(grade_code: str) -> str:
    """Validates grade_code against the canonical 23-grade / 35-separated-entry matrix (PRE0..PG-PHD)."""
    norm = (grade_code or "").strip().upper()
    if norm not in GRADE_BY_CODE:
        raise ValueError(
            f"Unknown grade_code '{grade_code}'. Must be one of canonical PRE0..PG-PHD codes."
        )
    return norm


def validate_curriculum_unit_signoff(
    *,
    current_status: str,
    submitted_by_user_id: str | None,
    approver_user_id: str,
    approver_role: str,
) -> dict[str, Any]:
    """Enforces Maker-Checker separation and RBAC before signing off curriculum units or lesson plans."""
    perms = resolve_curriculum_panel_permissions(approver_role)
    if not perms["can_approve_units"]:
        raise PermissionError(
            f"Role '{approver_role}' does not have unit approval/sign-off authority."
        )
    cur = (current_status or "").strip().upper()
    if cur not in {"DRAFT", "SUBMITTED"}:
        raise ValueError(f"Unit in status '{cur}' cannot be signed off.")
    if submitted_by_user_id and submitted_by_user_id == approver_user_id:
        raise PermissionError(
            "[MAKER_CHECKER_VIOLATION] Approver cannot self-approve a unit or lesson plan they submitted."
        )
    return {
        "previous_status": cur,
        "next_status": "SIGNED_OFF",
        "signed_off_by_user_id": approver_user_id,
        "signed_off_at": datetime.now(timezone.utc).isoformat(),
    }


def validate_study_packet_media_url(media_url: str | None, tenant_slug: str) -> str | None:
    """Confines curriculum study packet & cover links strictly inside /media/<tenant_slug>/."""
    if not media_url or not media_url.strip():
        return None
    cleaned = media_url.strip()
    prefix = f"/media/{tenant_slug.strip().lower()}/"
    if not cleaned.startswith(prefix) or ".." in cleaned or "\\" in cleaned:
        raise ValueError(f"Study packet URL must remain confined to '{prefix}'.")
    return cleaned


def validate_external_https_url(raw_url: str | None) -> str:
    cleaned = (raw_url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("External resource URL must be a valid https:// URL.")
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local") or host.endswith(".internal"):
        raise ValueError("Internal/loopback URLs are not permitted as external resources.")
    return cleaned


def validate_tenant_slug(slug: str) -> str:
    cleaned = (slug or "").strip().lower()
    if cleaned == "platform" or not _TENANT_SLUG_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid tenant slug for curricula storage: {slug!r}")
    return cleaned


def sanitize_display_filename(raw_name: str) -> str:
    cleaned = (raw_name or "").replace("\\", "/").split("/")[-1]
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", "", cleaned).strip()
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("Invalid or empty filename.")
    return cleaned[:240]


def estimate_pdf_page_count(raw_bytes: bytes) -> int | None:
    """Safely counts pages in a validated PDF file (falls back to regex count if pypdf unavailable)."""
    if not raw_bytes.startswith(b"%PDF-"):
        return None
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        return max(1, len(reader.pages))
    except Exception:
        matches = _PDF_PAGE_RE.findall(raw_bytes)
        return max(1, len(matches)) if matches else 1


def validate_curriculum_file_bytes(
    filename: str,
    raw_bytes: bytes,
    claimed_content_type: str | None = None,
    *,
    allowed_extensions: dict[str, str] | None = None,
    max_bytes: int = MAX_CURRICULUM_FILE_BYTES,
) -> tuple[str, str, str, str, int | None]:
    """
    Validates extension (blocking scripts & double extensions), MIME, size, and true magic bytes.
    Returns `(display_name, disk_name, canonical_mime, sha256_hex, page_count)`.
    """
    display_name = sanitize_display_filename(filename)
    if ".." in display_name or "/" in display_name or "\\" in display_name or "\x00" in display_name:
        raise ValueError("Path traversal or forbidden characters detected in filename.")

    lower = display_name.lower()
    parts = lower.split(".")
    if len(parts) < 2:
        raise ValueError(f"File '{display_name}' must have a valid file extension.")

    ext = f".{parts[-1]}"
    if ext in BLOCKED_ACTIVE_EXTENSIONS:
        raise ValueError(f"Blocked executable/script extension '{ext}'.")
    for mid in parts[1:-1]:
        if f".{mid}" in BLOCKED_ACTIVE_EXTENSIONS:
            raise ValueError(f"Blocked double-extension filename '{display_name}'.")

    ext_map = allowed_extensions or ALLOWED_CURRICULUM_EXTENSIONS
    canonical_mime = ext_map.get(ext)
    if not canonical_mime:
        allowed_str = ", ".join(sorted(e.lstrip(".").upper() for e in ext_map))
        raise ValueError(f"Unsupported file extension '{ext}'. Allowed: {allowed_str}.")

    claimed = (claimed_content_type or "").split(";", 1)[0].strip().lower()
    if claimed and claimed in DISALLOWED_CLAIMED_MIMES:
        raise ValueError(f"Disallowed content type '{claimed}'.")

    if not raw_bytes:
        raise ValueError(f"File '{display_name}' is empty (0 bytes).")
    if len(raw_bytes) > max_bytes:
        raise ValueError(
            f"File '{display_name}' exceeds maximum size of {max_bytes // (1024 * 1024)} MB."
        )

    page_count: int | None = None
    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError(f"Spoofed PDF rejected: '{display_name}' lacks %PDF- magic header.")
        page_count = estimate_pdf_page_count(raw_bytes)
    elif ext == ".png":
        if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"Spoofed PNG rejected: '{display_name}' lacks PNG magic header.")
    elif ext in {".jpg", ".jpeg"}:
        if not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise ValueError(f"Spoofed JPEG rejected: '{display_name}' lacks JPEG magic header.")
    elif ext == ".webp":
        if len(raw_bytes) < 12 or raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WEBP":
            raise ValueError(f"Spoofed WEBP rejected: '{display_name}' lacks RIFF/WEBP magic header.")
    elif ext in {".docx", ".pptx", ".epub"}:
        if not raw_bytes.startswith(b"PK\x03\x04"):
            raise ValueError(
                f"Spoofed {ext.upper()} rejected: '{display_name}' lacks ZIP archive magic header."
            )
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                infos = zf.infolist()
                total_uncomp = sum(i.file_size for i in infos)
                if total_uncomp > MAX_OOXML_UNCOMPRESSED_BYTES:
                    raise ValueError(f"Archive '{display_name}' exceeds uncompressed size ceiling.")
                names = {i.filename for i in infos}
                if ext == ".docx":
                    if "[Content_Types].xml" not in names or not any(n.startswith("word/") for n in names):
                        raise ValueError(f"Spoofed DOCX rejected: missing OOXML word package structure.")
                elif ext == ".pptx":
                    if "[Content_Types].xml" not in names or not any(n.startswith("ppt/") for n in names):
                        raise ValueError(f"Spoofed PPTX rejected: missing OOXML ppt package structure.")
                elif ext == ".epub":
                    has_container = "META-INF/container.xml" in names
                    has_mimetype = "mimetype" in names and b"epub" in zf.read("mimetype")[:64].lower()
                    if not (has_container or has_mimetype):
                        raise ValueError("Spoofed EPUB rejected: missing EPUB mimetype/container structure.")
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Corrupt or spoofed {ext.upper()} file '{display_name}'.") from exc
    elif ext == ".mp3":
        is_id3 = raw_bytes.startswith(b"ID3")
        is_sync = len(raw_bytes) >= 2 and raw_bytes[0] == 0xFF and (raw_bytes[1] & 0xE0) == 0xE0
        if not (is_id3 or is_sync):
            raise ValueError(f"Spoofed MP3 rejected: '{display_name}' lacks ID3/MPEG frame header.")
    elif ext == ".wav":
        if len(raw_bytes) < 12 or raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WAVE":
            raise ValueError(f"Spoofed WAV rejected: '{display_name}' lacks RIFF/WAVE header.")
    elif ext == ".m4a":
        if len(raw_bytes) < 12 or raw_bytes[4:8] != b"ftyp":
            raise ValueError(f"Spoofed M4A rejected: '{display_name}' lacks ISO-BMFF ftyp box.")

    raw_stem = Path(display_name).stem
    safe_stem = _SAFE_STEM_RE.sub("_", raw_stem).strip("_")[:80] or "resource"
    canonical_ext = ".jpg" if ext == ".jpeg" else ext
    disk_name = f"{uuid.uuid4().hex[:12]}_{safe_stem}{canonical_ext}"
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    return display_name, disk_name, canonical_mime, sha256_hex, page_count


def resolve_confined_curricula_dir(
    tenant_slug: str,
    *subparts: str,
    media_root: Path | None = None,
) -> tuple[Path, str]:
    """Confines curricula & subject files strictly inside `<MEDIA_ROOT>/{tenant_slug}/curricula/...`."""
    slug = validate_tenant_slug(tenant_slug)
    root = (media_root or MEDIA_ROOT).resolve()
    base_dir = (root / slug / "curricula").resolve()
    if not base_dir.is_relative_to(root):
        raise ValueError("Tenant curricula root escaped MEDIA_ROOT.")

    safe_parts: list[str] = []
    for part in subparts:
        cleaned = re.sub(r"[^A-Za-z0-9_-]+", "", str(part or "")).strip()
        if not cleaned or cleaned in {".", ".."}:
            raise ValueError(f"Invalid curricula storage path segment: {part!r}")
        safe_parts.append(cleaned)

    target_dir = base_dir.joinpath(*safe_parts).resolve()
    if not target_dir.is_relative_to(base_dir):
        raise ValueError("Target curricula directory escaped tenant curricula boundary.")

    url_prefix = "/".join([MEDIA_BASE_URL.rstrip("/"), slug, "curricula", *safe_parts])
    return target_dir, url_prefix


def resolve_confined_curricula_file(
    tenant_slug: str,
    storage_path: str,
    *,
    media_root: Path | None = None,
) -> Path:
    """Safely maps a DB `storage_path` (`/media/{slug}/curricula/...`) to an on-disk Path."""
    slug = validate_tenant_slug(tenant_slug)
    if not storage_path or "\x00" in storage_path or "\\" in storage_path:
        raise ValueError("Invalid storage_path.")

    expected_prefix = f"{MEDIA_BASE_URL.rstrip('/')}/{slug}/curricula/"
    normalized = posixpath.normpath(storage_path.strip())
    if not normalized.startswith(expected_prefix):
        raise ValueError(f"Storage path does not belong to tenant '{slug}' curricula namespace.")

    rel_sub = normalized[len(expected_prefix) :]
    if not rel_sub or rel_sub.startswith("/") or ".." in rel_sub.split("/"):
        raise ValueError("Path traversal detected in curricula storage_path.")

    root = (media_root or MEDIA_ROOT).resolve()
    tenant_cur_root = (root / slug / "curricula").resolve()
    if not tenant_cur_root.is_relative_to(root):
        raise ValueError("Tenant curricula root escaped MEDIA_ROOT.")

    candidate = (tenant_cur_root / rel_sub).resolve()
    if not candidate.is_relative_to(tenant_cur_root):
        raise ValueError("Resolved curricula file path escaped tenant boundary.")
    return candidate


def compute_ministry_compliance_heatmap(
    curricula_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregates national/ministry standard coverage across all 6 stages & 35 separated entries."""
    stage_totals: dict[str, dict[str, Any]] = {}
    for entry in SEPARATED_35_GRADE_MATRIX:
        bucket = stage_totals.setdefault(
            entry.stage_code,
            {
                "stage_code": entry.stage_code,
                "separated_entries_count": 0,
                "covered_grade_codes": set(),
                "approved_units": 0,
                "total_units": 0,
                "ministry_outcomes_covered": 0,
                "ministry_outcomes_total": 0,
            },
        )
        bucket["separated_entries_count"] += 1

    for item in curricula_items:
        gcode = (item.get("grade_code") or "").strip().upper()
        grade_def = GRADE_BY_CODE.get(gcode)
        if not grade_def:
            continue
        bucket = stage_totals[grade_def.stage_code]
        bucket["covered_grade_codes"].add(gcode)
        bucket["approved_units"] += int(item.get("signed_off_units", 0))
        bucket["total_units"] += int(item.get("total_units", 0))
        bucket["ministry_outcomes_covered"] += int(item.get("ministry_outcomes_covered", 0))
        bucket["ministry_outcomes_total"] += int(item.get("ministry_outcomes_total", 0))

    stages_out: list[dict[str, Any]] = []
    total_outcomes = 0
    total_covered = 0
    for st_code in ("PRE_K", "PRIMARY", "PREP", "SECONDARY", "COLLEGE", "POSTGRAD"):
        b = stage_totals[st_code]
        o_tot = b["ministry_outcomes_total"]
        o_cov = b["ministry_outcomes_covered"]
        total_outcomes += o_tot
        total_covered += o_cov
        coverage_pct = round((o_cov / o_tot) * 100.0, 2) if o_tot > 0 else 0.0
        stages_out.append(
            {
                "stage_code": st_code,
                "separated_entries_count": b["separated_entries_count"],
                "active_grades_count": len(b["covered_grade_codes"]),
                "approved_units": b["approved_units"],
                "total_units": b["total_units"],
                "ministry_outcomes_covered": o_cov,
                "ministry_outcomes_total": o_tot,
                "coverage_pct": coverage_pct,
                "compliance_band": (
                    "COMPLIANT"
                    if coverage_pct >= 85.0
                    else "IN_PROGRESS"
                    if coverage_pct >= 60.0
                    else "NEEDS_ATTENTION"
                ),
            }
        )

    overall_pct = round((total_covered / total_outcomes) * 100.0, 2) if total_outcomes > 0 else 0.0
    return {
        "total_separated_grade_entries": len(SEPARATED_35_GRADE_MATRIX),
        "overall_compliance_pct": overall_pct,
        "stages": stages_out,
    }


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if hasattr(val, "isoformat") else str(val)


def _normalize_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            pass
    return []


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class CreateFrameworkRequest(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    framework_type: str = Field(
        pattern="^(NATIONAL|IGCSE|IB|BRITISH|AMERICAN|UNIVERSITY|CUSTOM)$"
    )
    name_ar: str = Field(min_length=2, max_length=180)
    name_en: str = Field(min_length=2, max_length=180)
    authority_name: str | None = Field(default=None, max_length=180)
    description_ar: str | None = None
    description_en: str | None = None
    cover_image_url: str | None = None
    standards_tags: list[str] = Field(default_factory=list)
    is_default: bool = False


class UpdateFrameworkRequest(BaseModel):
    framework_type: str | None = Field(
        default=None,
        pattern="^(NATIONAL|IGCSE|IB|BRITISH|AMERICAN|UNIVERSITY|CUSTOM)$",
    )
    name_ar: str | None = Field(default=None, min_length=2, max_length=180)
    name_en: str | None = Field(default=None, min_length=2, max_length=180)
    authority_name: str | None = Field(default=None, max_length=180)
    description_ar: str | None = None
    description_en: str | None = None
    cover_image_url: str | None = None
    standards_tags: list[str] | None = None
    is_default: bool | None = None
    is_active: bool | None = None


class CreateCurriculumRequest(BaseModel):
    campus_id: str | None = None
    framework_id: str
    program_grade_id: str | None = None
    subject_id: str | None = None
    lms_course_id: str | None = None
    academic_year_id: str | None = None
    grade_code: str = Field(min_length=2, max_length=24)
    sector_scope: str = Field(default="BOTH", pattern="^(PRIVATE|PUBLIC|BOTH)$")
    code: str = Field(min_length=3, max_length=60)
    title_ar: str = Field(min_length=2, max_length=220)
    title_en: str = Field(min_length=2, max_length=220)
    overview_ar: str | None = None
    overview_en: str | None = None
    study_packet_media_url: str | None = None
    cover_image_url: str | None = None
    standards_tags: list[str] = Field(default_factory=list)


class UpdateCurriculumRequest(BaseModel):
    framework_id: str | None = None
    program_grade_id: str | None = None
    subject_id: str | None = None
    academic_year_id: str | None = None
    grade_code: str | None = Field(default=None, min_length=2, max_length=24)
    sector_scope: str | None = Field(default=None, pattern="^(PRIVATE|PUBLIC|BOTH)$")
    title_ar: str | None = Field(default=None, min_length=2, max_length=220)
    title_en: str | None = Field(default=None, min_length=2, max_length=220)
    overview_ar: str | None = None
    overview_en: str | None = None
    study_packet_media_url: str | None = None
    cover_image_url: str | None = None
    standards_tags: list[str] | None = None
    approval_status: str | None = Field(
        default=None, pattern="^(DRAFT|SUBMITTED|APPROVED|ARCHIVED)$"
    )


class CreateUnitRequest(BaseModel):
    unit_no: int = Field(ge=1, le=200)
    parent_unit_id: str | None = None
    sort_order: int = Field(default=1, ge=1, le=500)
    lms_module_id: str | None = None
    title_ar: str = Field(min_length=2, max_length=220)
    title_en: str = Field(min_length=2, max_length=220)
    description_en: str | None = None
    description_ar: str | None = None
    planned_week_start: int = Field(default=1, ge=1, le=52)
    planned_week_end: int = Field(default=2, ge=1, le=52)
    learning_objectives: list[str] = Field(default_factory=list)
    standards_codes: list[str] = Field(default_factory=list)
    study_packet_media_url: str | None = None


class UpdateUnitRequest(BaseModel):
    unit_no: int | None = Field(default=None, ge=1, le=200)
    parent_unit_id: str | None = None
    sort_order: int | None = Field(default=None, ge=1, le=500)
    title_ar: str | None = Field(default=None, min_length=2, max_length=220)
    title_en: str | None = Field(default=None, min_length=2, max_length=220)
    description_en: str | None = None
    description_ar: str | None = None
    planned_week_start: int | None = Field(default=None, ge=1, le=52)
    planned_week_end: int | None = Field(default=None, ge=1, le=52)
    actual_completion_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    learning_objectives: list[str] | None = None
    standards_codes: list[str] | None = None
    study_packet_media_url: str | None = None


class CreateLearningOutcomeRequest(BaseModel):
    standard_code: str = Field(min_length=3, max_length=64)
    statement_ar: str = Field(min_length=4)
    statement_en: str = Field(min_length=4)
    bloom_level: str = Field(
        default="UNDERSTAND",
        pattern="^(REMEMBER|UNDERSTAND|APPLY|ANALYZE|EVALUATE|CREATE)$",
    )
    ministry_required: bool = True
    lms_lesson_ids: list[str] = Field(default_factory=list)
    question_bank_ids: list[str] = Field(default_factory=list)


class UpsertPacingGuideRequest(BaseModel):
    campus_id: str | None = None
    curriculum_id: str
    unit_id: str
    section_id: str | None = None
    week_number: int = Field(ge=1, le=52)
    planned_date: str | None = None
    completed_date: str | None = None
    status: str = Field(default="ON_TRACK", pattern="^(ON_TRACK|AHEAD|DELAYED|COMPLETED)$")
    notes: str | None = Field(default=None, max_length=1000)


class UpdatePacingGuideRequest(BaseModel):
    week_number: int | None = Field(default=None, ge=1, le=52)
    planned_date: str | None = None
    completed_date: str | None = None
    status: str | None = Field(default=None, pattern="^(ON_TRACK|AHEAD|DELAYED|COMPLETED)$")
    notes: str | None = Field(default=None, max_length=1000)


class CreateExternalResourceRequest(BaseModel):
    unit_id: str | None = None
    resource_type: str = Field(default="EXTERNAL_LINK")
    title_en: str = Field(min_length=2, max_length=255)
    title_ar: str = Field(min_length=2, max_length=255)
    description_en: str | None = None
    description_ar: str | None = None
    external_url: str = Field(min_length=10, max_length=2000)
    cover_image_url: str | None = None
    is_downloadable: bool = True
    visibility: str = Field(
        default="STUDENT_PARENT",
        pattern="^(ADMIN_ONLY|TEACHER_ONLY|STUDENT_PARENT|PUBLIC)$",
    )


class UpdateResourceRequest(BaseModel):
    unit_id: str | None = None
    resource_type: str | None = None
    title_en: str | None = Field(default=None, min_length=2, max_length=255)
    title_ar: str | None = Field(default=None, min_length=2, max_length=255)
    description_en: str | None = None
    description_ar: str | None = None
    is_downloadable: bool | None = None
    visibility: str | None = Field(
        default=None, pattern="^(ADMIN_ONLY|TEACHER_ONLY|STUDENT_PARENT|PUBLIC)$"
    )
    sort_order: int | None = Field(default=None, ge=1, le=500)


# ------------------------------------------------------------------
# 1. Curriculum Frameworks Endpoints
# ------------------------------------------------------------------
@curricula_router.get("/frameworks")
async def list_curriculum_frameworks(
    include_inactive: bool = Query(default=False),
    user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    where = "1=1" if include_inactive else "f.is_active = TRUE"
    rows = (
        await db.execute(
            text(
                f"""
                SELECT f.id::text AS id, f.code, f.framework_type, f.name_ar, f.name_en,
                       f.authority_name, f.description_ar, f.description_en,
                       f.cover_image_url, f.standards_tags_json,
                       f.is_default, f.is_active, f.created_at,
                       COUNT(c.id)::int AS curricula_count
                FROM curriculum_frameworks f
                LEFT JOIN curricula c ON c.framework_id = f.id AND COALESCE(c.is_active, TRUE) = TRUE
                WHERE {where}
                GROUP BY f.id
                ORDER BY f.is_default DESC, f.code ASC
                """
            )
        )
    ).mappings().all()
    frameworks = [
        {
            **dict(r),
            "standards_tags": _normalize_list(r.get("standards_tags_json")),
            "created_at": _iso(r.get("created_at")),
        }
        for r in rows
    ]
    return {"frameworks": frameworks, "actor_role": _primary_role(user)}


@curricula_router.post("/frameworks", status_code=status.HTTP_201_CREATED)
async def create_curriculum_framework(
    payload: CreateFrameworkRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"] or not perms["can_approve_units"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Principal / HoD / School Admin may register curriculum frameworks.",
        )
    try:
        cover_url = validate_study_packet_media_url(payload.cover_image_url, tenant.slug)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if payload.is_default:
        await db.execute(text("UPDATE curriculum_frameworks SET is_default = FALSE WHERE is_default = TRUE"))

    fw_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO curriculum_frameworks (
                id, code, framework_type, name_ar, name_en,
                authority_name, description_ar, description_en,
                cover_image_url, standards_tags_json, is_default, created_by
            )
            VALUES (
                CAST(:id AS uuid), :code, :ftype, :name_ar, :name_en,
                :authority, :desc_ar, :desc_en,
                :cover_url, CAST(:tags AS jsonb), :is_default, CAST(:uid AS uuid)
            )
            """
        ),
        {
            "id": fw_id,
            "code": payload.code.strip().upper(),
            "ftype": payload.framework_type,
            "name_ar": payload.name_ar.strip(),
            "name_en": payload.name_en.strip(),
            "authority": payload.authority_name.strip() if payload.authority_name else None,
            "desc_ar": payload.description_ar,
            "desc_en": payload.description_en,
            "cover_url": cover_url,
            "tags": json.dumps([t.strip() for t in payload.standards_tags if t.strip()]),
            "is_default": payload.is_default,
            "uid": user.user_id,
        },
    )
    await db.commit()
    return {
        "id": fw_id,
        "code": payload.code.strip().upper(),
        "framework_type": payload.framework_type,
        "name_en": payload.name_en.strip(),
        "name_ar": payload.name_ar.strip(),
        "cover_image_url": cover_url,
        "standards_tags": [t.strip() for t in payload.standards_tags if t.strip()],
    }


@curricula_router.patch("/frameworks/{framework_id}")
async def update_curriculum_framework(
    framework_id: UUID,
    payload: UpdateFrameworkRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"] or not perms["can_approve_units"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role to edit framework.")

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"fid": str(framework_id)}
    if payload.framework_type is not None:
        sets.append("framework_type = :ftype")
        params["ftype"] = payload.framework_type
    if payload.name_en is not None:
        sets.append("name_en = :name_en")
        params["name_en"] = payload.name_en.strip()
    if payload.name_ar is not None:
        sets.append("name_ar = :name_ar")
        params["name_ar"] = payload.name_ar.strip()
    if payload.authority_name is not None:
        sets.append("authority_name = :authority_name")
        params["authority_name"] = payload.authority_name.strip() or None
    if payload.description_en is not None:
        sets.append("description_en = :description_en")
        params["description_en"] = payload.description_en
    if payload.description_ar is not None:
        sets.append("description_ar = :description_ar")
        params["description_ar"] = payload.description_ar
    if payload.cover_image_url is not None:
        try:
            params["cover_url"] = validate_study_packet_media_url(payload.cover_image_url, tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sets.append("cover_image_url = :cover_url")
    if payload.standards_tags is not None:
        sets.append("standards_tags_json = CAST(:tags AS jsonb)")
        params["tags"] = json.dumps([t.strip() for t in payload.standards_tags if t.strip()])
    if payload.is_default is not None:
        if payload.is_default:
            await db.execute(text("UPDATE curriculum_frameworks SET is_default = FALSE WHERE is_default = TRUE"))
        sets.append("is_default = :is_default")
        params["is_default"] = payload.is_default
    if payload.is_active is not None:
        sets.append("is_active = :is_active")
        params["is_active"] = payload.is_active

    row = (
        await db.execute(
            text(
                f"""
                UPDATE curriculum_frameworks
                SET {', '.join(sets)}
                WHERE id = CAST(:fid AS uuid)
                RETURNING id::text AS id, code, framework_type, name_en, name_ar,
                          authority_name, description_en, description_ar,
                          cover_image_url, standards_tags_json, is_default, is_active
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Curriculum framework not found.")
    await db.commit()
    return {**dict(row), "standards_tags": _normalize_list(row.get("standards_tags_json"))}


@curricula_router.post("/frameworks/{framework_id}/cover")
async def upload_framework_cover(
    framework_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    raw = await file.read()
    try:
        _, disk_name, mime_type, sha256_hex, _ = validate_curriculum_file_bytes(
            file.filename or "cover.png",
            raw,
            file.content_type,
            allowed_extensions=ALLOWED_IMAGE_EXTENSIONS,
            max_bytes=MAX_COVER_IMAGE_BYTES,
        )
        disk_dir, url_prefix = resolve_confined_curricula_dir(tenant.slug, "covers", "frameworks")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    disk_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (disk_dir / disk_name).resolve()
    if not dest_path.is_relative_to(disk_dir):
        raise HTTPException(status_code=400, detail="Invalid cover destination path.")
    dest_path.write_bytes(raw)
    cover_url = f"{url_prefix}/{disk_name}"

    row = (
        await db.execute(
            text(
                """
                UPDATE curriculum_frameworks
                SET cover_image_url = :cover_url, updated_at = NOW()
                WHERE id = CAST(:fid AS uuid)
                RETURNING id::text AS id, cover_image_url
                """
            ),
            {"cover_url": cover_url, "fid": str(framework_id)},
        )
    ).mappings().first()
    if not row:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=404, detail="Curriculum framework not found.")
    await db.commit()
    return {"id": row["id"], "cover_image_url": cover_url, "mime_type": mime_type, "sha256_hash": sha256_hex}


@curricula_router.delete("/frameworks/{framework_id}")
async def delete_curriculum_framework(
    framework_id: str,
    _user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text(
            "UPDATE curriculum_frameworks SET is_active = FALSE, updated_at = NOW() "
            "WHERE id = CAST(:fid AS uuid) RETURNING id::text"
        ),
        {"fid": framework_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Framework not found.")
    await db.commit()
    return {"status": "deactivated", "framework_id": framework_id}


# ------------------------------------------------------------------
# 2. Units, Learning Outcomes & Pacing Static-Prefix Routes
#    (Declared BEFORE `/{curriculum_id}` to avoid path shadowing)
# ------------------------------------------------------------------
@curricula_router.get("/units")
async def list_curriculum_units(
    curriculum_id: str | None = None,
    _user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if curriculum_id:
        conds.append("u.curriculum_id = CAST(:cid AS uuid)")
        params["cid"] = curriculum_id
    rows = (
        await db.execute(
            text(
                f"""
                SELECT u.id::text AS id, u.curriculum_id::text AS curriculum_id,
                       u.parent_unit_id::text AS parent_unit_id,
                       u.sort_order,
                       c.code AS curriculum_code, c.grade_code,
                       u.unit_no, u.title_en, u.title_ar,
                       u.description_en, u.description_ar,
                       u.planned_week_start, u.planned_week_end,
                       u.actual_completion_pct::float AS actual_completion_pct,
                       u.lesson_plan_status,
                       u.learning_objectives_json, u.standards_codes_json,
                       u.study_packet_media_url,
                       COUNT(DISTINCT r.id)::int AS resources_count
                FROM curriculum_units u
                JOIN curricula c ON c.id = u.curriculum_id
                LEFT JOIN curriculum_resources r ON r.unit_id = u.id
                WHERE {' AND '.join(conds)}
                GROUP BY u.id, c.code, c.grade_code
                ORDER BY c.code, u.parent_unit_id NULLS FIRST, u.sort_order, u.unit_no
                LIMIT 500
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "learning_objectives": _normalize_list(r.get("learning_objectives_json")),
            "standards_codes": _normalize_list(r.get("standards_codes_json")),
        }
        for r in rows
    ]


@curricula_router.patch("/units/{unit_id}")
async def update_curriculum_unit(
    unit_id: UUID,
    payload: UpdateUnitRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=403, detail="Read-only role cannot edit units.")

    existing = (
        await db.execute(
            text(
                "SELECT id::text, planned_week_start, planned_week_end FROM curriculum_units WHERE id = CAST(:uid AS uuid)"
            ),
            {"uid": str(unit_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Curriculum unit not found.")

    w_start = payload.planned_week_start if payload.planned_week_start is not None else int(existing["planned_week_start"])
    w_end = payload.planned_week_end if payload.planned_week_end is not None else int(existing["planned_week_end"])
    if w_end < w_start:
        raise HTTPException(status_code=400, detail="planned_week_end must be >= planned_week_start.")

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"uid": str(unit_id)}
    for col in ("unit_no", "sort_order", "description_en", "description_ar", "planned_week_start", "planned_week_end", "actual_completion_pct"):
        val = getattr(payload, col)
        if val is not None:
            sets.append(f"{col} = :{col}")
            params[col] = val
    if payload.title_en is not None:
        sets.append("title_en = :title_en")
        params["title_en"] = payload.title_en.strip()
    if payload.title_ar is not None:
        sets.append("title_ar = :title_ar")
        params["title_ar"] = payload.title_ar.strip()
    if payload.parent_unit_id is not None:
        if payload.parent_unit_id == str(unit_id):
            raise HTTPException(status_code=400, detail="A unit cannot be its own parent.")
        sets.append("parent_unit_id = CAST(:parent_unit_id AS uuid)")
        params["parent_unit_id"] = payload.parent_unit_id or None
    if payload.learning_objectives is not None:
        sets.append("learning_objectives_json = CAST(:obj_json AS jsonb)")
        params["obj_json"] = json.dumps([o.strip() for o in payload.learning_objectives if o.strip()])
    if payload.standards_codes is not None:
        sets.append("standards_codes_json = CAST(:std_json AS jsonb)")
        params["std_json"] = json.dumps([s.strip() for s in payload.standards_codes if s.strip()])
    if payload.study_packet_media_url is not None:
        try:
            params["packet_url"] = validate_study_packet_media_url(payload.study_packet_media_url, tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sets.append("study_packet_media_url = :packet_url")

    row = (
        await db.execute(
            text(
                f"""
                UPDATE curriculum_units
                SET {', '.join(sets)}
                WHERE id = CAST(:uid AS uuid)
                RETURNING id::text AS id, curriculum_id::text AS curriculum_id,
                          parent_unit_id::text AS parent_unit_id, unit_no, sort_order,
                          title_en, title_ar, description_en, description_ar,
                          planned_week_start, planned_week_end,
                          actual_completion_pct::float AS actual_completion_pct,
                          lesson_plan_status, learning_objectives_json, standards_codes_json
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "learning_objectives": _normalize_list(row.get("learning_objectives_json")),
        "standards_codes": _normalize_list(row.get("standards_codes_json")),
    }


@curricula_router.delete("/units/{unit_id}")
async def delete_curriculum_unit(
    unit_id: UUID,
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=403, detail="Read-only role cannot delete units.")
    res = await db.execute(
        text("DELETE FROM curriculum_units WHERE id = CAST(:uid AS uuid) RETURNING id::text"),
        {"uid": str(unit_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Curriculum unit not found.")
    await db.commit()
    return {"status": "deleted", "unit_id": str(unit_id)}


@curricula_router.post("/units/{unit_id}/sign-off")
async def sign_off_curriculum_unit(
    unit_id: str,
    user: AuthenticatedUser = Depends(_require_curricula_access("approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text, lesson_plan_status, submitted_by_user_id::text
                FROM curriculum_units
                WHERE id = CAST(:uid AS uuid)
                """
            ),
            {"uid": unit_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum unit not found.")

    try:
        result = validate_curriculum_unit_signoff(
            current_status=row["lesson_plan_status"],
            submitted_by_user_id=row["submitted_by_user_id"],
            approver_user_id=user.user_id,
            approver_role=_primary_role(user),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    await db.execute(
        text(
            """
            UPDATE curriculum_units
            SET lesson_plan_status = 'SIGNED_OFF',
                signed_off_by_user_id = CAST(:approver AS uuid),
                signed_off_at = NOW(),
                updated_at = NOW()
            WHERE id = CAST(:uid AS uuid)
            """
        ),
        {"approver": user.user_id, "uid": unit_id},
    )
    await db.commit()
    return {"unit_id": unit_id, **result}


@curricula_router.post("/units/{unit_id}/outcomes", status_code=status.HTTP_201_CREATED)
async def add_learning_outcome(
    unit_id: str,
    payload: CreateLearningOutcomeRequest,
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if not perms["can_tag_outcomes"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role cannot tag learning outcomes.")
    outcome_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO learning_outcomes (
                id, unit_id, standard_code, statement_ar, statement_en,
                bloom_level, ministry_required, lms_lesson_ids_json, question_bank_ids_json
            )
            VALUES (
                CAST(:id AS uuid), CAST(:unit_id AS uuid), :std_code, :st_ar, :st_en,
                :bloom, :ministry_req, CAST(:lms_ids AS jsonb), CAST(:qb_ids AS jsonb)
            )
            """
        ),
        {
            "id": outcome_id,
            "unit_id": unit_id,
            "std_code": payload.standard_code.strip().upper(),
            "st_ar": payload.statement_ar.strip(),
            "st_en": payload.statement_en.strip(),
            "bloom": payload.bloom_level,
            "ministry_req": payload.ministry_required,
            "lms_ids": json.dumps(payload.lms_lesson_ids),
            "qb_ids": json.dumps(payload.question_bank_ids),
        },
    )
    await db.commit()
    return {"id": outcome_id, "unit_id": unit_id, "standard_code": payload.standard_code.strip().upper()}


@curricula_router.get("/pacing")
async def list_pacing_guides(
    curriculum_id: UUID | None = Query(default=None),
    unit_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    _user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if curriculum_id:
        conds.append("pg.curriculum_id = CAST(:cid AS uuid)")
        params["cid"] = str(curriculum_id)
    if unit_id:
        conds.append("pg.unit_id = CAST(:uid AS uuid)")
        params["uid"] = str(unit_id)
    if section_id:
        conds.append("pg.section_id = CAST(:sid AS uuid)")
        params["sid"] = str(section_id)
    rows = (
        await db.execute(
            text(
                f"""
                SELECT pg.id::text AS id, pg.campus_id::text AS campus_id,
                       pg.curriculum_id::text AS curriculum_id,
                       pg.unit_id::text AS unit_id, u.unit_no,
                       u.title_en AS unit_title_en, u.title_ar AS unit_title_ar,
                       pg.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       pg.teacher_id::text AS teacher_id,
                       t.full_name_en AS teacher_name_en, t.full_name_ar AS teacher_name_ar,
                       pg.week_number, pg.planned_date::text AS planned_date,
                       pg.completed_date::text AS completed_date, pg.status, pg.notes,
                       pg.updated_at
                FROM pacing_guides pg
                JOIN curriculum_units u ON u.id = pg.unit_id
                LEFT JOIN sections sec ON sec.id = pg.section_id
                LEFT JOIN users t ON t.id = pg.teacher_id
                WHERE {' AND '.join(conds)}
                ORDER BY pg.week_number ASC, u.unit_no ASC
                LIMIT 500
                """
            ),
            params,
        )
    ).mappings().all()
    return [{**dict(r), "updated_at": _iso(r.get("updated_at"))} for r in rows]


@curricula_router.post("/pacing", status_code=status.HTTP_201_CREATED)
async def record_pacing_guide_entry(
    payload: UpsertPacingGuideRequest,
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if not perms["can_edit_pacing"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role cannot update pacing guides.")
    eff_campus = payload.campus_id or _default_campus_id(user)
    if eff_campus:
        assert_campus_access(user, eff_campus)
    pacing_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO pacing_guides (
                id, campus_id, curriculum_id, unit_id, section_id,
                teacher_id, week_number, planned_date, completed_date, status, notes
            )
            VALUES (
                CAST(:id AS uuid), CAST(:campus_id AS uuid), CAST(:cid AS uuid),
                CAST(:uid AS uuid), CAST(:sid AS uuid), CAST(:tid AS uuid),
                :week_no, CAST(:pdate AS date), CAST(:cdate AS date), :status, :notes
            )
            """
        ),
        {
            "id": pacing_id,
            "campus_id": eff_campus,
            "cid": payload.curriculum_id,
            "uid": payload.unit_id,
            "sid": payload.section_id,
            "tid": user.user_id,
            "week_no": payload.week_number,
            "pdate": payload.planned_date,
            "cdate": payload.completed_date,
            "status": payload.status,
            "notes": payload.notes,
        },
    )
    await db.commit()
    return {"id": pacing_id, "status": payload.status, "week_number": payload.week_number}


@curricula_router.patch("/pacing/{pacing_id}")
async def update_pacing_guide_entry(
    pacing_id: UUID,
    payload: UpdatePacingGuideRequest,
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if not perms["can_edit_pacing"]:
        raise HTTPException(status_code=403, detail="Role cannot update pacing guides.")
    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"pid": str(pacing_id)}
    if payload.week_number is not None:
        sets.append("week_number = :week_number")
        params["week_number"] = payload.week_number
    if payload.planned_date is not None:
        sets.append("planned_date = CAST(:pdate AS date)")
        params["pdate"] = payload.planned_date or None
    if payload.completed_date is not None:
        sets.append("completed_date = CAST(:cdate AS date)")
        params["cdate"] = payload.completed_date or None
    if payload.status is not None:
        sets.append("status = :status")
        params["status"] = payload.status
    if payload.notes is not None:
        sets.append("notes = :notes")
        params["notes"] = payload.notes
    row = (
        await db.execute(
            text(
                f"""
                UPDATE pacing_guides SET {', '.join(sets)}
                WHERE id = CAST(:pid AS uuid)
                RETURNING id::text AS id, week_number, planned_date::text AS planned_date,
                          completed_date::text AS completed_date, status, notes
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Pacing guide entry not found.")
    await db.commit()
    return dict(row)


@curricula_router.delete("/pacing/{pacing_id}")
async def delete_pacing_guide_entry(
    pacing_id: UUID,
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if not perms["can_edit_pacing"]:
        raise HTTPException(status_code=403, detail="Role cannot delete pacing guides.")
    res = await db.execute(
        text("DELETE FROM pacing_guides WHERE id = CAST(:pid AS uuid) RETURNING id::text"),
        {"pid": str(pacing_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Pacing guide entry not found.")
    await db.commit()
    return {"status": "deleted", "pacing_id": str(pacing_id)}


# ------------------------------------------------------------------
# 3. Curriculum Resources Streaming, Update & Delete (Static `/resources/...`)
# ------------------------------------------------------------------
@curricula_router.get("/resources/{resource_id}/stream")
async def stream_curriculum_resource(
    resource_id: UUID,
    download: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Authenticated inline textbook/document stream for browser PDF reader preview."""
    row = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.campus_id::text AS campus_id,
                       r.original_filename, r.storage_path, r.mime_type,
                       r.is_downloadable, r.visibility, r.sha256_hash, r.page_count
                FROM curriculum_resources r
                WHERE r.id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"rid": str(resource_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Curriculum resource not found.")

    if row["campus_id"]:
        assert_campus_access(user, row["campus_id"])

    vis = str(row["visibility"] or "STUDENT_PARENT").upper()
    if _is_parent_or_student_only(user) and vis not in {"STUDENT_PARENT", "PUBLIC"}:
        raise HTTPException(status_code=403, detail="You are not authorized to access this resource.")
    if _is_teacher_only(user) and vis == "ADMIN_ONLY":
        raise HTTPException(status_code=403, detail="This resource is restricted to administration.")

    if download and not bool(row["is_downloadable"]) and _is_parent_or_student_only(user):
        raise HTTPException(
            status_code=403,
            detail="Download is disabled for this resource; inline reading only.",
        )

    if not row["storage_path"]:
        raise HTTPException(status_code=400, detail="Resource is an external link with no stored file.")

    try:
        disk_path = resolve_confined_curricula_file(tenant.slug, row["storage_path"])
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    if not disk_path.is_file():
        raise HTTPException(status_code=404, detail="Stored curriculum resource file is missing.")

    raw_bytes = disk_path.read_bytes()
    disp_mode = "attachment" if download else "inline"
    safe_filename = sanitize_display_filename(row["original_filename"] or disk_path.name)
    headers = {
        "Content-Disposition": f'{disp_mode}; filename="{safe_filename}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=300",
        "Accept-Ranges": "bytes",
        "X-Resource-Downloadable": "true" if row["is_downloadable"] else "false",
    }
    if row.get("sha256_hash"):
        headers["X-Content-SHA256"] = str(row["sha256_hash"])
    if row.get("page_count") is not None:
        headers["X-Document-Page-Count"] = str(row["page_count"])

    return Response(
        content=raw_bytes,
        media_type=row["mime_type"] or "application/octet-stream",
        headers=headers,
    )


@curricula_router.patch("/resources/{resource_id}")
async def update_curriculum_resource(
    resource_id: UUID,
    payload: UpdateResourceRequest,
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=403, detail="Read-only role cannot edit resources.")
    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"rid": str(resource_id)}
    if payload.unit_id is not None:
        sets.append("unit_id = CAST(:unit_id AS uuid)")
        params["unit_id"] = payload.unit_id or None
    if payload.resource_type is not None:
        rtype = payload.resource_type.strip().upper()
        if rtype not in VALID_RESOURCE_TYPES:
            raise HTTPException(status_code=400, detail=f"Invalid resource_type '{rtype}'.")
        sets.append("resource_type = :rtype")
        params["rtype"] = rtype
    if payload.title_en is not None:
        sets.append("title_en = :title_en")
        params["title_en"] = payload.title_en.strip()
    if payload.title_ar is not None:
        sets.append("title_ar = :title_ar")
        params["title_ar"] = payload.title_ar.strip()
    if payload.description_en is not None:
        sets.append("description_en = :description_en")
        params["description_en"] = payload.description_en
    if payload.description_ar is not None:
        sets.append("description_ar = :description_ar")
        params["description_ar"] = payload.description_ar
    if payload.is_downloadable is not None:
        sets.append("is_downloadable = :is_downloadable")
        params["is_downloadable"] = payload.is_downloadable
    if payload.visibility is not None:
        sets.append("visibility = :visibility")
        params["visibility"] = payload.visibility
    if payload.sort_order is not None:
        sets.append("sort_order = :sort_order")
        params["sort_order"] = payload.sort_order

    row = (
        await db.execute(
            text(
                f"""
                UPDATE curriculum_resources
                SET {', '.join(sets)}
                WHERE id = CAST(:rid AS uuid)
                RETURNING id::text AS id, curriculum_id::text AS curriculum_id,
                          unit_id::text AS unit_id, resource_type, title_en, title_ar,
                          original_filename, storage_path, external_url, cover_image_url,
                          mime_type, size_bytes, page_count, is_downloadable, visibility, sort_order
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Curriculum resource not found.")
    await db.commit()
    return {**dict(row), "stream_url": f"/api/v1/curricula/resources/{row['id']}/stream"}


@curricula_router.delete("/resources/{resource_id}")
async def delete_curriculum_resource(
    resource_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=403, detail="Read-only role cannot delete resources.")

    row = (
        await db.execute(
            text(
                "DELETE FROM curriculum_resources WHERE id = CAST(:rid AS uuid) "
                "RETURNING id::text AS id, storage_path"
            ),
            {"rid": str(resource_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Curriculum resource not found.")
    await db.commit()

    if row.get("storage_path"):
        try:
            disk_path = resolve_confined_curricula_file(tenant.slug, row["storage_path"])
            disk_path.unlink(missing_ok=True)
        except Exception:
            pass
    return {"status": "deleted", "resource_id": str(resource_id)}


# ------------------------------------------------------------------
# 4. Role-Scoped Control Panels (Phase E3 Preserved)
# ------------------------------------------------------------------
@curricula_router.get("/panels/{panel_role}")
async def get_role_curriculum_panel(
    panel_role: str,
    grade_code: str | None = Query(default=None),
    user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns RBAC-enforced Curriculum Control Panel payload for Ministry, Principal/HoD, Teacher, or Parent/Student."""
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    requested = panel_role.strip().upper().replace("-", "_")
    allowed_map = {
        "MINISTRY": "MINISTRY_AUDITOR",
        "MINISTRY_AUDITOR": "MINISTRY_AUDITOR",
        "PRINCIPAL": "PRINCIPAL_HOD",
        "PRINCIPAL_HOD": "PRINCIPAL_HOD",
        "TEACHER": "TEACHER",
        "PARENT_STUDENT": "PARENT_STUDENT",
    }
    target_panel = allowed_map.get(requested)
    if not target_panel:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown panel '{panel_role}'.")

    if target_panel == "PRINCIPAL_HOD" and perms["panel"] != "PRINCIPAL_HOD":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Principal/HoD panel requires leadership role.")
    if target_panel == "MINISTRY_AUDITOR" and perms["panel"] not in {"MINISTRY_AUDITOR", "PRINCIPAL_HOD"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ministry compliance heatmap requires Auditor or Principal role.")

    params: dict[str, Any] = {}
    where_clauses = ["COALESCE(c.is_active, TRUE) = TRUE"]
    if grade_code:
        where_clauses.append("c.grade_code = :grade_code")
        params["grade_code"] = validate_curriculum_grade_code(grade_code)
    if not user.has_all_campus_access and perms["panel"] not in {"MINISTRY_AUDITOR"}:
        if user.campus_ids:
            where_clauses.append("(c.campus_id IS NULL OR c.campus_id = ANY(CAST(:allowed_campuses AS uuid[])))")
            params["allowed_campuses"] = user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT c.id::text, c.code, c.grade_code, c.sector_scope, c.title_ar, c.title_en,
                       c.approval_status, c.study_packet_media_url, c.cover_image_url,
                       f.framework_type, f.name_ar AS framework_ar, f.name_en AS framework_en,
                       COUNT(DISTINCT u.id)::int AS total_units,
                       COUNT(DISTINCT u.id) FILTER (WHERE u.lesson_plan_status = 'SIGNED_OFF')::int AS signed_off_units,
                       COUNT(DISTINCT lo.id) FILTER (WHERE lo.ministry_required)::int AS ministry_outcomes_total,
                       COUNT(DISTINCT lo.id) FILTER (WHERE lo.ministry_required AND lo.mastery_pct >= 70)::int AS ministry_outcomes_covered
                FROM curricula c
                JOIN curriculum_frameworks f ON f.id = c.framework_id
                LEFT JOIN curriculum_units u ON u.curriculum_id = c.id
                LEFT JOIN learning_outcomes lo ON lo.unit_id = u.id
                WHERE {' AND '.join(where_clauses)}
                GROUP BY c.id, f.id
                ORDER BY c.grade_code ASC, c.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    items = [dict(r) for r in rows]
    response: dict[str, Any] = {
        "panel": target_panel,
        "permissions": perms,
        "curricula": items,
    }
    if target_panel in {"MINISTRY_AUDITOR", "PRINCIPAL_HOD"}:
        response["compliance_heatmap"] = compute_ministry_compliance_heatmap(items)
    return response


# ------------------------------------------------------------------
# 5. Curricula Master-Detail CRUD, Resources Upload & Branded PDF Export
# ------------------------------------------------------------------
@curricula_router.get("")
async def list_curricula(
    framework_id: UUID | None = Query(default=None),
    grade_code: str | None = Query(default=None),
    subject_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["COALESCE(c.is_active, TRUE) = TRUE"]
    params: dict[str, Any] = {}
    if framework_id:
        conds.append("c.framework_id = CAST(:fw_id AS uuid)")
        params["fw_id"] = str(framework_id)
    if grade_code:
        conds.append("c.grade_code = :gcode")
        params["gcode"] = grade_code.strip().upper()
    if subject_id:
        conds.append("c.subject_id = CAST(:subj_id AS uuid)")
        params["subj_id"] = str(subject_id)
    if search and search.strip():
        conds.append("(c.code ILIKE :q OR c.title_en ILIKE :q OR c.title_ar ILIKE :q)")
        params["q"] = f"%{search.strip()}%"
    if not user.has_all_campus_access and user.campus_ids:
        conds.append("(c.campus_id IS NULL OR c.campus_id = ANY(CAST(:allowed_campuses AS uuid[])))")
        params["allowed_campuses"] = user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT c.id::text AS id, c.campus_id::text AS campus_id,
                       c.framework_id::text AS framework_id,
                       f.code AS framework_code, f.framework_type,
                       f.name_en AS framework_name_en, f.name_ar AS framework_name_ar,
                       c.program_grade_id::text AS program_grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       c.subject_id::text AS subject_id,
                       sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       sc.color_hex AS subject_color_hex,
                       c.academic_year_id::text AS academic_year_id,
                       c.grade_code, c.sector_scope, c.code,
                       c.title_en, c.title_ar, c.overview_en, c.overview_ar,
                       c.cover_image_url, c.standards_tags_json,
                       c.study_packet_media_url, c.approval_status, c.created_at,
                       COUNT(DISTINCT u.id)::int AS units_count,
                       COUNT(DISTINCT r.id)::int AS resources_count,
                       COALESCE(ROUND(AVG(u.actual_completion_pct)::numeric, 1), 0)::float AS avg_completion_pct
                FROM curricula c
                JOIN curriculum_frameworks f ON f.id = c.framework_id
                LEFT JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                LEFT JOIN subjects_courses sc ON sc.id = c.subject_id
                LEFT JOIN curriculum_units u ON u.curriculum_id = c.id
                LEFT JOIN curriculum_resources r ON r.curriculum_id = c.id
                WHERE {' AND '.join(conds)}
                GROUP BY c.id, f.id, pg.id, sc.id
                ORDER BY c.created_at DESC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "standards_tags": _normalize_list(r.get("standards_tags_json")),
            "created_at": _iso(r.get("created_at")),
        }
        for r in rows
    ]


@curricula_router.post("", status_code=status.HTTP_201_CREATED)
async def create_curriculum(
    payload: CreateCurriculumRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Read-only role cannot create curricula.")

    try:
        grade_code = validate_curriculum_grade_code(payload.grade_code)
        packet_url = validate_study_packet_media_url(payload.study_packet_media_url, tenant.slug)
        cover_url = validate_study_packet_media_url(payload.cover_image_url, tenant.slug)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    eff_campus = payload.campus_id or _default_campus_id(user)
    if eff_campus:
        assert_campus_access(user, eff_campus)

    cur_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO curricula (
                id, campus_id, framework_id, program_grade_id, subject_id, lms_course_id,
                academic_year_id, grade_code, sector_scope, code, title_ar, title_en,
                overview_ar, overview_en, study_packet_media_url, cover_image_url,
                standards_tags_json, created_by
            )
            VALUES (
                CAST(:id AS uuid), CAST(:campus_id AS uuid), CAST(:fw_id AS uuid),
                CAST(:pg_id AS uuid), CAST(:subj_id AS uuid), CAST(:lms_id AS uuid),
                CAST(:ay_id AS uuid), :grade_code, :sector_scope, :code, :title_ar, :title_en,
                :ov_ar, :ov_en, :packet_url, :cover_url,
                CAST(:tags AS jsonb), CAST(:uid AS uuid)
            )
            """
        ),
        {
            "id": cur_id,
            "campus_id": eff_campus,
            "fw_id": payload.framework_id,
            "pg_id": payload.program_grade_id,
            "subj_id": payload.subject_id,
            "lms_id": payload.lms_course_id,
            "ay_id": payload.academic_year_id,
            "grade_code": grade_code,
            "sector_scope": payload.sector_scope,
            "code": payload.code.strip().upper(),
            "title_ar": payload.title_ar.strip(),
            "title_en": payload.title_en.strip(),
            "ov_ar": payload.overview_ar,
            "ov_en": payload.overview_en,
            "packet_url": packet_url,
            "cover_url": cover_url,
            "tags": json.dumps([t.strip() for t in payload.standards_tags if t.strip()]),
            "uid": user.user_id,
        },
    )
    await db.commit()
    return {
        "id": cur_id,
        "grade_code": grade_code,
        "code": payload.code.strip().upper(),
        "title_en": payload.title_en.strip(),
        "title_ar": payload.title_ar.strip(),
        "cover_image_url": cover_url,
        "standards_tags": [t.strip() for t in payload.standards_tags if t.strip()],
    }


@curricula_router.get("/{curriculum_id}")
async def get_curriculum_detail(
    curriculum_id: UUID,
    user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cur = (
        await db.execute(
            text(
                """
                SELECT c.id::text AS id, c.campus_id::text AS campus_id,
                       c.framework_id::text AS framework_id,
                       f.code AS framework_code, f.framework_type,
                       f.name_en AS framework_name_en, f.name_ar AS framework_name_ar,
                       f.authority_name,
                       c.program_grade_id::text AS program_grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       c.subject_id::text AS subject_id,
                       sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       sc.color_hex AS subject_color_hex,
                       c.academic_year_id::text AS academic_year_id,
                       c.grade_code, c.sector_scope, c.code,
                       c.title_en, c.title_ar, c.overview_en, c.overview_ar,
                       c.cover_image_url, c.standards_tags_json,
                       c.study_packet_media_url, c.approval_status, c.created_at
                FROM curricula c
                JOIN curriculum_frameworks f ON f.id = c.framework_id
                LEFT JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                LEFT JOIN subjects_courses sc ON sc.id = c.subject_id
                WHERE c.id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"cid": str(curriculum_id)},
        )
    ).mappings().first()
    if not cur:
        raise HTTPException(status_code=404, detail="Curriculum not found.")
    if cur["campus_id"]:
        assert_campus_access(user, cur["campus_id"])

    units_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, curriculum_id::text AS curriculum_id,
                       parent_unit_id::text AS parent_unit_id,
                       unit_no, sort_order, title_en, title_ar,
                       description_en, description_ar,
                       planned_week_start, planned_week_end,
                       actual_completion_pct::float AS actual_completion_pct,
                       lesson_plan_status, learning_objectives_json,
                       standards_codes_json, study_packet_media_url
                FROM curriculum_units
                WHERE curriculum_id = CAST(:cid AS uuid)
                ORDER BY parent_unit_id NULLS FIRST, sort_order ASC, unit_no ASC
                """
            ),
            {"cid": str(curriculum_id)},
        )
    ).mappings().all()

    outcomes_rows = (
        await db.execute(
            text(
                """
                SELECT lo.id::text AS id, lo.unit_id::text AS unit_id,
                       lo.standard_code, lo.statement_en, lo.statement_ar,
                       lo.bloom_level, lo.ministry_required, lo.mastery_pct::float AS mastery_pct
                FROM learning_outcomes lo
                JOIN curriculum_units u ON u.id = lo.unit_id
                WHERE u.curriculum_id = CAST(:cid AS uuid)
                ORDER BY lo.standard_code ASC
                """
            ),
            {"cid": str(curriculum_id)},
        )
    ).mappings().all()

    res_vis_cond = ""
    if _is_parent_or_student_only(user):
        res_vis_cond = "AND visibility IN ('STUDENT_PARENT', 'PUBLIC')"
    elif _is_teacher_only(user):
        res_vis_cond = "AND visibility <> 'ADMIN_ONLY'"

    resources_rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, curriculum_id::text AS curriculum_id,
                       unit_id::text AS unit_id, resource_type,
                       title_en, title_ar, description_en, description_ar,
                       original_filename, storage_path, external_url, cover_image_url,
                       mime_type, size_bytes, sha256_hash, page_count,
                       is_downloadable, visibility, sort_order, created_at
                FROM curriculum_resources
                WHERE curriculum_id = CAST(:cid AS uuid) {res_vis_cond}
                ORDER BY sort_order ASC, created_at DESC
                """
            ),
            {"cid": str(curriculum_id)},
        )
    ).mappings().all()

    pacing_rows = (
        await db.execute(
            text(
                """
                SELECT pg.id::text AS id, pg.unit_id::text AS unit_id,
                       pg.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       pg.week_number, pg.planned_date::text AS planned_date,
                       pg.completed_date::text AS completed_date, pg.status, pg.notes
                FROM pacing_guides pg
                LEFT JOIN sections sec ON sec.id = pg.section_id
                WHERE pg.curriculum_id = CAST(:cid AS uuid)
                ORDER BY pg.week_number ASC
                """
            ),
            {"cid": str(curriculum_id)},
        )
    ).mappings().all()

    outcomes_by_unit: dict[str, list[dict[str, Any]]] = {}
    for o in outcomes_rows:
        outcomes_by_unit.setdefault(o["unit_id"], []).append(dict(o))

    units_list = [
        {
            **dict(u),
            "learning_objectives": _normalize_list(u.get("learning_objectives_json")),
            "standards_codes": _normalize_list(u.get("standards_codes_json")),
            "outcomes": outcomes_by_unit.get(u["id"], []),
        }
        for u in units_rows
    ]

    resources_list = [
        {
            **dict(r),
            "created_at": _iso(r.get("created_at")),
            "stream_url": f"/api/v1/curricula/resources/{r['id']}/stream" if r.get("storage_path") else None,
        }
        for r in resources_rows
    ]

    return {
        **dict(cur),
        "standards_tags": _normalize_list(cur.get("standards_tags_json")),
        "created_at": _iso(cur.get("created_at")),
        "units": units_list,
        "resources": resources_list,
        "pacing_guides": [dict(p) for p in pacing_rows],
    }


@curricula_router.patch("/{curriculum_id}")
async def update_curriculum(
    curriculum_id: UUID,
    payload: UpdateCurriculumRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=403, detail="Read-only role cannot edit curricula.")

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"cid": str(curriculum_id)}

    if payload.framework_id is not None:
        sets.append("framework_id = CAST(:framework_id AS uuid)")
        params["framework_id"] = payload.framework_id
    if payload.program_grade_id is not None:
        sets.append("program_grade_id = CAST(:program_grade_id AS uuid)")
        params["program_grade_id"] = payload.program_grade_id or None
    if payload.subject_id is not None:
        sets.append("subject_id = CAST(:subject_id AS uuid)")
        params["subject_id"] = payload.subject_id or None
    if payload.academic_year_id is not None:
        sets.append("academic_year_id = CAST(:academic_year_id AS uuid)")
        params["academic_year_id"] = payload.academic_year_id or None
    if payload.grade_code is not None:
        try:
            params["grade_code"] = validate_curriculum_grade_code(payload.grade_code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sets.append("grade_code = :grade_code")
    if payload.sector_scope is not None:
        sets.append("sector_scope = :sector_scope")
        params["sector_scope"] = payload.sector_scope
    if payload.title_en is not None:
        sets.append("title_en = :title_en")
        params["title_en"] = payload.title_en.strip()
    if payload.title_ar is not None:
        sets.append("title_ar = :title_ar")
        params["title_ar"] = payload.title_ar.strip()
    if payload.overview_en is not None:
        sets.append("overview_en = :overview_en")
        params["overview_en"] = payload.overview_en
    if payload.overview_ar is not None:
        sets.append("overview_ar = :overview_ar")
        params["overview_ar"] = payload.overview_ar
    if payload.study_packet_media_url is not None:
        try:
            params["packet_url"] = validate_study_packet_media_url(payload.study_packet_media_url, tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sets.append("study_packet_media_url = :packet_url")
    if payload.cover_image_url is not None:
        try:
            params["cover_url"] = validate_study_packet_media_url(payload.cover_image_url, tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sets.append("cover_image_url = :cover_url")
    if payload.standards_tags is not None:
        sets.append("standards_tags_json = CAST(:tags AS jsonb)")
        params["tags"] = json.dumps([t.strip() for t in payload.standards_tags if t.strip()])
    if payload.approval_status is not None:
        sets.append("approval_status = :approval_status")
        params["approval_status"] = payload.approval_status

    row = (
        await db.execute(
            text(
                f"""
                UPDATE curricula
                SET {', '.join(sets)}
                WHERE id = CAST(:cid AS uuid)
                RETURNING id::text AS id, code, grade_code, title_en, title_ar,
                          overview_en, overview_ar, cover_image_url, standards_tags_json, approval_status
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Curriculum not found.")
    await db.commit()
    return {**dict(row), "standards_tags": _normalize_list(row.get("standards_tags_json"))}


@curricula_router.post("/{curriculum_id}/cover")
async def upload_curriculum_cover(
    curriculum_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    raw = await file.read()
    try:
        _, disk_name, mime_type, sha256_hex, _ = validate_curriculum_file_bytes(
            file.filename or "cover.png",
            raw,
            file.content_type,
            allowed_extensions=ALLOWED_IMAGE_EXTENSIONS,
            max_bytes=MAX_COVER_IMAGE_BYTES,
        )
        disk_dir, url_prefix = resolve_confined_curricula_dir(tenant.slug, "covers", str(curriculum_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    disk_dir.mkdir(parents=True, exist_ok=True)
    dest = (disk_dir / disk_name).resolve()
    if not dest.is_relative_to(disk_dir):
        raise HTTPException(status_code=400, detail="Invalid cover path.")
    dest.write_bytes(raw)
    cover_url = f"{url_prefix}/{disk_name}"

    row = (
        await db.execute(
            text(
                """
                UPDATE curricula
                SET cover_image_url = :cover_url, updated_at = NOW()
                WHERE id = CAST(:cid AS uuid)
                RETURNING id::text AS id, cover_image_url
                """
            ),
            {"cover_url": cover_url, "cid": str(curriculum_id)},
        )
    ).mappings().first()
    if not row:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=404, detail="Curriculum not found.")
    await db.commit()
    return {"id": row["id"], "cover_image_url": cover_url, "mime_type": mime_type, "sha256_hash": sha256_hex}


@curricula_router.post("/{curriculum_id}/units", status_code=status.HTTP_201_CREATED)
async def add_curriculum_unit(
    curriculum_id: str,
    payload: CreateUnitRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Read-only role cannot add units.")
    if payload.planned_week_end < payload.planned_week_start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="planned_week_end must be >= planned_week_start.",
        )

    try:
        packet_url = validate_study_packet_media_url(payload.study_packet_media_url, tenant.slug)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    unit_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO curriculum_units (
                id, curriculum_id, parent_unit_id, lms_module_id, unit_no, sort_order,
                title_ar, title_en, description_en, description_ar,
                planned_week_start, planned_week_end,
                learning_objectives_json, standards_codes_json,
                submitted_by_user_id, study_packet_media_url
            )
            VALUES (
                CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:parent_id AS uuid),
                CAST(:lms_mod AS uuid), :unit_no, :sort_order,
                :title_ar, :title_en, :desc_en, :desc_ar,
                :w_start, :w_end,
                CAST(:obj_json AS jsonb), CAST(:std_json AS jsonb),
                CAST(:uid AS uuid), :packet_url
            )
            """
        ),
        {
            "id": unit_id,
            "cid": curriculum_id,
            "parent_id": payload.parent_unit_id or None,
            "lms_mod": payload.lms_module_id,
            "unit_no": payload.unit_no,
            "sort_order": payload.sort_order,
            "title_ar": payload.title_ar.strip(),
            "title_en": payload.title_en.strip(),
            "desc_en": payload.description_en,
            "desc_ar": payload.description_ar,
            "w_start": payload.planned_week_start,
            "w_end": payload.planned_week_end,
            "obj_json": json.dumps([o.strip() for o in payload.learning_objectives if o.strip()]),
            "std_json": json.dumps([s.strip() for s in payload.standards_codes if s.strip()]),
            "uid": user.user_id,
            "packet_url": packet_url,
        },
    )
    await db.commit()
    return {
        "id": unit_id,
        "curriculum_id": curriculum_id,
        "parent_unit_id": payload.parent_unit_id,
        "unit_no": payload.unit_no,
        "sort_order": payload.sort_order,
        "title_en": payload.title_en.strip(),
        "title_ar": payload.title_ar.strip(),
        "planned_week_start": payload.planned_week_start,
        "planned_week_end": payload.planned_week_end,
        "learning_objectives": [o.strip() for o in payload.learning_objectives if o.strip()],
        "standards_codes": [s.strip() for s in payload.standards_codes if s.strip()],
    }


@curricula_router.get("/{curriculum_id}/resources")
async def list_curriculum_resources(
    curriculum_id: UUID,
    unit_id: UUID | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["curriculum_id = CAST(:cid AS uuid)"]
    params: dict[str, Any] = {"cid": str(curriculum_id)}
    if unit_id:
        conds.append("unit_id = CAST(:uid AS uuid)")
        params["uid"] = str(unit_id)
    if resource_type:
        conds.append("resource_type = :rtype")
        params["rtype"] = resource_type.strip().upper()
    if _is_parent_or_student_only(user):
        conds.append("visibility IN ('STUDENT_PARENT', 'PUBLIC')")
    elif _is_teacher_only(user):
        conds.append("visibility <> 'ADMIN_ONLY'")

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, campus_id::text AS campus_id,
                       curriculum_id::text AS curriculum_id, unit_id::text AS unit_id,
                       resource_type, title_en, title_ar, description_en, description_ar,
                       original_filename, storage_path, external_url, cover_image_url,
                       mime_type, size_bytes, sha256_hash, page_count,
                       is_downloadable, visibility, sort_order, created_at
                FROM curriculum_resources
                WHERE {' AND '.join(conds)}
                ORDER BY sort_order ASC, created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "created_at": _iso(r.get("created_at")),
            "stream_url": f"/api/v1/curricula/resources/{r['id']}/stream" if r.get("storage_path") else None,
        }
        for r in rows
    ]


@curricula_router.post("/{curriculum_id}/resources/upload", status_code=status.HTTP_201_CREATED)
async def upload_curriculum_resources(
    curriculum_id: UUID,
    files: list[UploadFile] = File(...),
    unit_id: str | None = Form(default=None),
    resource_type: str = Form(default="TEXTBOOK"),
    title_en: str | None = Form(default=None),
    title_ar: str | None = Form(default=None),
    description_en: str | None = Form(default=None),
    description_ar: str | None = Form(default=None),
    is_downloadable: bool = Form(default=True),
    visibility: str = Form(default="STUDENT_PARENT"),
    cover_image: UploadFile | None = File(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Multi-file upload for textbooks, teacher guides, slides, audio, and covers under `/media/{slug}/curricula/`."""
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=403, detail="Read-only role cannot upload curriculum resources.")

    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required.")
    if len(files) > MAX_CURRICULUM_UPLOAD_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {MAX_CURRICULUM_UPLOAD_FILES} files allowed per upload batch.",
        )

    rtype = resource_type.strip().upper()
    if rtype not in VALID_RESOURCE_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid resource_type '{rtype}'.")
    vis = visibility.strip().upper()
    if vis not in VALID_RESOURCE_VISIBILITIES:
        raise HTTPException(status_code=400, detail=f"Invalid visibility '{vis}'.")

    cur_row = (
        await db.execute(
            text("SELECT id::text AS id, campus_id::text AS campus_id FROM curricula WHERE id = CAST(:cid AS uuid)"),
            {"cid": str(curriculum_id)},
        )
    ).mappings().first()
    if not cur_row:
        raise HTTPException(status_code=404, detail="Curriculum not found.")
    if cur_row["campus_id"]:
        assert_campus_access(user, cur_row["campus_id"])

    try:
        disk_dir, url_prefix = resolve_confined_curricula_dir(tenant.slug, str(curriculum_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    disk_dir.mkdir(parents=True, exist_ok=True)

    cover_url: str | None = None
    if cover_image is not None and cover_image.filename:
        cover_raw = await cover_image.read()
        try:
            _, c_disk_name, _, _, _ = validate_curriculum_file_bytes(
                cover_image.filename,
                cover_raw,
                cover_image.content_type,
                allowed_extensions=ALLOWED_IMAGE_EXTENSIONS,
                max_bytes=MAX_COVER_IMAGE_BYTES,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Cover image invalid: {exc}") from exc
        c_dest = (disk_dir / f"cover_{c_disk_name}").resolve()
        if not c_dest.is_relative_to(disk_dir):
            raise HTTPException(status_code=400, detail="Invalid cover path.")
        c_dest.write_bytes(cover_raw)
        cover_url = f"{url_prefix}/cover_{c_disk_name}"

    uploaded_records: list[dict[str, Any]] = []
    written_paths: list[Path] = []
    try:
        for idx, up in enumerate(files, start=1):
            raw = await up.read()
            try:
                disp_name, disk_name, mime_type, sha256_hex, page_count = validate_curriculum_file_bytes(
                    up.filename or f"resource_{idx}.pdf",
                    raw,
                    up.content_type,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            dest = (disk_dir / disk_name).resolve()
            if not dest.is_relative_to(disk_dir):
                raise HTTPException(status_code=400, detail="Destination file escaped tenant curricula dir.")
            dest.write_bytes(raw)
            written_paths.append(dest)
            storage_path = f"{url_prefix}/{disk_name}"

            stem_title = Path(disp_name).stem.replace("_", " ").replace("-", " ").strip() or disp_name
            eff_title_en = (title_en.strip() if title_en and len(files) == 1 else stem_title)[:250]
            eff_title_ar = (title_ar.strip() if title_ar and len(files) == 1 else eff_title_en)[:250]
            res_id = str(uuid.uuid4())

            await db.execute(
                text(
                    """
                    INSERT INTO curriculum_resources (
                        id, campus_id, curriculum_id, unit_id, resource_type,
                        title_en, title_ar, description_en, description_ar,
                        original_filename, storage_path, cover_image_url,
                        mime_type, size_bytes, sha256_hash, page_count,
                        is_downloadable, visibility, sort_order, uploaded_by
                    )
                    VALUES (
                        CAST(:id AS uuid), CAST(:campus_id AS uuid), CAST(:cid AS uuid),
                        CAST(:uid AS uuid), :rtype,
                        :t_en, :t_ar, :d_en, :d_ar,
                        :orig, :spath, :cover_url,
                        :mime, :sz, :sha, :pages,
                        :dl, :vis, :ord, CAST(:up_by AS uuid)
                    )
                    """
                ),
                {
                    "id": res_id,
                    "campus_id": cur_row["campus_id"] or _default_campus_id(user),
                    "cid": str(curriculum_id),
                    "uid": unit_id or None,
                    "rtype": rtype,
                    "t_en": eff_title_en,
                    "t_ar": eff_title_ar,
                    "d_en": description_en,
                    "d_ar": description_ar,
                    "orig": disp_name,
                    "spath": storage_path,
                    "cover_url": cover_url,
                    "mime": mime_type,
                    "sz": len(raw),
                    "sha": sha256_hex,
                    "pages": page_count,
                    "dl": is_downloadable,
                    "vis": vis,
                    "ord": idx,
                    "up_by": user.user_id,
                },
            )
            uploaded_records.append(
                {
                    "id": res_id,
                    "curriculum_id": str(curriculum_id),
                    "unit_id": unit_id or None,
                    "resource_type": rtype,
                    "title_en": eff_title_en,
                    "title_ar": eff_title_ar,
                    "original_filename": disp_name,
                    "storage_path": storage_path,
                    "cover_image_url": cover_url,
                    "mime_type": mime_type,
                    "size_bytes": len(raw),
                    "sha256_hash": sha256_hex,
                    "page_count": page_count,
                    "is_downloadable": is_downloadable,
                    "visibility": vis,
                    "stream_url": f"/api/v1/curricula/resources/{res_id}/stream",
                }
            )

        await db.commit()
    except Exception:
        await db.rollback()
        for p in written_paths:
            p.unlink(missing_ok=True)
        raise

    return {"uploaded_count": len(uploaded_records), "resources": uploaded_records}


@curricula_router.post("/{curriculum_id}/resources/link", status_code=status.HTTP_201_CREATED)
async def add_curriculum_external_resource(
    curriculum_id: UUID,
    payload: CreateExternalResourceRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(_primary_role(user))
    if perms["read_only"]:
        raise HTTPException(status_code=403, detail="Read-only role cannot add resources.")

    try:
        ext_url = validate_external_https_url(payload.external_url)
        cover_url = validate_study_packet_media_url(payload.cover_image_url, tenant.slug)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    rtype = payload.resource_type.strip().upper()
    if rtype not in VALID_RESOURCE_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid resource_type '{rtype}'.")

    cur_row = (
        await db.execute(
            text("SELECT id::text AS id, campus_id::text AS campus_id FROM curricula WHERE id = CAST(:cid AS uuid)"),
            {"cid": str(curriculum_id)},
        )
    ).mappings().first()
    if not cur_row:
        raise HTTPException(status_code=404, detail="Curriculum not found.")

    res_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO curriculum_resources (
                id, campus_id, curriculum_id, unit_id, resource_type,
                title_en, title_ar, description_en, description_ar,
                external_url, cover_image_url, is_downloadable, visibility, uploaded_by
            )
            VALUES (
                CAST(:id AS uuid), CAST(:campus_id AS uuid), CAST(:cid AS uuid),
                CAST(:uid AS uuid), :rtype,
                :t_en, :t_ar, :d_en, :d_ar,
                :ext_url, :cover_url, :dl, :vis, CAST(:up_by AS uuid)
            )
            """
        ),
        {
            "id": res_id,
            "campus_id": cur_row["campus_id"] or _default_campus_id(user),
            "cid": str(curriculum_id),
            "uid": payload.unit_id or None,
            "rtype": rtype,
            "t_en": payload.title_en.strip(),
            "t_ar": payload.title_ar.strip(),
            "d_en": payload.description_en,
            "d_ar": payload.description_ar,
            "ext_url": ext_url,
            "cover_url": cover_url,
            "dl": payload.is_downloadable,
            "vis": payload.visibility,
            "up_by": user.user_id,
        },
    )
    await db.commit()
    return {
        "id": res_id,
        "curriculum_id": str(curriculum_id),
        "resource_type": rtype,
        "title_en": payload.title_en.strip(),
        "title_ar": payload.title_ar.strip(),
        "external_url": ext_url,
    }


@curricula_router.get("/{curriculum_id}/export-pdf")
async def export_curriculum_map_pdf(
    curriculum_id: UUID,
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_curricula_access("read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Exports a Tenant-Branded Curriculum Map & Syllabus PDF via unified WeasyPrint `pdf_engine.py`."""
    detail = await get_curriculum_detail(curriculum_id=curriculum_id, user=user, db=db)
    is_ar = lang == "ar"
    esc = html.escape

    units: list[dict[str, Any]] = detail.get("units", [])
    resources: list[dict[str, Any]] = detail.get("resources", [])

    # Build unit tree rows
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    for u in units:
        by_parent.setdefault(u.get("parent_unit_id"), []).append(u)

    table_rows: list[list[str]] = []

    def _walk(parent_id: str | None, depth: int) -> None:
        for u in by_parent.get(parent_id, []):
            indent = ("↳ " * depth) if depth > 0 else ""
            title = f"{indent}{u['title_ar'] if is_ar else u['title_en']}"
            weeks = f"W{u['planned_week_start']}–W{u['planned_week_end']}"
            objs = ", ".join(u.get("learning_objectives") or []) or "—"
            stds = ", ".join(u.get("standards_codes") or []) or "—"
            status_lbl = str(u.get("lesson_plan_status") or "DRAFT")
            table_rows.append([str(u["unit_no"]), title, weeks, objs, stds, status_lbl])
            _walk(u["id"], depth + 1)

    _walk(None, 0)

    # Optional resources summary HTML block
    res_html = ""
    if resources:
        res_items = "".join(
            "<li><strong>{title}</strong> ({rtype}{pages})</li>".format(
                title=esc(str(r["title_ar"] if is_ar else r["title_en"])),
                rtype=esc(str(r["resource_type"])),
                pages=f" · {r['page_count']}p" if r.get("page_count") else "",
            )
            for r in resources
        )
        heading = "الكتب والمصادر التعليمية المعتمدة" if is_ar else "Assigned Textbooks & Learning Resources"
        res_html = (
            f"<div style='margin-top:14px;padding:10px 14px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;'>"
            f"<h3 style='margin:0 0 6px 0;font-size:11pt;color:#1e3a8a;'>{heading}</h3>"
            f"<ul style='margin:0;padding-inline-start:18px;font-size:9pt;line-height:1.55;'>{res_items}</ul>"
            f"</div>"
        )

    overview_txt = (detail.get("overview_ar") if is_ar else detail.get("overview_en")) or ""
    if overview_txt:
        ov_heading = "نظرة عامة على المنهج" if is_ar else "Curriculum Overview"
        res_html = (
            f"<div style='margin-top:10px;padding:10px 14px;border-inline-start:4px solid #1e3a8a;background:#f8fafc;font-size:9.5pt;'>"
            f"<strong>{ov_heading}:</strong> {esc(overview_txt)}</div>"
            + res_html
        )

    columns = (
        ["#", "الوحدة / الفصل", "الأسابيع", "أهداف التعلم", "معايير المنهج", "الحالة"]
        if is_ar
        else ["#", "Unit / Chapter", "Weeks", "Learning Objectives", "Standards Codes", "Status"]
    )
    from app.core.sector_rules import normalize_institution_type

    inst_type = normalize_institution_type(tenant.institution_type or "K12_SCHOOL")
    is_uni = inst_type == "COLLEGE_UNIVERSITY"
    is_training = inst_type == "TRAINING_INSTITUTE"
    prog_lbl = (
        ("التخصص / البرنامج" if is_ar else "Program / Major")
        if is_uni
        else (("البرنامج التدريبي" if is_ar else "Training Program") if is_training else ("الصف / المرحلة" if is_ar else "Grade"))
    )
    subj_lbl = (
        ("المقرر الدراسي" if is_ar else "Course")
        if is_uni
        else (("الوحدة التدريبية" if is_ar else "Module") if is_training else ("المادة" if is_ar else "Subject"))
    )
    kv = [
        ("الرمز المنهجي" if is_ar else "Syllabus Code", str(detail["code"])),
        ("الإطار الأكاديمي" if is_uni else ("الإطار المنهجي" if is_ar else "Framework"), str(detail["framework_name_ar"] if is_ar else detail["framework_name_en"])),
        (prog_lbl, f"{detail['grade_code']} ({detail.get('grade_name_ar' if is_ar else 'grade_name_en') or detail['grade_code']})"),
        (subj_lbl, str((detail.get("subject_name_ar") if is_ar else detail.get("subject_name_en")) or "—")),
    ]
    cards = [
        {"label": "إجمالي الوحدات" if is_ar else "Total Units", "value": str(len(units))},
        {"label": "المصادر والكتب" if is_ar else "Textbooks & Docs", "value": str(len(resources))},
        {"label": "حالة الاعتماد" if is_ar else "Approval Status", "value": str(detail.get("approval_status") or "DRAFT")},
    ]

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="CURRICULUM_SYLLABUS",
        title_en=f"Curriculum Map & Syllabus — {detail['title_en']}",
        title_ar=f"خريطة المنهج والتوصيف الدراسي — {detail['title_ar']}",
        subtitle_en=f"{detail['framework_name_en']} · {detail['grade_code']}",
        subtitle_ar=f"{detail['framework_name_ar']} · {detail['grade_code']}",
        locale=lang,
        document_no=str(detail["code"]),
        entity_id=str(curriculum_id),
        campus_id=detail.get("campus_id"),
        academic_year_id=detail.get("academic_year_id"),
        key_values=kv,
        summary_cards=cards,
        table_columns=columns,
        table_rows=table_rows,
        body_html=res_html or None,
        show_accountant_signature=False,
        created_by=user.user_id,
        metadata={"curriculum_code": detail["code"], "grade_code": detail["grade_code"]},
    )

    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{rendered.filename}"',
            "X-Content-SHA256": rendered.sha256_hash,
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


@curricula_router.delete("/{curriculum_id}")
async def delete_curriculum(
    curriculum_id: str,
    _user: AuthenticatedUser = Depends(_require_curricula_access("write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM curricula WHERE id = CAST(:cid AS uuid) RETURNING id::text"),
        {"cid": curriculum_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Curriculum not found.")
    await db.commit()
    return {"status": "deleted", "curriculum_id": curriculum_id}
