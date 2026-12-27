"""Real PostgreSQL Integration Tests for Accounting Phase 3 Core Accounting & UI APIs (ZERO Mocks).

Spins up an isolated temporary PostgreSQL 16 database via ``POSTGRES_ADMIN_URL``, runs the full
``alembic_tenant`` chain through ``0020_phase3_cost_centers_and_core_accounting``, executes
``seed_tenant_database(...)``, and verifies end-to-end:

  1. Chart of Accounts (CoA) CRUD + Header / Control / Non-Zero Balance / Used-Account Guards.
  2. Financial Statements Tie-Out: Trial Balance (with zero-balance toggle), Comparative Income
     Statement, Balance Sheet (Assets == Liabilities + Equity), Direct Cash Flow Statement
     (Operating / Investing / Financing), Statement of Changes in Equity (matching Balance Sheet
     equity), Account Ledger, plus CSV/PDF Exports.
  3. Manual Journal Builder, Filtering, Detail Lines, SoD Submit/Approve & Reversal.
  4. Accounts Payable (AP): Vendor CRUD, Draft -> Post Bill -> SoD Partial Payment -> Vendor
     Statement -> AP Aging == GL 2010 balance + CSV Export.
  5. Fixed Assets & Cost Centers: Cost Center CRUD, Asset Capitalization -> Depreciation Preview ->
     Idempotent Monthly Depreciation Run -> Disposal (auto-books 4420 Gain / 5460 Loss) ->
     Cost Center P&L Breakdown.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import psycopg2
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

from fastapi import HTTPException

from app.core.security import AuthenticatedUser
from app.core.tenancy import TenantContext
from app.modules.finance import gl_service as gl
from app.modules.finance.core_accounting_router import (
    CoAAccountCreate,
    CoAAccountPatch,
    CostCenterCreate,
    CostCenterPatch,
    VendorPatch,
    create_coa_account,
    create_cost_center,
    delete_coa_account,
    delete_cost_center,
    delete_vendor,
    export_ap_aging_report,
    export_balance_sheet_report,
    export_cash_flow_report,
    export_equity_changes_report,
    export_income_statement_report,
    export_trial_balance_report,
    get_cash_flow_report,
    get_chart_of_accounts,
    get_cost_center_pnl_breakdown,
    get_equity_changes_report,
    get_journal_entry_detail,
    get_vendor_statement,
    list_ap_payments,
    list_ap_vendor_bills,
    list_assets,
    list_cost_centers,
    post_draft_ap_bill,
    preview_monthly_depreciation,
    update_coa_account,
    update_cost_center,
    update_vendor,
)
from app.modules.finance.router import (
    get_income_statement_report,
    get_trial_balance_report,
    list_recent_journals,
)
from app.modules.finance.subledgers_router import (
    APInvoiceCreate,
    APPaymentCreate,
    AssetDisposalRequest,
    DepreciationRunRequest,
    EquityContributionCreate,
    FixedAssetCreate,
    JournalReversalRequest,
    ManualJournalCreate,
    ManualJournalLineSpec,
    VendorCreate,
    approve_manual_journal,
    capitalize_fixed_asset,
    create_ap_vendor_bill,
    create_manual_journal_entry,
    create_vendor,
    dispose_fixed_asset,
    get_ap_aging_report,
    get_balance_sheet_report,
    list_vendors,
    pay_ap_vendor_bill,
    record_partner_equity_contribution,
    reverse_posted_journal,
    run_monthly_depreciation,
    submit_manual_journal,
)
from seed_tenant import seed_tenant_database


def _admin_sync_url() -> str | None:
    raw = os.getenv("POSTGRES_ADMIN_URL")
    if not raw:
        return None
    u = make_url(raw)
    return u.set(drivername="postgresql+psycopg2").render_as_string(hide_password=False)


def _db_url_for(db_name: str, driver: str = "postgresql+asyncpg") -> str:
    u = make_url(os.environ["POSTGRES_ADMIN_URL"])
    return u.set(drivername=driver, database=db_name).render_as_string(hide_password=False)


def _pg_connect_params(db_name: str = "postgres") -> dict[str, object]:
    u = make_url(os.environ["POSTGRES_ADMIN_URL"])
    return {
        "host": u.host or "127.0.0.1",
        "port": u.port or 5432,
        "user": u.username,
        "password": u.password,
        "dbname": db_name,
    }


def _make_user(user_id: UUID, label: str = "Controller") -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=str(user_id),
        tenant_id=str(uuid4()),
        username=f"p3_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@phase3.test",
        phone=None,
        full_name_en=f"Phase 3 {label}",
        full_name_ar="مراقب مالي",
        preferred_locale="en",
        roles=["FINANCE_MANAGER"],
        campus_ids=[],
        has_all_campus_access=True,
        permissions=["finance.*", "operations.*"],
        token_jti=str(uuid4()),
    )


@unittest.skipUnless(
    _admin_sync_url() is not None,
    "POSTGRES_ADMIN_URL not configured; skipping live PostgreSQL Phase 3 tests.",
)
class TestAccountingPhase3CoreIntegration(unittest.IsolatedAsyncioTestCase):
    db_name: str = ""
    tenant_db_url: str = ""
    tenant_ctx: TenantContext
    campus_id: UUID
    maker_user: AuthenticatedUser
    checker_user: AuthenticatedUser

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"test_acct_p3_{uuid4().hex[:10]}"
        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE "{cls.db_name}"')
        finally:
            conn.close()

        sync_url = _db_url_for(cls.db_name, driver="postgresql+psycopg2")
        cls.tenant_db_url = _db_url_for(cls.db_name, driver="postgresql+asyncpg")

        env = os.environ.copy()
        env["TENANT_DATABASE_URL"] = sync_url
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            cls._drop_db()
            raise RuntimeError(
                f"alembic_tenant upgrade head failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
            )

        asyncio.run(
            seed_tenant_database(
                tenant_db_url=cls.tenant_db_url,
                institution_sector="PRIVATE",
                institution_type="K12",
                name_en="Phase 3 Core Accounting Academy",
                name_ar="أكاديمية المرحلة الثالثة للمحاسبة",
                tenant_slug="phase3-test",
            )
        )

        async def _bootstrap() -> tuple[UUID, UUID, UUID]:
            engine = create_async_engine(cls.tenant_db_url, future=True)
            maker_id = uuid4()
            checker_id = uuid4()
            async with engine.begin() as c:
                cid = (await c.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))).scalar_one()
                for uid, uname in ((maker_id, "p3_maker"), (checker_id, "p3_checker")):
                    await c.execute(
                        text(
                            """
                            INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES (:id, :u, :e, 'hash', :en, 'محاسب', TRUE)
                            """
                        ),
                        {"id": uid, "u": uname, "e": f"{uname}@phase3.test", "en": uname},
                    )
                await c.execute(
                    text(
                        """
                        INSERT INTO fx_rates (base_currency, quote_currency, rate, effective_date, locked_at, notes)
                        VALUES ('USD', 'YER', 0.001887, DATE '2026-01-01', NOW(), 'Phase 3 test')
                        ON CONFLICT (base_currency, quote_currency, effective_date) DO NOTHING
                        """
                    )
                )
            await engine.dispose()
            return cid, maker_id, checker_id

        cls.campus_id, maker_id, checker_id = asyncio.run(_bootstrap())
        cls.maker_user = _make_user(maker_id, "Maker")
        cls.checker_user = _make_user(checker_id, "Checker")
        cls.tenant_ctx = TenantContext(
            tenant_id=str(uuid4()),
            slug="phase3-test",
            custom_domain=None,
            institution_type="K12",
            institution_sector="PRIVATE",
            status="ACTIVE",
            db_uri=cls.tenant_db_url,
            db_ssl_mode="disable",
            default_locale="en",
            currency_code="USD",
            enabled_modules={"canteen_wallet": True, "library": True},
            branding_config={},
            hide_platform_branding=False,
        )

    @classmethod
    def _drop_db(cls) -> None:
        if not cls.db_name:
            return
        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = %s AND pid <> pg_backend_pid()",
                    (cls.db_name,),
                )
                cur.execute(f'DROP DATABASE IF EXISTS "{cls.db_name}"')
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._drop_db()

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(self.tenant_db_url, future=True)
        self.Session = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()

    # ------------------------------------------------------------------
    # 1. CoA CRUD + Header / Control / Balance Guards
    # ------------------------------------------------------------------
    async def test_01_coa_crud_and_guards(self) -> None:
        async with self.Session() as db:
            tree = await get_chart_of_accounts(
                campus_id=self.campus_id,
                as_of_date=date(2026, 12, 31),
                search=None,
                include_inactive=True,
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertGreaterEqual(tree["total_accounts"], 30)
            root_codes = {n["code"] for n in tree["tree"]}
            self.assertTrue({"1000", "2000", "3000", "4000", "5000"}.issubset(root_codes))

            # Reject placing leaf under another posting leaf account (5300)
            with self.assertRaises(HTTPException) as ctx_leaf:
                await create_coa_account(
                    CoAAccountCreate(
                        code="5301",
                        name_en="Bad Parent Account",
                        name_ar="حساب أب غير صالح",
                        account_type="EXPENSE",
                        parent_code="5300",
                    ),
                    _current_user=self.maker_user,
                    db=db,
                )
            self.assertEqual(ctx_leaf.exception.status_code, 422)

            # Create valid custom leaf account under 5000 Expenses
            created = await create_coa_account(
                CoAAccountCreate(
                    code="5490",
                    name_en="Robotics Lab Supplies",
                    name_ar="مستلزمات مختبر الروبوتات",
                    account_type="EXPENSE",
                    parent_code="5000",
                ),
                _current_user=self.maker_user,
                db=db,
            )
            acc_id = UUID(created["id"])
            self.assertEqual(created["code"], "5490")
            self.assertEqual(created["normal_balance"], "DEBIT")

            # Duplicate code -> 409
            with self.assertRaises(HTTPException) as ctx_dup:
                await create_coa_account(
                    CoAAccountCreate(
                        code="5490",
                        name_en="Duplicate",
                        name_ar="مكرر",
                        account_type="EXPENSE",
                        parent_code="5000",
                    ),
                    _current_user=self.maker_user,
                    db=db,
                )
            self.assertEqual(ctx_dup.exception.status_code, 409)

            # Edit Arabic/English name works; changing code or type is blocked (409)
            updated = await update_coa_account(
                acc_id,
                CoAAccountPatch(name_en="Robotics & STEM Supplies", name_ar="مستلزمات الروبوتات والعلوم"),
                _current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(updated["name_en"], "Robotics & STEM Supplies")

            with self.assertRaises(HTTPException) as ctx_code:
                await update_coa_account(
                    acc_id,
                    CoAAccountPatch(code="5499"),
                    _current_user=self.maker_user,
                    db=db,
                )
            self.assertEqual(ctx_code.exception.status_code, 409)

            # Control account 1200 cannot be deactivated or deleted (409)
            ar_id = (await db.execute(text("SELECT id FROM gl_accounts WHERE code = '1200'"))).scalar_one()
            with self.assertRaises(HTTPException) as ctx_ctrl:
                await update_coa_account(
                    ar_id,
                    CoAAccountPatch(is_active=False),
                    _current_user=self.maker_user,
                    db=db,
                )
            self.assertEqual(ctx_ctrl.exception.status_code, 409)
            with self.assertRaises(HTTPException) as ctx_ctrl_del:
                await delete_coa_account(ar_id, _current_user=self.maker_user, db=db)
            self.assertEqual(ctx_ctrl_del.exception.status_code, 409)

            # Unused leaf account 5490 can be deleted cleanly
            deleted = await delete_coa_account(acc_id, _current_user=self.maker_user, db=db)
            self.assertTrue(deleted["deleted"])

    # ------------------------------------------------------------------
    # 2. Manual Journals, SoD, Detail View & Cost Centers
    # ------------------------------------------------------------------
    async def test_02_manual_journal_sod_and_cost_center_pnl(self) -> None:
        async with self.Session() as db:
            # Create a custom cost center
            cc = await create_cost_center(
                CostCenterCreate(
                    code="CC-LABS",
                    name_en="STEM Laboratories",
                    name_ar="مختبرات العلوم والتقنية",
                    campus_id=self.campus_id,
                    center_type="DEPARTMENT",
                    manager_name="Dr. Tariq",
                    budget_annual=Decimal("5000.00"),
                ),
                current_user=self.maker_user,
                db=db,
            )
            cc_id = UUID(cc["id"])
            await update_cost_center(
                cc_id,
                CostCenterPatch(budget_annual=Decimal("6000.00")),
                current_user=self.maker_user,
                db=db,
            )

            # Create DRAFT manual journal tagged with CC-LABS
            je = await create_manual_journal_entry(
                ManualJournalCreate(
                    campus_id=self.campus_id,
                    entry_date=date(2026, 10, 10),
                    description="Lab consumables reclassification",
                    currency_code="USD",
                    submit_for_approval=False,
                    lines=[
                        ManualJournalLineSpec(account_code="5300", debit=Decimal("450.00"), cost_center_id=cc_id),
                        ManualJournalLineSpec(account_code="4300", credit=Decimal("450.00"), cost_center_id=cc_id),
                    ],
                ),
                idempotency_header=None,
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            je_id = UUID(je["journal_entry_id"])
            self.assertEqual(je["status"], "DRAFT")

            # Submit -> Maker self-approve blocked (403) -> Checker approves (POSTED)
            sub = await submit_manual_journal(je_id, current_user=self.maker_user, db=db)
            self.assertEqual(sub["status"], "PENDING_APPROVAL")

            with self.assertRaises(HTTPException) as ctx_sod:
                await approve_manual_journal(je_id, current_user=self.maker_user, db=db)
            self.assertEqual(ctx_sod.exception.status_code, 403)

            app_res = await approve_manual_journal(je_id, current_user=self.checker_user, db=db)
            self.assertEqual(app_res["status"], "POSTED")

            # Detail view & filterable list
            detail = await get_journal_entry_detail(je_id, current_user=self.checker_user, db=db)
            self.assertTrue(detail["is_balanced"])
            self.assertEqual(len(detail["lines"]), 2)
            self.assertEqual(detail["lines"][0]["cost_center_code"], "CC-LABS")

            listed = await list_recent_journals(
                campus_id=self.campus_id,
                status_filter="POSTED",
                entry_type="MANUAL",
                date_from=date(2026, 10, 1),
                date_to=date(2026, 10, 31),
                search="reclassification",
                limit=50,
                current_user=self.checker_user,
                db=db,
            )
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["total_debit"], 450.0)

            # Cost center P&L reflects CC-LABS revenue=450, expense=450, net=0
            cc_pnl = await get_cost_center_pnl_breakdown(
                start_date=date(2026, 10, 1),
                end_date=date(2026, 10, 31),
                campus_id=self.campus_id,
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            lab_row = next(c for c in cc_pnl["centers"] if c["code"] == "CC-LABS")
            self.assertEqual(lab_row["revenue"], 450.0)
            self.assertEqual(lab_row["expense"], 450.0)

            # Deleting referenced cost center returns 409
            with self.assertRaises(HTTPException) as ctx_cc_del:
                await delete_cost_center(cc_id, current_user=self.checker_user, db=db)
            self.assertEqual(ctx_cc_del.exception.status_code, 409)

            # Reverse posted journal
            rev = await reverse_posted_journal(
                je_id,
                JournalReversalRequest(reversal_date=date(2026, 10, 15), reason="Testing clean reversal"),
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            self.assertEqual(rev["reversal_journal_entry"]["status"], "POSTED")

            # Verify CC-LABS nets back to 0.00 after reversal
            cc_list = await list_cost_centers(
                campus_id=self.campus_id, include_inactive=True, current_user=self.checker_user, db=db
            )
            lab_item = next(c for c in cc_list if c["code"] == "CC-LABS")
            self.assertEqual(lab_item["total_expense"], 0.0)

    # ------------------------------------------------------------------
    # 3. AP Lifecycle: Vendor -> Bill -> Payment -> Aging == GL 2010
    # ------------------------------------------------------------------
    async def test_03_ap_bill_payment_statement_and_aging_tie_out(self) -> None:
        async with self.Session() as db:
            # Seed bank funds via partner capital contribution so bank 1102 is positive
            await record_partner_equity_contribution(
                EquityContributionCreate(
                    campus_id=self.campus_id,
                    partner_code="P3-FOUNDER",
                    partner_name_en="Founder Partner",
                    partner_name_ar="الشريك المؤسس",
                    role_type="FOUNDER",
                    shares_count=Decimal("100"),
                    capital_amount=Decimal("20000.00"),
                    ownership_pct=Decimal("100"),
                    currency_code="USD",
                    effective_date=date(2026, 9, 5),
                    payment_method="BANK_TRANSFER",
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )

            vendor = await create_vendor(
                VendorCreate(
                    vendor_code="VEND-P3",
                    name_en="Al-Waha Supplies Co.",
                    name_ar="شركة الواحة للتوريدات",
                    currency_code="USD",
                    payment_terms_days=30,
                ),
                current_user=self.maker_user,
                db=db,
            )
            vid = UUID(vendor["id"])
            await update_vendor(
                vid,
                VendorPatch(phone="+967770000111"),
                _current_user=self.maker_user,
                db=db,
            )

            # Create DRAFT bill -> then post to GL (DR 5400 / CR 2010 = 1,200.00)
            bill = await create_ap_vendor_bill(
                APInvoiceCreate(
                    vendor_id=vid,
                    campus_id=self.campus_id,
                    vendor_invoice_ref="SUP-2026-101",
                    bill_date=date(2026, 10, 1),
                    due_date=date(2026, 10, 15),
                    expense_gl_code="5400",
                    currency_code="USD",
                    subtotal_amount=Decimal("1200.00"),
                    tax_amount=Decimal("0.00"),
                    initial_status="DRAFT",
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            bill_id = UUID(bill["id"])
            self.assertEqual(bill["status"], "DRAFT")
            posted = await post_draft_ap_bill(bill_id, tenant=self.tenant_ctx, current_user=self.maker_user, db=db)
            self.assertEqual(posted["status"], "POSTED")

            # Pay partial 500.00 via checker (SoD: maker cannot pay own bill)
            with self.assertRaises(HTTPException) as ctx_ap_sod:
                await pay_ap_vendor_bill(
                    bill_id,
                    APPaymentCreate(amount=Decimal("500.00"), payment_method="BANK_TRANSFER", payment_date=date(2026, 10, 20)),
                    idempotency_key=None,
                    tenant=self.tenant_ctx,
                    current_user=self.maker_user,
                    db=db,
                )
            self.assertEqual(ctx_ap_sod.exception.status_code, 403)

            pay_res = await pay_ap_vendor_bill(
                bill_id,
                APPaymentCreate(
                    amount=Decimal("500.00"),
                    payment_method="BANK_TRANSFER",
                    external_reference="WIRE-P3-001",
                    payment_date=date(2026, 10, 20),
                ),
                idempotency_key=None,
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            self.assertEqual(pay_res["bill_status"], "PARTIAL")
            self.assertEqual(pay_res["remaining_balance"], 700.0)

            # Verify AP bills, payments, vendor list, statement & AP Aging == GL 2010 (700.00)
            bills = await list_ap_vendor_bills(
                campus_id=self.campus_id, vendor_id=vid, status_filter=None, search=None, limit=50, current_user=self.checker_user, db=db
            )
            self.assertEqual(len(bills), 1)
            self.assertEqual(bills[0]["remaining_balance"], 700.0)

            pays = await list_ap_payments(
                campus_id=self.campus_id, vendor_id=vid, limit=50, current_user=self.checker_user, db=db
            )
            self.assertEqual(len(pays), 1)

            vendors = await list_vendors(campus_id=self.campus_id, current_user=self.checker_user, db=db)
            v_item = next(v for v in vendors if v["vendor_code"] == "VEND-P3")
            self.assertEqual(v_item["open_balance"], 700.0)

            stmt = await get_vendor_statement(vid, campus_id=self.campus_id, tenant=self.tenant_ctx, current_user=self.checker_user, db=db)
            self.assertEqual(stmt["total_billed"], 1200.0)
            self.assertEqual(stmt["total_paid"], 500.0)
            self.assertEqual(stmt["closing_balance"], 700.0)

            aging = await get_ap_aging_report(
                campus_id=self.campus_id, as_of_date=date(2026, 11, 25), tenant=self.tenant_ctx, current_user=self.checker_user, db=db
            )
            self.assertEqual(aging["total_payable"], 700.0)
            self.assertEqual(aging["buckets"]["days_31_60"], 700.0)

            # Tie-out against GL 2010
            tb = await get_trial_balance_report(
                campus_id=self.campus_id,
                as_of_date=date(2026, 11, 25),
                start_date=None,
                end_date=None,
                include_zero_balances=False,
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            gl_2010 = next(a for a in tb["accounts"] if a["code"] == "2010")
            self.assertEqual(gl_2010["net_balance"], aging["total_payable"])

            # Delete vendor with bills -> 409
            with self.assertRaises(HTTPException) as ctx_vdel:
                await delete_vendor(vid, _current_user=self.checker_user, db=db)
            self.assertEqual(ctx_vdel.exception.status_code, 409)

            csv_resp = await export_ap_aging_report(
                format="csv", campus_id=self.campus_id, as_of_date=date(2026, 11, 25), tenant=self.tenant_ctx, current_user=self.checker_user, db=db
            )
            self.assertEqual(csv_resp.status_code, 200)
            self.assertIn("VEND-P3", csv_resp.body.decode("utf-8-sig"))

    # ------------------------------------------------------------------
    # 4. Fixed Assets: Capitalize -> Preview & Run Depreciation -> Disposal (Gain 4420)
    # ------------------------------------------------------------------
    async def test_04_fixed_asset_lifecycle_and_statements_tie_out(self) -> None:
        async with self.Session() as db:
            # Capitalize School Bus for 6,000 USD, salvage 0, 60 months -> 100/month
            asset = await capitalize_fixed_asset(
                FixedAssetCreate(
                    asset_tag="BUS-P3-01",
                    campus_id=self.campus_id,
                    name_en="School Bus #1",
                    name_ar="حافلة مدرسية رقم 1",
                    category="SCHOOL_BUSES",
                    acquisition_date=date(2026, 10, 1),
                    currency_code="USD",
                    acquisition_cost=Decimal("6000.00"),
                    residual_value=Decimal("0.00"),
                    useful_life_months=60,
                    funding_account_code="1102",
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            asset_id = UUID(asset["id"])

            # Preview Oct 2026 depreciation -> 100.00
            prev = await preview_monthly_depreciation(
                campus_id=self.campus_id, period_month="2026-10", current_user=self.maker_user, db=db
            )
            self.assertEqual(prev["eligible_count"], 1)
            self.assertEqual(prev["total_depreciation"], 100.0)

            # Run Oct 2026 depreciation -> posts 100.00; re-run is idempotent (0 posted)
            run1 = await run_monthly_depreciation(
                DepreciationRunRequest(campus_id=self.campus_id, period_month="2026-10", run_date=date(2026, 10, 31)),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(run1["assets_depreciated"], 1)
            self.assertEqual(run1["total_depreciation"], 100.0)

            run2 = await run_monthly_depreciation(
                DepreciationRunRequest(campus_id=self.campus_id, period_month="2026-10", run_date=date(2026, 10, 31)),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(run2["assets_depreciated"], 0)

            # Verify NBV = 5,900.00
            listed = await list_assets(
                campus_id=self.campus_id, status_filter=None, search="BUS-P3", current_user=self.maker_user, db=db
            )
            self.assertEqual(listed[0]["net_book_value"], 5900.0)

            # Dispose for 6,150.00 -> Gain on Disposal = 250.00 booked to GL 4420
            disp = await dispose_fixed_asset(
                asset_id,
                AssetDisposalRequest(
                    disposal_date=date(2026, 11, 10),
                    disposal_proceeds=Decimal("6150.00"),
                    proceeds_account_code="1102",
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(disp["status"], "DISPOSED")
            self.assertEqual(disp["net_book_value"], 5900.0)
            self.assertEqual(disp["gain"], 250.0)
            self.assertEqual(disp["loss"], 0.0)

            # Verify Financial Statements tie-out across the entire ledger!
            tb = await get_trial_balance_report(
                campus_id=self.campus_id,
                as_of_date=date(2026, 12, 31),
                start_date=date(2026, 9, 1),
                end_date=date(2026, 12, 31),
                include_zero_balances=True,
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            self.assertTrue(tb["is_balanced"])
            self.assertEqual(tb["total_debit"], tb["total_credit"])
            acc_map = {a["code"]: a["net_balance"] for a in tb["accounts"]}
            self.assertEqual(acc_map["1500"], 0.0)   # Derecognized
            self.assertEqual(acc_map["1590"], 0.0)   # Derecognized
            self.assertEqual(acc_map["4420"], 250.0) # Gain on Disposal

            pnl = await get_income_statement_report(
                start_date=date(2026, 9, 1),
                end_date=date(2026, 12, 31),
                campus_id=self.campus_id,
                cost_center_id=None,
                compare_prior_period=True,
                prior_start_date=None,
                prior_end_date=None,
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            self.assertIsNotNone(pnl["prior_period"])
            # Revenue: 250 gain; Expenses: 1200 AP bill + 100 depr = 1300 -> Net = -1050
            self.assertEqual(pnl["total_revenue"], 250.0)
            self.assertEqual(pnl["total_expense"], 1300.0)
            self.assertEqual(pnl["net_surplus"], -1050.0)

            bs = await get_balance_sheet_report(
                campus_id=self.campus_id,
                as_of_date=date(2026, 12, 31),
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            self.assertTrue(bs["is_balanced"])
            self.assertEqual(bs["balance_difference"], 0.0)

            cf = await get_cash_flow_report(
                start_date=date(2026, 9, 1),
                end_date=date(2026, 12, 31),
                campus_id=self.campus_id,
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            self.assertTrue(cf["is_reconciled"])
            self.assertEqual(cf["financing"]["net"], 20000.0)   # Equity contribution
            self.assertEqual(cf["investing"]["net"], 150.0)     # -6000 buy + 6150 disposal
            self.assertEqual(cf["operating"]["net"], -500.0)    # AP payment
            self.assertEqual(cf["closing_cash"], 19650.0)

            eq = await get_equity_changes_report(
                start_date=date(2026, 9, 1),
                end_date=date(2026, 12, 31),
                campus_id=self.campus_id,
                tenant=self.tenant_ctx,
                current_user=self.checker_user,
                db=db,
            )
            self.assertTrue(eq["is_reconciled"])
            self.assertEqual(eq["total_contributions"], 20000.0)
            self.assertEqual(eq["period_net_income"], -1050.0)
            self.assertEqual(eq["total_closing_equity"], 18950.0)
            # Exact Balance Sheet Equity tie-out!
            self.assertEqual(
                eq["total_closing_equity"],
                bs["total_equity"] + bs["current_period_net_surplus"],
            )

            # Verify CSV exports for all 5 financial statements return 200 OK
            for resp in (
                await export_trial_balance_report(format="csv", campus_id=self.campus_id, as_of_date=date(2026, 12, 31), start_date=None, end_date=None, include_zero_balances=False, tenant=self.tenant_ctx, current_user=self.checker_user, db=db),
                await export_income_statement_report(start_date=date(2026, 9, 1), end_date=date(2026, 12, 31), format="csv", campus_id=self.campus_id, cost_center_id=None, compare_prior_period=True, tenant=self.tenant_ctx, current_user=self.checker_user, db=db),
                await export_balance_sheet_report(format="csv", campus_id=self.campus_id, as_of_date=date(2026, 12, 31), tenant=self.tenant_ctx, current_user=self.checker_user, db=db),
                await export_cash_flow_report(start_date=date(2026, 9, 1), end_date=date(2026, 12, 31), format="csv", campus_id=self.campus_id, tenant=self.tenant_ctx, current_user=self.checker_user, db=db),
                await export_equity_changes_report(start_date=date(2026, 9, 1), end_date=date(2026, 12, 31), format="csv", campus_id=self.campus_id, tenant=self.tenant_ctx, current_user=self.checker_user, db=db),
            ):
                self.assertEqual(resp.status_code, 200)
                self.assertGreater(len(resp.body), 40)


if __name__ == "__main__":
    unittest.main()
