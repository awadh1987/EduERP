"""Unified Tenant-Branded & Platform-Branded Bilingual WeasyPrint PDF Engine (Phase A).

Reusable across ALL ERP modules (SIS, Academics, Finance, HR, Library, Operations, Super Admin):
  - Bilingual Arabic (RTL) & English (LTR) HTML -> PDF rendering via WeasyPrint.
  - Strict branding isolation:
      * Tenant documents inject active school branding (`school_branding_settings` +
        `tenant_document_branding` + active `campuses` + `academic_years` + `sections`),
        confining local image fetches strictly to `MEDIA_ROOT/{tenant_slug}/`.
      * Platform / Super Admin documents (`scope="platform"`) inject Control Plane
        `platform_branding` (`سحابة التعليم المدرسي` / `School Education Cloud`), confining
        local image fetches strictly to `MEDIA_ROOT/platform/`. Never mixes tenant & platform.
  - Cryptographic QR verification:
      * Generates an HMAC-protected verification token, embeds a scannable offline PNG QR code
        pointing to `https://{tenant_slug}.{BASE_DOMAIN}/verify/{token}`, computes the exact
        SHA-256 digest of the rendered PDF bytes, and persists the record in `document_verifications`.
  - Supports both Single-Document PDF and Batch Multi-Page PDF / ZIP Pack generation.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import qrcode
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import normalize_institution_type
from app.core.tenancy import ControlSessionLocal, TenantContext, settings


def _pdf_institution_labels(institution_type: str | None) -> dict[str, str]:
    """Returns institution-authentic PDF labels (zero K-12 leakage into Universities/Institutes/KG)."""
    try:
        inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    except Exception:
        inst = "K12_SCHOOL"
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "institution_type": inst,
            "principal_title_en": "University President / Dean",
            "principal_title_ar": "رئيس الجامعة / العميد",
            "campus_label_en": "Faculty / Campus",
            "campus_label_ar": "الكلية / الفرع",
            "year_label_en": "Academic Year",
            "year_label_ar": "العام الجامعي",
            "section_label_en": "Program / Cohort",
            "section_label_ar": "التخصص / المجموعة",
            "stamp_label_en": "Official University Stamp",
            "stamp_label_ar": "الختم الرسمي للجامعة",
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "institution_type": inst,
            "principal_title_en": "Institute Director",
            "principal_title_ar": "مدير المعهد",
            "campus_label_en": "Training Center",
            "campus_label_ar": "فرع المعهد",
            "year_label_en": "Training Year",
            "year_label_ar": "العام التدريبي",
            "section_label_en": "Program / Cohort",
            "section_label_ar": "البرنامج / الدفعة",
            "stamp_label_en": "Official Institute Stamp",
            "stamp_label_ar": "الختم الرسمي للمعهد",
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "institution_type": inst,
            "principal_title_en": "Kindergarten Director",
            "principal_title_ar": "مديرة الروضة",
            "campus_label_en": "Branch",
            "campus_label_ar": "الفرع",
            "year_label_en": "Academic Year",
            "year_label_ar": "العام الدراسي",
            "section_label_en": "Age Group / Room",
            "section_label_ar": "الفئة / القاعة",
            "stamp_label_en": "Official Kindergarten Stamp",
            "stamp_label_ar": "الختم الرسمي للروضة",
        }
    return {
        "institution_type": inst,
        "principal_title_en": "Group Executive Director" if inst == "MULTI_CAMPUS_GROUP" else "School Principal",
        "principal_title_ar": "المدير العام للمجموعة" if inst == "MULTI_CAMPUS_GROUP" else "مدير المدرسة",
        "campus_label_en": "Campus",
        "campus_label_ar": "الفرع",
        "year_label_en": "Academic Year",
        "year_label_ar": "العام الدراسي",
        "section_label_en": "Grade / Section",
        "section_label_ar": "الصف / الشعبة",
        "stamp_label_en": "Official Institutional Stamp",
        "stamp_label_ar": "الختم الرسمي للمؤسسة",
    }

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")

DEFAULT_PLATFORM_PDF_BRANDING: dict[str, Any] = {
    "branding_scope": "platform",
    "slug": "platform",
    "brand_name_en": "EduCloud ERP",
    "brand_name_ar": "سحابة التعليم المؤسسي",
    "logo_light_url": "/media/platform/branding/eduerp-logo.png",
    "primary_color": "#3730A3",
    "secondary_color": "#1E1B4B",
    "accent_color": "#6366F1",
    "official_stamp_url": None,
    "principal_signature_url": None,
    "principal_title_en": "Platform Operations Director",
    "principal_title_ar": "مدير عمليات المنصة",
    "accountant_signature_url": None,
    "accountant_title_en": "Platform Billing Controller",
    "accountant_title_ar": "مراقب الفوترة والاشتراكات",
    "footer_note_en": "Official Platform Document — School Education Cloud.",
    "footer_note_ar": "وثيقة رسمية صادرة عن منصة سحابة التعليم المدرسي.",
    "license_ministry_no": None,
    "watermark_enabled": False,
    "watermark_text_en": "SCHOOL EDUCATION CLOUD",
    "watermark_text_ar": "سحابة التعليم المدرسي",
    "paper_size": "A4",
    "hide_platform_branding": False,
    "campus_name_en": None,
    "campus_name_ar": None,
    "campus_address_en": None,
    "campus_address_ar": None,
    "campus_phone": None,
    "support_email": None,
    "support_phone": None,
    "academic_year_code": None,
    "academic_year_name_en": None,
    "academic_year_name_ar": None,
    "section_label_en": None,
    "section_label_ar": None,
}


@dataclass(slots=True)
class RenderedBrandedPDF:
    pdf_bytes: bytes
    sha256_hash: str
    verification_token: str | None
    verify_url: str | None
    filename: str
    branding_scope: Literal["tenant", "platform"]
    doc_type: str
    title_en: str
    title_ar: str
    page_size: str = "A4"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class BatchRenderedResult:
    content_bytes: bytes
    sha256_hash: str
    output_format: Literal["PDF", "ZIP"]
    mime_type: str
    filename: str
    document_count: int
    manifest: list[dict[str, Any]] = field(default_factory=list)


# ------------------------------------------------------------------
# Security, Color, QR & Confined Media Helpers
# ------------------------------------------------------------------
def _sanitize_hex(value: str | None, fallback: str) -> str:
    if value and _HEX_COLOR_RE.fullmatch(value.strip()):
        return value.strip()
    return fallback


def _pdf_signing_secret() -> bytes:
    raw = (
        os.getenv("DOCUMENT_QR_SIGNING_SECRET")
        or os.getenv("JWT_SECRET_KEY")
        or "dev-document-qr-signing-key-replace-in-prod"
    )
    return raw.encode("utf-8")


def generate_verification_token(
    *,
    tenant_slug: str,
    doc_type: str,
    entity_id: str | None = None,
) -> str:
    """Generates a unique, tamper-evident HMAC-signed QR verification token."""
    clean_type = re.sub(r"[^A-Z0-9]", "", (doc_type or "DOC").upper())[:10] or "DOC"
    nonce = secrets.token_hex(6).upper()
    payload = f"{tenant_slug.strip().lower()}|{clean_type}|{entity_id or ''}|{nonce}".encode("utf-8")
    sig = hmac.new(_pdf_signing_secret(), payload, hashlib.sha256).hexdigest()[:16].upper()
    return f"VER-{clean_type}-{nonce}-{sig}"


def build_verification_url(
    *,
    tenant_slug: str,
    token: str,
    branding_scope: Literal["tenant", "platform"] = "tenant",
    custom_domain: str | None = None,
) -> str:
    """Builds the canonical public verification URL embedded in the QR code."""
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower()
    if branding_scope == "platform":
        return f"https://{base_domain}/verify/{token}"
    if custom_domain and "." in custom_domain:
        host = custom_domain.strip().lower()
    else:
        host = f"{tenant_slug.strip().lower()}.{base_domain}"
    return f"https://{host}/verify/{token}"


def generate_qr_data_uri(target_url: str, *, box_size: int = 4, border: int = 1) -> str:
    """Renders a crisp scannable PNG QR code as an inline base64 data URI (zero external HTTP)."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    qr.add_data(target_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


_CACHED_PLATFORM_CREST_DATA_URI: str | None = None


def _get_platform_crest_fallback_data_uri() -> str | None:
    """Returns a base64 data URI of the official Royal-Indigo Education ERP crest for PDF fallbacks."""
    global _CACHED_PLATFORM_CREST_DATA_URI
    if _CACHED_PLATFORM_CREST_DATA_URI is not None:
        return _CACHED_PLATFORM_CREST_DATA_URI or None
    repo_root = Path(__file__).resolve().parents[4]
    candidates = [
        repo_root / "frontend" / "public" / "brand" / "eduerp-logo-128.png",
        repo_root / "frontend" / "public" / "brand" / "eduerp-logo.png",
        MEDIA_ROOT / "platform" / "branding" / "eduerp-logo.png",
    ]
    for path in candidates:
        if path.is_file():
            b64 = base64.b64encode(path.read_bytes()).decode("ascii")
            _CACHED_PLATFORM_CREST_DATA_URI = f"data:image/png;base64,{b64}"
            return _CACHED_PLATFORM_CREST_DATA_URI
    _CACHED_PLATFORM_CREST_DATA_URI = ""
    return None


def get_active_media_root(media_root: Path | None = None) -> Path:
    """Resolves the active MEDIA_ROOT dynamically, honoring runtime env overrides."""
    if media_root is not None:
        return Path(media_root)
    env_raw = (os.getenv("MEDIA_ROOT") or "").strip()
    if env_raw:
        return Path(env_raw)
    opt_media = Path("/opt/school-erp/media")
    if opt_media.is_dir():
        return opt_media
    return MEDIA_ROOT


_PLACEHOLDER_LOGO_SUFFIXES = (
    "/default-school-logo.svg",
    "/default-favicon.svg",
    "/logo-light.svg",
    "/logo-dark.svg",
    "/favicon.svg",
    "/brand/eduerp-logo.png",
    "/brand/eduerp-logo-128.png",
)

_EXT_TO_IMAGE_MIME: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
}

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_API_MEDIA_UUID_RE = re.compile(
    r"^/api/v1/(?:media|branding|documents)/assets/([0-9a-fA-F-]{36})(?:/(?:download|content|raw))?$"
)


def is_placeholder_brand_logo(url: str | None) -> bool:
    """Returns True when a logo URL is empty or points to a legacy/platform placeholder."""
    if not url or not isinstance(url, str):
        return True
    cleaned = url.strip()
    if not cleaned:
        return True
    if cleaned.startswith("data:image/"):
        return False
    parsed_path = urlparse(cleaned).path if cleaned.startswith(("http://", "https://")) else cleaned.split("?", 1)[0]
    lower = parsed_path.lower()
    return any(lower.endswith(suf) for suf in _PLACEHOLDER_LOGO_SUFFIXES)


