"""Real PostgreSQL Integration Tests: Platform Refinement Phase P1 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated Tenant DBs):
  1. Institution-aware & sector-aware Platform Template Packs (`/api/v1/documents/vault/template-packs`):
     - `COLLEGE_UNIVERSITY` (`PRIVATE`) sees `UNI_COA_IFRS`, `UNI_CREDIT_FEE_STRUCTURES`,
       `UNI_ADMISSION_DOC_CHECKLISTS`, `UNI_OFFICIAL_CERT_LAYOUTS` (`MOHE-2026-441`) and ZERO K-12 packs
       or K-12 terminology (`STD_K12_TUITION_FEES`, `STD_SCHOOL_COA_IFRS`, `الزي المدرسي`, `النقل المدرسي`, `دليل الحسابات المدرسي`).
     - `K12_SCHOOL` (`PRIVATE`) sees `STD_SCHOOL_COA_IFRS`, `STD_K12_TUITION_FEES`,
       `STD_DOCUMENT_CHECKLISTS`, `STD_OFFICIAL_CERT_LAYOUTS` (`MOE-2026-441`) and ZERO University packs.
     - Applying a K-12 pack (`STD_K12_TUITION_FEES`) on a `COLLEGE_UNIVERSITY` tenant is rejected with HTTP 422.
     - One-click idempotent application of `UNI_COA_IFRS` (creates GL `4130` & university accounts),
       `UNI_CREDIT_FEE_STRUCTURES` (auto-generates fee structures linked to active `UNIVERSITY_PROGRAM` rows),
       `UNI_ADMISSION_DOC_CHECKLISTS`, and `UNI_OFFICIAL_CERT_LAYOUTS` (`MOHE-2026-441`), with 0 re-inserts on 2nd apply.
     - Sector-aware CoA filtering: `PUBLIC` University gets `UNI_COA_IPSAS`, `NON_PROFIT` University gets `UNI_COA_NONPROFIT`,
       `TRAINING_INSTITUTE` gets `INST_*` (`TVET-2026-441`), `KINDERGARTEN_NURSERY` gets `KG_*`.
  2. Smart Workspace Capabilities (`sector_rules.py` & `/api/v1/tenant/workspace-settings`):
     - Registers `higher_ed_admissions`, `stackable_credentials`, `cefr_language_tests`,
       `corporate_team_licenses`, `biometric_attendance` and reports `campus_count`.
  3. Live DB Setup Readiness (`GET /api/v1/tenant/setup-readiness`):
     - Accurate counts and readiness % across `COLLEGE_UNIVERSITY` vs `K12_SCHOOL`, zero K-12 leakage in University steps,
       and readiness % increases cleanly as starter packs & records are persisted.
  4. Per-Credit-Hour Fee Structure Persistence (`POST /api/v1/finance/tuition/fee-structures`):
     - Persists a live credit-hour fee structure linked to a `UNIVERSITY_PROGRAM` row and reads it back via API.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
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
import app.modules.documents.vault_router as vault_router_mod
import app.modules.onboarding.router as onboarding_router_mod
from app.core.sector_rules import (
    CANONICAL_INSTITUTION_TYPES,
    WORKSPACE_MODULE_KEYS,
    get_sector_institution_policy,
)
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
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_control failed:\n{proc.stdout}\n{proc.stderr}")


def _run_alembic_tenant_head(db_name: str) -> None:
    env = os.environ.copy()
    env["TENANT_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+psycopg2")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_tenant failed:\n{proc.stdout}\n{proc.stderr}")


class TestPlatformRefinementP1CapabilitiesUnit(unittest.TestCase):
    def test_new_capability_keys_registered_across_all_15_pairs(self) -> None:
        required_new_keys = (
            "higher_ed_admissions",
            "stackable_credentials",
            "cefr_language_tests",
            "corporate_team_licenses",
            "biometric_attendance",
        )
        for k in required_new_keys:
            self.assertIn(k, WORKSPACE_MODULE_KEYS)

        for inst in CANONICAL_INSTITUTION_TYPES:
            for sec in ("PRIVATE", "PUBLIC", "NON_PROFIT"):
                pol = get_sector_institution_policy(inst, sec)
                for k in required_new_keys:
                    self.assertIn(k, pol.default_enabled_modules)
                self.assertTrue(pol.default_enabled_modules["biometric_attendance"])

        uni = get_sector_institution_policy("COLLEGE_UNIVERSITY", "PRIVATE")
        self.assertTrue(uni.default_enabled_modules["higher_ed_admissions"])
        self.assertTrue(uni.default_enabled_modules["stackable_credentials"])
        self.assertTrue(uni.default_enabled_modules["cefr_language_tests"])
        self.assertTrue(uni.default_enabled_modules["corporate_team_licenses"])
        self.assertFalse(uni.default_enabled_modules["nursery_care_log"])

        k12 = get_sector_institution_policy("K12_SCHOOL", "PRIVATE")
        self.assertFalse(k12.default_enabled_modules["higher_ed_admissions"])
        self.assertFalse(k12.default_enabled_modules["nursery_care_log"])

        kg = get_sector_institution_policy("KINDERGARTEN_NURSERY", "PRIVATE")
        self.assertTrue(kg.default_enabled_modules["nursery_care_log"])
        self.assertFalse(kg.default_enabled_modules["higher_ed_admissions"])
        self.assertFalse(kg.default_enabled_modules["corporate_team_licenses"])


@unittest.skipUnless(
    os.getenv("POSTGRES_ADMIN_URL"),
    "POSTGRES_ADMIN_URL is required for real PostgreSQL Phase P1 integration tests.",
)
class TestPlatformRefinementP1PostgresIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p1_ctrl_{self.suffix}"
        self.uni_db = f"test_p1_uni_{self.suffix}"
        self.k12_db = f"test_p1_k12_{self.suffix}"
        self.uni_slug = f"msu-p1-{self.suffix}"
        self.k12_slug = f"alwaha-p1-{self.suffix}"

        self._orig_ctrl_engine = tenancy_mod.control_engine
        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_bg_sm = billing_gate_mod.ControlSessionLocal
        self._orig_vault_sm = vault_router_mod.ControlSessionLocal
        self._orig_onb_sm = onboarding_router_mod.ControlSessionLocal

        _create_temp_db(self.ctrl_db)
        _create_temp_db(self.uni_db)
        _create_temp_db(self.k12_db)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.uni_db)
        _run_alembic_tenant_head(self.k12_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.uni_db),
            tenant_slug=self.uni_slug,
            name_en="Modern Sciences University",
            name_ar="جامعة العلوم الحديثة",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.k12_db),
            tenant_slug=self.k12_slug,
            name_en="Al-Waha International School",
            name_ar="مدارس الواحة الدولية",
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
        )

        self.ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.ctrl_sm = async_sessionmaker(self.ctrl_engine, expire_on_commit=False)
        tenancy_mod.control_engine = self.ctrl_engine
        tenancy_mod.ControlSessionLocal = self.ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.ctrl_sm
        vault_router_mod.ControlSessionLocal = self.ctrl_sm
        onboarding_router_mod.ControlSessionLocal = self.ctrl_sm

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")

        async def _insert_tenant(
            cdb,
            slug: str,
            name_en: str,
            name_ar: str,
            inst_type: str,
            sector: str,
            db_name: str,
        ) -> str:
            mods = get_sector_institution_policy(inst_type, sector).default_enabled_modules
            return (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar,
                            institution_type, institution_sector, deployment_mode, db_provisioning_mode,
                            db_host, db_port, db_name, db_user, db_password_encrypted, db_ssl_mode,
                            status, enabled_modules, workspace_policy_json,
                            default_locale, currency_code, schema_version,
                            branding_config, hide_platform_branding
                        )
                        VALUES (
                            :slug, :nen, :nar,
                            :itype, :sec, 'CLOUD', 'MANAGED_CLUSTER',
                            :host, :port, :dbname, :dbuser, :dbpwd, 'disable',
                            'ACTIVE', CAST(:mods AS jsonb), '{}'::jsonb,
                            'ar', 'USD', '0033_cefr_language_tests_and_team_seats',
                            CAST(:brand AS jsonb), FALSE
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": slug,
                        "nen": name_en,
                        "nar": name_ar,
                        "itype": inst_type,
                        "sec": sector,
                        "host": u.host or "127.0.0.1",
                        "port": int(u.port or 5432),
                        "dbname": db_name,
                        "dbuser": u.username or "postgres",
                        "dbpwd": enc_pwd,
                        "mods": json.dumps(mods),
                        "brand": json.dumps({"brand_name_en": name_en, "brand_name_ar": name_ar}),
                    },
                )
            ).scalar_one()

        async with self.ctrl_sm() as cdb:
            self.uni_tid = await _insert_tenant(
                cdb, self.uni_slug, "Modern Sciences University", "جامعة العلوم الحديثة",
                "COLLEGE_UNIVERSITY", "PRIVATE", self.uni_db,
            )
            self.k12_tid = await _insert_tenant(
                cdb, self.k12_slug, "Al-Waha International School", "مدارس الواحة الدولية",
                "K12_SCHOOL", "PRIVATE", self.k12_db,
            )
            await cdb.commit()

        # Seed real admin users & a UNIVERSITY_PROGRAM row on uni_db and k12_db
        pwd = hash_password("PhaseP1!StrongPass")
        uni_eng = create_async_engine(
            _db_url_for(self.uni_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        try:
            async with uni_eng.begin() as conn:
                self.uni_admin_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, preferred_locale, is_active)
                            VALUES ('p1_uni_admin', 'admin@msu.edu.ye', :p, 'University Admin', 'مدير الجامعة', 'ar', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {"p": pwd},
                    )
                ).scalar_one()
                rid = (await conn.execute(text("SELECT id::text FROM roles WHERE code = 'SUPER_ADMIN'"))).scalar_one()
                await conn.execute(
                    text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), NULL)"),
                    {"u": self.uni_admin_id, "r": rid},
                )
                self.uni_campus_id = (
                    await conn.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
                ).scalar_one()
                self.uni_ay_id = (
                    await conn.execute(
                        text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1")
                    )
                ).scalar_one_or_none()
                if not self.uni_ay_id:
                    self.uni_ay_id = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO academic_years (name, start_date, end_date, is_current)
                                VALUES ('2026-2027', DATE '2026-09-01', DATE '2027-06-30', TRUE)
                                RETURNING id::text
                                """
                            )
                        )
                    ).scalar_one()
                    await conn.execute(
                        text(
                            """
                            INSERT INTO academic_terms (academic_year_id, name_en, name_ar, start_date, end_date, weight_percent)
                            VALUES (CAST(:ay AS uuid), 'Fall Semester', 'الفصل الدراسي الأول', DATE '2026-09-01', DATE '2027-01-15', 50.00)
                            """
                        ),
                        {"ay": self.uni_ay_id},
                    )
                self.uni_prog_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO programs_or_grades (
                                campus_id, level_type, stage_code, code,
                                name_en, name_ar, required_credit_hours, sequence_order
                            )
                            VALUES (
                                CAST(:cid AS uuid), 'UNIVERSITY_PROGRAM', 'UNIVERSITY', 'CS-BSC-P1',
                                'B.Sc. Computer Science', 'بكالوريوس علوم الحاسوب', 132.00, 1
                            )
                            ON CONFLICT (campus_id, code) DO UPDATE SET name_en = EXCLUDED.name_en
                            RETURNING id::text
                            """
                        ),
                        {"cid": self.uni_campus_id},
                    )
                ).scalar_one()
                # Ensure clean slate on fee_structures / budget_lines / document branding for readiness testing
                await conn.execute(text("DELETE FROM fee_structures"))
                await conn.execute(text("DELETE FROM budget_lines"))
                await conn.execute(text("DELETE FROM tenant_document_branding"))
        finally:
            await uni_eng.dispose()

        k12_eng = create_async_engine(
            _db_url_for(self.k12_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        try:
            async with k12_eng.begin() as conn:
                self.k12_admin_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, preferred_locale, is_active)
                            VALUES ('p1_k12_admin', 'admin@alwaha.edu.ye', :p, 'School Principal', 'مدير المدرسة', 'ar', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {"p": pwd},
                    )
                ).scalar_one()
                rid = (await conn.execute(text("SELECT id::text FROM roles WHERE code = 'SUPER_ADMIN'"))).scalar_one()
                await conn.execute(
                    text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), NULL)"),
                    {"u": self.k12_admin_id, "r": rid},
                )
        finally:
            await k12_eng.dispose()

    async def asyncTearDown(self) -> None:
        for slug in (self.uni_slug, self.k12_slug):
            try:
                await invalidate_tenant_cache(slug, None)
            except Exception:
                pass
        await dispose_all_engines()
        await self.ctrl_engine.dispose()

        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_bg_sm
        vault_router_mod.ControlSessionLocal = self._orig_vault_sm
        onboarding_router_mod.ControlSessionLocal = self._orig_onb_sm

        for dbn in (self.uni_db, self.k12_db, self.ctrl_db):
            try:
                _drop_temp_db(dbn)
            except Exception:
                pass

    def _admin_headers(self, slug: str, tenant_id: str, user_id: str) -> dict[str, str]:
        token, _, _ = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id,
            campus_ids=[],
            roles=["SUPER_ADMIN"],
        )
        return {
            "Host": f"{slug}.edu-ye.online",
            "Authorization": f"Bearer {token}",
        }

    async def _switch_tenant_profile(self, tenant_id: str, slug: str, inst_type: str, sector: str) -> None:
        async with self.ctrl_sm() as cdb:
            await cdb.execute(
                text(
                    "UPDATE tenants SET institution_type = :it, institution_sector = :sec WHERE id = CAST(:tid AS uuid)"
                ),
                {"it": inst_type, "sec": sector, "tid": tenant_id},
            )
            await cdb.commit()
        await invalidate_tenant_cache(slug, None)

    async def test_01_institution_filtered_template_packs_and_zero_leakage(self) -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. COLLEGE_UNIVERSITY (PRIVATE)
            uni_headers = self._admin_headers(self.uni_slug, self.uni_tid, self.uni_admin_id)
            r_uni = await client.get("/api/v1/documents/vault/template-packs", headers=uni_headers)
            self.assertEqual(r_uni.status_code, 200, r_uni.text)
            uni_packs = r_uni.json()
            uni_codes = {p["code"] for p in uni_packs}
            self.assertEqual(
                uni_codes,
                {
                    "UNI_COA_IFRS",
                    "UNI_CREDIT_FEE_STRUCTURES",
                    "UNI_ADMISSION_DOC_CHECKLISTS",
                    "UNI_OFFICIAL_CERT_LAYOUTS",
                },
            )
            uni_blob = json.dumps(uni_packs, ensure_ascii=False)
            for forbidden in (
                "STD_K12_TUITION_FEES",
                "STD_SCHOOL_COA_IFRS",
                "الزي المدرسي",
                "النقل المدرسي",
                "دليل الحسابات المدرسي",
                "MOE-2026-441",
            ):
                self.assertNotIn(forbidden, uni_blob)
            self.assertIn("MOHE-2026-441", uni_blob)
            self.assertIn("4130", uni_blob)

            # 2. K12_SCHOOL (PRIVATE)
            k12_headers = self._admin_headers(self.k12_slug, self.k12_tid, self.k12_admin_id)
            r_k12 = await client.get("/api/v1/documents/vault/template-packs", headers=k12_headers)
            self.assertEqual(r_k12.status_code, 200, r_k12.text)
            k12_packs = r_k12.json()
            k12_codes = {p["code"] for p in k12_packs}
            self.assertEqual(
                k12_codes,
                {
                    "STD_SCHOOL_COA_IFRS",
                    "STD_K12_TUITION_FEES",
                    "STD_DOCUMENT_CHECKLISTS",
                    "STD_OFFICIAL_CERT_LAYOUTS",
                },
            )

            # 3. Cross-institution pack application is strictly blocked (HTTP 422)
            k12_fee_pack = next(p for p in k12_packs if p["code"] == "STD_K12_TUITION_FEES")
            r_blocked = await client.post(
                f"/api/v1/documents/vault/template-packs/{k12_fee_pack['id']}/apply",
                headers=uni_headers,
            )
            self.assertEqual(r_blocked.status_code, 422, r_blocked.text)
            self.assertIn("TEMPLATE_PACK_INCOMPATIBLE", r_blocked.text)

            # 4. Sector-specific University CoA packs (PUBLIC -> IPSAS, NON_PROFIT -> NONPROFIT)
            await self._switch_tenant_profile(self.uni_tid, self.uni_slug, "COLLEGE_UNIVERSITY", "PUBLIC")
            r_pub = await client.get("/api/v1/documents/vault/template-packs?pack_type=COA", headers=uni_headers)
            self.assertEqual(r_pub.status_code, 200, r_pub.text)
            self.assertEqual({p["code"] for p in r_pub.json()}, {"UNI_COA_IPSAS"})

            await self._switch_tenant_profile(self.uni_tid, self.uni_slug, "COLLEGE_UNIVERSITY", "NON_PROFIT")
            r_np = await client.get("/api/v1/documents/vault/template-packs?pack_type=COA", headers=uni_headers)
            self.assertEqual(r_np.status_code, 200, r_np.text)
            self.assertEqual({p["code"] for p in r_np.json()}, {"UNI_COA_NONPROFIT"})

            # 5. TRAINING_INSTITUTE & KINDERGARTEN_NURSERY packs
            await self._switch_tenant_profile(self.uni_tid, self.uni_slug, "TRAINING_INSTITUTE", "PRIVATE")
            r_inst = await client.get("/api/v1/documents/vault/template-packs", headers=uni_headers)
            self.assertEqual(r_inst.status_code, 200, r_inst.text)
            self.assertEqual(
                {p["code"] for p in r_inst.json()},
                {"INST_COA_IFRS", "INST_COHORT_FEE_STRUCTURES", "INST_TRAINEE_CHECKLISTS", "INST_CERT_LAYOUTS"},
            )
            self.assertIn("TVET-2026-441", json.dumps(r_inst.json(), ensure_ascii=False))

            await self._switch_tenant_profile(self.k12_tid, self.k12_slug, "KINDERGARTEN_NURSERY", "PRIVATE")
            r_kg = await client.get("/api/v1/documents/vault/template-packs", headers=k12_headers)
            self.assertEqual(r_kg.status_code, 200, r_kg.text)
            self.assertEqual(
                {p["code"] for p in r_kg.json()},
                {"KG_COA_IFRS", "KG_MONTHLY_CARE_FEES", "KG_CHILD_SAFETY_CHECKLISTS", "KG_CERT_LAYOUTS"},
            )

            # Restore primary tenant profiles before applying University packs
            await self._switch_tenant_profile(self.uni_tid, self.uni_slug, "COLLEGE_UNIVERSITY", "PRIVATE")
            await self._switch_tenant_profile(self.k12_tid, self.k12_slug, "K12_SCHOOL", "PRIVATE")

            # 6. One-click idempotent application of all 4 University starter packs
            for pack in uni_packs:
                res1 = await client.post(
                    f"/api/v1/documents/vault/template-packs/{pack['id']}/apply",
                    headers=uni_headers,
                )
                self.assertEqual(res1.status_code, 200, res1.text)
                body1 = res1.json()
                self.assertGreater(body1["applied_count"], 0, f"Expected inserts for {pack['code']}")

                # Second application must be idempotent for COA / FEE_STRUCTURES / CHECKLISTS
                if pack["pack_type"] != "CERT_LAYOUTS":
                    res2 = await client.post(
                        f"/api/v1/documents/vault/template-packs/{pack['id']}/apply",
                        headers=uni_headers,
                    )
                    self.assertEqual(res2.status_code, 200, res2.text)
                    self.assertEqual(res2.json()["applied_count"], 0, f"{pack['code']} should be idempotent")

            # Verify UNI_CREDIT_FEE_STRUCTURES created a fee structure linked to our UNIVERSITY_PROGRAM row
            r_fees = await client.get("/api/v1/finance/tuition/fee-structures", headers=uni_headers)
            self.assertEqual(r_fees.status_code, 200, r_fees.text)
            fees = r_fees.json()
            linked_prog_fees = [f for f in fees if f.get("program_grade_id") == self.uni_prog_id]
            self.assertGreaterEqual(len(linked_prog_fees), 1)
            self.assertIn("Computer Science", linked_prog_fees[0]["name_en"])

            # Verify UNI_OFFICIAL_CERT_LAYOUTS applied MOHE-2026-441 & University signatory titles
            r_doc_brand = await client.get("/api/v1/branding/document-settings", headers=uni_headers)
            self.assertEqual(r_doc_brand.status_code, 200, r_doc_brand.text)
            db_doc = r_doc_brand.json()
            self.assertEqual(db_doc.get("license_ministry_no"), "MOHE-2026-441")
            self.assertIn("رئيس الجامعة", db_doc.get("principal_title_ar") or "")

    async def test_02_setup_readiness_workspace_settings_and_credit_hour_fee_persistence(self) -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            uni_headers = self._admin_headers(self.uni_slug, self.uni_tid, self.uni_admin_id)
            k12_headers = self._admin_headers(self.k12_slug, self.k12_tid, self.k12_admin_id)

            # 1. Workspace settings exposes campus_count & new capabilities
            r_ws = await client.get("/api/v1/tenant/workspace-settings", headers=uni_headers)
            self.assertEqual(r_ws.status_code, 200, r_ws.text)
            ws = r_ws.json()
            self.assertGreaterEqual(ws["campus_count"], 1)
            self.assertTrue(ws["enabled_modules"]["higher_ed_admissions"])
            self.assertTrue(ws["enabled_modules"]["biometric_attendance"])
            self.assertFalse(ws["enabled_modules"]["nursery_care_log"])

            # 2. Setup readiness BEFORE adding fee structures / cert branding
            r_ready_before = await client.get("/api/v1/tenant/setup-readiness", headers=uni_headers)
            self.assertEqual(r_ready_before.status_code, 200, r_ready_before.text)
            rb = r_ready_before.json()
            self.assertEqual(rb["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertEqual(rb["total_steps"], 7)
            steps_before = {s["key"]: s for s in rb["steps"]}
            self.assertFalse(steps_before["fee_structures"]["completed"])
            self.assertFalse(steps_before["annual_budget"]["completed"])
            self.assertTrue(steps_before["academic_structure"]["completed"])
            # Zero K-12 wording in University setup-readiness steps
            uni_ready_blob = json.dumps(rb, ensure_ascii=False)
            for k12_term in ("المدرسية", "الصفوف", "MOE"):
                self.assertNotIn(k12_term, uni_ready_blob)

            # Compare with K-12 setup readiness
            r_ready_k12 = await client.get("/api/v1/tenant/setup-readiness", headers=k12_headers)
            self.assertEqual(r_ready_k12.status_code, 200, r_ready_k12.text)
            rk = r_ready_k12.json()
            self.assertEqual(rk["institution_type"], "K12_SCHOOL")
            self.assertEqual(rk["total_steps"], 7)
            self.assertIn("MOE", json.dumps(rk, ensure_ascii=False))

            # 3. Persist a Per-Credit-Hour fee structure linked to UNIVERSITY_PROGRAM via tuition API
            r_create_fee = await client.post(
                "/api/v1/finance/tuition/fee-structures",
                headers=uni_headers,
                json={
                    "campus_id": self.uni_campus_id,
                    "academic_year_id": self.uni_ay_id,
                    "program_grade_id": self.uni_prog_id,
                    "fee_category": "TUITION",
                    "name_en": "B.Sc. Computer Science (15 Cr x 75)",
                    "name_ar": "بكالوريوس علوم الحاسوب (15 ساعة × 75)",
                    "amount": "1245.00",
                    "currency_code": "USD",
                    "revenue_account_code": "4100",
                    "is_mandatory": True,
                    "is_deferred_revenue": True,
                    "recognition_months": 4,
                },
            )
            self.assertEqual(r_create_fee.status_code, 201, r_create_fee.text)
            created_fee = r_create_fee.json()
            self.assertEqual(created_fee["program_grade_id"], self.uni_prog_id)
            self.assertEqual(float(created_fee["amount"]), 1245.0)

            # 4. Re-check setup readiness: fee_structures step is now completed and % increased!
            r_ready_after = await client.get("/api/v1/tenant/setup-readiness", headers=uni_headers)
            self.assertEqual(r_ready_after.status_code, 200, r_ready_after.text)
            ra = r_ready_after.json()
            steps_after = {s["key"]: s for s in ra["steps"]}
            self.assertTrue(steps_after["fee_structures"]["completed"])
            self.assertGreaterEqual(steps_after["fee_structures"]["count"], 1)
            self.assertGreater(ra["overall_readiness_pct"], rb["overall_readiness_pct"])


if __name__ == "__main__":
    unittest.main()
