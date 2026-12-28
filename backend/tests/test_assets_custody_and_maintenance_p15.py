"""Real PostgreSQL Integration Tests: Platform Refinement Phase P15 (ZERO Mocks).

Verifies end-to-end against isolated live PostgreSQL databases (Control Plane `0014` +
isolated University `msu` & K-12 `alwaha` Tenant DBs at rev `0044_fixed_assets_custody_store_and_qr_maintenance`):
  1. Tenant migration head `0044_fixed_assets_custody_store_and_qr_maintenance`, table count parity,
     immutable audit triggers on all 5 new tables, and sector-adaptive terminology (`COLLEGE_UNIVERSITY` vs `K12_SCHOOL`).
  2. Fixed asset creation, exact straight-line depreciation & net book value calculation,
     duplicate active custody prevention (`409 ASSET_ALREADY_IN_CUSTODY`), and non-operational
     asset custody rejection (`409 ASSET_NOT_OPERATIONAL`).
  3. End-to-End Phase-P12 Clearance Gate (`LABS` / `LABS_CUSTODY`):
     - Checking out lab equipment to a student triggers a live hold blocking `LABS` / `LABS_CUSTODY`
       sign-off with `HTTP 409 LAB_CUSTODY_UNRETURNED`.
     - Returning with a damage fee sets `DAMAGED_UNSETTLED` and keeps the hold active on reprobe & sign-off.
     - Calling `POST /custody/{id}/settle-damage` resolves the damage fee, after which
       `POST /api/v1/clearance-release/requests/{id}/reprobe` & `LABS_CUSTODY` sign-off succeed!
  4. Store SKU `STOCK_IN` & `ISSUE_SALE` movements enforce `409 INSUFFICIENT_STORE_STOCK` on
     over-issuance and honor `client_event_uuid` idempotent replay without double deduction.
  5. Tenant-bound HMAC-SHA256 Room QR token + `POST /tickets/scan-report` succeeds for valid tokens,
     rejects tampered and cross-tenant tokens with `403 INVALID_ROOM_QR_TOKEN`, marks linked asset
     `UNDER_MAINTENANCE` and restores `OPERATIONAL` upon resolution, and WeasyPrint
     `qr-plaque.pdf` & `register.pdf` return valid `%PDF-` bytes.
  6. Strict RBAC enforcement and cross-tenant isolation across `msu` and `alwaha`.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from datetime import date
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


class TestAssetsCustodyAndMaintenanceP15(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p15_ctrl_{self.suffix}"
        self.msu_db = f"test_p15_msu_{self.suffix}"
        self.alwaha_db = f"test_p15_alwaha_{self.suffix}"
        self.msu_slug = f"msu-p15-{self.suffix}"
        self.alwaha_slug = f"alwaha-p15-{self.suffix}"

        for dbn in (self.ctrl_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P15",
            name_ar="الجامعة التخصصية الحديثة P15",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            name_en="Al-Waha International School P15",
            name_ar="مدارس الواحة الدولية P15",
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
                            :slug, 'Modern Specialized University P15', 'الجامعة التخصصية الحديثة P15',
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
                            :slug, 'Al-Waha International School P15', 'مدارس الواحة الدولية P15',
                            'K12_SCHOOL', 'PRIVATE',
                            :host, :port, :db_name, :db_user, :pwd,
                            'disable', 'ACTIVE', 'ar', 'YER', '0044_fixed_assets_custody_store_and_qr_maintenance'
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

        self.alwaha_engine = create_async_engine(
            _db_url_for(self.alwaha_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.alwaha_sm = async_sessionmaker(self.alwaha_engine, expire_on_commit=False)

        self.msu_admin_uid = await self._ensure_user(
            self.msu_sm, username="msu_admin_p15", name_ar="مدير الجامعة", name_en="MSU Admin", role_code="SUPER_ADMIN"
        )
        self.msu_tech_uid = await self._ensure_user(
            self.msu_sm, username="msu_tech_p15", name_ar="فني الصيانة", name_en="Lab Technician", role_code="TRANSPORT_MANAGER"
        )
        self.msu_stu_uid = await self._ensure_user(
            self.msu_sm, username="msu_stu_p15", name_ar="طالب معامل", name_en="MSU Lab Student", role_code="STUDENT"
        )
        self.msu_parent_uid = await self._ensure_user(
            self.msu_sm, username="msu_parent_p15", name_ar="ولي أمر", name_en="Parent User", role_code="PARENT"
        )
        self.alwaha_admin_uid = await self._ensure_user(
            self.alwaha_sm, username="alwaha_admin_p15", name_ar="مدير الواحة", name_en="Al-Waha Admin", role_code="SUPER_ADMIN"
        )

        # Create a real student, building, and room on MSU and a room on Al-Waha
        self.msu_student_id = await self._create_student(
            self.msu_sm, admission_no=f"MSU-{self.suffix}", name_ar="خالد عبد الله", name_en="Khalid Abdullah", user_id=self.msu_stu_uid
        )
        self.msu_room_id = await self._create_building_and_room(
            self.msu_sm, bldg_code="BLDG-SCI", room_code="LAB-301", name_ar="معمل الفيزياء والكيمياء", name_en="Physics & Chemistry Lab"
        )
        self.alwaha_room_id = await self._create_building_and_room(
            self.alwaha_sm, bldg_code="BLDG-K12", room_code="CLS-102", name_ar="الصف العاشر أ", name_en="Grade 10 Classroom A"
        )

        self.msu_admin_token, _, _ = create_access_token(
            user_id=self.msu_admin_uid, tenant_id=self.msu_tid, campus_ids=[], roles=["SUPER_ADMIN"]
        )
        self.msu_student_token, _, _ = create_access_token(
            user_id=self.msu_stu_uid,
            tenant_id=self.msu_tid,
            campus_ids=[],
            roles=["STUDENT"],
        )
        self.msu_parent_token, _, _ = create_access_token(
            user_id=self.msu_parent_uid,
            tenant_id=self.msu_tid,
            campus_ids=[],
            roles=["PARENT"],
        )
        self.alwaha_admin_token, _, _ = create_access_token(
            user_id=self.alwaha_admin_uid, tenant_id=self.alwaha_tid, campus_ids=[], roles=["SUPER_ADMIN"]
        )

    async def _ensure_user(
        self, sm, *, username: str, name_ar: str, name_en: str, role_code: str
    ) -> str:
        async with sm() as db:
            uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_ar, full_name_en, is_active)
                        VALUES (:un, :em, :ph, :ar, :en, TRUE)
                        RETURNING id::text
                        """
                    ),
                    {
                        "un": username,
                        "em": f"{username}@test.edu-ye.online",
                        "ph": hash_password("TestPass123!"),
                        "ar": name_ar,
                        "en": name_en,
                    },
                )
            ).scalar_one()
            rid = (
                await db.execute(text("SELECT id::text FROM roles WHERE code = :rc LIMIT 1"), {"rc": role_code})
            ).scalar_one_or_none()
            if rid:
                await db.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                        VALUES (CAST(:u AS uuid), CAST(:r AS uuid), NULL)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"u": uid, "r": rid},
                )
            await db.commit()
            return uid

    async def _create_student(
        self, sm, *, admission_no: str, name_ar: str, name_en: str, user_id: str | None = None
    ) -> str:
        async with sm() as db:
            sid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (
                            user_id, admission_no, full_name_ar, full_name_en,
                            date_of_birth, gender, qr_badge_token, status
                        )
                        VALUES (
                            CAST(:uid AS uuid), :adm, :ar, :en,
                            DATE '2004-03-15', 'MALE', :qr, 'ACTIVE'
                        )
                        RETURNING id::text
                        """
                    ),
                    {"uid": user_id, "adm": admission_no, "ar": name_ar, "en": name_en, "qr": f"QR-{admission_no}"},
                )
            ).scalar_one()
            await db.commit()
            return sid

    async def _create_building_and_room(
        self, sm, *, bldg_code: str, room_code: str, name_ar: str, name_en: str
    ) -> str:
        async with sm() as db:
            campus_id = (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
            bid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO facility_buildings (campus_id, code, name_ar, name_en, floors_count)
                        VALUES (CAST(:cid AS uuid), :code, :ar, :en, 3)
                        ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                        RETURNING id::text
                        """
                    ),
                    {"cid": campus_id, "code": bldg_code, "ar": f"مبنى {bldg_code}", "en": f"Building {bldg_code}"},
                )
            ).scalar_one()
            rid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO facility_rooms (
                            building_id, room_code, name_ar, name_en, room_type,
                            floor_number, seating_capacity, exam_capacity
                        )
                        VALUES (
                            CAST(:bid AS uuid), :rcode, :ar, :en, 'SCIENCE_LAB',
                            1, 32, 16
                        )
                        ON CONFLICT (building_id, room_code) DO UPDATE SET name_en = EXCLUDED.name_en
                        RETURNING id::text
                        """
                    ),
                    {"bid": bid, "rcode": room_code, "ar": name_ar, "en": name_en},
                )
            ).scalar_one()
            await db.commit()
            return rid

    async def asyncTearDown(self) -> None:
        # Strict Test-Pool Hygiene: invalidate caches BEFORE dispose_all_engines()!
        for slug in (self.msu_slug, self.alwaha_slug):
            try:
                await invalidate_tenant_cache(slug, None)
            except Exception:
                pass
        await dispose_all_engines()

        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm

        await self.msu_engine.dispose()
        await self.alwaha_engine.dispose()
        await self.test_ctrl_engine.dispose()

        for dbn in (self.msu_db, self.alwaha_db, self.ctrl_db):
            _drop_temp_db(dbn)

    async def test_e2e_assets_custody_p12_clearance_store_qr_maintenance_pdfs_rbac_and_isolation(self) -> None:
        msu_admin_hdr = {"Host": f"{self.msu_slug}.edu-ye.online", "Authorization": f"Bearer {self.msu_admin_token}"}
        msu_student_hdr = {"Host": f"{self.msu_slug}.edu-ye.online", "Authorization": f"Bearer {self.msu_student_token}"}
        msu_parent_hdr = {"Host": f"{self.msu_slug}.edu-ye.online", "Authorization": f"Bearer {self.msu_parent_token}"}
        alwaha_admin_hdr = {"Host": f"{self.alwaha_slug}.edu-ye.online", "Authorization": f"Bearer {self.alwaha_admin_token}"}

        # 1. Verify audit triggers exist on all 5 new Phase-P15 tables
        async with self.msu_sm() as db:
            trgs = (
                await db.execute(
                    text(
                        """
                        SELECT event_object_table
                        FROM information_schema.triggers
                        WHERE trigger_name LIKE 'trg_audit_%'
                          AND event_object_table IN (
                              'facility_fixed_assets',
                              'asset_custody_assignments',
                              'campus_store_items',
                              'campus_store_movements',
                              'room_maintenance_tickets'
                          )
                        """
                    )
                )
            ).scalars().all()
            self.assertEqual(
                set(trgs),
                {
                    "facility_fixed_assets",
                    "asset_custody_assignments",
                    "campus_store_items",
                    "campus_store_movements",
                    "room_maintenance_tickets",
                },
            )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1b. Schema parity & sector-adaptive terminology
            r_msu_db = await client.get("/api/v1/tenant-settings/database-status", headers=msu_admin_hdr)
            r_alw_db = await client.get("/api/v1/tenant-settings/database-status", headers=alwaha_admin_hdr)
            self.assertEqual(r_msu_db.status_code, 200, r_msu_db.text)
            self.assertEqual(r_alw_db.status_code, 200, r_alw_db.text)
            self.assertEqual(r_msu_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_alw_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_msu_db.json()["table_count"], r_alw_db.json()["table_count"])

            r_ov_msu = await client.get("/api/v1/assets-maintenance/overview", headers=msu_admin_hdr)
            r_ov_alw = await client.get("/api/v1/assets-maintenance/overview", headers=alwaha_admin_hdr)
            self.assertEqual(r_ov_msu.status_code, 200, r_ov_msu.text)
            self.assertEqual(r_ov_alw.status_code, 200, r_ov_alw.text)
            self.assertEqual(r_ov_msu.json()["sector"]["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertIn("المعامل والأجهزة العلمية", r_ov_msu.json()["sector"]["custody_tab_ar"])
            self.assertEqual(r_ov_alw.json()["sector"]["institution_type"], "K12_SCHOOL")
            self.assertIn("الكتب والزي المدرسي", r_ov_alw.json()["sector"]["store_tab_ar"])

            # 2. Fixed Asset Creation & Exact Straight-Line Depreciation / Net Book Value
            today = date.today()
            purchase_12m_ago = date(today.year - 1, today.month, min(today.day, 28))
            r_ast = await client.post(
                "/api/v1/assets-maintenance/assets",
                headers=msu_admin_hdr,
                json={
                    "asset_tag": "AST-SPEC-900",
                    "serial_number": "SN-SPEC-900-XYZ",
                    "name_ar": "مطياف ضوئي رقمي للبحث العلمي",
                    "name_en": "Digital UV-Vis Spectrophotometer",
                    "category": "LAB_EQUIPMENT",
                    "room_id": self.msu_room_id,
                    "purchase_date": purchase_12m_ago.isoformat(),
                    "purchase_cost": 1200000,
                    "salvage_value": 120000,
                    "useful_life_months": 60,
                    "custody_eligible": True,
                },
            )
            self.assertEqual(r_ast.status_code, 201, r_ast.text)
            asset = r_ast.json()
            asset_id = asset["id"]
            # Depreciable base = 1,080,000 / 60m = 18,000/month; 12 months elapsed => 216,000 accum depr, NBV = 984,000
            self.assertEqual(asset["months_elapsed"], 12)
            self.assertAlmostEqual(asset["monthly_depreciation"], 18000.0, places=2)
            self.assertAlmostEqual(asset["accumulated_depreciation"], 216000.0, places=2)
            self.assertAlmostEqual(asset["net_book_value"], 984000.0, places=2)

            # 3. Custody Checkout + Duplicate Active Custody Prevention (409 ASSET_ALREADY_IN_CUSTODY)
            r_co = await client.post(
                "/api/v1/assets-maintenance/custody/checkout",
                headers=msu_admin_hdr,
                json={
                    "asset_id": asset_id,
                    "holder_type": "STUDENT",
                    "student_id": self.msu_student_id,
                    "notes": "Senior lab capstone checkout",
                },
            )
            self.assertEqual(r_co.status_code, 201, r_co.text)
            custody = r_co.json()
            custody_id = custody["id"]
            self.assertEqual(custody["status"], "ACTIVE")
            self.assertTrue(custody["blocks_clearance"])

            r_dup_co = await client.post(
                "/api/v1/assets-maintenance/custody/checkout",
                headers=msu_admin_hdr,
                json={
                    "asset_id": asset_id,
                    "holder_type": "STAFF",
                    "user_id": self.msu_tech_uid,
                },
            )
            self.assertEqual(r_dup_co.status_code, 409, r_dup_co.text)
            self.assertEqual(r_dup_co.json()["detail"]["code"], "ASSET_ALREADY_IN_CUSTODY")

            # 4. END-TO-END PHASE-P12 CLEARANCE GATE (LABS / LABS_CUSTODY HOLD)
            r_clr = await client.post(
                "/api/v1/clearance-release/requests",
                headers=msu_admin_hdr,
                json={
                    "student_id": self.msu_student_id,
                    "clearance_type": "GRADUATION",
                    "target_destination": "Alumni Graduation",
                },
            )
            self.assertEqual(r_clr.status_code, 201, r_clr.text)
            clr_data = r_clr.json()
            clr_id = clr_data["id"]
            self.assertTrue(clr_data["probes"]["labs_custody"]["blocked"])
            labs_signoff = next(s for s in clr_data["signoffs"] if s["station_code"] == "LABS_CUSTODY")
            self.assertEqual(labs_signoff["decision"], "HOLD_ACTIVE")

            # Attempt to clear LABS_CUSTODY (and LABS alias) while asset is still checked out -> 409 LAB_CUSTODY_UNRETURNED
            r_blk1 = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/stations/LABS_CUSTODY/decide",
                headers=msu_admin_hdr,
                json={"decision": "CLEARED"},
            )
            self.assertEqual(r_blk1.status_code, 409, r_blk1.text)
            self.assertEqual(r_blk1.json()["detail"]["code"], "LAB_CUSTODY_UNRETURNED")

            r_blk_alias = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/stations/LABS/decide",
                headers=msu_admin_hdr,
                json={"decision": "CLEARED"},
            )
            self.assertEqual(r_blk_alias.status_code, 409, r_blk_alias.text)
            self.assertEqual(r_blk_alias.json()["detail"]["code"], "LAB_CUSTODY_UNRETURNED")

            # Return asset WITH damage fee -> DAMAGED_UNSETTLED keeps hold active!
            r_ret = await client.post(
                f"/api/v1/assets-maintenance/custody/{custody_id}/return",
                headers=msu_admin_hdr,
                json={
                    "return_condition": "MINOR_WEAR",
                    "damage_fee_due": 25000,
                    "notes": "Cracked optical cuvette holder",
                },
            )
            self.assertEqual(r_ret.status_code, 200, r_ret.text)
            self.assertEqual(r_ret.json()["status"], "DAMAGED_UNSETTLED")
            self.assertTrue(r_ret.json()["blocks_clearance"])

            # Reprobe & signoff must STILL block while damage fee is unpaid
            r_reprobe_1 = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/reprobe",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_reprobe_1.status_code, 200, r_reprobe_1.text)
            self.assertTrue(r_reprobe_1.json()["probes"]["labs_custody"]["blocked"])
            self.assertAlmostEqual(r_reprobe_1.json()["probes"]["labs_custody"]["hold_amount"], 25000.0, places=2)

            r_blk2 = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/stations/LABS_CUSTODY/decide",
                headers=msu_admin_hdr,
                json={"decision": "CLEARED"},
            )
            self.assertEqual(r_blk2.status_code, 409, r_blk2.text)
            self.assertEqual(r_blk2.json()["detail"]["code"], "LAB_CUSTODY_UNRETURNED")

            # Settle damage fee -> status transitions to RETURNED, damage_fee_paid = True
            r_settle = await client.post(
                f"/api/v1/assets-maintenance/custody/{custody_id}/settle-damage",
                headers=msu_admin_hdr,
                json={"payment_reference": "RCPT-LAB-778", "notes": "Paid at bursar"},
            )
            self.assertEqual(r_settle.status_code, 200, r_settle.text)
            self.assertEqual(r_settle.json()["status"], "RETURNED")
            self.assertTrue(r_settle.json()["damage_fee_paid"])
            self.assertFalse(r_settle.json()["blocks_clearance"])

            # Reprobe now clears the LABS_CUSTODY hold automatically & explicit signoff succeeds!
            r_reprobe_2 = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/reprobe",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_reprobe_2.status_code, 200, r_reprobe_2.text)
            self.assertFalse(r_reprobe_2.json()["probes"]["labs_custody"]["blocked"])
            labs_after = next(s for s in r_reprobe_2.json()["signoffs"] if s["station_code"] == "LABS_CUSTODY")
            self.assertEqual(labs_after["decision"], "CLEARED")

            r_sign_ok = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/stations/LABS_CUSTODY/decide",
                headers=msu_admin_hdr,
                json={"decision": "CLEARED", "officer_notes": "Verified returned and damage settled"},
            )
            self.assertEqual(r_sign_ok.status_code, 200, r_sign_ok.text)

            # 5. Store Inventory: SKU Creation, Stock-In, Over-Issue 409, Idempotent Replay
            r_sku = await client.post(
                "/api/v1/assets-maintenance/store/items",
                headers=msu_admin_hdr,
                json={
                    "sku": "SPR-LAMP-P15",
                    "name_ar": "مصباح جهاز مطياف احتياطي",
                    "name_en": "Replacement Spectrophotometer Lamp",
                    "item_category": "MAINTENANCE_SPARE",
                    "unit_price": 15000,
                    "stock_on_hand": 5,
                    "reorder_threshold": 3,
                },
            )
            self.assertEqual(r_sku.status_code, 201, r_sku.text)
            sku_id = r_sku.json()["id"]

            r_in = await client.post(
                "/api/v1/assets-maintenance/store/movements",
                headers=msu_admin_hdr,
                json={
                    "item_id": sku_id,
                    "movement_type": "STOCK_IN",
                    "quantity": 5,
                    "client_event_uuid": f"ev-in-{self.suffix}",
                    "notes": "Supplier delivery",
                },
            )
            self.assertEqual(r_in.status_code, 201, r_in.text)
            self.assertEqual(r_in.json()["stock_on_hand"], 10)
            self.assertFalse(r_in.json()["idempotent_replay"])

            # Idempotent replay with same client_event_uuid must NOT increment stock again
            r_in_replay = await client.post(
                "/api/v1/assets-maintenance/store/movements",
                headers=msu_admin_hdr,
                json={
                    "item_id": sku_id,
                    "movement_type": "STOCK_IN",
                    "quantity": 5,
                    "client_event_uuid": f"ev-in-{self.suffix}",
                    "notes": "Duplicate retry",
                },
            )
            self.assertEqual(r_in_replay.status_code, 201, r_in_replay.text)
            self.assertTrue(r_in_replay.json()["idempotent_replay"])
            self.assertEqual(r_in_replay.json()["stock_on_hand"], 10)

            # Over-issuance must fail with 409 INSUFFICIENT_STORE_STOCK
            r_over = await client.post(
                "/api/v1/assets-maintenance/store/movements",
                headers=msu_admin_hdr,
                json={
                    "item_id": sku_id,
                    "movement_type": "ISSUE_SALE",
                    "quantity": 11,
                    "recipient_student_id": self.msu_student_id,
                },
            )
            self.assertEqual(r_over.status_code, 409, r_over.text)
            self.assertEqual(r_over.json()["detail"]["code"], "INSUFFICIENT_STORE_STOCK")

            # Valid ISSUE_SALE deducts stock cleanly (10 - 3 = 7)
            r_out = await client.post(
                "/api/v1/assets-maintenance/store/movements",
                headers=msu_admin_hdr,
                json={
                    "item_id": sku_id,
                    "movement_type": "ISSUE_SALE",
                    "quantity": 3,
                    "recipient_student_id": self.msu_student_id,
                    "client_event_uuid": f"ev-out-{self.suffix}",
                },
            )
            self.assertEqual(r_out.status_code, 201, r_out.text)
            self.assertEqual(r_out.json()["stock_on_hand"], 7)

            # 6. Scan-to-Report QR Room Maintenance & Cross-Tenant / Tamper Rejection
            r_qr_msu = await client.get(
                f"/api/v1/assets-maintenance/rooms/{self.msu_room_id}/qr-token",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_qr_msu.status_code, 200, r_qr_msu.text)
            msu_qr_token = r_qr_msu.json()["qr_token"]
            self.assertTrue(msu_qr_token.startswith(f"eduerp-room-mnt://v1/{self.msu_slug}/"))

            r_qr_alw = await client.get(
                f"/api/v1/assets-maintenance/rooms/{self.alwaha_room_id}/qr-token",
                headers=alwaha_admin_hdr,
            )
            self.assertEqual(r_qr_alw.status_code, 200, r_qr_alw.text)
            alwaha_qr_token = r_qr_alw.json()["qr_token"]

            # Tampered QR token -> 403 INVALID_ROOM_QR_TOKEN
            r_tamp = await client.post(
                "/api/v1/assets-maintenance/tickets/scan-report",
                headers=msu_student_hdr,
                json={
                    "qr_token": msu_qr_token[:-4] + "0000",
                    "issue_category": "PROJECTOR",
                    "priority": "HIGH",
                    "title": "Tampered QR test",
                },
            )
            self.assertEqual(r_tamp.status_code, 403, r_tamp.text)
            self.assertEqual(r_tamp.json()["detail"]["code"], "INVALID_ROOM_QR_TOKEN")

            # Cross-tenant QR token (Al-Waha room QR submitted on MSU) -> 403 INVALID_ROOM_QR_TOKEN
            r_xtenant_qr = await client.post(
                "/api/v1/assets-maintenance/tickets/scan-report",
                headers=msu_admin_hdr,
                json={
                    "qr_token": alwaha_qr_token,
                    "issue_category": "AC_HVAC",
                    "priority": "MEDIUM",
                    "title": "Cross-tenant QR test",
                },
            )
            self.assertEqual(r_xtenant_qr.status_code, 403, r_xtenant_qr.text)
            self.assertEqual(r_xtenant_qr.json()["detail"]["code"], "INVALID_ROOM_QR_TOKEN")

            # Valid QR scan-report by Student (with maintenance.tickets.report) succeeds & marks asset UNDER_MAINTENANCE
            r_scan = await client.post(
                "/api/v1/assets-maintenance/tickets/scan-report",
                headers=msu_student_hdr,
                json={
                    "qr_token": msu_qr_token,
                    "asset_id": asset_id,
                    "issue_category": "LAB_INSTRUMENT",
                    "priority": "CRITICAL_SAFETY",
                    "title": "Spectrophotometer power supply flickering",
                    "description": "Scanned lab wall QR plaque immediately",
                },
            )
            self.assertEqual(r_scan.status_code, 201, r_scan.text)
            ticket = r_scan.json()
            ticket_id = ticket["id"]
            self.assertTrue(ticket["reported_via_qr"])
            self.assertEqual(ticket["status"], "OPEN")

            # Asset under maintenance cannot be checked out for custody -> 409 ASSET_NOT_OPERATIONAL
            r_co_mnt = await client.post(
                "/api/v1/assets-maintenance/custody/checkout",
                headers=msu_admin_hdr,
                json={
                    "asset_id": asset_id,
                    "holder_type": "STAFF",
                    "user_id": self.msu_tech_uid,
                },
            )
            self.assertEqual(r_co_mnt.status_code, 409, r_co_mnt.text)
            self.assertEqual(r_co_mnt.json()["detail"]["code"], "ASSET_NOT_OPERATIONAL")

            # Resolve ticket consuming 1 spare part from store -> restores asset to OPERATIONAL & deducts spare stock (7 -> 6)
            r_res = await client.patch(
                f"/api/v1/assets-maintenance/tickets/{ticket_id}/status",
                headers=msu_admin_hdr,
                json={
                    "status": "RESOLVED",
                    "assigned_to_user_id": self.msu_tech_uid,
                    "spare_item_id": sku_id,
                    "spare_quantity": 1,
                    "resolution_notes": "Replaced lamp module and tested voltage stability",
                },
            )
            self.assertEqual(r_res.status_code, 200, r_res.text)
            self.assertEqual(r_res.json()["status"], "RESOLVED")
            self.assertAlmostEqual(r_res.json()["repair_cost"], 15000.0, places=2)

            r_assets_after = await client.get("/api/v1/assets-maintenance/assets", headers=msu_admin_hdr)
            restored_ast = next(a for a in r_assets_after.json()["items"] if a["id"] == asset_id)
            self.assertEqual(restored_ast["condition_status"], "OPERATIONAL")

            # 7. Branded WeasyPrint PDFs (`register.pdf` & `qr-plaque.pdf`) return valid `%PDF-` bytes
            r_pdf_reg = await client.get(
                "/api/v1/assets-maintenance/assets/register.pdf?locale=ar",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_pdf_reg.status_code, 200, r_pdf_reg.text)
            self.assertIn("application/pdf", r_pdf_reg.headers.get("content-type", ""))
            self.assertTrue(r_pdf_reg.content.startswith(b"%PDF-"))

            r_pdf_qr = await client.get(
                f"/api/v1/assets-maintenance/rooms/{self.msu_room_id}/qr-plaque.pdf?locale=en",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_pdf_qr.status_code, 200, r_pdf_qr.text)
            self.assertIn("application/pdf", r_pdf_qr.headers.get("content-type", ""))
            self.assertTrue(r_pdf_qr.content.startswith(b"%PDF-"))

            # 8. Strict RBAC Enforcement & Cross-Tenant Isolation
            r_forb_ast = await client.post(
                "/api/v1/assets-maintenance/assets",
                headers=msu_student_hdr,
                json={"asset_tag": "UNAUTH-1", "name_ar": "ممنوع", "name_en": "Forbidden"},
            )
            self.assertEqual(r_forb_ast.status_code, 403)

            r_forb_parent = await client.get(
                "/api/v1/assets-maintenance/overview",
                headers=msu_parent_hdr,
            )
            self.assertEqual(r_forb_parent.status_code, 403)

            r_forb_tkt = await client.patch(
                f"/api/v1/assets-maintenance/tickets/{ticket_id}/status",
                headers=msu_student_hdr,
                json={"status": "VERIFIED_CLOSED"},
            )
            self.assertEqual(r_forb_tkt.status_code, 403)

            # Cross-tenant isolation: Al-Waha cannot see MSU asset, custody, store SKU, or ticket
            r_alw_assets = await client.get("/api/v1/assets-maintenance/assets", headers=alwaha_admin_hdr)
            self.assertNotIn("AST-SPEC-900", [a["asset_tag"] for a in r_alw_assets.json()["items"]])
            r_alw_store = await client.get("/api/v1/assets-maintenance/store/items", headers=alwaha_admin_hdr)
            self.assertNotIn("SPR-LAMP-P15", [i["sku"] for i in r_alw_store.json()["items"]])
            r_alw_tkts = await client.get("/api/v1/assets-maintenance/tickets", headers=alwaha_admin_hdr)
            self.assertNotIn(ticket_id, [t["id"] for t in r_alw_tkts.json()["items"]])


if __name__ == "__main__":
    unittest.main()
