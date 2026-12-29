"""Real PostgreSQL Integration Tests: Phase P18 — Yemeni Ministry Integration Hub
(MoE, MoHESR / YCIT-HE OAS, CAQAY) + Sovereign Verification Gateway (ZERO Mocks).

Tests against isolated temporary databases `test_p18_*` at schema rev
`0045_yemen_ministry_integration_and_accreditation` with `TENANT_DB_POOL_SIZE=1`
and `TENANT_DB_MAX_OVERFLOW=0`. Uses safe key-prefixed Redis cleanup only (NEVER FLUSHALL/FLUSHDB).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg2
from httpx import ASGITransport, AsyncClient
from openpyxl import Workbook
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_ENV_FILE = BACKEND_ROOT / ".env"
if _ENV_FILE.exists():
    for _raw in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        _line = _raw.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

os.environ.setdefault("BASE_DOMAIN", "edu-ye.online")
os.environ.setdefault("TENANT_DB_POOL_SIZE", "1")
os.environ.setdefault("TENANT_DB_MAX_OVERFLOW", "0")

import app.core.billing_gate as billing_gate_mod
import app.core.tenancy as tenancy_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache
from app.main import app
from app.modules.ai.agent_brain import _dispatch_tool, get_allowed_tool_names
from app.core.tenancy import TenantContext
from app.modules.ministry_integration.service import sign_ministry_payload
from app.core.security import AuthenticatedUser
from seed_tenant import seed_tenant_database

EXPECTED_REV = "0045_yemen_ministry_integration_and_accreditation"


def _pg_connect_params(db_name: str = "postgres") -> dict[str, object]:
    u = make_url(os.environ["POSTGRES_ADMIN_URL"])
    return {
        "host": u.host or "127.0.0.1",
        "port": u.port or 5432,
        "user": u.username,
        "password": u.password,
        "dbname": db_name,
    }


def _db_url_for(db_name: str, driver: str = "postgresql+asyncpg") -> str:
    u = make_url(os.environ["POSTGRES_ADMIN_URL"])
    return u.set(drivername=driver, database=db_name).render_as_string(hide_password=False)


def _create_temp_db(db_name: str) -> None:
    conn = psycopg2.connect(**_pg_connect_params("postgres"))
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        conn.close()


def _drop_temp_db(db_name: str) -> None:
    conn = psycopg2.connect(**_pg_connect_params("postgres"))
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = %s AND pid <> pg_backend_pid()
                """,
                (db_name,),
            )
            cur.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
    finally:
        conn.close()


def _run_alembic_control_head(db_name: str) -> None:
    env = os.environ.copy()
    env["CONTROL_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+psycopg2")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(BACKEND_ROOT / "alembic_control.ini"), "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_control failed:\n{proc.stdout}\n{proc.stderr}")


def _run_alembic_tenant_head(db_name: str) -> None:
    env = os.environ.copy()
    env["TENANT_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+asyncpg")
    env["TENANT_DB_SSL_MODE"] = "disable"
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(BACKEND_ROOT / "alembic_tenant.ini"), "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_tenant failed:\n{proc.stdout}\n{proc.stderr}")