def _encode_image_bytes_as_data_uri(raw_bytes: bytes, mime_hint: str | None = None, ext_hint: str = "") -> str | None:
    """Encodes image bytes as a WeasyPrint-safe base64 data URI (converting WEBP/ICO to PNG)."""
    if not raw_bytes:
        return None
    mime = (mime_hint or "").split(";", 1)[0].strip().lower()
    if not mime:
        mime = _EXT_TO_IMAGE_MIME.get(ext_hint.lower(), "")

    # Sniff magic bytes when MIME is missing or generic
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif raw_bytes.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        mime = "image/webp"
    elif raw_bytes.lstrip().startswith((b"<svg", b"<?xml")):
        mime = "image/svg+xml"
    elif len(raw_bytes) >= 4 and raw_bytes[:4] in {b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"}:
        mime = "image/x-icon"
    elif raw_bytes.startswith((b"GIF87a", b"GIF89a")):
        mime = "image/gif"

    if not mime.startswith("image/"):
        return None

    # Convert WEBP and ICO to crisp PNG via Pillow so WeasyPrint renders them 100% reliably
    if mime in {"image/webp", "image/x-icon", "image/vnd.microsoft.icon"}:
        try:
            from PIL import Image

            with Image.open(io.BytesIO(raw_bytes)) as img:
                if img.mode not in ("RGBA", "RGB"):
                    img = img.convert("RGBA")
                out_buf = io.BytesIO()
                img.save(out_buf, format="PNG")
                raw_bytes = out_buf.getvalue()
                mime = "image/png"
        except Exception:
            if mime == "image/webp":
                # Keep original only if Pillow conversion unexpectedly fails
                pass
            else:
                return None

    b64 = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _resolve_confined_media_path(
    url: str | None,
    *,
    scope_slug: str,
    media_root: Path | None = None,
) -> Path | None:
    """Resolves a media URL/path strictly to a confined file inside MEDIA_ROOT/{scope_slug}/."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned or cleaned.startswith("data:image/"):
        return None

    scope = scope_slug.strip().lower()
    if cleaned.startswith(("http://", "https://")):
        parsed_u = urlparse(cleaned)
        cleaned = parsed_u.path or ""
    else:
        cleaned = cleaned.split("?", 1)[0].split("#", 1)[0]

    # Strip /api/v1 prefix if a proxied media URL was stored
    if cleaned.startswith("/api/v1/media/"):
        cleaned = "/media/" + cleaned[len("/api/v1/media/") :]

    # Platform public static assets (/brand/...)
    if scope == "platform" and cleaned.startswith("/brand/"):
        rel_brand = cleaned[len("/brand/") :].lstrip("/")
        if rel_brand and ".." not in rel_brand and "\\" not in rel_brand:
            repo_root = Path(__file__).resolve().parents[4]
            brand_dir = (repo_root / "frontend" / "public" / "brand").resolve()
            candidate = (brand_dir / rel_brand).resolve()
            if candidate.is_relative_to(brand_dir) and candidate.is_file():
                return candidate
            plat_dir = (get_active_media_root(media_root).resolve() / "platform" / "branding").resolve()
            cand2 = (plat_dir / rel_brand).resolve()
            if cand2.is_relative_to(plat_dir) and cand2.is_file():
                return cand2
        return None

    rel_part: str | None = None
    base_prefix = f"{MEDIA_BASE_URL.rstrip('/')}/{scope}/"
    alt_prefix = f"/media/{scope}/"
    if cleaned.startswith(base_prefix):
        rel_part = cleaned[len(base_prefix) :]
    elif cleaned.startswith(alt_prefix):
        rel_part = cleaned[len(alt_prefix) :]
    elif cleaned.startswith(f"{scope}/"):
        rel_part = cleaned[len(f"{scope}/") :]
    elif not cleaned.startswith("/") and "/" in cleaned:
        # Support relative storage paths stored without leading /media/{scope}/ (e.g. "branding/logo.png")
        rel_part = cleaned
    else:
        return None

    if not rel_part or ".." in rel_part or "\\" in rel_part or rel_part.startswith("/"):
        return None

    candidate_roots: list[Path] = []
    if media_root is not None:
        candidate_roots.append(Path(media_root))
    else:
        for cand_r in (get_active_media_root(), MEDIA_ROOT, Path("/opt/school-erp/media")):
            if cand_r not in candidate_roots:
                candidate_roots.append(cand_r)

    for raw_root in candidate_roots:
        root = raw_root.resolve()
        scope_dir = (root / scope).resolve()
        if not scope_dir.is_relative_to(root):
            continue
        candidate = (scope_dir / rel_part).resolve()
        if candidate.is_relative_to(scope_dir) and candidate.is_file():
            return candidate

    return None


def resolve_logo_data_uri_sync(
    url: str | None,
    *,
    scope_slug: str,
    media_root: Path | None = None,
    allow_placeholder: bool = False,
) -> str | None:
    """Synchronously resolves a confined brand/media asset into an inline base64 `data:image/...` URI."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None

    scope = scope_slug.strip().lower()
    if scope != "platform" and not allow_placeholder and is_placeholder_brand_logo(cleaned):
        return None

    # Already an inline data:image/... URI (re-encode WEBP to PNG if needed)
    if cleaned.startswith("data:image/"):
        try:
            header, b64_data = cleaned.split(",", 1)
            if ";base64" not in header.lower():
                return cleaned
            mime = header[5:].split(";", 1)[0].strip().lower()
            if mime in {"image/webp", "image/x-icon", "image/vnd.microsoft.icon"}:
                raw = base64.b64decode(b64_data)
                return _encode_image_bytes_as_data_uri(raw, mime_hint=mime)
            return cleaned
        except Exception:
            return None

    file_path = _resolve_confined_media_path(cleaned, scope_slug=scope, media_root=media_root)
    if not file_path:
        return None
    try:
        raw_bytes = file_path.read_bytes()
    except OSError:
        return None
    return _encode_image_bytes_as_data_uri(raw_bytes, ext_hint=file_path.suffix)


async def resolve_logo_data_uri(
    url: str | None,
    *,
    scope_slug: str,
    db: AsyncSession | None = None,
    media_root: Path | None = None,
    allow_placeholder: bool = False,
) -> str | None:
    """Authoritative async logo/asset resolver for WeasyPrint PDFs.

    Accepts:
      - Confined `/media/{scope}/...` paths or relative storage paths (`branding/logo.png`)
      - Full tenant HTTPS URLs (`https://{tenant}.edu-ye.online/media/{scope}/...`)
      - `/api/v1/media/assets/{uuid}` or bare `media_assets` UUIDs (resolved via DB)
      - Existing `data:image/...;base64,...` URIs
    Converts WEBP/ICO to PNG via Pillow and returns a self-contained `data:image/...;base64,...` URI.
    """
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None

    # First try direct/confined resolution
    direct = resolve_logo_data_uri_sync(
        cleaned,
        scope_slug=scope_slug,
        media_root=media_root,
        allow_placeholder=allow_placeholder,
    )
    if direct:
        return direct

    # Attempt media_assets UUID lookup when a DB session is provided
    if db is not None and scope_slug.strip().lower() != "platform":
        asset_uuid: str | None = None
        parsed_path = urlparse(cleaned).path if cleaned.startswith(("http://", "https://")) else cleaned.split("?", 1)[0]
        if _UUID_RE.fullmatch(parsed_path.strip()):
            asset_uuid = parsed_path.strip()
        else:
            m = _API_MEDIA_UUID_RE.match(parsed_path.strip())
            if m:
                asset_uuid = m.group(1)

        if asset_uuid:
            try:
                has_tbl = (
                    await db.execute(text("SELECT to_regclass('public.media_assets') IS NOT NULL"))
                ).scalar_one()
                if has_tbl:
                    row = (
                        await db.execute(
                            text("SELECT public_url FROM media_assets WHERE id = CAST(:aid AS uuid) LIMIT 1"),
                            {"aid": asset_uuid},
                        )
                    ).mappings().first()
                    if row and row.get("public_url"):
                        return resolve_logo_data_uri_sync(
                            str(row["public_url"]),
                            scope_slug=scope_slug,
                            media_root=media_root,
                            allow_placeholder=allow_placeholder,
                        )
            except Exception:
                return None

    return None


def resolve_confined_media_file_uri(
    url: str | None,
    *,
    scope_slug: str,
    media_root: Path | None = None,
) -> str | None:
    """Maps a confined `/media/{scope_slug}/...` URL to a strictly confined `file://` URI for WeasyPrint."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if cleaned.startswith("data:image/"):
        return cleaned
    file_path = _resolve_confined_media_path(cleaned, scope_slug=scope_slug, media_root=media_root)
    return file_path.as_uri() if file_path else None


def _build_confined_url_fetcher(scope_slug: str, media_root: Path | None = None):
    """Creates a WeasyPrint URL fetcher confined strictly to `MEDIA_ROOT/{scope_slug}` and `data:`."""
    from weasyprint import default_url_fetcher

    roots: list[Path] = []
    for raw_r in ([media_root] if media_root is not None else [get_active_media_root(), MEDIA_ROOT, Path("/opt/school-erp/media")]):
        if raw_r is not None:
            r = Path(raw_r).resolve()
            if r not in roots:
                roots.append(r)
    allowed_dirs = [(r / scope_slug.strip().lower()).resolve() for r in roots]

    def _fetcher(url: str) -> dict[str, Any]:
        parsed = urlparse(url)
        if parsed.scheme == "data":
            return default_url_fetcher(url)
        if parsed.scheme == "file":
            candidate = Path(parsed.path).resolve()
            if not any(candidate.is_relative_to(ad) for ad in allowed_dirs):
                raise ValueError(
                    f"Blocked WeasyPrint local file access outside confined scope '{scope_slug}'."
                )
            return default_url_fetcher(url)
        raise ValueError(f"Blocked external/disallowed URL scheme in PDF rendering: {parsed.scheme!r}")

    return _fetcher


# ------------------------------------------------------------------
# P16: Bilingual Humanizer, Room Deduplication, Bidi & SVG Crest Helpers
# ------------------------------------------------------------------
DOC_TYPE_BILINGUAL_BADGES: dict[str, str] = {
    "CAMPUS_PASS_BADGE": "بطاقة الهوية وتصريح القاعة • Smart Campus & Exam ID",
    "EXAM_PERMIT": "تصريح دخول الاختبار • Exam Entry Permit",
    "EXAM_ENTRY_PERMIT": "تصريح دخول الاختبار • Exam Entry Permit",
    "EXAM_DOOR_ROSTER": "كشف باب قاعة الاختبار • Exam Hall Door Roster",
    "MASTER_TIMETABLE": "الجدول الدراسي المعتمد • Official Master Timetable",
    "WEEKLY_TIMETABLE": "الجدول الأسبوعي المعتمد • Official Weekly Timetable",
    "CLEARANCE_CERTIFICATE": "شهادة إخلاء طرف رسمية • Official Clearance Certificate",
    "CLEARANCE_FORM": "شهادة إخلاء طرف رسمية • Official Clearance Certificate",
    "ACADEMIC_TRANSCRIPT": "كشف الدرجات الرسمي • Official Academic Transcript",
    "TRANSCRIPT": "كشف الدرجات الرسمي • Official Academic Transcript",
    "GRADUATION_CERTIFICATE": "شهادة التخرج الرسمية • Official Graduation Certificate",
    "ENROLLMENT_VERIFICATION": "شهادة قيد رسمية • Official Enrollment Certificate",
    "ENROLLMENT_CERTIFICATE": "شهادة قيد رسمية • Official Enrollment Certificate",
    "TRANSFER_LETTER": "شهادة انتقال رسمية • Official Transfer Certificate",
    "TRANSFER_CERTIFICATE": "شهادة انتقال رسمية • Official Transfer Certificate",
    "GOOD_STANDING_CERTIFICATE": "شهادة حسن سيرة وسلوك • Certificate of Good Standing",
    "PAYROLL_SHEET": "كشف مسير الرواتب • Monthly Payroll Sheet",
    "ACADEMIC_HR_PAYROLL_SHEET": "كشف مسير الرواتب • Monthly Payroll Sheet",
    "HR_PAYROLL_REGISTER": "كشف مسير الرواتب • Monthly Payroll Sheet",
    "PAYSLIP": "قسيمة راتب • Official Payslip",
    "ACADEMIC_HR_PAYSLIP": "قسيمة راتب • Official Payslip",
    "HR_PAYSLIP": "قسيمة راتب • Official Payslip",
    "ASSET_REGISTER": "سجل الأصول الثابتة • Fixed Asset Register",
    "FIXED_ASSETS_REGISTER": "سجل الأصول الثابتة • Fixed Asset Register",
    "ROOM_QR_PLAQUE": "لوحة بلاغات الصيانة الذكية • Smart Room QR Plaque",
    "ROOM_QR_MAINTENANCE_PLAQUE": "لوحة بلاغات الصيانة الذكية • Smart Room QR Plaque",
    "VISITOR_GATE_PASS": "تصريح دخول زائر • Campus Visitor Pass",
    "TRANSPORT_MANIFEST": "كشف ركاب النقل • Transport Passenger Manifest",
    "BUDGET_VARIANCE_REPORT": "تقرير الموازنة والأداء المالي • Budget vs. Actual Report",
    "FEE_RECEIPT": "سند قبض مالي رسمي • Official Fee Receipt",
    "INVOICE": "فاتورة رسوم رسمية • Official Tuition Invoice",
    "FEE_INVOICE": "فاتورة رسوم رسمية • Official Tuition Invoice",
    "ATTENDANCE_MATRIX": "كشف الحضور والغياب • Attendance Matrix Report",
    "LIBRARY_BARCODE_LABELS": "ملصقات باركود المكتبة • Library Barcode Labels",
    "CURRICULUM_MAP": "خطة المنهج الدراسي • Official Curriculum Syllabus",
    "OFFICIAL_DOCUMENT": "وثيقة رسمية معتمدة • Official Institutional Document",
}

ENUM_VALUE_BILINGUAL_MAP: dict[str, str] = {
    "ACTIVE": "ساري / نشط (Active)",
    "SUSPENDED": "موقوف (Revoked)",
    "REVOKED": "موقوف (Revoked)",
    "EXPIRED": "منتهي الصلاحية (Expired)",
    "STUDENT": "طالب منتظم (Student)",
    "STAFF": "هيئة تدريس / موظف (Faculty & Staff)",
    "TEACHER": "هيئة تدريس / موظف (Faculty & Staff)",
    "LECTURER": "هيئة تدريس / موظف (Faculty & Staff)",
    "FACULTY": "هيئة تدريس / موظف (Faculty & Staff)",
    "VISITOR": "زائر مصرح (Authorized Visitor)",
    "VEHICLE": "مركبة مصرحة (Authorized Vehicle)",
    "EARLY_EXIT": "خروج مبكر مصرح (Approved Early Exit)",
    "POSTED": "مرحّل مالياً (Posted to GL)",
    "CLEARED": "مكتمل ومعتمد (Cleared)",
    "COMPLETED": "مكتمل ومعتمد (Cleared)",
    "APPROVED_COMPLETED": "مكتمل ومعتمد (Cleared)",
    "APPROVED": "معتمد (Approved)",
    "VALID": "ساري ومعتمد (Valid)",
    "CLEAR": "مؤهل للدخول (Clear)",
    "ELIGIBLE": "مؤهل للدخول (Eligible)",
    "FINANCIAL_HOLD": "إيقاف مالي (Financial Hold)",
    "ATTENDANCE_DN": "حرمان غياب (Attendance DN)",
    "DEPRIVED_DN": "حرمان غياب (Attendance DN)",
    "ON_HOLD": "موقوف لوجود ذمم / عهد (On Hold)",
    "PENDING": "قيد المراجعة (Pending)",
    "PENDING_STATIONS": "قيد استكمال الجهات (Pending Stations)",
    "IN_PROGRESS": "قيد الإجراء (In Progress)",
    "DRAFT": "مسودة (Draft)",
    "PUBLISHED": "منشور ومعتمد (Published)",
    "CANCELLED": "ملغى (Cancelled)",
    "PAID": "مدفوع بالكامل (Paid)",
    "PARTIAL": "مدفوع جزئياً (Partial)",
    "OVERDUE": "متأخر السداد (Overdue)",
    "OPERATIONAL": "يعمل بكفاءة (Operational)",
    "UNDER_MAINTENANCE": "تحت الصيانة (Under Maintenance)",
    "DAMAGED": "تالف (Damaged)",
    "RETIRED": "مستبعد / مكهّن (Retired)",
    "FULL_TIME": "دوام كامل (Full-Time)",
    "PART_TIME": "دوام جزئي (Part-Time)",
    "VISITING_HOURLY": "محاضر زائر بالساعة (Visiting Hourly)",
    "CONTRACTOR": "متعاقد (Contractor)",
    "ACADEMIC_FACULTY": "عضو هيئة تدريس (Academic Faculty)",
    "ADMIN_STAFF": "كادر إداري (Admin Staff)",
    "LAB_EQUIPMENT": "أجهزة معملية (Lab Equipment)",
    "IT_HARDWARE": "أجهزة تقنية وحاسوب (IT Hardware)",
    "FURNITURE": "أثاث وتجهيزات (Furniture)",
    "HVAC": "تكييف وتبريد (HVAC)",
    "PROJECTOR_AV": "صوتيات وبروجكتر (AV / Projector)",
    "VEHICLE_FLEET": "أسطول النقل (Fleet Vehicle)",
    "LECTURE_HALL": "قاعة محاضرات (Lecture Hall)",
    "EXAM_HALL": "قاعة اختبارات (Exam Hall)",
    "CLASSROOM": "فصل دراسي (Classroom)",
    "LAB": "مختبر عملي (Laboratory)",
    "SCIENCE_LAB": "مختبر علمي (Science Lab)",
    "COMPUTER_LAB": "معمل حاسوب (Computer Lab)",
    "AUDITORIUM": "مدرج رئيسي (Auditorium)",
    "LIBRARY": "مكتبة (Library)",
    "ROUND_TRIP": "ذهاب وإياب (Round Trip)",
    "PICKUP_ONLY": "ذهاب فقط (Pickup Only)",
    "DROPOFF_ONLY": "إياب فقط (Dropoff Only)",
    "PARENT": "ولي أمر (Parent)",
    "VENDOR": "مورد / مقاول (Vendor)",
    "GUEST": "ضيف رسمي (Official Guest)",
    "CHIEF_INVIGILATOR": "رئيس لجنة (Chief Invigilator)",
    "INVIGILATOR": "مراقب قاعة (Invigilator)",
    "PROCTOR": "مراقب قاعة (Invigilator)",
    "OVER_BUDGET": "تجاوز الموازنة (Over Budget)",
    "NEAR_LIMIT_85": "قريب من الحد (Near Limit)",
    "ON_TRACK": "ضمن الموازنة (On Track)",
    "WITHIN_BUDGET": "ضمن الموازنة (On Track)",
}

_COMPACT_SINGLE_PAGE_DOC_TYPES = {
    "CAMPUS_PASS_BADGE",
    "EXAM_PERMIT",
    "EXAM_ENTRY_PERMIT",
    "VISITOR_GATE_PASS",
    "ROOM_QR_PLAQUE",
    "ROOM_QR_MAINTENANCE_PLAQUE",
}

_UPPER_SNAKE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,48}$")
_BIDI_LTR_TOKEN_RE = re.compile(
    r"(?:"
    r"\([A-Za-z0-9._:/#+&,\-–—\s]*[A-Za-z0-9][A-Za-z0-9._:/#+&,\-–—\s]*\)"
    r"|\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?(?:\s*UTC)?)?"
    r"|(?:VER|PASS|PERMIT|ROSTER|FAR|QRP|BDG|BUS|PR|PS|CLR|DOC|INV|REC|EXAM|SEAT|LAB|RM)-[A-Za-z0-9._-]+"
    r"|\b[A-Z]{2,8}-\d{1,6}[A-Za-z0-9-]*\b"
    r"|\b\d{1,3}(?:,\d{3})*(?:\.\d{2})?\s*(?:YER|USD|SAR|AED|EUR|GBP|EGP|JOD|KWD|OMR|QAR|BHD)\b"
    r"|\b(?:USD|YER|SAR|AED|EUR|GBP)\s*\d{1,3}(?:,\d{3})*(?:\.\d{2})?\b"
    r"|\+\d[\d\s-]{6,}"
    r")"
)
_PURE_LTR_VALUE_RE = re.compile(r"^[A-Za-z0-9._/:@#%+,\-–—()\s]+$")


def humanize_doc_type(doc_type: str | None, locale: str = "ar") -> str:
    """Converts raw upper-snake doc_type codes into polished bilingual official document badges."""
    raw = (doc_type or "OFFICIAL_DOCUMENT").strip().upper()
    if raw in DOC_TYPE_BILINGUAL_BADGES:
        return DOC_TYPE_BILINGUAL_BADGES[raw]
    pretty_en = " ".join(part.capitalize() for part in raw.split("_") if part)
    if (locale or "ar").lower().startswith("ar"):
        return f"وثيقة رسمية • {pretty_en}"
    return pretty_en


def render_doc_type_badge_html(doc_type: str | None, locale: str = "ar") -> str:
    """Renders bilingual doc-type pill with isolated <bdi dir='rtl'> and <bdi dir='ltr'> spans."""
    badge = humanize_doc_type(doc_type, locale=locale)
    if " • " in badge:
        ar_part, en_part = badge.split(" • ", 1)
        return (
            f'<bdi dir="rtl" class="doc-type-part">{html.escape(ar_part.strip())}</bdi>'
            f'<span class="doc-type-sep">&nbsp;•&nbsp;</span>'
            f'<bdi dir="ltr" class="doc-type-part bidi-ltr">{html.escape(en_part.strip())}</bdi>'
        )
    is_ar = (locale or "ar").lower().startswith("ar")
    d = "rtl" if is_ar else "ltr"
    return f'<bdi dir="{d}" class="doc-type-part">{html.escape(badge)}</bdi>'


def humanize_enum_value(value: Any, locale: str = "ar") -> str:
    """Replaces raw upper-snake database enum tokens with human-readable bilingual labels."""
    if value is None:
        return ""
    s = str(value).strip()
    if not s:
        return ""
    upper = s.upper()
    if upper in ENUM_VALUE_BILINGUAL_MAP:
        return ENUM_VALUE_BILINGUAL_MAP[upper]
    # Handle compound slash-separated enums like "FULL_TIME / ACADEMIC_FACULTY"
    if " / " in s:
        parts = [p.strip() for p in s.split(" / ")]
        if all(p.upper() in ENUM_VALUE_BILINGUAL_MAP for p in parts):
            return " / ".join(ENUM_VALUE_BILINGUAL_MAP[p.upper()] for p in parts)
    if _UPPER_SNAKE_RE.fullmatch(s) and "_" in s:
        return " ".join(part.capitalize() for part in s.split("_") if part)
    return s


def format_room_display(
    room_code: str | None,
    room_name: str | None,
    building_name: str | None = None,
) -> str:
    """Formats a room label cleanly without duplicating room codes or trailing room numbers.

    Example:
      room_code="EXAM-101", room_name="قاعة الاختبارات المركزية 101"
        -> "قاعة الاختبارات المركزية (EXAM-101)"
      room_code="EXAM-101", room_name="قاعة الاختبارات المركزية — EXAM-101 101"
        -> "قاعة الاختبارات المركزية (EXAM-101)"
    """
    code = (room_code or "").strip()
    name = (room_name or "").strip()
    bldg = (building_name or "").strip()

    if code and name:
        # Remove exact code occurrences inside name (with surrounding separators/parens)
        cleaned = re.sub(
            rf"(?:^|[\s\-—–|/(]+){re.escape(code)}(?:$|[\s\-—–|/)]+)",
            " ",
            name,
            flags=re.IGNORECASE,
        ).strip(" -—–|/()")
        # Extract trailing numeric suffix from code (e.g. "101" from "EXAM-101")
        num_match = re.search(r"(\d+)$", code)
        if num_match and cleaned:
            trailing_num = num_match.group(1)
            cleaned = re.sub(
                rf"(?:[\s\-—–(]+){re.escape(trailing_num)}\)?$",
                "",
                cleaned,
            ).strip(" -—–|/()")
        name = cleaned

    if name and code and name.lower() != code.lower():
        label = f"{name} ({code})"
    else:
        label = name or code or "—"

    if bldg and bldg.lower() not in label.lower():
        label = f"{label} · {bldg}"
    return label


def _format_bidi_html(value: Any, *, locale: str = "ar") -> str:
    """Escapes text, humanizes raw enum strings, and wraps LTR codes/timestamps/amounts in <bdi dir='ltr'>."""
    humanized = humanize_enum_value(value, locale=locale)
    if not humanized:
        return ""
    # Pure LTR value (e.g., timestamp, pass code, seat number, admission no, currency amount)
    if _PURE_LTR_VALUE_RE.fullmatch(humanized) and any(ch.isalnum() for ch in humanized):
        return f'<bdi dir="ltr" class="bidi-ltr">{html.escape(humanized)}</bdi>'
    # Mixed RTL/LTR text: escape whole string then isolate embedded LTR codes/timestamps/amounts
    parts: list[str] = []
    last = 0
    for m in _BIDI_LTR_TOKEN_RE.finditer(humanized):
        if m.start() > last:
            parts.append(html.escape(humanized[last : m.start()]))
        parts.append(f'<bdi dir="ltr" class="bidi-ltr">{html.escape(m.group(0))}</bdi>')
        last = m.end()
    if last < len(humanized):
        parts.append(html.escape(humanized[last:]))
    return "".join(parts)


def _build_inline_crest_svg_data_uri(
    primary_color: str,
    accent_color: str,
    monogram: str,
    institution_type: str | None = None,
) -> str:
    """Builds a clean, sector-appropriate inline SVG institutional crest when no logo is uploaded."""
    p = _sanitize_hex(primary_color, "#1E3A8A")
    a = _sanitize_hex(accent_color, "#D97706")
    mono = html.escape((monogram or "ED")[:3].upper())
    inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    # Sector-appropriate geometric emblem accent at top of shield (clean heraldic lines, zero purple box)
    top_mark = (
        f'<polygon points="48,14 55,21 48,25 41,21" fill="{a}"/>'
        if inst == "COLLEGE_UNIVERSITY"
        else f'<circle cx="48" cy="20" r="4" fill="{a}"/>'
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">'
        f'<path d="M48 6 L84 18 V46 C84 68 68 83 48 90 C28 83 12 68 12 46 V18 Z" fill="#FFFFFF" stroke="{p}" stroke-width="4"/>'
        f'<path d="M48 12 L78 22 V46 C78 64 64 77 48 83 C32 77 18 64 18 46 V22 Z" fill="none" stroke="{a}" stroke-width="1.6"/>'
        f"{top_mark}"
        f'<text x="48" y="58" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" font-size="{22 if len(mono) >= 3 else 26}" font-weight="700" fill="{p}">{mono}</text>'
        f"</svg>"
    )
    b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


# ------------------------------------------------------------------
# Branding Context Loaders (Strict Tenant vs Platform Isolation)
# ------------------------------------------------------------------
async def resolve_tenant_branding_for_pdf_and_ui(
    db: AsyncSession,
    tenant: TenantContext,
    *,
    campus_id: str | None = None,
    academic_year_id: str | None = None,
    section_id: str | None = None,
    media_root: Path | None = None,
) -> dict[str, Any]:
    """Single authoritative branding resolver for WeasyPrint PDFs and UI surfaces."""
    brand_row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                       favicon_url, apple_touch_icon_url,
                       official_stamp_url, principal_signature_url,
                       primary_color, secondary_color, accent_color,
                       report_header_en, report_header_ar,
                       report_footer_en, report_footer_ar,
                       hide_platform_branding
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    # Load tenant_document_branding (prefer campus-specific row if present, else global NULL row)
    doc_brand_row = None
    has_doc_tbl = (
        await db.execute(text("SELECT to_regclass('public.tenant_document_branding') IS NOT NULL"))
    ).scalar_one()
    if has_doc_tbl:
        if campus_id:
            doc_brand_row = (
                await db.execute(
                    text(
                        """
                        SELECT official_stamp_url, principal_signature_url,
                               principal_title_en, principal_title_ar,
                               accountant_signature_url, accountant_title_en, accountant_title_ar,
                               footer_note_en, footer_note_ar, license_ministry_no,
                               watermark_enabled, watermark_text_en, watermark_text_ar, paper_size
                        FROM tenant_document_branding
                        WHERE campus_id = CAST(:cid AS uuid) OR campus_id IS NULL
                        ORDER BY (campus_id IS NOT NULL) DESC
                        LIMIT 1
                        """
                    ),
                    {"cid": str(campus_id)},
                )
            ).mappings().first()
        else:
            doc_brand_row = (
                await db.execute(
                    text(
                        """
                        SELECT official_stamp_url, principal_signature_url,
                               principal_title_en, principal_title_ar,
                               accountant_signature_url, accountant_title_en, accountant_title_ar,
                               footer_note_en, footer_note_ar, license_ministry_no,
                               watermark_enabled, watermark_text_en, watermark_text_ar, paper_size
                        FROM tenant_document_branding
                        WHERE campus_id IS NULL
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()

    # Active Campus metadata
    campus_row = None
    if campus_id:
        campus_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text, code, name_en, name_ar, address_en, address_ar, phone
                    FROM campuses WHERE id = CAST(:cid AS uuid) LIMIT 1
                    """
                ),
                {"cid": str(campus_id)},
            )
        ).mappings().first()
    if not campus_row:
        campus_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text, code, name_en, name_ar, address_en, address_ar, phone
                    FROM campuses WHERE is_active = TRUE ORDER BY created_at ASC LIMIT 1
                    """
                )
            )
        ).mappings().first()

    # Active Academic Year metadata
    ay_row = None
    if academic_year_id:
        ay_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text, code, name_en, name_ar
                    FROM academic_years WHERE id = CAST(:ay AS uuid) LIMIT 1
                    """
                ),
                {"ay": str(academic_year_id)},
            )
        ).mappings().first()
    if not ay_row:
        ay_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text, code, name_en, name_ar
                    FROM academic_years
                    ORDER BY is_current DESC, start_date DESC
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()

    # Optional Section + Grade metadata
    sec_row = None
    if section_id:
        sec_row = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text, s.section_code, s.name_en AS sec_en, s.name_ar AS sec_ar,
                           g.code AS grade_code, g.name_en AS grade_en, g.name_ar AS grade_ar
                    FROM sections s
                    JOIN programs_or_grades g ON g.id = s.program_grade_id
                    WHERE s.id = CAST(:sid AS uuid)
                    LIMIT 1
                    """
                ),
                {"sid": str(section_id)},
            )
        ).mappings().first()

    t_cfg = dict(tenant.branding_config or {})
    brand_name_en = (
        (brand_row["brand_name_en"] if brand_row else None)
        or t_cfg.get("brand_name_en")
        or tenant.slug.replace("-", " ").title()
    )
    brand_name_ar = (
        (brand_row["brand_name_ar"] if brand_row else None)
        or t_cfg.get("brand_name_ar")
        or brand_name_en
    )

    logo_candidates = [
        brand_row["logo_light_url"] if brand_row else None,
        t_cfg.get("logo_light_url"),
        t_cfg.get("logo_url"),
        brand_row.get("logo_dark_url") if brand_row else None,
        t_cfg.get("logo_dark_url"),
    ]
    logo_url = next((c for c in logo_candidates if c and not is_placeholder_brand_logo(c)), None) or (
        (brand_row["logo_light_url"] if brand_row else None) or t_cfg.get("logo_light_url")
    )
    stamp_url = (
        (doc_brand_row["official_stamp_url"] if doc_brand_row else None)
        or (brand_row["official_stamp_url"] if brand_row else None)
        or t_cfg.get("official_stamp_url")
    )
    principal_sig_url = (
        (doc_brand_row["principal_signature_url"] if doc_brand_row else None)
        or (brand_row["principal_signature_url"] if brand_row else None)
        or t_cfg.get("principal_signature_url")
    )
    accountant_sig_url = (
        doc_brand_row["accountant_signature_url"] if doc_brand_row else None
    )

    footer_en = (
        (doc_brand_row["footer_note_en"] if doc_brand_row else None)
        or (brand_row["report_footer_en"] if brand_row else None)
    )
    footer_ar = (
        (doc_brand_row["footer_note_ar"] if doc_brand_row else None)
        or (brand_row["report_footer_ar"] if brand_row else None)
    )

    paper_size = (
        (doc_brand_row["paper_size"] if doc_brand_row and doc_brand_row.get("paper_size") in {"A4", "LETTER"} else "A4")
    )

    inst_labels = _pdf_institution_labels(tenant.institution_type)
    raw_p_en = doc_brand_row["principal_title_en"] if doc_brand_row else None
    raw_p_ar = doc_brand_row["principal_title_ar"] if doc_brand_row else None
    if inst_labels["institution_type"] not in {"K12_SCHOOL", "MULTI_CAMPUS_GROUP"}:
        if raw_p_en and raw_p_en.strip().lower() == "school principal":
            raw_p_en = None
        if raw_p_ar and raw_p_ar.strip() == "مدير المدرسة":
            raw_p_ar = None

    primary_hex = _sanitize_hex(
        (brand_row["primary_color"] if brand_row else None) or t_cfg.get("primary_color"), "#1E3A8A"
    )
    accent_hex = _sanitize_hex(
        (brand_row["accent_color"] if brand_row else None) or t_cfg.get("accent_color"), "#D97706"
    )
    resolved_logo_uri: str | None = None
    for cand_logo in logo_candidates:
        if not cand_logo:
            continue
        resolved_logo_uri = await resolve_logo_data_uri(
            cand_logo,
            scope_slug=tenant.slug,
            db=db,
            media_root=media_root,
            allow_placeholder=False,
        )
        if resolved_logo_uri:
            break

    has_custom_logo = bool(resolved_logo_uri)
    if not resolved_logo_uri:
        initials = "".join(w[0] for w in str(brand_name_en).split()[:3] if w and w[0].isalnum()) or str(brand_name_en)[:2]
        resolved_logo_uri = _build_inline_crest_svg_data_uri(
            primary_hex,
            accent_hex,
            initials,
            institution_type=inst_labels["institution_type"],
        )

    stamp_data_uri = await resolve_logo_data_uri(
        stamp_url, scope_slug=tenant.slug, db=db, media_root=media_root, allow_placeholder=True
    )
    principal_sig_data_uri = await resolve_logo_data_uri(
        principal_sig_url, scope_slug=tenant.slug, db=db, media_root=media_root, allow_placeholder=True
    )
    accountant_sig_data_uri = await resolve_logo_data_uri(
        accountant_sig_url, scope_slug=tenant.slug, db=db, media_root=media_root, allow_placeholder=True
    )

    return {
        "branding_scope": "tenant",
        "institution_type": inst_labels["institution_type"],
        "pdf_labels": inst_labels,
        "slug": tenant.slug,
        "custom_domain": tenant.custom_domain,
        "brand_name_en": brand_name_en,
        "brand_name_ar": brand_name_ar,
        "logo_light_url": logo_url,
        "logo_file_uri": resolved_logo_uri,
        "logo_data_uri": resolved_logo_uri,
        "has_custom_logo": has_custom_logo,
        "official_stamp_url": stamp_url,
        "stamp_file_uri": stamp_data_uri,
        "principal_signature_url": principal_sig_url,
        "principal_sig_file_uri": principal_sig_data_uri,
        "principal_title_en": raw_p_en or inst_labels["principal_title_en"],
        "principal_title_ar": raw_p_ar or inst_labels["principal_title_ar"],
        "accountant_signature_url": accountant_sig_url,
        "accountant_sig_file_uri": accountant_sig_data_uri,
        "accountant_title_en": (doc_brand_row["accountant_title_en"] if doc_brand_row else None) or "Chief Accountant",
        "accountant_title_ar": (doc_brand_row["accountant_title_ar"] if doc_brand_row else None) or "المحاسب المالي",
        "primary_color": primary_hex,
        "secondary_color": _sanitize_hex(
            (brand_row["secondary_color"] if brand_row else None) or t_cfg.get("secondary_color"), "#0D9488"
        ),
        "accent_color": accent_hex,
        "report_header_en": brand_row["report_header_en"] if brand_row else None,
        "report_header_ar": brand_row["report_header_ar"] if brand_row else None,
        "footer_note_en": footer_en,
        "footer_note_ar": footer_ar,
        "license_ministry_no": doc_brand_row["license_ministry_no"] if doc_brand_row else None,
        "watermark_enabled": bool(doc_brand_row["watermark_enabled"]) if doc_brand_row else False,
        "watermark_text_en": (doc_brand_row["watermark_text_en"] if doc_brand_row else None) or brand_name_en,
        "watermark_text_ar": (doc_brand_row["watermark_text_ar"] if doc_brand_row else None) or brand_name_ar,
        "paper_size": paper_size,
        "hide_platform_branding": bool(
            brand_row["hide_platform_branding"] if brand_row else tenant.hide_platform_branding
        ),
        "campus_id": campus_row["id"] if campus_row else campus_id,
        "campus_name_en": campus_row["name_en"] if campus_row else None,
        "campus_name_ar": campus_row["name_ar"] if campus_row else None,
        "campus_address_en": campus_row["address_en"] if campus_row else None,
        "campus_address_ar": campus_row["address_ar"] if campus_row else None,
        "campus_phone": campus_row["phone"] if campus_row else t_cfg.get("support_phone"),
        "academic_year_id": ay_row["id"] if ay_row else academic_year_id,
        "academic_year_code": ay_row["code"] if ay_row else None,
        "academic_year_name_en": ay_row["name_en"] if ay_row else None,
        "academic_year_name_ar": ay_row["name_ar"] if ay_row else None,
        "section_id": sec_row["id"] if sec_row else section_id,
        "section_label_en": (f"{sec_row['grade_en']} — {sec_row['sec_en']}" if sec_row else None),
        "section_label_ar": (f"{sec_row['grade_ar']} — {sec_row['sec_ar']}" if sec_row else None),
    }


