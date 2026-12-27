"""Real PostgreSQL Integration Tests for Accounting Phase 2 (ZERO Mocks).

Spins up an isolated temporary PostgreSQL 16 database via ``POSTGRES_ADMIN_URL``, runs the full
``alembic_tenant`` chain through ``0019_phase2_cash_bank_closing_reconciliation``, executes
``seed_tenant_database(...)``, and verifies end-to-end:

  1. Cash & Bank Control (ACC-C07): 1-to-1 GL Bank Accounts, Inter-Bank Transfer, Cheques/PDC
     (DEPOSIT / CLEAR / BOUNCE), Petty Cash Fund + Expense & Replenishment Vouchers, CSV Bank
     Statement Import + Auto-Matching + Reconciliation Sign-Off (difference == 0.00).
  2. Subledger-to-GL Reconciliation: AR (1200), AP (2010), and Unearned Tuition (2100) all
     reconcile with variance == 0.00 + CSV export.
  3. Per-Campus Fiscal Period Isolation & Year-End Closing: Locking Campus 1 leaves Campus 2
     OPEN & postable; Year-End Close transfers P&L to GL 3200 Retained Earnings while preserving
     closed-year Income Statement and producing a balanced Post-Closing Trial Balance (4xxx/5xxx == 0).
  4. Module GL Integrations: Canteen Wallet Top-Up + POS Purchase (1101 -> 2310 -> 4160),
     Library Fine Assessment + Collection (1200 -> 4150, 1101 -> 1200), and Partner Equity
     Creation (1102 -> 3100) all post real balanced GL entries.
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
from app.modules.campus_life.router import (
    CanteenPosCheckoutPayload,
    WalletUpsertPayload,
    canteen_pos_wallet_checkout,
    upsert_student_wallet,
)
from app.modules.finance import gl_service as gl
from app.modules.finance.cash_bank_router import (
    BankAccountCreate,
    BankReconciliationSignOffRequest,
    BankStatementCsvImportRequest,
    BankTransferCreate,
    ChequeActionRequest,
    ChequeCreate,
    PettyCashFundCreate,
    PettyCashVoucherCreate,
    bounce_cheque,
    clear_cheque,
    create_bank_account,
    create_bank_transfer,
    create_cheque,
    create_petty_cash_fund,
    create_petty_cash_voucher,
    deposit_received_cheque,
    import_bank_statement_csv,
    sign_off_bank_reconciliation,
)
from app.modules.finance.router import ShareholderUpsertPayload, create_shareholder
from app.modules.finance.subledgers_router import (
    APInvoiceCreate,
    FiscalPeriodCloseRequest,
    VendorCreate,
    YearEndCloseRequest,
    close_fiscal_period,
    create_ap_vendor_bill,
    create_vendor,
    execute_year_end_closing,
    export_subledger_reconciliation_report,
    get_post_closing_trial_balance_report,
    get_subledger_reconciliation_report,
)
from app.modules.finance.tuition_router import (
    GradeFeeStructureCreate,
    StudentTuitionAssignRequest,
    assign_tuition_to_student,
    create_grade_fee_structure,
)
from app.modules.library.router import (
    LibraryFinePostPayload,
    collect_library_fine,
    post_overdue_fine_to_ar_and_gl,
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


def _make_user(user_id: UUID) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=str(user_id),
        tenant_id=str(uuid4()),
        username=f"p2_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@phase2.test",
        phone=None,
        full_name_en="Phase 2 Controller",
        full_name_ar="مراقب مالي",
        preferred_locale="en",
        roles=["FINANCE_MANAGER"],
        campus_ids=[],
        has_all_campus_access=True,
        permissions=["finance.*", "campus_life.*", "operations.*"],
        token_jti=str(uuid4()),
    )


def _make_tenant(db_uri: str) -> TenantContext:
    return TenantContext(
        tenant_id=str(uuid4()),
        slug="phase2-acct-test",
        custom_domain=None,
        institution_type="K12",
        institution_sector="PRIVATE",
        status="ACTIVE",
        db_uri=db_uri,
        db_ssl_mode="disable",
        default_locale="en",
        currency_code="USD",
        enabled_modules={"canteen_wallet": True, "library": True},
        branding_config={},
        hide_platform_branding=False,
    )


@unittest.skipUnless(_admin_sync_url() is not None, "POSTGRES_ADMIN_URL not configured")
class TestAccountingPhase2PostgreSQLIntegration(unittest.IsolatedAsyncioTestCase):
    db_name: str = ""
    tenant_async_url: str = ""
    campus1_id: UUID
    campus2_id: UUID
    academic_year_id: UUID
    grade_id: UUID
    admin_user_id: UUID
    student_id: UUID
    loan_id: UUID

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"school_erp_phase2_test_{uuid4().hex[:10]}"
        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE "{cls.db_name}"')
        finally:
            conn.close()

        cls.tenant_async_url = _db_url_for(cls.db_name, "postgresql+asyncpg")
        sync_url = _db_url_for(cls.db_name, "postgresql+psycopg2")
        env = os.environ.copy()
        env["TENANT_DATABASE_URL"] = sync_url
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Alembic upgrade head failed:\n{proc.stdout}\n{proc.stderr}")

        asyncio.run(cls._seed_fixtures())

    @classmethod
    async def _seed_fixtures(cls) -> None:
        await seed_tenant_database(
            cls.tenant_async_url,
            institution_sector="PRIVATE",
            institution_type="K12",
            name_en="Phase 2 Audit School",
            name_ar="مدرسة اختبار المرحلة الثانية",
        )
        engine = create_async_engine(cls.tenant_async_url, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        try:
            async with factory() as db:
                cls.campus1_id = (
                    await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
                ).scalar_one()
                cls.campus2_id = (
                    await db.execute(
                        text(
                            "INSERT INTO campuses (code, name_en, name_ar) VALUES ('CAMPUS2', 'Campus 2', 'الفرع الثاني') RETURNING id"
                        )
                    )
                ).scalar_one()
                cls.academic_year_id = (
                    await db.execute(text("SELECT id FROM academic_years ORDER BY is_current DESC LIMIT 1"))
                ).scalar_one()
                cls.grade_id = (
                    await db.execute(text("SELECT id FROM programs_or_grades ORDER BY sequence_order ASC LIMIT 1"))
                ).scalar_one()
                cls.admin_user_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES ('admin_p2', 'admin_p2@phase2.test', 'x', 'Controller', 'مراقب', TRUE)
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                await db.execute(
                    text("SELECT gl_ensure_monthly_fiscal_periods(CAST(:ay AS uuid), DATE '2026-01-01', 24)"),
                    {"ay": str(cls.academic_year_id)},
                )
                cls.student_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO students (admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token)
                            VALUES ('P2-S01', 'Zaid Khalid', 'زيد خالد', '2014-04-04', 'MALE', :tok)
                            RETURNING id
                            """
                        ),
                        {"tok": f"qr-{uuid4().hex[:10]}"},
                    )
                ).scalar_one()
                cls.loan_id = uuid4()
                await db.commit()
        finally:
            await engine.dispose()

    @classmethod
    def tearDownClass(cls) -> None:
        if not cls.db_name:
            return
        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                    (cls.db_name,),
                )
                cur.execute(f'DROP DATABASE IF EXISTS "{cls.db_name}"')
        finally:
            conn.close()

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(self.tenant_async_url, pool_pre_ping=True)
        self.factory = async_sessionmaker(self.engine, expire_on_commit=False, class_=AsyncSession)
        self.tenant = _make_tenant(self.tenant_async_url)
        self.admin = _make_user(self.admin_user_id)

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()

    async def _gl_bal(self, db: AsyncSession, code: str, campus_id: UUID | None = None) -> tuple[Decimal, Decimal]:
        conds = ["ga.code = :c", "je.status IN ('POSTED', 'REVERSED')"]
        params: dict[str, object] = {"c": code}
        if campus_id is not None:
            conds.append("je.campus_id = :cid")
            params["cid"] = campus_id
        row = (
            await db.execute(
                text(
                    f"""
                    SELECT COALESCE(SUM(jl.debit), 0.00) AS dr, COALESCE(SUM(jl.credit), 0.00) AS cr
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    JOIN gl_accounts ga ON ga.id = jl.account_id
                    WHERE {' AND '.join(conds)}
                    """
                ),
                params,
            )
        ).mappings().one()
        return Decimal(str(row["dr"])), Decimal(str(row["cr"]))

    async def test_1_cash_bank_cheques_petty_cash_and_reconciliation(self) -> None:
        async with self.factory() as db:
            # 1. Create two dedicated 1-to-1 GL bank accounts
            bank_a = await create_bank_account(
                BankAccountCreate(
                    campus_id=self.campus1_id,
                    account_code="BNK-A",
                    name_en="Bank A Operating",
                    name_ar="بنك أ التشغيلي",
                    account_kind="BANK",
                    currency_code="USD",
                ),
                current_user=self.admin,
                db=db,
            )
            bank_b = await create_bank_account(
                BankAccountCreate(
                    campus_id=self.campus1_id,
                    account_code="BNK-B",
                    name_en="Bank B Reserve",
                    name_ar="بنك ب الاحتياطي",
                    account_kind="BANK",
                    currency_code="USD",
                ),
                current_user=self.admin,
                db=db,
            )
            self.assertNotEqual(bank_a["gl_account_code"], bank_b["gl_account_code"])

            # 2. Inter-bank transfer: 1000.00 from Bank A -> Bank B
            trf = await create_bank_transfer(
                BankTransferCreate(
                    campus_id=self.campus1_id,
                    from_bank_account_id=UUID(bank_a["id"]),
                    to_bank_account_id=UUID(bank_b["id"]),
                    transfer_date=date(2026, 10, 5),
                    amount=Decimal("1000.00"),
                    reference_no="WIRE-TRF-01",
                    idempotency_key="p2-trf-1",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(trf["amount"], 1000.0)
            dr_b, cr_b = await self._gl_bal(db, bank_b["gl_account_code"])
            self.assertEqual(dr_b - cr_b, Decimal("1000.00"))

            # 3. Cheques lifecycle: RECEIVED -> DEPOSITED -> CLEARED + BOUNCED
            chq1 = await create_cheque(
                ChequeCreate(
                    campus_id=self.campus1_id,
                    bank_account_id=UUID(bank_b["id"]),
                    cheque_no="CHQ-1001",
                    direction="RECEIVED",
                    counterparty_name="Parent A",
                    issue_date=date(2026, 10, 6),
                    maturity_date=date(2026, 10, 10),
                    amount=Decimal("300.00"),
                    currency_code="USD",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            await deposit_received_cheque(
                UUID(chq1["id"]),
                ChequeActionRequest(action_date=date(2026, 10, 8)),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            clr = await clear_cheque(
                UUID(chq1["id"]),
                ChequeActionRequest(action_date=date(2026, 10, 10)),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(clr["status"], "CLEARED")

            # Bounced cheque reverses 1105 back to 0
            chq2 = await create_cheque(
                ChequeCreate(
                    campus_id=self.campus1_id,
                    bank_account_id=UUID(bank_b["id"]),
                    cheque_no="CHQ-1002",
                    direction="RECEIVED",
                    counterparty_name="Parent B",
                    issue_date=date(2026, 10, 6),
                    maturity_date=date(2026, 10, 12),
                    amount=Decimal("250.00"),
                    currency_code="USD",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            await deposit_received_cheque(
                UUID(chq2["id"]),
                ChequeActionRequest(action_date=date(2026, 10, 9)),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            bnc = await bounce_cheque(
                UUID(chq2["id"]),
                ChequeActionRequest(action_date=date(2026, 10, 12)),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(bnc["status"], "BOUNCED")
            dr1105, cr1105 = await self._gl_bal(db, "1105")
            self.assertEqual(dr1105 - cr1105, Decimal("0.00"))

            # 4. Petty Cash Imprest Fund + Expense + Replenishment
            fund = await create_petty_cash_fund(
                PettyCashFundCreate(
                    campus_id=self.campus1_id,
                    code="PC-C1",
                    name_en="Main Office Petty Cash",
                    name_ar="صندوق النثرية الرئيسي",
                    custodian_name="Ahmed",
                    imprest_limit=Decimal("500.00"),
                    initial_amount=Decimal("400.00"),
                    initial_funding_bank_account_id=UUID(bank_b["id"]),
                    currency_code="USD",
                    entry_date=date(2026, 10, 11),
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            exp_v = await create_petty_cash_voucher(
                PettyCashVoucherCreate(
                    fund_id=UUID(fund["id"]),
                    voucher_type="EXPENSE",
                    voucher_date=date(2026, 10, 12),
                    amount=Decimal("120.00"),
                    expense_gl_code="5300",
                    description="Office stationery supplies",
                    idempotency_key="p2-pcv-exp-1",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(exp_v["new_fund_balance"], 280.0)
            rep_v = await create_petty_cash_voucher(
                PettyCashVoucherCreate(
                    fund_id=UUID(fund["id"]),
                    voucher_type="REPLENISHMENT",
                    voucher_date=date(2026, 10, 13),
                    amount=Decimal("120.00"),
                    source_bank_account_id=UUID(bank_b["id"]),
                    description="Replenish imprest box",
                    idempotency_key="p2-pcv-rep-1",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(rep_v["new_fund_balance"], 400.0)

            # 5. CSV Bank Statement Import for Bank B (book balance = +1000 +300 -400 -120 = 780.00)
            csv_data = (
                "date,description,reference,debit,credit,balance\n"
                "2026-10-05,Incoming transfer,WIRE-TRF-01,0,1000.00,1000.00\n"
                "2026-10-10,Cheque cleared,CHQ-1001,0,300.00,1300.00\n"
                "2026-10-11,Petty cash initial,PC-INIT,400.00,0,900.00\n"
                "2026-10-13,Petty cash replenish,PCV-REP,120.00,0,780.00\n"
            )
            stmt = await import_bank_statement_csv(
                BankStatementCsvImportRequest(
                    bank_account_id=UUID(bank_b["id"]),
                    statement_ref="STMT-2026-10",
                    period_start=date(2026, 10, 1),
                    period_end=date(2026, 10, 31),
                    opening_balance=Decimal("0.00"),
                    closing_balance=Decimal("780.00"),
                    csv_content=csv_data,
                ),
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(stmt["lines_imported"], 4)
            self.assertEqual(stmt["auto_matched"], 4)

            recon = await sign_off_bank_reconciliation(
                BankReconciliationSignOffRequest(
                    bank_account_id=UUID(bank_b["id"]),
                    statement_id=UUID(stmt["statement_id"]),
                    as_of_date=date(2026, 10, 31),
                ),
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(recon["book_balance"], 780.0)
            self.assertEqual(recon["difference"], 0.0)
            self.assertEqual(recon["status"], "RECONCILED")

    async def test_2_subledger_reconciliation_and_module_integrations(self) -> None:
        async with self.factory() as db:
            # 1. Create Deferred Tuition Fee + Assign to Student (DR 1200 / CR 2100 = 900.00)
            fee = await create_grade_fee_structure(
                GradeFeeStructureCreate(
                    campus_id=self.campus1_id,
                    academic_year_id=self.academic_year_id,
                    program_grade_id=self.grade_id,
                    fee_category="TUITION",
                    name_en="Phase 2 Tuition",
                    name_ar="رسوم المرحلة الثانية",
                    amount=Decimal("900.00"),
                    currency_code="USD",
                    revenue_account_code="4100",
                    is_deferred_revenue=True,
                    recognition_months=10,
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            await assign_tuition_to_student(
                StudentTuitionAssignRequest(
                    student_id=self.student_id,
                    campus_id=self.campus1_id,
                    academic_year_id=self.academic_year_id,
                    program_grade_id=self.grade_id,
                    fee_structure_ids=[UUID(fee["id"])],
                    auto_apply_sibling_discount=False,
                    first_due_date=date(2026, 10, 15),
                    entry_date=date(2026, 10, 15),
                    idempotency_key="p2-assign-s1",
                ),
                idempotency_header=None,
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )

            # 2. Create Vendor & AP Bill (DR 5300 / CR 2010 = 350.00)
            vendor = await create_vendor(
                VendorCreate(
                    vendor_code="VND-P2",
                    name_en="Stationery Co",
                    name_ar="شركة القرطاسية",
                    currency_code="USD",
                ),
                current_user=self.admin,
                db=db,
            )
            await create_ap_vendor_bill(
                APInvoiceCreate(
                    vendor_id=UUID(vendor["id"]),
                    campus_id=self.campus1_id,
                    vendor_invoice_ref="INV-VND-99",
                    bill_date=date(2026, 10, 15),
                    due_date=date(2026, 11, 15),
                    expense_gl_code="5300",
                    subtotal_amount=Decimal("350.00"),
                    tax_amount=Decimal("0.00"),
                    currency_code="USD",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )

            # 3. Canteen Wallet Top-Up (50.00 -> DR 1101 / CR 2310) + POS Purchase (18.50 -> DR 2310 / CR 4160)
            wlt = await upsert_student_wallet(
                WalletUpsertPayload(
                    student_id=self.student_id,
                    currency_code="USD",
                    balance_amount=50.0,
                    daily_spend_cap=25.0,
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertIsNotNone(wlt["journal_entry"])
            pos = await canteen_pos_wallet_checkout(
                CanteenPosCheckoutPayload(
                    student_id=self.student_id,
                    tx_type="PURCHASE",
                    amount=18.5,
                    items=[{"name": "Sandwich", "price": 18.5, "qty": 1, "allergens": []}],
                ),
                idempotency_key=str(uuid4()),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertIsNotNone(pos["journal_entry_id"])
            dr2310, cr2310 = await self._gl_bal(db, "2310")
            dr4160, cr4160 = await self._gl_bal(db, "4160")
            dr2150, cr2150 = await self._gl_bal(db, "2150")
            self.assertEqual(cr2310 - dr2310, Decimal("31.50"))
            self.assertEqual(cr4160 - dr4160, Decimal("18.50"))
            self.assertEqual(cr2150 - dr2150, Decimal("0.00"))  # NEVER 2150!

            # 4. Library Fine Assessment (DR 1200 / CR 4150 = 15.00) + Collection (DR 1101 / CR 1200 = 15.00)
            fine = await post_overdue_fine_to_ar_and_gl(
                LibraryFinePostPayload(
                    loan_id=self.loan_id,
                    student_id=self.student_id,
                    overdue_days=5,
                    daily_rate=3.0,
                    currency_code="USD",
                    credit_gl_code="4150",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertIsNotNone(fine["journal_entry_id"])

            # Verify Subledger-to-GL Reconciliation BEFORE fine collection (AR includes 900 tuition + 15 fine = 915)
            recon_pre = await get_subledger_reconciliation_report(
                campus_id=self.campus1_id, tenant=self.tenant, current_user=self.admin, db=db
            )
            self.assertTrue(recon_pre["all_reconciled"], f"Subledger variance found: {recon_pre}")
            by_gl = {s["control_account"]: s for s in recon_pre["sections"]}
            self.assertEqual(by_gl["1200"]["subledger_total"], 915.0)
            self.assertEqual(by_gl["1200"]["variance"], 0.0)
            self.assertEqual(by_gl["2010"]["subledger_total"], 350.0)
            self.assertEqual(by_gl["2010"]["variance"], 0.0)
            self.assertEqual(by_gl["2100"]["subledger_total"], 900.0)
            self.assertEqual(by_gl["2100"]["variance"], 0.0)

            col = await collect_library_fine(
                UUID(fine["id"]), tenant=self.tenant, current_user=self.admin, db=db
            )
            self.assertEqual(col["status"], "PAID")
            dr4150, cr4150 = await self._gl_bal(db, "4150")
            self.assertEqual(cr4150 - dr4150, Decimal("15.00"))

            # Verify Subledger-to-GL Reconciliation AFTER fine collection (AR = 900, variance = 0.00)
            recon_post = await get_subledger_reconciliation_report(
                campus_id=self.campus1_id, tenant=self.tenant, current_user=self.admin, db=db
            )
            self.assertTrue(recon_post["all_reconciled"])
            csv_exp = await export_subledger_reconciliation_report(
                format="csv", campus_id=self.campus1_id, tenant=self.tenant, current_user=self.admin, db=db
            )
            self.assertIn("1200", csv_exp.body.decode("utf-8-sig"))

            # 5. Partner Equity creation posts DR 1102 / CR 3100
            sh = await create_shareholder(
                ShareholderUpsertPayload(
                    partner_code="SH-P2",
                    partner_name_en="Founder One",
                    partner_name_ar="المؤسس الأول",
                    ownership_pct=50.0,
                    capital_amount=25000.0,
                    currency_code="USD",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertIsNotNone(sh["journal_entry"])
            dr3100, cr3100 = await self._gl_bal(db, "3100")
            self.assertEqual(cr3100 - dr3100, Decimal("25000.00"))

    async def test_3_per_campus_period_isolation_and_year_end_closing(self) -> None:
        async with self.factory() as db:
            # Post revenue on Campus 1 (2026-11-10) so Campus 1 has non-zero P&L
            await gl.post_journal_entry(
                db,
                campus_id=self.campus1_id,
                entry_date=date(2026, 11, 10),
                reference_type="MANUAL",
                reference_id=None,
                description="Campus 1 Tuition Revenue",
                lines=[
                    gl.JournalLineInput(account_code="1102", debit=Decimal("2000.00")),
                    gl.JournalLineInput(account_code="4100", credit=Decimal("2000.00")),
                ],
                created_by=self.admin_user_id,
                currency_code="USD",
                base_currency="USD",
                block_control_accounts=False,
            )
            await db.commit()

            # Lock November 2026 strictly for Campus 1
            nov_period_id = (
                await db.execute(
                    text("SELECT id FROM fiscal_periods WHERE DATE '2026-11-10' BETWEEN start_date AND end_date AND campus_id IS NULL LIMIT 1")
                )
            ).scalar_one()
            await close_fiscal_period(
                nov_period_id,
                FiscalPeriodCloseRequest(campus_id=self.campus1_id, target_status="LOCKED"),
                current_user=self.admin,
                db=db,
            )

            # Campus 1 must now reject postings in Nov 2026
            with self.assertRaises(HTTPException) as c1_err:
                await gl.post_journal_entry(
                    db,
                    campus_id=self.campus1_id,
                    entry_date=date(2026, 11, 15),
                    reference_type="MANUAL",
                    reference_id=None,
                    description="Blocked Campus 1 posting",
                    lines=[
                        gl.JournalLineInput(account_code="5300", debit=Decimal("50.00")),
                        gl.JournalLineInput(account_code="1102", credit=Decimal("50.00")),
                    ],
                    created_by=self.admin_user_id,
                    currency_code="USD",
                    base_currency="USD",
                    block_control_accounts=False,
                )
            self.assertEqual(c1_err.exception.status_code, 409)
            self.assertIn("FISCAL_PERIOD_CLOSED", str(c1_err.exception.detail))

            # Campus 2 MUST STILL BE OPEN in Nov 2026!
            c2_je = await gl.post_journal_entry(
                db,
                campus_id=self.campus2_id,
                entry_date=date(2026, 11, 15),
                reference_type="MANUAL",
                reference_id=None,
                description="Allowed Campus 2 posting",
                lines=[
                    gl.JournalLineInput(account_code="5300", debit=Decimal("75.00")),
                    gl.JournalLineInput(account_code="1102", credit=Decimal("75.00")),
                ],
                created_by=self.admin_user_id,
                currency_code="USD",
                base_currency="USD",
                block_control_accounts=False,
            )
            self.assertEqual(c2_je["status"], "POSTED")
            await db.commit()

            # Execute Year-End Close on Campus 1 for 2026
            pnl_before = await gl.compute_income_statement(
                db, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), campus_id=self.campus1_id, base_currency="USD"
            )
            ye = await execute_year_end_closing(
                YearEndCloseRequest(
                    campus_id=self.campus1_id,
                    academic_year_id=self.academic_year_id,
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 12, 31),
                    closing_date=date(2026, 12, 31),
                    lock_all_campuses=False,
                    carry_forward_opening=True,
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(ye["retained_earnings_account"], "3200")
            self.assertEqual(ye["net_surplus_transferred"], pnl_before["net_surplus"])

            # Closed-year Income Statement MUST remain identical (never 0.00!)
            pnl_after = await gl.compute_income_statement(
                db, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), campus_id=self.campus1_id, base_currency="USD"
            )
            self.assertEqual(pnl_after["net_surplus"], pnl_before["net_surplus"])
            self.assertNotEqual(pnl_after["net_surplus"], 0.0)

            # GL 3200 Retained Earnings updated + Post-Closing TB balanced & all 4xxx/5xxx == 0
            dr3200, cr3200 = await self._gl_bal(db, "3200", campus_id=self.campus1_id)
            self.assertEqual(cr3200 - dr3200, Decimal(str(pnl_before["net_surplus"])).quantize(Decimal("0.01")))

            pctb = await get_post_closing_trial_balance_report(
                as_of_date=date(2026, 12, 31),
                campus_id=self.campus1_id,
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertTrue(pctb["is_balanced"])
            self.assertTrue(pctb["all_temporary_accounts_closed"])


if __name__ == "__main__":
    unittest.main()
