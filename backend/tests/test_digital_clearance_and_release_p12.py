"""Real PostgreSQL Integration Tests: Platform Refinement Phase P12 (ZERO Mocks).

Verifies end-to-end against isolated live PostgreSQL databases (Control Plane `0014` +
isolated University `msu` & K-12 `alwaha` Tenant DBs at rev `0044_fixed_assets_custody_store_and_qr_maintenance`):
  1. Tenant migration head `0044_fixed_assets_custody_store_and_qr_maintenance`, table count parity,
     sector-adaptive stations, and strict cross-tenant isolation (`msu` vs `alwaha`).
  2. Hard Registrar Document Release Gate (`HTTP 409 CLEARANCE_INCOMPLETE`):
     - Issuing an official transcript/certificate without any clearance request returns `409 CLEARANCE_INCOMPLETE`.
     - Issuing while stations are `HOLD_ACTIVE` or `PENDING` returns `409 CLEARANCE_INCOMPLETE` with exact `blocking_stations`.
  3. Live Real-Data Hold Probes (`FINANCE_GL`, `LIBRARY`, `CAMPUS_SECURITY`):
     - Student with an unpaid `student_invoices` balance automatically gets `HOLD_ACTIVE` on `FINANCE_GL`;
       attempting to mark `FINANCE_GL` as `CLEARED` before settlement returns `409 FINANCE_HOLD_UNPAID`.
     - Student with an active unreturned `library_copy_loans` row gets `HOLD_ACTIVE` on `LIBRARY`;
       attempting to mark `LIBRARY` as `CLEARED` before return returns `409 LIBRARY_LOAN_UNRETURNED`.
     - After invoice payment & book return, `POST /requests/{id}/reprobe` automatically clears `FINANCE_GL` and `LIBRARY`!
     - Audited `WAIVED_OVERRIDE` requires mandatory `officer_notes` (rejecting blank with `422`) and allows authorized override.
  4. Automated Phase-P10 Security Pass & Pickup Escort Revocation on Completion:
     - Active student pass is `GRANTED` at Phase-P10 gate before clearance completion.
     - Completing final mandatory station transitions request to `APPROVED_COMPLETED`, sets `completed_at`,
       sets `security_passes_revoked = True`, suspends active `security_access_passes`, and deactivates
       `authorized_pickup_escorts`.
     - Subsequent Phase-P10 gate scan immediately returns `DENIED_SUSPENDED`!
  5. Official Document Issuance, Royal WeasyPrint `%PDF` Rendering & Public HMAC QR Verification:
     - Post-clearance `POST /documents/issue` succeeds (`201`) and returns `certificate_serial` + `hmac_sig`.
     - `GET /requests/{id}/clearance-form.pdf` & `GET /documents/{doc_id}/official.pdf` return valid `%PDF-` bytes.
     - Public zero-auth `GET /api/v1/public/verify-document` validates genuine HMAC serials (`valid=True`, `VALID`),
       rejects tampered signatures (`403 INVALID_SIGNATURE`), isolates cross-tenant serials (`404`), and
       immediately reflects `REVOKED` documents after `POST /documents/{doc_id}/revoke`.
"""
from __future__ import annotations

import os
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


