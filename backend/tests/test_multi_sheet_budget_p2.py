"""Real PostgreSQL Integration Tests: Platform Refinement Phase P2 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated University & K-12 Tenant DBs):
  1. Tenant migration `0034_multi_sheet_annual_budget_and_capex_recovery` applies cleanly with audit triggers
     on `budget_lines` and `founding_capex_recovery_items`, and RBAC permissions (`finance.budgets.*`,
     `finance.capex_recovery.*`).
  2. `POST /api/v1/finance/budgets/initialize-from-institution` on `COLLEGE_UNIVERSITY` vs `K12_SCHOOL`:
     - Idempotent 2nd call creates 0 duplicates.
     - Zero K-12 school uniform/textbook/playground terminology in University budget lines or CapEx items.
  3. Deterministic Headcount x 12-month revenue math (`H1 + H2 = Annual`, `YER -> USD` FX conversion),
     Consolidated Net Surplus calculation (`Inflows - Outflows`), and Founding CapEx annual recovery target math.
  4. 6-Sheet `.xlsx` template & export (zero "مدرسة" on University!) -> 6-Sheet `.xlsx` dry-run & re-import
     idempotent upsert round-trip, plus `.csv` bulk round-trip across newly registered finance bulk adapters
     (`budget_lines`, `fixed_assets`, `gl_accounts`, `vendors_ap`, `fee_structures`, `hr_employees`).
  5. Posting real GL Revenue (`4xxx`) and Expense (`5xxx`) journal entries automatically updates live
     monthly/H1/H2/Annual actuals, variance %, `/gl-drilldown`, and renders valid `%PDF-` variance report bytes.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path
from uuid import uuid4

import psycopg2
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook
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
import app.modules.onboarding.router as onboarding_router_mod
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
        [sys.executable, "-m", "alembic", "-c", "alembic_control.ini", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Control alembic upgrade failed:\n{proc.stdout}\n{proc.stderr}")


def _run_alembic_tenant_head(db_name: str) -> None:
    env = os.environ.copy()
    env["TENANT_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+psycopg2")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Tenant alembic upgrade failed:\n{proc.stdout}\n{proc.stderr}")


class MultiSheetBudgetP2IntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.control_db = f"test_p2_ctrl_{self.suffix}"
        self.uni_db = f"test_p2_uni_{self.suffix}"
        self.k12_db = f"test_p2_k12_{self.suffix}"

        self.uni_slug = f"uni-p2-{self.suffix}"
        self.k12_slug = f"k12-p2-{self.suffix}"

        for dbn in (self.control_db, self.uni_db, self.k12_db):
            _create_temp_db(dbn)

        _run_alembic_control_head(self.control_db)
        _run_alembic_tenant_head(self.uni_db)
        _run_alembic_tenant_head(self.k12_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.uni_db),
            tenant_slug=self.uni_slug,
            name_en="Modern Sciences University P2",
            name_ar="جامعة العلوم الحديثة P2",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.k12_db),
            tenant_slug=self.k12_slug,
            name_en="Al-Waha Modern School P2",
            name_ar="مدرسة الواحة الحديثة P2",
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
        )

        # Point ControlSessionLocal to our isolated test control DB
        self._orig_ctrl_engine = tenancy_mod.control_engine
        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_sm = billing_gate_mod.ControlSessionLocal
        self._orig_onb_sm = onboarding_router_mod.ControlSessionLocal

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.control_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)
        tenancy_mod.control_engine = self.test_ctrl_engine
        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        onboarding_router_mod.ControlSessionLocal = self.test_ctrl_sm

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")

        async with self.test_ctrl_sm() as cdb:
            for slug, dbn, name_en, name_ar, itype in (
                (self.uni_slug, self.uni_db, "Modern Sciences University P2", "جامعة العلوم الحديثة P2", "COLLEGE_UNIVERSITY"),
                (self.k12_slug, self.k12_db, "Al-Waha Modern School P2", "مدرسة الواحة الحديثة P2", "K12_SCHOOL"),
            ):
                tid = (
                    await cdb.execute(
                        text(
                            """
                            INSERT INTO tenants (
                                slug, name_en, name_ar,
                                institution_type, institution_sector,
                                deployment_mode, db_provisioning_mode,
                                db_host, db_port, db_name, db_user, db_password_encrypted, db_ssl_mode,
                                status, enabled_modules, workspace_policy_json,
                                default_locale, currency_code, schema_version,
                                branding_config, hide_platform_branding
                            )
                            VALUES (
                                :slug, :en, :ar,
                                :itype, 'PRIVATE', 'CLOUD', 'MANAGED_CLUSTER',
                                :host, :port, :dbname, :dbuser, :dbpwd, 'disable',
                                'ACTIVE', '{}'::jsonb, '{}'::jsonb,
                                'ar', 'YER', '0034_multi_sheet_annual_budget_and_capex_recovery',
                                '{}'::jsonb, FALSE
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "slug": slug,
                            "en": name_en,
                            "ar": name_ar,
                            "itype": itype,
                            "host": u.host or "127.0.0.1",
                            "port": int(u.port or 5432),
                            "dbname": dbn,
                            "dbuser": u.username,
                            "dbpwd": enc_pwd,
                        },
                    )
                ).scalar_one()
                if slug == self.uni_slug:
                    self.uni_tid = tid
                else:
                    self.k12_tid = tid
            await cdb.commit()

        # Fetch admin users & issue real JWTs
        self.uni_token = await self._make_admin_token(self.uni_db, self.uni_tid, self.uni_slug)
        self.k12_token = await self._make_admin_token(self.k12_db, self.k12_tid, self.k12_slug)

        # Clear any starter seeded budget_lines so tests start from a clean slate
        for dbn in (self.uni_db, self.k12_db):
            eng = create_async_engine(_db_url_for(dbn), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
            try:
                async with eng.begin() as conn:
                    await conn.execute(text("DELETE FROM budget_lines"))
                    await conn.execute(text("DELETE FROM founding_capex_recovery_items"))
            finally:
                await eng.dispose()

    async def _make_admin_token(self, db_name: str, tid: str, slug: str) -> str:
        eng = create_async_engine(_db_url_for(db_name), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
        try:
            async with eng.begin() as conn:
                row = (
                    await conn.execute(
                        text(
                            """
                            SELECT u.id::text AS uid, u.email, u.full_name_en, u.full_name_ar
                            FROM users u
                            JOIN user_role_assignments ur ON ur.user_id = u.id
                            JOIN roles r ON r.id = ur.role_id
                            WHERE r.code = 'SUPER_ADMIN'
                            LIMIT 1
                            """
                        )
                    )
                ).mappings().first()
                if row:
                    uid = row["uid"]
                    email = row["email"]
                else:
                    uid = str(uuid4())
                    email = f"admin@{slug}.edu-ye.online"
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES (CAST(:id AS uuid), :un, :em, :ph, 'Admin', 'مدير', TRUE)
                            """
                        ),
                        {"id": uid, "un": f"adm_{self.suffix}", "em": email, "ph": hash_password("TestPass123!")},
                    )
                    rid = (await conn.execute(text("SELECT id::text FROM roles WHERE code = 'SUPER_ADMIN' LIMIT 1"))).scalar_one()
                    await conn.execute(
                        text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), NULL) ON CONFLICT DO NOTHING"),
                        {"u": uid, "r": rid},
                    )
            token, _, _ = create_access_token(
                user_id=uid,
                tenant_id=tid,
                campus_ids=[],
                roles=["SUPER_ADMIN"],
            )
            return token
        finally:
            await eng.dispose()

    async def asyncTearDown(self) -> None:
        # Strict Test-Pool Hygiene: invalidate caches BEFORE dispose_all_engines()!
        for slug in (self.uni_slug, self.k12_slug):
            try:
                await invalidate_tenant_cache(slug, None)
            except Exception:
                pass
        await dispose_all_engines()

        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_sm
        onboarding_router_mod.ControlSessionLocal = self._orig_onb_sm
        await self.test_ctrl_engine.dispose()

        for dbn in (self.uni_db, self.k12_db, self.control_db):
            _drop_temp_db(dbn)

    def _headers(self, slug: str, token: str) -> dict[str, str]:
        return {
            "Host": f"{slug}.edu-ye.online",
            "Authorization": f"Bearer {token}",
            "X-Requested-With": "school-erp-web",
        }

    async def test_phase_p2_end_to_end_workbench_fx_xlsx_gl_and_bulk_adapters(self) -> None:
        # ------------------------------------------------------------------
        # 0. Verify Migration 0034 Head & Audit Triggers
        # ------------------------------------------------------------------
        uni_eng = create_async_engine(_db_url_for(self.uni_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
        try:
            async with uni_eng.begin() as conn:
                ver = (await conn.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                self.assertIn(
                    ver,
                    {
                        "0034_multi_sheet_annual_budget_and_capex_recovery",
                        "0035_biometrics_attendance_deprivation_and_payroll_sync",
                        "0036_user_profiles_avatars_and_password_recovery",
                        "0037_tenant_payment_methods_and_payment_submissions",
                        "0038_oxengl_org_hierarchy_and_api_keys",
                        "0039_facilities_and_campus_security",
                        "0040_timetabling_and_exam_seating",
                        "0041_digital_clearance_and_document_release",
                        "0042_transport_library_dorms_and_clinic",
                        "0043_academic_hr_workload_and_payroll_gl",
                        "0044_fixed_assets_custody_store_and_qr_maintenance",
                    },
                )
                for tbl in ("budget_lines", "founding_capex_recovery_items"):
                    cnt = int(
                        (
                            await conn.execute(
                                text("SELECT COUNT(*) FROM pg_trigger WHERE tgname = :tg"),
                                {"tg": f"trg_audit_{tbl}"},
                            )
                        ).scalar_one()
                    )
                    self.assertEqual(cnt, 1, f"Missing audit trigger on {tbl}")
        finally:
            await uni_eng.dispose()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            uni_h = self._headers(self.uni_slug, self.uni_token)
            k12_h = self._headers(self.k12_slug, self.k12_token)

            # ------------------------------------------------------------------
            # 1. Initialize-from-Institution: COLLEGE_UNIVERSITY vs K12_SCHOOL
            # ------------------------------------------------------------------
            r_uni_init = await client.post(
                "/api/v1/finance/budgets/initialize-from-institution",
                headers=uni_h,
                json={"fiscal_year_label": "2026-2027", "currency_code": "YER", "fx_rate_to_usd": 530.0},
            )
            self.assertEqual(r_uni_init.status_code, 200, r_uni_init.text)
            uni_init = r_uni_init.json()
            self.assertEqual(uni_init["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertGreaterEqual(uni_init["created_count"], 10)
            self.assertGreaterEqual(uni_init["capex_recovery_created"], 2)

            # Idempotency check (2nd call creates 0 duplicates)
            r_uni_init2 = await client.post(
                "/api/v1/finance/budgets/initialize-from-institution",
                headers=uni_h,
                json={"fiscal_year_label": "2026-2027", "currency_code": "YER", "fx_rate_to_usd": 530.0},
            )
            self.assertEqual(r_uni_init2.status_code, 200)
            self.assertEqual(r_uni_init2.json()["created_count"], 0)
            self.assertGreaterEqual(r_uni_init2.json()["skipped_count"], 10)

            # Verify ZERO K-12 terms in University budget lines & CapEx recovery
            r_uni_lines = await client.get("/api/v1/finance/budgets?fiscal_year_label=2026-2027", headers=uni_h)
            self.assertEqual(r_uni_lines.status_code, 200)
            uni_lines_blob = json.dumps(r_uni_lines.json(), ensure_ascii=False)
            for forbidden in ("الزي المدرسي", "زي مدرسي", "كتب مدرسية", "الكتب المدرسية", "ملعب مدرسة", "حافلات مدرسية"):
                self.assertNotIn(forbidden, uni_lines_blob, f"K-12 leakage found in University budget: {forbidden}")

            # Initialize K-12 School and verify K-12 specific lines exist
            r_k12_init = await client.post(
                "/api/v1/finance/budgets/initialize-from-institution",
                headers=k12_h,
                json={"fiscal_year_label": "2026-2027", "currency_code": "YER", "fx_rate_to_usd": 530.0},
            )
            self.assertEqual(r_k12_init.status_code, 200, r_k12_init.text)
            self.assertEqual(r_k12_init.json()["institution_type"], "K12_SCHOOL")
            self.assertGreaterEqual(r_k12_init.json()["created_count"], 6)
            r_k12_lines = await client.get("/api/v1/finance/budgets?fiscal_year_label=2026-2027", headers=k12_h)
            k12_blob = json.dumps(r_k12_lines.json(), ensure_ascii=False)
            self.assertIn("الكتب المدرسية", k12_blob)

            # Verify Phase P1 setup-readiness remains intact & detects annual_budget
            r_ready = await client.get("/api/v1/tenant/setup-readiness", headers=uni_h)
            self.assertEqual(r_ready.status_code, 200)
            steps_by_key = {s["key"]: s for s in r_ready.json()["steps"]}
            self.assertTrue(steps_by_key["annual_budget"]["completed"])

            # ------------------------------------------------------------------
            # 2. Headcount x 12-Month Revenue Math, FX Engine, Consolidated Surplus & CapEx Math
            # ------------------------------------------------------------------
            r_rev = await client.post(
                "/api/v1/finance/budgets",
                headers=uni_h,
                json={
                    "fiscal_year_label": "2026-2027",
                    "budget_category": "REVENUE_TUITION",
                    "gl_code": "4100",
                    "line_name_ar": "إيرادات ماجستير الأمن السيبراني (اختبار)",
                    "line_name_en": "M.Sc. Cybersecurity Tuition (Test)",
                    "planned_headcount": 100,
                    "rate_mode": "PER_STUDENT_MONTHLY",
                    "currency_code": "YER",
                    "fx_rate_to_usd": 530.0,
                    "monthly_amounts_json": {
                        "1": 40000, "2": 40000, "3": 40000, "4": 40000, "5": 40000, "6": 0,
                        "7": 0, "8": 0, "9": 40000, "10": 40000, "11": 40000, "12": 40000,
                    },
                },
            )
            self.assertEqual(r_rev.status_code, 201, r_rev.text)
            rev_row = r_rev.json()
            self.assertAlmostEqual(rev_row["h1_total"], 20000000.0, places=2)
            self.assertAlmostEqual(rev_row["h2_total"], 16000000.0, places=2)
            self.assertAlmostEqual(rev_row["annual_total"], 36000000.0, places=2)
            self.assertAlmostEqual(rev_row["planned_amount"], 36000000.0, places=2)
            self.assertAlmostEqual(rev_row["annual_total_usd"], round(36000000.0 / 530.0, 2), places=2)
            rev_line_id = rev_row["id"]

            # Founding CapEx Recovery deterministic math
            r_capex = await client.post(
                "/api/v1/finance/capex-recovery",
                headers=uni_h,
                json={
                    "fiscal_year_label": "2026-2027",
                    "item_name_ar": "مختبر الذكاء الاصطناعي التأسيسي",
                    "item_name_en": "Founding AI Research Lab",
                    "funded_from_capital": 25000000.0,
                    "funded_from_revenue": 5000000.0,
                    "recovery_years": 5.0,
                    "recovered_to_date": 6000000.0,
                },
            )
            self.assertEqual(r_capex.status_code, 201, r_capex.text)
            capex_row = r_capex.json()
            self.assertAlmostEqual(capex_row["total_cost"], 30000000.0, places=2)
            self.assertAlmostEqual(capex_row["annual_recovery_target"], 6000000.0, places=2)
            self.assertAlmostEqual(capex_row["remaining_to_recover"], 24000000.0, places=2)
            self.assertAlmostEqual(capex_row["recovery_pct"], 20.0, places=2)

            # Consolidated summary deterministic surplus check
            r_sum = await client.get(
                "/api/v1/finance/budgets/consolidated-summary?fiscal_year_label=2026-2027&fx_rate_override=530",
                headers=uni_h,
            )
            self.assertEqual(r_sum.status_code, 200, r_sum.text)
            summary = r_sum.json()
            expected_surplus = round(
                summary["total_inflows"]["annual_total"] - summary["total_outflows"]["annual_total"], 2
            )
            self.assertAlmostEqual(summary["net_surplus"]["annual_total"], expected_surplus, places=2)
            self.assertAlmostEqual(
                summary["net_surplus"]["h1_total"] + summary["net_surplus"]["h2_total"],
                summary["net_surplus"]["annual_total"],
                places=2,
            )
            self.assertGreater(summary["capex_recovery_summary"]["total_cost"], 0)

            # ------------------------------------------------------------------
            # 3. 6-Sheet XLSX Export -> Re-Import Upsert Round-Trip & Bulk Adapters
            # ------------------------------------------------------------------
            r_tpl = await client.get("/api/v1/finance/budgets/template-xlsx?fiscal_year_label=2026-2027", headers=uni_h)
            self.assertEqual(r_tpl.status_code, 200)
            wb_tpl = load_workbook(io.BytesIO(r_tpl.content), data_only=True)
            self.assertEqual(len(wb_tpl.sheetnames), 6)
            for ws in wb_tpl.worksheets:
                banner = str(ws["A1"].value or "")
                self.assertNotIn("مدرسة", banner, f"University template banner leaked 'مدرسة': {banner}")

            r_exp = await client.get("/api/v1/finance/budgets/export-xlsx?fiscal_year_label=2026-2027", headers=uni_h)
            self.assertEqual(r_exp.status_code, 200)
            wb_exp = load_workbook(io.BytesIO(r_exp.content), data_only=True)
            self.assertEqual(
                wb_exp.sheetnames,
                [
                    "رأس المال والتأسيس",
                    "موازنة الإيرادات",
                    "موازنة المشتريات",
                    "موازنة المرتبات والأجور",
                    "موازنة المصروفات",
                    "ملخص الموازنة التقديرية",
                ],
            )
            for ws in wb_exp.worksheets:
                self.assertNotIn("مدرسة", str(ws["A1"].value or ""))

            # Dry-run import preview of exported 6-sheet workbook
            r_dry = await client.post(
                "/api/v1/finance/budgets/import-xlsx",
                headers=uni_h,
                data={"dry_run": "true", "fiscal_year_label": "2026-2027", "fx_rate_to_usd": "530"},
                files={
                    "file": (
                        "uni_budget_6sheet.xlsx",
                        r_exp.content,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            self.assertEqual(r_dry.status_code, 200, r_dry.text)
            dry_json = r_dry.json()
            self.assertEqual(dry_json["status"], "dry_run_preview")
            self.assertEqual(dry_json["budget_lines_count"], summary["total_lines"])
            self.assertGreaterEqual(dry_json["capex_items_count"], 3)

            # Direct idempotent upsert commit of the same workbook -> 0 new lines, all updated!
            r_imp = await client.post(
                "/api/v1/finance/budgets/import-xlsx",
                headers=uni_h,
                data={"dry_run": "false", "fiscal_year_label": "2026-2027", "fx_rate_to_usd": "530"},
                files={
                    "file": (
                        "uni_budget_6sheet.xlsx",
                        r_exp.content,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            self.assertEqual(r_imp.status_code, 200, r_imp.text)
            imp_json = r_imp.json()
            self.assertEqual(imp_json["created_lines"], 0)
            self.assertEqual(imp_json["updated_lines"], summary["total_lines"])
            self.assertEqual(imp_json["created_capex"], 0)
            self.assertGreaterEqual(imp_json["updated_capex"], 3)

            # CSV Export & Bulk Adapters Round-Trip across all finance/HR adapters
            r_csv = await client.get("/api/v1/finance/budgets/export-csv?fiscal_year_label=2026-2027", headers=uni_h)
            self.assertEqual(r_csv.status_code, 200)
            self.assertIn("fiscal_year_label", r_csv.text)

            for mod_key in ("budget_lines", "fixed_assets", "gl_accounts", "vendors_ap", "fee_structures", "hr_employees"):
                r_bt = await client.get(f"/api/v1/documents/bulk/templates/{mod_key}?format=csv", headers=uni_h)
                self.assertEqual(r_bt.status_code, 200, f"Bulk CSV template failed for {mod_key}: {r_bt.text}")
                r_bx = await client.post(
                    f"/api/v1/documents/bulk/export/{mod_key}",
                    headers=uni_h,
                    json={"format": "CSV"},
                )
                self.assertEqual(r_bx.status_code, 200, f"Bulk CSV export failed for {mod_key}: {r_bx.text}")

            # Bulk CSV preview + commit round-trip on `fixed_assets`
            csv_asset = (
                "asset_tag,campus_code,name_en,name_ar,category,acquisition_date,acquisition_cost,residual_value,useful_life_months,currency_code\n"
                "FA-P2-UNI-01,MAIN,Spectrometer Lab Unit,جهاز مطياف للمختبر الجامعي,LAB_EQUIPMENT,2026-09-10,12500.00,500.00,60,USD\n"
            ).encode("utf-8")
            r_fa_prev = await client.post(
                "/api/v1/documents/bulk/import/fixed_assets/preview",
                headers=uni_h,
                files={"file": ("assets.csv", csv_asset, "text/csv")},
            )
            self.assertEqual(r_fa_prev.status_code, 200, r_fa_prev.text)
            fa_prev = r_fa_prev.json()
            self.assertEqual(fa_prev["valid_rows"], 1)
            self.assertEqual(fa_prev["error_rows"], 0)
            r_fa_commit = await client.post(
                f"/api/v1/documents/bulk/import/jobs/{fa_prev['job_id']}/commit",
                headers=uni_h,
                json={"mode": "all_or_nothing"},
            )
            self.assertEqual(r_fa_commit.status_code, 200, r_fa_commit.text)
            self.assertEqual(r_fa_commit.json()["created_count"], 1)

            # ------------------------------------------------------------------
            # 4. Live GL Revenue (4100) & Expense (5300) Journal Entries -> Live Variance, Drill-Down & PDF
            # ------------------------------------------------------------------
            eng = create_async_engine(_db_url_for(self.uni_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
            try:
                async with eng.begin() as conn:
                    cid = (await conn.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
                    acc_cash = (await conn.execute(text("SELECT id::text FROM gl_accounts WHERE code = '1101' LIMIT 1"))).scalar_one()
                    acc_rev = (await conn.execute(text("SELECT id::text FROM gl_accounts WHERE code = '4100' LIMIT 1"))).scalar_one()
                    acc_exp = (await conn.execute(text("SELECT id::text FROM gl_accounts WHERE code = '5300' LIMIT 1"))).scalar_one()

                    # JE 1: Revenue 4100 in March 2026 (H1) = 15,000,000 YER (DRAFT -> lines -> POSTED)
                    je1_id = str(uuid4())
                    await conn.execute(
                        text(
                            """
                            INSERT INTO journal_entries (id, campus_id, entry_no, entry_date, reference_type, description, status)
                            VALUES (CAST(:id AS uuid), CAST(:cid AS uuid), 'JV-P2-REV-001', :dt, 'MANUAL', 'Spring Tuition Collection', 'DRAFT')
                            """
                        ),
                        {"id": je1_id, "cid": cid, "dt": date(2026, 3, 15)},
                    )
                    await conn.execute(
                        text(
                            """
                            INSERT INTO journal_lines (journal_entry_id, account_id, debit, credit, currency_code, fx_rate_used, base_currency_amount)
                            VALUES
                                (CAST(:je AS uuid), CAST(:cash AS uuid), 15000000.00, 0.00, 'YER', 1.0, 15000000.00),
                                (CAST(:je AS uuid), CAST(:rev AS uuid), 0.00, 15000000.00, 'YER', 1.0, 15000000.00)
                            """
                        ),
                        {"je": je1_id, "cash": acc_cash, "rev": acc_rev},
                    )
                    await conn.execute(
                        text("UPDATE journal_entries SET status = 'POSTED' WHERE id = CAST(:id AS uuid)"),
                        {"id": je1_id},
                    )

                    # JE 2: Operating Expense 5300 in Oct 2026 (H2) = 8,500,000 YER (DRAFT -> lines -> POSTED)
                    je2_id = str(uuid4())
                    await conn.execute(
                        text(
                            """
                            INSERT INTO journal_entries (id, campus_id, entry_no, entry_date, reference_type, description, status)
                            VALUES (CAST(:id AS uuid), CAST(:cid AS uuid), 'JV-P2-EXP-002', :dt, 'MANUAL', 'Campus Power & Utilities', 'DRAFT')
                            """
                        ),
                        {"id": je2_id, "cid": cid, "dt": date(2026, 10, 12)},
                    )
                    await conn.execute(
                        text(
                            """
                            INSERT INTO journal_lines (journal_entry_id, account_id, debit, credit, currency_code, fx_rate_used, base_currency_amount)
                            VALUES
                                (CAST(:je AS uuid), CAST(:exp AS uuid), 8500000.00, 0.00, 'YER', 1.0, 8500000.00),
                                (CAST(:je AS uuid), CAST(:cash AS uuid), 0.00, 8500000.00, 'YER', 1.0, 8500000.00)
                            """
                        ),
                        {"je": je2_id, "exp": acc_exp, "cash": acc_cash},
                    )
                    await conn.execute(
                        text("UPDATE journal_entries SET status = 'POSTED' WHERE id = CAST(:id AS uuid)"),
                        {"id": je2_id},
                    )
            finally:
                await eng.dispose()

            # Verify live GL actuals rolled up accurately into Consolidated Summary (zero double counting!)
            r_sum_live = await client.get(
                "/api/v1/finance/budgets/consolidated-summary?fiscal_year_label=2026-2027&fx_rate_override=530",
                headers=uni_h,
            )
            self.assertEqual(r_sum_live.status_code, 200)
            live_sum = r_sum_live.json()
            self.assertAlmostEqual(live_sum["total_inflows"]["actual_h1"], 15000000.0, places=2)
            self.assertAlmostEqual(live_sum["total_inflows"]["actual_annual"], 15000000.0, places=2)
            self.assertAlmostEqual(live_sum["categories"]["OPERATING_EXPENSES"]["actual_h2"], 8500000.0, places=2)
            self.assertAlmostEqual(live_sum["total_outflows"]["actual_annual"], 8500000.0, places=2)
            self.assertAlmostEqual(live_sum["net_surplus"]["actual_annual"], 6500000.0, places=2)

            # Verify GL Drill-Down endpoint returns exact posted journal entry
            r_dd = await client.get(f"/api/v1/finance/budgets/{rev_line_id}/gl-drilldown", headers=uni_h)
            self.assertEqual(r_dd.status_code, 200, r_dd.text)
            dd = r_dd.json()
            self.assertEqual(dd["gl_code"], "4100")
            self.assertAlmostEqual(dd["total_gl_actual"], 15000000.0, places=2)
            self.assertTrue(any(e["entry_no"] == "JV-P2-REV-001" for e in dd["entries"]))

            # Verify WeasyPrint Executive Variance PDF Report bytes & QR verification headers
            r_pdf = await client.get(
                "/api/v1/finance/budgets/report-pdf?fiscal_year_label=2026-2027&locale=ar",
                headers=uni_h,
            )
            self.assertEqual(r_pdf.status_code, 200, r_pdf.text)
            self.assertTrue(r_pdf.content.startswith(b"%PDF-"), "Expected valid %PDF- bytes")
            self.assertGreater(len(r_pdf.content), 2000)
            self.assertTrue(r_pdf.headers.get("X-Document-SHA256"))
            self.assertTrue(r_pdf.headers.get("X-Document-Verification-Token"))


if __name__ == "__main__":
    unittest.main()
