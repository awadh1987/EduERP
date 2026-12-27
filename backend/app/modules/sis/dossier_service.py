"""Student & Teacher/Staff 360° Dossier Media Confinement, Verification & PDF Service (Phase E7.2).

Zero-DB, stdlib-only core helpers shared by `sis/router.py`, `hr/router.py`, and unit tests:
  - Strict media confinement under:
      * `/media/{tenant_slug}/students/{student_id}/photo-{hash}.{ext}`
      * `/media/{tenant_slug}/students/{student_id}/files/{doc_type}-{hash}.{ext}`
      * `/media/{tenant_slug}/staff/{staff_id}/photo-{hash}.{ext}`
      * `/media/{tenant_slug}/staff/{staff_id}/files/{doc_type}-{hash}.{ext}`
  - Automatic cleanup of replaced personal photos strictly inside the same entity directory.
  - Document verification state machine (`PENDING` -> `VERIFIED` / `REJECTED`) & expiry alert flags.
  - Dossier completeness calculator for Student & Teacher/Staff 360° checklists.
  - RBAC + Campus ABAC access guard helper (maps to HTTP 403).
  - HTML-escaped bilingual RTL/LTR printable Student ID Card & Staff ID Badge / Dossier PDF templates.
"""
from __future__ import annotations

import hashlib
import html
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

from app.modules.branding.asset_security import (
    validate_and_sanitize_image_bytes,
    validate_tenant_slug_for_media,
)

MAX_ENTITY_PHOTO_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_DOSSIER_FILE_BYTES = 10 * 1024 * 1024  # 10 MB

_ENTITY_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{3,63}$")

STUDENT_DOCUMENT_TYPES: tuple[str, ...] = (
    "BIRTH_CERTIFICATE",
    "NATIONAL_ID_PASSPORT",
    "PREVIOUS_TRANSCRIPT",
    "IMMUNIZATION_MEDICAL",
    "TRANSFER_CERTIFICATE",
    "CUSTODY_GUARDIAN_PROOF",
)

STAFF_DOCUMENT_TYPES: tuple[str, ...] = (
    "NATIONAL_ID_PASSPORT",
    "ACADEMIC_DEGREE",
    "TEACHING_LICENSE",
    "EMPLOYMENT_CONTRACT",
    "BACKGROUND_MEDICAL_CLEARANCE",
)

DOSSIER_MIME_TO_EXT: dict[str, str] = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
}

VERIFICATION_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "PENDING": frozenset({"VERIFIED", "REJECTED"}),
    "REJECTED": frozenset({"PENDING", "VERIFIED"}),
    "VERIFIED": frozenset({"REJECTED"}),
}


def validate_entity_kind(entity_kind: str) -> str:
    kind = (entity_kind or "").strip().lower()
    if kind not in {"students", "staff"}:
        raise ValueError(f"Unsupported dossier entity_kind: {entity_kind!r}")
    return kind


def validate_entity_id(entity_id: str) -> str:
    cleaned = (str(entity_id) if entity_id is not None else "").strip()
    if not cleaned or ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"Invalid entity_id for media path confinement: {entity_id!r}")
    if not _ENTITY_ID_RE.match(cleaned):
        raise ValueError(f"Invalid entity_id format: {entity_id!r}")
    return cleaned


def validate_document_type(entity_kind: str, document_type: str) -> str:
    kind = validate_entity_kind(entity_kind)
    doc_type = (document_type or "").strip().upper()
    allowed = set(STUDENT_DOCUMENT_TYPES if kind == "students" else STAFF_DOCUMENT_TYPES) | {"OTHER"}
    if doc_type not in allowed:
        raise ValueError(f"Unsupported {kind} document_type '{doc_type}'. Allowed: {sorted(allowed)}")
    return doc_type