class TestDigitalClearanceAndReleaseP12(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p12_ctrl_{self.suffix}"
        self.msu_db = f"test_p12_msu_{self.suffix}"
        self.alwaha_db = f"test_p12_alwaha_{self.suffix}"
        self.msu_slug = f"msu-p12-{self.suffix}"
        self.alwaha_slug = f"alwaha-p12-{self.suffix}"

        for dbn in (self.ctrl_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P12",
            name_ar="الجامعة التخصصية الحديثة P12",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            name_en="Al-Waha International School P12",
            name_ar="مدارس الواحة الدولية P12",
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
                            :slug, 'Modern Specialized University P12', 'الجامعة التخصصية الحديثة P12',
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
                            :slug, 'Al-Waha International School P12', 'مدارس الواحة الدولية P12',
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
        self.alwaha_engine = create_async_engine(
            _db_url_for(self.alwaha_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.msu_sm = async_sessionmaker(self.msu_engine, expire_on_commit=False)
        self.alwaha_sm = async_sessionmaker(self.alwaha_engine, expire_on_commit=False)

        self.msu_admin_id = await self._seed_admin_user(self.msu_sm, "admin@msu.edu")
        self.alwaha_admin_id = await self._seed_admin_user(self.alwaha_sm, "admin@alwaha.edu")

        self.msu_token, _, _ = create_access_token(
            tenant_id=self.msu_tid,
            user_id=self.msu_admin_id,
            campus_ids=[],
            roles=["SUPER_ADMIN", "SCHOOL_ADMIN", "REGISTRAR", "FINANCE_MANAGER"],
            extra_claims={"tenant_slug": self.msu_slug},
        )
        self.alwaha_token, _, _ = create_access_token(
            tenant_id=self.alwaha_tid,
            user_id=self.alwaha_admin_id,
            campus_ids=[],
            roles=["SUPER_ADMIN", "SCHOOL_ADMIN", "REGISTRAR", "FINANCE_MANAGER"],
            extra_claims={"tenant_slug": self.alwaha_slug},
        )

    async def _seed_admin_user(self, sm: async_sessionmaker, email: str) -> str:
        async with sm() as db:
            uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (
                            username, email, password_hash, full_name_en, full_name_ar, is_active
                        )
                        VALUES (:uname, :email, :pw, 'Clearance Admin', 'مدير إخلاء الطرف', TRUE)
                        RETURNING id::text
                        """
                    ),
                    {
                        "uname": email.split("@")[0] + "_" + uuid4().hex[:6],
                        "email": email,
                        "pw": hash_password("ClearanceP12!2026"),
                    },
                )
            ).scalar_one()
            role_row = (
                await db.execute(
                    text(
                        "SELECT id FROM roles WHERE code IN ('SUPER_ADMIN', 'PRINCIPAL', 'SCHOOL_ADMIN') ORDER BY code ASC LIMIT 1"
                    )
                )
            ).mappings().first()
            if role_row:
                await db.execute(
                    text(
                        "INSERT INTO user_role_assignments (user_id, role_id) VALUES (CAST(:uid AS uuid), :rid) ON CONFLICT DO NOTHING"
                    ),
                    {"uid": uid, "rid": role_row["id"]},
                )
            await db.commit()
            return uid

    async def _seed_student(
        self,
        sm: async_sessionmaker,
        *,
        adm_no: str,
        name_ar: str,
        name_en: str,
    ) -> str:
        async with sm() as db:
            sid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (
                            admission_no, full_name_ar, full_name_en,
                            date_of_birth, gender, qr_badge_token, status
                        )
                        VALUES (
                            :adm, :ar, :en, DATE '2004-03-15', 'MALE', :qr, 'ACTIVE'
                        )
                        RETURNING id::text
                        """
                    ),
                    {"adm": adm_no, "ar": name_ar, "en": name_en, "qr": f"QR-{adm_no}"},
                )
            ).scalar_one()
            await db.commit()
            return sid

    async def _seed_unpaid_invoice(
        self,
        sm: async_sessionmaker,
        *,
        student_id: str,
        amount: float,
    ) -> str:
        async with sm() as db:
            cid = (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
            ayid = (await db.execute(text("SELECT id::text FROM academic_years LIMIT 1"))).scalar_one()
            inv_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO student_invoices (
                            invoice_no, student_id, campus_id, academic_year_id,
                            gross_amount, discount_amount, net_amount, paid_amount,
                            credited_amount, due_date, status, currency_code, fx_rate_used, base_currency_amount
                        )
                        VALUES (
                            :ino, CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ayid AS uuid),
                            :amt, 0, :amt, 0,
                            0, :due, 'OVERDUE', 'YER', 1.0, :amt
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "ino": f"INV-P12-{uuid4().hex[:6].upper()}",
                        "sid": student_id,
                        "cid": cid,
                        "ayid": ayid,
                        "amt": amount,
                        "due": date.today() - timedelta(days=5),
                    },
                )
            ).scalar_one()
            await db.commit()
            return inv_id

    async def _seed_active_library_loan(
        self,
        sm: async_sessionmaker,
        *,
        student_id: str,
        student_name_en: str,
        student_name_ar: str,
    ) -> str:
        async with sm() as db:
            cid = (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
            col_id = (
                await db.execute(text("SELECT id::text FROM library_collections LIMIT 1"))
            ).scalar_one_or_none()
            if not col_id:
                col_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO library_collections (code, name_en, name_ar, scope_type, campus_id)
                            VALUES ('P12-LIB', 'P12 Library', 'مكتبة P12', 'TENANT', CAST(:cid AS uuid))
                            RETURNING id::text
                            """
                        ),
                        {"cid": cid},
                    )
                ).scalar_one()
            item_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO library_items (collection_id, ddc_code, title_en, title_ar, author_name, media_type)
                        VALUES (CAST(:col AS uuid), '005.1', 'Algorithms Reference', 'مرجع الخوارزميات', 'Cormen', 'PRINT')
                        RETURNING id::text
                        """
                    ),
                    {"col": col_id},
                )
            ).scalar_one()
            copy_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO library_copies (item_id, barcode, campus_id, status)
                        VALUES (CAST(:iid AS uuid), :bc, CAST(:cid AS uuid), 'LOANED')
                        RETURNING id::text
                        """
                    ),
                    {"iid": item_id, "bc": f"BC-{uuid4().hex[:8].upper()}", "cid": cid},
                )
            ).scalar_one()
            loan_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO library_copy_loans (
                            copy_id, item_id, collection_id, campus_id,
                            borrower_type, student_id, borrower_code,
                            borrower_name_en, borrower_name_ar,
                            due_date, status
                        )
                        VALUES (
                            CAST(:cp AS uuid), CAST(:iid AS uuid), CAST(:col AS uuid), CAST(:cid AS uuid),
                            'STUDENT', CAST(:sid AS uuid), 'STU-LIB-01',
                            :ben, :bar, :due, 'ACTIVE'
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "cp": copy_id,
                        "iid": item_id,
                        "col": col_id,
                        "cid": cid,
                        "sid": student_id,
                        "ben": student_name_en,
                        "bar": student_name_ar,
                        "due": date.today() + timedelta(days=7),
                    },
                )
            ).scalar_one()
            await db.commit()
            return loan_id

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm

        await invalidate_tenant_cache(self.msu_slug)
        await invalidate_tenant_cache(self.alwaha_slug)
        await dispose_all_engines()
        await self.msu_engine.dispose()
        await self.alwaha_engine.dispose()
        await self.test_ctrl_engine.dispose()

        for dbn in (self.msu_db, self.alwaha_db, self.ctrl_db):
            _drop_temp_db(dbn)

    async def test_e2e_clearance_live_probes_gate_revocation_pdfs_and_public_qr(self) -> None:
        msu_headers = {
            "Host": f"{self.msu_slug}.edu-ye.online",
            "Authorization": f"Bearer {self.msu_token}",
        }
        alwaha_headers = {
            "Host": f"{self.alwaha_slug}.edu-ye.online",
            "Authorization": f"Bearer {self.alwaha_token}",
        }

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Verify schema revision 0041 & table parity
            r_msu_db = await client.get("/api/v1/tenant-settings/database-status", headers=msu_headers)
            r_alw_db = await client.get("/api/v1/tenant-settings/database-status", headers=alwaha_headers)
            self.assertEqual(r_msu_db.status_code, 200, r_msu_db.text)
            self.assertEqual(r_alw_db.status_code, 200, r_alw_db.text)
            self.assertEqual(r_msu_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_alw_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_msu_db.json()["table_count"], r_alw_db.json()["table_count"])

            # Verify sector-adaptive stations seeded cleanly
            r_ov_msu = await client.get("/api/v1/clearance-release/overview", headers=msu_headers)
            self.assertEqual(r_ov_msu.status_code, 200, r_ov_msu.text)
            self.assertEqual(r_ov_msu.json()["sector"]["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertGreaterEqual(len(r_ov_msu.json()["stations"]), 6)

            # 2. Seed MSU graduating student with unpaid invoice, active library loan, and active P10 security pass
            grad_sid = await self._seed_student(
                self.msu_sm,
                adm_no="MSU-GRD-9001",
                name_ar="طارق علي الحمادي",
                name_en="Tariq Ali Al-Hammadi",
            )
            inv_id = await self._seed_unpaid_invoice(self.msu_sm, student_id=grad_sid, amount=45000.0)
            loan_id = await self._seed_active_library_loan(
                self.msu_sm,
                student_id=grad_sid,
                student_name_en="Tariq Ali Al-Hammadi",
                student_name_ar="طارق علي الحمادي",
            )

            # Create a Phase-P10 Gate & Student Smart Access Pass
            r_gate = await client.post(
                "/api/v1/facilities-security/gates",
                headers=msu_headers,
                json={
                    "gate_code": "MSU-MAIN-P12",
                    "name_ar": "بوابة الجامعة الرئيسية",
                    "name_en": "Main University Gate",
                    "gate_type": "MAIN_PEDESTRIAN",
                },
            )
            self.assertEqual(r_gate.status_code, 201, r_gate.text)
            gate_id = r_gate.json()["id"]

            r_pass = await client.post(
                "/api/v1/facilities-security/passes",
                headers=msu_headers,
                json={
                    "subject_type": "STUDENT",
                    "student_id": grad_sid,
                },
            )
            self.assertEqual(r_pass.status_code, 201, r_pass.text)
            pass_qr_token = r_pass.json()["signed_qr_token"]

            # Verify pass is GRANTED at campus gate BEFORE clearance completion
            r_scan_before = await client.post(
                f"/api/v1/facilities-security/gates/{gate_id}/verify-scan",
                headers=msu_headers,
                json={
                    "qr_token": pass_qr_token,
                    "direction": "ENTRY",
                    "client_event_uuid": f"p12-before-{uuid4().hex}",
                },
            )
            self.assertEqual(r_scan_before.status_code, 200, r_scan_before.text)
            self.assertEqual(r_scan_before.json()["decision"], "GRANTED")

            # 3. Attempting POST /documents/issue BEFORE any clearance request MUST return 409 CLEARANCE_INCOMPLETE
            r_doc_no_clr = await client.post(
                "/api/v1/clearance-release/documents/issue",
                headers=msu_headers,
                json={
                    "student_id": grad_sid,
                    "document_type": "GRADUATION_CERTIFICATE",
                },
            )
            self.assertEqual(r_doc_no_clr.status_code, 409, r_doc_no_clr.text)
            self.assertEqual(r_doc_no_clr.json()["detail"]["code"], "CLEARANCE_INCOMPLETE")

            # 4. Open GRADUATION clearance request -> live probes detect FINANCE_GL & LIBRARY holds!
            r_req = await client.post(
                "/api/v1/clearance-release/requests",
                headers=msu_headers,
                json={
                    "student_id": grad_sid,
                    "clearance_type": "GRADUATION",
                    "target_destination": "استلام وثيقة التخرج والسجل الأكاديمي",
                    "reason_notes": "تخرج الدفعة 2026",
                },
            )
            self.assertEqual(r_req.status_code, 201, r_req.text)
            req_data = r_req.json()
            req_id = req_data["id"]
            self.assertEqual(req_data["status"], "ON_HOLD")
            self.assertAlmostEqual(req_data["finance_snapshot_due"], 45000.0, places=2)

            signoffs_by_code = {s["station_code"]: s for s in req_data["signoffs"]}
            self.assertEqual(signoffs_by_code["FINANCE_GL"]["decision"], "HOLD_ACTIVE")
            self.assertEqual(signoffs_by_code["LIBRARY"]["decision"], "HOLD_ACTIVE")
            self.assertEqual(signoffs_by_code["CAMPUS_SECURITY"]["decision"], "PENDING")

            # Attempting to issue official transcript while ON_HOLD -> 409 CLEARANCE_INCOMPLETE with blocking_stations
            r_doc_hold = await client.post(
                "/api/v1/clearance-release/documents/issue",
                headers=msu_headers,
                json={
                    "student_id": grad_sid,
                    "clearance_request_id": req_id,
                    "document_type": "OFFICIAL_TRANSCRIPT",
                },
            )
            self.assertEqual(r_doc_hold.status_code, 409, r_doc_hold.text)
            self.assertEqual(r_doc_hold.json()["detail"]["code"], "CLEARANCE_INCOMPLETE")
            blocking_codes = {b["station_code"] for b in r_doc_hold.json()["detail"]["blocking_stations"]}
            self.assertIn("FINANCE_GL", blocking_codes)
            self.assertIn("LIBRARY", blocking_codes)

            # 5. Attempting to mark FINANCE_GL CLEARED before paying invoice -> 409 FINANCE_HOLD_UNPAID
            r_fin_block = await client.post(
                f"/api/v1/clearance-release/requests/{req_id}/stations/FINANCE_GL/decide",
                headers=msu_headers,
                json={"decision": "CLEARED", "officer_notes": "Trying premature clear"},
            )
            self.assertEqual(r_fin_block.status_code, 409, r_fin_block.text)
            self.assertEqual(r_fin_block.json()["detail"]["code"], "FINANCE_HOLD_UNPAID")

            # Attempting to mark LIBRARY CLEARED before returning book -> 409 LIBRARY_LOAN_UNRETURNED
            r_lib_block = await client.post(
                f"/api/v1/clearance-release/requests/{req_id}/stations/LIBRARY/decide",
                headers=msu_headers,
                json={"decision": "CLEARED", "officer_notes": "Trying premature library clear"},
            )
            self.assertEqual(r_lib_block.status_code, 409, r_lib_block.text)
            self.assertEqual(r_lib_block.json()["detail"]["code"], "LIBRARY_LOAN_UNRETURNED")

            # 6. Settle student invoice & return library book, then trigger LIVE RE-PROBE!
            async with self.msu_sm() as db:
                await db.execute(
                    text(
                        """
                        UPDATE student_invoices
                        SET paid_amount = net_amount, status = 'PAID', updated_at = NOW()
                        WHERE id = CAST(:iid AS uuid)
                        """
                    ),
                    {"iid": inv_id},
                )
                await db.execute(
                    text(
                        """
                        UPDATE library_copy_loans
                        SET returned_at = NOW(), status = 'RETURNED', updated_at = NOW()
                        WHERE id = CAST(:lid AS uuid)
                        """
                    ),
                    {"lid": loan_id},
                )
                await db.commit()

            r_reprobe = await client.post(
                f"/api/v1/clearance-release/requests/{req_id}/reprobe",
                headers=msu_headers,
            )
            self.assertEqual(r_reprobe.status_code, 200, r_reprobe.text)
            reprobed = r_reprobe.json()
            self.assertEqual(reprobed["finance_snapshot_due"], 0.0)
            re_map = {s["station_code"]: s for s in reprobed["signoffs"]}
            self.assertEqual(re_map["FINANCE_GL"]["decision"], "CLEARED")
            self.assertEqual(re_map["LIBRARY"]["decision"], "CLEARED")
            self.assertEqual(reprobed["status"], "PENDING_STATIONS")

            # 7. Complete remaining mandatory stations -> triggers APPROVED_COMPLETED & auto-revokes P10 pass!
            remaining = [
                s["station_code"]
                for s in reprobed["signoffs"]
                if s["is_mandatory"] and s["decision"] not in ("CLEARED", "WAIVED_OVERRIDE")
            ]
            last_res = None
            for scode in remaining:
                r_dec = await client.post(
                    f"/api/v1/clearance-release/requests/{req_id}/stations/{scode}/decide",
                    headers=msu_headers,
                    json={"decision": "CLEARED", "officer_notes": f"Verified & cleared {scode}"},
                )
                self.assertEqual(r_dec.status_code, 200, r_dec.text)
                last_res = r_dec.json()

            assert last_res is not None
            self.assertEqual(last_res["status"], "APPROVED_COMPLETED")
            self.assertIsNotNone(last_res["completed_at"])
            self.assertTrue(last_res["security_passes_revoked"])
            self.assertGreaterEqual(last_res["automation"]["revoked_passes_count"], 1)

            # 8. Verify Phase-P10 gate scan is NOW DENIED (DENIED_SUSPENDED) for the graduated student's pass!
            r_scan_after = await client.post(
                f"/api/v1/facilities-security/gates/{gate_id}/verify-scan",
                headers=msu_headers,
                json={
                    "qr_token": pass_qr_token,
                    "direction": "ENTRY",
                    "client_event_uuid": f"p12-after-{uuid4().hex}",
                },
            )
            self.assertEqual(r_scan_after.status_code, 200, r_scan_after.text)
            self.assertEqual(r_scan_after.json()["decision"], "DENIED_SUSPENDED")

            # 9. Issue Official Graduation Certificate & Official Transcript post-clearance
            r_issue = await client.post(
                "/api/v1/clearance-release/documents/issue",
                headers=msu_headers,
                json={
                    "student_id": grad_sid,
                    "clearance_request_id": req_id,
                    "document_type": "GRADUATION_CERTIFICATE",
                    "academic_summary": {"GPA": "3.92 / 4.00", "Honors": "First Class Honors"},
                },
            )
            self.assertEqual(r_issue.status_code, 201, r_issue.text)
            doc_data = r_issue.json()
            doc_id = doc_data["id"]
            serial = doc_data["certificate_serial"]
            sig = doc_data["hmac_sig"]
            self.assertIn(f"serial={serial}", doc_data["verify_url"])
            self.assertIn(f"sig={sig}", doc_data["verify_url"])

            # 10. Download WeasyPrint PDFs (`clearance-form.pdf` & `official.pdf`) -> valid %PDF bytes
            r_clr_pdf = await client.get(
                f"/api/v1/clearance-release/requests/{req_id}/clearance-form.pdf?locale=ar",
                headers=msu_headers,
            )
            self.assertEqual(r_clr_pdf.status_code, 200)
            self.assertTrue(r_clr_pdf.content.startswith(b"%PDF-"))
            self.assertGreater(len(r_clr_pdf.content), 2000)

            r_doc_pdf = await client.get(
                f"/api/v1/clearance-release/documents/{doc_id}/official.pdf?locale=ar",
                headers=msu_headers,
            )
            self.assertEqual(r_doc_pdf.status_code, 200)
            self.assertTrue(r_doc_pdf.content.startswith(b"%PDF-"))
            self.assertGreater(len(r_doc_pdf.content), 2000)

            # 11. Public ZERO-AUTH Cryptographic QR Verification (`/api/v1/public/verify-document`)
            r_pub_ok = await client.get(
                f"/api/v1/public/verify-document?tenant={self.msu_slug}&serial={serial}&sig={sig}"
            )
            self.assertEqual(r_pub_ok.status_code, 200, r_pub_ok.text)
            pub_body = r_pub_ok.json()
            self.assertTrue(pub_body["valid"])
            self.assertEqual(pub_body["status"], "VALID")
            self.assertEqual(pub_body["certificate_serial"], serial)
            self.assertEqual(pub_body["holder_name_ar"], "طارق علي الحمادي")
            self.assertNotIn("national_id", pub_body)

            # Tampered signature MUST be rejected with 403 INVALID_SIGNATURE
            bad_sig = ("0" if sig[0] != "0" else "f") + sig[1:]
            r_pub_bad = await client.get(
                f"/api/v1/public/verify-document?tenant={self.msu_slug}&serial={serial}&sig={bad_sig}"
            )
            self.assertEqual(r_pub_bad.status_code, 403, r_pub_bad.text)
            self.assertEqual(r_pub_bad.json()["detail"]["code"], "INVALID_SIGNATURE")

            # Cross-tenant isolation: querying alwaha tenant for msu's serial MUST return 404
            r_pub_xtenant = await client.get(
                f"/api/v1/public/verify-document?tenant={self.alwaha_slug}&serial={serial}&sig={sig}"
            )
            self.assertEqual(r_pub_xtenant.status_code, 404, r_pub_xtenant.text)

            # Revoke official document -> public endpoint immediately reflects REVOKED (valid=False)
            r_rev = await client.post(
                f"/api/v1/clearance-release/documents/{doc_id}/revoke",
                headers=msu_headers,
                json={"revoked_reason": "Superseded by amended honors degree"},
            )
            self.assertEqual(r_rev.status_code, 200, r_rev.text)
            self.assertEqual(r_rev.json()["status"], "REVOKED")

            r_pub_rev = await client.get(
                f"/api/v1/public/verify-document?tenant={self.msu_slug}&serial={serial}&sig={sig}"
            )
            self.assertEqual(r_pub_rev.status_code, 200, r_pub_rev.text)
            self.assertFalse(r_pub_rev.json()["valid"])
            self.assertEqual(r_pub_rev.json()["status"], "REVOKED")
            self.assertEqual(r_pub_rev.json()["revoked_reason"], "Superseded by amended honors degree")

            # 12. Test Audited WAIVED_OVERRIDE + K-12 Pickup Escort Deactivation + Cross-Tenant Isolation on Al-Waha
            alw_sid = await self._seed_student(
                self.alwaha_sm,
                adm_no="ALW-TRF-101",
                name_ar="يوسف أحمد السقاف",
                name_en="Yousef Ahmed Al-Saqqaf",
            )
            await self._seed_unpaid_invoice(self.alwaha_sm, student_id=alw_sid, amount=12000.0)

            # Add an active authorized pickup escort on Al-Waha
            r_esc = await client.post(
                "/api/v1/facilities-security/pickup-escorts",
                headers=alwaha_headers,
                json={
                    "student_id": alw_sid,
                    "full_name": "أحمد السقاف (الأب)",
                    "relation_ar": "الأب",
                    "phone": "777123456",
                    "pickup_pin": "4321",
                },
            )
            self.assertEqual(r_esc.status_code, 201, r_esc.text)
            escort_id = r_esc.json()["id"]

            r_alw_req = await client.post(
                "/api/v1/clearance-release/requests",
                headers=alwaha_headers,
                json={
                    "student_id": alw_sid,
                    "clearance_type": "TRANSFER_OUT",
                    "target_destination": "مدارس اليمن الدولية",
                },
            )
            self.assertEqual(r_alw_req.status_code, 201, r_alw_req.text)
            alw_req_id = r_alw_req.json()["id"]
            self.assertEqual(r_alw_req.json()["status"], "ON_HOLD")

            # WAIVED_OVERRIDE without reason -> 422 WAIVER_REASON_REQUIRED
            r_waive_no_reason = await client.post(
                f"/api/v1/clearance-release/requests/{alw_req_id}/stations/FINANCE_GL/decide",
                headers=alwaha_headers,
                json={"decision": "WAIVED_OVERRIDE", "officer_notes": ""},
            )
            self.assertEqual(r_waive_no_reason.status_code, 422, r_waive_no_reason.text)

            # WAIVED_OVERRIDE with valid audited reason -> 200
            r_waive_ok = await client.post(
                f"/api/v1/clearance-release/requests/{alw_req_id}/stations/FINANCE_GL/decide",
                headers=alwaha_headers,
                json={
                    "decision": "WAIVED_OVERRIDE",
                    "officer_notes": "Approved sibling scholarship waiver ref #FIN-2026-88",
                },
            )
            self.assertEqual(r_waive_ok.status_code, 200, r_waive_ok.text)

            # Clear remaining mandatory stations on Al-Waha -> deactivates pickup escort!
            alw_rem = [
                s["station_code"]
                for s in r_waive_ok.json()["signoffs"]
                if s["is_mandatory"] and s["decision"] not in ("CLEARED", "WAIVED_OVERRIDE")
            ]
            alw_final = None
            for scode in alw_rem:
                r_d = await client.post(
                    f"/api/v1/clearance-release/requests/{alw_req_id}/stations/{scode}/decide",
                    headers=alwaha_headers,
                    json={"decision": "CLEARED", "officer_notes": f"Cleared {scode}"},
                )
                self.assertEqual(r_d.status_code, 200, r_d.text)
                alw_final = r_d.json()
            assert alw_final is not None
            self.assertEqual(alw_final["status"], "APPROVED_COMPLETED")
            self.assertGreaterEqual(alw_final["automation"]["deactivated_escorts_count"], 1)

            # Verify escort is_active == False in Al-Waha DB
            async with self.alwaha_sm() as db:
                esc_active = (
                    await db.execute(
                        text("SELECT is_active FROM authorized_pickup_escorts WHERE id = CAST(:eid AS uuid)"),
                        {"eid": escort_id},
                    )
                ).scalar_one()
                self.assertFalse(esc_active)

            # Verify strict cross-tenant isolation: Al-Waha requests list contains ONLY Al-Waha's request
            r_alw_list = await client.get("/api/v1/clearance-release/requests", headers=alwaha_headers)
            self.assertEqual(r_alw_list.status_code, 200)
            alw_ids = {r["id"] for r in r_alw_list.json()["items"]}
            self.assertIn(alw_req_id, alw_ids)
            self.assertNotIn(req_id, alw_ids)


if __name__ == "__main__":
    unittest.main()
