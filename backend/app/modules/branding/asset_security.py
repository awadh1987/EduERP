"""Isolated Media Asset Security, SVG XSS Sanitization & Host-Aware Manifest Helpers (Phase E7.1).

Pure, zero-DB-dependency security helpers usable both by FastAPI routers and unit tests:
  - Strict directory confinement under `/media/platform/branding/`, `/media/{tenant_slug}/branding/`,
    `/media/platform/avatars/`, and `/media/{tenant_slug}/avatars/`.
  - Magic-byte verification for PNG, JPG, WebP, ICO, plus strict XML/SVG XSS sanitization
    (strips `<script>`, `<foreignObject>`, `<iframe>`, `on*` handlers, `javascript:` URIs,
    and external `http://` / `https://` / `//` references; blocks `<!DOCTYPE`/`<!ENTITY` XXE).
  - Deterministic content-hash cache-busting filenames and safe cleanup of replaced assets.
  - Host-aware `/manifest.webmanifest` scope resolver (`edu-ye.online` / `/super-admin` -> Platform;
    `{slug}.edu-ye.online` or school `custom_domain` -> Tenant, respecting `hide_platform_branding`).
"""
from __future__ import annotations

import hashlib
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

MAX_BRANDING_ASSET_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_AVATAR_BYTES = 2 * 1024 * 1024  # 2 MB

_TENANT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_ASSET_PREFIX_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
_DANGEROUS_SVG_TAGS = frozenset(
    {
        "script",
        "foreignobject",
        "iframe",
        "object",
        "embed",
        "applet",
        "audio",
        "video",
        "link",
        "meta",
        "base",
        "form",
        "input",
        "style",
        "animate",
        "set",
        "animatemotion",
        "animatetransform",
    }
)
_EXTERNAL_URL_RE = re.compile(
    r"(?:javascript\s*:|vbscript\s*:|data\s*:\s*text/html|https?\s*:|//)",
    re.IGNORECASE,
)
_CSS_EXTERNAL_URL_RE = re.compile(
    r"url\s*\(\s*['\"]?\s*(?:https?:|//|javascript:|vbscript:|data:text/html)",
    re.IGNORECASE,
)

BRANDING_MIME_TO_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
}

AVATAR_MIME_TO_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
}

PLATFORM_BRANDING_ASSET_COLUMNS: dict[str, str] = {
    "logo-light": "logo_light_url",
    "logo-dark": "logo_dark_url",
    "favicon": "favicon_url",
    "touch-icon": "apple_touch_icon_url",
}

TENANT_BRANDING_ASSET_COLUMNS: dict[str, str] = {
    "logo": "logo_light_url",
    "logo-light": "logo_light_url",
    "logo-dark": "logo_dark_url",
    "favicon": "favicon_url",
    "touch-icon": "apple_touch_icon_url",
    "login-banner": "login_banner_url",
    "stamp": "official_stamp_url",
    "signature": "principal_signature_url",
    "principal-signature": "principal_signature_url",
    "accountant-signature": "accountant_signature_url",
}


def validate_tenant_slug_for_media(tenant_slug: str) -> str:
    """Validates a tenant slug for `/media/{tenant_slug}/...` confinement and blocks reserved `platform`."""
    slug = (tenant_slug or "").strip().lower()
    if slug == "platform":
        raise ValueError("Tenant slug cannot use reserved 'platform' media namespace.")
    if not _TENANT_SLUG_RE.match(slug):
        raise ValueError(f"Invalid tenant slug for media path confinement: {tenant_slug!r}")
    return slug


def _resolve_scope_segment(scope_prefix: str) -> str:
    cleaned = (scope_prefix or "").strip().lower()
    if cleaned == "platform":
        return "platform"
    return validate_tenant_slug_for_media(cleaned)


def _strip_xml_ns(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1].lower()
    return tag.lower()


