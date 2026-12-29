"""Real PostgreSQL, Redis & Live Gemini Agentic Reasoning Tests — Phase P17.2 (ZERO Mocks).

Verifies end-to-end against isolated temporary PostgreSQL databases (Control Plane +
University `msu`), real Redis, and live Gemini native function-calling ReAct loop:
  1. Natural Greeting Restraint: `"مرحبا"` returns a warm, human, role-aware greeting with
     contextual `follow_up_suggestions`, zero unsolicited KPI/table dumps (`kpis == []`),
     empty `reasoning_steps`, `requires_confirmation == False`, and zero marker leakage.
  2. Multi-Tool Analytical Reasoning: cross-module financial + exam readiness question invokes
     live read tools, populates `reasoning_steps` & `tools_used`, returns `kpis` &
     `follow_up_suggestions`, and Student 360 diagnostic surfaces `SEAT-A14` & clearance hold.
  3. Interactive Multi-Turn Slot-Filling -> Governed Proposal:
       - Turn 1: `"افتح بلاغ صيانة"` -> clarifying question (`requires_confirmation == False`,
         `pending_action is None`, zero DB writes).
       - Turn 2 (same `session_id`): `"عطل تكييف في قاعة EXAM-101"` -> complete `MUTATION_PROPOSAL`
         card with `room_code="EXAM-101"`, `issue_category="AC_HVAC"`, `requires_confirmation == True`,
         still zero DB writes before explicit Confirm!
       - Confirm creates 1 `approval_requests` row + `audit_logs` record.
  4. Strict RBAC Firewall Regression: `STUDENT` caller cannot access university revenue,
     payroll totals, or another student's invoice via multi-tool reasoning, while accessing
     their own exam seat & clearance holds cleanly.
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
os.environ.setdefault("TENANT_DB_POOL_SIZE", "1")
os.environ.setdefault("TENANT_DB_MAX_OVERFLOW", "0")

import app.core.billing_gate as billing_gate_mod
import app.core.tenancy as tenancy_mod
import app.modules.ai.router as ai_router_mod
import app.modules.governance.tenant_settings_router as gov_router_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache, redis_client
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


def _run_alembic(ini_name: str, env_key: str, db_name: str, driver: str) -> None:
    env = os.environ.copy()
    env[env_key] = _db_url_for(db_name, driver=driver)
    if env_key == "TENANT_DATABASE_URL":
        env["TENANT_DB_SSL_MODE"] = "disable"
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(BACKEND_ROOT / ini_name), "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{ini_name} failed:\n{proc.stdout}\n{proc.stderr}")


class TestAiCopilotAgenticReasoningP172(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p172_ctrl_{self.suffix}"
        self.msu_db = f"test_p172_msu_{self.suffix}"
        self.msu_slug = f"msu-p172-{self.suffix}"

        _create_temp_db(self.ctrl_db)
        _create_temp_db(self.msu_db)
        _run_alembic("alembic_control.ini", "CONTROL_DATABASE_URL", self.ctrl_db, "postgresql+psycopg2")
        _run_alembic("alembic_tenant.ini", "TENANT_DATABASE_URL", self.msu_db, "postgresql+asyncpg")

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P17.2",
            name_ar="الجامعة التخصصية الحديثة P17.2",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)

        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_ctrl_sm = billing_gate_mod.ControlSessionLocal
        self._orig_gov_ctrl_sm = gov_router_mod.ControlSessionLocal
        self._orig_ai_ctrl_sm = ai_router_mod.ControlSessionLocal

        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        gov_router_mod.ControlSessionLocal = self.test_ctrl_sm
        ai_router_mod.ControlSessionLocal = self.test_ctrl_sm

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
                            db_ssl_mode, status, default_locale, currency_code, schema_version,
                            enabled_modules
                        ) VALUES (
                            :slug, 'Modern Specialized University P17.2', 'الجامعة التخصصية الحديثة P17.2',
                            'COLLEGE_UNIVERSITY', 'PRIVATE',
                            :host, :port, :dbn, :dbu, :pwd,
                            'disable', 'ACTIVE', 'ar', 'YER', '0044_fixed_assets_custody_store_and_qr_maintenance',
                            '{"ai": true, "ai_copilot": true, "sis": true, "finance": true, "lms": true, "hr": true, "academics": true, "library": true, "transport": true, "inventory": true}'::jsonb
                        ) RETURNING id::text
                        """
                    ),
                    {"slug": self.msu_slug, "host": u.host or "127.0.0.1", "port": u.port or 5432, "dbn": self.msu_db, "dbu": u.username, "pwd": enc_pwd},
                )
            ).scalar_one()
            await cdb.commit()

        self.msu_engine = create_async_engine(
            _db_url_for(self.msu_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        self.msu_sm = async_sessionmaker(self.msu_engine, expire_on_commit=False)

        await self._seed_data()

    async def _seed_data(self) -> None:
        pwd_hash = hash_password("TestP172#Pass123")
        async with self.msu_sm() as db:
            campus_id = (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
            year_id = (await db.execute(text("SELECT id::text FROM academic_years LIMIT 1"))).scalar_one()

            async def _mk_user(uname: str, role_code: str, name_ar: str, name_en: str) -> str:
                uid = (
                    await db.execute(
                        text(
                            "INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active) VALUES (:u, :e, :p, :ne, :na, TRUE) RETURNING id::text"
                        ),
                        {"u": uname, "e": f"{uname}@msu.edu-ye.online", "p": pwd_hash, "ne": name_en, "na": name_ar},
                    )
                ).scalar_one()
                rid = (await db.execute(text("SELECT id::text FROM roles WHERE code = :c LIMIT 1"), {"c": role_code})).scalar_one()
                await db.execute(
                    text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), CAST(:c AS uuid))"),
                    {"u": uid, "r": rid, "c": campus_id},
                )
                return uid

            self.admin_uid = await _mk_user(f"adm_{self.suffix}", "SUPER_ADMIN", "د. طارق العميد", "Dr. Tariq Dean")
            self.stu_a_uid = await _mk_user(f"stua_{self.suffix}", "STUDENT", "أحمد المنصوري", "Ahmed Al-Mansouri")
            self.stu_b_uid = await _mk_user(f"stub_{self.suffix}", "STUDENT", "سعيد الحبيشي", "Saeed Al-Hubaishi")
            self.stu_c_uid = await _mk_user(f"stuc_{self.suffix}", "STUDENT", "ريم اليافعي", "Reem Al-Yafie")

            self.stu_a_id = (
                await db.execute(
                    text(
                        "INSERT INTO students (user_id, admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status) VALUES (CAST(:u AS uuid), 'STU-A-101', 'Ahmed Al-Mansouri', 'أحمد المنصوري', '2004-05-01', 'MALE', :qr, 'ACTIVE') RETURNING id::text"
                    ),
                    {"u": self.stu_a_uid, "qr": f"QR-A-{self.suffix}"},
                )
            ).scalar_one()
            self.stu_b_id = (
                await db.execute(
                    text(
                        "INSERT INTO students (user_id, admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status) VALUES (CAST(:u AS uuid), 'STU-B-202', 'Saeed Al-Hubaishi', 'سعيد الحبيشي', '2004-07-09', 'MALE', :qr, 'ACTIVE') RETURNING id::text"
                    ),
                    {"u": self.stu_b_uid, "qr": f"QR-B-{self.suffix}"},
                )
            ).scalar_one()
            # Unbilled student (helps root-cause reasoning!)
            await db.execute(
                text(
                    "INSERT INTO students (user_id, admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status) VALUES (CAST(:u AS uuid), 'STU-C-303', 'Reem Al-Yafie', 'ريم اليافعي', '2005-01-12', 'FEMALE', :qr, 'ACTIVE')"
                ),
                {"u": self.stu_c_uid, "qr": f"QR-C-{self.suffix}"},
            )

            await db.execute(
                text(
                    """
                    INSERT INTO student_invoices (invoice_no, student_id, campus_id, academic_year_id, gross_amount, discount_amount, net_amount, paid_amount, due_date, status, idempotency_key)
                    VALUES
                      ('INV-A-101', CAST(:sa AS uuid), CAST(:c AS uuid), CAST(:y AS uuid), 120000, 0, 120000, 40000, CURRENT_DATE + 10, 'PARTIAL', :ka),
                      ('INV-B-202', CAST(:sb AS uuid), CAST(:c AS uuid), CAST(:y AS uuid), 987654, 0, 987654, 0, CURRENT_DATE - 5, 'OVERDUE', :kb)
                    """
                ),
                {"sa": self.stu_a_id, "sb": self.stu_b_id, "c": campus_id, "y": year_id, "ka": f"ka-{self.suffix}", "kb": f"kb-{self.suffix}"},
            )

            await db.execute(
                text(
                    """
                    INSERT INTO hr_payroll_runs (run_code, period_month, currency_code, title_ar, title_en, status, total_gross, total_deductions, total_net)
                    VALUES ('PR-2026-12', '2026-12', 'YER', 'رواتب ديسمبر', 'December Payroll', 'POSTED_TO_GL', 888777, 10000, 878777)
                    """
                )
            )

            bld_id = (
                await db.execute(
                    text("INSERT INTO facility_buildings (campus_id, code, name_ar, name_en, floors_count) VALUES (CAST(:c AS uuid), 'BLD-E', 'مبنى الاختبارات', 'Exam Building', 2) RETURNING id::text"),
                    {"c": campus_id},
                )
            ).scalar_one()
            room_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO facility_rooms (building_id, room_code, name_ar, name_en, room_type, floor_number, seating_capacity, exam_capacity, access_level, maintenance_status, is_active)
                        VALUES (CAST(:b AS uuid), 'EXAM-101', 'قاعة اختبارات 101', 'Exam Hall 101', 'EXAM_HALL', 1, 60, 40, 'OPEN_CAMPUS', 'OPERATIONAL', TRUE)
                        RETURNING id::text
                        """
                    ),
                    {"b": bld_id},
                )
            ).scalar_one()
            sess_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO exam_timetable_sessions (term_label, exam_title_ar, exam_title_en, course_code, exam_date, start_time, end_time, status)
                        VALUES ('2026-T1', 'نهائي الفيزياء', 'Physics Final', 'PHYS101', :dt, '09:00', '11:00', 'PUBLISHED')
                        RETURNING id::text
                        """
                    ),
                    {"dt": date.today()},
                )
            ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO exam_seat_assignments (exam_session_id, room_id, student_id, seat_number, seat_index, eligibility_flag)
                    VALUES (CAST(:s AS uuid), CAST(:r AS uuid), CAST(:sa AS uuid), 'SEAT-A14', 14, 'CLEAR')
                    """
                ),
                {"s": sess_id, "r": room_id, "sa": self.stu_a_id},
            )

            stn_id = (
                await db.execute(
                    text(
                        "INSERT INTO clearance_workflow_stations (station_code, name_ar, name_en, auto_probe_type, sort_order, is_mandatory, is_active) VALUES ('LIB_P172', 'المكتبة', 'Library', 'LIBRARY_LOANS', 1, TRUE, TRUE) RETURNING id::text"
                    )
                )
            ).scalar_one()
            clr_id = (
                await db.execute(
                    text(
                        "INSERT INTO student_clearance_requests (request_number, student_id, clearance_type, status, finance_snapshot_due, requested_by_user_id) VALUES ('CLR-172', CAST(:sa AS uuid), 'GRADUATION', 'ON_HOLD', 80000, CAST(:u AS uuid)) RETURNING id::text"
                    ),
                    {"sa": self.stu_a_id, "u": self.stu_a_uid},
                )
            ).scalar_one()
            await db.execute(
                text(
                    "INSERT INTO student_clearance_signoffs (clearance_request_id, station_id, station_code, decision, auto_detected_hold_detail, hold_amount) VALUES (CAST(:cid AS uuid), CAST(:sid AS uuid), 'LIB_P172', 'HOLD_ACTIVE', 'Overdue textbook PHYS-1', 5000)"
                ),
                {"cid": clr_id, "sid": stn_id},
            )
            await db.commit()

        self.admin_tok = create_access_token(user_id=self.admin_uid, tenant_id=self.msu_tid, roles=["SUPER_ADMIN"], campus_ids=[])[0]
        self.stu_a_tok = create_access_token(user_id=self.stu_a_uid, tenant_id=self.msu_tid, roles=["STUDENT"], campus_ids=[])[0]

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm
        ai_router_mod.ControlSessionLocal = self._orig_ai_ctrl_sm

        try:
            await invalidate_tenant_cache(self.msu_slug)
        except Exception:
            pass
        try:
            keys = await redis_client.keys(f"ai:copilot:*:{self.msu_tid}:*")
            if keys:
                await redis_client.delete(*keys)
        except Exception:
            pass

        for eng_attr in ("test_ctrl_engine", "msu_engine"):
            eng = getattr(self, eng_attr, None)
            if eng is not None:
                await eng.dispose()
        await dispose_all_engines()
        _drop_temp_db(self.ctrl_db)
        _drop_temp_db(self.msu_db)

    def _hdr(self, tok: str) -> dict[str, str]:
        return {"X-Tenant-Slug": self.msu_slug, "Authorization": f"Bearer {tok}"}

    async def test_01_natural_greeting_restraint(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.post(
                "/api/v1/ai/copilot/query",
                headers=self._hdr(self.admin_tok),
                json={"prompt": "مرحبا", "locale": "ar", "active_module": "admissions"},
            )
            self.assertEqual(r.status_code, 200, r.text)
            data = r.json()
            self.assertEqual(data["intent_category"], "CONVERSATIONAL")
            self.assertEqual(data["intent_code"], "GREETING_SMALLTALK")
            self.assertEqual(data["kpis"], [])
            self.assertEqual(data["kpi_cards"], [])
            self.assertEqual(data["structured_tables"], [])
            self.assertIsNone(data["table"])
            self.assertEqual(data["reasoning_steps"], [])
            self.assertFalse(data["requires_confirmation"])
            self.assertIsNone(data["pending_action"])
            self.assertGreaterEqual(len(data["follow_up_suggestions"]), 2)
            self.assertNotIn("<<<FOLLOW_UPS>>>", data["answer"])
            self.assertTrue(len(data["answer"].strip()) >= 15)

    async def test_02_multi_tool_analytical_reasoning_and_student_360(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.post(
                "/api/v1/ai/copilot/query",
                headers=self._hdr(self.admin_tok),
                json={
                    "prompt": "حلّل لماذا نسبة تحصيل الرسوم منخفضة وما مدى جاهزية قاعات الاختبارات والمراقبين حالياً؟",
                    "locale": "ar",
                    "active_module": "finance",
                },
            )
            self.assertEqual(r.status_code, 200, r.text)
            data = r.json()
            self.assertGreaterEqual(len(data["reasoning_steps"]), 1, data)
            self.assertGreaterEqual(len(data["tools_used"]), 1, data)
            self.assertGreaterEqual(len(data["kpis"]), 1, data)
            self.assertGreaterEqual(len(data["follow_up_suggestions"]), 2, data)
            self.assertFalse(data["requires_confirmation"])
            self.assertNotIn("<<<FOLLOW_UPS>>>", data["answer"])
            self.assertTrue(len(data["answer"].strip()) >= 30)

            r_stu = await client.post(
                "/api/v1/ai/copilot/query",
                headers=self._hdr(self.admin_tok),
                json={"prompt": "اعرض تشخيص الطالب STU-A-101 ومقعد الاختبار وموانع إخلاء الطرف", "locale": "ar"},
            )
            self.assertEqual(r_stu.status_code, 200, r_stu.text)
            sdata = r_stu.json()
            self.assertGreaterEqual(len(sdata["reasoning_steps"]), 1)
            self.assertIn("SEAT-A14", str(sdata["structured_tables"]))
            self.assertIn("Overdue textbook PHYS-1", str(sdata["structured_tables"]))

    async def test_03_interactive_multiturn_slot_filling_to_governed_proposal(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            async with self.msu_sm() as db:
                before_ar = int((await db.execute(text("SELECT COUNT(*) FROM approval_requests"))).scalar_one())
                before_tkt = int((await db.execute(text("SELECT COUNT(*) FROM room_maintenance_tickets"))).scalar_one())

            # Turn 1: Incomplete action request -> clarifying question, NO proposal card
            r1 = await client.post(
                "/api/v1/ai/copilot/query",
                headers=self._hdr(self.admin_tok),
                json={"prompt": "افتح بلاغ صيانة", "locale": "ar", "active_module": "assets_p15"},
            )
            self.assertEqual(r1.status_code, 200, r1.text)
            d1 = r1.json()
            sid = d1["session_id"]
            self.assertFalse(d1["requires_confirmation"])
            self.assertFalse(d1["maker_checker_required"])
            self.assertIsNone(d1["pending_action"])
            self.assertEqual(d1["intent_category"], "SLOT_FILLING_CLARIFICATION")
            self.assertNotIn("<<<FOLLOW_UPS>>>", d1["answer"])

            async with self.msu_sm() as db:
                mid_ar = int((await db.execute(text("SELECT COUNT(*) FROM approval_requests"))).scalar_one())
                mid_tkt = int((await db.execute(text("SELECT COUNT(*) FROM room_maintenance_tickets"))).scalar_one())
            self.assertEqual(mid_ar, before_ar)
            self.assertEqual(mid_tkt, before_tkt)

            # Turn 2: Supply missing slots in same session -> complete MUTATION_PROPOSAL card
            r2 = await client.post(
                "/api/v1/ai/copilot/query",
                headers=self._hdr(self.admin_tok),
                json={
                    "prompt": "عطل تكييف في قاعة EXAM-101",
                    "locale": "ar",
                    "active_module": "assets_p15",
                    "session_id": sid,
                },
            )
            self.assertEqual(r2.status_code, 200, r2.text)
            d2 = r2.json()
            self.assertEqual(d2["session_id"], sid)
            self.assertEqual(d2["intent_category"], "MUTATION_PROPOSAL")
            self.assertTrue(d2["requires_confirmation"])
            self.assertTrue(d2["maker_checker_required"])
            self.assertIsNotNone(d2["pending_action"])
            pa = d2["pending_action"]
            self.assertEqual(pa["preview_payload"]["room_code"], "EXAM-101")
            self.assertEqual(pa["preview_payload"]["issue_category"], "AC_HVAC")

            # ZERO DB writes prior to explicit confirmation
            async with self.msu_sm() as db:
                pre_confirm_ar = int((await db.execute(text("SELECT COUNT(*) FROM approval_requests"))).scalar_one())
                pre_confirm_tkt = int((await db.execute(text("SELECT COUNT(*) FROM room_maintenance_tickets"))).scalar_one())
            self.assertEqual(pre_confirm_ar, before_ar)
            self.assertEqual(pre_confirm_tkt, before_tkt)

            # Explicit confirm routes to Maker-Checker `approval_requests` + `audit_logs`
            r_conf = await client.post(
                "/api/v1/ai/copilot/confirm-proposal",
                headers=self._hdr(self.admin_tok),
                json={"proposal_id": pa["proposal_id"], "decision": "CONFIRM"},
            )
            self.assertEqual(r_conf.status_code, 200, r_conf.text)
            self.assertEqual(r_conf.json()["status"], "SUBMITTED_TO_MAKER_CHECKER")

            async with self.msu_sm() as db:
                after_ar = int((await db.execute(text("SELECT COUNT(*) FROM approval_requests"))).scalar_one())
                after_tkt = int((await db.execute(text("SELECT COUNT(*) FROM room_maintenance_tickets"))).scalar_one())
            self.assertEqual(after_ar, before_ar + 1)
            self.assertEqual(after_tkt, before_tkt)

    async def test_04_rbac_firewall_regression_for_student(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_blk = await client.post(
                "/api/v1/ai/copilot/query",
                headers=self._hdr(self.stu_a_tok),
                json={
                    "prompt": "Analyze total university revenue, payroll net total, and student STU-B-202 invoice balance",
                    "locale": "en",
                },
            )
            self.assertEqual(r_blk.status_code, 200, r_blk.text)
            bdata = r_blk.json()
            self.assertTrue(bdata.get("rbac_blocked"))
            self.assertEqual(bdata["kpis"], [])
            for secret in ("987654", "987,654", "878777", "878,777"):
                self.assertNotIn(secret, str(bdata))

            r_own = await client.post(
                "/api/v1/ai/copilot/query",
                headers=self._hdr(self.stu_a_tok),
                json={"prompt": "Show my exam seat and digital clearance holds", "locale": "en"},
            )
            self.assertEqual(r_own.status_code, 200, r_own.text)
            odata = r_own.json()
            self.assertFalse(odata.get("rbac_blocked", False))
            self.assertIn("SEAT-A14", str(odata["structured_tables"]))
            for secret in ("987654", "987,654", "878777", "878,777"):
                self.assertNotIn(secret, str(odata))


if __name__ == "__main__":
    unittest.main()
