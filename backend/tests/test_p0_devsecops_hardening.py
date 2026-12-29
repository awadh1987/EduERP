"""P0 DevSecOps & Production Readiness Hardening Verification Suite.

Validates:
  1. Fail-fast production secret & flag validation (`validate_production_secrets`)
  2. HttpOnly JWT cookie support + CSRF origin/header guard (`verify_cookie_csrf`)
  3. RBAC `require_permission` enforcement & path confinement on backups, branding, and CMS routers
  4. Nginx `/media/` script execution block, `autoindex off`, and security headers
  5. Secret hygiene across runtime backend/frontend files (zero hardcoded DB passwords/keys)
  6. Safe dry-run pre-staging asset cleanup script presence & safety
"""
from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


class TestProductionSecretFailFast(unittest.TestCase):
    """Ensure production startup refuses weak, placeholder, or missing secrets and demo flags."""

    def _load_validator(self):
        # Parse and execute pure validator helpers without needing external DB/Redis drivers
        src = (BACKEND_ROOT / "app/core/tenancy.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        ns: dict[str, object] = {
            "settings": SimpleNamespace(
                APP_ENV="development",
                ALLOW_DEMO_LOGIN=False,
                TENANT_DB_ENCRYPTION_KEY="",
                PLATFORM_ADMIN_API_KEY="",
            )
        }
        keep_names = {
            "_PLACEHOLDER_PREFIXES",
            "_is_weak_or_placeholder_secret",
            "validate_production_secrets",
        }
        selected_nodes = [
            node
            for node in tree.body
            if (isinstance(node, ast.FunctionDef) and node.name in keep_names)
            or (
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id in keep_names for t in node.targets)
            )
        ]
        mod = ast.Module(body=selected_nodes, type_ignores=[])
        exec(compile(mod, "tenancy_validator", "exec"), ns)
        return ns["validate_production_secrets"]

    def test_development_env_allows_empty_secrets(self) -> None:
        validate = self._load_validator()
        self.assertEqual(validate({"APP_ENV": "development"}), [])

    def test_production_env_rejects_missing_and_placeholder_secrets(self) -> None:
        validate = self._load_validator()
        with self.assertRaises(RuntimeError) as ctx:
            validate(
                {
                    "APP_ENV": "production",
                    "JWT_SECRET_KEY": "CHANGE_ME_64_CHAR_RANDOM_JWT_SECRET",
                    "TENANT_DB_ENCRYPTION_KEY": "short",
                    "PLATFORM_ADMIN_API_KEY": "",
                    "PAYMENT_WEBHOOK_SECRET": "CHANGE_ME_PAYMENT_GATEWAY_HMAC_SECRET",
                    "ALLOW_DEMO_LOGIN": "true",
                    "CORS_ALLOWED_ORIGINS": "*",
                }
            )
        msg = str(ctx.exception)
        self.assertIn("JWT_SECRET_KEY", msg)
        self.assertIn("TENANT_DB_ENCRYPTION_KEY", msg)
        self.assertIn("PLATFORM_ADMIN_API_KEY", msg)
        self.assertIn("PAYMENT_WEBHOOK_SECRET", msg)
        self.assertIn("ALLOW_DEMO_LOGIN", msg)
        self.assertIn("CORS_ALLOWED_ORIGINS", msg)

    def test_production_env_accepts_strong_non_placeholder_secrets(self) -> None:
        validate = self._load_validator()
        result = validate(
            {
                "APP_ENV": "production",
                "JWT_SECRET_KEY": "a9f8c7d6e5b4a392817263544536271890abcdef12345678",
                "TENANT_DB_ENCRYPTION_KEY": "9182736455647382910a1b2c3d4e5f60718293a4b5c6d7e8",
                "PLATFORM_ADMIN_API_KEY": "pk_live_9876543210abcdef12345678",
                "PAYMENT_WEBHOOK_SECRET": "whsec_live_1234567890abcdef987654",
                "ALLOW_DEMO_LOGIN": "false",
                "CORS_ALLOWED_ORIGINS": "https://alnoor.erpdomain.com,https://erpdomain.com",
            }
        )
        self.assertEqual(result, [])

    def test_main_lifespan_invokes_validate_production_secrets(self) -> None:
        main_src = (BACKEND_ROOT / "app/main.py").read_text(encoding="utf-8")
        self.assertIn("validate_production_secrets()", main_src)


