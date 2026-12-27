"""Phase E9.1 — Pure Landing Panoramic Motion & PowerPoint Slide Deck Schema, Security & Seeds.

Zero database dependencies so all validation, URL/path confinement, magic-byte
inspection, host resolution, and default deck generators can be tested directly.
"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path
from typing import Any, Literal

try:
    from pydantic import BaseModel, Field, field_validator
    _HAS_PYDANTIC_V2 = True
except ImportError:  # pragma: no cover - stdlib-only test runner fallback
    BaseModel = object  # type: ignore[assignment,misc]
    Field = None  # type: ignore[assignment]
    field_validator = None  # type: ignore[assignment]
    _HAS_PYDANTIC_V2 = False

PRESENTATION_MODES: tuple[str, ...] = (
    "PANORAMIC_SHOWCASE",
    "POWERPOINT_DECK",
    "HYBRID_SCROLL_DECK",
)
TRANSITION_PRESETS: tuple[str, ...] = (
    "MORPH_FADE",
    "SLIDE_PUSH",
    "CUBE_3D",
    "CURTAIN_WIPE",
    "ZOOM_PANORAMA",
)
PANORAMIC_MOTION_MODES: tuple[str, ...] = (
    "KEN_BURNS",
    "HORIZONTAL_PAN",
    "PARALLAX_DEPTH",
)
SLIDE_MEDIA_TYPES: tuple[str, ...] = (
    "PANORAMA_IMAGE",
    "VIDEO_LOOP",
)

TENANT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
FOCAL_POINT_RE = re.compile(
    r"^(center|top|bottom|left|right|\d{1,3}%(\s+\d{1,3}%)?)$",
    re.IGNORECASE,
)

MAX_PANORAMA_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_VIDEO_LOOP_BYTES = 20 * 1024 * 1024     # 20 MB

ALLOWED_LANDING_IMAGE_EXTS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
ALLOWED_LANDING_VIDEO_EXTS: dict[str, str] = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}
ALLOWED_LANDING_EXTS: dict[str, str] = {
    **ALLOWED_LANDING_IMAGE_EXTS,
    **ALLOWED_LANDING_VIDEO_EXTS,
}

FORBIDDEN_HREF_SCHEMES = ("javascript:", "vbscript:", "data:", "file:", "blob:")


def validate_tenant_slug_for_landing(tenant_slug: str) -> str:
    slug = (tenant_slug or "").strip().lower()
    if not slug or slug == "platform" or not TENANT_SLUG_RE.fullmatch(slug):
        raise ValueError(
            f"Invalid tenant_slug '{tenant_slug}'. Must be lowercase alphanumeric/hyphen and cannot be 'platform'."
        )
    return slug


def validate_safe_cta_href(href: str | None) -> str | None:
    """Allow only safe relative paths (/...), anchors (#...), or http(s):// URLs."""
    if href is None:
        return None
    raw = str(href).strip()
    if not raw:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValueError("cta_href contains forbidden control characters.")
    if "\\" in raw:
        raise ValueError("cta_href cannot contain backslashes.")
    if raw.startswith("//"):
        raise ValueError("Protocol-relative URLs ('//...') are not permitted in cta_href.")

    # Defeat whitespace-obfuscated scheme attacks like "j a v a s c r i p t:alert(1)"
    collapsed = re.sub(r"\s+", "", raw).lower()
    for bad_scheme in FORBIDDEN_HREF_SCHEMES:
        if collapsed.startswith(bad_scheme):
            raise ValueError(f"Unsafe URL scheme rejected in cta_href: '{bad_scheme}'.")

    if raw.startswith("/") or raw.startswith("#"):
        return raw
    if collapsed.startswith("https://") or collapsed.startswith("http://"):
        if len(raw) > 512:
            raise ValueError("cta_href exceeds maximum length of 512 characters.")
        return raw

    raise ValueError(
        "cta_href must start with '/', '#', 'https://', or 'http://'."
    )


def assert_confined_landing_media_url(
    media_url: str | None,
    *,
    scope: Literal["platform", "tenant"],
    tenant_slug: str | None = None,
) -> str | None:
    """Strictly confine landing deck media URLs to /media/platform/landing/ or /media/{tenant_slug}/landing/."""
    if media_url is None:
        return None
    cleaned = str(media_url).strip()
    if not cleaned:
        return None
    if ".." in cleaned or "\\" in cleaned or "?" in cleaned or "#" in cleaned:
        raise ValueError("media_url contains forbidden path traversal or query characters.")

    if scope == "platform":
        expected_prefix = "/media/platform/landing/"
    else:
        slug = validate_tenant_slug_for_landing(tenant_slug or "")
        expected_prefix = f"/media/{slug}/landing/"

    if not cleaned.startswith(expected_prefix):
        raise ValueError(
            f"Landing media URL '{cleaned}' violates {scope} confinement; must start with '{expected_prefix}'."
        )

    filename = cleaned[len(expected_prefix):]
    if "/" in filename or not SAFE_FILENAME_RE.fullmatch(filename):
        raise ValueError(
            f"Landing media filename '{filename}' is invalid or contains nested segments."
        )
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_LANDING_EXTS:
        raise ValueError(
            f"Unsupported landing media extension '{ext}'. Allowed: {sorted(ALLOWED_LANDING_EXTS)}"
        )
    return cleaned


def verify_landing_media_magic_bytes(raw_bytes: bytes, ext: str) -> str:
    """Verify binary file header matches the declared image/video extension."""
    ext_low = ext.lower()
    if ext_low == ".png":
        if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid PNG header magic bytes.")
        return "PANORAMA_IMAGE"
    if ext_low in (".jpg", ".jpeg"):
        if not raw_bytes.startswith(b"\xff\xd8\xff"):
            raise ValueError("Invalid JPEG header magic bytes.")
        return "PANORAMA_IMAGE"
    if ext_low == ".webp":
        if not (len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"):
            raise ValueError("Invalid WebP header magic bytes.")
        return "PANORAMA_IMAGE"
    if ext_low == ".mp4":
        if not (len(raw_bytes) >= 12 and raw_bytes[4:8] == b"ftyp"):
            raise ValueError("Invalid MP4 container magic bytes (missing 'ftyp' box).")
        return "VIDEO_LOOP"
    if ext_low == ".webm":
        if not raw_bytes.startswith(b"\x1a\x45\xdf\xa3"):
            raise ValueError("Invalid WebM EBML header magic bytes.")
        return "VIDEO_LOOP"
    raise ValueError(f"Unsupported landing media extension '{ext_low}'.")


def resolve_confined_landing_directory(
    media_root: Path,
    *,
    scope: Literal["platform", "tenant"],
    tenant_slug: str | None = None,
) -> tuple[Path, str]:
    root_resolved = media_root.resolve()
    if scope == "platform":
        rel_dir = Path("platform") / "landing"
        url_prefix = "/media/platform/landing"
    else:
        slug = validate_tenant_slug_for_landing(tenant_slug or "")
        rel_dir = Path(slug) / "landing"
        url_prefix = f"/media/{slug}/landing"

    target_dir = (root_resolved / rel_dir).resolve()
    if not str(target_dir).startswith(str(root_resolved) + os.sep):
        raise ValueError("Resolved landing media directory escapes MEDIA_ROOT boundary.")
    return target_dir, url_prefix


def store_confined_landing_media_asset(
    *,
    raw_bytes: bytes,
    original_filename: str,
    scope: Literal["platform", "tenant"],
    tenant_slug: str | None = None,
    media_root: Path,
) -> dict[str, Any]:
    """Validate and atomically store panoramic banner or MP4/WebM loop in confined /landing/ storage."""
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")

    safe_name = os.path.basename(original_filename or "slide.jpg")
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_LANDING_EXTS:
        raise ValueError(
            f"Unsupported landing asset extension '{ext}'. Allowed: {sorted(ALLOWED_LANDING_EXTS)}"
        )

    is_video = ext in ALLOWED_LANDING_VIDEO_EXTS
    max_size = MAX_VIDEO_LOOP_BYTES if is_video else MAX_PANORAMA_IMAGE_BYTES
    if len(raw_bytes) > max_size:
        raise ValueError(
            f"Landing asset exceeds max size limit ({max_size // (1024 * 1024)} MB)."
        )

    media_type = verify_landing_media_magic_bytes(raw_bytes, ext)
    confined_dir, url_prefix = resolve_confined_landing_directory(
        media_root,
        scope=scope,
        tenant_slug=tenant_slug,
    )
    confined_dir.mkdir(parents=True, exist_ok=True)

    stored_filename = f"slide_{uuid.uuid4().hex[:14]}{ext}"
    target_path = (confined_dir / stored_filename).resolve()
    if not str(target_path).startswith(str(confined_dir) + os.sep):
        raise ValueError("Resolved landing asset path escapes confined directory.")

    target_path.write_bytes(raw_bytes)
    public_url = f"{url_prefix}/{stored_filename}"
    assert_confined_landing_media_url(public_url, scope=scope, tenant_slug=tenant_slug)

    return {
        "public_url": public_url,
        "media_type": media_type,
        "mime_type": ALLOWED_LANDING_EXTS[ext],
        "size_bytes": len(raw_bytes),
        "checksum_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "stored_filename": stored_filename,
        "original_filename": safe_name,
    }


SLIDE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


def _validate_focal_point(value: Any) -> str:
    cleaned = str(value if value is not None else "50% 50%").strip() or "50% 50%"
    if len(cleaned) > 40 or not FOCAL_POINT_RE.fullmatch(cleaned):
        raise ValueError(
            f"Invalid focal_point '{value}'. Use values like '50% 50%', 'center', or 'top'."
        )
    return cleaned


if _HAS_PYDANTIC_V2:
    class PanoramicMotionSettings(BaseModel):
        enabled: bool = True
        mode: Literal["KEN_BURNS", "HORIZONTAL_PAN", "PARALLAX_DEPTH"] = "KEN_BURNS"
        speed_seconds: float = Field(default=18.0, ge=4.0, le=60.0)
        auto_play: bool = True
        interval_ms: int = Field(default=6500, ge=2000, le=30000)

    class LandingSlideItem(BaseModel):
        id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
        order: int = Field(ge=0, le=50)
        title_en: str = Field(min_length=2, max_length=200)
        title_ar: str = Field(min_length=2, max_length=200)
        subtitle_en: str = Field(default="", max_length=500)
        subtitle_ar: str = Field(default="", max_length=500)
        badge_en: str = Field(default="", max_length=120)
        badge_ar: str = Field(default="", max_length=120)
        cta_label_en: str = Field(default="", max_length=80)
        cta_label_ar: str = Field(default="", max_length=80)
        cta_href: str | None = Field(default="/apply", max_length=512)
        media_url: str | None = Field(default=None, max_length=512)
        media_type: Literal["PANORAMA_IMAGE", "VIDEO_LOOP"] = "PANORAMA_IMAGE"
        focal_point: str = Field(default="50% 50%", max_length=40)
        overlay_opacity: float = Field(default=0.52, ge=0.0, le=0.9)
        transition_override: Literal[
            "MORPH_FADE",
            "SLIDE_PUSH",
            "CUBE_3D",
            "CURTAIN_WIPE",
            "ZOOM_PANORAMA",
        ] | None = None

        @field_validator("cta_href")
        @classmethod
        def _check_cta_href(cls, v: str | None) -> str | None:
            return validate_safe_cta_href(v)

        @field_validator("focal_point")
        @classmethod
        def _check_focal_point(cls, v: str) -> str:
            return _validate_focal_point(v)

    class LandingMotionConfigModel(BaseModel):
        presentation_mode: Literal[
            "PANORAMIC_SHOWCASE",
            "POWERPOINT_DECK",
            "HYBRID_SCROLL_DECK",
        ] = "HYBRID_SCROLL_DECK"
        transition_preset: Literal[
            "MORPH_FADE",
            "SLIDE_PUSH",
            "CUBE_3D",
            "CURTAIN_WIPE",
            "ZOOM_PANORAMA",
        ] = "ZOOM_PANORAMA"
        panoramic_motion: PanoramicMotionSettings = Field(default_factory=PanoramicMotionSettings)
        slides: list[LandingSlideItem] = Field(min_length=1, max_length=12)

        @field_validator("slides")
        @classmethod
        def _check_unique_slide_ids(cls, slides: list[LandingSlideItem]) -> list[LandingSlideItem]:
            seen: set[str] = set()
            for slide in slides:
                if slide.id in seen:
                    raise ValueError(f"Duplicate slide id '{slide.id}' is not allowed.")
                seen.add(slide.id)
            return slides
else:  # pragma: no cover - lightweight fallback when pydantic v2 is absent
    class LandingMotionConfigModel:  # type: ignore[no-redef]
        def __init__(self, **data: Any) -> None:
            self._data = dict(data)

        def model_dump(self) -> dict[str, Any]:
            return dict(self._data)


def validate_landing_motion_config(
    payload: dict[str, Any],
    *,
    scope: Literal["platform", "tenant"],
    tenant_slug: str | None = None,
) -> dict[str, Any]:
    """Validate full JSONB landing_motion_config and enforce strict media path confinement."""
    if not isinstance(payload, dict):
        raise ValueError("landing_motion_config payload must be a JSON object.")

    presentation_mode = str(payload.get("presentation_mode", "HYBRID_SCROLL_DECK"))
    if presentation_mode not in PRESENTATION_MODES:
        raise ValueError(f"Invalid presentation_mode '{presentation_mode}'. Allowed: {PRESENTATION_MODES}")

    transition_preset = str(payload.get("transition_preset", "ZOOM_PANORAMA"))
    if transition_preset not in TRANSITION_PRESETS:
        raise ValueError(f"Invalid transition_preset '{transition_preset}'. Allowed: {TRANSITION_PRESETS}")

    raw_motion = payload.get("panoramic_motion") or {}
    if not isinstance(raw_motion, dict):
        raise ValueError("panoramic_motion must be a JSON object.")

    motion_mode = str(raw_motion.get("mode", "KEN_BURNS"))
    if motion_mode not in PANORAMIC_MOTION_MODES:
        raise ValueError(f"Invalid panoramic_motion.mode '{motion_mode}'. Allowed: {PANORAMIC_MOTION_MODES}")

    speed_seconds = float(raw_motion.get("speed_seconds", 18.0))
    if not (4.0 <= speed_seconds <= 60.0):
        raise ValueError("panoramic_motion.speed_seconds must be between 4.0 and 60.0.")

    interval_ms = int(raw_motion.get("interval_ms", 6500))
    if not (2000 <= interval_ms <= 30000):
        raise ValueError("panoramic_motion.interval_ms must be between 2000 and 30000.")

    panoramic_motion = {
        "enabled": bool(raw_motion.get("enabled", True)),
        "mode": motion_mode,
        "speed_seconds": speed_seconds,
        "auto_play": bool(raw_motion.get("auto_play", True)),
        "interval_ms": interval_ms,
    }

    raw_slides = payload.get("slides")
    if not isinstance(raw_slides, list) or not (1 <= len(raw_slides) <= 12):
        raise ValueError("slides must be a list containing between 1 and 12 slides.")

    seen_ids: set[str] = set()
    parsed_slides: list[dict[str, Any]] = []
    for raw_slide in raw_slides:
        if not isinstance(raw_slide, dict):
            raise ValueError("Each slide entry must be a JSON object.")

        slide_id = str(raw_slide.get("id", "")).strip()
        if not SLIDE_ID_RE.fullmatch(slide_id):
            raise ValueError(f"Invalid slide id '{slide_id}'.")
        if slide_id in seen_ids:
            raise ValueError(f"Duplicate slide id '{slide_id}' is not allowed.")
        seen_ids.add(slide_id)

        order = int(raw_slide.get("order", 0))
        if not (0 <= order <= 50):
            raise ValueError(f"Slide '{slide_id}' order must be between 0 and 50.")

        title_en = str(raw_slide.get("title_en", "")).strip()
        title_ar = str(raw_slide.get("title_ar", "")).strip()
        if not (2 <= len(title_en) <= 200):
            raise ValueError(f"Slide '{slide_id}' title_en must be 2..200 characters.")
        if not (2 <= len(title_ar) <= 200):
            raise ValueError(f"Slide '{slide_id}' title_ar must be 2..200 characters.")

        subtitle_en = str(raw_slide.get("subtitle_en", "") or "")
        subtitle_ar = str(raw_slide.get("subtitle_ar", "") or "")
        badge_en = str(raw_slide.get("badge_en", "") or "")
        badge_ar = str(raw_slide.get("badge_ar", "") or "")
        cta_label_en = str(raw_slide.get("cta_label_en", "") or "")
        cta_label_ar = str(raw_slide.get("cta_label_ar", "") or "")
        if len(subtitle_en) > 500 or len(subtitle_ar) > 500:
            raise ValueError(f"Slide '{slide_id}' subtitle exceeds 500 characters.")
        if len(badge_en) > 120 or len(badge_ar) > 120:
            raise ValueError(f"Slide '{slide_id}' badge exceeds 120 characters.")
        if len(cta_label_en) > 80 or len(cta_label_ar) > 80:
            raise ValueError(f"Slide '{slide_id}' cta_label exceeds 80 characters.")

        safe_cta_href = validate_safe_cta_href(raw_slide.get("cta_href", "/apply"))
        safe_media_url = assert_confined_landing_media_url(
            raw_slide.get("media_url"),
            scope=scope,
            tenant_slug=tenant_slug,
        )

        media_type = str(raw_slide.get("media_type", "PANORAMA_IMAGE"))
        if media_type not in SLIDE_MEDIA_TYPES:
            raise ValueError(f"Invalid media_type '{media_type}'. Allowed: {SLIDE_MEDIA_TYPES}")

        if safe_media_url:
            ext = Path(safe_media_url).suffix.lower()
            if ext in ALLOWED_LANDING_VIDEO_EXTS and media_type != "VIDEO_LOOP":
                media_type = "VIDEO_LOOP"
            elif ext in ALLOWED_LANDING_IMAGE_EXTS and media_type != "PANORAMA_IMAGE":
                media_type = "PANORAMA_IMAGE"

        focal_point = _validate_focal_point(raw_slide.get("focal_point", "50% 50%"))
        overlay_opacity = float(raw_slide.get("overlay_opacity", 0.52))
        if not (0.0 <= overlay_opacity <= 0.9):
            raise ValueError(f"Slide '{slide_id}' overlay_opacity must be between 0.0 and 0.9.")

        transition_override = raw_slide.get("transition_override")
        if transition_override is not None:
            transition_override = str(transition_override)
            if transition_override not in TRANSITION_PRESETS:
                raise ValueError(
                    f"Slide '{slide_id}' invalid transition_override '{transition_override}'."
                )

        parsed_slides.append(
            {
                "id": slide_id,
                "order": order,
                "title_en": title_en,
                "title_ar": title_ar,
                "subtitle_en": subtitle_en,
                "subtitle_ar": subtitle_ar,
                "badge_en": badge_en,
                "badge_ar": badge_ar,
                "cta_label_en": cta_label_en,
                "cta_label_ar": cta_label_ar,
                "cta_href": safe_cta_href,
                "media_url": safe_media_url,
                "media_type": media_type,
                "focal_point": focal_point,
                "overlay_opacity": overlay_opacity,
                "transition_override": transition_override,
            }
        )

    parsed_slides.sort(key=lambda s: s["order"])
    for idx, slide in enumerate(parsed_slides):
        slide["order"] = idx

    return {
        "presentation_mode": presentation_mode,
        "transition_preset": transition_preset,
        "panoramic_motion": panoramic_motion,
        "slides": parsed_slides,
    }


def resolve_landing_motion_scope_for_host(
    host: str,
    *,
    base_domain: str = "edu-ye.online",
    tenant_slug_header: str | None = None,
) -> dict[str, Any]:
    """Classify incoming Host header into School Education Cloud platform root vs. isolated tenant landing scope."""
    clean_host = (host or "").strip().lower().split(":")[0]
    clean_base = (base_domain or "edu-ye.online").strip().lower().lstrip(".")

    if tenant_slug_header and tenant_slug_header.strip():
        slug = validate_tenant_slug_for_landing(tenant_slug_header)
        return {
            "scope": "tenant",
            "tenant_slug": slug,
            "endpoint": "/api/v1/public/cms/landing-motion",
            "media_prefix": f"/media/{slug}/landing/",
        }

    root_hosts = {clean_base, f"www.{clean_base}", "localhost", "127.0.0.1", ""}
    if clean_host in root_hosts:
        return {
            "scope": "platform",
            "tenant_slug": None,
            "endpoint": "/api/v1/platform/landing-motion",
            "media_prefix": "/media/platform/landing/",
        }

    if clean_host.endswith(f".{clean_base}"):
        sub = clean_host[: -(len(clean_base) + 1)]
        if sub and "." not in sub and TENANT_SLUG_RE.fullmatch(sub) and sub != "platform":
            return {
                "scope": "tenant",
                "tenant_slug": sub,
                "endpoint": "/api/v1/public/cms/landing-motion",
                "media_prefix": f"/media/{sub}/landing/",
            }

    return {
        "scope": "tenant",
        "tenant_slug": None,
        "custom_domain": clean_host,
        "endpoint": "/api/v1/public/cms/landing-motion",
        "media_prefix": None,
    }


def build_default_platform_landing_motion_config() -> dict[str, Any]:
    """Rich bilingual School Education Cloud platform deck (Multi-Tenant ERP, LMS/Jitsi, AI Copilot, Offline Edge)."""
    raw = {
        "presentation_mode": "HYBRID_SCROLL_DECK",
        "transition_preset": "ZOOM_PANORAMA",
        "panoramic_motion": {
            "enabled": True,
            "mode": "KEN_BURNS",
            "speed_seconds": 18,
            "auto_play": True,
            "interval_ms": 6500,
        },
        "slides": [
            {
                "id": "platform-isolation",
                "order": 0,
                "badge_en": "Database-per-Tenant Isolation",
                "badge_ar": "عزل كامل بقواعد بيانات مستقلة",
                "title_en": "One Sovereign PostgreSQL Database for Every School",
                "title_ar": "قاعدة بيانات PostgreSQL مستقلة لكل مدرسة وكلية",
                "subtitle_en": "PgBouncer pooling, zero cross-tenant leakage, external PostgreSQL host support, and automated encrypted GFS backups across every campus.",
                "subtitle_ar": "توجيه فوري عبر PgBouncer مع عزل تام للبيانات ودعم خوادم قواعد البيانات الخارجية والنسخ الاحتياطي المشفّر GFS.",
                "cta_label_en": "Open Super Admin",
                "cta_label_ar": "لوحة إدارة المنصة",
                "cta_href": "/super-admin",
                "media_url": "/media/platform/landing/platform-multitenant-panorama.jpg",
                "media_type": "PANORAMA_IMAGE",
                "focal_point": "50% 45%",
                "overlay_opacity": 0.54,
                "transition_override": None,
            },
            {
                "id": "platform-lms-jitsi",
                "order": 1,
                "badge_en": "Online Learning & Jitsi Live",
                "badge_ar": "التعليم الإلكتروني والفصول المباشرة",
                "title_en": "Unified LMS, SCORM Labs & Live Jitsi Classrooms",
                "title_ar": "منصة تعليم إلكتروني متكاملة وفصول Jitsi تفاعلية",
                "subtitle_en": "Stream interactive courses, run proctored remote exams with browser lock, and sync attendance directly into bilingual transcripts.",
                "subtitle_ar": "بث الدروس المباشرة، إدارة الاختبارات عن بُعد بمراقبة ذكية، ومزامنة الحضور والدرجات تلقائياً في السجل الأكاديمي.",
                "cta_label_en": "Explore Portal Login",
                "cta_label_ar": "دخول البوابات",
                "cta_href": "/login",
                "media_url": "/media/platform/landing/platform-online-learning-panorama.jpg",
                "media_type": "PANORAMA_IMAGE",
                "focal_point": "50% 50%",
                "overlay_opacity": 0.52,
                "transition_override": "SLIDE_PUSH",
            },
            {
                "id": "platform-ai-copilot",
                "order": 2,
                "badge_en": "Gemini & Ollama AI Copilot",
                "badge_ar": "المساعد الذكي عبر Gemini و Ollama",
                "title_en": "Maker-Checker Governed AI Across Finance & Academics",
                "title_ar": "ذكاء اصطناعي محكوم بمسارات اعتماد للمالية والأكاديمية",
                "subtitle_en": "Draft lesson plans, generate bilingual report narratives, and queue fee or grading proposals through auditable multi-stage approvals.",
                "subtitle_ar": "إعداد الخطط الدراسية وتحليل الأداء وتقديم مقترحات ذكية تمر جميعها عبر محرك الاعتمادات والتدقيق غير القابل للتعديل.",
                "cta_label_en": "Sign In to Workspace",
                "cta_label_ar": "الدخول إلى مساحة العمل",
                "cta_href": "/login",
                "media_url": "/media/platform/landing/platform-ai-copilot-panorama.jpg",
                "media_type": "PANORAMA_IMAGE",
                "focal_point": "50% 40%",
                "overlay_opacity": 0.56,
                "transition_override": "MORPH_FADE",
            },
            {
                "id": "platform-offline-edge",
                "order": 3,
                "badge_en": "Offline Campus Edge (.apk / .exe)",
                "badge_ar": "التشغيل المحلي بدون إنترنت (.apk / .exe)",
                "title_en": "Uninterrupted Campus Operations Even When Offline",
                "title_ar": "استمرارية العمل المدرسي والجامعي حتى عند انقطاع الإنترنت",
                "subtitle_en": "Run local attendance, canteen POS, and exam grading on Android tablets or Windows campus servers with signed delta sync to the cloud.",
                "subtitle_ar": "سجّل الحضور والرسوم والاختبارات محلياً عبر تطبيقات الأندرويد وخوادم الويندوز مع مزامنة سحابية آمنة فور عودة الاتصال.",
                "cta_label_en": "Request School Demo",
                "cta_label_ar": "اطلب عرضاً لمدرستك",
                "cta_href": "/apply",
                "media_url": "/media/platform/landing/platform-campus-edge-panorama.jpg",
                "media_type": "PANORAMA_IMAGE",
                "focal_point": "50% 55%",
                "overlay_opacity": 0.50,
                "transition_override": "CURTAIN_WIPE",
            },
        ],
    }
    return validate_landing_motion_config(raw, scope="platform")


def build_default_tenant_landing_motion_config(
    tenant_slug: str,
    *,
    institution_sector: str = "PRIVATE",
    school_name_en: str | None = None,
    school_name_ar: str | None = None,
) -> dict[str, Any]:
    """Rich bilingual tenant default decks for future-academy-ye, sanaa-public-01, and any school."""
    slug = validate_tenant_slug_for_landing(tenant_slug)
    prefix = f"/media/{slug}/landing"

    if slug == "sanaa-public-01" or institution_sector.upper() == "PUBLIC":
        name_en = school_name_en or "Sanaa Public Secondary School 01"
        name_ar = school_name_ar or "مدرسة صنعاء الثانوية الحكومية 01"
        raw = {
            "presentation_mode": "HYBRID_SCROLL_DECK",
            "transition_preset": "MORPH_FADE",
            "panoramic_motion": {
                "enabled": True,
                "mode": "HORIZONTAL_PAN",
                "speed_seconds": 22,
                "auto_play": True,
                "interval_ms": 7000,
            },
            "slides": [
                {
                    "id": "public-campus-panorama",
                    "order": 0,
                    "badge_en": "Ministry-Aligned Public Education",
                    "badge_ar": "التعليم الحكومي المعتمد من الوزارة",
                    "title_en": f"{name_en} — National Secondary Excellence",
                    "title_ar": f"{name_ar} — التميز التعليمي لخدمة المجتمع",
                    "subtitle_en": "Free government textbook circulation, structured boys & girls sections, and continuous campus-edge attendance resilience.",
                    "subtitle_ar": "توزيع الكتب المدرسية المجانية، شعب دراسية منظمة للبنين والبنات، ومتابعة يومية دقيقة للحضور والانضباط.",
                    "cta_label_en": "Student Registration",
                    "cta_label_ar": "تسجيل الطلاب الجدد",
                    "cta_href": "/apply",
                    "media_url": f"{prefix}/campus-panorama.jpg",
                    "media_type": "PANORAMA_IMAGE",
                    "focal_point": "50% 45%",
                    "overlay_opacity": 0.54,
                    "transition_override": None,
                },
                {
                    "id": "public-academic-excellence",
                    "order": 1,
                    "badge_en": "National Curriculum & Science Labs",
                    "badge_ar": "المنهج الوطني والمختبرات العلمية",
                    "title_en": "Verified Digital Transcripts & Ministerial Exam Readiness",
                    "title_ar": "كشوف درجات رقمية موثّقة وتأهيل لاختبارات الشهادة العامة",
                    "subtitle_en": "QR-signed official transcripts, structured remedial coaching, and continuous laboratory practical assessments.",
                    "subtitle_ar": "شهادات وكشوف درجات موثقة برمز QR وتدريب منهجي مستمر لاختبارات الشهادة الثانوية العامة.",
                    "cta_label_en": "Parent & Student Portal",
                    "cta_label_ar": "بوابة ولي الأمر والطالب",
                    "cta_href": "/login",
                    "media_url": f"{prefix}/science-labs.jpg",
                    "media_type": "PANORAMA_IMAGE",
                    "focal_point": "50% 50%",
                    "overlay_opacity": 0.52,
                    "transition_override": "SLIDE_PUSH",
                },
                {
                    "id": "public-student-life",
                    "order": 2,
                    "badge_en": "Central Library & Student Guidance",
                    "badge_ar": "المكتبة المركزية والإرشاد الطلابي",
                    "title_en": "Empowering Every Student with Guidance & Library Access",
                    "title_ar": "بيئة تربوية شاملة تجمع المعرفة والإرشاد الأكاديمي",
                    "subtitle_en": "Digital textbook lending, academic advising, and direct WhatsApp & SMS family alerts without extra fees.",
                    "subtitle_ar": "إعارة رقمية للكتب الدراسية وإرشاد تربوي وتواصل مباشر مع الأسرة عبر الإشعارات الفورية.",
                    "cta_label_en": "Open School Portal",
                    "cta_label_ar": "دخول البوابة المدرسية",
                    "cta_href": "/login",
                    "media_url": f"{prefix}/library-hall.jpg",
                    "media_type": "PANORAMA_IMAGE",
                    "focal_point": "50% 50%",
                    "overlay_opacity": 0.50,
                    "transition_override": "CURTAIN_WIPE",
                },
            ],
        }
        return validate_landing_motion_config(raw, scope="tenant", tenant_slug=slug)

    name_en = school_name_en or (
        "Future Academy International" if slug == "future-academy-ye" else slug.replace("-", " ").title()
    )
    name_ar = school_name_ar or (
        "أكاديمية المستقبل الدولية" if slug == "future-academy-ye" else f"مدرسة {slug}"
    )

    raw = {
        "presentation_mode": "HYBRID_SCROLL_DECK",
        "transition_preset": "ZOOM_PANORAMA",
        "panoramic_motion": {
            "enabled": True,
            "mode": "KEN_BURNS",
            "speed_seconds": 18,
            "auto_play": True,
            "interval_ms": 6500,
        },
        "slides": [
            {
                "id": "campus-panorama",
                "order": 0,
                "badge_en": "Bilingual Accredited Campus · 2026–2027",
                "badge_ar": "حرم تعليمي معتمد ثنائي اللغة · 2026–2027",
                "title_en": f"{name_en} — Shaping Confident Bilingual Leaders",
                "title_ar": f"{name_ar} — نصنع قادة المستقبل بتعليم ثنائي اللغة",
                "subtitle_en": "Sunlit modern campuses from KG-1 through Grade 12 with separated boys & girls wings, live parent updates, and digital safety.",
                "subtitle_ar": "حرم مدرسي حديث من التمهيدي حتى الثانوية بشعب منفصلة للبنين والبنات ومتابعة لحظية لأولياء الأمور.",
                "cta_label_en": "Start Online Admission",
                "cta_label_ar": "ابدأ طلب القبول الإلكتروني",
                "cta_href": "/apply",
                "media_url": f"{prefix}/campus-panorama.jpg",
                "media_type": "PANORAMA_IMAGE",
                "focal_point": "50% 45%",
                "overlay_opacity": 0.52,
                "transition_override": None,
            },
            {
                "id": "academic-excellence",
                "order": 1,
                "badge_en": "STEM, Robotics & Applied Sciences",
                "badge_ar": "العلوم والتقنية والروبوتيك (STEM)",
                "title_en": "Hands-On Discovery Labs & International Curricula",
                "title_ar": "مختبرات تطبيقية حديثة ومناهج علمية معتمدة دولياً",
                "subtitle_en": "Specialist STEM educators, interactive robotics stations, and instant bilingual QR-verified term report cards.",
                "subtitle_ar": "معلمون متخصصون ومختبرات روبوتيك وعلوم تطبيقية مع إصدار فوري لكشوف الدرجات المعتمدة ثنائية اللغة.",
                "cta_label_en": "Explore Admissions",
                "cta_label_ar": "استكشف القبول والتسجيل",
                "cta_href": "/apply",
                "media_url": f"{prefix}/stem-lab.jpg",
                "media_type": "PANORAMA_IMAGE",
                "focal_point": "50% 50%",
                "overlay_opacity": 0.50,
                "transition_override": "SLIDE_PUSH",
            },
            {
                "id": "admissions-cta",
                "order": 2,
                "badge_en": "Online Admissions Open",
                "badge_ar": "القبول الإلكتروني مفتوح الآن",
                "title_en": "Apply Online in 3 Steps & Track Your Seat Live",
                "title_ar": "قدّم طلب الالتحاق في 3 خطوات وتابع حالة القبول مباشرة",
                "subtitle_en": "Submit family details, upload records securely, and receive an instant reference code tracked by our registrar team.",
                "subtitle_ar": "أدخل بيانات الطالب وارفع المستندات بأمان واحصل على رقم مرجعي فوري للمتابعة مع مكتب التسجيل.",
                "cta_label_en": "Apply Now",
                "cta_label_ar": "قدّم طلب الالتحاق الآن",
                "cta_href": "/apply",
                "media_url": f"{prefix}/admissions-welcome.jpg",
                "media_type": "PANORAMA_IMAGE",
                "focal_point": "50% 40%",
                "overlay_opacity": 0.54,
                "transition_override": "CUBE_3D",
            },
            {
                "id": "student-life",
                "order": 3,
                "badge_en": "Library, Humanities & Family Portal",
                "badge_ar": "المكتبة والحياة الطلابية وبوابة الأسرة",
                "title_en": "Vibrant Research Library & Seamless Parent Connection",
                "title_ar": "مكتبة بحثية ثرية وتواصل متكامل مع أولياء الأمور",
                "subtitle_en": "Thousands of Arabic and English volumes, transparent installment schedules, and real-time attendance & classroom progress.",
                "subtitle_ar": "آلاف العناوين العربية والإنجليزية وجدولة شفافة للأقساط الدراسية ومتابعة يومية للحضور والواجبات.",
                "cta_label_en": "Staff & Parent Portal",
                "cta_label_ar": "دخول بوابة الأسرة والكادر",
                "cta_href": "/login",
                "media_url": f"{prefix}/library-hall.jpg",
                "media_type": "PANORAMA_IMAGE",
                "focal_point": "50% 50%",
                "overlay_opacity": 0.50,
                "transition_override": "CURTAIN_WIPE",
            },
        ],
    }
    return validate_landing_motion_config(raw, scope="tenant", tenant_slug=slug)