async def load_tenant_pdf_branding(
    db: AsyncSession,
    tenant: TenantContext,
    *,
    campus_id: str | None = None,
    academic_year_id: str | None = None,
    section_id: str | None = None,
    media_root: Path | None = None,
) -> dict[str, Any]:
    """Alias to the single authoritative `resolve_tenant_branding_for_pdf_and_ui` helper."""
    return await resolve_tenant_branding_for_pdf_and_ui(
        db,
        tenant,
        campus_id=campus_id,
        academic_year_id=academic_year_id,
        section_id=section_id,
        media_root=media_root,
    )


async def load_platform_pdf_branding(*, media_root: Path | None = None) -> dict[str, Any]:
    """Loads isolated ERP Platform branding (`edu-ye.online`) from Control Plane `platform_branding`."""
    data = dict(DEFAULT_PLATFORM_PDF_BRANDING)
    try:
        async with ControlSessionLocal() as ctrl_db:
            row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT platform_name_en, platform_name_ar,
                               logo_light_url, primary_color, secondary_color, accent_color,
                               support_email, support_phone
                        FROM platform_branding
                        WHERE id = 1
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()
            if row:
                data["brand_name_en"] = row["platform_name_en"] or data["brand_name_en"]
                data["brand_name_ar"] = row["platform_name_ar"] or data["brand_name_ar"]
                data["logo_light_url"] = row["logo_light_url"] or data["logo_light_url"]
                data["primary_color"] = _sanitize_hex(row["primary_color"], "#1E3A8A")
                data["secondary_color"] = _sanitize_hex(row["secondary_color"], "#0F766E")
                data["accent_color"] = _sanitize_hex(row["accent_color"], "#D97706")
                data["support_email"] = row["support_email"]
                data["support_phone"] = row["support_phone"]
    except Exception:
        # Fallback cleanly to canonical platform defaults if Control DB is unavailable in unit tests
        pass

    data["logo_file_uri"] = (
        resolve_logo_data_uri_sync(
            data.get("logo_light_url"), scope_slug="platform", media_root=media_root, allow_placeholder=True
        )
        or _get_platform_crest_fallback_data_uri()
    )
    data["logo_data_uri"] = data["logo_file_uri"]
    data["has_custom_logo"] = bool(data["logo_file_uri"])
    data["stamp_file_uri"] = None
    data["principal_sig_file_uri"] = None
    data["accountant_sig_file_uri"] = None
    return data


# ------------------------------------------------------------------
# Bilingual HTML Composer for Single & Batch Branded PDFs
# ------------------------------------------------------------------
def _render_single_document_body_fragment(
    *,
    branding: dict[str, Any],
    locale: str,
    doc_type: str,
    title_en: str,
    title_ar: str,
    subtitle_en: str | None = None,
    subtitle_ar: str | None = None,
    issued_to: str | None = None,
    document_no: str | None = None,
    key_values: list[tuple[str, str]] | None = None,
    summary_cards: list[dict[str, str]] | None = None,
    table_columns: list[str] | None = None,
    table_rows: list[list[Any]] | None = None,
    body_html: str | None = None,
    qr_data_uri: str | None = None,
    verification_token: str | None = None,
    verify_url: str | None = None,
    include_signatures: bool = True,
    show_accountant_signature: bool = True,
    generated_at_iso: str = "",
) -> str:
    is_ar = (locale or "ar").lower().startswith("ar")
    esc = html.escape

    school_primary_name = esc(str(branding["brand_name_ar"] if is_ar else branding["brand_name_en"]))
    school_secondary_name = esc(str(branding["brand_name_en"] if is_ar else branding["brand_name_ar"]))
    doc_title = esc(str(title_ar if is_ar else title_en))
    doc_title_alt = esc(str(title_en if is_ar else title_ar))
    doc_subtitle = esc(str((subtitle_ar if is_ar else subtitle_en) or ""))

    campus_name = esc(str((branding.get("campus_name_ar") if is_ar else branding.get("campus_name_en")) or ""))
    campus_addr = esc(str((branding.get("campus_address_ar") if is_ar else branding.get("campus_address_en")) or ""))
    campus_phone = esc(str(branding.get("campus_phone") or branding.get("support_phone") or ""))
    ay_label = esc(
        str(
            (branding.get("academic_year_name_ar") if is_ar else branding.get("academic_year_name_en"))
            or branding.get("academic_year_code")
            or ""
        )
    )
    sec_label = esc(str((branding.get("section_label_ar") if is_ar else branding.get("section_label_en")) or ""))
    license_no = esc(str(branding.get("license_ministry_no") or ""))

    logo_uri = branding.get("logo_file_uri")
    if not logo_uri:
        initials = "".join(w[0] for w in str(branding["brand_name_en"]).split()[:3] if w and w[0].isalnum()) or str(branding["brand_name_en"])[:2]
        logo_uri = _build_inline_crest_svg_data_uri(
            str(branding.get("primary_color") or "#1E3A8A"),
            str(branding.get("accent_color") or "#D97706"),
            initials,
            institution_type=branding.get("institution_type"),
        )
    logo_html = (
        f'<div class="brand-logo-wrap">'
        f'<img class="brand-logo" src="{esc(logo_uri)}" alt="{school_primary_name}" />'
        f"</div>"
    )

    pdf_labels = branding.get("pdf_labels") or _pdf_institution_labels(branding.get("institution_type"))
    meta_pills: list[str] = []
    if campus_name:
        meta_pills.append(
            f'<span class="meta-item"><strong class="meta-lbl">{pdf_labels["campus_label_ar"] if is_ar else pdf_labels["campus_label_en"]}:</strong> '
            f'<span class="meta-val">{campus_name}</span></span>'
        )
    if ay_label:
        meta_pills.append(
            f'<span class="meta-item"><strong class="meta-lbl">{pdf_labels["year_label_ar"] if is_ar else pdf_labels["year_label_en"]}:</strong> '
            f'<bdi dir="ltr" class="bidi-ltr meta-val">{ay_label}</bdi></span>'
        )
    if sec_label:
        meta_pills.append(
            f'<span class="meta-item"><strong class="meta-lbl">{pdf_labels["section_label_ar"] if is_ar else pdf_labels["section_label_en"]}:</strong> '
            f'<span class="meta-val">{sec_label}</span></span>'
        )
    if license_no:
        meta_pills.append(
            f'<span class="meta-item"><strong class="meta-lbl">{"رقم الترخيص" if is_ar else "License No"}:</strong> '
            f'<bdi dir="ltr" class="bidi-ltr meta-val">{license_no}</bdi></span>'
        )
    if issued_to:
        meta_pills.append(
            f'<span class="meta-item"><strong class="meta-lbl">{"صادرة إلى" if is_ar else "Issued To"}:</strong> '
            f'<span class="meta-val">{esc(issued_to)}</span></span>'
        )
    if document_no:
        meta_pills.append(
            f'<span class="meta-item"><strong class="meta-lbl">{"المرجع" if is_ar else "Ref"}:</strong> '
            f'<bdi dir="ltr" class="bidi-ltr meta-val">{esc(document_no)}</bdi></span>'
        )

    campus_contact_bits = []
    if campus_addr:
        campus_contact_bits.append(f"<span>{campus_addr}</span>")
    if campus_phone:
        campus_contact_bits.append(f'<bdi dir="ltr" class="bidi-ltr">{campus_phone}</bdi>')
    campus_contact_html = (
        f'<div class="school-contact">{" · ".join(campus_contact_bits)}</div>' if campus_contact_bits else ""
    )

    kv_html = ""
    if key_values:
        cells = []
        for idx in range(0, len(key_values), 2):
            k1, v1 = key_values[idx]
            v1_html = _format_bidi_html(v1, locale=locale)
            if idx + 1 < len(key_values):
                k2, v2 = key_values[idx + 1]
                v2_html = _format_bidi_html(v2, locale=locale)
                cells.append(
                    f"<tr><td class='kv-k'>{esc(str(k1))}</td><td class='kv-v'>{v1_html}</td>"
                    f"<td class='kv-k'>{esc(str(k2))}</td><td class='kv-v'>{v2_html}</td></tr>"
                )
            else:
                cells.append(
                    f"<tr><td class='kv-k'>{esc(str(k1))}</td><td class='kv-v' colspan='3'>{v1_html}</td></tr>"
                )
        kv_html = f'<table class="kv-table">{"".join(cells)}</table>'

    cards_html = ""
    if summary_cards:
        card_cells = "".join(
            f'<td class="kpi-cell"><div class="kpi-card">'
            f'<div class="kpi-label">{esc(str(c.get("label", "")))}</div>'
            f'<div class="kpi-value">{_format_bidi_html(c.get("value", ""), locale=locale)}</div>'
            f"</div></td>"
            for c in summary_cards
        )
        cards_html = f'<table class="kpi-table" role="presentation"><tr>{card_cells}</tr></table>'

    table_html = ""
    if table_columns:
        th_html = "".join(f"<th>{esc(str(col))}</th>" for col in table_columns)
        tr_list = []
        for row in (table_rows or []):
            tds = "".join(f"<td>{_format_bidi_html(cell, locale=locale)}</td>" for cell in row)
            tr_list.append(f"<tr>{tds}</tr>")
        if not tr_list:
            empty_txt = "لا توجد سجلات مطابقة" if is_ar else "No matching records"
            tr_list.append(f"<tr><td colspan='{len(table_columns)}' class='empty-row'>{empty_txt}</td></tr>")
        table_html = (
            f'<table class="data-table"><thead><tr>{th_html}</tr></thead>'
            f'<tbody>{"".join(tr_list)}</tbody></table>'
        )

    signatures_html = ""
    if include_signatures:
        stamp_uri = branding.get("stamp_file_uri")
        p_sig_uri = branding.get("principal_sig_file_uri")
        a_sig_uri = branding.get("accountant_sig_file_uri")
        p_title = esc(str(branding["principal_title_ar"] if is_ar else branding["principal_title_en"]))
        a_title = esc(str(branding["accountant_title_ar"] if is_ar else branding["accountant_title_en"]))
        stamp_label = pdf_labels["stamp_label_ar"] if is_ar else pdf_labels["stamp_label_en"]

        p_img = f'<img class="sig-img" src="{esc(p_sig_uri)}" alt="{p_title}" />' if p_sig_uri else '<div class="sig-spacer"></div>'
        s_img = f'<img class="stamp-img" src="{esc(stamp_uri)}" alt="{stamp_label}" />' if stamp_uri else '<div class="stamp-placeholder"></div>'
        a_box = ""
        if show_accountant_signature:
            a_img = f'<img class="sig-img" src="{esc(a_sig_uri)}" alt="{a_title}" />' if a_sig_uri else '<div class="sig-spacer"></div>'
            a_box = f'<td class="sig-col">{a_img}<div class="sig-line">{a_title}</div></td>'

        signatures_html = (
            '<table class="signatures-block" role="presentation"><tr>'
            f'<td class="sig-col">{p_img}<div class="sig-line">{p_title}</div></td>'
            f'<td class="sig-col">{s_img}<div class="sig-line">{stamp_label}</div></td>'
            f"{a_box}"
            "</tr></table>"
        )

    qr_block_html = ""
    if qr_data_uri and verification_token:
        verify_heading = "التحقق الرقمي من صحة الوثيقة" if is_ar else "Digital Authenticity Verification"
        verify_hint = (
            "امسح رمز QR للتحقق الفوري من أصالة الوثيقة وعدم تعديلها"
            if is_ar
            else "Scan QR code to verify official authenticity and integrity"
        )
        qr_block_html = (
            '<table class="verify-strip" role="presentation"><tr>'
            f'<td class="verify-qr-cell"><img class="qr-img" src="{qr_data_uri}" alt="QR Verification" /></td>'
            '<td class="verify-meta">'
            f'<div class="verify-title">{verify_heading}</div>'
            f'<div class="verify-hint">{verify_hint}</div>'
            f'<div class="verify-code"><bdi dir="ltr" class="bidi-ltr">Token: <strong>{esc(verification_token)}</strong></bdi></div>'
            f'<div class="verify-url"><bdi dir="ltr" class="bidi-ltr">{esc(verify_url or "")}</bdi></div>'
            "</td>"
            "</tr></table>"
        )

    footer_note = esc(str((branding.get("footer_note_ar") if is_ar else branding.get("footer_note_en")) or ""))
    watermark_html = ""
    if branding.get("watermark_enabled"):
        wm_text = esc(
            str(
                (branding.get("watermark_text_ar") if is_ar else branding.get("watermark_text_en"))
                or (branding["brand_name_ar"] if is_ar else branding["brand_name_en"])
            )
        )
        watermark_html = f'<div class="watermark">{wm_text}</div>'

    ts_label = "تاريخ الإصدار" if is_ar else "Generated"
    doc_type_badge_html = render_doc_type_badge_html(doc_type, locale=locale)
    compact_cls = " compact-card" if (doc_type or "").strip().upper() in _COMPACT_SINGLE_PAGE_DOC_TYPES else ""
    dir_attr = "rtl" if is_ar else "ltr"

    return (
        f'<div class="doc-sheet{compact_cls}">'
        f"{watermark_html}"
        '<header class="letterhead">'
        '<table class="letterhead-table" role="presentation"><tr>'
        '<td class="letterhead-brand-cell">'
        '<table class="brand-identity-table" role="presentation"><tr>'
        f'<td class="brand-logo-cell">{logo_html}</td>'
        '<td class="brand-text-cell">'
        f'<h1 class="school-name">{school_primary_name}</h1>'
        f'<div class="school-name-alt"><bdi dir="{"ltr" if is_ar else "rtl"}">{school_secondary_name}</bdi></div>'
        f"{campus_contact_html}"
        "</td>"
        "</tr></table>"
        "</td>"
        '<td class="letterhead-badge-cell">'
        f'<div class="doc-type-chip" dir="{dir_attr}">{doc_type_badge_html}</div>'
        f'<h2 class="doc-title">{doc_title}</h2>'
        f'<div class="doc-title-alt">{doc_title_alt}</div>'
        f'{f"<div class=doc-subtitle>{doc_subtitle}</div>" if doc_subtitle else ""}'
        f'<div class="doc-timestamp" dir="{dir_attr}">{ts_label}: <bdi dir="ltr" class="bidi-ltr">{esc(generated_at_iso)}</bdi></div>'
        "</td>"
        "</tr></table>"
        "</header>"
        f'{f"<div class=meta-strip>{chr(10).join(meta_pills)}</div>" if meta_pills else ""}'
        f"{kv_html}"
        f"{cards_html}"
        f"{table_html}"
        f'{f"<div class=custom-body>{body_html}</div>" if body_html else ""}'
        f"{signatures_html}"
        f"{qr_block_html}"
        f'{f"<div class=official-footer-note>{footer_note}</div>" if footer_note else ""}'
        "</div>"
    )


