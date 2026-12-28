"""Real PostgreSQL Integration Tests for Sector × Institution Policy Engine (Phase S1 — ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated Tenant DBs):
  1. Canonical 2D Policy Matrix (`sector_rules.py`): all 5 institution types × 3 sectors (15 pairs)
     plus backward compatibility for legacy aliases (`K12`, `COLLEGE`, `MULTI_CAMPUS`).
  2. Control Migration `0009_sector_policy_and_nonprofit` (`NON_PROFIT` constraint + `workspace_policy_json`)
     and Tenant Migration `0027_sector_institution_workspace_settings` (tables, audit triggers, permissions).
  3. Adaptive Tenant Seeding (`seed_tenant.py`):
       - `PRIVATE` vs `PUBLIC` vs `NON_PROFIT` `institution_workspace_settings` rows
       - Sector-specific CoA accounts (`4115`, `3115`, `4125`) seeded for `PUBLIC` & `NON_PROFIT`
  4. Strict Budget Encumbrance Block (`STRICT_ENCUMBRANCE_BLOCK` -> 422 `BUDGET_EXCEEDED`) for `PUBLIC`
     on AP bills (`POST /ap/invoices` & `POST /ap/invoices/{id}/post`) vs non-blocking `ADVISORY` warning
     for `PRIVATE` tenants.
  5. Government Appropriations & Donor Grants CRUD + GL Posting (`/api/v1/finance/appropriations-grants`):
       - Unrestricted Government Appropriation -> `DR 1102 / CR 4115`
       - Restricted Endowment / Donor Grant -> `DR 1102 / CR 3115`
  6. `/api/v1/tenant/workspace-settings` RBAC (`SUPER_ADMIN` vs `PRINCIPAL` vs `TEACHER`),
     SaaS Plan boundary enforcement (`402 MODULE_NOT_IN_PLAN`), Control Plane sync, and
     Super Admin filtering (`institution_type` & `sector_type`) + Policy Override API.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import psycopg2
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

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
import app.modules.admin_cms.super_admin_and_cms_router as sa_router_mod
import app.modules.onboarding.router as onboarding_router_mod
from app.core.sector_rules import (
    CANONICAL_INSTITUTION_TYPES,
    WORKSPACE_MODULE_KEYS,
    get_sector_coa_accounts,
    get_sector_institution_policy,
    get_sector_institution_policy_matrix,
    get_sector_policy,
)
from app.core.security import AuthenticatedUser, create_access_token
from app.core.tenancy import (
    TenantContext,
    dispose_all_engines,
    encrypt_secret,
    invalidate_tenant_cache,
)
from app.main import app
from app.modules.admin_cms.super_admin_and_cms_router import (
    SuperAdminTenantPolicyPatchRequest,
    get_super_admin_tenant_policy,
    list_tenants,
    patch_super_admin_tenant_policy,
)
from app.modules.finance.core_accounting_router import post_draft_ap_bill
from app.modules.finance.router import (
    AppropriationGrantCreatePayload,
    AppropriationGrantPostGlPayload,
    BudgetLineCreatePayload,
    create_appropriation_or_grant,
    create_budget_line,
    delete_appropriation_or_grant,
    list_appropriations_and_grants,
    post_appropriation_grant_to_gl,
)
from app.modules.finance.subledgers_router import (
    APInvoiceCreate,
    VendorCreate,
    create_ap_vendor_bill,
    create_vendor,
)
from app.modules.onboarding.router import (
    TenantWorkspaceSettingsPatchRequest,
    get_tenant_workspace_settings,
    patch_tenant_workspace_settings,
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
        [sys.executable, "-m", "alembic", "-c", "alembic_control.ini", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_control upgrade head failed:\n{proc.stdout}\n{proc.stderr}")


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
        raise RuntimeError(f"alembic_tenant upgrade head failed:\n{proc.stdout}\n{proc.stderr}")


def _make_user(
    user_id: UUID,
    tenant_id: str,
    *,
    roles: list[str],
    permissions: list[str],
) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=str(user_id),
        tenant_id=tenant_id,
        username=f"s1_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@s1.test",
        phone=None,
        full_name_en="Policy Test User",
        full_name_ar="مستخدم اختبار السياسة",
        preferred_locale="ar",
        roles=roles,
        campus_ids=[],
        has_all_campus_access=True,
        permissions=permissions,
        token_jti=uuid4().hex,
    )


class TestSectorInstitutionPolicyMatrixUnit(unittest.TestCase):
    def test_canonical_15_pair_policy_matrix_and_legacy_aliases(self) -> None:
        matrix = get_sector_institution_policy_matrix()
        self.assertEqual(set(matrix.keys()), set(CANONICAL_INSTITUTION_TYPES))
        for inst in CANONICAL_INSTITUTION_TYPES:
            self.assertEqual(set(matrix[inst].keys()), {"PRIVATE", "PUBLIC", "NON_PROFIT"})
            for sec in ("PRIVATE", "PUBLIC", "NON_PROFIT"):
                pol = get_sector_institution_policy(inst, sec)
                self.assertEqual(pol.institution_type, inst)
                self.assertEqual(pol.sector_type, sec)
                for mk in WORKSPACE_MODULE_KEYS:
                    self.assertIn(mk, pol.default_enabled_modules)

        # Spot-check key deterministic presets
        k12_priv = get_sector_institution_policy("K12", "PRIVATE")
        self.assertEqual(k12_priv.institution_type, "K12_SCHOOL")
        self.assertEqual(k12_priv.accounting_mode, "IFRS_COMMERCIAL")
        self.assertEqual(k12_priv.equity_module_mode, "SHAREHOLDERS_EQUITY")
        self.assertEqual(k12_priv.budget_enforcement, "ADVISORY")
        self.assertEqual(k12_priv.tuition_billing_mode, "COMMERCIAL_INSTALLMENTS")
        self.assertTrue(k12_priv.allow_commercial_late_fees)
        self.assertEqual(k12_priv.portal_mode, "PARENT_AND_STUDENT")
        self.assertTrue(k12_priv.default_enabled_modules["shareholders_equity"])
        self.assertFalse(k12_priv.default_enabled_modules["government_appropriations"])

        k12_pub = get_sector_institution_policy("K12_SCHOOL", "PUBLIC")
        self.assertEqual(k12_pub.accounting_mode, "IPSAS_PUBLIC_BUDGET")
        self.assertEqual(k12_pub.equity_module_mode, "GOVERNMENT_APPROPRIATIONS")
        self.assertEqual(k12_pub.budget_enforcement, "STRICT_ENCUMBRANCE_BLOCK")
        self.assertEqual(k12_pub.tuition_billing_mode, "STATUTORY_AND_SUBSIDY")
        self.assertFalse(k12_pub.allow_commercial_late_fees)
        self.assertTrue(k12_pub.default_enabled_modules["government_appropriations"])
        self.assertFalse(k12_pub.default_enabled_modules["shareholders_equity"])

        uni_np = get_sector_institution_policy("COLLEGE", "NON_PROFIT")
        self.assertEqual(uni_np.institution_type, "COLLEGE_UNIVERSITY")
        self.assertEqual(uni_np.accounting_mode, "NON_PROFIT_FUND")
        self.assertEqual(uni_np.equity_module_mode, "ENDOWMENTS_AND_DONORS")
        self.assertEqual(uni_np.budget_enforcement, "FUND_RESTRICTED")
        self.assertEqual(uni_np.tuition_billing_mode, "CREDIT_HOUR_AND_PROGRAM")
        self.assertFalse(uni_np.allow_commercial_late_fees)
        self.assertEqual(uni_np.portal_mode, "STUDENT_SELF_SERVICE")
        self.assertTrue(uni_np.default_enabled_modules["credit_hour_registration"])
        self.assertTrue(uni_np.default_enabled_modules["donor_funds"])

        train_priv = get_sector_institution_policy("TRAINING_INSTITUTE", "PRIVATE")
        self.assertEqual(train_priv.tuition_billing_mode, "COHORT_PER_COURSE")
        self.assertEqual(train_priv.portal_mode, "TRAINEE_PORTAL")

        kg_priv = get_sector_institution_policy("KINDERGARTEN_NURSERY", "PRIVATE")
        self.assertEqual(kg_priv.tuition_billing_mode, "MONTHLY_SUBSCRIPTION")
        self.assertEqual(kg_priv.portal_mode, "PARENT_CARE_LOG")
        self.assertTrue(kg_priv.default_enabled_modules["nursery_care_log"])
        self.assertFalse(kg_priv.default_enabled_modules["remote_exams"])

        grp_pub = get_sector_institution_policy("MULTI_CAMPUS", "PUBLIC")
        self.assertEqual(grp_pub.institution_type, "MULTI_CAMPUS_GROUP")
        self.assertTrue(grp_pub.default_enabled_modules["group_consolidation"])

        # Legacy 1D sector helper supports NON_PROFIT cleanly
        np_1d = get_sector_policy("NON_PROFIT")
        self.assertEqual(np_1d.institution_sector, "NON_PROFIT")
        self.assertEqual(len(get_sector_coa_accounts("PUBLIC")), 3)
        self.assertEqual(len(get_sector_coa_accounts("NON_PROFIT")), 3)
        self.assertEqual(len(get_sector_coa_accounts("PRIVATE")), 0)


@unittest.skipUnless(
    os.getenv("POSTGRES_ADMIN_URL"),
    "POSTGRES_ADMIN_URL is required for real PostgreSQL Phase S1 integration tests.",
)
class TestSectorInstitutionPolicyS1PostgresIntegration(unittest.TestCase):
    def setUp(self) -> None:
        suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_s1_ctrl_{suffix}"
        self.priv_db = f"test_s1_priv_{suffix}"
        self.pub_db = f"test_s1_pub_{suffix}"
        self.np_db = f"test_s1_np_{suffix}"
        self.created_dbs: list[str] = []
        self.created_slugs: list[str] = []

        _create_temp_db(self.ctrl_db)
        self.created_dbs.append(self.ctrl_db)
        _run_alembic_control_head(self.ctrl_db)

        for db_name in (self.priv_db, self.pub_db, self.np_db):
            _create_temp_db(db_name)
            self.created_dbs.append(db_name)
            _run_alembic_tenant_head(db_name)

    def tearDown(self) -> None:
        for db_name in self.created_dbs:
            _drop_temp_db(db_name)

    async def _seed_user_in_tenant(self, db: AsyncSession, role_code: str = "SUPER_ADMIN") -> UUID:
        uid = uuid4()
        await db.execute(
            text(
                """
                INSERT INTO users (id, username, email, full_name_en, full_name_ar, password_hash, is_active)
                VALUES (:id, :u, :e, :en, :ar, 'hash', TRUE)
                """
            ),
            {
                "id": uid,
                "u": f"u_{uid.hex[:8]}",
                "e": f"{uid.hex[:8]}@s1.test",
                "en": f"Test {role_code}",
                "ar": f"اختبار {role_code}",
            },
        )
        await db.execute(
            text(
                """
                INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                SELECT :uid, id, NULL FROM roles WHERE code = :rc
                ON CONFLICT DO NOTHING
                """
            ),
            {"uid": uid, "rc": role_code},
        )
        await db.commit()
        return uid

    def test_end_to_end_seeding_budget_block_grants_rbac_and_plan_enforcement(self) -> None:
        asyncio.run(self._run_full_flow())

    async def _run_full_flow(self) -> None:
        # 1. Adaptive seeding for PRIVATE, PUBLIC, NON_PROFIT
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.priv_db),
            institution_sector="PRIVATE",
            institution_type="K12_SCHOOL",
            name_en="Al-Noor Private School",
            name_ar="مدارس النور الخاصة",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.pub_db),
            institution_sector="PUBLIC",
            institution_type="K12_SCHOOL",
            name_en="Al-Thawra Public School",
            name_ar="مدرسة الثورة الحكومية",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.np_db),
            institution_sector="NON_PROFIT",
            institution_type="TRAINING_INSTITUTE",
            name_en="Al-Khair Endowment Institute",
            name_ar="معهد الخير الوقفي للتدريب",
        )

        ctrl_engine = create_async_engine(_db_url_for(self.ctrl_db), connect_args={"statement_cache_size": 0})
        ctrl_sm = async_sessionmaker(ctrl_engine, expire_on_commit=False)
        priv_engine = create_async_engine(_db_url_for(self.priv_db), connect_args={"statement_cache_size": 0})
        pub_engine = create_async_engine(_db_url_for(self.pub_db), connect_args={"statement_cache_size": 0})
        np_engine = create_async_engine(_db_url_for(self.np_db), connect_args={"statement_cache_size": 0})

        orig_tenancy_csm = tenancy_mod.ControlSessionLocal
        orig_bg_csm = billing_gate_mod.ControlSessionLocal
        orig_onb_csm = onboarding_router_mod.ControlSessionLocal
        orig_sa_csm = sa_router_mod.ControlSessionLocal
        tenancy_mod.ControlSessionLocal = ctrl_sm
        billing_gate_mod.ControlSessionLocal = ctrl_sm
        onboarding_router_mod.ControlSessionLocal = ctrl_sm
        sa_router_mod.ControlSessionLocal = ctrl_sm

        try:
            priv_sm = async_sessionmaker(priv_engine, expire_on_commit=False)
            pub_sm = async_sessionmaker(pub_engine, expire_on_commit=False)
            np_sm = async_sessionmaker(np_engine, expire_on_commit=False)

            # 1A. Verify migration 0027 head, audit triggers, workspace settings & sector CoA
            async with priv_sm() as db:
                ver = (await db.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                self.assertIn(
                    ver,
                    {
                        "0027_sector_institution_workspace_settings",
                        "0028_phase_s2_nursery_care_and_group_ops",
                        "0029_institution_program_level_types",
                        "0030_higher_ed_admissions_and_student_affairs",
                        "0031_self_paced_chapters_audio_and_mastery",
                        "0032_stackable_programs_and_verifiable_credentials",
                        "0033_cefr_language_tests_and_team_seats",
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
                trig_cnt = int(
                    (
                        await db.execute(
                            text(
                                """
                                SELECT COUNT(*) FROM pg_trigger
                                WHERE tgname IN (
                                    'trg_audit_institution_workspace_settings',
                                    'trg_audit_government_appropriations_and_grants'
                                )
                                """
                            )
                        )
                    ).scalar_one()
                )
                self.assertEqual(trig_cnt, 2)
                ws = (await db.execute(text("SELECT * FROM institution_workspace_settings LIMIT 1"))).mappings().one()
                self.assertEqual(ws["sector_type"], "PRIVATE")
                self.assertEqual(ws["accounting_mode"], "IFRS_COMMERCIAL")
                self.assertEqual(ws["budget_enforcement"], "ADVISORY")
                self.assertTrue(ws["allow_late_fees"])
                priv_coa = set(
                    (await db.execute(text("SELECT code FROM gl_accounts WHERE code IN ('4115', '3115', '4125')"))).scalars().all()
                )
                self.assertEqual(priv_coa, set())

            async with pub_sm() as db:
                ws = (await db.execute(text("SELECT * FROM institution_workspace_settings LIMIT 1"))).mappings().one()
                self.assertEqual(ws["sector_type"], "PUBLIC")
                self.assertEqual(ws["accounting_mode"], "IPSAS_PUBLIC_BUDGET")
                self.assertEqual(ws["equity_module_mode"], "GOVERNMENT_APPROPRIATIONS")
                self.assertEqual(ws["budget_enforcement"], "STRICT_ENCUMBRANCE_BLOCK")
                self.assertFalse(ws["allow_late_fees"])
                pub_coa = set(
                    (await db.execute(text("SELECT code FROM gl_accounts WHERE code IN ('4115', '3115', '4125')"))).scalars().all()
                )
                self.assertEqual(pub_coa, {"4115", "3115", "4125"})

            async with np_sm() as db:
                ws = (await db.execute(text("SELECT * FROM institution_workspace_settings LIMIT 1"))).mappings().one()
                self.assertEqual(ws["institution_type"], "TRAINING_INSTITUTE")
                self.assertEqual(ws["sector_type"], "NON_PROFIT")
                self.assertEqual(ws["accounting_mode"], "NON_PROFIT_FUND")
                self.assertEqual(ws["equity_module_mode"], "ENDOWMENTS_AND_DONORS")
                self.assertEqual(ws["budget_enforcement"], "FUND_RESTRICTED")
                self.assertEqual(ws["tuition_billing_mode"], "COHORT_PER_COURSE")
                self.assertEqual(ws["portal_mode"], "TRAINEE_PORTAL")
                np_coa = set(
                    (await db.execute(text("SELECT code FROM gl_accounts WHERE code IN ('4115', '3115', '4125')"))).scalars().all()
                )
                self.assertEqual(np_coa, {"4115", "3115", "4125"})

            # 2. PUBLIC strict budget encumbrance block vs PRIVATE advisory warning
            entry_dt = date(2026, 10, 15)
            async with pub_sm() as db:
                pub_uid = await self._seed_user_in_tenant(db, "SUPER_ADMIN")
                pub_campus_id = (await db.execute(text("SELECT id FROM campuses LIMIT 1"))).scalar_one()
                pub_tenant = TenantContext(
                    tenant_id=str(uuid4()),
                    slug="s1-pub-test",
                    custom_domain=None,
                    institution_type="K12_SCHOOL",
                    institution_sector="PUBLIC",
                    status="ACTIVE",
                    db_uri=_db_url_for(self.pub_db),
                    db_ssl_mode="disable",
                    default_locale="ar",
                    currency_code="USD",
                    enabled_modules={},
                    branding_config={},
                    hide_platform_branding=False,
                )
                pub_admin = _make_user(pub_uid, pub_tenant.tenant_id, roles=["SUPER_ADMIN"], permissions=["*"])

                await create_budget_line(
                    BudgetLineCreatePayload(
                        campus_id=pub_campus_id,
                        gl_code="5300",
                        category="STATIONERY",
                        cost_class="OPEX",
                        period_half="H1",
                        month_num=10,
                        currency_code="USD",
                        planned_amount=1000.00,
                        line_description_en="Annual Stationery Allocation",
                        line_description_ar="مخصص القرطاسية السنوي",
                    ),
                    _user=pub_admin,
                    db=db,
                )
                vendor = await create_vendor(
                    VendorCreate(
                        vendor_code="VND-PUB-1",
                        name_en="National Supplies Co",
                        name_ar="شركة التوريدات الوطنية",
                        currency_code="USD",
                    ),
                    current_user=pub_admin,
                    db=db,
                )
                # Bill 1: 600 <= 1000 -> Allowed
                bill1 = await create_ap_vendor_bill(
                    APInvoiceCreate(
                        vendor_id=UUID(vendor["id"]),
                        campus_id=pub_campus_id,
                        vendor_invoice_ref="INV-PUB-001",
                        bill_date=entry_dt,
                        due_date=entry_dt + timedelta(days=30),
                        expense_gl_code="5300",
                        currency_code="USD",
                        subtotal_amount=Decimal("600.00"),
                        tax_amount=Decimal("0.00"),
                        initial_status="POSTED",
                    ),
                    tenant=pub_tenant,
                    current_user=pub_admin,
                    db=db,
                )
                self.assertEqual(bill1["status"], "POSTED")
                self.assertIsNone(bill1["budget_warning"])

                # Bill 2: 500 (projected 1100 > 1000) -> BLOCKED with 422 BUDGET_EXCEEDED
                with self.assertRaises(HTTPException) as ctx:
                    await create_ap_vendor_bill(
                        APInvoiceCreate(
                            vendor_id=UUID(vendor["id"]),
                            campus_id=pub_campus_id,
                            vendor_invoice_ref="INV-PUB-002",
                            bill_date=entry_dt,
                            due_date=entry_dt + timedelta(days=30),
                            expense_gl_code="5300",
                            currency_code="USD",
                            subtotal_amount=Decimal("500.00"),
                            tax_amount=Decimal("0.00"),
                            initial_status="POSTED",
                        ),
                        tenant=pub_tenant,
                        current_user=pub_admin,
                        db=db,
                    )
                self.assertEqual(ctx.exception.status_code, 422)
                self.assertIn("BUDGET_EXCEEDED", str(ctx.exception.detail))

                # Draft bill + post_draft_ap_bill -> also BLOCKED with 422 BUDGET_EXCEEDED
                draft_bill = await create_ap_vendor_bill(
                    APInvoiceCreate(
                        vendor_id=UUID(vendor["id"]),
                        campus_id=pub_campus_id,
                        vendor_invoice_ref="INV-PUB-003-DRAFT",
                        bill_date=entry_dt,
                        due_date=entry_dt + timedelta(days=30),
                        expense_gl_code="5300",
                        currency_code="USD",
                        subtotal_amount=Decimal("500.00"),
                        tax_amount=Decimal("0.00"),
                        initial_status="DRAFT",
                    ),
                    tenant=pub_tenant,
                    current_user=pub_admin,
                    db=db,
                )
                with self.assertRaises(HTTPException) as ctx2:
                    await post_draft_ap_bill(
                        UUID(draft_bill["id"]),
                        tenant=pub_tenant,
                        current_user=pub_admin,
                        db=db,
                    )
                self.assertEqual(ctx2.exception.status_code, 422)
                self.assertIn("BUDGET_EXCEEDED", str(ctx2.exception.detail))

                # 3A. Government Appropriation CRUD + GL Posting (DR 1102 / CR 4115)
                grant = await create_appropriation_or_grant(
                    AppropriationGrantCreatePayload(
                        campus_id=pub_campus_id,
                        grant_code="MOE-2026-01",
                        title_en="Ministry Q1 Operational Appropriation",
                        title_ar="المخصص التشغيلي الوزاري للربع الأول",
                        source_entity_en="Ministry of Education",
                        source_entity_ar="وزارة التربية والتعليم",
                        source_type="MINISTRY",
                        fiscal_year="2026-2027",
                        restricted_fund_flag=False,
                        currency_code="USD",
                        allocated_amount=Decimal("25000.00"),
                    ),
                    tenant=pub_tenant,
                    current_user=pub_admin,
                    db=db,
                )
                self.assertEqual(grant["gl_credit_account_code"], "4115")
                self.assertEqual(grant["remaining_balance"], 25000.0)

                posted_grant = await post_appropriation_grant_to_gl(
                    UUID(grant["id"]),
                    AppropriationGrantPostGlPayload(
                        disbursement_amount=Decimal("25000.00"),
                        debit_account_code="1102",
                        entry_date=entry_dt,
                    ),
                    tenant=pub_tenant,
                    current_user=pub_admin,
                    db=db,
                )
                self.assertEqual(posted_grant["status"], "DISBURSED")
                self.assertEqual(posted_grant["remaining_balance"], 0.0)
                self.assertIsNotNone(posted_grant["journal_entry_id"])

                je_lines = (
                    await db.execute(
                        text(
                            """
                            SELECT ga.code, jl.debit::float AS debit, jl.credit::float AS credit
                            FROM journal_lines jl
                            JOIN gl_accounts ga ON ga.id = jl.account_id
                            WHERE jl.journal_entry_id = CAST(:je AS uuid)
                            ORDER BY ga.code ASC
                            """
                        ),
                        {"je": posted_grant["journal_entry_id"]},
                    )
                ).mappings().all()
                self.assertEqual(
                    [(r["code"], r["debit"], r["credit"]) for r in je_lines],
                    [("1102", 25000.0, 0.0), ("4115", 0.0, 25000.0)],
                )

                # Cannot delete disbursed grant
                with self.assertRaises(HTTPException) as del_ctx:
                    await delete_appropriation_or_grant(UUID(grant["id"]), _user=pub_admin, db=db)
                self.assertEqual(del_ctx.exception.status_code, 409)

                listed_grants = await list_appropriations_and_grants(
                    fiscal_year="2026-2027",
                    status_filter="DISBURSED",
                    restricted_fund_flag=False,
                    campus_id=pub_campus_id,
                    _user=pub_admin,
                    db=db,
                )
                self.assertEqual(len(listed_grants), 1)

            # 2B. PRIVATE advisory warning (non-blocking) when exceeding budget
            async with priv_sm() as db:
                priv_uid = await self._seed_user_in_tenant(db, "SUPER_ADMIN")
                priv_campus_id = (await db.execute(text("SELECT id FROM campuses LIMIT 1"))).scalar_one()
                priv_tenant = TenantContext(
                    tenant_id=str(uuid4()),
                    slug="s1-priv-test",
                    custom_domain=None,
                    institution_type="K12_SCHOOL",
                    institution_sector="PRIVATE",
                    status="ACTIVE",
                    db_uri=_db_url_for(self.priv_db),
                    db_ssl_mode="disable",
                    default_locale="ar",
                    currency_code="USD",
                    enabled_modules={},
                    branding_config={},
                    hide_platform_branding=False,
                )
                priv_admin = _make_user(priv_uid, priv_tenant.tenant_id, roles=["SUPER_ADMIN"], permissions=["*"])

                await create_budget_line(
                    BudgetLineCreatePayload(
                        campus_id=priv_campus_id,
                        gl_code="5300",
                        category="STATIONERY",
                        cost_class="OPEX",
                        period_half="H1",
                        month_num=10,
                        currency_code="USD",
                        planned_amount=1000.00,
                        line_description_en="Private Stationery Budget",
                        line_description_ar="ميزانية القرطاسية",
                    ),
                    _user=priv_admin,
                    db=db,
                )
                vendor = await create_vendor(
                    VendorCreate(
                        vendor_code="VND-PRIV-1",
                        name_en="Commercial Supplies",
                        name_ar="توريدات تجارية",
                        currency_code="USD",
                    ),
                    current_user=priv_admin,
                    db=db,
                )
                bill_over = await create_ap_vendor_bill(
                    APInvoiceCreate(
                        vendor_id=UUID(vendor["id"]),
                        campus_id=priv_campus_id,
                        vendor_invoice_ref="INV-PRIV-OVER",
                        bill_date=entry_dt,
                        due_date=entry_dt + timedelta(days=30),
                        expense_gl_code="5300",
                        currency_code="USD",
                        subtotal_amount=Decimal("1250.00"),
                        tax_amount=Decimal("0.00"),
                        initial_status="POSTED",
                    ),
                    tenant=priv_tenant,
                    current_user=priv_admin,
                    db=db,
                )
                self.assertEqual(bill_over["status"], "POSTED")
                self.assertIsNotNone(bill_over["budget_warning"])
                self.assertEqual(bill_over["budget_warning"]["error_code"], "BUDGET_EXCEEDED")
                self.assertEqual(bill_over["budget_warning"]["enforcement_mode"], "ADVISORY")

            # 3B. NON_PROFIT Restricted Endowment Grant GL Posting (DR 1102 / CR 3115)
            async with np_sm() as db:
                np_uid = await self._seed_user_in_tenant(db, "SUPER_ADMIN")
                np_campus_id = (await db.execute(text("SELECT id FROM campuses LIMIT 1"))).scalar_one()
                np_tenant = TenantContext(
                    tenant_id=str(uuid4()),
                    slug="s1-np-test",
                    custom_domain=None,
                    institution_type="TRAINING_INSTITUTE",
                    institution_sector="NON_PROFIT",
                    status="ACTIVE",
                    db_uri=_db_url_for(self.np_db),
                    db_ssl_mode="disable",
                    default_locale="ar",
                    currency_code="USD",
                    enabled_modules={},
                    branding_config={},
                    hide_platform_branding=False,
                )
                np_admin = _make_user(np_uid, np_tenant.tenant_id, roles=["SUPER_ADMIN"], permissions=["*"])

                endowment = await create_appropriation_or_grant(
                    AppropriationGrantCreatePayload(
                        campus_id=np_campus_id,
                        grant_code="WAQF-2026-01",
                        title_en="Waqf Scholarship Endowment",
                        title_ar="وقف المنح التدريبية الخيرية",
                        source_entity_en="Al-Khair Endowment Trust",
                        source_entity_ar="مؤسسة الخير الوقفية",
                        source_type="ENDOWMENT",
                        fiscal_year="2026-2027",
                        restricted_fund_flag=True,
                        currency_code="USD",
                        allocated_amount=Decimal("15000.00"),
                    ),
                    tenant=np_tenant,
                    current_user=np_admin,
                    db=db,
                )
                self.assertEqual(endowment["gl_credit_account_code"], "3115")

                partial_post = await post_appropriation_grant_to_gl(
                    UUID(endowment["id"]),
                    AppropriationGrantPostGlPayload(
                        disbursement_amount=Decimal("6000.00"),
                        debit_account_code="1102",
                        entry_date=entry_dt,
                    ),
                    tenant=np_tenant,
                    current_user=np_admin,
                    db=db,
                )
                self.assertEqual(partial_post["status"], "PARTIAL")
                self.assertEqual(partial_post["remaining_balance"], 9000.0)
                je_lines = (
                    await db.execute(
                        text(
                            """
                            SELECT ga.code, jl.debit::float AS debit, jl.credit::float AS credit
                            FROM journal_lines jl
                            JOIN gl_accounts ga ON ga.id = jl.account_id
                            WHERE jl.journal_entry_id = CAST(:je AS uuid)
                            ORDER BY ga.code ASC
                            """
                        ),
                        {"je": partial_post["journal_entry_id"]},
                    )
                ).mappings().all()
                self.assertEqual(
                    [(r["code"], r["debit"], r["credit"]) for r in je_lines],
                    [("1102", 6000.0, 0.0), ("3115", 0.0, 6000.0)],
                )

            # 4. Control Plane registration (NON_PROFIT) + /api/v1/tenant/workspace-settings RBAC & Plan Enforcement + Super Admin filters
            u_pg = make_url(os.environ["POSTGRES_ADMIN_URL"])
            slug_np = f"s1-nonprofit-{uuid4().hex[:6]}"
            self.created_slugs.append(slug_np)
            plan_code = f"S1_RESTRICTED_{uuid4().hex[:6].upper()}"

            async with ctrl_sm() as ctrl_db:
                ctrl_ver = (await ctrl_db.execute(text("SELECT version_num FROM alembic_version_control"))).scalar_one()
                self.assertIn(
                    ctrl_ver,
                    {
                        "0009_sector_policy_and_nonprofit",
                        "0010_global_credential_registry",
                        "0011_platform_notification_and_backup_settings",
                        "0012_platform_client_releases",
                        "0013_oxengl_custom_domains_and_extended_branding",
                        "0014_edge_kit_entitlement_and_release_subscription_gate",
                    },
                )
                plan_id = (
                    await ctrl_db.execute(
                        text(
                            """
                            INSERT INTO saas_plans (
                                code, name_en, name_ar, billing_cycle, currency_code,
                                base_price, included_students, included_teachers,
                                included_modules_json, sector_scope, is_active
                            )
                            VALUES (
                                :code, 'S1 Restricted Plan', 'باقة محدودة', 'MONTHLY', 'USD',
                                49.00, 200, 20,
                                CAST(:mods AS jsonb), 'NON_PROFIT', TRUE
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "code": plan_code,
                            "mods": json.dumps(
                                {"lms": True, "library": True, "remote_exams": False, "transport": True}
                            ),
                        },
                    )
                ).scalar_one()

                ctrl_tid = (
                    await ctrl_db.execute(
                        text(
                            """
                            INSERT INTO tenants (
                                slug, name_en, name_ar, institution_type, institution_sector,
                                deployment_mode, db_provisioning_mode,
                                db_host, db_port, db_name, db_user, db_password_encrypted,
                                db_ssl_mode, status, enabled_modules, workspace_policy_json,
                                default_locale, currency_code
                            )
                            VALUES (
                                :slug, 'Al-Khair Non-Profit', 'معهد الخير الوقفي',
                                'TRAINING_INSTITUTE', 'NON_PROFIT',
                                'CLOUD', 'MANAGED_CLUSTER',
                                :host, :port, :db_name, :db_user, :db_pwd,
                                'disable', 'ACTIVE',
                                '{"lms": true, "library": true, "remote_exams": false}'::jsonb,
                                '{}'::jsonb, 'ar', 'USD'
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "slug": slug_np,
                            "host": u_pg.host or "127.0.0.1",
                            "port": u_pg.port or 5432,
                            "db_name": self.np_db,
                            "db_user": u_pg.username,
                            "db_pwd": encrypt_secret(u_pg.password or ""),
                        },
                    )
                ).scalar_one()

                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO tenant_subscriptions (
                            tenant_id, plan_id, plan_code, status, billing_status,
                            current_period_start, current_period_end, valid_until
                        )
                        VALUES (
                            CAST(:tid AS uuid), CAST(:pid AS uuid), :pcode, 'ACTIVE', 'ACTIVE',
                            NOW(), NOW() + INTERVAL '30 days', NOW() + INTERVAL '30 days'
                        )
                        """
                    ),
                    {"tid": ctrl_tid, "pid": plan_id, "pcode": plan_code},
                )
                await ctrl_db.commit()

            # Verify HTTP RBAC on /api/v1/tenant/workspace-settings & /api/v1/tenant/bootstrap via real FastAPI app
            async with np_sm() as db:
                super_uid = await self._seed_user_in_tenant(db, "SUPER_ADMIN")
                principal_uid = await self._seed_user_in_tenant(db, "PRINCIPAL")
                teacher_uid = await self._seed_user_in_tenant(db, "TEACHER")

            super_token, _, _ = create_access_token(
                user_id=str(super_uid),
                tenant_id=ctrl_tid,
                roles=["SUPER_ADMIN"],
                campus_ids=[],
            )
            principal_token, _, _ = create_access_token(
                user_id=str(principal_uid),
                tenant_id=ctrl_tid,
                roles=["PRINCIPAL"],
                campus_ids=[],
            )
            teacher_token, _, _ = create_access_token(
                user_id=str(teacher_uid),
                tenant_id=ctrl_tid,
                roles=["TEACHER"],
                campus_ids=[],
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://testserver") as client:
                # Bootstrap exposes full policy + enabled_modules
                boot = await client.get(
                    "/api/v1/tenant/bootstrap",
                    headers={"X-Tenant-Slug": slug_np},
                )
                self.assertEqual(boot.status_code, 200, boot.text)
                boot_json = boot.json()
                self.assertEqual(boot_json["sector_type"], "NON_PROFIT")
                self.assertEqual(boot_json["policy"]["accounting_mode"], "NON_PROFIT_FUND")
                self.assertEqual(boot_json["policy"]["tuition_billing_mode"], "COHORT_PER_COURSE")
                self.assertIn("donor_funds", boot_json["enabled_modules"])

                # TEACHER -> 403 on GET & PATCH
                r_t_get = await client.get(
                    "/api/v1/tenant/workspace-settings",
                    headers={"X-Tenant-Slug": slug_np, "Authorization": f"Bearer {teacher_token}"},
                )
                self.assertEqual(r_t_get.status_code, 403)

                # PRINCIPAL -> 200 on GET, 403 on PATCH
                r_p_get = await client.get(
                    "/api/v1/tenant/workspace-settings",
                    headers={"X-Tenant-Slug": slug_np, "Authorization": f"Bearer {principal_token}"},
                )
                self.assertEqual(r_p_get.status_code, 200, r_p_get.text)
                self.assertIn("remote_exams", r_p_get.json()["plan_entitlements"]["locked_disabled_modules"])

                r_p_patch = await client.patch(
                    "/api/v1/tenant/workspace-settings",
                    headers={"X-Tenant-Slug": slug_np, "Authorization": f"Bearer {principal_token}"},
                    json={"ministry_license_no": "UNAUTHORIZED"},
                )
                self.assertEqual(r_p_patch.status_code, 403)

                # SUPER_ADMIN -> Blocked with 402 MODULE_NOT_IN_PLAN when enabling plan-excluded module `remote_exams`
                r_plan_block = await client.patch(
                    "/api/v1/tenant/workspace-settings",
                    headers={"X-Tenant-Slug": slug_np, "Authorization": f"Bearer {super_token}"},
                    json={"enabled_modules_json": {"remote_exams": True}},
                )
                self.assertEqual(r_plan_block.status_code, 402, r_plan_block.text)
                self.assertIn("MODULE_NOT_IN_PLAN", r_plan_block.text)

                # SUPER_ADMIN -> Succeeds updating accreditation & toggling allowed module
                r_ok = await client.patch(
                    "/api/v1/tenant/workspace-settings",
                    headers={"X-Tenant-Slug": slug_np, "Authorization": f"Bearer {super_token}"},
                    json={
                        "ministry_license_no": "WAQF-LIC-2026-99",
                        "tax_or_treasury_id": "NP-TR-7741",
                        "accreditation_body": "Technical Education Board",
                        "enabled_modules_json": {"library": False},
                    },
                )
                self.assertEqual(r_ok.status_code, 200, r_ok.text)
                ok_data = r_ok.json()
                self.assertEqual(ok_data["ministry_license_no"], "WAQF-LIC-2026-99")
                self.assertFalse(ok_data["enabled_modules"]["library"])

            # Super Admin filter by institution_type & sector_type + Policy Override
            filtered = await list_tenants(
                institution_type="TRAINING_INSTITUTE",
                sector_type="NON_PROFIT",
                institution_sector=None,
                status_filter="ACTIVE",
            )
            self.assertTrue(any(t["slug"] == slug_np for t in filtered))

            sa_pol_before = await get_super_admin_tenant_policy(slug_np, _admin="test_super_admin")
            self.assertEqual(sa_pol_before["sector_type"], "NON_PROFIT")

            sa_pol_after = await patch_super_admin_tenant_policy(
                slug_np,
                SuperAdminTenantPolicyPatchRequest(
                    enabled_modules={"remote_exams": True},
                ),
                admin_label="test_super_admin",
            )
            self.assertTrue(sa_pol_after["enabled_modules"]["remote_exams"])

        finally:
            for slug in self.created_slugs:
                try:
                    await invalidate_tenant_cache(slug, None)
                except Exception:
                    pass
            tenancy_mod.ControlSessionLocal = orig_tenancy_csm
            billing_gate_mod.ControlSessionLocal = orig_bg_csm
            onboarding_router_mod.ControlSessionLocal = orig_onb_csm
            sa_router_mod.ControlSessionLocal = orig_sa_csm
            await ctrl_engine.dispose()
            await priv_engine.dispose()
            await pub_engine.dispose()
            await np_engine.dispose()
            await dispose_all_engines()


if __name__ == "__main__":
    unittest.main()
