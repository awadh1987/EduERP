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
    "brand_name_en": "School Education Cloud",
    "brand_name_ar": "سحابة التعليم المدرسي",
    "logo_light_url": "/media/platform/branding/logo-light.svg",
    "primary_color": "#1E3A8A",
    "secondary_color": "#0F766E",
    "accent_color": "#D97706",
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


def resolve_confined_media_file_uri(
    url: str | None,
    *,
    scope_slug: str,
    media_root: Path | None = None,
) -> str | None:
    """Maps a `/media/{scope_slug}/...` URL to a strictly confined `file://` URI for WeasyPrint."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if cleaned.startswith("data:image/"):
        return cleaned

    scope = scope_slug.strip().lower()
    base_prefix = f"{MEDIA_BASE_URL.rstrip('/')}/{scope}/"
    if not cleaned.startswith(base_prefix):
        return None

    rel_part = cleaned[len(base_prefix) :]
    if not rel_part or ".." in rel_part or "\\" in rel_part or rel_part.startswith("/"):
        return None

    root = (media_root or MEDIA_ROOT).resolve()
    scope_dir = (root / scope).resolve()
    if not scope_dir.is_relative_to(root):
        return None

    candidate = (scope_dir / rel_part).resolve()
    if not candidate.is_relative_to(scope_dir) or not candidate.is_file():
        return None

    return candidate.as_uri()


def _build_confined_url_fetcher(scope_slug: str, media_root: Path | None = None):
    """Creates a WeasyPrint URL fetcher confined strictly to `MEDIA_ROOT/{scope_slug}` and `data:`."""
    from weasyprint import default_url_fetcher

    root = (media_root or MEDIA_ROOT).resolve()
    allowed_dir = (root / scope_slug.strip().lower()).resolve()

    def _fetcher(url: str) -> dict[str, Any]:
        parsed = urlparse(url)
        if parsed.scheme == "data":
            return default_url_fetcher(url)
        if parsed.scheme == "file":
            candidate = Path(parsed.path).resolve()
            if not candidate.is_relative_to(allowed_dir):
                raise ValueError(
                    f"Blocked WeasyPrint local file access outside confined scope '{scope_slug}'."
                )
            return default_url_fetcher(url)
        raise ValueError(f"Blocked external/disallowed URL scheme in PDF rendering: {parsed.scheme!r}")

    return _fetcher


# ------------------------------------------------------------------
# Branding Context Loaders (Strict Tenant vs Platform Isolation)
# ------------------------------------------------------------------
async def load_tenant_pdf_branding(
    db: AsyncSession,
    tenant: TenantContext,
    *,
    campus_id: str | None = None,
    academic_year_id: str | None = None,
    section_id: str | None = None,
    media_root: Path | None = None,
) -> dict[str, Any]:
    """Loads active tenant branding, document print settings, campus, academic year & section metadata."""
    brand_row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, logo_light_url,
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

    logo_url = (brand_row["logo_light_url"] if brand_row else None) or t_cfg.get("logo_light_url")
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

    return {
        "branding_scope": "tenant",
        "institution_type": inst_labels["institution_type"],
        "pdf_labels": inst_labels,
        "slug": tenant.slug,
        "custom_domain": tenant.custom_domain,
        "brand_name_en": brand_name_en,
        "brand_name_ar": brand_name_ar,
        "logo_light_url": logo_url,
        "logo_file_uri": resolve_confined_media_file_uri(logo_url, scope_slug=tenant.slug, media_root=media_root),
        "official_stamp_url": stamp_url,
        "stamp_file_uri": resolve_confined_media_file_uri(stamp_url, scope_slug=tenant.slug, media_root=media_root),
        "principal_signature_url": principal_sig_url,
        "principal_sig_file_uri": resolve_confined_media_file_uri(
            principal_sig_url, scope_slug=tenant.slug, media_root=media_root
        ),
        "principal_title_en": raw_p_en or inst_labels["principal_title_en"],
        "principal_title_ar": raw_p_ar or inst_labels["principal_title_ar"],
        "accountant_signature_url": accountant_sig_url,
        "accountant_sig_file_uri": resolve_confined_media_file_uri(
            accountant_sig_url, scope_slug=tenant.slug, media_root=media_root
        ),
        "accountant_title_en": (doc_brand_row["accountant_title_en"] if doc_brand_row else None) or "Chief Accountant",
        "accountant_title_ar": (doc_brand_row["accountant_title_ar"] if doc_brand_row else None) or "المحاسب المالي",
        "primary_color": _sanitize_hex(
            (brand_row["primary_color"] if brand_row else None) or t_cfg.get("primary_color"), "#1E3A8A"
        ),
        "secondary_color": _sanitize_hex(
            (brand_row["secondary_color"] if brand_row else None) or t_cfg.get("secondary_color"), "#0D9488"
        ),
        "accent_color": _sanitize_hex(
            (brand_row["accent_color"] if brand_row else None) or t_cfg.get("accent_color"), "#D97706"
        ),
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

    data["logo_file_uri"] = resolve_confined_media_file_uri(
        data.get("logo_light_url"), scope_slug="platform", media_root=media_root
    )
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
    logo_html = (
        f'<img class="brand-logo" src="{esc(logo_uri)}" alt="{school_primary_name}" />'
        if logo_uri
        else f'<div class="brand-monogram">{esc(str(branding["brand_name_en"])[:2].upper())}</div>'
    )

    pdf_labels = branding.get("pdf_labels") or _pdf_institution_labels(branding.get("institution_type"))
    meta_pills: list[str] = []
    if campus_name:
        meta_pills.append(
            f"<span><strong>{pdf_labels['campus_label_ar'] if is_ar else pdf_labels['campus_label_en']}:</strong> {campus_name}</span>"
        )
    if ay_label:
        meta_pills.append(
            f"<span><strong>{pdf_labels['year_label_ar'] if is_ar else pdf_labels['year_label_en']}:</strong> {ay_label}</span>"
        )
    if sec_label:
        meta_pills.append(
            f"<span><strong>{pdf_labels['section_label_ar'] if is_ar else pdf_labels['section_label_en']}:</strong> {sec_label}</span>"
        )
    if license_no:
        meta_pills.append(f"<span><strong>{'رقم الترخيص' if is_ar else 'License No'}:</strong> {license_no}</span>")
    if issued_to:
        meta_pills.append(f"<span><strong>{'صادرة إلى' if is_ar else 'Issued To'}:</strong> {esc(issued_to)}</span>")
    if document_no:
        meta_pills.append(
            f'<span dir="ltr"><strong>{"Ref" if not is_ar else "المرجع"}:</strong> {esc(document_no)}</span>'
        )

    campus_contact_bits = [b for b in [campus_addr, campus_phone] if b]
    campus_contact_html = (
        f'<div class="school-contact">{" · ".join(campus_contact_bits)}</div>' if campus_contact_bits else ""
    )

    kv_html = ""
    if key_values:
        cells = []
        for idx in range(0, len(key_values), 2):
            k1, v1 = key_values[idx]
            if idx + 1 < len(key_values):
                k2, v2 = key_values[idx + 1]
                cells.append(
                    f"<tr><td class='kv-k'>{esc(str(k1))}</td><td class='kv-v'>{esc(str(v1))}</td>"
                    f"<td class='kv-k'>{esc(str(k2))}</td><td class='kv-v'>{esc(str(v2))}</td></tr>"
                )
            else:
                cells.append(
                    f"<tr><td class='kv-k'>{esc(str(k1))}</td><td class='kv-v' colspan='3'>{esc(str(v1))}</td></tr>"
                )
        kv_html = f'<table class="kv-table">{"".join(cells)}</table>'

    cards_html = ""
    if summary_cards:
        card_divs = "".join(
            f'<div class="kpi-card"><div class="kpi-label">{esc(str(c.get("label", "")))}</div>'
            f'<div class="kpi-value">{esc(str(c.get("value", "")))}</div></div>'
            for c in summary_cards
        )
        cards_html = f'<div class="kpi-row">{card_divs}</div>'

    table_html = ""
    if table_columns:
        th_html = "".join(f"<th>{esc(str(col))}</th>" for col in table_columns)
        tr_list = []
        for row in (table_rows or []):
            tds = "".join(f"<td>{esc('' if cell is None else str(cell))}</td>" for cell in row)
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
            a_box = f'<div class="sig-col">{a_img}<div class="sig-line">{a_title}</div></div>'

        signatures_html = (
            '<section class="signatures-block">'
            f'<div class="sig-col">{p_img}<div class="sig-line">{p_title}</div></div>'
            f'<div class="sig-col">{s_img}<div class="sig-line">{stamp_label}</div></div>'
            f"{a_box}"
            "</section>"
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
            '<div class="verify-strip">'
            f'<img class="qr-img" src="{qr_data_uri}" alt="QR Verification" />'
            '<div class="verify-meta">'
            f'<div class="verify-title">{verify_heading}</div>'
            f'<div class="verify-hint">{verify_hint}</div>'
            f'<div class="verify-code" dir="ltr">Token: <strong>{esc(verification_token)}</strong></div>'
            f'<div class="verify-url" dir="ltr">{esc(verify_url or "")}</div>'
            "</div>"
            "</div>"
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

    return (
        '<div class="doc-sheet">'
        f"{watermark_html}"
        '<header class="letterhead">'
        '<div class="brand-identity">'
        f"{logo_html}"
        '<div class="brand-text">'
        f'<h1 class="school-name">{school_primary_name}</h1>'
        f'<div class="school-name-alt" dir="{"ltr" if is_ar else "rtl"}">{school_secondary_name}</div>'
        f"{campus_contact_html}"
        "</div>"
        "</div>"
        '<div class="doc-header-badge">'
        f'<div class="doc-type-chip">{esc(doc_type)}</div>'
        f'<h2 class="doc-title">{doc_title}</h2>'
        f'<div class="doc-title-alt">{doc_title_alt}</div>'
        f'{f"<div class=doc-subtitle>{doc_subtitle}</div>" if doc_subtitle else ""}'
        f'<div class="doc-timestamp" dir="ltr">{ts_label}: {esc(generated_at_iso)}</div>'
        "</div>"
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

    joined = '<div class="page-break"></div>'.join(fragments)

    return f"""<!DOCTYPE html>