def build_branded_document_html(
    *,
    branding: dict[str, Any],
    locale: str = "ar",
    fragments: list[str],
    landscape: bool = False,
    title: str = "Official Document",
) -> str:
    """Wraps one or more document fragments in a unified bilingual WeasyPrint HTML document."""
    is_ar = (locale or "ar").lower().startswith("ar")
    direction = "rtl" if is_ar else "ltr"
    paper_size = branding.get("paper_size") if branding.get("paper_size") in {"A4", "LETTER"} else "A4"
    page_spec = f"{paper_size} landscape" if landscape else paper_size
    primary = _sanitize_hex(branding.get("primary_color"), "#1E3A8A")
    secondary = _sanitize_hex(branding.get("secondary_color"), "#0D9488")
    accent = _sanitize_hex(branding.get("accent_color"), "#D97706")
    generated_stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    page_counter_expr = (
        '"صفحة " counter(page) " من " counter(pages)'
        if is_ar
        else '"Page " counter(page) " of " counter(pages)'
    )
    footer_brand = (
        branding.get("brand_name_ar") if is_ar else branding.get("brand_name_en")
    ) or "Official Document"
    footer_brand_css = str(footer_brand).replace("\\", "\\\\").replace('"', '\\"')
    text_align = "right" if is_ar else "left"
    opp_align = "left" if is_ar else "right"
    logo_gap_side = "padding-left" if is_ar else "padding-right"
    brand_gap_side = "padding-left" if is_ar else "padding-right"
    meta_div_side = "border-left" if is_ar else "border-right"
    qr_gap_side = "padding-left" if is_ar else "padding-right"

    joined = '<div class="page-break"></div>'.join(fragments)

    return f"""<!DOCTYPE html>
<html lang="{'ar' if is_ar else 'en'}" dir="{direction}">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(title)}</title>
  <style>
    @page {{
      size: {page_spec};
      margin: 11mm 11mm 15mm 11mm;
      @bottom-left {{
        content: "{footer_brand_css} · {generated_stamp}";
        font-family: "DejaVu Sans", Arial, sans-serif;
        font-size: 7.5pt;
        color: #64748b;
      }}
      @bottom-right {{
        content: {page_counter_expr};
        font-family: "DejaVu Sans", Arial, sans-serif;
        font-size: 8pt;
        font-weight: 600;
        color: #334155;
      }}
    }}

    :root {{
      --brand-primary: {primary};
      --brand-secondary: {secondary};
      --brand-accent: {accent};
      --ink-900: #0f172a;
      --ink-700: #334155;
      --ink-500: #64748b;
      --border: #cbd5e1;
      --surface: #f8fafc;
    }}

    * {{ box-sizing: border-box; }}

    body {{
      margin: 0;
      padding: 0;
      font-family: "DejaVu Sans", "Noto Naskh Arabic", "Cairo", Arial, sans-serif;
      font-size: 9.2pt;
      line-height: 1.45;
      color: var(--ink-900);
      background: #ffffff;
    }}

    .bidi-ltr {{
      direction: ltr;
      unicode-bidi: isolate;
      display: inline-block;
    }}

    .doc-sheet {{
      position: relative;
      width: 100%;
    }}

    .page-break {{
      page-break-after: always;
      break-after: page;
    }}

    .watermark {{
      position: fixed;
      top: 44%;
      left: 50%;
      transform: translate(-50%, -50%) rotate(-32deg);
      font-size: 40pt;
      font-weight: 700;
      color: rgba(30, 58, 138, 0.06);
      white-space: nowrap;
      pointer-events: none;
      z-index: 0;
    }}

    /* Table-based letterhead guarantees zero RTL/LTR logo overlap in WeasyPrint */
    .letterhead {{
      border-bottom: 2.5pt solid var(--brand-primary);
      padding-bottom: 8pt;
      margin-bottom: 9pt;
      position: relative;
      z-index: 1;
      width: 100%;
    }}

    .letterhead-table {{
      width: 100%;
      border-collapse: collapse;
      table-layout: fixed;
    }}

    .letterhead-brand-cell {{
      width: 57%;
      vertical-align: middle;
      {brand_gap_side}: 14pt;
    }}

    .letterhead-badge-cell {{
      width: 43%;
      vertical-align: middle;
      text-align: {opp_align};
    }}

    .brand-identity-table {{
      width: 100%;
      border-collapse: collapse;
      table-layout: auto;
    }}

    .brand-logo-cell {{
      width: 66pt;
      vertical-align: middle;
      {logo_gap_side}: 14pt;
    }}

    .brand-text-cell {{
      vertical-align: middle;
      text-align: {text_align};
      word-wrap: break-word;
      overflow-wrap: break-word;
    }}

    .brand-logo-wrap {{
      width: 54pt;
      height: 54pt;
      background: #ffffff;
      border: 0.75pt solid #e2e8f0;
      border-radius: 7pt;
      padding: 3pt;
      display: flex;
      align-items: center;
      justify-content: center;
    }}

    .brand-logo {{
      max-width: 48pt;
      max-height: 48pt;
      width: auto;
      height: auto;
      object-fit: contain;
      display: block;
    }}

    .school-name {{
      margin: 0;
      font-size: 13pt;
      font-weight: 700;
      line-height: 1.3;
      color: var(--brand-primary);
      word-wrap: break-word;
    }}

    .school-name-alt {{
      font-size: 8.6pt;
      font-weight: 600;
      color: var(--ink-700);
      margin-top: 2pt;
      word-wrap: break-word;
    }}

    .school-contact {{
      font-size: 7.6pt;
      color: var(--ink-500);
      margin-top: 2pt;
    }}

    .doc-type-chip {{
      display: inline-block;
      background: var(--brand-secondary);
      color: #ffffff;
      padding: 2.5pt 8pt;
      border-radius: 4pt;
      font-size: 7.2pt;
      font-weight: 700;
      line-height: 1.45;
      margin-bottom: 4pt;
      max-width: 100%;
      unicode-bidi: isolate;
    }}

    .doc-type-part {{
      display: inline-block;
      white-space: nowrap;
    }}

    .doc-type-sep {{
      display: inline-block;
      opacity: 0.85;
    }}

    .doc-title {{
      margin: 0;
      font-size: 11.5pt;
      font-weight: 700;
      line-height: 1.3;
      color: var(--ink-900);
    }}

    .doc-title-alt {{
      font-size: 8.2pt;
      color: var(--ink-500);
      margin-top: 1pt;
    }}

    .doc-subtitle {{
      font-size: 8pt;
      color: var(--brand-accent);
      font-weight: 600;
      margin-top: 2pt;
    }}

    .doc-timestamp {{
      font-size: 7.4pt;
      color: var(--ink-500);
      margin-top: 3pt;
      direction: {direction};
      text-align: {text_align};
      unicode-bidi: isolate;
    }}

    /* Structured inline-block metadata ribbon with explicit padding & RTL/LTR dividers */
    .meta-strip {{
      background: var(--surface);
      border: 0.75pt solid var(--border);
      border-radius: 5pt;
      padding: 4pt 6pt;
      margin-bottom: 9pt;
      font-size: 8pt;
      color: var(--ink-700);
      line-height: 1.55;
    }}

    .meta-item {{
      display: inline-block;
      padding: 2pt 9pt;
      margin: 1.5pt 0;
      {meta_div_side}: 0.75pt solid #cbd5e1;
      vertical-align: middle;
    }}

    .meta-item:last-child {{
      {meta_div_side}: none;
    }}

    .meta-lbl {{
      color: var(--ink-900);
      font-weight: 700;
    }}

    .meta-val {{
      color: var(--ink-700);
    }}

    .kv-table {{
      width: 100%;
      border-collapse: collapse;
      margin-bottom: 9pt;
      font-size: 8.4pt;
    }}

    .kv-table td {{
      padding: 4pt 7pt;
      border: 0.5pt solid var(--border);
      vertical-align: middle;
    }}

    .kv-k {{
      background: var(--surface);
      font-weight: 700;
      color: var(--ink-700);
      width: 19%;
    }}

    .kv-v {{
      width: 31%;
      color: var(--ink-900);
    }}

    .kpi-table {{
      width: 100%;
      border-collapse: separate;
      border-spacing: 6pt 0;
      margin: 0 -6pt 10pt -6pt;
    }}

    .kpi-cell {{
      vertical-align: top;
    }}

    .kpi-card {{
      border: 0.75pt solid var(--border);
      border-top: 2.5pt solid var(--brand-primary);
      border-radius: 4pt;
      padding: 6pt 8pt;
      background: #ffffff;
    }}

    .kpi-label {{
      font-size: 7.4pt;
      color: var(--ink-500);
    }}

    .kpi-value {{
      font-size: 11pt;
      font-weight: 700;
      color: var(--ink-900);
      margin-top: 2pt;
    }}

    .data-table {{
      width: 100%;
      border-collapse: collapse;
      margin-bottom: 11pt;
      font-size: 8.1pt;
    }}

    .data-table thead th {{
      background: var(--brand-primary);
      color: #ffffff;
      padding: 5pt 6pt;
      text-align: {text_align};
      border: 0.5pt solid var(--brand-primary);
      font-weight: 700;
    }}

    .data-table tbody td {{
      padding: 4.5pt 6pt;
      border: 0.5pt solid var(--border);
      text-align: {text_align};
      vertical-align: top;
      word-break: break-word;
    }}

    .data-table tbody tr:nth-child(even) {{
      background: var(--surface);
    }}

    .empty-row {{
      text-align: center !important;
      color: var(--ink-500);
      padding: 12pt !important;
    }}

    .custom-body {{
      margin-bottom: 10pt;
    }}

    .signatures-block {{
      width: 100%;
      border-collapse: separate;
      border-spacing: 12pt 0;
      margin-top: 12pt;
      padding-top: 4pt;
      page-break-inside: avoid;
      break-inside: avoid;
    }}

    .sig-col {{
      text-align: center;
      vertical-align: bottom;
    }}

    .sig-img {{
      max-height: 36pt;
      max-width: 104pt;
      object-fit: contain;
      display: block;
      margin: 0 auto 4pt auto;
    }}

    .stamp-img {{
      max-height: 48pt;
      max-width: 76pt;
      object-fit: contain;
      display: block;
      margin: 0 auto 4pt auto;
    }}

    .sig-spacer {{
      height: 28pt;
    }}

    .stamp-placeholder {{
      height: 34pt;
    }}

    .sig-line {{
      border-top: 0.75pt solid var(--ink-500);
      padding-top: 3.5pt;
      font-size: 8pt;
      font-weight: 700;
      color: var(--ink-700);
    }}

    .verify-strip {{
      width: 100%;
      border-collapse: collapse;
      margin-top: 10pt;
      border: 0.75pt dashed var(--border);
      border-radius: 6pt;
      background: var(--surface);
      page-break-inside: avoid;
      break-inside: avoid;
    }}

    .verify-qr-cell {{
      width: 70pt;
      padding: 6pt;
      vertical-align: middle;
      {qr_gap_side}: 10pt;
    }}

    .qr-img {{
      width: 54pt;
      height: 54pt;
      display: block;
      background: #ffffff;
      padding: 2pt;
      border: 0.5pt solid var(--border);
      border-radius: 3pt;
    }}

    .verify-meta {{
      padding: 6pt 8pt;
      vertical-align: middle;
      font-size: 7.6pt;
      color: var(--ink-700);
      line-height: 1.4;
      text-align: {text_align};
    }}

    .verify-title {{
      font-weight: 700;
      color: var(--brand-primary);
      font-size: 8.2pt;
    }}

    .verify-code {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 7.4pt;
      margin-top: 2pt;
    }}

    .verify-url {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 6.9pt;
      color: var(--ink-500);
      word-break: break-all;
    }}

    .official-footer-note {{
      margin-top: 8pt;
      padding-top: 5pt;
      border-top: 0.5pt solid var(--border);
      font-size: 7.6pt;
      color: var(--ink-500);
      text-align: center;
    }}

    /* Compact single-page fit for Smart Passes, Exam Permits, Visitor Badges & Room QR Plaques */
    .compact-card .letterhead {{
      padding-bottom: 6pt;
      margin-bottom: 7pt;
    }}
    .compact-card .meta-strip {{
      margin-bottom: 7pt;
      padding: 3pt 5pt;
    }}
    .compact-card .kv-table {{
      margin-bottom: 7pt;
    }}
    .compact-card .kv-table td {{
      padding: 3.5pt 6pt;
    }}
    .compact-card .custom-body {{
      margin-bottom: 7pt;
    }}
    .compact-card .signatures-block {{
      margin-top: 8pt;
    }}
    .compact-card .sig-spacer {{
      height: 20pt;
    }}
    .compact-card .stamp-placeholder {{
      height: 24pt;
    }}
    .compact-card .verify-strip {{
      margin-top: 8pt;
    }}
    .compact-card .qr-img {{
      width: 48pt;
      height: 48pt;
    }}
  </style>
</head>
<body>
  {joined}
</body>
</html>"""


# ------------------------------------------------------------------
# Cryptographic Verification DB Persistence
# ------------------------------------------------------------------
async def _insert_verification_record(
    db: AsyncSession,
    *,
    token: str,
    doc_type: str,
    entity_id: str | None,
    campus_id: str | None,
    section_id: str | None,
    title_en: str,
    title_ar: str,
    issued_to: str | None,
    sha256_hash: str,
    metadata: dict[str, Any],
    created_by: str | None,
    commit: bool = True,
) -> None:
    has_tbl = (
        await db.execute(text("SELECT to_regclass('public.document_verifications') IS NOT NULL"))
    ).scalar_one()
    if not has_tbl:
        return
    await db.execute(
        text(
            """
            INSERT INTO document_verifications (
                token, doc_type, entity_id, campus_id, section_id,
                title, title_ar, issued_to, sha256_hash, metadata_json, created_by
            )
            VALUES (
                :token, :doc_type, CAST(:entity_id AS uuid), CAST(:campus_id AS uuid),
                CAST(:section_id AS uuid), :title, :title_ar, :issued_to, :sha256_hash,
                CAST(:metadata_json AS jsonb), CAST(:created_by AS uuid)
            )
            """
        ),
        {
            "token": token,
            "doc_type": doc_type[:60],
            "entity_id": str(entity_id) if entity_id else None,
            "campus_id": str(campus_id) if campus_id else None,
            "section_id": str(section_id) if section_id else None,
            "title": title_en[:255],
            "title_ar": title_ar[:255],
            "issued_to": (issued_to[:255] if issued_to else None),
            "sha256_hash": sha256_hash,
            "metadata_json": json.dumps(metadata, ensure_ascii=False, default=str),
            "created_by": str(created_by) if created_by else None,
        },
    )
    if commit:
        await db.commit()


# ------------------------------------------------------------------
# Primary Public APIs: Single PDF & Batch PDF / ZIP Pack
# ------------------------------------------------------------------
async def render_branded_pdf(
    *,
    db: AsyncSession | None,
    tenant: TenantContext | None,
    doc_type: str,
    title_en: str,
    title_ar: str,
    locale: str = "ar",
    branding_scope: Literal["tenant", "platform"] = "tenant",
    subtitle_en: str | None = None,
    subtitle_ar: str | None = None,
    issued_to: str | None = None,
    document_no: str | None = None,
    entity_id: str | None = None,
    campus_id: str | None = None,
    academic_year_id: str | None = None,
    section_id: str | None = None,
    key_values: list[tuple[str, str]] | None = None,
    summary_cards: list[dict[str, str]] | None = None,
    table_columns: list[str] | None = None,
    table_rows: list[list[Any]] | None = None,
    body_html: str | None = None,
    landscape: bool = False,
    include_signatures: bool = True,
    show_accountant_signature: bool = True,
    record_verification: bool = True,
    created_by: str | None = None,
    metadata: dict[str, Any] | None = None,
    commit_verification: bool = True,
    media_root: Path | None = None,
) -> RenderedBrandedPDF:
    """Renders a single branded bilingual WeasyPrint PDF with embedded QR verification."""
    from weasyprint import HTML

    if branding_scope == "platform" or tenant is None or db is None:
        effective_scope: Literal["tenant", "platform"] = "platform"
        branding = await load_platform_pdf_branding(media_root=media_root)
        scope_slug = "platform"
        custom_domain = None
    else:
        effective_scope = "tenant"
        branding = await load_tenant_pdf_branding(
            db,
            tenant,
            campus_id=campus_id,
            academic_year_id=academic_year_id,
            section_id=section_id,
            media_root=media_root,
        )
        scope_slug = tenant.slug
        custom_domain = tenant.custom_domain

    token: str | None = None
    verify_url: str | None = None
    qr_uri: str | None = None

    if record_verification:
        token = generate_verification_token(
            tenant_slug=scope_slug,
            doc_type=doc_type,
            entity_id=entity_id,
        )
        verify_url = build_verification_url(
            tenant_slug=scope_slug,
            token=token,
            branding_scope=effective_scope,
            custom_domain=custom_domain,
        )
        qr_uri = generate_qr_data_uri(verify_url)

    generated_at_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    fragment = _render_single_document_body_fragment(
        branding=branding,
        locale=locale,
        doc_type=doc_type,
        title_en=title_en,
        title_ar=title_ar,
        subtitle_en=subtitle_en,
        subtitle_ar=subtitle_ar,
        issued_to=issued_to,
        document_no=document_no,
        key_values=key_values,
        summary_cards=summary_cards,
        table_columns=table_columns,
        table_rows=table_rows,
        body_html=body_html,
        qr_data_uri=qr_uri,
        verification_token=token,
        verify_url=verify_url,
        include_signatures=include_signatures,
        show_accountant_signature=show_accountant_signature,
        generated_at_iso=generated_at_iso,
    )
    full_html = build_branded_document_html(
        branding=branding,
        locale=locale,
        fragments=[fragment],
        landscape=landscape,
        title=title_ar if (locale or "ar").lower().startswith("ar") else title_en,
    )

    fetcher = _build_confined_url_fetcher(scope_slug, media_root=media_root)
    pdf_bytes = HTML(string=full_html, url_fetcher=fetcher).write_pdf()
    sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()

    meta_payload = {
        **(metadata or {}),
        "branding_scope": effective_scope,
        "locale": locale,
        "document_no": document_no,
        "campus_name_en": branding.get("campus_name_en"),
        "campus_name_ar": branding.get("campus_name_ar"),
        "academic_year_code": branding.get("academic_year_code"),
        "section_label_en": branding.get("section_label_en"),
        "section_label_ar": branding.get("section_label_ar"),
        "verify_url": verify_url,
    }

    if record_verification and token and db is not None and effective_scope == "tenant":
        await _insert_verification_record(
            db,
            token=token,
            doc_type=doc_type,
            entity_id=entity_id,
            campus_id=branding.get("campus_id") or campus_id,
            section_id=branding.get("section_id") or section_id,
            title_en=title_en,
            title_ar=title_ar,
            issued_to=issued_to,
            sha256_hash=sha256_hash,
            metadata=meta_payload,
            created_by=created_by,
            commit=commit_verification,
        )

    safe_name = _SAFE_FILENAME_RE.sub("_", f"{scope_slug}_{doc_type.lower()}_{document_no or 'doc'}").strip("_")
    return RenderedBrandedPDF(
        pdf_bytes=pdf_bytes,
        sha256_hash=sha256_hash,
        verification_token=token,
        verify_url=verify_url,
        filename=f"{safe_name}.pdf",
        branding_scope=effective_scope,
        doc_type=doc_type,
        title_en=title_en,
        title_ar=title_ar,
        page_size=branding.get("paper_size", "A4"),
        metadata=meta_payload,
    )


