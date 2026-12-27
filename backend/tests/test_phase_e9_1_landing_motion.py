"""Phase E9.1 Unit Tests — CMS PowerPoint-Style Slide Deck & Panoramic Motion Configuration.

Covers:
  1. Single-head Alembic migrations:
     - alembic_control: 0003_platform_branding_and_profiles -> 0004_platform_landing_motion
     - alembic_tenant:  0014_enterprise_approval_engine   -> 0015_tenant_landing_motion
  2. Platform vs. Tenant /media/*/landing/ path confinement & cross-scope blocking,
     directory traversal defense, and binary magic-byte validation (PNG/JPG/WebP/MP4/WebM).
  3. JSONB schema validation (presentation_mode, transition_preset, panoramic_motion,
     slides[], duplicate slide IDs, bounds, and rejecting unsafe cta_href schemes like
     javascript:, vbscript:, data:, protocol-relative //evil.com).
  4. RBAC & router contracts (require_platform_super_admin on platform PATCH/media,
     require_permission("admin.cms.write") on tenant PATCH/media, Cache-Control on GETs,
     audit_logs / platform_audit_logs recording).
  5. Public host-scoped resolution & rich bilingual default decks for School Education Cloud,
     future-academy-ye, and sanaa-public-01.
"""
from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.modules.admin_cms.landing_motion_schema import (  # noqa: E402
    assert_confined_landing_media_url,
    build_default_platform_landing_motion_config,
    build_default_tenant_landing_motion_config,
    resolve_landing_motion_scope_for_host,
    store_confined_landing_media_asset,
    validate_landing_motion_config,
    validate_safe_cta_href,
)


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        rev: str | None = None
        down: str | None = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "revision":
                        rev = ast.literal_eval(node.value)
                    elif isinstance(target, ast.Name) and target.id == "down_revision":
                        down = ast.literal_eval(node.value)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id == "revision" and node.value is not None:
                    rev = ast.literal_eval(node.value)
                elif node.target.id == "down_revision" and node.value is not None:
                    down = ast.literal_eval(node.value)
        if rev:
            revs[str(rev)] = str(down) if down is not None else None
    referenced = {d for d in revs.values() if d is not None}
    heads = [r for r in revs if r not in referenced]
    return heads, revs


class TestPhaseE91MigrationsAndContracts(unittest.TestCase):
    def test_single_head_control_and_tenant_migrations(self) -> None:
        ctrl_heads, ctrl_revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_control" / "versions")
        self.assertEqual(len(ctrl_heads), 1, f"Expected single control Alembic head, found: {ctrl_heads}")
        self.assertIn("0004_platform_landing_motion", ctrl_revs)
        self.assertEqual(
            ctrl_revs["0004_platform_landing_motion"],
            "0003_platform_branding_and_profiles",
        )

        tenant_heads, tenant_revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(tenant_heads), 1, f"Expected single tenant Alembic head, found: {tenant_heads}")
        self.assertIn("0015_tenant_landing_motion", tenant_revs)
        self.assertEqual(
            tenant_revs["0015_tenant_landing_motion"],
            "0014_enterprise_approval_engine",
        )

        ctrl_src = (
            BACKEND_ROOT / "alembic_control" / "versions" / "0004_platform_landing_motion.py"
        ).read_text(encoding="utf-8")
        self.assertIn("landing_motion_config", ctrl_src)
        self.assertIn("platform_branding", ctrl_src)
        self.assertIn("chk_platform_landing_motion_is_object", ctrl_src)

        tenant_src = (
            BACKEND_ROOT / "alembic_tenant" / "versions" / "0015_tenant_landing_motion.py"
        ).read_text(encoding="utf-8")
        self.assertIn("school_landing_pages", tenant_src)
        self.assertIn("landing_motion_config", tenant_src)
        self.assertIn("trg_audit_school_landing_pages", tenant_src)

    def test_router_rbac_caching_and_audit_contracts(self) -> None:
        router_src = (
            BACKEND_ROOT / "app" / "modules" / "admin_cms" / "landing_motion_router.py"
        ).read_text(encoding="utf-8")
        for required_token in (
            "/api/v1/platform/landing-motion",
            "/api/v1/super-admin/platform-landing-motion",
            "/api/v1/super-admin/platform-landing-motion/media",
            "/api/v1/public/cms/landing-motion",
            "/api/v1/cms/landing-motion",
            "/api/v1/cms/landing-motion/media",
            "require_platform_super_admin",
            'require_permission("admin.cms.write")',
            'response.headers["Cache-Control"]',
            "INSERT INTO platform_audit_logs",
            "INSERT INTO audit_logs",
        ):
            self.assertIn(required_token, router_src)

        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("app.include_router(landing_motion_router)", main_src)