def resolve_entity_media_dir(
    media_root: Path,
    *,
    tenant_slug: str,
    entity_kind: str,
    entity_id: str,
    subfolder: str | None = None,
) -> Path:
    """Resolves `<MEDIA_ROOT>/{tenant_slug}/{students|staff}/{entity_id}[/files]` with strict boundary check."""
    slug = validate_tenant_slug_for_media(tenant_slug)
    kind = validate_entity_kind(entity_kind)
    eid = validate_entity_id(entity_id)

    root_resolved = media_root.resolve()
    target = root_resolved / slug / kind / eid
    if subfolder is not None:
        sub = subfolder.strip().lower()
        if sub != "files":
            raise ValueError(f"Unsupported entity media subfolder: {subfolder!r}")
        target = target / sub

    target_resolved = target.resolve()
    if not target_resolved.is_relative_to(root_resolved) or not str(target_resolved).startswith(
        str(root_resolved) + os.sep
    ):
        raise ValueError("Entity media directory escaped MEDIA_ROOT boundary.")
    return target_resolved


def assert_confined_entity_media_url(
    url: str | None,
    *,
    tenant_slug: str,
    entity_kind: str,
    entity_id: str,
    subfolder: str | None = None,
    media_base_url: str = "/media",
) -> str | None:
    """Verifies a photo or dossier URL stays strictly under `/media/{tenant_slug}/{students|staff}/{id}/...`."""
    if url is None or not url.strip():
        return None
    cleaned = url.strip()
    slug = validate_tenant_slug_for_media(tenant_slug)
    kind = validate_entity_kind(entity_kind)
    eid = validate_entity_id(entity_id)

    base = f"{media_base_url.rstrip('/')}/{slug}/{kind}/{eid}"
    expected_prefix = f"{base}/files/" if subfolder == "files" else f"{base}/"
    if not cleaned.startswith(expected_prefix):
        raise ValueError(f"Entity media URL must stay confined within '{expected_prefix}'.")

    rel_name = cleaned[len(expected_prefix) :]
    if (
        not rel_name
        or "/" in rel_name
        or "\\" in rel_name
        or ".." in rel_name
        or rel_name.startswith(".")
    ):
        raise ValueError("Path traversal or nested path detected in entity media filename.")
    return cleaned


def cleanup_replaced_entity_photo(
    *,
    media_root: Path,
    tenant_slug: str,
    entity_kind: str,
    entity_id: str,
    old_photo_url: str | None,
    new_photo_url: str,
    media_base_url: str = "/media",
) -> bool:
    """Deletes a replaced personal photo ONLY if it lives strictly inside the same entity directory."""
    if not old_photo_url or old_photo_url.strip() == new_photo_url.strip():
        return False
    try:
        validated_old = assert_confined_entity_media_url(
            old_photo_url,
            tenant_slug=tenant_slug,
            entity_kind=entity_kind,
            entity_id=entity_id,
            subfolder=None,
            media_base_url=media_base_url,
        )
    except ValueError:
        return False
    if not validated_old:
        return False

    slug = validate_tenant_slug_for_media(tenant_slug)
    kind = validate_entity_kind(entity_kind)
    eid = validate_entity_id(entity_id)
    prefix = f"{media_base_url.rstrip('/')}/{slug}/{kind}/{eid}/"
    filename = validated_old[len(prefix) :]
    if not filename.startswith("photo"):
        return False

    entity_dir = resolve_entity_media_dir(
        media_root, tenant_slug=slug, entity_kind=kind, entity_id=eid
    )
    candidate = (entity_dir / filename).resolve()
    if not candidate.is_relative_to(entity_dir) or not str(candidate).startswith(
        str(entity_dir) + os.sep
    ):
        return False
    if candidate.is_file():
        candidate.unlink(missing_ok=True)
        return True
    return False