class TestCookieAuthAndCsrfHardening(unittest.TestCase):
    """Verify HttpOnly cookie issuance, CSRF checks, and frontend credential inclusion."""

    def test_auth_router_sets_and_clears_httponly_cookies(self) -> None:
        auth_src = (BACKEND_ROOT / "app/modules/auth/router.py").read_text(encoding="utf-8")
        self.assertIn("ACCESS_COOKIE_NAME", auth_src)
        self.assertIn("REFRESH_COOKIE_NAME", auth_src)
        self.assertIn("httponly=True", auth_src)
        self.assertIn('samesite="lax"', auth_src)
        self.assertIn("secure=secure_flag", auth_src)
        self.assertIn("_set_auth_cookies(", auth_src)
        self.assertIn("_clear_auth_cookies(", auth_src)
        self.assertIn("verify_cookie_csrf(request)", auth_src)

    def test_security_module_cookie_csrf_logic(self) -> None:
        sec_src = (BACKEND_ROOT / "app/core/security.py").read_text(encoding="utf-8")
        self.assertIn("def verify_cookie_csrf(", sec_src)
        self.assertIn("request.cookies.get(ACCESS_COOKIE_NAME)", sec_src)

        # Execute pure verify_cookie_csrf function with synthetic Request objects
        tree = ast.parse(sec_src)

        class DummyHTTPException(Exception):
            def __init__(self, status_code: int, detail: str):
                super().__init__(detail)
                self.status_code = status_code
                self.detail = detail

        from urllib.parse import urlparse
        import os

        ns: dict[str, object] = {
            "urlparse": urlparse,
            "os": os,
            "HTTPException": DummyHTTPException,
            "status": SimpleNamespace(HTTP_403_FORBIDDEN=403),
            "_STATE_CHANGING_METHODS": frozenset({"POST", "PUT", "PATCH", "DELETE"}),
            "Request": object,
        }
        fn_node = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "verify_cookie_csrf"
        )
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), "csrf_check", "exec"), ns)
        verify_cookie_csrf = ns["verify_cookie_csrf"]

        # GET requests bypass CSRF check
        verify_cookie_csrf(SimpleNamespace(method="GET", headers={}))

        # Same-origin POST succeeds
        verify_cookie_csrf(
            SimpleNamespace(
                method="POST",
                headers={"Host": "school.erpdomain.com", "Origin": "https://school.erpdomain.com"},
            )
        )

        # Explicit X-Requested-With header succeeds when Origin omitted
        verify_cookie_csrf(
            SimpleNamespace(
                method="POST",
                headers={"Host": "school.erpdomain.com", "X-Requested-With": "school-erp-web"},
            )
        )

        # Cross-origin POST is rejected with 403
        with self.assertRaises(DummyHTTPException) as bad_origin:
            verify_cookie_csrf(
                SimpleNamespace(
                    method="POST",
                    headers={"Host": "school.erpdomain.com", "Origin": "https://evil.example"},
                )
            )
        self.assertEqual(bad_origin.exception.status_code, 403)

        # Missing Origin, Referer, and X-Requested-With is rejected with 403
        with self.assertRaises(DummyHTTPException) as missing_hdrs:
            verify_cookie_csrf(SimpleNamespace(method="DELETE", headers={"Host": "school.erpdomain.com"}))
        self.assertEqual(missing_hdrs.exception.status_code, 403)

    def test_frontend_api_client_includes_credentials_and_csrf_header(self) -> None:
        api_ts = (REPO_ROOT / "frontend/src/lib/api.ts").read_text(encoding="utf-8")
        self.assertIn('credentials: rest.credentials ?? "include"', api_ts)
        self.assertIn('"X-Requested-With"', api_ts)