def sanitize_svg_bytes(raw_bytes: bytes) -> bytes:
    """Sanitizes an SVG asset against XSS, XXE, event handlers, and external URL references."""
    try:
        text_body = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("SVG file must be valid UTF-8.") from exc

    upper_probe = text_body.upper()
    if "<!DOCTYPE" in upper_probe or "<!ENTITY" in upper_probe:
        raise ValueError("SVG files containing DOCTYPE or ENTITY declarations are prohibited.")

    try:
        root = ET.fromstring(text_body)
    except ET.ParseError as exc:
        raise ValueError("Malformed SVG XML payload.") from exc

    if _strip_xml_ns(root.tag) != "svg":
        raise ValueError("SVG root element must be <svg>.")

    def _clean_element(elem: ET.Element) -> None:
        # Remove disallowed child elements first
        for child in list(elem):
            child_tag = _strip_xml_ns(child.tag)
            if child_tag in _DANGEROUS_SVG_TAGS:
                elem.remove(child)
                continue
            _clean_element(child)

        # Strip event handlers (on*) and dangerous/external attribute values
        for attr_name in list(elem.attrib.keys()):
            local_attr = _strip_xml_ns(attr_name)
            attr_val = (elem.attrib.get(attr_name) or "").strip()

            if local_attr.startswith("on"):
                del elem.attrib[attr_name]
                continue

            if local_attr in {"href", "src", "action", "formaction"}:
                # Allow only internal fragment references (#grad1); strip external http(s)/javascript/data
                if not attr_val.startswith("#") or _EXTERNAL_URL_RE.search(attr_val):
                    del elem.attrib[attr_name]
                continue

            if local_attr == "style":
                if _CSS_EXTERNAL_URL_RE.search(attr_val) or "expression(" in attr_val.lower():
                    del elem.attrib[attr_name]
                continue

            if _EXTERNAL_URL_RE.search(attr_val):
                del elem.attrib[attr_name]

    _clean_element(root)
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    sanitized = ET.tostring(root, encoding="utf-8", xml_declaration=False)
    return sanitized