async def render_batch_branded_pdfs(
    *,
    db: AsyncSession | None,
    tenant: TenantContext | None,
    items: list[dict[str, Any]],
    output_format: Literal["PDF", "ZIP"] = "PDF",
    locale: str = "ar",
    branding_scope: Literal["tenant", "platform"] = "tenant",
    campus_id: str | None = None,
    academic_year_id: str | None = None,
    section_id: str | None = None,
    batch_name: str = "batch_documents",
    landscape: bool = False,
    created_by: str | None = None,
    media_root: Path | None = None,
) -> BatchRenderedResult:
    """Renders a batch of branded documents into either a Multi-Page PDF or a ZIP pack with manifest."""
    from weasyprint import HTML

    if not items:
        raise ValueError("Batch items list cannot be empty.")

    fmt = output_format.strip().upper()
    if fmt not in {"PDF", "ZIP"}:
        raise ValueError("output_format must be 'PDF' or 'ZIP'.")

    if branding_scope == "platform" or tenant is None or db is None:
        effective_scope: Literal["tenant", "platform"] = "platform"
        branding = await load_platform_pdf_branding(media_root=media_root)
        scope_slug = "platform"
        custom_domain = None
    else:
        effective_scope = "tenant"
        branding = await load_tenant_pdf_branding(
            db,
            tenant,
            campus_id=campus_id,
            academic_year_id=academic_year_id,
            section_id=section_id,
            media_root=media_root,
        )
        scope_slug = tenant.slug
        custom_domain = tenant.custom_domain

    safe_batch = _SAFE_FILENAME_RE.sub("_", f"{scope_slug}_{batch_name}").strip("_")
    manifest: list[dict[str, Any]] = []

    if fmt == "ZIP":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, item in enumerate(items, start=1):
                rendered = await render_branded_pdf(
                    db=db,
                    tenant=tenant,
                    doc_type=str(item.get("doc_type") or "OFFICIAL_DOCUMENT"),
                    title_en=str(item.get("title_en") or f"Document {idx}"),
                    title_ar=str(item.get("title_ar") or f"وثيقة {idx}"),
                    locale=str(item.get("locale") or locale),
                    branding_scope=effective_scope,
                    subtitle_en=item.get("subtitle_en"),
                    subtitle_ar=item.get("subtitle_ar"),
                    issued_to=item.get("issued_to"),
                    document_no=item.get("document_no") or f"BATCH-{idx:03d}",
                    entity_id=item.get("entity_id"),
                    campus_id=item.get("campus_id") or campus_id,
                    academic_year_id=item.get("academic_year_id") or academic_year_id,
                    section_id=item.get("section_id") or section_id,
                    key_values=item.get("key_values"),
                    summary_cards=item.get("summary_cards"),
                    table_columns=item.get("table_columns"),
                    table_rows=item.get("table_rows"),
                    body_html=item.get("body_html"),
                    landscape=bool(item.get("landscape", landscape)),
                    include_signatures=bool(item.get("include_signatures", True)),
                    show_accountant_signature=bool(item.get("show_accountant_signature", True)),
                    record_verification=bool(item.get("record_verification", True)),
                    created_by=created_by,
                    metadata=item.get("metadata"),
                    commit_verification=False,
                    media_root=media_root,
                )
                entry_name = f"{idx:03d}_{_SAFE_FILENAME_RE.sub('_', str(item.get('document_no') or item.get('issued_to') or idx)).strip('_')}.pdf"
                zf.writestr(entry_name, rendered.pdf_bytes)
                manifest.append(
                    {
                        "filename": entry_name,
                        "doc_type": rendered.doc_type,
                        "title_en": rendered.title_en,
                        "title_ar": rendered.title_ar,
                        "issued_to": item.get("issued_to"),
                        "verification_token": rendered.verification_token,
                        "verify_url": rendered.verify_url,
                        "sha256": rendered.sha256_hash,
                    }
                )
            zf.writestr(
                "manifest.json",
                json.dumps(
                    {
                        "generated_at": datetime.now(timezone.utc).isoformat(),
                        "branding_scope": effective_scope,
                        "document_count": len(manifest),
                        "documents": manifest,
                    },
                    indent=2,
                    ensure_ascii=False,
                ).encode("utf-8"),
            )
        if db is not None and effective_scope == "tenant":
            await db.commit()
        zip_bytes = buf.getvalue()
        return BatchRenderedResult(
            content_bytes=zip_bytes,
            sha256_hash=hashlib.sha256(zip_bytes).hexdigest(),
            output_format="ZIP",
            mime_type="application/zip",
            filename=f"{safe_batch}.zip",
            document_count=len(manifest),
            manifest=manifest,
        )

    # Multi-Page single PDF with per-item verification tokens & QR codes
    generated_at_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    fragments: list[str] = []
    pending_verifications: list[dict[str, Any]] = []

    for idx, item in enumerate(items, start=1):
        doc_type = str(item.get("doc_type") or "OFFICIAL_DOCUMENT")
        title_en = str(item.get("title_en") or f"Document {idx}")
        title_ar = str(item.get("title_ar") or f"وثيقة {idx}")
        entity_id = item.get("entity_id")
        token = generate_verification_token(
            tenant_slug=scope_slug, doc_type=doc_type, entity_id=entity_id
        )
        verify_url = build_verification_url(
            tenant_slug=scope_slug,
            token=token,
            branding_scope=effective_scope,
            custom_domain=custom_domain,
        )
        qr_uri = generate_qr_data_uri(verify_url)
        fragments.append(
            _render_single_document_body_fragment(
                branding=branding,
                locale=str(item.get("locale") or locale),
                doc_type=doc_type,
                title_en=title_en,
                title_ar=title_ar,
                subtitle_en=item.get("subtitle_en"),
                subtitle_ar=item.get("subtitle_ar"),
                issued_to=item.get("issued_to"),
                document_no=item.get("document_no") or f"BATCH-{idx:03d}",
                key_values=item.get("key_values"),
                summary_cards=item.get("summary_cards"),
                table_columns=item.get("table_columns"),
                table_rows=item.get("table_rows"),
                body_html=item.get("body_html"),
                qr_data_uri=qr_uri,
                verification_token=token,
                verify_url=verify_url,
                include_signatures=bool(item.get("include_signatures", True)),
                show_accountant_signature=bool(item.get("show_accountant_signature", True)),
                generated_at_iso=generated_at_iso,
            )
        )
        pending_verifications.append(
            {
                "token": token,
                "verify_url": verify_url,
                "doc_type": doc_type,
                "entity_id": entity_id,
                "campus_id": item.get("campus_id") or branding.get("campus_id") or campus_id,
                "section_id": item.get("section_id") or branding.get("section_id") or section_id,
                "title_en": title_en,
                "title_ar": title_ar,
                "issued_to": item.get("issued_to"),
                "metadata": item.get("metadata") or {},
            }
        )

    full_html = build_branded_document_html(
        branding=branding,
        locale=locale,
        fragments=fragments,
        landscape=landscape,
        title=batch_name,
    )
    fetcher = _build_confined_url_fetcher(scope_slug, media_root=media_root)
    pdf_bytes = HTML(string=full_html, url_fetcher=fetcher).write_pdf()
    batch_sha = hashlib.sha256(pdf_bytes).hexdigest()

    for entry in pending_verifications:
        if db is not None and effective_scope == "tenant":
            await _insert_verification_record(
                db,
                token=entry["token"],
                doc_type=entry["doc_type"],
                entity_id=entry["entity_id"],
                campus_id=entry["campus_id"],
                section_id=entry["section_id"],
                title_en=entry["title_en"],
                title_ar=entry["title_ar"],
                issued_to=entry["issued_to"],
                sha256_hash=batch_sha,
                metadata={**entry["metadata"], "batch_name": batch_name, "verify_url": entry["verify_url"]},
                created_by=created_by,
                commit=False,
            )
        manifest.append(
            {
                "doc_type": entry["doc_type"],
                "title_en": entry["title_en"],
                "title_ar": entry["title_ar"],
                "issued_to": entry["issued_to"],
                "verification_token": entry["token"],
                "verify_url": entry["verify_url"],
                "sha256": batch_sha,
            }
        )

    if db is not None and effective_scope == "tenant":
        await db.commit()

    return BatchRenderedResult(
        content_bytes=pdf_bytes,
        sha256_hash=batch_sha,
        output_format="PDF",
        mime_type="application/pdf",
        filename=f"{safe_batch}.pdf",
        document_count=len(manifest),
        manifest=manifest,
    )


# ------------------------------------------------------------------
# Phase U3: Museum-Grade Stackable Verifiable Credential PDF Templates
#   1. Course Certificate (`COURSE_CERT` / `CEFR_LANGUAGE_CERT`)
#   2. Program / Mini-MBA / Executive Master Certificate (`PROGRAM_CERT` / `MASTER_TRACK_CERT`)
#   3. Signed Letter of Confirmation (`CONFIRMATION_LETTER`)
# ------------------------------------------------------------------
def _build_course_certificate_html(
    *,
    branding: dict[str, Any],
    locale: str,
    verification_code: str,
    credential_kind: str,
    holder_name_primary: str,
    holder_name_secondary: str | None,
    title_ar: str,
    title_en: str,
    score_percent: float | None,
    total_hours: float | None,
    cefr_level: str | None,
    issued_date_label: str,
    verify_url: str,
    qr_data_uri: str,
    signature_prefix: str,
) -> str:
    is_ar = (locale or "ar").lower().startswith("ar")
    esc = html.escape
    direction = "rtl" if is_ar else "ltr"
    primary = branding["primary_color"]
    secondary = branding["secondary_color"]
    accent = branding["accent_color"]

    inst_primary = esc(str(branding["brand_name_ar"] if is_ar else branding["brand_name_en"]))
    inst_secondary = esc(str(branding["brand_name_en"] if is_ar else branding["brand_name_ar"]))
    cert_title = esc(title_ar if is_ar else title_en)
    cert_title_alt = esc(title_en if is_ar else title_ar)
    holder_main = esc(holder_name_primary)
    holder_alt = esc(holder_name_secondary) if holder_name_secondary and holder_name_secondary.strip() != holder_name_primary.strip() else ""

    heading_label = (
        "شهادة إتقان لغوي معتمدة (CEFR)" if (is_ar and credential_kind == "CEFR_LANGUAGE_CERT")
        else "CEFR Language Proficiency Certificate" if credential_kind == "CEFR_LANGUAGE_CERT"
        else "شهادة إتمام وإتقان مقرر مهني" if is_ar
        else "Certificate of Course Mastery"
    )
    certifies_line = (
        "تشهد المؤسسة بأن المتعلم / المتدرب" if is_ar else "This is to officially certify that"
    )
    completed_line = (
        "قد أتمّ بنجاح جميع متطلبات واجتاز اختبار الإتقان النهائي للمقرر"
        if is_ar
        else "has successfully completed all self-paced chapters and passed the Mastery Final Assessment for"
    )

    logo_uri = branding.get("logo_file_uri")
    logo_html = (
        f'<img src="{logo_uri}" alt="Crest" class="crest-logo" />'
        if logo_uri
        else f'<div class="crest-monogram">{esc((branding["brand_name_en"] or "EC")[:2].upper())}</div>'
    )
    sig_uri = branding.get("principal_sig_file_uri")
    sig_img_html = f'<img src="{sig_uri}" alt="Signature" class="sig-img" />' if sig_uri else '<div class="sig-script">Authorized Digital Signature</div>'
    stamp_uri = branding.get("stamp_file_uri")
    stamp_html = (
        f'<img src="{stamp_uri}" alt="Seal" class="seal-img" />'
        if stamp_uri
        else f"""
        <div class="seal-emblem">
          <div class="seal-ring">
            <div class="seal-top">OFFICIAL SEAL</div>
            <div class="seal-mid">VERIFIED</div>
            <div class="seal-bot">{esc(branding["slug"].upper()[:8])}</div>
          </div>
        </div>
        """
    )

    pills: list[str] = []
    if total_hours is not None and total_hours > 0:
        hrs_lbl = f"{total_hours:g} {'ساعة تدريبية / معتمدة' if is_ar else 'Estimated Hours'}"
        pills.append(f'<span class="metric-pill">⏱ {esc(hrs_lbl)}</span>')
    if score_percent is not None:
        sc_lbl = f"{'نتيجة الإتقان' if is_ar else 'Mastery Score'}: {score_percent:.1f}%"
        pills.append(f'<span class="metric-pill metric-pill-score">★ {esc(sc_lbl)}</span>')
    if cefr_level:
        pills.append(f'<span class="metric-pill metric-pill-cefr">CEFR {esc(cefr_level)}</span>')
    date_lbl = f"{'تاريخ الإصدار' if is_ar else 'Issued'}: {issued_date_label}"
    pills.append(f'<span class="metric-pill">📅 {esc(date_lbl)}</span>')

    principal_title = esc(str(branding["principal_title_ar"] if is_ar else branding["principal_title_en"]))

    return f"""<!DOCTYPE html>
<html lang="{'ar' if is_ar else 'en'}" dir="{direction}">
<head>
  <meta charset="utf-8" />
  <title>{cert_title} — {holder_main} ({esc(verification_code)})</title>
  <meta name="author" content="{holder_main}" />
  <meta name="subject" content="Verifiable Credential {esc(verification_code)}" />
  <style>
    @page {{
      size: A4 landscape;
      margin: 8mm;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      width: 100%;
      height: 100%;
      font-family: "DejaVu Sans", "Noto Naskh Arabic", Arial, sans-serif;
      color: #0f172a;
      background: #ffffff;
    }}
    .cert-shell {{
      position: relative;
      width: 100%;
      height: 193mm;
      border: 4px solid {primary};
      padding: 5mm;
      background: linear-gradient(135deg, #ffffff 0%, #f8fafc 55%, #f1f5f9 100%);
    }}
    .cert-inner {{
      position: relative;
      width: 100%;
      height: 100%;
      border: 1.5px solid {secondary};
      padding: 8mm 12mm 7mm 12mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .corner {{
      position: absolute;
      width: 14mm;
      height: 14mm;
      border-color: {accent};
      border-style: solid;
    }}
    .corner.tl {{ top: 3mm; left: 3mm; border-width: 3px 0 0 3px; }}
    .corner.tr {{ top: 3mm; right: 3mm; border-width: 3px 3px 0 0; }}
    .corner.bl {{ bottom: 3mm; left: 3mm; border-width: 0 0 3px 3px; }}
    .corner.br {{ bottom: 3mm; right: 3mm; border-width: 0 3px 3px 0; }}
    .header-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 1.5px solid #e2e8f0;
      padding-bottom: 4mm;
    }}
    .inst-block {{
      display: flex;
      align-items: center;
      gap: 4mm;
    }}
    .crest-logo {{
      height: 16mm;
      max-width: 42mm;
      object-fit: contain;
    }}
    .crest-monogram {{
      width: 15mm;
      height: 15mm;
      border-radius: 50%;
      background: {primary};
      color: #ffffff;
      font-weight: 800;
      font-size: 16pt;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 2px solid {accent};
    }}
    .inst-name {{
      font-size: 14pt;
      font-weight: 800;
      color: {primary};
      line-height: 1.25;
    }}
    .inst-sub {{
      font-size: 9pt;
      color: #475569;
      margin-top: 1mm;
    }}
    .kind-badge {{
      background: {primary};
      color: #ffffff;
      padding: 2.2mm 5mm;
      border-radius: 999px;
      font-size: 9pt;
      font-weight: 700;
      letter-spacing: 0.4px;
    }}
    .center-stage {{
      text-align: center;
      padding: 3mm 8mm;
    }}
    .certifies {{
      font-size: 10.5pt;
      color: #475569;
      letter-spacing: 0.3px;
    }}
    .holder-name {{
      font-family: "DejaVu Serif", "DejaVu Sans", serif;
      font-size: 26pt;
      font-weight: 800;
      color: #0f172a;
      margin: 3mm 0 1mm 0;
      border-bottom: 2px solid {accent};
      display: inline-block;
      padding: 0 10mm 1.5mm 10mm;
    }}
    .holder-alt {{
      font-size: 10.5pt;
      color: #64748b;
      margin-bottom: 2mm;
    }}
    .completed-text {{
      font-size: 10pt;
      color: #334155;
      margin-top: 3mm;
    }}
    .course-title {{
      font-size: 17pt;
      font-weight: 800;
      color: {primary};
      margin: 2.5mm 0 1mm 0;
      line-height: 1.3;
    }}
    .course-title-alt {{
      font-size: 10pt;
      color: #64748b;
      margin-bottom: 3.5mm;
    }}
    .pills-row {{
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 2.5mm;
      margin-top: 2mm;
    }}
    .metric-pill {{
      display: inline-block;
      padding: 1.5mm 3.5mm;
      border-radius: 6px;
      background: #f1f5f9;
      border: 1px solid #cbd5e1;
      font-size: 8.8pt;
      font-weight: 700;
      color: #1e293b;
    }}
    .metric-pill-score {{
      background: #ecfdf5;
      border-color: #6ee7b7;
      color: #065f46;
    }}
    .metric-pill-cefr {{
      background: #eef2ff;
      border-color: #a5b4fc;
      color: #312e81;
    }}
    .footer-bar {{
      direction: ltr;
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      border-top: 1px solid #e2e8f0;
      padding-top: 4mm;
      gap: 6mm;
    }}
    .sig-box {{
      width: 34%;
      text-align: center;
    }}
    .sig-img {{
      max-height: 12mm;
      max-width: 44mm;
      object-fit: contain;
      margin-bottom: 1mm;
    }}
    .sig-script {{
      font-family: "DejaVu Serif", serif;
      font-style: italic;
      font-size: 11pt;
      color: {primary};
      margin-bottom: 1.5mm;
    }}
    .sig-line {{
      border-top: 1.2px solid #334155;
      padding-top: 1.5mm;
      font-size: 8.8pt;
      font-weight: 700;
      color: #0f172a;
    }}
    .seal-box {{
      width: 24%;
      display: flex;
      justify-content: center;
      align-items: center;
    }}
    .seal-img {{
      max-height: 22mm;
      max-width: 22mm;
      object-fit: contain;
    }}
    .seal-emblem {{
      width: 22mm;
      height: 22mm;
      border-radius: 50%;
      border: 2px solid {accent};
      padding: 1.2mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .seal-ring {{
      width: 100%;
      height: 100%;
      border-radius: 50%;
      border: 1px dashed {primary};
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      color: {primary};
    }}
    .seal-top {{ font-size: 5pt; font-weight: 700; letter-spacing: 0.4px; }}
    .seal-mid {{ font-size: 7pt; font-weight: 800; color: {accent}; margin: 0.5mm 0; }}
    .seal-bot {{ font-size: 5.5pt; font-weight: 700; }}
    .verify-bottom-right {{
      width: 40%;
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 3mm;
      background: #f8fafc;
      border: 1.2px solid #cbd5e1;
      border-radius: 8px;
      padding: 2.5mm 3mm;
    }}
    .verify-text {{
      text-align: right;
    }}
    .verify-lbl {{
      font-size: 6.8pt;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: #64748b;
      font-weight: 700;
    }}
    .verify-code {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 11.5pt;
      font-weight: 800;
      color: {primary};
      letter-spacing: 0.6px;
      margin-top: 0.5mm;
    }}
    .verify-url {{
      font-size: 6.5pt;
      color: #475569;
      margin-top: 0.6mm;
      word-break: break-all;
    }}
    .verify-sig {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 6pt;
      color: #94a3b8;
      margin-top: 0.5mm;
    }}
    .qr-img {{
      width: 19mm;
      height: 19mm;
      border: 1px solid #e2e8f0;
      border-radius: 4px;
      background: #ffffff;
      padding: 0.5mm;
      flex-shrink: 0;
    }}
  </style>
</head>
<body>
  <div class="cert-shell">
    <div class="cert-inner">
      <div class="corner tl"></div>
      <div class="corner tr"></div>
      <div class="corner bl"></div>
      <div class="corner br"></div>

      <div class="header-row">
        <div class="inst-block">
          {logo_html}
          <div>
            <div class="inst-name">{inst_primary}</div>
            <div class="inst-sub">{inst_secondary}</div>
          </div>
        </div>
        <div class="kind-badge">{esc(heading_label)}</div>
      </div>

      <div class="center-stage">
        <div class="certifies">{esc(certifies_line)}</div>
        <div class="holder-name">{holder_main}</div>
        {f'<div class="holder-alt">{holder_alt}</div>' if holder_alt else ''}
        <div class="completed-text">{esc(completed_line)}</div>
        <div class="course-title">{cert_title}</div>
        <div class="course-title-alt">{cert_title_alt}</div>
        <div class="pills-row">{''.join(pills)}</div>
      </div>

      <div class="footer-bar">
        <div class="sig-box">
          {sig_img_html}
          <div class="sig-line">{principal_title}</div>
        </div>
        <div class="seal-box">
          {stamp_html}
        </div>
        <div class="verify-bottom-right">
          <div class="verify-text">
            <div class="verify-lbl">Certificate Verification ID</div>
            <div class="verify-code">{esc(verification_code)}</div>
            <div class="verify-url">{esc(verify_url)}</div>
            <div class="verify-sig">HMAC-SHA256: {esc(signature_prefix)}</div>
          </div>
          <img src="{qr_data_uri}" alt="QR Verify" class="qr-img" />
        </div>
      </div>
    </div>
  </div>
</body>
</html>"""


