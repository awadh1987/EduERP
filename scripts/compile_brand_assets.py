#!/usr/bin/env python3
"""Deterministic Multi-Platform Brand Asset Compiler for EduCloud ERP (Phase P9).

Ingests:
  - branding_masters/eduerp-logo-crest.png  (Royal-Indigo Academic Crest)
  - branding_masters/eduerp-app-icon.jpg    (Full-bleed Royal-Indigo Square App Badge)

Compiles ALL targets idempotently across:
  1. Next.js Web & PWA (`frontend/public/favicon.ico`, `frontend/public/brand/*`,
     `frontend/public/assets/*`, and platform media fallback under `MEDIA_ROOT/platform/branding/`).
  2. Flutter Android `.apk` (`mobile_app/android/app/src/main/res/mipmap-*`,
     adaptive launcher icons `mipmap-anydpi-v26/*`, `drawable/ic_launcher_foreground.png`,
     `values/colors.xml`, `values/strings.xml`, `values-ar/strings.xml`, and `mobile_app/assets/branding/*`).
  3. Electron Windows `.exe` & Inno Setup (`desktop_app/shell/assets/icon.ico` true 7-layer ICO,
     `icon.png`, `crest.png`).

Usage:
  /opt/school-erp/.venv/bin/python scripts/compile_brand_assets.py
"""
from __future__ import annotations

import os
import struct
import sys
from collections import deque
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
MASTERS_DIR = REPO_ROOT / "branding_masters"
FALLBACK_MASTERS_DIR = REPO_ROOT / "assets" / "branding_masters"
ROYAL_INDIGO_BG = (30, 27, 75, 255)  # #1E1B4B
ROYAL_INDIGO_HEX = "#1E1B4B"

try:
    RESAMPLE_LANCZOS = Image.Resampling.LANCZOS
except AttributeError:  # pragma: no cover - Pillow < 9
    RESAMPLE_LANCZOS = Image.LANCZOS  # type: ignore[attr-defined]


def _resolve_master(filename: str) -> Path:
    for base in (MASTERS_DIR, FALLBACK_MASTERS_DIR):
        candidate = base / filename
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"Master brand asset '{filename}' not found in {MASTERS_DIR} or {FALLBACK_MASTERS_DIR}"
    )


def _strip_outer_white_background(img: Image.Image, white_threshold: int = 244) -> Image.Image:
    """Flood-fills outer pure/near-white opaque background into transparent RGBA.

    Preserves internal white highlights crisp (only pixels connected to the image
    border are cleared, with gentle edge feathering on immediate neighbors).
    If the master image already has transparent corners, leaves pixel RGB intact.
    """
    rgba = img.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()
    if px is None:
        return rgba

    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    has_opaque_white_border = any(
        px[x, y][3] > 200
        and px[x, y][0] >= white_threshold
        and px[x, y][1] >= white_threshold
        and px[x, y][2] >= white_threshold
        for x, y in corners
    )
    if not has_opaque_white_border:
        return rgba

    visited = bytearray(w * h)
    queue: deque[tuple[int, int]] = deque()

    def _is_bg_white(r: int, g: int, b: int, a: int) -> bool:
        if a == 0:
            return True
        return r >= white_threshold and g >= white_threshold and b >= white_threshold

    for x in range(w):
        for y in (0, h - 1):
            r, g, b, a = px[x, y]
            if _is_bg_white(r, g, b, a):
                idx = y * w + x
                if not visited[idx]:
                    visited[idx] = 1
                    queue.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            r, g, b, a = px[x, y]
            if _is_bg_white(r, g, b, a):
                idx = y * w + x
                if not visited[idx]:
                    visited[idx] = 1
                    queue.append((x, y))

    edge_candidates: set[tuple[int, int]] = set()
    while queue:
        cx, cy = queue.popleft()
        px[cx, cy] = (0, 0, 0, 0)
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                nidx = ny * w + nx
                if not visited[nidx]:
                    r, g, b, a = px[nx, ny]
                    if _is_bg_white(r, g, b, a):
                        visited[nidx] = 1
                        queue.append((nx, ny))
                    elif r >= 220 and g >= 220 and b >= 220 and a > 0:
                        edge_candidates.add((nx, ny))

    # Gentle anti-alias feathering on immediate border fringe pixels
    for ex, ey in edge_candidates:
        r, g, b, a = px[ex, ey]
        lum = (r + g + b) // 3
        if lum >= 225:
            new_a = max(0, min(a, int(a * (255 - lum) / max(1, 255 - 220))))
            px[ex, ey] = (r, g, b, new_a)

    return rgba


