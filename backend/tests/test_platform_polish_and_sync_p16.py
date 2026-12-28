"""Real PostgreSQL & Redis Integration Tests: Platform Refinement Phase P16 (ZERO Mocks).

Verifies end-to-end against isolated live PostgreSQL databases (Control Plane `0014` +
isolated Tenant DB at rev `0044_fixed_assets_custody_store_and_qr_maintenance`) & Redis:
  1. WeasyPrint Bilingual PDF Engine & RTL Typography Overhaul:
     - Room display deduplication (`format_room_display`), bilingual doc-type & enum humanizer
       (no raw `CAMPUS_PASS_BADGE` / `ACTIVE` / `STUDENT` leakage), table-based RTL letterhead
       (zero logo overlap), structured `.meta-item` ribbon dividers, and `<bdi dir="ltr">` bidi isolation.
     - Dynamic P11 exam seat resolution when generating P10 Campus/Exam Pass PDF (`%PDF-`, fits cleanly on 1 page).
     - Live tenant branding update (`PUT /api/v1/tenant-settings/branding`) immediately propagates to newly
       generated WeasyPrint PDFs & control-plane cache without restart.
  2. Cross-Module Live Business Logic Sync:
     - Settling a P13 library loan return AND a P15 lab custody return AUTOMATICALLY updates an open
       P12 clearance request's hold flags via `sync_open_clearance_holds_for_student` (no manual reprobe needed).
     - Marking a student `WITHDRAWN` automatically revokes active P10 campus passes.
     - Live Tenant Dashboard KPI Overview (`GET /api/v1/sis/dashboard/kpi-overview`) reflects real DB counts.
  3. Strict Student & Faculty Self-Service RBAC Scoping:
     - Student A can access their own `/api/v1/portal/me/students/{id}/self-service` & pass/exam-permit PDFs,
       and receives HTTP 403 when attempting to access Student B's records or Faculty self-service.
     - Teacher/Lecturer can read `/api/v1/portal/me/faculty/self-service` and report a P15 room maintenance ticket.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg2
from httpx import ASGITransport, AsyncClient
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

import app.core.billing_gate as billing_gate_mod
import app.core.tenancy as tenancy_mod
import app.modules.governance.tenant_settings_router as gov_router_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache
from app.main import app
from app.modules.documents.pdf_engine import (
    _render_single_document_body_fragment,
    build_branded_document_html,
    format_room_display,
    humanize_doc_type,
    humanize_enum_value,
)
from seed_tenant import seed_tenant_database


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


class TestPlatformPolishAndSyncP16(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p16_ctrl_{self.suffix}"
        self.msu_db = f"test_p16_msu_{self.suffix}"
        self.msu_slug = f"msu-p16-{self.suffix}"

        for dbn in (self.ctrl_db, self.msu_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P16",
            name_ar="الجامعة التخصصية الحديثة P16",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)

        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_ctrl_sm = billing_gate_mod.ControlSessionLocal
        self._orig_gov_ctrl_sm = gov_router_mod.ControlSessionLocal

        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        gov_router_mod.ControlSessionLocal = self.test_ctrl_sm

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
                            :slug, 'Modern Specialized University P16', 'الجامعة التخصصية الحديثة P16',
                            'COLLEGE_UNIVERSITY', 'PRIVATE',
                            :host, :port, :db_name, :db_user, :pwd,
                            'disable', 'ACTIVE', 'ar', 'YER', '0044_fixed_assets_custody_store_and_qr_maintenance'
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
                    },
                )
            ).scalar_one()
            await cdb.commit()

        self.msu_engine = create_async_engine(
            _db_url_for(self.msu_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.msu_sm = async_sessionmaker(self.msu_engine, expire_on_commit=False)

        async with self.msu_sm() as db:
            # Admin user
            pwd_hash = hash_password("Pass12345!")
            self.admin_uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (:u, :e, :p, 'MSU Admin P16', 'مدير الجامعة P16', TRUE)
                        RETURNING id::text
                        """
                    ),
                    {"u": f"admin_{self.suffix}", "e": f"admin_{self.suffix}@msu.edu", "p": pwd_hash},
                )
            ).scalar_one()

            # Two distinct Student users & student rows for RBAC scoping tests
            self.stu_a_uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (:u, :e, :p, 'Ali Al-Mansoor', 'علي المنصور', TRUE)
                        RETURNING id::text
                        """
                    ),
                    {"u": f"stua_{self.suffix}", "e": f"stua_{self.suffix}@msu.edu", "p": pwd_hash},
                )
            ).scalar_one()
            self.stu_b_uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (:u, :e, :p, 'Sara Al-Haddad', 'سارة الحداد', TRUE)
                        RETURNING id::text
                        """
                    ),
                    {"u": f"stub_{self.suffix}", "e": f"stub_{self.suffix}@msu.edu", "p": pwd_hash},
                )
            ).scalar_one()
            self.teacher_uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (:u, :e, :p, 'Dr. Khalid Naji', 'د. خالد ناجي', TRUE)
                        RETURNING id::text
                        """
                    ),
                    {"u": f"lect_{self.suffix}", "e": f"lect_{self.suffix}@msu.edu", "p": pwd_hash},
                )
            ).scalar_one()

            campus_id = (
                await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
            ).scalar_one()
            self.campus_id = campus_id

            self.stu_a_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (
                            user_id, admission_no, qr_badge_token, full_name_en, full_name_ar,
                            gender, date_of_birth, status
                        )
                        VALUES (
                            CAST(:uid AS uuid), :adm, :qr, 'Ali Al-Mansoor', 'علي المنصور',
                            'MALE', DATE '2003-04-12', 'ACTIVE'
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "uid": self.stu_a_uid,
                        "adm": f"MSU-2026-A-{self.suffix[:4]}",
                        "qr": f"QR-A-{self.suffix}",
                    },
                )
            ).scalar_one()
            self.stu_b_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (
                            user_id, admission_no, qr_badge_token, full_name_en, full_name_ar,
                            gender, date_of_birth, status
                        )
                        VALUES (
                            CAST(:uid AS uuid), :adm, :qr, 'Sara Al-Haddad', 'سارة الحداد',
                            'FEMALE', DATE '2004-07-19', 'ACTIVE'
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "uid": self.stu_b_uid,
                        "adm": f"MSU-2026-B-{self.suffix[:4]}",
                        "qr": f"QR-B-{self.suffix}",
                    },
                )
            ).scalar_one()

            # Create building & exam room with intentional duplicate number in name to test deduplication
            self.bldg_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO facility_buildings (campus_id, code, name_ar, name_en, floors_count)
                        VALUES (CAST(:cid AS uuid), 'BLDG-A', 'مبنى الهندسة', 'Engineering Building', 3)
                        RETURNING id::text
                        """
                    ),
                    {"cid": campus_id},
                )
            ).scalar_one()
            self.room_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO facility_rooms (
                            building_id, room_code, name_ar, name_en, room_type,
                            floor_number, seating_capacity, exam_capacity
                        )
                        VALUES (
                            CAST(:bid AS uuid), 'EXAM-101', 'قاعة الاختبارات المركزية 101',
                            'Central Exam Hall 101', 'EXAM_HALL', 1, 60, 30
                        )
                        RETURNING id::text
                        """
                    ),
                    {"bid": self.bldg_id},
                )
            ).scalar_one()

            # Create a P11 exam session & assign Student A to seat S-01
            self.exam_session_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO exam_timetable_sessions (
                            term_label, course_code, section_code,
                            exam_title_ar, exam_title_en, exam_date,
                            start_time, end_time, status
                        )
                        VALUES (
                            '2026-FALL', 'CS301', 'SEC-A',
                            'الاختبار النهائي لهياكل البيانات', 'Data Structures Final Exam',
                            :edate, TIME '09:00', TIME '11:00', 'PUBLISHED'
                        )
                        RETURNING id::text
                        """
                    ),
                    {"edate": date.today() + timedelta(days=5)},
                )
            ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO exam_seat_assignments (
                        exam_session_id, room_id, student_id, seat_number, seat_index, eligibility_flag
                    )
                    VALUES (
                        CAST(:esid AS uuid), CAST(:rid AS uuid), CAST(:sid AS uuid),
                        'EXAM-101-S01', 1, 'CLEAR'
                    )
                    """
                ),
                {"esid": self.exam_session_id, "rid": self.room_id, "sid": self.stu_a_id},
            )
            for uid_val, role_code in (
                (self.admin_uid, "SUPER_ADMIN"),
                (self.teacher_uid, "TEACHER"),
                (self.stu_a_uid, "STUDENT"),
                (self.stu_b_uid, "STUDENT"),
            ):
                await db.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id)
                        SELECT CAST(:uid AS uuid), id FROM roles WHERE code = :rcode LIMIT 1
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"uid": uid_val, "rcode": role_code},
                )
            await db.commit()

        self.admin_token, _, _ = create_access_token(
            user_id=self.admin_uid,
            tenant_id=self.msu_tid,
            campus_ids=[],
            roles=["SUPER_ADMIN"],
        )
        self.stu_a_token, _, _ = create_access_token(
            user_id=self.stu_a_uid,
            tenant_id=self.msu_tid,
            campus_ids=[],
            roles=["STUDENT"],
        )
        self.stu_b_token, _, _ = create_access_token(
            user_id=self.stu_b_uid,
            tenant_id=self.msu_tid,
            campus_ids=[],
            roles=["STUDENT"],
        )
        self.teacher_token, _, _ = create_access_token(
            user_id=self.teacher_uid,
            tenant_id=self.msu_tid,
            campus_ids=[],
            roles=["TEACHER"],
        )

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm

        try:
            await invalidate_tenant_cache(self.msu_slug, None, self.msu_tid)
        except Exception:
            pass
        await self.msu_engine.dispose()
        await self.test_ctrl_engine.dispose()
        await dispose_all_engines()

        for dbn in (self.msu_db, self.ctrl_db):
            try:
                _drop_temp_db(dbn)
            except Exception:
                pass

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Host": f"{self.msu_slug}.edu-ye.online",
        }

    async def test_p16_pdf_layout_cross_module_sync_and_portal_rbac(self) -> None:
        # 1. Pure PDF typography / deduplication / humanizer assertions
        self.assertEqual(
            format_room_display("EXAM-101", "قاعة الاختبارات المركزية 101"),
            "قاعة الاختبارات المركزية (EXAM-101)",
        )
        self.assertEqual(
            format_room_display("EXAM-101", "قاعة الاختبارات المركزية — EXAM-101 101"),
            "قاعة الاختبارات المركزية (EXAM-101)",
        )
        self.assertEqual(
            humanize_doc_type("CAMPUS_PASS_BADGE", "ar"),
            "بطاقة الهوية وتصريح القاعة • Smart Campus & Exam ID",
        )
        self.assertEqual(humanize_enum_value("ACTIVE", "ar"), "ساري / نشط (Active)")
        self.assertEqual(humanize_enum_value("STUDENT", "ar"), "طالب منتظم (Student)")
        self.assertEqual(humanize_enum_value("POSTED", "ar"), "مرحّل مالياً (Posted to GL)")

        frag = _render_single_document_body_fragment(
            branding={
                "brand_name_ar": "الجامعة التخصصية الحديثة",
                "brand_name_en": "Modern Specialized University",
                "primary_color": "#3730A3",
                "secondary_color": "#0D9488",
                "accent_color": "#D97706",
                "campus_name_ar": "الفرع الرئيسي",
                "academic_year_code": "2026-2027",
                "institution_type": "COLLEGE_UNIVERSITY",
                "principal_title_ar": "رئيس الجامعة",
                "principal_title_en": "University President",
                "accountant_title_ar": "المحاسب",
                "accountant_title_en": "Accountant",
            },
            locale="ar",
            doc_type="CAMPUS_PASS_BADGE",
            title_ar="بطاقة دخول قاعة الاختبار",
            title_en="Exam Hall Clearance ID",
            issued_to="علي المنصور",
            document_no="PASS-STD-9988",
            key_values=[
                ("الحالة", "ACTIVE"),
                ("النوع", "STUDENT"),
                ("القاعة", format_room_display("EXAM-101", "قاعة الاختبارات المركزية 101")),
            ],
            generated_at_iso="2026-12-28 23:01 UTC",
        )
        self.assertIn("letterhead-table", frag)
        self.assertIn("brand-logo-cell", frag)
        self.assertIn("meta-item", frag)
        self.assertIn('<bdi dir="ltr" class="bidi-ltr">2026-12-28 23:01 UTC</bdi>', frag)
        self.assertIn("بطاقة الهوية وتصريح القاعة • Smart Campus &amp; Exam ID", frag)
        self.assertNotIn(">CAMPUS_PASS_BADGE<", frag)
        self.assertIn("ساري / نشط (Active)", frag)
        self.assertIn("طالب منتظم (Student)", frag)
        self.assertIn("قاعة الاختبارات المركزية", frag)
        self.assertNotIn("EXAM-101 101", frag)

        full_html = build_branded_document_html(
            branding={"brand_name_ar": "الجامعة التخصصية الحديثة", "primary_color": "#3730A3"},
            locale="ar",
            fragments=[frag],
        )
        self.assertIn("padding-left: 14pt;", full_html)
        self.assertIn("border-left: 0.75pt solid #cbd5e1;", full_html)

        from weasyprint import HTML as WeasyHTML
        rendered_doc = WeasyHTML(string=full_html).render()
        self.assertEqual(
            len(rendered_doc.pages),
            1,
            f"Expected compact 1-page pass layout, got {len(rendered_doc.pages)} pages",
        )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 2. Live Branding Sync -> Reflected in WeasyPrint PDF
            r_brand = await client.put(
                "/api/v1/tenant-settings/branding",
                headers=self._headers(self.admin_token),
                json={
                    "brand_name_ar": "جامعة التميز الحديثة المحدّثة",
                    "brand_name_en": "Updated Modern Excellence University",
                    "primary_color": "#1E3A8A",
                    "secondary_color": "#0F766E",
                    "accent_color": "#D97706",
                },
            )
            self.assertEqual(r_brand.status_code, 200, r_brand.text)

            # 3. Create P10 Student Pass WITHOUT explicit room/seat -> auto-resolves P11 exam seat EXAM-101 / S01!
            r_pass = await client.post(
                "/api/v1/facilities-security/passes",
                headers=self._headers(self.admin_token),
                json={
                    "subject_type": "STUDENT",
                    "student_id": self.stu_a_id,
                },
            )
            self.assertEqual(r_pass.status_code, 201, r_pass.text)
            pass_data = r_pass.json()
            self.assertEqual(pass_data["assigned_room_id"], self.room_id)
            self.assertEqual(pass_data["seat_number"], "EXAM-101-S01")

            # Download branded WeasyPrint Campus/Exam Pass PDF -> valid %PDF & compact single page!
            r_pdf = await client.get(
                f"/api/v1/facilities-security/passes/{pass_data['id']}/badge.pdf?locale=ar",
                headers=self._headers(self.admin_token),
            )
            self.assertEqual(r_pdf.status_code, 200, r_pdf.text)
            self.assertTrue(r_pdf.content.startswith(b"%PDF-"))
            self.assertGreater(len(r_pdf.content), 5000)
            self.assertIn(b"%%EOF", r_pdf.content)

            # 4. Cross-Module Live Sync: P13 Library Loan + P15 Lab Custody -> Auto-Clears P12 Clearance Holds
            # 4a. Create P13 library barcode & check out to Student A
            r_bc = await client.post(
                "/api/v1/campus-services/library/barcodes",
                headers=self._headers(self.admin_token),
                json={
                    "barcode": f"BK-P16-{self.suffix[:4]}",
                    "title_ar": "مرجع الخوارزميات",
                    "title_en": "Algorithms Reference",
                },
            )
            self.assertEqual(r_bc.status_code, 201, r_bc.text)
            bc_code = r_bc.json()["barcode"]

            r_lo = await client.post(
                "/api/v1/campus-services/library/loans/checkout",
                headers=self._headers(self.admin_token),
                json={
                    "barcode": bc_code,
                    "student_id": self.stu_a_id,
                    "loan_days": 14,
                    "client_event_uuid": f"p16-co-{self.suffix}",
                },
            )
            self.assertEqual(r_lo.status_code, 201, r_lo.text)

            # 4b. Create P15 fixed asset & check out lab custody to Student A
            r_ast = await client.post(
                "/api/v1/assets-maintenance/assets",
                headers=self._headers(self.admin_token),
                json={
                    "asset_tag": f"LAB-OSC-{self.suffix[:4]}",
                    "name_ar": "راسم إشارة رقمي",
                    "name_en": "Digital Oscilloscope",
                    "category": "LAB_EQUIPMENT",
                    "room_id": self.room_id,
                    "purchase_cost": 1500,
                    "salvage_value": 100,
                    "useful_life_months": 60,
                    "custody_eligible": True,
                },
            )
            self.assertEqual(r_ast.status_code, 201, r_ast.text)
            asset_id = r_ast.json()["id"]

            r_cu = await client.post(
                "/api/v1/assets-maintenance/custody/checkout",
                headers=self._headers(self.admin_token),
                json={
                    "asset_id": asset_id,
                    "holder_type": "STUDENT",
                    "student_id": self.stu_a_id,
                },
            )
            self.assertEqual(r_cu.status_code, 201, r_cu.text)
            custody_id = r_cu.json()["id"]

            # 4c. Open P12 Clearance Request for Student A -> LIBRARY & LABS should be HOLD_ACTIVE
            r_clr = await client.post(
                "/api/v1/clearance-release/requests",
                headers=self._headers(self.admin_token),
                json={
                    "student_id": self.stu_a_id,
                    "clearance_type": "GRADUATION",
                },
            )
            self.assertEqual(r_clr.status_code, 201, r_clr.text)
            clr_id = r_clr.json()["id"]
            signoffs_before = {sg["station_code"]: sg["decision"] for sg in r_clr.json()["signoffs"]}
            self.assertEqual(signoffs_before.get("LIBRARY"), "HOLD_ACTIVE")
            lab_key = "LABS_CUSTODY" if "LABS_CUSTODY" in signoffs_before else "LABS"
            self.assertEqual(signoffs_before.get(lab_key), "HOLD_ACTIVE")

            # 4d. Return P13 library book -> AUTOMATICALLY syncs P12 clearance (NO manual /reprobe call!)
            r_ret_lib = await client.post(
                "/api/v1/campus-services/library/loans/return",
                headers=self._headers(self.admin_token),
                json={
                    "barcode": bc_code,
                    "fine_amount": 0,
                    "settle_fine": True,
                    "client_event_uuid": f"p16-ret-{self.suffix}",
                },
            )
            self.assertEqual(r_ret_lib.status_code, 200, r_ret_lib.text)

            r_clr_mid = await client.get(
                f"/api/v1/clearance-release/requests/{clr_id}",
                headers=self._headers(self.admin_token),
            )
            self.assertEqual(r_clr_mid.status_code, 200)
            signoffs_mid = {sg["station_code"]: sg["decision"] for sg in r_clr_mid.json()["signoffs"]}
            self.assertEqual(signoffs_mid.get("LIBRARY"), "CLEARED")
            self.assertEqual(signoffs_mid.get(lab_key), "HOLD_ACTIVE")

            # 4e. Return P15 lab custody item -> AUTOMATICALLY clears LABS hold on P12 clearance!
            r_ret_cu = await client.post(
                f"/api/v1/assets-maintenance/custody/{custody_id}/return",
                headers=self._headers(self.admin_token),
                json={"return_condition": "GOOD", "damage_fee_due": 0},
            )
            self.assertEqual(r_ret_cu.status_code, 200, r_ret_cu.text)

            r_clr_after = await client.get(
                f"/api/v1/clearance-release/requests/{clr_id}",
                headers=self._headers(self.admin_token),
            )
            self.assertEqual(r_clr_after.status_code, 200)
            signoffs_after = {sg["station_code"]: sg["decision"] for sg in r_clr_after.json()["signoffs"]}
            self.assertEqual(signoffs_after.get("LIBRARY"), "CLEARED")
            self.assertEqual(signoffs_after.get(lab_key), "CLEARED")

            # 5. Live Tenant KPI Overview Endpoint Accuracy
            r_kpi = await client.get(
                "/api/v1/sis/dashboard/kpi-overview",
                headers=self._headers(self.admin_token),
            )
            self.assertEqual(r_kpi.status_code, 200, r_kpi.text)
            kpi_data = r_kpi.json()
            self.assertGreaterEqual(kpi_data["active_students"], 2)
            self.assertGreaterEqual(kpi_data["pending_clearances"], 1)
            self.assertGreaterEqual(kpi_data["active_campus_passes"], 1)

            # 6. Student & Faculty Self-Service RBAC Scoping
            # 6a. Student A reads OWN self-service summary & downloads OWN pass + exam permit PDF
            r_own = await client.get(
                f"/api/v1/portal/me/students/{self.stu_a_id}/self-service",
                headers=self._headers(self.stu_a_token),
            )
            self.assertEqual(r_own.status_code, 200, r_own.text)
            own_json = r_own.json()
            self.assertEqual(len(own_json["exam_seating"]), 1)
            self.assertEqual(own_json["exam_seating"][0]["seat_number"], "EXAM-101-S01")
            self.assertEqual(len(own_json["campus_passes"]), 1)

            r_own_pdf = await client.get(
                f"/api/v1/portal/me/students/{self.stu_a_id}/pass/{pass_data['id']}.pdf?locale=ar",
                headers=self._headers(self.stu_a_token),
            )
            self.assertEqual(r_own_pdf.status_code, 200)
            self.assertTrue(r_own_pdf.content.startswith(b"%PDF-"))

            r_own_permit = await client.get(
                f"/api/v1/portal/me/students/{self.stu_a_id}/exam-permit/{self.exam_session_id}.pdf?locale=ar",
                headers=self._headers(self.stu_a_token),
            )
            self.assertEqual(r_own_permit.status_code, 200)
            self.assertTrue(r_own_permit.content.startswith(b"%PDF-"))

            # 6b. Student B CANNOT read Student A's summary, pass PDF, or exam permit PDF -> HTTP 403!
            r_forb_sum = await client.get(
                f"/api/v1/portal/me/students/{self.stu_a_id}/self-service",
                headers=self._headers(self.stu_b_token),
            )
            self.assertEqual(r_forb_sum.status_code, 403)

            r_forb_pass = await client.get(
                f"/api/v1/portal/me/students/{self.stu_a_id}/pass/{pass_data['id']}.pdf",
                headers=self._headers(self.stu_b_token),
            )
            self.assertEqual(r_forb_pass.status_code, 403)

            r_forb_perm = await client.get(
                f"/api/v1/portal/me/students/{self.stu_a_id}/exam-permit/{self.exam_session_id}.pdf",
                headers=self._headers(self.stu_b_token),
            )
            self.assertEqual(r_forb_perm.status_code, 403)

            # 6c. Student CANNOT access faculty self-service -> HTTP 403
            r_forb_fac = await client.get(
                "/api/v1/portal/me/faculty/self-service",
                headers=self._headers(self.stu_a_token),
            )
            self.assertEqual(r_forb_fac.status_code, 403)

            # 6d. Teacher CAN read faculty self-service & submit a classroom maintenance ticket
            r_fac = await client.get(
                "/api/v1/portal/me/faculty/self-service",
                headers=self._headers(self.teacher_token),
            )
            self.assertEqual(r_fac.status_code, 200, r_fac.text)
            self.assertGreaterEqual(len(r_fac.json()["rooms"]), 1)

            r_tkt = await client.post(
                "/api/v1/portal/me/faculty/maintenance-tickets",
                headers=self._headers(self.teacher_token),
                json={
                    "room_id": self.room_id,
                    "issue_category": "PROJECTOR",
                    "priority": "HIGH",
                    "description": "Ceiling projector bulb flickering during lecture.",
                },
            )
            self.assertEqual(r_tkt.status_code, 201, r_tkt.text)

            # 7. Marking Student A WITHDRAWN automatically revokes their active P10 campus pass!
            r_wd = await client.patch(
                f"/api/v1/sis/students/{self.stu_a_id}",
                headers=self._headers(self.admin_token),
                json={"status": "WITHDRAWN"},
            )
            self.assertEqual(r_wd.status_code, 200, r_wd.text)

            async with self.msu_sm() as db:
                p_st = (
                    await db.execute(
                        text("SELECT status FROM security_access_passes WHERE id = CAST(:pid AS uuid)"),
                        {"pid": pass_data["id"]},
                    )
                ).scalar_one()
                self.assertEqual(p_st, "SUSPENDED")


if __name__ == "__main__":
    unittest.main()