class TestPhaseE91SecurityAndSchema(unittest.TestCase):
    def test_unsafe_cta_href_schemes_rejected(self) -> None:
        for safe in ("/apply", "/login", "/super-admin", "#admissions", "https://edu-ye.online/demo", None, ""):
            res = validate_safe_cta_href(safe)
            if not safe:
                self.assertIsNone(res)
            else:
                self.assertEqual(res, safe)

        for unsafe in (
            "javascript:alert(1)",
            "JAVASCRIPT:alert(document.cookie)",
            "j a v a s c r i p t:alert(1)",
            "vbscript:msgbox(1)",
            "data:text/html,<script>alert(1)</script>",
            "file:///etc/passwd",
            "//evil.example.com/phish",
            "/apply\r\nSet-Cookie: a=b",
            "ftp://files.example.com/x",
        ):
            with self.assertRaises(ValueError, msg=f"Should have rejected unsafe cta_href: {unsafe}"):
                validate_safe_cta_href(unsafe)

    def test_platform_vs_tenant_media_confinement(self) -> None:
        # Platform valid
        self.assertEqual(
            assert_confined_landing_media_url(
                "/media/platform/landing/hero-slide.jpg",
                scope="platform",
            ),
            "/media/platform/landing/hero-slide.jpg",
        )
        # Tenant cannot use platform path
        with self.assertRaises(ValueError):
            assert_confined_landing_media_url(
                "/media/platform/landing/hero-slide.jpg",
                scope="tenant",
                tenant_slug="future-academy-ye",
            )
        # Platform cannot use tenant path
        with self.assertRaises(ValueError):
            assert_confined_landing_media_url(
                "/media/future-academy-ye/landing/hero-slide.jpg",
                scope="platform",
            )
        # Tenant A cannot reference Tenant B media
        with self.assertRaises(ValueError):
            assert_confined_landing_media_url(
                "/media/sanaa-public-01/landing/campus.jpg",
                scope="tenant",
                tenant_slug="future-academy-ye",
            )
        # Traversal & SVG blocked in landing media
        for bad in (
            "/media/platform/landing/../branding/logo.png",
            "/media/platform/landing/sub/slide.jpg",
            "/media/platform/landing/xss.svg",
            "https://evil.example.com/banner.jpg",
        ):
            with self.assertRaises(ValueError):
                assert_confined_landing_media_url(bad, scope="platform")

    def test_confined_media_upload_magic_bytes_and_storage(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)

            # Valid PNG -> platform landing
            png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
            stored_platform = store_confined_landing_media_asset(
                raw_bytes=png_bytes,
                original_filename="campus-hero.png",
                scope="platform",
                media_root=root,
            )
            self.assertTrue(stored_platform["public_url"].startswith("/media/platform/landing/"))
            self.assertEqual(stored_platform["media_type"], "PANORAMA_IMAGE")
            self.assertTrue((root / "platform" / "landing" / stored_platform["stored_filename"]).exists())

            # Valid MP4 loop -> tenant landing
            mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
            stored_tenant = store_confined_landing_media_asset(
                raw_bytes=mp4_bytes,
                original_filename="aerial-loop.mp4",
                scope="tenant",
                tenant_slug="future-academy-ye",
                media_root=root,
            )
            self.assertTrue(stored_tenant["public_url"].startswith("/media/future-academy-ye/landing/"))
            self.assertEqual(stored_tenant["media_type"], "VIDEO_LOOP")
            self.assertTrue(
                (root / "future-academy-ye" / "landing" / stored_tenant["stored_filename"]).exists()
            )

            # Valid WebM loop -> tenant landing
            webm_bytes = b"\x1a\x45\xdf\xa3" + b"\x00" * 64
            stored_webm = store_confined_landing_media_asset(
                raw_bytes=webm_bytes,
                original_filename="tour.webm",
                scope="tenant",
                tenant_slug="sanaa-public-01",
                media_root=root,
            )
            self.assertEqual(stored_webm["media_type"], "VIDEO_LOOP")

            # Spoofed extension (HTML pretending to be JPG) rejected
            with self.assertRaises(ValueError):
                store_confined_landing_media_asset(
                    raw_bytes=b"<html><script>alert(1)</script></html>",
                    original_filename="fake.jpg",
                    scope="platform",
                    media_root=root,
                )

            # Reserved slug 'platform' rejected for tenant upload
            with self.assertRaises(ValueError):
                store_confined_landing_media_asset(
                    raw_bytes=png_bytes,
                    original_filename="spoof.png",
                    scope="tenant",
                    tenant_slug="platform",
                    media_root=root,
                )

    def test_full_jsonb_config_validation_and_defaults(self) -> None:
        platform_deck = build_default_platform_landing_motion_config()
        self.assertEqual(len(platform_deck["slides"]), 4)
        self.assertTrue(
            all(s["media_url"].startswith("/media/platform/landing/") for s in platform_deck["slides"])
        )

        future = build_default_tenant_landing_motion_config(
            "future-academy-ye",
            institution_sector="PRIVATE",
        )
        self.assertEqual(len(future["slides"]), 4)
        self.assertTrue(
            all(s["media_url"].startswith("/media/future-academy-ye/landing/") for s in future["slides"])
        )

        public_school = build_default_tenant_landing_motion_config(
            "sanaa-public-01",
            institution_sector="PUBLIC",
        )
        self.assertEqual(len(public_school["slides"]), 3)
        self.assertTrue(
            all(s["media_url"].startswith("/media/sanaa-public-01/landing/") for s in public_school["slides"])
        )
        self.assertNotIn("tuition", str(public_school).lower())

        # Reject invalid cta_href inside full JSONB payload
        bad_payload = build_default_platform_landing_motion_config()
        bad_payload["slides"][0]["cta_href"] = "javascript:alert('xss')"
        with self.assertRaises(ValueError):
            validate_landing_motion_config(bad_payload, scope="platform")

        # Reject duplicate slide IDs
        dup_payload = build_default_platform_landing_motion_config()
        dup_payload["slides"][1]["id"] = dup_payload["slides"][0]["id"]
        with self.assertRaises(ValueError):
            validate_landing_motion_config(dup_payload, scope="platform")

    def test_public_host_scoped_resolution(self) -> None:
        root_scope = resolve_landing_motion_scope_for_host("edu-ye.online")
        self.assertEqual(root_scope["scope"], "platform")
        self.assertEqual(root_scope["endpoint"], "/api/v1/platform/landing-motion")
        self.assertEqual(root_scope["media_prefix"], "/media/platform/landing/")

        www_scope = resolve_landing_motion_scope_for_host("www.edu-ye.online")
        self.assertEqual(www_scope["scope"], "platform")

        sub_scope = resolve_landing_motion_scope_for_host("future-academy-ye.edu-ye.online")
        self.assertEqual(sub_scope["scope"], "tenant")
        self.assertEqual(sub_scope["tenant_slug"], "future-academy-ye")
        self.assertEqual(sub_scope["media_prefix"], "/media/future-academy-ye/landing/")

        custom_scope = resolve_landing_motion_scope_for_host("portal.futureacademy.edu.ye")
        self.assertEqual(custom_scope["scope"], "tenant")
        self.assertEqual(custom_scope["custom_domain"], "portal.futureacademy.edu.ye")

    def test_seed_tenant_media_assets_creates_confined_logo_favicon_and_slides(self) -> None:
        from seed_tenant import build_default_tenant_branding_config, seed_tenant_media_assets

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seeded = seed_tenant_media_assets(
                "alwaha",
                institution_sector="PRIVATE",
                media_root=root,
            )
            self.assertEqual(seeded["logo_light_url"], "/media/alwaha/branding/default-school-logo.svg")
            self.assertEqual(seeded["favicon_url"], "/media/alwaha/branding/default-favicon.svg")
            self.assertEqual(seeded["favicon_ico_url"], "/media/alwaha/branding/favicon.ico")
            self.assertEqual(seeded["favicon_png_url"], "/media/alwaha/branding/favicon-32x32.png")
            self.assertEqual(seeded["apple_touch_icon_url"], "/media/alwaha/branding/apple-touch-icon.png")
            self.assertEqual(seeded["og_image_url"], "/media/alwaha/branding/og-image.jpg")
            for brand_asset in (
                "default-school-logo.svg",
                "default-favicon.svg",
                "favicon.ico",
                "favicon-32x32.png",
                "apple-touch-icon.png",
                "og-image.jpg",
            ):
                asset_path = root / "alwaha" / "branding" / brand_asset
                self.assertTrue(asset_path.is_file(), f"Missing seeded branding asset: {brand_asset}")
                self.assertGreater(asset_path.stat().st_size, 0)
            self.assertLess((root / "alwaha" / "branding" / "og-image.jpg").stat().st_size, 300 * 1024)
            for slide_name in (
                "campus-panorama.jpg",
                "stem-lab.jpg",
                "admissions-welcome.jpg",
                "library-hall.jpg",
            ):
                slide_path = root / "alwaha" / "landing" / slide_name
                self.assertTrue(slide_path.is_file(), f"Missing seeded slide: {slide_name}")
                self.assertGreater(slide_path.stat().st_size, 0)

            cfg = build_default_tenant_branding_config(
                name_en="Al-Waha International School",
                name_ar="مدارس الواحة الدولية",
                tenant_slug="alwaha",
            )
            self.assertEqual(cfg["brand_name_en"], "Al-Waha International School")
            self.assertEqual(cfg["brand_name_ar"], "مدارس الواحة الدولية")
            self.assertEqual(cfg["logo_light_url"], "/media/alwaha/branding/default-school-logo.svg")
            self.assertEqual(cfg["favicon_url"], "/media/alwaha/branding/default-favicon.svg")
            self.assertEqual(cfg["apple_touch_icon_url"], "/media/alwaha/branding/apple-touch-icon.png")
            self.assertEqual(cfg["og_image_url"], "/media/alwaha/branding/og-image.jpg")

            with self.assertRaises(ValueError):
                seed_tenant_media_assets("../escape", media_root=root)


if __name__ == "__main__":
    unittest.main()