def _prepare_centered_square_crest(crest_rgba: Image.Image, margin_ratio: float = 0.04) -> Image.Image:
    """Crops crest to its non-transparent bounding box and centers it on a square transparent canvas."""
    cleaned = _strip_outer_white_background(crest_rgba)
    bbox = cleaned.getbbox()
    if bbox:
        cleaned = cleaned.crop(bbox)
    cw, ch = cleaned.size
    side = max(cw, ch)
    pad = int(round(side * margin_ratio))
    canvas_side = side + 2 * pad
    canvas = Image.new("RGBA", (canvas_side, canvas_side), (0, 0, 0, 0))
    offset_x = (canvas_side - cw) // 2
    offset_y = (canvas_side - ch) // 2
    canvas.paste(cleaned, (offset_x, offset_y), cleaned)
    return canvas


def _prepare_square_badge(badge_img: Image.Image) -> Image.Image:
    """Center-crops the app badge to a crisp square RGBA image."""
    rgba = badge_img.convert("RGBA")
    w, h = rgba.size
    if w != h:
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        rgba = rgba.crop((left, top, left + side, top + side))
    return rgba


def _save_png(img: Image.Image, size: int, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    resized = img.resize((size, size), RESAMPLE_LANCZOS)
    resized.save(dest, format="PNG", optimize=True)


def _save_maskable_png(badge: Image.Image, size: int, safe_pad_ratio: float, dest: Path) -> None:
    """Creates an Android maskable icon with royal-indigo #1E1B4B safe-zone padding."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGBA", (size, size), ROYAL_INDIGO_BG)
    inner = int(round(size * (1.0 - 2.0 * safe_pad_ratio)))
    scaled = badge.resize((inner, inner), RESAMPLE_LANCZOS)
    offset = (size - inner) // 2
    canvas.paste(scaled, (offset, offset), scaled)
    canvas.save(dest, format="PNG", optimize=True)


def _save_multi_ico(badge: Image.Image, sizes: list[int], dest: Path) -> None:
    """Saves a true multi-resolution Windows/Browser ICO containing every requested dimension."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Build individual RGBA frames and write ICO explicitly with Pillow's append_images
    # so all requested layers (including 256x256 PNG-compressed layer) are guaranteed present.
    sorted_sizes = sorted(sizes)
    frames = [badge.resize((s, s), RESAMPLE_LANCZOS).convert("RGBA") for s in sorted_sizes]
    largest = frames[-1]
    largest.save(
        dest,
        format="ICO",
        sizes=[(s, s) for s in sorted_sizes],
        append_images=frames[:-1],
    )


def _inspect_ico_sizes(path: Path) -> list[tuple[int, int]]:
    data = path.read_bytes()
    if len(data) < 6 or data[:4] != b"\x00\x00\x01\x00":
        raise ValueError(f"Invalid ICO header in {path}")
    count = struct.unpack_from("<H", data, 4)[0]
    dims: list[tuple[int, int]] = []
    for i in range(count):
        off = 6 + i * 16
        w = data[off] or 256
        h = data[off + 1] or 256
        dims.append((w, h))
    return sorted(dims)


def _write_text_if_changed(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_text(encoding="utf-8") == content:
        return
    path.write_text(content, encoding="utf-8")


def compile_all_brand_assets() -> dict[str, Path]:
    crest_master_path = _resolve_master("eduerp-logo-crest.png")
    badge_master_path = _resolve_master("eduerp-app-icon.jpg")

    crest = _prepare_centered_square_crest(Image.open(crest_master_path), margin_ratio=0.04)
    badge = _prepare_square_badge(Image.open(badge_master_path))

    outputs: dict[str, Path] = {}

    # ------------------------------------------------------------------
    # 1. Next.js Web & PWA (`frontend/public/` & `frontend/public/brand/`)
    # ------------------------------------------------------------------
    pub_dir = REPO_ROOT / "frontend" / "public"
    brand_dir = pub_dir / "brand"
    assets_dir = pub_dir / "assets"

    # Remove any default Next.js placeholder icon files in frontend/src/app/
    app_dir = REPO_ROOT / "frontend" / "src" / "app"
    if os.getenv("CLEAN_APP_ICONS", "false").lower() == "true":
        for stale in (
            app_dir / "favicon.ico",
            app_dir / "icon.ico",
            app_dir / "icon.png",
            app_dir / "icon.svg",
        ):
            if stale.is_file():
                stale.unlink()

    _save_multi_ico(badge, [16, 32, 48], pub_dir / "favicon.ico")
    outputs["web_favicon_ico"] = pub_dir / "favicon.ico"

    _save_png(crest, 512, brand_dir / "eduerp-logo.png")
    outputs["web_logo_512"] = brand_dir / "eduerp-logo.png"

    _save_png(crest, 128, brand_dir / "eduerp-logo-128.png")
    outputs["web_logo_128"] = brand_dir / "eduerp-logo-128.png"

    _save_png(badge, 32, brand_dir / "favicon-32x32.png")
    outputs["web_favicon_32"] = brand_dir / "favicon-32x32.png"

    _save_png(badge, 180, brand_dir / "apple-touch-icon.png")
    outputs["web_apple_touch"] = brand_dir / "apple-touch-icon.png"

    _save_png(badge, 192, brand_dir / "icon-192.png")
    outputs["web_icon_192"] = brand_dir / "icon-192.png"

    _save_png(badge, 512, brand_dir / "icon-512.png")
    outputs["web_icon_512"] = brand_dir / "icon-512.png"

    _save_maskable_png(badge, 512, 0.12, brand_dir / "icon-maskable-512.png")
    outputs["web_icon_maskable_512"] = brand_dir / "icon-maskable-512.png"

    # Keep legacy frontend/public/assets/* fallback icons synchronized too
    _save_multi_ico(badge, [16, 32, 48], assets_dir / "favicon.ico")
    _save_png(badge, 32, assets_dir / "favicon-32x32.png")
    _save_png(badge, 180, assets_dir / "apple-touch-icon.png")

    # Sync live platform media directory if present on host (used by WeasyPrint & /media/platform/branding/*)
    media_root = Path(os.getenv("MEDIA_ROOT", str(REPO_ROOT / "media")))
    platform_media_dir = media_root / "platform" / "branding"
    if os.getenv("SYNC_PLATFORM_MEDIA", "false").lower() == "true":
        _save_multi_ico(badge, [16, 32, 48], platform_media_dir / "favicon.ico")
        _save_png(badge, 32, platform_media_dir / "favicon-32x32.png")
        _save_png(badge, 180, platform_media_dir / "apple-touch-icon.png")
        _save_png(badge, 192, platform_media_dir / "icon-192.png")
        _save_png(badge, 512, platform_media_dir / "icon-512.png")
        _save_maskable_png(badge, 512, 0.12, platform_media_dir / "icon-maskable-512.png")
        _save_png(crest, 512, platform_media_dir / "eduerp-logo.png")
        outputs["media_platform_logo"] = platform_media_dir / "eduerp-logo.png"

    # ------------------------------------------------------------------
    # 2. Flutter Android `.apk` Branding (`mobile_app/`)
    # ------------------------------------------------------------------
    android_res = REPO_ROOT / "mobile_app" / "android" / "app" / "src" / "main" / "res"
    mipmaps = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    for folder, size in mipmaps.items():
        dest = android_res / folder / "ic_launcher.png"
        _save_png(badge, size, dest)
        outputs[f"android_{folder}"] = dest

    # Adaptive icon foreground (432x432 transparent canvas with crest/icon centered inside 66% safe zone)
    fg_size = 432
    fg_inner = int(round(fg_size * 0.64))
    fg_canvas = Image.new("RGBA", (fg_size, fg_size), (0, 0, 0, 0))
    fg_scaled = crest.resize((fg_inner, fg_inner), RESAMPLE_LANCZOS)
    fg_offset = (fg_size - fg_inner) // 2
    fg_canvas.paste(fg_scaled, (fg_offset, fg_offset), fg_scaled)
    fg_dest = android_res / "drawable" / "ic_launcher_foreground.png"
    fg_dest.parent.mkdir(parents=True, exist_ok=True)
    fg_canvas.save(fg_dest, format="PNG", optimize=True)
    outputs["android_adaptive_fg"] = fg_dest

    adaptive_xml = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/ic_launcher_background" />
    <foreground android:drawable="@drawable/ic_launcher_foreground" />
</adaptive-icon>
"""
    _write_text_if_changed(android_res / "mipmap-anydpi-v26" / "ic_launcher.xml", adaptive_xml)
    _write_text_if_changed(android_res / "mipmap-anydpi-v26" / "ic_launcher_round.xml", adaptive_xml)
    outputs["android_adaptive_xml"] = android_res / "mipmap-anydpi-v26" / "ic_launcher.xml"

    colors_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="ic_launcher_background">{ROYAL_INDIGO_HEX}</color>
</resources>
"""
    _write_text_if_changed(android_res / "values" / "colors.xml", colors_xml)

    strings_en_xml = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">EduCloud ERP</string>
</resources>
"""
    _write_text_if_changed(android_res / "values" / "strings.xml", strings_en_xml)

    strings_ar_xml = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="app_name">سحابة التعليم المؤسسي</string>
</resources>
"""
    _write_text_if_changed(android_res / "values-ar" / "strings.xml", strings_ar_xml)

    # Mobile bundled branding assets
    mobile_brand_dir = REPO_ROOT / "mobile_app" / "assets" / "branding"
    _save_png(crest, 512, mobile_brand_dir / "eduerp_logo.png")
    _save_png(badge, 512, mobile_brand_dir / "eduerp_icon.png")
    outputs["mobile_eduerp_logo"] = mobile_brand_dir / "eduerp_logo.png"
    outputs["mobile_eduerp_icon"] = mobile_brand_dir / "eduerp_icon.png"

    # ------------------------------------------------------------------
    # 3. Electron Windows `.exe` & Installer Branding (`desktop_app/`)
    # ------------------------------------------------------------------
    desktop_assets = REPO_ROOT / "desktop_app" / "shell" / "assets"
    desktop_ico = desktop_assets / "icon.ico"
    _save_multi_ico(badge, [16, 24, 32, 48, 64, 128, 256], desktop_ico)
    outputs["desktop_icon_ico"] = desktop_ico

    _save_png(badge, 512, desktop_assets / "icon.png")
    outputs["desktop_icon_png"] = desktop_assets / "icon.png"

    _save_png(crest, 256, desktop_assets / "crest.png")
    outputs["desktop_crest_png"] = desktop_assets / "crest.png"

    # Verify ICO multi-layer integrity
    web_ico_sizes = _inspect_ico_sizes(pub_dir / "favicon.ico")
    win_ico_sizes = _inspect_ico_sizes(desktop_ico)
    print(f"[brand-assets] Compiled {len(outputs)} outputs successfully.")
    print(f"  Web favicon.ico layers:     {web_ico_sizes}")
    print(f"  Windows icon.ico layers:    {win_ico_sizes}")
    return outputs


if __name__ == "__main__":
    try:
        compile_all_brand_assets()
    except Exception as exc:
        print(f"[brand-assets] ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
