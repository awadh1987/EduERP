"""Unit & Integration Tests for Bilingual Password Policy & Super-Admin User Management."""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import patch

import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.admin_cms import super_admin_and_cms_router as sa_mod
from app.modules.auth.password_policy import (
    DEFAULT_PASSWORD_MIN_LENGTH,
    PLATFORM_ADMIN_PASSWORD_MIN_LENGTH,
    evaluate_password_rules,
    resolve_password_locale,
    validate_strong_password,
)


class _FakeResult:
    def __init__(self, *, first_row: Any = None, one_row: Any = None) -> None:
        self._first = first_row
        self._one = one_row

    def first(self) -> Any:
        return self._first

    def mappings(self) -> "_FakeResult":
        return self

    def one(self) -> Any:
        return self._one


class _FakeControlSession:
    def __init__(self, *, email_exists: bool = False, updated_row: dict[str, Any] | None = None) -> None:
        self.email_exists = email_exists
        self.updated_row = updated_row
        self.executed_sql: list[str] = []
        self.committed = False

    async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        sql = str(statement)
        self.executed_sql.append(sql)
        if "SELECT 1 FROM platform_users" in sql:
            return _FakeResult(first_row=(1,) if self.email_exists else None)
        if "INSERT INTO platform_users" in sql:
            assert params is not None
            return _FakeResult(
                one_row={
                    "id": str(uuid.uuid4()),
                    "email": params["em"],
                    "phone": params["ph"],
                    "full_name_en": params["fen"],
                    "full_name_ar": params["far"],
                    "platform_role": params["role"],
                    "is_active": True,
                    "created_at": "2026-12-28T00:00:00+00:00",
                }
            )
        if "UPDATE platform_users" in sql:
            return _FakeResult(first_row=self.updated_row)
        return _FakeResult()

    async def commit(self) -> None:
        self.committed = True


class TestBilingualPasswordPolicyUnit(unittest.TestCase):
    def test_resolve_password_locale_variants(self) -> None:
        self.assertEqual(resolve_password_locale("ar-YE,ar;q=0.9,en;q=0.8"), "ar")
        self.assertEqual(resolve_password_locale("en-US,en;q=0.9"), "en")
        self.assertEqual(resolve_password_locale("en-US", locale="ar"), "ar")
        self.assertEqual(resolve_password_locale(None, locale=None, default="en"), "en")

    def test_evaluate_password_rules_10_chars(self) -> None:
        weak = evaluate_password_rules("short1!", min_length=PLATFORM_ADMIN_PASSWORD_MIN_LENGTH)
        self.assertFalse(weak["min_length"])
        self.assertFalse(weak["has_upper"])
        self.assertTrue(weak["has_lower"])
        self.assertTrue(weak["has_digit"])
        self.assertTrue(weak["has_symbol"])

        strong = evaluate_password_rules("Sanaa@2026#Admin", min_length=PLATFORM_ADMIN_PASSWORD_MIN_LENGTH)
        self.assertTrue(all(strong.values()))

    def test_arabic_and_english_messages_for_every_rule(self) -> None:
        self.assertEqual(DEFAULT_PASSWORD_MIN_LENGTH, 8)
        self.assertEqual(PLATFORM_ADMIN_PASSWORD_MIN_LENGTH, 10)

        cases = [
            ("Abc123!xy", "10 أحرف", "at least 10 characters"),
            ("lowercase123!", "حرف إنجليزي كبير", "uppercase letter"),
            ("UPPERCASE123!", "حرف إنجليزي صغير", "lowercase letter"),
            ("NoDigitsHere!!", "رقم واحد", "one digit"),
            ("NoSymbolsHere12", "رمز خاص", "special symbol"),
            ("password123", "شائعة", "too common"),
        ]
        for pwd, expected_ar, expected_en in cases:
            with self.assertRaises(ValueError) as ar_ctx:
                validate_strong_password(pwd, locale="ar", min_length=PLATFORM_ADMIN_PASSWORD_MIN_LENGTH)
            self.assertIn(expected_ar, str(ar_ctx.exception))

            with self.assertRaises(ValueError) as en_ctx:
                validate_strong_password(pwd, locale="en", min_length=PLATFORM_ADMIN_PASSWORD_MIN_LENGTH)
            self.assertIn(expected_en, str(en_ctx.exception))

        # Strong 10+ password passes in both locales
        validate_strong_password("Sanaa@2026#Admin", locale="ar", min_length=PLATFORM_ADMIN_PASSWORD_MIN_LENGTH)
        validate_strong_password("Sanaa@2026#Admin", locale="en", min_length=PLATFORM_ADMIN_PASSWORD_MIN_LENGTH)