def _build_xlsx_bytes(headers: list[str], rows: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class TestYemenMinistryIntegrationP18(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p18_ctrl_{self.suffix}"
        self.msu_db = f"test_p18_msu_{self.suffix}"
        self.alwaha_db = f"test_p18_alwaha_{self.suffix}"
        self.msu_slug = f"msu-p18-{self.suffix}"
        self.alwaha_slug = f"alwaha-p18-{self.suffix}"

        for dbn in (self.ctrl_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P18",
            name_ar="الجامعة التخصصية الحديثة P18",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            name_en="Al-Waha Model Schools P18",
            name_ar="مدارس الواحة النموذجية P18",
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
            tenant_slug=self.alwaha_slug,
        )

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)

        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_bg_ctrl_sm = billing_gate_mod.ControlSessionLocal
        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")

        async with self.test_ctrl_sm() as cdb:
            self.msu_tid = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar, institution_type, institution_sector,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            db_ssl_mode, status, default_locale, currency_code, schema_version
                        )
                        VALUES (
                            :slug, 'Modern Specialized University P18', 'الجامعة التخصصية الحديثة P18',
                            'COLLEGE_UNIVERSITY', 'PRIVATE', :host, :port, :db_name, :db_user, :pwd,
                            'disable', 'ACTIVE', 'ar', 'YER', :rev
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.msu_slug,
                        "host": u.host or "127.0.0.1",
                        "port": u.port or 5432,
                        "db_name": self.msu_db,
                        "db_user": u.username,
                        "pwd": enc_pwd,
                        "rev": EXPECTED_REV,
                    },
                )
            ).scalar_one()

            self.alwaha_tid = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar, institution_type, institution_sector,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            db_ssl_mode, status, default_locale, currency_code, schema_version
                        )
                        VALUES (
                            :slug, 'Al-Waha Model Schools P18', 'مدارس الواحة النموذجية P18',
                            'K12_SCHOOL', 'PRIVATE', :host, :port, :db_name, :db_user, :pwd,
                            'disable', 'ACTIVE', 'ar', 'YER', :rev
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.alwaha_slug,
                        "host": u.host or "127.0.0.1",
                        "port": u.port or 5432,
                        "db_name": self.alwaha_db,
                        "db_user": u.username,
                        "pwd": enc_pwd,
                        "rev": EXPECTED_REV,
                    },
                )
            ).scalar_one()
            await cdb.commit()

        self.msu_engine = create_async_engine(
            _db_url_for(self.msu_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        self.msu_sm = async_sessionmaker(self.msu_engine, expire_on_commit=False)

        self.alwaha_engine = create_async_engine(
            _db_url_for(self.alwaha_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        self.alwaha_sm = async_sessionmaker(self.alwaha_engine, expire_on_commit=False)

        self.msu_admin_uid = await self._ensure_user(self.msu_sm, "msu_admin_p18", "مدير الجامعة", "SUPER_ADMIN")
        self.msu_stu_uid = await self._ensure_user(self.msu_sm, "msu_stu_p18", "طالب جامعة", "STUDENT")
        self.alwaha_admin_uid = await self._ensure_user(self.alwaha_sm, "alwaha_admin_p18", "مدير الواحة", "SUPER_ADMIN")
        self.alwaha_stu1_uid = await self._ensure_user(self.alwaha_sm, "alwaha_stu1_p18", "طالب أول", "STUDENT")
        self.alwaha_stu2_uid = await self._ensure_user(self.alwaha_sm, "alwaha_stu2_p18", "طالب ثان", "STUDENT")

        self.msu_admin_tok, _, _ = create_access_token(user_id=self.msu_admin_uid, tenant_id=self.msu_tid, campus_ids=[], roles=["SUPER_ADMIN"])
        self.msu_stu_tok, _, _ = create_access_token(user_id=self.msu_stu_uid, tenant_id=self.msu_tid, campus_ids=[], roles=["STUDENT"])
        self.alwaha_admin_tok, _, _ = create_access_token(user_id=self.alwaha_admin_uid, tenant_id=self.alwaha_tid, campus_ids=[], roles=["SUPER_ADMIN"])
        self.alwaha_stu1_tok, _, _ = create_access_token(user_id=self.alwaha_stu1_uid, tenant_id=self.alwaha_tid, campus_ids=[], roles=["STUDENT"])

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_bg_ctrl_sm
        try:
            await invalidate_tenant_cache(self.msu_slug)
            await invalidate_tenant_cache(self.alwaha_slug)
            # Safe key-prefixed Redis cleanup only (NEVER FLUSHDB/FLUSHALL)
            cursor = 0
            while True:
                cursor, keys = await tenancy_mod.redis_client.scan(cursor=cursor, match="test_p18:*", count=100)
                if keys:
                    await tenancy_mod.redis_client.delete(*keys)
                if cursor == 0:
                    break
        except Exception:
            pass
        await self.msu_engine.dispose()
        await self.alwaha_engine.dispose()
        await self.test_ctrl_engine.dispose()
        await dispose_all_engines()
        for dbn in (self.msu_db, self.alwaha_db, self.ctrl_db):
            try:
                _drop_temp_db(dbn)
            except Exception:
                pass

    async def _ensure_user(self, sm, username: str, name_ar: str, role_code: str) -> str:
        async with sm() as db:
            uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (:u, :em, :pwd, :u, :nar, TRUE)
                        RETURNING id::text
                        """
                    ),
                    {"u": username, "em": f"{username}@test.edu-ye.online", "pwd": hash_password("TestP18!Pass1"), "nar": name_ar},
                )
            ).scalar_one()
            rid = (await db.execute(text("SELECT id::text FROM roles WHERE code = :rc LIMIT 1"), {"rc": role_code})).scalar_one()
            cid = (await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))).scalar_one()
            await db.execute(
                text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:uid AS uuid), CAST(:rid AS uuid), CAST(:cid AS uuid)) ON CONFLICT DO NOTHING"),
                {"uid": uid, "rid": rid, "cid": cid},
            )
            await db.commit()
            return uid

    def _headers(self, slug: str, token: str | None = None) -> dict[str, str]:
        h = {"X-Tenant-Slug": slug}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    async def test_01_full_p18_university_gateway_k12_and_copilot_e2e(self) -> None:
        # 1. Verify schema head & audit triggers on all 6 P18 tables
        async with self.msu_sm() as db:
            rev = (await db.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
            self.assertEqual(rev, EXPECTED_REV)
            trg_cnt = int(
                (
                    await db.execute(
                        text(
                            """
                            SELECT COUNT(*) FROM pg_trigger
                            WHERE tgname IN (
                                'trg_audit_ministry_institution_profiles',
                                'trg_audit_ministry_program_quotas',
                                'trg_audit_ministry_student_records',
                                'trg_audit_ministry_sync_batches',
                                'trg_audit_ministry_sync_items',
                                'trg_audit_ministry_api_clients'
                            )
                            """
                        )
                    )
                ).scalar_one()
            )
            self.assertEqual(trg_cnt, 6)

            ay_id = (await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC LIMIT 1"))).scalar_one()
            campus_id = (await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))).scalar_one()
            pg_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO programs_or_grades (campus_id, level_type, stage_code, code, name_en, name_ar, required_credit_hours, sequence_order)
                        VALUES (CAST(:cid AS uuid), 'UNIVERSITY_PROGRAM', 'UNIVERSITY', 'CS-BS', 'Computer Science', 'علوم الحاسوب', 132, 10)
                        RETURNING id::text
                        """
                    ),
                    {"cid": campus_id},
                )
            ).scalar_one()
            fac_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO university_faculties (campus_id, code, name_ar, name_en, is_active)
                        VALUES (CAST(:cid AS uuid), 'F-ENG', 'كلية الهندسة وتقنية المعلومات', 'Faculty of Engineering & IT', TRUE)
                        RETURNING id::text
                        """
                    ),
                    {"cid": campus_id},
                )
            ).scalar_one()
            spec_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO university_specializations (
                            faculty_id, program_grade_id, code, name_ar, name_en,
                            degree_level, allowed_high_school_streams, min_high_school_gpa,
                            total_credit_hours, seat_capacity, is_published_online
                        )
                        VALUES (
                            CAST(:fid AS uuid), CAST(:pg AS uuid), 'CS-BS', 'علوم الحاسوب', 'Computer Science',
                            'BACHELOR', '["SCIENTIFIC"]'::jsonb, 75.00, 132, 50, TRUE
                        )
                        RETURNING id::text
                        """
                    ),
                    {"fid": fac_id, "pg": pg_id},
                )
            ).scalar_one()
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            msu_h = self._headers(self.msu_slug, self.msu_admin_tok)

            # 2. SSRF rejection on profile outbound URL
            r_ssrf = await ac.put(
                "/api/v1/ministry-integration/profile",
                headers=msu_h,
                json={"ministry_authority": "MOHESR_YEMEN", "api_base_url": "http://169.254.169.254/latest/meta-data"},
            )
            self.assertEqual(r_ssrf.status_code, 400)
            r_ssrf2 = await ac.put(
                "/api/v1/ministry-integration/profile",
                headers=msu_h,
                json={"ministry_authority": "MOHESR_YEMEN", "api_base_url": "http://127.0.0.1:8080/api"},
            )
            self.assertEqual(r_ssrf2.status_code, 400)

            # 3. Save MOHESR profile with secrets & assert GET masks them (never leaks raw secrets)
            raw_api_secret = "SUPER_SECRET_OAS_TOKEN_987654"
            raw_hmac = "SUPER_SECRET_HMAC_KEY_123456"
            r_prof = await ac.put(
                "/api/v1/ministry-integration/profile",
                headers=msu_h,
                json={
                    "ministry_authority": "MOHESR_YEMEN",
                    "statistical_institution_code": "YE-HE-1042",
                    "license_number": "MOHESR-2026-881",
                    "license_expiry_date": (date.today() + timedelta(days=180)).isoformat(),
                    "governorate_code": "SANAA_CAPITAL",
                    "governorate_name_ar": "أمانة العاصمة صنعاء",
                    "directorate_name_ar": "السبعين",
                    "accreditation_status": "CAQAY_INSTITUTIONAL_ACCREDITED",
                    "sync_transport_mode": "OFFICIAL_BATCH",
                    "api_credentials_raw": raw_api_secret,
                    "hmac_secret_raw": raw_hmac,
                    "enforce_ministry_seat_quota": True,
                },
            )
            self.assertEqual(r_prof.status_code, 200, r_prof.text)
            prof_json = json.dumps(r_prof.json())
            self.assertNotIn(raw_api_secret, prof_json)
            self.assertNotIn(raw_hmac, prof_json)
            self.assertTrue(r_prof.json()["profile"]["has_api_credentials"])
            self.assertTrue(r_prof.json()["profile"]["has_hmac_secret"])

            # 4. Create Specialization Quota (approved_seat_capacity=2, scholarships=1, min=75%, SCIENTIFIC)
            r_q = await ac.post(
                "/api/v1/ministry-integration/quotas",
                headers=msu_h,
                json={
                    "academic_year_id": ay_id,
                    "specialization_id": spec_id,
                    "ministry_program_code": "OAS-CS-01",
                    "approved_seat_capacity": 2,
                    "ministry_scholarship_seats": 1,
                    "min_high_school_average": 75.0,
                    "allowed_secondary_streams": ["SCIENTIFIC"],
                    "caqay_accreditation_ref": "CAQAY-2026-CS",
                    "caqay_nars_mapped": True,
                },
            )
            self.assertEqual(r_q.status_code, 201, r_q.text)

            # 5. OAS Nomination Dry-Run via XLSX (includes formula injection & ineligible row + 2 valid)
            xlsx_bytes = _build_xlsx_bytes(
                ["رقم التنسيق الموحد", "الاسم الرباعي", "رقم جلوس الثانوية", "القسم", "المعدل", "رمز التخصص", "قناة القبول"],
                [
                    ["OAS-2026-001", "أحمد محمد علي قاسم", "SEC-101", "علمي", 91.5, "OAS-CS-01", "منحة وزارة"],
                    ["OAS-2026-002", "=CMD('calc') فاطمة خالد سعيد نعمان", "SEC-102", "علمي", 84.0, "OAS-CS-01", "تنسيق عام"],
                    ["OAS-2026-003", "ياسر صالح حسن عبده", "SEC-103", "علمي", 65.0, "OAS-CS-01", "تنسيق عام"],
                ],
            )
            r_val = await ac.post(
                "/api/v1/ministry-integration/oas/validate-file",
                headers=msu_h,
                files={"file": ("oas_nominees.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            self.assertEqual(r_val.status_code, 200, r_val.text)
            val_data = r_val.json()
            self.assertEqual(val_data["total_records"], 3)
            self.assertEqual(val_data["valid_records"], 2)
            self.assertEqual(val_data["error_records"], 1)
            self.assertGreaterEqual(val_data["neutralized_formula_cells"], 1)

            # 6. Import the 2 valid OAS nominees atomically (fills 2/2 seats!)
            r_imp = await ac.post(
                f"/api/v1/ministry-integration/oas/import/{val_data['batch_id']}",
                headers=msu_h,
            )
            self.assertEqual(r_imp.status_code, 200, r_imp.text)
            self.assertEqual(r_imp.json()["imported_count"], 2)
            grad_stu_id = r_imp.json()["imported"][0]["student_id"]
            blocked_stu_id = r_imp.json()["imported"][1]["student_id"]

            # 7. Over-Quota Enforcement on higher_ed accept-and-provision (3rd student -> HTTP 409)
            async with self.msu_sm() as db:
                app_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO university_admission_applications (
                                application_no, academic_year_label, first_name_ar, last_name_ar,
                                phone_whatsapp, high_school_percentage, high_school_stream,
                                primary_specialization_id, eligibility_passed, status
                            )
                            VALUES (
                                'APP-OVER-01', '2026-2027', 'سالم', 'العولقي',
                                '+967777000111', 92.00, 'SCIENTIFIC',
                                CAST(:sid AS uuid), TRUE, 'ACCEPTED'
                            )
                            RETURNING id::text
                            """
                        ),
                        {"sid": spec_id},
                    )
                ).scalar_one()
                await db.commit()

            r_over = await ac.post(
                f"/api/v1/higher-ed/admissions/applications/{app_id}/accept-and-provision",
                headers=msu_h,
                json={"gender": "MALE"},
            )
            self.assertEqual(r_over.status_code, 409, r_over.text)
            self.assertIn("MINISTRY_SEAT_QUOTA_EXCEEDED", json.dumps(r_over.json()))

            # 8. Graduation Roster P12 Clearance Gate + WeasyPrint PDF + XLSX + Attestation Import
            async with self.msu_sm() as db:
                await db.execute(
                    text(
                        """
                        INSERT INTO student_clearance_requests (request_number, student_id, clearance_type, status, completed_at)
                        VALUES ('CLR-GRAD-01', CAST(:sid AS uuid), 'GRADUATION', 'APPROVED_COMPLETED', NOW())
                        """
                    ),
                    {"sid": grad_stu_id},
                )
                await db.commit()

            r_grad = await ac.post(
                "/api/v1/ministry-integration/graduation-roster/compile",
                headers=msu_h,
                json={"batch_label": "Batch 2026"},
            )
            self.assertEqual(r_grad.status_code, 200, r_grad.text)
            gd = r_grad.json()
            self.assertEqual(gd["eligible_count"], 1)
            self.assertEqual(gd["blocked_count"], 1)
            eligible_ids = [x["student_id"] for x in gd["eligible"]]
            blocked_ids = [x["student_id"] for x in gd["blocked"]]
            self.assertIn(grad_stu_id, eligible_ids)
            self.assertIn(blocked_stu_id, blocked_ids)

            r_pdf = await ac.get(
                f"/api/v1/ministry-integration/graduation-roster/{gd['batch_id']}/export.pdf?locale=ar",
                headers=msu_h,
            )
            self.assertEqual(r_pdf.status_code, 200, r_pdf.text[:200])
            self.assertTrue(r_pdf.content.startswith(b"%PDF-"))

            r_xlsx = await ac.get(
                f"/api/v1/ministry-integration/graduation-roster/{gd['batch_id']}/export.xlsx?locale=ar",
                headers=msu_h,
            )
            self.assertEqual(r_xlsx.status_code, 200)
            self.assertGreater(len(r_xlsx.content), 1000)

            att_no = "MOHESR-ATT-2026-99001"
            r_att = await ac.post(
                "/api/v1/ministry-integration/graduation-roster/attestations/import",
                headers=msu_h,
                json={
                    "batch_id": gd["batch_id"],
                    "entries": [{"student_id": grad_stu_id, "ministry_graduation_attestation_no": att_no}],
                },
            )
            self.assertEqual(r_att.status_code, 200)
            self.assertEqual(r_att.json()["updated_count"], 1)

            # 9. CAQAY Readiness & Evidence Pack PDF/XLSX
            r_caqay = await ac.get("/api/v1/ministry-integration/caqay/readiness", headers=msu_h)
            self.assertEqual(r_caqay.status_code, 200)
            self.assertIn("overall_readiness_pct", r_caqay.json()["readiness"])
            r_caqay_pdf = await ac.get("/api/v1/ministry-integration/caqay/evidence-pack.pdf?locale=ar", headers=msu_h)
            self.assertEqual(r_caqay_pdf.status_code, 200)
            self.assertTrue(r_caqay_pdf.content.startswith(b"%PDF-"))

            # 10. Sovereign Gateway API Client + HMAC Verify + Negative Security Tests
            r_cli = await ac.post(
                "/api/v1/ministry-integration/api-clients",
                headers=msu_h,
                json={
                    "client_name": "YCIT-HE OAS Gateway",
                    "authority_code": "YCIT_HE_OAS",
                    "allowed_scopes": ["VERIFY_CREDENTIAL", "PUSH_OAS_NOMINATIONS"],
                },
            )
            self.assertEqual(r_cli.status_code, 201, r_cli.text)
            api_key = r_cli.json()["api_key"]
            hmac_sec = r_cli.json()["hmac_secret"]

            verify_path = f"/api/v1/ministry-gateway/verify-credential/{att_no}"
            now_ts = str(int(time.time()))
            valid_sig = sign_ministry_payload(hmac_secret=hmac_sec, timestamp=now_ts, method="GET", path=verify_path, body_bytes=b"")
            r_ver = await ac.get(
                verify_path,
                headers={
                    "X-Tenant-Slug": self.msu_slug,
                    "X-Ministry-Api-Key": api_key,
                    "X-Ministry-Timestamp": now_ts,
                    "X-Ministry-Signature": valid_sig,
                },
            )
            self.assertEqual(r_ver.status_code, 200, r_ver.text)
            self.assertEqual(r_ver.json()["status"], "VALID")
            self.assertEqual(r_ver.json()["ministry_graduation_attestation_no"], att_no)
            self.assertIn("X-Ministry-Response-Signature", r_ver.headers)

            # Invalid HMAC -> 401
            r_bad_sig = await ac.get(
                verify_path,
                headers={
                    "X-Tenant-Slug": self.msu_slug,
                    "X-Ministry-Api-Key": api_key,
                    "X-Ministry-Timestamp": now_ts,
                    "X-Ministry-Signature": "sha256=" + "0" * 64,
                },
            )
            self.assertEqual(r_bad_sig.status_code, 401)

            # Stale Replay Timestamp (> 300s) -> 401
            stale_ts = str(int(time.time()) - 600)
            stale_sig = sign_ministry_payload(hmac_secret=hmac_sec, timestamp=stale_ts, method="GET", path=verify_path, body_bytes=b"")
            r_stale = await ac.get(
                verify_path,
                headers={
                    "X-Tenant-Slug": self.msu_slug,
                    "X-Ministry-Api-Key": api_key,
                    "X-Ministry-Timestamp": stale_ts,
                    "X-Ministry-Signature": stale_sig,
                },
            )
            self.assertEqual(r_stale.status_code, 401)

            # Missing Scope (`PULL_CENSUS`) -> 403
            census_path = "/api/v1/ministry-gateway/institutional-census"
            c_sig = sign_ministry_payload(hmac_secret=hmac_sec, timestamp=now_ts, method="GET", path=census_path, body_bytes=b"")
            r_scope = await ac.get(
                census_path,
                headers={
                    "X-Tenant-Slug": self.msu_slug,
                    "X-Ministry-Api-Key": api_key,
                    "X-Ministry-Timestamp": now_ts,
                    "X-Ministry-Signature": c_sig,
                },
            )
            self.assertEqual(r_scope.status_code, 403)

            # Push OAS nominations via signed gateway webhook -> 200 VALIDATED batch
            push_path = "/api/v1/ministry-gateway/oas/push-nominations"
            push_body = json.dumps({
                "rows": [
                    {
                        "oas_coordination_no": "OAS-WH-999",
                        "full_name_ar": "خالد عبدالله ناصر علي",
                        "secondary_stream": "SCIENTIFIC",
                        "secondary_percentage": 89.0,
                        "ministry_program_code": "OAS-CS-01",
                    }
                ]
            }).encode("utf-8")
            p_sig = sign_ministry_payload(hmac_secret=hmac_sec, timestamp=now_ts, method="POST", path=push_path, body_bytes=push_body)
            r_push = await ac.post(
                push_path,
                content=push_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Tenant-Slug": self.msu_slug,
                    "X-Ministry-Api-Key": api_key,
                    "X-Ministry-Timestamp": now_ts,
                    "X-Ministry-Signature": p_sig,
                },
            )
            self.assertEqual(r_push.status_code, 200, r_push.text)
            self.assertEqual(r_push.json()["status"], "VALIDATED")

            # 11. K-12 MoE Flow (Al-Waha)
            alw_h = self._headers(self.alwaha_slug, self.alwaha_admin_tok)
            r_ap = await ac.put(
                "/api/v1/ministry-integration/profile",
                headers=alw_h,
                json={
                    "ministry_authority": "MOE_YEMEN",
                    "statistical_institution_code": "MOE-SAN-4402",
                    "license_number": "MOE-2026-221",
                    "governorate_code": "SANAA_CAPITAL",
                    "governorate_name_ar": "أمانة العاصمة صنعاء",
                    "directorate_name_ar": "الوحدة",
                    "enforce_ministry_seat_quota": False,
                },
            )
            self.assertEqual(r_ap.status_code, 200)

            async with self.alwaha_sm() as db:
                s1 = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO students (user_id, admission_no, national_id, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status)
                            VALUES (CAST(:uid AS uuid), 'ALW-12-001', '100200300', 'Omar Ali', 'عمر علي حسن محمد', '2008-05-10', 'MALE', 'QR-ALW-12-001', 'ACTIVE')
                            RETURNING id::text
                            """
                        ),
                        {"uid": self.alwaha_stu1_uid},
                    )
                ).scalar_one()
                s2 = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO students (user_id, admission_no, national_id, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status)
                            VALUES (CAST(:uid AS uuid), 'ALW-12-002', '100200301', 'Sara Zaid', 'سارة زيد أحمد صالح', '2008-08-14', 'FEMALE', 'QR-ALW-12-002', 'ACTIVE')
                            RETURNING id::text
                            """
                        ),
                        {"uid": self.alwaha_stu2_uid},
                    )
                ).scalar_one()
                await db.commit()

            r_lock = await ac.post(
                "/api/v1/ministry-integration/moe/exam-candidates/lock-and-compile",
                headers=alw_h,
                json={
                    "grade_level": "GRADE_12",
                    "lock_scores": True,
                    "score_updates": [
                        {"student_id": s1, "continuous_assessment_score": 28.5},
                        {"student_id": s2, "continuous_assessment_score": 29.0},
                    ],
                },
            )
            self.assertEqual(r_lock.status_code, 200, r_lock.text)
            ex_bid = r_lock.json()["batch_id"]
            r_ex_pdf = await ac.get(f"/api/v1/ministry-integration/moe/exam-candidates/{ex_bid}/export.pdf?locale=ar", headers=alw_h)
            self.assertEqual(r_ex_pdf.status_code, 200)
            self.assertTrue(r_ex_pdf.content.startswith(b"%PDF-"))
            r_ex_csv = await ac.get(f"/api/v1/ministry-integration/moe/exam-candidates/{ex_bid}/export.csv?locale=ar", headers=alw_h)
            self.assertEqual(r_ex_csv.status_code, 200)

            r_seats = await ac.post(
                "/api/v1/ministry-integration/moe/seat-numbers/import",
                headers=alw_h,
                json={
                    "batch_id": ex_bid,
                    "entries": [
                        {"admission_no": "ALW-12-001", "grade9_or_12_candidate_seat_no": "774501", "ministry_final_exam_score": 93.5},
                        {"admission_no": "ALW-12-002", "grade9_or_12_candidate_seat_no": "774502", "ministry_final_exam_score": 96.0},
                    ],
                },
            )
            self.assertEqual(r_seats.status_code, 200)
            self.assertEqual(r_seats.json()["updated_count"], 2)

            # Verify Student Portal strictly exposes ONLY own seat number (no horizontal IDOR)
            r_portal = await ac.get(
                "/api/v1/portal/me/overview",
                headers=self._headers(self.alwaha_slug, self.alwaha_stu1_tok),
            )
            self.assertEqual(r_portal.status_code, 200, r_portal.text)
            kids = r_portal.json()["children"]
            self.assertEqual(len(kids), 1)
            self.assertEqual(kids[0]["ministry_record"]["grade9_or_12_candidate_seat_no"], "774501")

            # Census PDF & XLSX
            r_cen_pdf = await ac.get("/api/v1/ministry-integration/moe/annual-census/export.pdf?locale=ar", headers=alw_h)
            self.assertEqual(r_cen_pdf.status_code, 200)
            self.assertTrue(r_cen_pdf.content.startswith(b"%PDF-"))
            r_cen_xlsx = await ac.get("/api/v1/ministry-integration/moe/annual-census/export.xlsx?locale=ar", headers=alw_h)
            self.assertEqual(r_cen_xlsx.status_code, 200)

            # 12. EDU Copilot 10th Tool RBAC Check (allowlist + runtime _dispatch_tool)
            admin_user = AuthenticatedUser(
                user_id=self.msu_admin_uid, tenant_id=self.msu_tid,
                username="msu_admin_p18", email="msu_admin_p18@test.edu-ye.online", phone=None,
                full_name_en="MSU Admin", full_name_ar="مدير الجامعة", preferred_locale="ar",
                roles=["SUPER_ADMIN"], permissions=["*"], campus_ids=[],
                has_all_campus_access=True, token_jti="jti-admin-p18",
            )
            stu_user = AuthenticatedUser(
                user_id=self.msu_stu_uid, tenant_id=self.msu_tid,
                username="msu_stu_p18", email="msu_stu_p18@test.edu-ye.online", phone=None,
                full_name_en="MSU Student", full_name_ar="طالب جامعة", preferred_locale="ar",
                roles=["STUDENT"], permissions=[], campus_ids=[],
                has_all_campus_access=False, token_jti="jti-stu-p18",
            )
            admin_tools = get_allowed_tool_names(admin_user, "ADMIN_FINANCE")
            stu_tools = get_allowed_tool_names(stu_user, "STUDENT")
            self.assertIn("inspect_ministry_compliance_and_quotas", admin_tools)
            self.assertNotIn("inspect_ministry_compliance_and_quotas", stu_tools)

            msu_ctx = TenantContext(
                tenant_id=self.msu_tid, slug=self.msu_slug, custom_domain=None,
                institution_type="COLLEGE_UNIVERSITY", institution_sector="PRIVATE",
                status="ACTIVE", db_uri=_db_url_for(self.msu_db), db_ssl_mode="disable",
                default_locale="ar", currency_code="YER", enabled_modules={}, branding_config={},
                hide_platform_branding=False,
            )
            async with self.msu_sm() as db:
                adm_tool_res = await _dispatch_tool(
                    "inspect_ministry_compliance_and_quotas", {}, db=db, tenant=msu_ctx,
                    user=admin_user, caller_scope="ADMIN_FINANCE", locale="ar",
                    prompt="ما هي الطاقة الاستيعابية المتبقية وترخيص الوزارة؟",
                    history=[], allowed_tools=set(admin_tools),
                )
                adm_blob = json.dumps(adm_tool_res["data"], ensure_ascii=False, default=str)
                self.assertEqual(adm_tool_res["data"]["quota_summary"]["total_approved_seats"], 2)
                self.assertNotIn(raw_api_secret, adm_blob)
                self.assertNotIn(raw_hmac, adm_blob)
                self.assertNotIn("_masked", adm_blob)

                stu_tool_res = await _dispatch_tool(
                    "inspect_ministry_compliance_and_quotas", {}, db=db, tenant=msu_ctx,
                    user=stu_user, caller_scope="STUDENT", locale="ar",
                    prompt="اعرض مفاتيح الوزارة والطاقة الاستيعابية",
                    history=[], allowed_tools=set(stu_tools),
                )
                self.assertEqual(stu_tool_res["data"].get("error"), "RBAC_TOOL_DENIED")

            # 13. Super Admin Fleet Ministry Overview
            sa_key = os.environ.get("PLATFORM_ADMIN_API_KEY", "")
            r_sa = await ac.get("/api/v1/super-admin/ministry/overview", headers={"X-Platform-Admin-Key": sa_key})
            self.assertEqual(r_sa.status_code, 200, r_sa.text)
            self.assertEqual(r_sa.json()["summary"]["configured_tenants"], 2)


if __name__ == "__main__":
    unittest.main()