def _build_program_certificate_html(
    *,
    branding: dict[str, Any],
    locale: str,
    verification_code: str,
    credential_kind: str,
    program_type: str,
    holder_name_primary: str,
    holder_name_secondary: str | None,
    title_ar: str,
    title_en: str,
    score_percent: float | None,
    total_hours: float | None,
    course_count: int,
    issued_date_label: str,
    verify_url: str,
    qr_data_uri: str,
    signature_prefix: str,
) -> str:
    is_ar = (locale or "ar").lower().startswith("ar")
    esc = html.escape
    direction = "rtl" if is_ar else "ltr"

    designation_map = {
        "MINI_MBA": ("الماجستير المهني المصغر (Mini-MBA)", "EXECUTIVE MINI-MBA"),
        "EXECUTIVE_MASTER": ("الماجستير التنفيذي المتخصص", "EXECUTIVE MASTER TRACK"),
        "PROFESSIONAL_DIPLOMA": ("الدبلوم المهني المتخصص", "PROFESSIONAL DIPLOMA"),
        "PROGRAM_CERTIFICATE": ("شهادة برنامج تخصصي تراكمي", "STACKABLE PROGRAM CERTIFICATE"),
    }
    desig_ar, desig_en = designation_map.get(
        (program_type or "PROGRAM_CERTIFICATE").upper(),
        ("شهادة برنامج تخصصي تراكمي", "STACKABLE PROGRAM CERTIFICATE"),
    )
    designation_label = desig_ar if is_ar else desig_en

    inst_primary = esc(str(branding["brand_name_ar"] if is_ar else branding["brand_name_en"]))
    inst_secondary = esc(str(branding["brand_name_en"] if is_ar else branding["brand_name_ar"]))
    prog_title = esc(title_ar if is_ar else title_en)
    prog_title_alt = esc(title_en if is_ar else title_ar)
    holder_main = esc(holder_name_primary)
    holder_alt = esc(holder_name_secondary) if holder_name_secondary and holder_name_secondary.strip() != holder_name_primary.strip() else ""

    logo_uri = branding.get("logo_file_uri")
    logo_html = (
        f'<img src="{logo_uri}" alt="Crest" class="crest-logo" />'
        if logo_uri
        else f'<div class="crest-monogram">{esc((branding["brand_name_en"] or "EC")[:2].upper())}</div>'
    )
    sig_uri = branding.get("principal_sig_file_uri")
    sig_img_html = f'<img src="{sig_uri}" alt="Signature" class="sig-img" />' if sig_uri else '<div class="sig-script">Executive Academic Board</div>'
    stamp_uri = branding.get("stamp_file_uri")
    stamp_html = (
        f'<img src="{stamp_uri}" alt="Seal" class="seal-img" />'
        if stamp_uri
        else f"""
        <div class="gold-seal">
          <div class="gold-seal-inner">
            <div class="gs-top">HONORS SEAL</div>
            <div class="gs-mid">★ ★ ★</div>
            <div class="gs-bot">{esc(branding["slug"].upper()[:8])}</div>
          </div>
        </div>
        """
    )

    principal_title = esc(str(branding["principal_title_ar"] if is_ar else branding["principal_title_en"]))
    attest_top = "تمنح المؤسسة بكل فخر وتقدير إلى" if is_ar else "Hereby proudly confers upon"
    attest_mid = (
        "لاستيفائه جميع المقررات التراكمية المطلوبة واجتياز اختبارات الإتقان بنجاح في برنامج"
        if is_ar
        else "for fulfilling all required stackable courses and demonstrating academic mastery in the program"
    )

    pills: list[str] = []
    if course_count > 0:
        pills.append(
            f'<span class="gold-pill">📚 {esc(f"{course_count} مقررات مكتملة" if is_ar else f"{course_count} Completed Courses")}</span>'
        )
    if total_hours is not None and total_hours > 0:
        pills.append(
            f'<span class="gold-pill">⏱ {esc(f"{total_hours:g} ساعة تراكمية" if is_ar else f"{total_hours:g} Total Stacked Hours")}</span>'
        )
    if score_percent is not None:
        pills.append(
            f'<span class="gold-pill gold-pill-strong">★ {esc(f"المعدل التراكمي: {score_percent:.1f}%" if is_ar else f"Cumulative Average: {score_percent:.1f}%")}</span>'
        )
    pills.append(
        f'<span class="gold-pill">📅 {esc(issued_date_label)}</span>'
    )

    return f"""<!DOCTYPE html>
<html lang="{'ar' if is_ar else 'en'}" dir="{direction}">
<head>
  <meta charset="utf-8" />
  <title>{prog_title} — {holder_main} ({esc(verification_code)})</title>
  <meta name="author" content="{holder_main}" />
  <meta name="subject" content="Stackable Program Credential {esc(verification_code)}" />
  <style>
    @page {{
      size: A4 landscape;
      margin: 8mm;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      width: 100%;
      height: 100%;
      font-family: "DejaVu Sans", "Noto Naskh Arabic", Arial, sans-serif;
      color: #1e293b;
      background: #fffbeb;
    }}
    .gold-frame {{
      width: 100%;
      height: 193mm;
      border: 5px solid #92400e;
      padding: 4mm;
      background: linear-gradient(145deg, #fffdf7 0%, #fef3c7 18%, #fffdf7 55%, #fef9c3 100%);
    }}
    .gold-inner {{
      position: relative;
      width: 100%;
      height: 100%;
      border: 2px solid #d97706;
      outline: 1px solid #f59e0b;
      outline-offset: -4mm;
      padding: 8mm 13mm 7mm 13mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .top-bar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 1.5px solid #fcd34d;
      padding-bottom: 4mm;
    }}
    .inst-group {{
      display: flex;
      align-items: center;
      gap: 4mm;
    }}
    .crest-logo {{
      height: 16mm;
      max-width: 44mm;
      object-fit: contain;
    }}
    .crest-monogram {{
      width: 15mm;
      height: 15mm;
      border-radius: 50%;
      background: #78350f;
      color: #fef3c7;
      font-weight: 800;
      font-size: 15pt;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 2.5px solid #d97706;
    }}
    .inst-name {{
      font-size: 14pt;
      font-weight: 800;
      color: #78350f;
    }}
    .inst-sub {{
      font-size: 8.8pt;
      color: #92400e;
      margin-top: 0.8mm;
    }}
    .ribbon {{
      background: linear-gradient(90deg, #92400e, #d97706, #92400e);
      color: #ffffff;
      padding: 2.2mm 6mm;
      border-radius: 999px;
      font-size: 9.2pt;
      font-weight: 800;
      letter-spacing: 0.6px;
      border: 1px solid #fde68a;
    }}
    .center-hero {{
      text-align: center;
      padding: 2mm 6mm;
    }}
    .attest-top {{
      font-size: 10.5pt;
      color: #78350f;
      font-weight: 600;
    }}
    .holder-name {{
      font-family: "DejaVu Serif", "DejaVu Sans", serif;
      font-size: 27pt;
      font-weight: 800;
      color: #0f172a;
      margin: 2.5mm 0 1mm 0;
      border-bottom: 2.5px solid #d97706;
      display: inline-block;
      padding: 0 12mm 1.5mm 12mm;
    }}
    .holder-alt {{
      font-size: 10.5pt;
      color: #64748b;
      margin-bottom: 1.5mm;
    }}
    .attest-mid {{
      font-size: 9.8pt;
      color: #475569;
      margin-top: 2.5mm;
    }}
    .prog-title {{
      font-family: "DejaVu Serif", "DejaVu Sans", serif;
      font-size: 18pt;
      font-weight: 800;
      color: #78350f;
      margin: 2mm 0 1mm 0;
      line-height: 1.3;
    }}
    .prog-alt {{
      font-size: 10pt;
      color: #92400e;
      margin-bottom: 3mm;
    }}
    .pills {{
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 2.5mm;
    }}
    .gold-pill {{
      padding: 1.5mm 3.5mm;
      border-radius: 999px;
      background: #ffffff;
      border: 1px solid #f59e0b;
      font-size: 8.6pt;
      font-weight: 700;
      color: #78350f;
    }}
    .gold-pill-strong {{
      background: #fef3c7;
      border-color: #b45309;
      color: #78350f;
    }}
    .footer-bar {{
      direction: ltr;
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      border-top: 1.2px solid #fcd34d;
      padding-top: 4mm;
      gap: 6mm;
    }}
    .sig-box {{
      width: 34%;
      text-align: center;
    }}
    .sig-img {{
      max-height: 12mm;
      max-width: 44mm;
      object-fit: contain;
    }}
    .sig-script {{
      font-family: "DejaVu Serif", serif;
      font-style: italic;
      font-size: 11pt;
      color: #78350f;
      margin-bottom: 1.5mm;
    }}
    .sig-line {{
      border-top: 1.2px solid #78350f;
      padding-top: 1.5mm;
      font-size: 8.8pt;
      font-weight: 700;
      color: #451a03;
    }}
    .seal-box {{
      width: 22%;
      display: flex;
      justify-content: center;
      align-items: center;
    }}
    .seal-img {{
      max-height: 23mm;
      max-width: 23mm;
      object-fit: contain;
    }}
    .gold-seal {{
      width: 23mm;
      height: 23mm;
      border-radius: 50%;
      background: linear-gradient(135deg, #f59e0b, #b45309);
      padding: 1.6mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .gold-seal-inner {{
      width: 100%;
      height: 100%;
      border-radius: 50%;
      background: #fffbeb;
      border: 1.2px dashed #92400e;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      color: #78350f;
    }}
    .gs-top {{ font-size: 5pt; font-weight: 800; }}
    .gs-mid {{ font-size: 7.5pt; color: #d97706; margin: 0.5mm 0; }}
    .gs-bot {{ font-size: 5.5pt; font-weight: 800; }}
    .verify-bottom-right {{
      width: 42%;
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 3mm;
      background: #ffffff;
      border: 1.5px solid #d97706;
      border-radius: 8px;
      padding: 2.5mm 3mm;
    }}
    .verify-text {{ text-align: right; }}
    .verify-lbl {{
      font-size: 6.8pt;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: #92400e;
      font-weight: 800;
    }}
    .verify-code {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 11.5pt;
      font-weight: 800;
      color: #78350f;
      letter-spacing: 0.6px;
      margin-top: 0.5mm;
    }}
    .verify-url {{
      font-size: 6.5pt;
      color: #475569;
      margin-top: 0.5mm;
      word-break: break-all;
    }}
    .verify-sig {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 6pt;
      color: #94a3b8;
      margin-top: 0.5mm;
    }}
    .qr-img {{
      width: 19mm;
      height: 19mm;
      border: 1px solid #fcd34d;
      border-radius: 4px;
      background: #ffffff;
      padding: 0.5mm;
      flex-shrink: 0;
    }}
  </style>
</head>
<body>
  <div class="gold-frame">
    <div class="gold-inner">
      <div class="top-bar">
        <div class="inst-group">
          {logo_html}
          <div>
            <div class="inst-name">{inst_primary}</div>
            <div class="inst-sub">{inst_secondary}</div>
          </div>
        </div>
        <div class="ribbon">{esc(designation_label)}</div>
      </div>

      <div class="center-hero">
        <div class="attest-top">{esc(attest_top)}</div>
        <div class="holder-name">{holder_main}</div>
        {f'<div class="holder-alt">{holder_alt}</div>' if holder_alt else ''}
        <div class="attest-mid">{esc(attest_mid)}</div>
        <div class="prog-title">{prog_title}</div>
        <div class="prog-alt">{prog_title_alt}</div>
        <div class="pills">{''.join(pills)}</div>
      </div>

      <div class="footer-bar">
        <div class="sig-box">
          {sig_img_html}
          <div class="sig-line">{principal_title}</div>
        </div>
        <div class="seal-box">
          {stamp_html}
        </div>
        <div class="verify-bottom-right">
          <div class="verify-text">
            <div class="verify-lbl">Certificate Verification ID</div>
            <div class="verify-code">{esc(verification_code)}</div>
            <div class="verify-url">{esc(verify_url)}</div>
            <div class="verify-sig">HMAC-SHA256: {esc(signature_prefix)}</div>
          </div>
          <img src="{qr_data_uri}" alt="QR Verify" class="qr-img" />
        </div>
      </div>
    </div>
  </div>
</body>
</html>"""