class TestProtectedRouteRbacAndPathConfinement(unittest.TestCase):
    """Ensure backup, branding, and CMS mutation routes enforce RBAC and path confinement."""

    def test_backup_router_enforces_rbac_and_path_confinement(self) -> None:
        src = (BACKEND_ROOT / "app/modules/backups/backup_router.py").read_text(encoding="utf-8")
        self.assertIn('require_permission("admin.backups.read")', src)
        self.assertIn('require_permission("admin.backups.write")', src)
        self.assertIn(".is_relative_to(", src)

    def test_branding_router_enforces_rbac_and_path_confinement(self) -> None:
        src = (BACKEND_ROOT / "app/modules/branding/branding_router.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(src.count('require_permission("admin.branding.write")'), 3)
        self.assertIn(".is_relative_to(", src)

    def test_cms_router_enforces_rbac_extension_allowlist_and_key_guard(self) -> None:
        src = (BACKEND_ROOT / "app/modules/admin_cms/super_admin_and_cms_router.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('require_permission("admin.cms.write")', src)
        self.assertIn('require_permission("admin.cms.read")', src)
        self.assertIn("ALLOWED_MEDIA_EXTENSIONS", src)
        self.assertIn(".is_relative_to(", src)
        self.assertIn('expected.upper().startswith("CHANGE_ME")', src)


class TestNginxMediaAndSecretHygiene(unittest.TestCase):
    """Verify Nginx /media/ script blocking, headers, and zero hardcoded secrets in runtime code."""

    def test_nginx_blocks_media_scripts_and_directory_listing(self) -> None:
        conf = (REPO_ROOT / "deploy/nginx/default.conf").read_text(encoding="utf-8")
        self.assertIn("autoindex off;", conf)
        self.assertIn("server_tokens off;", conf)
        self.assertIn('X-Content-Type-Options "nosniff"', conf)
        self.assertIn("Strict-Transport-Security", conf)
        self.assertIn("sandbox;", conf)
        self.assertRegex(conf, r"location\s+~\*\s+\^/media/\.\*\\\.\(php\|")
        self.assertIn("return 403;", conf)

    def test_env_example_defaults_to_production_safe_flags(self) -> None:
        env_example = (BACKEND_ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("APP_ENV=production", env_example)
        self.assertIn("ALLOW_DEMO_LOGIN=false", env_example)
        self.assertIn("COOKIE_SECURE=true", env_example)

    def test_no_hardcoded_db_passwords_in_runtime_backend_or_frontend(self) -> None:
        uri_with_password_re = re.compile(r"postgresql(?:\+\w+)?://[^:/\s]+:[^@\s$]+@")
        offenders: list[str] = []
        for folder in (BACKEND_ROOT / "app", REPO_ROOT / "frontend/src"):
            for path in folder.rglob("*"):
                if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx"}:
                    continue
                content = path.read_text(encoding="utf-8", errors="ignore")
                # Ignore the single centralized URL-encoded URI builder using runtime params
                if path == BACKEND_ROOT / "app/core/tenancy.py":
                    content = re.sub(
                        r"def build_tenant_db_uri\(.*?(?=\n(?:def |async def |class |\Z))",
                        "",
                        content,
                        flags=re.DOTALL,
                    )
                if uri_with_password_re.search(content):
                    offenders.append(str(path.relative_to(REPO_ROOT)))
        self.assertEqual(offenders, [], f"Hardcoded DB credentials found in: {offenders}")

    def test_cleanup_script_and_packaging_guide_exist(self) -> None:
        script = REPO_ROOT / "deploy/cleanup_staging_assets.sh"
        guide = REPO_ROOT / "docs/REPO_PACKAGING_AND_CLEANUP_GUIDE.md"
        self.assertTrue(script.exists())
        self.assertTrue(guide.exists())
        script_text = script.read_text(encoding="utf-8")
        self.assertIn("APPLY=false", script_text)
        self.assertIn("public/assets/aistudio", script_text)
        self.assertIn(".tempmediaStorage", script_text)


if __name__ == "__main__":
    unittest.main()