def _verify_binary_magic_bytes(raw_bytes: bytes, ext: str) -> None:
    if ext == ".png":
        if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("File bytes do not match PNG signature.")
    elif ext == ".jpg":
        if not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise ValueError("File bytes do not match JPEG signature.")
    elif ext == ".webp":
        if len(raw_bytes) < 12 or raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WEBP":
            raise ValueError("File bytes do not match WebP signature.")
    elif ext == ".ico":
        if len(raw_bytes) < 4 or raw_bytes[:4] not in {b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"}:
            raise ValueError("File bytes do not match ICO signature.")


def validate_and_sanitize_image_bytes(
    raw_bytes: bytes,
    content_type: str,
    *,
    allow_svg: bool = True,
    allow_ico: bool = True,
    max_bytes: int = MAX_BRANDING_ASSET_BYTES,
) -> tuple[bytes, str]:
    """Validates image size, MIME type, magic bytes, and sanitizes SVG payloads."""
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.")

    mime = (content_type or "").split(";", 1)[0].strip().lower()
    allowed_map = dict(BRANDING_MIME_TO_EXT)
    if not allow_svg:
        allowed_map.pop("image/svg+xml", None)
    if not allow_ico:
        allowed_map.pop("image/x-icon", None)
        allowed_map.pop("image/vnd.microsoft.icon", None)

    ext = allowed_map.get(mime)
    if not ext:
        raise ValueError(f"Unsupported image content type: {mime or 'unknown'}.")

    if ext == ".svg":
        return sanitize_svg_bytes(raw_bytes), ext

    _verify_binary_magic_bytes(raw_bytes, ext)
    return raw_bytes, ext


def assert_confined_media_url(
    url: str | None,
    *,
    scope_prefix: str,
    category: str = "branding",
    media_base_url: str = "/media",
) -> str | None:
    """Ensures a stored media URL stays strictly within `/media/{scope_prefix}/{category}/`."""
    if url is None:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None

    scope_seg = _resolve_scope_segment(scope_prefix)
    cat_seg = category.strip().lower()
    if cat_seg not in {"branding", "avatars"}:
        raise ValueError(f"Unsupported media category: {category!r}")

    expected_prefix = f"{media_base_url.rstrip('/')}/{scope_seg}/{cat_seg}/"
    if not cleaned.startswith(expected_prefix):
        raise ValueError(f"Asset URL must stay confined within '{expected_prefix}'.")

    rel_name = cleaned[len(expected_prefix) :]
    if (
        not rel_name
        or "/" in rel_name
        or "\\" in rel_name
        or ".." in rel_name
        or rel_name.startswith(".")
    ):
        raise ValueError("Invalid asset filename or path traversal detected.")
    return cleaned


def resolve_confined_media_directory(
    media_root: Path,
    *,
    scope_prefix: str,
    category: str,
) -> Path:
    """Resolves and verifies `<MEDIA_ROOT>/{platform|tenant_slug}/{branding|avatars}` boundary."""
    scope_seg = _resolve_scope_segment(scope_prefix)
    cat_seg = category.strip().lower()
    if cat_seg not in {"branding", "avatars"}:
        raise ValueError(f"Invalid media category: {category!r}")

    root_resolved = media_root.resolve()
    target_dir = (root_resolved / scope_seg / cat_seg).resolve()
    if not target_dir.is_relative_to(root_resolved) or not str(target_dir).startswith(
        str(root_resolved) + os.sep
    ):
        raise ValueError("Media directory escaped MEDIA_ROOT boundary.")
    return target_dir


def cleanup_replaced_media_file(
    *,
    media_root: Path,
    scope_prefix: str,
    category: str,
    old_url: str | None,
    new_url: str,
    media_base_url: str = "/media",
) -> bool:
    """Safely deletes a replaced asset ONLY if it resides inside the exact same confined directory."""
    if not old_url or old_url.strip() == new_url.strip():
        return False
    try:
        validated_old = assert_confined_media_url(
            old_url,
            scope_prefix=scope_prefix,
            category=category,
            media_base_url=media_base_url,
        )
    except ValueError:
        return False
    if not validated_old:
        return False

    scope_seg = _resolve_scope_segment(scope_prefix)
    prefix = f"{media_base_url.rstrip('/')}/{scope_seg}/{category.strip().lower()}/"
    filename = validated_old[len(prefix) :]
    confined_dir = resolve_confined_media_directory(
        media_root, scope_prefix=scope_seg, category=category
    )
    candidate = (confined_dir / filename).resolve()
    if not candidate.is_relative_to(confined_dir) or not str(candidate).startswith(
        str(confined_dir) + os.sep
    ):
        return False
    if candidate.is_file():
        candidate.unlink(missing_ok=True)
        return True
    return False


def store_confined_media_asset(
    *,
    media_root: Path,
    scope_prefix: str,
    category: str,
    asset_prefix: str,
    raw_bytes: bytes,
    content_type: str,
    old_url: str | None = None,
    allow_svg: bool = True,
    allow_ico: bool = True,
    max_bytes: int = MAX_BRANDING_ASSET_BYTES,
    media_base_url: str = "/media",
) -> tuple[str, Path, bool]:
    """Validates, sanitizes, hashes, stores a confined media asset, and cleans up replaced files."""
    if not _ASSET_PREFIX_RE.match(asset_prefix):
        raise ValueError(f"Invalid asset prefix: {asset_prefix!r}")

    safe_bytes, ext = validate_and_sanitize_image_bytes(
        raw_bytes,
        content_type,
        allow_svg=allow_svg,
        allow_ico=allow_ico,
        max_bytes=max_bytes,
    )
    scope_seg = _resolve_scope_segment(scope_prefix)
    confined_dir = resolve_confined_media_directory(
        media_root, scope_prefix=scope_seg, category=category
    )
    confined_dir.mkdir(parents=True, exist_ok=True)

    content_hash = hashlib.sha256(safe_bytes).hexdigest()[:12]
    filename = f"{asset_prefix}-{content_hash}{ext}"
    target_path = (confined_dir / filename).resolve()
    if not target_path.is_relative_to(confined_dir) or not str(target_path).startswith(
        str(confined_dir) + os.sep
    ):
        raise ValueError("Target media file path escaped confined directory.")

    target_path.write_bytes(safe_bytes)
    public_url = f"{media_base_url.rstrip('/')}/{scope_seg}/{category.strip().lower()}/{filename}"

    cleaned_old = cleanup_replaced_media_file(
        media_root=media_root,
        scope_prefix=scope_seg,
        category=category,
        old_url=old_url,
        new_url=public_url,
        media_base_url=media_base_url,
    )
    return public_url, target_path, cleaned_old


def resolve_manifest_scope_for_host(
    *,
    host: str,
    base_domain: str = "edu-ye.online",
    referer: str = "",
    explicit_scope: str | None = None,
) -> tuple[str, str | None]:
    """Determines whether `/manifest.webmanifest` serves `platform` or `tenant` branding.

    Rules:
      - Explicit `scope=super-admin` or `scope=platform`, OR Referer path `/super-admin*` -> `("platform", None)`.
      - Bare root domain (`edu-ye.online`, `www.edu-ye.online`, `admin.edu-ye.online`, `localhost`,
        `127.0.0.1`, or raw IP) -> `("platform", None)`.
      - Tenant subdomain `{slug}.{base_domain}` -> `("tenant", slug)`.
      - Any other hostname (school `custom_domain`, e.g. `erp.schoolname.edu.ye`) -> `("tenant", host)`.
    """
    if (explicit_scope or "").strip().lower() in {"platform", "super-admin"}:
        return ("platform", None)

    if "/super-admin" in (referer or "").lower():
        return ("platform", None)

    clean_host = (host or "").split(":", 1)[0].strip().lower()
    clean_base = (base_domain or "edu-ye.online").strip().lower()

    if (
        not clean_host
        or clean_host in {clean_base, f"www.{clean_base}", f"admin.{clean_base}", "localhost", "127.0.0.1"}
        or re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", clean_host)
    ):
        return ("platform", None)

    suffix = f".{clean_base}"
    if clean_host.endswith(suffix):
        sub = clean_host[: -len(suffix)]
        if sub in {"www", "admin", "platform"}:
            return ("platform", None)
        return ("tenant", sub)

    return ("tenant", clean_host)


def build_dynamic_manifest(
    *,
    scope: str,
    platform_branding: dict[str, Any],
    tenant_branding: dict[str, Any] | None = None,
    locale: str = "ar",
    hide_platform_branding: bool = False,
) -> dict[str, Any]:
    """Builds a host-aware PWA Web Manifest isolating Platform vs. Tenant branding."""
    lang = "en" if (locale or "ar").lower().startswith("en") else "ar"
    direction = "ltr" if lang == "en" else "rtl"

    if scope == "platform" or tenant_branding is None:
        name = (
            platform_branding.get("platform_name_en")
            if lang == "en"
            else platform_branding.get("platform_name_ar")
        ) or "EduCloud ERP"
        custom_icon = (
            platform_branding.get("apple_touch_icon_url")
            or platform_branding.get("favicon_url")
            or platform_branding.get("logo_light_url")
        )
        use_custom = bool(
            custom_icon
            and not str(custom_icon).endswith(("/logo-light.svg", "/favicon.svg", "/default-touch-icon.png"))
        )
        theme_color = platform_branding.get("primary_color") or "#3730A3"
        if theme_color.upper() == "#1E3A8A" and not use_custom:
            theme_color = "#3730A3"
        icons = (
            [
                {"src": custom_icon, "sizes": "192x192", "type": "image/png"},
                {"src": custom_icon, "sizes": "512x512", "type": "image/png"},
                {"src": "/brand/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ]
            if use_custom
            else [
                {"src": "/brand/icon-192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "/brand/icon-512.png", "sizes": "512x512", "type": "image/png"},
                {"src": "/brand/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ]
        )
        return {
            "name": name,
            "short_name": name[:24],
            "start_url": "/super-admin",
            "display": "standalone",
            "background_color": "#1E1B4B",
            "theme_color": theme_color,
            "dir": direction,
            "lang": lang,
            "branding_scope": "platform",
            "icons": icons,
        }

    # Strict tenant branding (never leaks platform identity when hide_platform_branding is true)
    tenant_name = (
        tenant_branding.get("brand_name_en")
        if lang == "en"
        else tenant_branding.get("brand_name_ar")
    ) or tenant_branding.get("slug") or "School Portal"
    tenant_icon = (
        tenant_branding.get("apple_touch_icon_url")
        or tenant_branding.get("favicon_url")
        or tenant_branding.get("logo_light_url")
        or "/brand/icon-192.png"
    )
    theme_color = tenant_branding.get("primary_color") or "#3730A3"
    is_default_svg = str(tenant_icon).endswith(("/default-school-logo.svg", "/default-favicon.svg"))
    tenant_icons = (
        [
            {"src": "/brand/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/brand/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/brand/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ]
        if is_default_svg
        else [
            {"src": tenant_icon, "sizes": "192x192", "type": "image/png"},
            {"src": tenant_icon, "sizes": "512x512", "type": "image/png"},
        ]
    )

    manifest: dict[str, Any] = {
        "name": tenant_name,
        "short_name": tenant_name[:24],
        "start_url": "/",
        "display": "standalone",
        "background_color": "#1E1B4B",
        "theme_color": theme_color,
        "dir": direction,
        "lang": lang,
        "branding_scope": "tenant",
        "hide_platform_branding": bool(hide_platform_branding),
        "icons": tenant_icons,
    }
    if not hide_platform_branding:
        manifest["description"] = (
            f"{tenant_name} — Powered by {platform_branding.get('platform_name_en', 'School Education Cloud')}"
            if lang == "en"
            else f"{tenant_name} — مدعوم من {platform_branding.get('platform_name_ar', 'سحابة التعليم المدرسي')}"
        )
    return manifest