def _build_confirmation_letter_html(
    *,
    branding: dict[str, Any],
    locale: str,
    verification_code: str,
    paired_verification_code: str | None,
    holder_name_primary: str,
    holder_name_secondary: str | None,
    holder_email: str | None,
    title_ar: str,
    title_en: str,
    score_percent: float | None,
    total_hours: float | None,
    course_breakdown: list[dict[str, Any]],
    issued_date_label: str,
    verify_url: str,
    qr_data_uri: str,
    signature_prefix: str,
) -> str:
    is_ar = (locale or "ar").lower().startswith("ar")
    esc = html.escape
    direction = "rtl" if is_ar else "ltr"
    primary = branding["primary_color"]
    accent = branding["accent_color"]

    inst_primary = esc(str(branding["brand_name_ar"] if is_ar else branding["brand_name_en"]))
    inst_secondary = esc(str(branding["brand_name_en"] if is_ar else branding["brand_name_ar"]))
    campus_addr = esc(str((branding.get("campus_address_ar") if is_ar else branding.get("campus_address_en")) or ""))
    campus_phone = esc(str(branding.get("campus_phone") or ""))
    license_no = esc(str(branding.get("license_ministry_no") or ""))
    holder_main = esc(holder_name_primary)
    holder_alt = esc(holder_name_secondary) if holder_name_secondary and holder_name_secondary.strip() != holder_name_primary.strip() else ""
    prog_title = esc(title_ar if is_ar else title_en)
    prog_title_alt = esc(title_en if is_ar else title_ar)

    logo_uri = branding.get("logo_file_uri")
    logo_html = (
        f'<img src="{logo_uri}" alt="Crest" class="lh-logo" />'
        if logo_uri
        else f'<div class="lh-monogram">{esc((branding["brand_name_en"] or "EC")[:2].upper())}</div>'
    )
    sig_uri = branding.get("principal_sig_file_uri")
    sig_img_html = f'<img src="{sig_uri}" alt="Signature" class="sig-img" />' if sig_uri else '<div class="sig-script">Registrar &amp; Academic Dean</div>'
    stamp_uri = branding.get("stamp_file_uri")
    stamp_html = (
        f'<img src="{stamp_uri}" alt="Seal" class="seal-img" />'
        if stamp_uri
        else f'<div class="official-stamp">OFFICIAL<br/>REGISTRAR<br/>{esc(branding["slug"].upper()[:8])}</div>'
    )

    rows_html: list[str] = []
    computed_hours = 0.0
    score_values: list[float] = []
    for idx, item in enumerate(course_breakdown or [], start=1):
        c_title_ar = esc(str(item.get("title_ar") or item.get("title_en") or ""))
        c_title_en = esc(str(item.get("title_en") or item.get("title_ar") or ""))
        c_code = esc(str(item.get("code") or ""))
        c_hours = float(item.get("hours") or 0.0)
        computed_hours += c_hours
        c_score = float(item.get("score_percent") or 0.0)
        score_values.append(c_score)
        c_date_raw = str(item.get("completed_at") or issued_date_label)[:10]
        rows_html.append(
            f"""
            <tr>
              <td class="num-cell">{idx}</td>
              <td>
                <div class="c-title">{c_title_ar if is_ar else c_title_en}</div>
                <div class="c-sub">{f'{c_code} · ' if c_code else ''}{c_title_en if is_ar else c_title_ar}</div>
              </td>
              <td class="num-cell">{c_hours:g}h</td>
              <td class="num-cell">{esc(c_date_raw)}</td>
              <td class="score-cell">{c_score:.1f}%</td>
            </tr>
            """
        )

    final_hours = total_hours if (total_hours is not None and total_hours > 0) else computed_hours
    final_avg = (
        score_percent
        if score_percent is not None
        else (round(sum(score_values) / len(score_values), 2) if score_values else 0.0)
    )

    doc_heading = "خطاب تأكيد رسمي وكشف درجات البرنامج" if is_ar else "OFFICIAL LETTER OF CONFIRMATION & SCORE TRANSCRIPT"
    salutation = "إلى من يهمه الأمر،" if is_ar else "To Whom It May Concern,"
    attestation_p1 = (
        f"تؤكد <strong>{inst_primary}</strong> بموجب هذا الخطاب الرسمي أن السيد/ة <strong>{holder_main}</strong> "
        f"{f'({holder_alt}) ' if holder_alt else ''}"
        f"قد أتمّ بنجاح جميع متطلبات البرنامج التراكمي <strong>«{prog_title}»</strong> "
        f"({prog_title_alt})، واجتاز اختبارات الإتقان لجميع المقررات المدرجة أدناه."
        if is_ar
        else f"This letter formally confirms that <strong>{holder_main}</strong> "
        f"{f'({holder_alt}) ' if holder_alt else ''}"
        f"has successfully completed all academic requirements and mastery assessments for the stackable program "
        f"<strong>{prog_title}</strong> ({prog_title_alt}) awarded by <strong>{inst_primary}</strong>."
    )
    attestation_p2 = (
        "فيما يلي البيان التفصيلي للمقررات المنجزة وعدد الساعات التدريبية المعتمدة والنسب المئوية المحققة:"
        if is_ar
        else "Below is the verified academic breakdown of every completed constituent course, estimated study hours, completion date, and achieved mastery score:"
    )

    principal_title = esc(str(branding["principal_title_ar"] if is_ar else branding["principal_title_en"]))

    return f"""<!DOCTYPE html>
<html lang="{'ar' if is_ar else 'en'}" dir="{direction}">
<head>
  <meta charset="utf-8" />
  <title>{esc(doc_heading)} — {holder_main} ({esc(verification_code)})</title>
  <meta name="author" content="{holder_main}" />
  <meta name="subject" content="Signed Confirmation Letter {esc(verification_code)}" />
  <style>
    @page {{
      size: A4 portrait;
      margin: 13mm 14mm;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 0;
      font-family: "DejaVu Sans", "Noto Naskh Arabic", Arial, sans-serif;
      color: #0f172a;
      font-size: 9.8pt;
      line-height: 1.55;
    }}
    .letterhead {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 3px solid {primary};
      padding-bottom: 4mm;
      margin-bottom: 5mm;
    }}
    .lh-left {{
      display: flex;
      align-items: center;
      gap: 3.5mm;
    }}
    .lh-logo {{
      height: 15mm;
      max-width: 38mm;
      object-fit: contain;
    }}
    .lh-monogram {{
      width: 14mm;
      height: 14mm;
      border-radius: 10px;
      background: {primary};
      color: #ffffff;
      font-size: 14pt;
      font-weight: 800;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .lh-name {{ font-size: 13.5pt; font-weight: 800; color: {primary}; }}
    .lh-sub {{ font-size: 8.5pt; color: #475569; }}
    .lh-meta {{
      text-align: {'left' if is_ar else 'right'};
      font-size: 8pt;
      color: #475569;
    }}
    .doc-banner {{
      background: #f8fafc;
      border: 1px solid #cbd5e1;
      border-{'right' if is_ar else 'left'}: 4px solid {accent};
      border-radius: 6px;
      padding: 3.5mm 4.5mm;
      margin-bottom: 5mm;
    }}
    .doc-banner-title {{
      font-size: 12.5pt;
      font-weight: 800;
      color: {primary};
    }}
    .meta-grid {{
      display: flex;
      flex-wrap: wrap;
      gap: 4mm;
      margin-top: 2mm;
      font-size: 8.5pt;
      color: #334155;
    }}
    .salutation {{
      font-weight: 700;
      margin-bottom: 2mm;
    }}
    .body-p {{
      margin: 0 0 3.5mm 0;
    }}
    table.scores {{
      width: 100%;
      border-collapse: collapse;
      margin: 4mm 0 5mm 0;
      font-size: 8.8pt;
    }}
    table.scores th {{
      background: {primary};
      color: #ffffff;
      padding: 2.5mm 2.8mm;
      text-align: {'right' if is_ar else 'left'};
      font-weight: 700;
    }}
    table.scores td {{
      padding: 2.5mm 2.8mm;
      border-bottom: 1px solid #e2e8f0;
      vertical-align: middle;
    }}
    table.scores tr:nth-child(even) td {{
      background: #f8fafc;
    }}
    .num-cell {{
      text-align: center !important;
      font-family: "DejaVu Sans Mono", monospace;
      white-space: nowrap;
    }}
    .score-cell {{
      text-align: center !important;
      font-family: "DejaVu Sans Mono", monospace;
      font-weight: 800;
      color: #065f46;
      white-space: nowrap;
    }}
    .c-title {{ font-weight: 700; color: #0f172a; }}
    .c-sub {{ font-size: 7.6pt; color: #64748b; }}
    .summary-strip {{
      display: flex;
      justify-content: space-between;
      gap: 3mm;
      background: #ecfdf5;
      border: 1px solid #6ee7b7;
      border-radius: 6px;
      padding: 3mm 4mm;
      margin-bottom: 7mm;
      font-size: 9pt;
      font-weight: 700;
      color: #065f46;
    }}
    .footer-sign-verify {{
      direction: ltr;
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      gap: 5mm;
      margin-top: 8mm;
      padding-top: 4mm;
      border-top: 1.2px solid #cbd5e1;
    }}
    .sig-col {{
      width: 34%;
      text-align: center;
    }}
    .sig-img {{
      max-height: 12mm;
      max-width: 42mm;
      object-fit: contain;
    }}
    .sig-script {{
      font-family: "DejaVu Serif", serif;
      font-style: italic;
      font-size: 10.5pt;
      color: {primary};
      margin-bottom: 1.5mm;
    }}
    .sig-line {{
      border-top: 1px solid #334155;
      padding-top: 1.5mm;
      font-size: 8.5pt;
      font-weight: 700;
    }}
    .stamp-col {{
      width: 20%;
      display: flex;
      justify-content: center;
    }}
    .seal-img {{
      max-height: 20mm;
      max-width: 20mm;
      object-fit: contain;
    }}
    .official-stamp {{
      width: 20mm;
      height: 20mm;
      border-radius: 50%;
      border: 2px solid {primary};
      color: {primary};
      font-size: 5.5pt;
      font-weight: 800;
      display: flex;
      align-items: center;
      justify-content: center;
      text-align: center;
      line-height: 1.3;
    }}
    .verify-bottom-right {{
      width: 44%;
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 2.8mm;
      background: #f8fafc;
      border: 1.2px solid #cbd5e1;
      border-radius: 7px;
      padding: 2.2mm 2.8mm;
    }}
    .verify-text {{ text-align: right; }}
    .verify-lbl {{
      font-size: 6.5pt;
      text-transform: uppercase;
      color: #64748b;
      font-weight: 700;
    }}
    .verify-code {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 10.5pt;
      font-weight: 800;
      color: {primary};
      margin-top: 0.4mm;
    }}
    .verify-url {{
      font-size: 6.2pt;
      color: #475569;
      margin-top: 0.4mm;
      word-break: break-all;
    }}
    .verify-sig {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 5.8pt;
      color: #94a3b8;
    }}
    .qr-img {{
      width: 18mm;
      height: 18mm;
      border: 1px solid #e2e8f0;
      border-radius: 4px;
      background: #ffffff;
      flex-shrink: 0;
    }}
  </style>
</head>
<body>
  <div class="letterhead">
    <div class="lh-left">
      {logo_html}
      <div>
        <div class="lh-name">{inst_primary}</div>
        <div class="lh-sub">{inst_secondary}</div>
      </div>
    </div>
    <div class="lh-meta">
      {f'<div>{campus_addr}</div>' if campus_addr else ''}
      {f'<div>{campus_phone}</div>' if campus_phone else ''}
      {f'<div>License: {license_no}</div>' if license_no else ''}
      <div>{'تاريخ الإصدار' if is_ar else 'Date'}: {esc(issued_date_label)}</div>
    </div>
  </div>

  <div class="doc-banner">
    <div class="doc-banner-title">{esc(doc_heading)}</div>
    <div class="meta-grid">
      <span><strong>{'الاسم الكامل' if is_ar else 'Holder'}:</strong> {holder_main}</span>
      {f'<span><strong>Email:</strong> {esc(holder_email)}</span>' if holder_email else ''}
      {f'<span><strong>{"شهادة البرنامج المرتبطة" if is_ar else "Linked Program Cert"}:</strong> <span style="font-family:monospace">{esc(paired_verification_code)}</span></span>' if paired_verification_code else ''}
    </div>
  </div>

  <div class="salutation">{esc(salutation)}</div>
  <p class="body-p">{attestation_p1}</p>
  <p class="body-p">{esc(attestation_p2)}</p>

  <table class="scores">
    <thead>
      <tr>
        <th style="width:7%; text-align:center;">#</th>
        <th style="width:51%;">{'المقرر الدراسي / البرنامج الفرعي' if is_ar else 'Completed Course'}</th>
        <th style="width:12%; text-align:center;">{'الساعات' if is_ar else 'Hours'}</th>
        <th style="width:16%; text-align:center;">{'تاريخ الإتمام' if is_ar else 'Completed'}</th>
        <th style="width:14%; text-align:center;">{'الدرجة %' if is_ar else 'Score %'}</th>
      </tr>
    </thead>
    <tbody>
      {''.join(rows_html) if rows_html else f'<tr><td colspan="5" style="text-align:center;color:#64748b;">{"لا توجد مقررات مسجلة" if is_ar else "No constituent courses recorded"}</td></tr>'}
    </tbody>
  </table>

  <div class="summary-strip">
    <span>{'إجمالي المقررات المكتملة' if is_ar else 'Total Courses Completed'}: {len(course_breakdown or [])}</span>
    <span>{'إجمالي الساعات التراكمية' if is_ar else 'Total Stacked Hours'}: {final_hours:g}h</span>
    <span>{'المعدل التراكمي المحقق' if is_ar else 'Cumulative Average Score'}: {final_avg:.1f}%</span>
  </div>

  <div class="footer-sign-verify">
    <div class="sig-col">
      {sig_img_html}
      <div class="sig-line">{principal_title}</div>
    </div>
    <div class="stamp-col">
      {stamp_html}
    </div>
    <div class="verify-bottom-right">
      <div class="verify-text">
        <div class="verify-lbl">Confirmation Verification ID</div>
        <div class="verify-code">{esc(verification_code)}</div>
        <div class="verify-url">{esc(verify_url)}</div>
        <div class="verify-sig">HMAC-SHA256: {esc(signature_prefix)}</div>
      </div>
      <img src="{qr_data_uri}" alt="QR Verify" class="qr-img" />
    </div>
  </div>
</body>
</html>"""


def _build_cefr_certificate_html(
    *,
    branding: dict[str, Any],
    locale: str,
    verification_code: str,
    holder_name_primary: str,
    holder_name_secondary: str | None,
    title_ar: str,
    title_en: str,
    score_percent: float | None,
    cefr_level: str,
    skill_breakdown: list[dict[str, Any]],
    issued_date_label: str,
    verify_url: str,
    qr_data_uri: str,
    signature_prefix: str,
) -> str:
    """Museum-grade A4 Landscape CEFR Language Proficiency Certificate with A1-C2 scale & 4-skill breakdown."""
    esc = html.escape
    is_ar = locale.lower().startswith("ar")
    direction = "rtl" if is_ar else "ltr"
    primary = branding.get("primary_color") or "#1E3A8A"
    accent = branding.get("accent_color") or "#0D9488"

    brand_en = str(branding.get("brand_name_en") or "EduCloud")
    brand_ar = str(branding.get("brand_name_ar") or brand_en)
    inst_primary = esc(brand_ar if is_ar else brand_en)
    inst_secondary = esc(brand_en if is_ar else brand_ar)
    holder_main = esc(holder_name_primary)
    holder_alt = esc(holder_name_secondary) if (holder_name_secondary and holder_name_secondary.strip() != holder_name_primary.strip()) else ""
    cert_title_main = esc(title_ar if is_ar else title_en)
    cert_title_alt = esc(title_en if is_ar else title_ar)

    cefr_clean = (cefr_level or "B1").strip().upper()
    cefr_scale = ["A1", "A2", "B1", "B2", "C1", "C2"]
    cefr_descs = {
        "A1": ("Beginner", "مبتدئ"),
        "A2": ("Elementary", "ابتدائي متقدم"),
        "B1": ("Intermediate", "متوسط"),
        "B2": ("Upper Intermediate", "فوق المتوسط"),
        "C1": ("Advanced", "متقدم"),
        "C2": ("Mastery", "إتقان متقدم جداً"),
    }
    scale_cells: list[str] = []
    for lvl in cefr_scale:
        active = lvl == cefr_clean
        lbl_en, lbl_ar = cefr_descs[lvl]
        scale_cells.append(
            f'<div class="cefr-cell {"cefr-cell-active" if active else ""}">'
            f'<div class="cefr-lvl">{lvl}</div>'
            f'<div class="cefr-lbl">{esc(lbl_ar if is_ar else lbl_en)}</div>'
            f'</div>'
        )

    skill_labels = {
        "LISTENING": ("Listening", "الاستماع"),
        "READING": ("Reading", "القراءة"),
        "GRAMMAR": ("Grammar", "القواعد"),
        "VOCABULARY": ("Vocabulary", "المفردات"),
    }
    skill_scores_map: dict[str, float] = {}
    for item in skill_breakdown or []:
        if isinstance(item, dict) and item.get("skill"):
            sk = str(item["skill"]).upper()
            if item.get("score_percent") is not None:
                skill_scores_map[sk] = float(item["score_percent"])

    skill_cards_html: list[str] = []
    for sk in ("LISTENING", "READING", "GRAMMAR", "VOCABULARY"):
        sc = skill_scores_map.get(sk)
        lbl_en, lbl_ar = skill_labels[sk]
        pct_val = max(0.0, min(100.0, sc)) if sc is not None else 0.0
        sc_text = f"{sc:.1f}%" if sc is not None else "—"
        skill_cards_html.append(
            f'<div class="skill-card">'
            f'<div class="skill-head"><span>{esc(lbl_ar if is_ar else lbl_en)}</span><span class="skill-val">{sc_text}</span></div>'
            f'<div class="skill-bar-bg"><div class="skill-bar-fill" style="width:{pct_val:.1f}%;"></div></div>'
            f'</div>'
        )

    logo_uri = branding.get("logo_file_uri")
    logo_html = (
        f'<img src="{esc(str(logo_uri))}" alt="Logo" class="inst-logo" />'
        if logo_uri
        else f'<div class="inst-monogram">{esc(brand_en[:1].upper())}</div>'
    )
    sig_uri = branding.get("principal_sig_file_uri")
    sig_img_html = (
        f'<img src="{esc(str(sig_uri))}" alt="Signature" class="sig-img" />'
        if sig_uri
        else f'<div class="sig-script">{esc(str(branding.get("principal_title_en") or "Academic Dean & Registrar"))}</div>'
    )
    stamp_uri = branding.get("stamp_file_uri")
    seal_html = (
        f'<img src="{esc(str(stamp_uri))}" alt="Official Seal" class="seal-img" />'
        if stamp_uri
        else (
            '<div class="cefr-seal">'
            '<div class="cefr-seal-lvl">' + esc(cefr_clean) + '</div>'
            '<div class="cefr-seal-sub">CEFR VERIFIED</div>'
            '</div>'
        )
    )
    principal_title = esc(
        str(
            (branding.get("principal_title_ar") or "عميد الشؤون الأكاديمية والمسجل العام")
            if is_ar
            else (branding.get("principal_title_en") or "Academic Dean & Registrar")
        )
    )
    overall_str = f"{score_percent:.1f}/100" if score_percent is not None else "—"

    return f"""<!DOCTYPE html>
<html lang="{'ar' if is_ar else 'en'}" dir="{direction}">
<head>
  <meta charset="utf-8" />
  <style>
    @page {{
      size: A4 landscape;
      margin: 8mm;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 0;
      font-family: "DejaVu Sans", "Noto Naskh Arabic", "Amiri", sans-serif;
      color: #0f172a;
      background: #ffffff;
    }}
    .frame {{
      width: 281mm;
      height: 194mm;
      border: 3px solid {primary};
      padding: 4mm;
      background: linear-gradient(135deg, #f8fafc 0%, #ffffff 48%, #f0fdfa 100%);
      position: relative;
    }}
    .inner {{
      width: 100%;
      height: 100%;
      border: 1.4px solid {accent};
      padding: 6mm 9mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .top-bar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 1.5px solid #cbd5e1;
      padding-bottom: 3.5mm;
    }}
    .brand-row {{
      display: flex;
      align-items: center;
      gap: 3.5mm;
    }}
    .inst-logo {{ height: 14mm; max-width: 40mm; object-fit: contain; }}
    .inst-monogram {{
      width: 13mm; height: 13mm; border-radius: 10px;
      background: {primary}; color: #ffffff;
      font-size: 14pt; font-weight: 800;
      display: flex; align-items: center; justify-content: center;
    }}
    .inst-name {{ font-size: 13pt; font-weight: 800; color: {primary}; }}
    .inst-sub {{ font-size: 8.2pt; color: #475569; margin-top: 0.5mm; }}
    .badge-pill {{
      background: {primary};
      color: #ffffff;
      padding: 2mm 5mm;
      border-radius: 999px;
      font-size: 8.8pt;
      font-weight: 800;
      letter-spacing: 0.4px;
    }}
    .hero {{
      text-align: center;
      margin-top: 2mm;
    }}
    .hero-eyebrow {{
      font-size: 9pt;
      color: #0f766e;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.6px;
    }}
    .holder-name {{
      font-family: "DejaVu Serif", "DejaVu Sans", serif;
      font-size: 24pt;
      font-weight: 800;
      color: #0f172a;
      margin: 1.5mm 0 0.8mm 0;
      border-bottom: 2px solid {accent};
      display: inline-block;
      padding: 0 10mm 1mm 10mm;
    }}
    .holder-alt {{ font-size: 9.5pt; color: #64748b; }}
    .test-title {{
      font-size: 13.5pt;
      font-weight: 800;
      color: {primary};
      margin: 2mm 0 0.5mm 0;
    }}
    .test-alt {{ font-size: 8.6pt; color: #64748b; }}
    .cefr-scale {{
      direction: ltr;
      display: table;
      width: 100%;
      table-layout: fixed;
      border-spacing: 2mm 0;
      margin: 3mm 0 2mm 0;
    }}
    .cefr-cell {{
      display: table-cell;
      border: 1.2px solid #cbd5e1;
      border-radius: 7px;
      padding: 2mm 1.5mm;
      text-align: center;
      background: #f8fafc;
      color: #64748b;
      vertical-align: middle;
    }}
    .cefr-cell-active {{
      background: {primary};
      border-color: {primary};
      color: #ffffff;
    }}
    .cefr-lvl {{ font-size: 13pt; font-weight: 900; }}
    .cefr-lbl {{ font-size: 6.6pt; font-weight: 600; margin-top: 0.4mm; }}
    .skills-grid {{
      display: table;
      width: 100%;
      table-layout: fixed;
      border-spacing: 2.5mm 0;
      margin: 2mm 0 2.5mm 0;
    }}
    .skill-card {{
      display: table-cell;
      background: #ffffff;
      border: 1px solid #cbd5e1;
      border-radius: 7px;
      padding: 2.4mm 3mm;
      vertical-align: top;
    }}
    .skill-head {{
      display: flex;
      justify-content: space-between;
      font-size: 8.4pt;
      font-weight: 700;
      color: #1e293b;
      margin-bottom: 1.5mm;
    }}
    .skill-val {{
      font-family: "DejaVu Sans Mono", monospace;
      color: {primary};
      font-weight: 800;
    }}
    .skill-bar-bg {{
      width: 100%;
      height: 2.4mm;
      background: #e2e8f0;
      border-radius: 999px;
    }}
    .skill-bar-fill {{
      height: 2.4mm;
      background: {primary};
      border-radius: 999px;
    }}
    .meta-strip {{
      display: flex;
      justify-content: center;
      gap: 5mm;
      font-size: 8.5pt;
      font-weight: 700;
      color: #334155;
      margin-bottom: 1mm;
    }}
    .footer-bar {{
      direction: ltr;
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      border-top: 1.2px solid #cbd5e1;
      padding-top: 3mm;
      gap: 5mm;
    }}
    .sig-box {{ width: 32%; text-align: center; }}
    .sig-img {{ max-height: 11mm; max-width: 40mm; object-fit: contain; }}
    .sig-script {{
      font-family: "DejaVu Serif", serif;
      font-style: italic;
      font-size: 10pt;
      color: {primary};
      margin-bottom: 1mm;
    }}
    .sig-line {{
      border-top: 1px solid #334155;
      padding-top: 1mm;
      font-size: 8pt;
      font-weight: 700;
    }}
    .seal-box {{ width: 20%; display: flex; justify-content: center; }}
    .seal-img {{ max-height: 21mm; max-width: 21mm; object-fit: contain; }}
    .cefr-seal {{
      width: 21mm; height: 21mm; border-radius: 50%;
      border: 2.2px solid {primary};
      background: #f0fdfa;
      display: flex; flex-direction: column; align-items: center; justify-content: center;
      color: {primary};
    }}
    .cefr-seal-lvl {{ font-size: 12pt; font-weight: 900; }}
    .cefr-seal-sub {{ font-size: 5pt; font-weight: 800; letter-spacing: 0.4px; }}
    .verify-bottom-right {{
      width: 45%;
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 2.8mm;
      background: #ffffff;
      border: 1.5px dashed {primary};
      border-radius: 8px;
      padding: 2.2mm 2.8mm;
    }}
    .verify-text {{ text-align: right; }}
    .verify-lbl {{
      font-size: 6.4pt; text-transform: uppercase; color: #64748b; font-weight: 800;
    }}
    .verify-code {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 11pt; font-weight: 800; color: {primary}; margin-top: 0.4mm;
    }}
    .verify-url {{ font-size: 6.2pt; color: #475569; margin-top: 0.4mm; word-break: break-all; }}
    .verify-sig {{ font-family: "DejaVu Sans Mono", monospace; font-size: 5.6pt; color: #94a3b8; }}
    .qr-img {{
      width: 18mm; height: 18mm; border: 1px solid #e2e8f0; border-radius: 4px; background: #ffffff; flex-shrink: 0;
    }}
  </style>
</head>
<body>
  <div class="frame">
    <div class="inner">
      <div class="top-bar">
        <div class="brand-row">
          {logo_html}
          <div>
            <div class="inst-name">{inst_primary}</div>
            <div class="inst-sub">{inst_secondary}</div>
          </div>
        </div>
        <div class="badge-pill">CEFR {esc(cefr_clean)} • {'شهادة كفاءة لغوية معتمدة' if is_ar else 'OFFICIAL LANGUAGE PROFICIENCY'}</div>
      </div>

      <div class="hero">
        <div class="hero-eyebrow">{'تشهد المؤسسة بأن المتقدم أدناه قد أتم اختبار تحديد الكفاءة اللغوية بنجاح' if is_ar else 'This certifies that the candidate below achieved verified proficiency'}</div>
        <div class="holder-name">{holder_main}</div>
        {f'<div class="holder-alt">{holder_alt}</div>' if holder_alt else ''}
        <div class="test-title">{cert_title_main}</div>
        <div class="test-alt">{cert_title_alt}</div>
      </div>

      <div class="cefr-scale">
        {''.join(scale_cells)}
      </div>

      <div class="skills-grid">
        {''.join(skill_cards_html)}
      </div>

      <div class="meta-strip">
        <span>{'الدرجة الإجمالية' if is_ar else 'Overall Score'}: {esc(overall_str)}</span>
        <span>•</span>
        <span>{'المستوى المحقق (CEFR)' if is_ar else 'Achieved CEFR Band'}: {esc(cefr_clean)}</span>
        <span>•</span>
        <span>{'تاريخ الإصدار' if is_ar else 'Issued Date'}: {esc(issued_date_label)}</span>
      </div>

      <div class="footer-bar">
        <div class="sig-box">
          {sig_img_html}
          <div class="sig-line">{principal_title}</div>
        </div>
        <div class="seal-box">
          {seal_html}
        </div>
        <div class="verify-bottom-right">
          <div class="verify-text">
            <div class="verify-lbl">CEFR Verification ID</div>
            <div class="verify-code">{esc(verification_code)}</div>
            <div class="verify-url">{esc(verify_url)}</div>
            <div class="verify-sig">HMAC-SHA256: {esc(signature_prefix)}</div>
          </div>
          <img src="{qr_data_uri}" alt="QR Verify" class="qr-img" />
        </div>
      </div>
    </div>
  </div>
</body>
</html>"""