def store_entity_photo(
    *,
    media_root: Path,
    tenant_slug: str,
    entity_kind: str,
    entity_id: str,
    raw_bytes: bytes,
    content_type: str,
    old_photo_url: str | None = None,
    media_base_url: str = "/media",
) -> tuple[str, Path, bool]:
    """Stores a validated PNG/JPG/WebP photo (<= 2 MB) at `/media/{slug}/{students|staff}/{id}/photo.{ext}`."""
    slug = validate_tenant_slug_for_media(tenant_slug)
    kind = validate_entity_kind(entity_kind)
    eid = validate_entity_id(entity_id)

    safe_bytes, ext = validate_and_sanitize_image_bytes(
        raw_bytes,
        content_type,
        allow_svg=False,
        allow_ico=False,
        max_bytes=MAX_ENTITY_PHOTO_BYTES,
    )

    entity_dir = resolve_entity_media_dir(
        media_root, tenant_slug=slug, entity_kind=kind, entity_id=eid
    )
    entity_dir.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256(safe_bytes).hexdigest()[:10]
    filename = f"photo.{digest}{ext}"
    target = (entity_dir / filename).resolve()
    if not target.is_relative_to(entity_dir) or not str(target).startswith(str(entity_dir) + os.sep):
        raise ValueError("Entity photo path escaped confined directory.")

    target.write_bytes(safe_bytes)
    public_url = f"{media_base_url.rstrip('/')}/{slug}/{kind}/{eid}/{filename}"

    cleaned_old = cleanup_replaced_entity_photo(
        media_root=media_root,
        tenant_slug=slug,
        entity_kind=kind,
        entity_id=eid,
        old_photo_url=old_photo_url,
        new_photo_url=public_url,
        media_base_url=media_base_url,
    )
    return public_url, target, cleaned_old


def validate_dossier_file_bytes(raw_bytes: bytes, content_type: str) -> tuple[bytes, str, str]:
    """Validates PDF/PNG/JPG/WebP official dossier file bytes (<= 10 MB) and returns `(bytes, ext, mime)`."""
    if not raw_bytes:
        raise ValueError("Uploaded dossier document is empty.")
    if len(raw_bytes) > MAX_DOSSIER_FILE_BYTES:
        raise ValueError("Dossier document exceeds maximum allowed size of 10 MB.")

    mime = (content_type or "").split(";", 1)[0].strip().lower()
    ext = DOSSIER_MIME_TO_EXT.get(mime)
    if not ext:
        raise ValueError(
            f"Unsupported dossier document content type '{mime or 'unknown'}'. Allowed: PDF, PNG, JPG, WebP."
        )

    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError("File bytes do not match PDF signature.")
        return raw_bytes, ".pdf", "application/pdf"

    safe_bytes, img_ext = validate_and_sanitize_image_bytes(
        raw_bytes,
        mime,
        allow_svg=False,
        allow_ico=False,
        max_bytes=MAX_DOSSIER_FILE_BYTES,
    )
    return safe_bytes, img_ext, mime


def store_entity_dossier_file(
    *,
    media_root: Path,
    tenant_slug: str,
    entity_kind: str,
    entity_id: str,
    document_type: str,
    raw_bytes: bytes,
    content_type: str,
    media_base_url: str = "/media",
) -> tuple[str, Path, str, int, str]:
    """Stores an official record file strictly under `/media/{slug}/{students|staff}/{id}/files/`."""
    slug = validate_tenant_slug_for_media(tenant_slug)
    kind = validate_entity_kind(entity_kind)
    eid = validate_entity_id(entity_id)
    doc_type = validate_document_type(kind, document_type)

    safe_bytes, ext, normalized_mime = validate_dossier_file_bytes(raw_bytes, content_type)
    files_dir = resolve_entity_media_dir(
        media_root, tenant_slug=slug, entity_kind=kind, entity_id=eid, subfolder="files"
    )
    files_dir.mkdir(parents=True, exist_ok=True)

    full_sha256 = hashlib.sha256(safe_bytes).hexdigest()
    prefix = doc_type.lower().replace("_", "-")
    filename = f"{prefix}-{full_sha256[:12]}{ext}"
    target = (files_dir / filename).resolve()
    if not target.is_relative_to(files_dir) or not str(target).startswith(str(files_dir) + os.sep):
        raise ValueError("Dossier file path escaped confined directory.")

    target.write_bytes(safe_bytes)
    public_url = f"{media_base_url.rstrip('/')}/{slug}/{kind}/{eid}/files/{filename}"
    return public_url, target, full_sha256, len(safe_bytes), normalized_mime