<html lang="{'ar' if is_ar else 'en'}" dir="{direction}">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(title)}</title>
  <style>
    @page {{
      size: {page_spec};
      margin: 13mm 12mm 17mm 12mm;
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
      font-size: 9.5pt;
      line-height: 1.45;
      color: var(--ink-900);
      background: #ffffff;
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

    .letterhead {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12pt;
      border-bottom: 2.5pt solid var(--brand-primary);
      padding-bottom: 9pt;
      margin-bottom: 10pt;
      position: relative;
      z-index: 1;
    }}

    .brand-identity {{
      display: flex;
      align-items: center;
      gap: 10pt;
      max-width: 58%;
    }}

    .brand-logo {{
      width: 52pt;
      height: 52pt;
      object-fit: contain;
      flex-shrink: 0;
    }}

    .brand-monogram {{
      width: 48pt;
      height: 48pt;
      border-radius: 10pt;
      background: var(--brand-primary);
      color: #ffffff;
      font-size: 16pt;
      font-weight: 700;
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
    }}

    .school-name {{
      margin: 0;
      font-size: 13.5pt;
      font-weight: 700;
      color: var(--brand-primary);
    }}

    .school-name-alt {{
      font-size: 9pt;
      font-weight: 600;
      color: var(--ink-700);
      margin-top: 1pt;
    }}

    .school-contact {{
      font-size: 7.8pt;
      color: var(--ink-500);
      margin-top: 2pt;
    }}

    .doc-header-badge {{
      text-align: {opp_align};
      max-width: 42%;
    }}

    .doc-type-chip {{
      display: inline-block;
      background: var(--brand-secondary);
      color: #ffffff;
      padding: 2pt 7pt;
      border-radius: 4pt;
      font-size: 7pt;
      font-weight: 700;
      letter-spacing: 0.4pt;
      text-transform: uppercase;
      margin-bottom: 3pt;
    }}

    .doc-title {{
      margin: 0;
      font-size: 12pt;
      font-weight: 700;
      color: var(--ink-900);
    }}

    .doc-title-alt {{
      font-size: 8.5pt;
      color: var(--ink-500);
    }}

    .doc-subtitle {{
      font-size: 8.2pt;
      color: var(--brand-accent);
      font-weight: 600;
      margin-top: 1pt;
    }}

    .doc-timestamp {{
      font-size: 7.5pt;
      color: var(--ink-500);
      margin-top: 2pt;
    }}

    .meta-strip {{
      display: flex;
      flex-wrap: wrap;
      gap: 6pt 14pt;
      background: var(--surface);
      border: 0.75pt solid var(--border);
      border-radius: 5pt;
      padding: 6pt 9pt;
      margin-bottom: 10pt;
      font-size: 8.2pt;
      color: var(--ink-700);
    }}

    .kv-table {{
      width: 100%;
      border-collapse: collapse;
      margin-bottom: 10pt;
      font-size: 8.5pt;
    }}

    .kv-table td {{
      padding: 4.5pt 7pt;
      border: 0.5pt solid var(--border);
    }}

    .kv-k {{
      background: var(--surface);
      font-weight: 700;
      color: var(--ink-700);
      width: 18%;
    }}

    .kv-v {{
      width: 32%;
      color: var(--ink-900);
    }}

    .kpi-row {{
      display: flex;
      gap: 8pt;
      margin-bottom: 11pt;
    }}

    .kpi-card {{
      flex: 1;
      border: 0.75pt solid var(--border);
      border-top: 2.5pt solid var(--brand-primary);
      border-radius: 4pt;
      padding: 6pt 8pt;
      background: #ffffff;
    }}

    .kpi-label {{
      font-size: 7.5pt;
      color: var(--ink-500);
    }}

    .kpi-value {{
      font-size: 11.5pt;
      font-weight: 700;
      color: var(--ink-900);
      margin-top: 2pt;
    }}

    .data-table {{
      width: 100%;
      border-collapse: collapse;
      margin-bottom: 12pt;
      font-size: 8.2pt;
    }}

    .data-table thead th {{
      background: var(--brand-primary);
      color: #ffffff;
      padding: 5.5pt 6pt;
      text-align: {text_align};
      border: 0.5pt solid var(--brand-primary);
      font-weight: 700;
    }}

    .data-table tbody td {{
      padding: 5pt 6pt;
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
      margin-bottom: 12pt;
    }}

    .signatures-block {{
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      gap: 12pt;
      margin-top: 16pt;
      padding-top: 6pt;
      page-break-inside: avoid;
    }}

    .sig-col {{
      flex: 1;
      text-align: center;
    }}

    .sig-img {{
      max-height: 40pt;
      max-width: 110pt;
      object-fit: contain;
      display: block;
      margin: 0 auto 4pt auto;
    }}

    .stamp-img {{
      max-height: 54pt;
      max-width: 82pt;
      object-fit: contain;
      display: block;
      margin: 0 auto 4pt auto;
    }}

    .sig-spacer {{
      height: 36pt;
    }}

    .stamp-placeholder {{
      height: 44pt;
    }}

    .sig-line {{
      border-top: 0.75pt solid var(--ink-500);
      padding-top: 4pt;
      font-size: 8.2pt;
      font-weight: 700;
      color: var(--ink-700);
    }}

    .verify-strip {{
      display: flex;
      align-items: center;
      gap: 10pt;
      margin-top: 14pt;
      padding: 7pt 9pt;
      border: 0.75pt dashed var(--border);
      border-radius: 6pt;
      background: var(--surface);
      page-break-inside: avoid;
    }}

    .qr-img {{
      width: 58pt;
      height: 58pt;
      flex-shrink: 0;
      background: #ffffff;
      padding: 2pt;
      border: 0.5pt solid var(--border);
      border-radius: 3pt;
    }}

    .verify-meta {{
      font-size: 7.8pt;
      color: var(--ink-700);
      line-height: 1.4;
    }}

    .verify-title {{
      font-weight: 700;
      color: var(--brand-primary);
      font-size: 8.4pt;
    }}

    .verify-code {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 7.6pt;
      margin-top: 2pt;
    }}

    .verify-url {{
      font-family: "DejaVu Sans Mono", monospace;
      font-size: 7pt;
      color: var(--ink-500);
    }}

    .official-footer-note {{
      margin-top: 10pt;
      padding-top: 6pt;
      border-top: 0.5pt solid var(--border);
      font-size: 7.8pt;
      color: var(--ink-500);
      text-align: center;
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