async def render_corporate_team_invoice_pdf(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    license_row: dict[str, Any],
    locale: str = "ar",
    media_root: Path | None = None,
) -> RenderedBrandedPDF:
    """Renders a branded Commercial Tax / VAT Invoice PDF for Corporate 'For Teams' seat licenses."""
    from weasyprint import HTML

    esc = html.escape
    is_ar = locale.lower().startswith("ar")
    direction = "rtl" if is_ar else "ltr"

    branding = await load_tenant_pdf_branding(db, tenant, media_root=media_root)
    primary = branding.get("primary_color") or "#1E3A8A"
    accent = branding.get("accent_color") or "#D97706"
    brand_en = str(branding.get("brand_name_en") or "EduCloud")
    brand_ar = str(branding.get("brand_name_ar") or brand_en)

    inv_no = str(license_row.get("invoice_number") or "INV-TEAM")
    lic_code = str(license_row.get("license_code") or "TEAM")
    org_name = str(license_row.get("organization_name") or "")
    tax_vat = str(license_row.get("tax_vat_number") or "—")
    billing_email = str(license_row.get("billing_email") or "")
    billing_address = str(license_row.get("billing_address") or "—")
    seats = int(license_row.get("purchased_seats") or 0)
    unit_price = float(license_row.get("price_per_seat") or 0.0)
    subtotal = float(license_row.get("subtotal_amount") or 0.0)
    vat_amount = float(license_row.get("vat_amount") or 0.0)
    total_amount = float(license_row.get("total_amount") or 0.0)
    currency = str(license_row.get("currency_code") or "USD").upper()
    created_at = license_row.get("created_at")
    issue_date = created_at.strftime("%Y-%m-%d") if hasattr(created_at, "strftime") else str(created_at or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10]
    je_id = str(license_row.get("journal_entry_id") or "")

    qr_payload = f"INVOICE:{inv_no}|LICENSE:{lic_code}|ORG:{org_name}|VAT:{tax_vat}|TOTAL:{total_amount:.2f} {currency}|DATE:{issue_date}"
    qr_uri = generate_qr_data_uri(qr_payload, box_size=4, border=1)

    inst_primary = esc(brand_ar if is_ar else brand_en)
    inst_secondary = esc(brand_en if is_ar else brand_ar)
    logo_uri = branding.get("logo_file_uri")
    logo_html = (
        f'<img src="{esc(str(logo_uri))}" alt="Logo" class="lh-logo" />'
        if logo_uri
        else f'<div class="lh-monogram">{esc(brand_en[:1].upper())}</div>'
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="{'ar' if is_ar else 'en'}" dir="{direction}">
<head>
  <meta charset="utf-8" />
  <style>
    @page {{ size: A4 portrait; margin: 14mm; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 0;
      font-family: "DejaVu Sans", "Noto Naskh Arabic", sans-serif;
      color: #0f172a; font-size: 9.5pt; line-height: 1.5;
    }}
    .header {{
      display: flex; justify-content: space-between; align-items: center;
      border-bottom: 2.5px solid {primary}; padding-bottom: 4mm; margin-bottom: 6mm;
    }}
    .lh-brand {{ display: flex; align-items: center; gap: 3.5mm; }}
    .lh-logo {{ height: 15mm; max-width: 40mm; object-fit: contain; }}
    .lh-monogram {{
      width: 14mm; height: 14mm; border-radius: 10px;
      background: {primary}; color: #ffffff; font-size: 14pt; font-weight: 800;
      display: flex; align-items: center; justify-content: center;
    }}
    .inst-name {{ font-size: 13.5pt; font-weight: 800; color: {primary}; }}
    .inst-sub {{ font-size: 8.5pt; color: #475569; }}
    .inv-badge {{
      text-align: {'left' if is_ar else 'right'};
    }}
    .inv-title {{ font-size: 14pt; font-weight: 900; color: {primary}; }}
    .inv-no {{ font-family: "DejaVu Sans Mono", monospace; font-size: 10pt; font-weight: 700; color: {accent}; }}
    .cards {{ display: flex; gap: 4mm; margin-bottom: 6mm; }}
    .card {{
      flex: 1; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 7px; padding: 3.5mm 4mm;
    }}
    .card-title {{
      font-size: 8pt; text-transform: uppercase; font-weight: 800; color: {primary};
      border-bottom: 1px solid #e2e8f0; padding-bottom: 1.5mm; margin-bottom: 2mm;
    }}
    .kv {{ font-size: 8.8pt; margin-bottom: 1mm; }}
    table.items {{
      width: 100%; border-collapse: collapse; margin: 4mm 0 6mm 0; font-size: 9pt;
    }}
    table.items th {{
      background: {primary}; color: #ffffff; padding: 2.8mm 3mm;
      text-align: {'right' if is_ar else 'left'}; font-weight: 700;
    }}
    table.items td {{
      padding: 3mm; border-bottom: 1px solid #e2e8f0; vertical-align: middle;
    }}
    .num {{ text-align: center !important; font-family: "DejaVu Sans Mono", monospace; white-space: nowrap; }}
    .totals-wrap {{ display: flex; justify-content: flex-end; margin-bottom: 8mm; }}
    .totals {{
      width: 46%; background: #f8fafc; border: 1.2px solid #cbd5e1; border-radius: 7px; padding: 3mm 4mm;
    }}
    .tot-row {{ display: flex; justify-content: space-between; padding: 1.2mm 0; font-size: 9pt; }}
    .tot-grand {{
      border-top: 2px solid {primary}; margin-top: 1.5mm; padding-top: 2mm;
      font-size: 11pt; font-weight: 900; color: {primary};
    }}
    .footer {{
      direction: ltr;
      display: flex; align-items: center; justify-content: space-between;
      border-top: 1.2px solid #cbd5e1; padding-top: 4mm; margin-top: 8mm;
    }}
    .qr-box {{
      display: flex; align-items: center; gap: 3mm;
      background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 7px; padding: 2.5mm 3mm;
    }}
    .qr-img {{ width: 20mm; height: 20mm; }}
    .note {{ font-size: 8pt; color: #475569; max-width: 58%; }}
  </style>
</head>
<body>
  <div class="header">
    <div class="lh-brand">
      {logo_html}
      <div>
        <div class="inst-name">{inst_primary}</div>
        <div class="inst-sub">{inst_secondary}</div>
      </div>
    </div>
    <div class="inv-badge">
      <div class="inv-title">{'فاتورة ضريبية تجارية — تدريب الفرق' if is_ar else 'COMMERCIAL TAX / VAT INVOICE'}</div>
      <div class="inv-no">{esc(inv_no)}</div>
      <div style="font-size:8pt;color:#475569;">{'تاريخ الإصدار' if is_ar else 'Issue Date'}: {esc(issue_date)}</div>
    </div>
  </div>

  <div class="cards">
    <div class="card">
      <div class="card-title">{'بيانات الجهة المشترية' if is_ar else 'Bill To (Organization)'}</div>
      <div class="kv"><strong>{esc(org_name)}</strong></div>
      <div class="kv">{'الرقم الضريبي (Tax/VAT ID)' if is_ar else 'Tax / VAT ID'}: <span style="font-family:monospace">{esc(tax_vat)}</span></div>
      <div class="kv">{'البريد الإلكتروني' if is_ar else 'Billing Email'}: {esc(billing_email)}</div>
      <div class="kv">{'العنوان' if is_ar else 'Address'}: {esc(billing_address)}</div>
    </div>
    <div class="card">
      <div class="card-title">{'تفاصيل ترخيص المقاعد' if is_ar else 'License & Ledger Reference'}</div>
      <div class="kv">{'رمز الترخيص' if is_ar else 'License Code'}: <strong style="font-family:monospace">{esc(lic_code)}</strong></div>
      <div class="kv">{'نوع الوصول' if is_ar else 'Access Tier'}: {'وصول دائم مدى الحياة (Lifetime)' if (is_ar and license_row.get('lifetime_access')) else ('Lifetime Access' if license_row.get('lifetime_access') else 'Annual')}</div>
      <div class="kv">{'الحالة' if is_ar else 'Status'}: {esc(str(license_row.get('status') or 'ACTIVE'))}</div>
      {f'<div class="kv">GL Entry ID: <span style="font-family:monospace;font-size:7.5pt">{esc(je_id)}</span></div>' if je_id else ''}
    </div>
  </div>

  <table class="items">
    <thead>
      <tr>
        <th style="width:46%">{'الوصف' if is_ar else 'Description'}</th>
        <th style="width:14%;text-align:center">{'عدد المقاعد' if is_ar else 'Seats'}</th>
        <th style="width:20%;text-align:center">{'سعر المقعد' if is_ar else 'Unit Price'}</th>
        <th style="width:20%;text-align:center">{'الإجمالي الفرعي' if is_ar else 'Line Total'}</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td>
          <strong>{'ترخيص مقاعد التدريب المؤسسي (For Teams) — وصول كامل للمقررات واختبارات CEFR' if is_ar else 'Corporate "For Teams" Seat License — Self-Paced Courses & CEFR Placement Access'}</strong>
          <div style="font-size:7.8pt;color:#64748b;">{'حساب مدير الفريق مجاني ولا يستهلك مقعداً، مع إمكانية إعادة تعيين المقاعد.' if is_ar else 'Manager seat included at zero cost; transferable seat reassignment enabled.'}</div>
        </td>
        <td class="num">{seats}</td>
        <td class="num">{unit_price:,.2f} {esc(currency)}</td>
        <td class="num">{subtotal:,.2f} {esc(currency)}</td>
      </tr>
    </tbody>
  </table>

  <div class="totals-wrap">
    <div class="totals">
      <div class="tot-row"><span>{'المجموع الفرعي' if is_ar else 'Subtotal'}</span><span class="num">{subtotal:,.2f} {esc(currency)}</span></div>
      <div class="tot-row"><span>{'ضريبة القيمة المضافة (VAT)' if is_ar else 'Tax / VAT'}</span><span class="num">{vat_amount:,.2f} {esc(currency)}</span></div>
      <div class="tot-row tot-grand"><span>{'الإجمالي المستحق / المدفوع' if is_ar else 'Total Amount'}</span><span class="num">{total_amount:,.2f} {esc(currency)}</span></div>
    </div>
  </div>

  <div class="footer">
    <div class="note">
      <strong>{'ملاحظة محاسبية' if is_ar else 'Accounting Note'}:</strong>
      {'تم ترحيل هذه الفاتورة آلياً في دفتر الأستاذ العام وفق نظام القيد المزدوج (حساب 4130 — إيرادات تدريب المؤسسات ومقاعد الفرق).' if is_ar else 'This commercial invoice is automatically posted to the tenant General Ledger (Account 4130 — Corporate Training & Team Seat Revenue).'}
    </div>
    <div class="qr-box">
      <div style="text-align:right;font-size:7pt;color:#475569;">
        <div style="font-weight:800;color:{primary};">INVOICE QR REF</div>
        <div style="font-family:monospace;font-weight:700;">{esc(inv_no)}</div>
        <div style="font-family:monospace;">{esc(lic_code)}</div>
      </div>
      <img src="{qr_uri}" alt="Invoice QR" class="qr-img" />
    </div>
  </div>
</body>
</html>"""

    fetcher = _build_confined_url_fetcher(tenant.slug, media_root=media_root)
    pdf_bytes = HTML(string=html_doc, url_fetcher=fetcher).write_pdf()
    sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()
    safe_inv = _SAFE_FILENAME_RE.sub("_", inv_no).strip("_") or "team_invoice"

    return RenderedBrandedPDF(
        pdf_bytes=pdf_bytes,
        sha256_hash=sha256_hash,
        verification_token=inv_no,
        verify_url=qr_payload,
        filename=f"{safe_inv}_{'ar' if is_ar else 'en'}.pdf",
        branding_scope="tenant",
        doc_type="CORPORATE_TEAM_INVOICE",
        title_en=f"Corporate Team Invoice {inv_no}",
        title_ar=f"فاتورة مقاعد الفرق {inv_no}",
        page_size="A4",
        metadata={"invoice_number": inv_no, "license_code": lic_code},
    )


async def render_verifiable_credential_pdf(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    credential: dict[str, Any],
    holder_name_primary: str,
    holder_name_secondary: str | None = None,
    locale: str = "ar",
    verify_url: str,
    program_type: str = "PROGRAM_CERTIFICATE",
    paired_verification_code: str | None = None,
    media_root: Path | None = None,
) -> RenderedBrandedPDF:
    """Renders museum-grade WeasyPrint vector PDF for Course Cert, Program/Master Cert, or Signed Confirmation Letter."""
    from weasyprint import HTML

    branding = await load_tenant_pdf_branding(db, tenant, media_root=media_root)
    qr_uri = generate_qr_data_uri(verify_url, box_size=4, border=1)

    kind = str(credential.get("credential_kind") or "COURSE_CERT").upper()
    verification_code = str(credential["verification_code"])
    title_ar = str(credential.get("title_ar") or credential.get("title_en") or "Certificate")
    title_en = str(credential.get("title_en") or credential.get("title_ar") or "Certificate")
    score_val = float(credential["score_percent"]) if credential.get("score_percent") is not None else None
    hours_val = float(credential["total_hours"]) if credential.get("total_hours") is not None else None
    cefr_level = credential.get("cefr_level")
    breakdown = credential.get("course_breakdown_json") or []
    if isinstance(breakdown, str):
        try:
            breakdown = json.loads(breakdown)
        except ValueError:
            breakdown = []
    issued_at = credential.get("issued_at")
    if hasattr(issued_at, "strftime"):
        issued_date_label = issued_at.strftime("%Y-%m-%d")
    else:
        issued_date_label = str(issued_at or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10]
    sig_prefix = str(credential.get("signature_sha256") or "")[:16].upper()

    if kind == "CONFIRMATION_LETTER":
        html_doc = _build_confirmation_letter_html(
            branding=branding,
            locale=locale,
            verification_code=verification_code,
            paired_verification_code=paired_verification_code,
            holder_name_primary=holder_name_primary,
            holder_name_secondary=holder_name_secondary,
            holder_email=credential.get("holder_email"),
            title_ar=title_ar,
            title_en=title_en,
            score_percent=score_val,
            total_hours=hours_val,
            course_breakdown=breakdown if isinstance(breakdown, list) else [],
            issued_date_label=issued_date_label,
            verify_url=verify_url,
            qr_data_uri=qr_uri,
            signature_prefix=sig_prefix,
        )
        page_size = "A4"
    elif kind in {"PROGRAM_CERT", "MASTER_TRACK_CERT"}:
        html_doc = _build_program_certificate_html(
            branding=branding,
            locale=locale,
            verification_code=verification_code,
            credential_kind=kind,
            program_type=program_type,
            holder_name_primary=holder_name_primary,
            holder_name_secondary=holder_name_secondary,
            title_ar=title_ar,
            title_en=title_en,
            score_percent=score_val,
            total_hours=hours_val,
            course_count=len(breakdown) if isinstance(breakdown, list) else 0,
            issued_date_label=issued_date_label,
            verify_url=verify_url,
            qr_data_uri=qr_uri,
            signature_prefix=sig_prefix,
        )
        page_size = "A4-landscape"
    elif kind == "CEFR_LANGUAGE_CERT":
        html_doc = _build_cefr_certificate_html(
            branding=branding,
            locale=locale,
            verification_code=verification_code,
            holder_name_primary=holder_name_primary,
            holder_name_secondary=holder_name_secondary,
            title_ar=title_ar,
            title_en=title_en,
            score_percent=score_val,
            cefr_level=str(cefr_level or "B1").upper(),
            skill_breakdown=breakdown if isinstance(breakdown, list) else [],
            issued_date_label=issued_date_label,
            verify_url=verify_url,
            qr_data_uri=qr_uri,
            signature_prefix=sig_prefix,
        )
        page_size = "A4-landscape"
    else:
        html_doc = _build_course_certificate_html(
            branding=branding,
            locale=locale,
            verification_code=verification_code,
            credential_kind=kind,
            holder_name_primary=holder_name_primary,
            holder_name_secondary=holder_name_secondary,
            title_ar=title_ar,
            title_en=title_en,
            score_percent=score_val,
            total_hours=hours_val,
            cefr_level=cefr_level,
            issued_date_label=issued_date_label,
            verify_url=verify_url,
            qr_data_uri=qr_uri,
            signature_prefix=sig_prefix,
        )
        page_size = "A4-landscape"

    fetcher = _build_confined_url_fetcher(tenant.slug, media_root=media_root)
    pdf_bytes = HTML(string=html_doc, url_fetcher=fetcher).write_pdf()
    sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()
    safe_code = _SAFE_FILENAME_RE.sub("_", verification_code).strip("_") or "credential"

    return RenderedBrandedPDF(
        pdf_bytes=pdf_bytes,
        sha256_hash=sha256_hash,
        verification_token=verification_code,
        verify_url=verify_url,
        filename=f"{safe_code}_{kind.lower()}_{'ar' if locale.startswith('ar') else 'en'}.pdf",
        branding_scope="tenant",
        doc_type=kind,
        title_en=title_en,
        title_ar=title_ar,
        page_size=page_size,
        metadata={
            "verification_code": verification_code,
            "holder_full_name": holder_name_primary,
            "credential_kind": kind,
        },
    )