# ------------------------------------------------------------------
# Verification State Machine, Expiry Flags & Completeness Calculator
# ------------------------------------------------------------------
def validate_document_verification_transition(
    current_status: str,
    next_status: str,
    *,
    rejection_reason: str | None = None,
) -> str:
    """Enforces PENDING/VERIFIED/REJECTED transitions with mandatory reason on REJECTED."""
    cur = (current_status or "").strip().upper()
    nxt = (next_status or "").strip().upper()
    if cur not in VERIFICATION_ALLOWED_TRANSITIONS:
        raise ValueError(f"Unknown current verification_status '{cur}'.")
    if nxt not in VERIFICATION_ALLOWED_TRANSITIONS:
        raise ValueError(f"Unknown target verification_status '{nxt}'.")
    if cur == nxt:
        raise ValueError(f"Document is already in '{cur}' verification status.")
    if nxt not in VERIFICATION_ALLOWED_TRANSITIONS[cur]:
        raise ValueError(f"Illegal verification transition {cur} -> {nxt}.")
    if nxt == "REJECTED" and not (rejection_reason or "").strip():
        raise ValueError("A non-empty rejection_reason is required when rejecting an official document.")
    return nxt


def compute_expiry_flag(
    expires_at: date | str | None,
    *,
    today: date | None = None,
    warn_days: int = 30,
) -> str:
    """Returns NONE, VALID, EXPIRING_SOON (<= warn_days), or EXPIRED."""
    if expires_at is None or expires_at == "":
        return "NONE"
    if isinstance(expires_at, str):
        parsed = date.fromisoformat(expires_at[:10])
    else:
        parsed = expires_at
    ref_day = today or date.today()
    delta = (parsed - ref_day).days
    if delta < 0:
        return "EXPIRED"
    if delta <= warn_days:
        return "EXPIRING_SOON"
    return "VALID"


def calculate_dossier_completeness(
    entity_kind: str,
    documents: list[dict[str, Any]],
    *,
    has_photo: bool = False,
    today: date | None = None,
) -> dict[str, Any]:
    """Calculates official dossier completeness %, verified counts, missing required docs & expiry alerts."""
    kind = validate_entity_kind(entity_kind)
    required_types = STUDENT_DOCUMENT_TYPES if kind == "students" else STAFF_DOCUMENT_TYPES

    by_type: dict[str, list[dict[str, Any]]] = {}
    for doc in documents:
        dt = str(doc.get("document_type") or "").strip().upper()
        by_type.setdefault(dt, []).append(doc)

    uploaded_required = 0
    verified_required = 0
    missing_types: list[str] = []

    for req_type in required_types:
        matches = by_type.get(req_type, [])
        if not matches:
            missing_types.append(req_type)
            continue
        uploaded_required += 1
        if any(str(m.get("verification_status") or "").upper() == "VERIFIED" for m in matches):
            verified_required += 1

    pending_count = sum(
        1 for d in documents if str(d.get("verification_status") or "").upper() == "PENDING"
    )
    verified_total = sum(
        1 for d in documents if str(d.get("verification_status") or "").upper() == "VERIFIED"
    )
    rejected_count = sum(
        1 for d in documents if str(d.get("verification_status") or "").upper() == "REJECTED"
    )

    expiring_soon_count = 0
    expired_count = 0
    for d in documents:
        flag = compute_expiry_flag(d.get("expires_at"), today=today)
        if flag == "EXPIRING_SOON":
            expiring_soon_count += 1
        elif flag == "EXPIRED":
            expired_count += 1

    # Completeness weighs required verified slots + personal photo (total slots = len(required_types) + 1)
    total_slots = len(required_types) + 1
    completed_slots = verified_required + (1 if has_photo else 0)
    completeness_pct = round((completed_slots / total_slots) * 100) if total_slots > 0 else 0

    return {
        "entity_kind": kind,
        "has_photo": bool(has_photo),
        "required_documents": len(required_types),
        "uploaded_required": uploaded_required,
        "verified_required": verified_required,
        "verified_total": verified_total,
        "pending_count": pending_count,
        "rejected_count": rejected_count,
        "expiring_soon_count": expiring_soon_count,
        "expired_count": expired_count,
        "missing_types": missing_types,
        "completeness_pct": completeness_pct,
        "is_complete": bool(has_photo and verified_required == len(required_types) and expired_count == 0),
    }