class TestSuperAdminUsersPasswordIntegration(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        app.include_router(sa_mod.super_admin_ops_router)
        app.dependency_overrides[sa_mod.require_platform_super_admin] = lambda: "platform_admin:root@edu-ye.online"
        self.client = TestClient(app)

    def _patch_session(self, fake_db: _FakeControlSession):
        @asynccontextmanager
        async def _cm():
            yield fake_db

        return patch.object(sa_mod, "ControlSessionLocal", side_effect=_cm)

    def test_create_platform_user_rejects_weak_password_in_arabic(self) -> None:
        fake_db = _FakeControlSession()
        with self._patch_session(fake_db):
            # Missing uppercase A-Z with Accept-Language: ar
            resp = self.client.post(
                "/api/v1/super-admin/users",
                headers={"Accept-Language": "ar"},
                json={
                    "email": "newadmin@edu-ye.online",
                    "full_name_en": "New Admin",
                    "full_name_ar": "مشرف جديد",
                    "phone": "+967771234567",
                    "platform_role": "PLATFORM_SUPER_ADMIN",
                    "password": "alllowercase123!",
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("حرف إنجليزي كبير", resp.json()["detail"])

            # 9-character password fails 10+ rule in Arabic via ?locale=ar
            resp_short = self.client.post(
                "/api/v1/super-admin/users?locale=ar",
                headers={"Accept-Language": "en-US"},
                json={
                    "email": "newadmin@edu-ye.online",
                    "full_name_en": "New Admin",
                    "full_name_ar": "مشرف جديد",
                    "password": "Abcd123!x",
                },
            )
            self.assertEqual(resp_short.status_code, 400)
            self.assertIn("10 أحرف", resp_short.json()["detail"])

    def test_create_platform_user_rejects_weak_password_in_english(self) -> None:
        fake_db = _FakeControlSession()
        with self._patch_session(fake_db):
            resp = self.client.post(
                "/api/v1/super-admin/users",
                headers={"Accept-Language": "en"},
                json={
                    "email": "newadmin@edu-ye.online",
                    "full_name_en": "New Admin",
                    "full_name_ar": "مشرف جديد",
                    "password": "Abcd123!x",
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("at least 10 characters", resp.json()["detail"])

    def test_create_platform_user_succeeds_and_localizes_duplicate_email(self) -> None:
        fake_db = _FakeControlSession(email_exists=False)
        with self._patch_session(fake_db):
            resp = self.client.post(
                "/api/v1/super-admin/users",
                headers={"Accept-Language": "ar"},
                json={
                    "email": "ops@edu-ye.online",
                    "full_name_en": "Ops Admin",
                    "full_name_ar": "مشرف العمليات",
                    "phone": "+967770001122",
                    "platform_role": "SUPPORT_ENGINEER",
                    "password": "Sanaa@2026#Admin",
                },
            )
            self.assertEqual(resp.status_code, 201)
            body = resp.json()
            self.assertEqual(body["email"], "ops@edu-ye.online")
            self.assertEqual(body["platform_role"], "SUPPORT_ENGINEER")
            self.assertTrue(fake_db.committed)

        dup_db = _FakeControlSession(email_exists=True)
        with self._patch_session(dup_db):
            resp_dup = self.client.post(
                "/api/v1/super-admin/users",
                headers={"Accept-Language": "ar"},
                json={
                    "email": "ops@edu-ye.online",
                    "full_name_en": "Ops Admin",
                    "full_name_ar": "مشرف العمليات",
                    "password": "Sanaa@2026#Admin",
                },
            )
            self.assertEqual(resp_dup.status_code, 409)
            self.assertIn("مسجل بهذا البريد الإلكتروني مسبقاً", resp_dup.json()["detail"])

    def test_patch_platform_user_password_reset_localized(self) -> None:
        uid = str(uuid.uuid4())
        fake_db = _FakeControlSession(
            updated_row={
                "id": uid,
                "email": "ops@edu-ye.online",
                "phone": "+967770001122",
                "full_name_en": "Ops Admin",
                "full_name_ar": "مشرف العمليات",
                "platform_role": "PLATFORM_SUPER_ADMIN",
                "is_active": True,
            }
        )
        with self._patch_session(fake_db):
            bad_resp = self.client.patch(
                f"/api/v1/super-admin/users/{uid}",
                headers={"Accept-Language": "ar"},
                json={"new_password": "NoSpecialChar123"},
            )
            self.assertEqual(bad_resp.status_code, 400)
            self.assertIn("رمز خاص", bad_resp.json()["detail"])

            ok_resp = self.client.patch(
                f"/api/v1/super-admin/users/{uid}",
                headers={"Accept-Language": "ar"},
                json={"new_password": "Aden#2026Strong!"},
            )
            self.assertEqual(ok_resp.status_code, 200)
            self.assertEqual(ok_resp.json()["id"], uid)
            self.assertTrue(fake_db.committed)


if __name__ == "__main__":
    unittest.main()