def assert_dossier_access(
    *,
    actor_permissions: set[str],
    actor_campus_ids: set[str],
    has_all_campus_access: bool,
    target_campus_ids: set[str],
    required_permission: str,
    is_self_owner: bool = False,
    allow_self_read: bool = False,
) -> None:
    """Pure RBAC + Campus ABAC enforcement helper (raises PermissionError -> HTTP 403)."""
    if allow_self_read and is_self_owner:
        return

    has_perm = (
        "*" in actor_permissions
        or required_permission in actor_permissions
        or f"{required_permission.split('.', 1)[0]}.*" in actor_permissions
    )
    if not has_perm:
        raise PermissionError(f"Missing required permission '{required_permission}'.")

    if not has_all_campus_access and target_campus_ids:
        if not actor_campus_ids.intersection(target_campus_ids):
            raise PermissionError("Access denied: target record is outside your assigned campus(es).")


# ------------------------------------------------------------------
# Printable Bilingual WeasyPrint HTML Templates (ID Cards & Dossiers)
# ------------------------------------------------------------------
def render_student_id_card_and_dossier_html(
    student: dict[str, Any],
    *,
    tenant_slug: str,
    school_name_ar: str,
    school_name_en: str,
    locale: str = "ar",
) -> str:
    """Renders an HTML-escaped bilingual RTL/LTR Student ID Card & Cumulative Dossier ready for WeasyPrint."""
    is_ar = (locale or "ar").lower().startswith("ar")
    direction = "rtl" if is_ar else "ltr"
    lang = "ar" if is_ar else "en"

    name_ar = html.escape(str(student.get("full_name_ar") or ""))
    name_en = html.escape(str(student.get("full_name_en") or ""))
    adm_no = html.escape(str(student.get("admission_no") or ""))
    grade_label = html.escape(str(student.get("grade_label") or ""))
    campus_label = html.escape(str(student.get("campus_label") or ""))
    blood_group = html.escape(str(student.get("blood_group") or "—"))
    nationality = html.escape(str(student.get("nationality") or "—"))
    qr_token = html.escape(str(student.get("qr_badge_token") or ""))
    school_ar = html.escape(school_name_ar)
    school_en = html.escape(school_name_en)

    raw_photo = str(student.get("photo_url") or "").strip()
    safe_photo_tag = ""
    if raw_photo.startswith(f"/media/{tenant_slug.strip().lower()}/students/") and ".." not in raw_photo:
        safe_photo_tag = f'<img src="{html.escape(raw_photo)}" alt="Student Portrait" class="portrait" />'

    docs_rows = "".join(
        f"<tr><td>{html.escape(str(d.get('title_ar') if is_ar else d.get('title_en')))}</td>"
        f"<td>{html.escape(str(d.get('verification_status') or 'PENDING'))}</td>"
        f"<td>{html.escape(str(d.get('expires_at') or '—'))}</td></tr>"
        for d in (student.get("documents") or [])
    )

    heading = "بطاقة الطالب والملف التراكمي الرسمي" if is_ar else "Official Student ID Card & Cumulative Dossier"
    return (
        f"<!DOCTYPE html><html lang='{lang}' dir='{direction}'><head><meta charset='utf-8'/>"
        f"<title>{adm_no} - {heading}</title></head><body>"
        f"<header><h1>{school_ar}</h1><h2>{school_en}</h2><h3>{heading}</h3></header>"
        f"<section class='id-card'>{safe_photo_tag}"
        f"<div><p><strong>{name_ar}</strong> / <span dir='ltr'>{name_en}</span></p>"
        f"<p>ID: {adm_no} | Grade: {grade_label} | Campus: {campus_label}</p>"
        f"<p>Nationality: {nationality} | Blood Group: {blood_group} | QR: {qr_token}</p></div></section>"
        f"<section class='dossier-files'><table><tbody>{docs_rows}</tbody></table></section>"
        "</body></html>"
    )


def render_staff_id_badge_and_dossier_html(
    staff: dict[str, Any],
    *,
    tenant_slug: str,
    school_name_ar: str,
    school_name_en: str,
    locale: str = "ar",
) -> str:
    """Renders an HTML-escaped bilingual RTL/LTR Teacher/Staff ID Badge & Personnel Dossier for WeasyPrint."""
    is_ar = (locale or "ar").lower().startswith("ar")
    direction = "rtl" if is_ar else "ltr"
    lang = "ar" if is_ar else "en"

    name_ar = html.escape(str(staff.get("full_name_ar") or ""))
    name_en = html.escape(str(staff.get("full_name_en") or ""))
    emp_code = html.escape(str(staff.get("employee_code") or ""))
    designation = html.escape(str(staff.get("designation_ar") if is_ar else staff.get("designation_en") or ""))
    contract_type = html.escape(str(staff.get("contract_type") or "FULL_TIME"))
    civil_grade = html.escape(str(staff.get("civil_service_grade") or "—"))
    max_periods = html.escape(str(staff.get("max_weekly_periods") or 24))
    school_ar = html.escape(school_name_ar)
    school_en = html.escape(school_name_en)

    raw_photo = str(staff.get("photo_url") or "").strip()
    safe_photo_tag = ""
    if raw_photo.startswith(f"/media/{tenant_slug.strip().lower()}/staff/") and ".." not in raw_photo:
        safe_photo_tag = f'<img src="{html.escape(raw_photo)}" alt="Staff Portrait" class="portrait" />'

    docs_rows = "".join(
        f"<tr><td>{html.escape(str(d.get('title_ar') if is_ar else d.get('title_en')))}</td>"
        f"<td>{html.escape(str(d.get('verification_status') or 'PENDING'))}</td>"
        f"<td>{html.escape(str(d.get('expires_at') or '—'))}</td></tr>"
        for d in (staff.get("documents") or [])
    )

    heading = "بطاقة الكادر التعليمي والملف الوظيفي" if is_ar else "Official Staff ID Badge & Personnel Dossier"
    return (
        f"<!DOCTYPE html><html lang='{lang}' dir='{direction}'><head><meta charset='utf-8'/>"
        f"<title>{emp_code} - {heading}</title></head><body>"
        f"<header><h1>{school_ar}</h1><h2>{school_en}</h2><h3>{heading}</h3></header>"
        f"<section class='id-badge'>{safe_photo_tag}"
        f"<div><p><strong>{name_ar}</strong> / <span dir='ltr'>{name_en}</span></p>"
        f"<p>Employee Code: {emp_code} | Role: {designation} | Contract: {contract_type}</p>"
        f"<p>Civil Service Grade: {civil_grade} | Max Weekly Periods: {max_periods}</p></div></section>"
        f"<section class='dossier-files'><table><tbody>{docs_rows}</tbody></table></section>"
        "</body></html>"
    )
