"""Real PostgreSQL Integration Tests for Accounting Phase 0 Remediation (ZERO Mocks).

Spins up an isolated temporary PostgreSQL database via ``POSTGRES_ADMIN_URL``, runs the full
``alembic_tenant`` migration chain through ``0017_accounting_phase0_controls``, executes
``seed_tenant_database(...)``, and verifies every Critical & Go-Live Blocking Phase 0 fix
directly against PostgreSQL 16 (triggers, CHECK constraints, SQL queries, and services):

  1. Same-period & cross-period reversals net to 0.00 and NEVER alter locked-period TB/P&L/BS.
  2. Payroll payout disbursement debits 2150 Salaries Payable (NEVER 2100 Unearned Tuition).
  3. Approval engine ``execute_approved_entity_db`` posts real balanced GL entries idempotently.
  4. Manual journals start in DRAFT/PENDING_APPROVAL, enforce creator != approver SoD,
     block direct postings to Control Accounts (unless authorized adjustment), and block headers.
  5. Webhooks route VOIDED/DRAFT/overpaid invoices to unallocated suspense (2320) instead of AR,
     reject missing FX rates (no silent 530 or 1.0), and book Realized FX Gain/Loss (4410/5450).
  6. GL posting fails with 409 when no OPEN fiscal period covers the entry date.
  7. Campus-restricted users calling reports with ``campus_id=None`` NEVER see other campuses.
  8. Partner Capital (``record_partner_equity_contribution``) persists cleanly and posts DR 1102 / CR 3100.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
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

# Load backend/.env when not already populated in the environment
_ENV_FILE = BACKEND_ROOT / ".env"
if _ENV_FILE.exists():
    for _raw in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        _line = _raw.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _v = _line.split("=", 1)
        _k = _k.strip()
        _v = _v.strip().strip('"').strip("'")
        os.environ.setdefault(_k, _v)

from fastapi import HTTPException

from app.core.security import AuthenticatedUser
from app.core.tenancy import TenantContext
from app.modules.approvals.wiring import execute_approved_entity_db
from app.modules.finance import gl_service as gl
from app.modules.finance.router import (
    get_income_statement_report,
    get_trial_balance_report,
)
from app.modules.finance.subledgers_router import (
    EquityContributionCreate,
    FxRateUpsertRequest,
    ManualJournalCreate,
    ManualJournalLineSpec,
    approve_manual_journal,
    create_manual_journal_entry,
    get_account_ledger_report,
    get_balance_sheet_report,
    record_partner_equity_contribution,
    upsert_fx_rate,
)
from app.modules.payments.service import (
    disburse_payroll_run_with_payouts,
    encrypt_vault_payload,
    process_tenant_payment_webhook,
)
from seed_tenant import seed_tenant_database


def _admin_sync_url() -> str | None:
    raw = os.getenv("POSTGRES_ADMIN_URL")
    if not raw:
        return None
    u = make_url(raw)
    return u.set(drivername="postgresql+psycopg2").render_as_string(hide_password=False)


def _db_url_for(db_name: str, driver: str = "postgresql+asyncpg") -> str:
    raw = os.environ["POSTGRES_ADMIN_URL"]
    u = make_url(raw)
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


def _make_user(
    user_id: UUID,
    *,
    campus_ids: list[str] | None = None,
    has_all_campus_access: bool = False,
    permissions: list[str] | None = None,
    roles: list[str] | None = None,
) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=str(user_id),
        tenant_id=str(uuid4()),
        username=f"u_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@test.local",
        phone=None,
        full_name_en="Test User",
        full_name_ar="مستخدم اختبار",
        preferred_locale="en",
        roles=roles or ["ACCOUNTANT"],
        campus_ids=campus_ids or [],
        has_all_campus_access=has_all_campus_access,
        permissions=permissions or ["finance.*"],
        token_jti=str(uuid4()),
    )


def _make_tenant(db_uri: str, currency_code: str = "USD") -> TenantContext:
    return TenantContext(
        tenant_id=str(uuid4()),
        slug="phase0-test",
        custom_domain=None,
        institution_type="K12",
        institution_sector="PRIVATE",
        status="ACTIVE",
        db_uri=db_uri,
        db_ssl_mode="disable",
        default_locale="en",
        currency_code=currency_code,
        enabled_modules={},
        branding_config={},
        hide_platform_branding=False,
    )


@unittest.skipUnless(_admin_sync_url() is not None, "POSTGRES_ADMIN_URL not configured")
class TestAccountingPhase0PostgreSQLIntegration(unittest.IsolatedAsyncioTestCase):
    db_name: str = ""
    tenant_async_url: str = ""
    campus1_id: UUID
    campus2_id: UUID
    academic_year_id: UUID
    maker_user_id: UUID
    approver_user_id: UUID
    student_id: UUID
    staff_id: UUID

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"school_erp_phase0_test_{uuid4().hex[:10]}"
        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE "{cls.db_name}"')
        finally:
            conn.close()

        cls.tenant_async_url = _db_url_for(cls.db_name, "postgresql+asyncpg")

        # 1. Run full Alembic tenant migration chain through 0017_accounting_phase0_controls
        env = os.environ.copy()
        env["TENANT_DATABASE_URL"] = cls.tenant_async_url
        env["TENANT_DB_SSL_MODE"] = "disable"
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            cls._drop_test_db()
            raise RuntimeError(f"Alembic upgrade head failed:\n{proc.stdout}\n{proc.stderr}")

        # 2. Seed tenant DB & create fixture users/campuses/student/staff
        try:
            asyncio.run(cls._seed_fixtures())
        except Exception:
            cls._drop_test_db()
            raise

    @classmethod
    def _drop_test_db(cls) -> None:
        if not cls.db_name:
            return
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
                    (cls.db_name,),
                )
                cur.execute(f'DROP DATABASE IF EXISTS "{cls.db_name}"')
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._drop_test_db()

    @classmethod
    async def _seed_fixtures(cls) -> None:
        await seed_tenant_database(
            cls.tenant_async_url,
            institution_sector="PRIVATE",
            institution_type="K12",
            name_en="Phase 0 Audit School",
            name_ar="مدرسة تدقيق المرحلة صفر",
        )
        engine = create_async_engine(cls.tenant_async_url, future=True)
        try:
            async with engine.begin() as conn:
                cls.campus1_id = (
                    await conn.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
                ).scalar_one()
                cls.campus2_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO campuses (code, name_en, name_ar)
                            VALUES ('BRANCH2', 'Branch Campus 2', 'الفرع الثاني')
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                cls.academic_year_id = (
                    await conn.execute(text("SELECT id FROM academic_years WHERE is_current = TRUE LIMIT 1"))
                ).scalar_one()

                # Ensure today's month is also an OPEN fiscal period (for webhook/approval tests using date.today())
                today_start = date.today().replace(day=1)
                await conn.execute(
                    text("SELECT gl_ensure_monthly_fiscal_periods(:ay, :dt, 2)"),
                    {"ay": cls.academic_year_id, "dt": today_start},
                )

                cls.maker_user_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar)
                            VALUES ('maker_acc', 'maker@test.local', 'x', 'Maker Accountant', 'محاسب معد')
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                cls.approver_user_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar)
                            VALUES ('approver_fm', 'approver@test.local', 'x', 'Approver Manager', 'مدير مالي معتمد')
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()

                cls.student_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO students (
                                admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token
                            )
                            VALUES (
                                'ADM-P0-001', 'Tariq Student', 'طارق الطالب', DATE '2014-05-01', 'MALE', 'qr-p0-001'
                            )
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()

                staff_user_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar)
                            VALUES ('teacher_p0', 'teacher@test.local', 'x', 'Teacher One', 'معلم أول')
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                cls.staff_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO staff_profiles (
                                user_id, campus_id, employee_code, designation_en, designation_ar,
                                contract_type, basic_salary, hire_date
                            )
                            VALUES (:uid, :cid, 'EMP-P0-1', 'Teacher', 'معلم', 'FULL_TIME', 1000.00, DATE '2026-09-01')
                            RETURNING id
                            """
                        ),
                        {"uid": staff_user_id, "cid": cls.campus1_id},
                    )
                ).scalar_one()
        finally:
            await engine.dispose()

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(self.tenant_async_url, future=True)
        self.session_factory = async_sessionmaker(self.engine, expire_on_commit=False, class_=AsyncSession)
        self.tenant = _make_tenant(self.tenant_async_url, currency_code="USD")

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()

    async def _clean_ledger(self) -> None:
        """Resets test ledger tables between independent test methods while keeping seeded CoA & periods."""
        async with self.engine.begin() as conn:
            # Temporarily disable immutability triggers ONLY inside the ephemeral test DB
            await conn.execute(text("ALTER TABLE journal_lines DISABLE TRIGGER trg_prevent_posted_jl_mutation"))
            await conn.execute(text("ALTER TABLE journal_entries DISABLE TRIGGER trg_prevent_posted_je_mutation"))
            await conn.execute(text("ALTER TABLE journal_lines DISABLE TRIGGER trg_gl_entry_balanced"))
            await conn.execute(text("ALTER TABLE journal_entries DISABLE TRIGGER trg_gl_header_balanced"))
            try:
                await conn.execute(text("DELETE FROM unallocated_receipts"))
                await conn.execute(text("DELETE FROM tenant_payment_webhook_events"))
                await conn.execute(text("DELETE FROM tenant_payment_gateways"))
                await conn.execute(text("DELETE FROM payroll_disbursement_batches"))
                await conn.execute(text("DELETE FROM payroll_items"))
                await conn.execute(text("DELETE FROM payroll_runs"))
                await conn.execute(text("DELETE FROM payment_receipts"))
                await conn.execute(text("DELETE FROM student_invoices"))
                await conn.execute(text("DELETE FROM shareholders_equity"))
                await conn.execute(text("DELETE FROM journal_lines"))
                await conn.execute(text("DELETE FROM journal_entries"))
                await conn.execute(text("DELETE FROM fx_rates"))
                await conn.execute(text("UPDATE fiscal_periods SET status = 'OPEN', closed_by = NULL, closed_at = NULL"))
            finally:
                await conn.execute(text("ALTER TABLE journal_lines ENABLE TRIGGER trg_prevent_posted_jl_mutation"))
                await conn.execute(text("ALTER TABLE journal_entries ENABLE TRIGGER trg_prevent_posted_je_mutation"))
                await conn.execute(text("ALTER TABLE journal_lines ENABLE TRIGGER trg_gl_entry_balanced"))
                await conn.execute(text("ALTER TABLE journal_entries ENABLE TRIGGER trg_gl_header_balanced"))

    # ------------------------------------------------------------------
    # Test 1: Same-period & cross-period reversals + locked period preservation (Critical #1)
    # ------------------------------------------------------------------
    async def test_01_reversals_net_to_zero_and_preserve_locked_period_reports(self) -> None:
        await self._clean_ledger()
        async with self.session_factory() as db:
            # Post entry A in Period 1 (2026-09-10) for 1,200.00 USD
            je1 = await gl.post_journal_entry(
                db,
                campus_id=self.campus1_id,
                entry_date=date(2026, 9, 10),
                reference_type="INVOICE",
                reference_id=uuid4(),
                description="September tuition invoice",
                lines=[
                    gl.JournalLineInput("1200", debit=Decimal("1200.00")),
                    gl.JournalLineInput("4100", credit=Decimal("1200.00")),
                ],
                created_by=self.maker_user_id,
                currency_code="USD",
                fx_rate_used=Decimal("1.000000"),
                base_currency="USD",
            )
            await db.commit()

            tb_sep_before = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date(2026, 9, 30), base_currency="USD"
            )
            pnl_sep_before = await gl.compute_income_statement(
                db, start_date=date(2026, 9, 1), end_date=date(2026, 9, 30), campus_id=self.campus1_id, base_currency="USD"
            )
            self.assertEqual(pnl_sep_before["total_revenue"], 1200.0)
            self.assertTrue(tb_sep_before["is_balanced"])

            # Lock September 2026
            await db.execute(
                text("UPDATE fiscal_periods SET status = 'LOCKED' WHERE period_code = 'P-2026-09'")
            )
            await db.commit()

            # Cross-period reversal dated in October 2026 (OPEN period)
            await gl.reverse_journal_entry(
                db,
                journal_entry_id=UUID(je1["journal_entry_id"]),
                reversal_date=date(2026, 10, 5),
                reason="Student withdrew before term",
                reversed_by=self.approver_user_id,
                base_currency="USD",
            )
            await db.commit()

            # 1a. Locked September TB & P&L MUST be completely unchanged!
            tb_sep_after = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date(2026, 9, 30), base_currency="USD"
            )
            pnl_sep_after = await gl.compute_income_statement(
                db, start_date=date(2026, 9, 1), end_date=date(2026, 9, 30), campus_id=self.campus1_id, base_currency="USD"
            )
            self.assertEqual(tb_sep_after["accounts"], tb_sep_before["accounts"])
            self.assertEqual(pnl_sep_after["total_revenue"], 1200.0)

            # 1b. Cumulative through October nets to 0.00 (NOT -1200.00!)
            tb_oct = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date(2026, 10, 31), base_currency="USD"
            )
            pnl_cum = await gl.compute_income_statement(
                db, start_date=date(2026, 9, 1), end_date=date(2026, 10, 31), campus_id=self.campus1_id, base_currency="USD"
            )
            by_code = {a["code"]: a["net_balance"] for a in tb_oct["accounts"]}
            self.assertEqual(by_code["1200"], 0.0)
            self.assertEqual(by_code["4100"], 0.0)
            self.assertEqual(pnl_cum["total_revenue"], 0.0)
            self.assertEqual(pnl_cum["net_surplus"], 0.0)

            # 1c. Same-period reversal in October nets to 0.00 + Account Ledger shows both entries
            je2 = await gl.post_journal_entry(
                db,
                campus_id=self.campus1_id,
                entry_date=date(2026, 10, 10),
                reference_type="INVOICE",
                reference_id=uuid4(),
                description="Duplicate Oct invoice",
                lines=[
                    gl.JournalLineInput("1200", debit=Decimal("500.00")),
                    gl.JournalLineInput("4100", credit=Decimal("500.00")),
                ],
                created_by=self.maker_user_id,
                currency_code="USD",
                fx_rate_used=Decimal("1.000000"),
                base_currency="USD",
            )
            await gl.reverse_journal_entry(
                db,
                journal_entry_id=UUID(je2["journal_entry_id"]),
                reversal_date=date(2026, 10, 12),
                reason="Same-period duplicate void",
                reversed_by=self.approver_user_id,
                base_currency="USD",
            )
            await db.commit()

            ledger = await gl.compute_account_ledger(
                db,
                account_code="4100",
                start_date=date(2026, 9, 1),
                end_date=date(2026, 10, 31),
                campus_id=self.campus1_id,
                base_currency="USD",
            )
            self.assertEqual(len(ledger["entries"]), 4)
            self.assertEqual(ledger["closing_balance"], 0.0)

    # ------------------------------------------------------------------
    # Test 2: Payroll payout debits 2150 Salaries Payable, NEVER 2100 (Critical #2)
    # ------------------------------------------------------------------
    async def test_02_payroll_payout_debits_2150_not_2100(self) -> None:
        await self._clean_ledger()
        async with self.session_factory() as db:
            run_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO payroll_runs (
                            campus_id, period_month, status, total_gross, total_deductions, total_net, created_by
                        )
                        VALUES (:cid, DATE '2026-10-01', 'APPROVED', 1000.00, 100.00, 900.00, :maker)
                        RETURNING id
                        """
                    ),
                    {"cid": self.campus1_id, "maker": self.maker_user_id},
                )
            ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO payroll_items (
                        payroll_run_id, staff_id, basic_salary, allowances_total,
                        overtime_amount, deductions_total, net_salary
                    )
                    VALUES (:rid, :sid, 1000.00, 0.00, 0.00, 100.00, 900.00)
                    """
                ),
                {"rid": run_id, "sid": self.staff_id},
            )
            # Accrue payroll (DR 5200 1000 / CR 2200 100 / CR 2150 900)
            accrual_je = await gl.post_payroll_journal(
                db,
                campus_id=self.campus1_id,
                payroll_run_id=run_id,
                period_month=date(2026, 10, 1),
                total_gross=Decimal("1000.00"),
                total_deductions=Decimal("100.00"),
                total_net=Decimal("900.00"),
                created_by=self.approver_user_id,
                currency_code="USD",
                fx_rate_used=Decimal("1.000000"),
                base_currency="USD",
            )
            await db.execute(
                text("UPDATE payroll_runs SET journal_entry_id = CAST(:je AS uuid) WHERE id = :rid"),
                {"je": accrual_je["journal_entry_id"], "rid": run_id},
            )
            await db.commit()

            # Disburse via payouts service (commits internally)
            disb = await disburse_payroll_run_with_payouts(
                db,
                tenant=self.tenant,
                run_id=str(run_id),
                idempotency_key=str(uuid4()),
                disbursement_date=date(2026, 10, 28),
                actor_user_id=str(self.approver_user_id),
            )
            self.assertEqual(disb["status"], "PAID")
            self.assertTrue(disb["gl_balanced"])

            tb = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date(2026, 10, 31), base_currency="USD"
            )
            self.assertTrue(tb["is_balanced"])
            bal = {a["code"]: a["net_balance"] for a in tb["accounts"]}
            self.assertEqual(bal.get("2150", 0.0), 0.0)  # Salaries Payable cleared to zero!
            self.assertNotIn("2100", bal)                # Unearned Tuition NEVER touched!
            self.assertEqual(bal["5200"], 1000.0)
            self.assertEqual(bal["2200"], 100.0)
            self.assertEqual(bal["1101"], -900.0)        # Cash voucher default for staff without IBAN

    # ------------------------------------------------------------------
    # Test 3: Approval engine execution creates real balanced GL entry & is idempotent (Critical #3)
    # ------------------------------------------------------------------
    async def test_03_approval_execution_posts_real_balanced_gl_idempotently(self) -> None:
        await self._clean_ledger()
        instance_id = str(uuid4())
        invoice_entity_id = str(uuid4())
        payload = {
            "discount_amount": "250.00",
            "entry_date": "2026-10-15",
            "currency_code": "USD",
            "description": "Approved hardship scholarship waiver",
        }
        payload_sha = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

        async with self.session_factory() as db:
            res1 = await execute_approved_entity_db(
                db,
                entity_type="FEE_DISCOUNT",
                entity_id=invoice_entity_id,
                payload=payload,
                approval_instance_id=instance_id,
                approved_by_user_id=str(self.approver_user_id),
                payload_sha256=payload_sha,
                campus_id=str(self.campus1_id),
                maker_user_id=str(self.maker_user_id),
                base_currency="USD",
            )
            await db.commit()
            self.assertTrue(res1["gl_posted"])
            self.assertFalse(res1["idempotent_replay"])
            je_id = res1["journal_entry_id"]

            # Replay with the exact same approval_instance_id -> idempotent, zero duplicate journals!
            res2 = await execute_approved_entity_db(
                db,
                entity_type="FEE_DISCOUNT",
                entity_id=invoice_entity_id,
                payload=payload,
                approval_instance_id=instance_id,
                approved_by_user_id=str(self.approver_user_id),
                payload_sha256=payload_sha,
                campus_id=str(self.campus1_id),
                maker_user_id=str(self.maker_user_id),
                base_currency="USD",
            )
            await db.commit()
            self.assertTrue(res2["idempotent_replay"])
            self.assertEqual(res2["journal_entry_id"], je_id)

            cnt = (
                await db.execute(
                    text("SELECT COUNT(*) FROM journal_entries WHERE idempotency_key = :k"),
                    {"k": f"approval:{instance_id}"},
                )
            ).scalar_one()
            self.assertEqual(cnt, 1)

            tb = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date(2026, 10, 31), base_currency="USD"
            )
            self.assertTrue(tb["is_balanced"])
            bal = {a["code"]: a["net_balance"] for a in tb["accounts"]}
            self.assertEqual(bal["4190"], -250.0)  # Debit contra-revenue
            self.assertEqual(bal["1200"], -250.0)  # Credit tuition receivable

    # ------------------------------------------------------------------
    # Test 4: Manual journal approval, SoD, control account & header protection (Critical #5)
    # ------------------------------------------------------------------
    async def test_04_manual_journal_requires_approval_sod_and_blocks_control_accounts(self) -> None:
        await self._clean_ledger()
        maker = _make_user(
            self.maker_user_id,
            campus_ids=[str(self.campus1_id)],
            permissions=["finance.gl.write", "finance.gl.read", "finance.approvals.approve"],
        )
        approver = _make_user(
            self.approver_user_id,
            campus_ids=[str(self.campus1_id)],
            permissions=["finance.gl.read", "finance.approvals.approve", "finance.gl.adjust"],
        )

        async with self.session_factory() as db:
            # 4a. Header account 1000 MUST be rejected on freshly seeded tenant (ACC-H07)
            with self.assertRaises(HTTPException) as ctx_hdr:
                await create_manual_journal_entry(
                    ManualJournalCreate(
                        campus_id=self.campus1_id,
                        entry_date=date(2026, 10, 15),
                        description="Attempt to post to summary header 1000",
                        currency_code="USD",
                        lines=[
                            ManualJournalLineSpec(account_code="1000", debit=Decimal("100.00")),
                            ManualJournalLineSpec(account_code="5300", credit=Decimal("100.00")),
                        ],
                    ),
                    idempotency_header=None,
                    tenant=self.tenant,
                    current_user=maker,
                    db=db,
                )
            self.assertEqual(ctx_hdr.exception.status_code, 422)
            await db.rollback()

            # 4b. Standard manual journal to Control Account 1200 MUST be blocked (ACC-C05)
            with self.assertRaises(HTTPException) as ctx_ctrl:
                await create_manual_journal_entry(
                    ManualJournalCreate(
                        campus_id=self.campus1_id,
                        entry_date=date(2026, 10, 15),
                        description="Attempt manual entry to AR control account",
                        currency_code="USD",
                        lines=[
                            ManualJournalLineSpec(account_code="1200", debit=Decimal("100.00")),
                            ManualJournalLineSpec(account_code="4100", credit=Decimal("100.00")),
                        ],
                    ),
                    idempotency_header=None,
                    tenant=self.tenant,
                    current_user=maker,
                    db=db,
                )
            self.assertEqual(ctx_ctrl.exception.status_code, 422)
            self.assertIn("CONTROL_ACCOUNT_BLOCKED", str(ctx_ctrl.exception.detail))
            await db.rollback()

            # 4c. Valid manual journal starts PENDING_APPROVAL (NOT in Trial Balance yet!)
            pending_je = await create_manual_journal_entry(
                ManualJournalCreate(
                    campus_id=self.campus1_id,
                    entry_date=date(2026, 10, 15),
                    description="Reclassify stationery to utilities",
                    currency_code="USD",
                    lines=[
                        ManualJournalLineSpec(account_code="5400", debit=Decimal("300.00")),
                        ManualJournalLineSpec(account_code="5300", credit=Decimal("300.00")),
                    ],
                ),
                idempotency_header=None,
                tenant=self.tenant,
                current_user=maker,
                db=db,
            )
            self.assertEqual(pending_je["status"], "PENDING_APPROVAL")
            tb_before = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date(2026, 10, 31), base_currency="USD"
            )
            self.assertEqual(tb_before["accounts"], [])

            # 4d. Creator attempting self-approval MUST fail with 403 SOD_VIOLATION
            with self.assertRaises(HTTPException) as ctx_sod:
                await approve_manual_journal(
                    UUID(pending_je["journal_entry_id"]), current_user=maker, db=db
                )
            self.assertEqual(ctx_sod.exception.status_code, 403)
            self.assertIn("SOD_VIOLATION", str(ctx_sod.exception.detail))
            await db.rollback()

            # 4e. Different authorized approver approves -> POSTED & visible in TB
            posted_je = await approve_manual_journal(
                UUID(pending_je["journal_entry_id"]), current_user=approver, db=db
            )
            self.assertEqual(posted_je["status"], "POSTED")
            tb_after = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date(2026, 10, 31), base_currency="USD"
            )
            bal = {a["code"]: a["net_balance"] for a in tb_after["accounts"]}
            self.assertEqual(bal["5400"], 300.0)
            self.assertEqual(bal["5300"], -300.0)

            # 4f. Authorized OPENING_BALANCE adjustment to control account 1101 succeeds with SoD
            ob_je = await create_manual_journal_entry(
                ManualJournalCreate(
                    campus_id=self.campus1_id,
                    entry_date=date(2026, 9, 1),
                    description="Authorized opening cash balance",
                    currency_code="USD",
                    adjustment_type="OPENING_BALANCE",
                    lines=[
                        ManualJournalLineSpec(account_code="1101", debit=Decimal("5000.00")),
                        ManualJournalLineSpec(account_code="3100", credit=Decimal("5000.00")),
                    ],
                ),
                idempotency_header=None,
                tenant=self.tenant,
                current_user=maker,
                db=db,
            )
            self.assertEqual(ob_je["status"], "PENDING_APPROVAL")
            ob_posted = await approve_manual_journal(
                UUID(ob_je["journal_entry_id"]), current_user=approver, db=db
            )
            self.assertEqual(ob_posted["status"], "POSTED")

    # ------------------------------------------------------------------
    # Test 5: Webhook void/draft suspense, strict FX (no 530 / 1.0) & Realized FX Gain/Loss (Critical #6)
    # ------------------------------------------------------------------
    async def test_05_webhook_void_suspense_strict_fx_and_realized_fx_gain_loss(self) -> None:
        await self._clean_ledger()
        secret = "phase0_webhook_secret_key"
        enc = encrypt_vault_payload({"server_key": "k", "webhook_secret": secret})
        fm = _make_user(self.approver_user_id, has_all_campus_access=True, permissions=["finance.*"])

        async with self.session_factory() as db:
            # 5a. Missing FX rate MUST fail loudly with 422 FX_RATE_MISSING (never 530 or 1.0!)
            with self.assertRaises(HTTPException) as ctx_fx:
                await gl.resolve_locked_fx_rate(
                    db, base_currency="USD", quote_currency="EUR", as_of_date=date.today()
                )
            self.assertEqual(ctx_fx.exception.status_code, 422)
            self.assertIn("FX_RATE_MISSING", str(ctx_fx.exception.detail))

            # Configure tenant gateway PAYTABS
            await db.execute(
                text(
                    """
                    INSERT INTO tenant_payment_gateways (
                        provider, adapter_type, display_name_en, display_name_ar, is_enabled, is_sandbox,
                        public_config_json, encrypted_credentials, gl_clearing_account_code
                    )
                    VALUES ('PAYTABS', 'REGIONAL_CARD', 'PayTabs', 'باي تابس', TRUE, TRUE, '{}'::jsonb, :creds, '1103')
                    """
                ),
                {"creds": enc},
            )

            # Create a VOIDED invoice in EUR
            void_inv_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO student_invoices (
                            invoice_no, student_id, campus_id, academic_year_id,
                            funding_source, gross_amount, discount_amount, net_amount, paid_amount,
                            due_date, currency_code, fx_rate_used, base_currency_amount, status
                        )
                        VALUES (
                            'INV-VOID-1', :sid, :cid, :ay,
                            'PARENT', 100.00, 0.00, 100.00, 0.00,
                            CURRENT_DATE, 'EUR', 1.100000, 110.00, 'VOIDED'
                        )
                        RETURNING id
                        """
                    ),
                    {"sid": self.student_id, "cid": self.campus1_id, "ay": self.academic_year_id},
                )
            ).scalar_one()
            await db.commit()

            def _signed_webhook(body_dict: dict) -> tuple[bytes, dict[str, str], int]:
                raw = json.dumps(body_dict).encode("utf-8")
                ts = int(time.time())
                sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + raw, hashlib.sha256).hexdigest()
                return raw, {"X-Webhook-Signature": f"sha256={sig}", "X-Webhook-Timestamp": str(ts)}, ts

            # 5b. Webhook in EUR before FX rate is recorded -> MUST fail with 422 FX_RATE_MISSING (no 1.0!)
            raw_missing_fx, hdr_missing_fx, ts0 = _signed_webhook(
                {
                    "event_id": "evt_missing_fx_1",
                    "event_type": "payment.succeeded",
                    "payment_purpose": "STUDENT_INVOICE",
                    "invoice_id": str(void_inv_id),
                    "amount": "100.00",
                    "currency": "EUR",
                    "status": "SUCCEEDED",
                }
            )
            with self.assertRaises(HTTPException) as ctx_wh_fx:
                await process_tenant_payment_webhook(
                    db, tenant=self.tenant, provider="PAYTABS",
                    raw_body=raw_missing_fx, headers=hdr_missing_fx, now_ts=ts0
                )
            self.assertEqual(ctx_wh_fx.exception.status_code, 422)
            self.assertIn("FX_RATE_MISSING", str(ctx_wh_fx.exception.detail))
            await db.rollback()

            # Now record effective-dated EUR -> USD rate = 1.150000 (USD per 1 EUR)
            await upsert_fx_rate(
                FxRateUpsertRequest(
                    base_currency="USD",
                    quote_currency="EUR",
                    rate=Decimal("1.150000"),
                    effective_date=date.today(),
                ),
                current_user=fm,
                db=db,
            )

            # 5c. Webhook on VOIDED invoice -> routed to unallocated_receipts (DR 1103 / CR 2320), NEVER AR 1200!
            raw_void, hdr_void, ts1 = _signed_webhook(
                {
                    "event_id": "evt_void_inv_1",
                    "event_type": "payment.succeeded",
                    "payment_purpose": "STUDENT_INVOICE",
                    "invoice_id": str(void_inv_id),
                    "amount": "100.00",
                    "currency": "EUR",
                    "status": "SUCCEEDED",
                }
            )
            res_void = await process_tenant_payment_webhook(
                db, tenant=self.tenant, provider="PAYTABS",
                raw_body=raw_void, headers=hdr_void, now_ts=ts1
            )
            self.assertEqual(res_void["status"], "ROUTED_TO_SUSPENSE")
            self.assertEqual(res_void["reason"], "INVOICE_VOIDED")
            self.assertEqual(res_void["fx_rate_used"], 1.15)
            # Verify invoice untouched and 2320 suspense credited 115.00 USD
            inv_paid = (
                await db.execute(text("SELECT paid_amount FROM student_invoices WHERE id = :id"), {"id": void_inv_id})
            ).scalar_one()
            self.assertEqual(Decimal(str(inv_paid)), Decimal("0.00"))
            tb_susp = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date.today(), base_currency="USD"
            )
            bal_susp = {a["code"]: a["net_balance"] for a in tb_susp["accounts"]}
            self.assertEqual(bal_susp["1103"], 115.0)
            self.assertEqual(bal_susp["2320"], 115.0)
            self.assertNotIn("1200", bal_susp)

            # 5d. Foreign-currency ISSUED invoice (100 EUR @ 1.10 = 110 USD) settled via webhook @ 1.15 (= 115 USD)
            # -> Books Realized FX Gain (4410) = 5.00 USD and clears AR 1200 cleanly to 0.00 USD!
            fx_inv_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO student_invoices (
                            invoice_no, student_id, campus_id, academic_year_id,
                            funding_source, gross_amount, discount_amount, net_amount, paid_amount,
                            due_date, currency_code, fx_rate_used, base_currency_amount, status
                        )
                        VALUES (
                            'INV-FX-1', :sid, :cid, :ay,
                            'PARENT', 100.00, 0.00, 100.00, 0.00,
                            CURRENT_DATE, 'EUR', 1.100000, 110.00, 'ISSUED'
                        )
                        RETURNING id
                        """
                    ),
                    {"sid": self.student_id, "cid": self.campus1_id, "ay": self.academic_year_id},
                )
            ).scalar_one()
            await gl.post_invoice_journal(
                db,
                campus_id=self.campus1_id,
                invoice_id=fx_inv_id,
                invoice_no="INV-FX-1",
                entry_date=date.today(),
                funding_source="PARENT",
                gross_amount=Decimal("100.00"),
                discount_amount=Decimal("0.00"),
                net_amount=Decimal("100.00"),
                created_by=self.maker_user_id,
                currency_code="EUR",
                fx_rate_used=Decimal("1.100000"),
                base_currency="USD",
            )
            await db.commit()

            raw_fx_pay, hdr_fx_pay, ts2 = _signed_webhook(
                {
                    "event_id": "evt_fx_gain_1",
                    "event_type": "payment.succeeded",
                    "payment_purpose": "STUDENT_INVOICE",
                    "invoice_id": str(fx_inv_id),
                    "amount": "100.00",
                    "currency": "EUR",
                    "status": "SUCCEEDED",
                }
            )
            res_fx = await process_tenant_payment_webhook(
                db, tenant=self.tenant, provider="PAYTABS",
                raw_body=raw_fx_pay, headers=hdr_fx_pay, now_ts=ts2
            )
            self.assertEqual(res_fx["status"], "PROCESSED")
            self.assertEqual(res_fx["fx_rate_used"], 1.15)

            tb_fx = await gl.compute_trial_balance(
                db, campus_id=self.campus1_id, as_of_date=date.today(), base_currency="USD"
            )
            self.assertTrue(tb_fx["is_balanced"])
            bal_fx = {a["code"]: a["net_balance"] for a in tb_fx["accounts"]}
            self.assertEqual(bal_fx["1200"], 0.0)     # AR cleared exactly (110 DR - 110 CR = 0)!
            self.assertEqual(bal_fx["4410"], 5.0)     # Realized FX Gain = 5.00 USD!
            self.assertEqual(bal_fx["1103"], 230.0)   # 115 (suspense) + 115 (settled receipt)

    # ------------------------------------------------------------------
    # Test 6: Undefined period rejected, Campus ABAC enforced, Partner Capital persists (Task 6)
    # ------------------------------------------------------------------
    async def test_06_undefined_period_campus_abac_and_partner_capital(self) -> None:
        await self._clean_ledger()
        async with self.session_factory() as db:
            # 6a. Undefined fiscal period (e.g. 2024-01-15) MUST fail with 409 FISCAL_PERIOD_UNDEFINED
            with self.assertRaises(HTTPException) as ctx_per:
                await gl.post_journal_entry(
                    db,
                    campus_id=self.campus1_id,
                    entry_date=date(2024, 1, 15),
                    reference_type="INVOICE",
                    reference_id=uuid4(),
                    description="Posting into undefined year",
                    lines=[
                        gl.JournalLineInput("1200", debit=Decimal("100.00")),
                        gl.JournalLineInput("4100", credit=Decimal("100.00")),
                    ],
                    created_by=self.maker_user_id,
                    currency_code="USD",
                    fx_rate_used=Decimal("1.000000"),
                    base_currency="USD",
                )
            self.assertEqual(ctx_per.exception.status_code, 409)
            self.assertIn("FISCAL_PERIOD_UNDEFINED", str(ctx_per.exception.detail))
            await db.rollback()

            # 6b. Partner Capital contribution persists cleanly (no CHECK violation) & posts DR 1102 / CR 3100
            all_campus_fm = _make_user(
                self.approver_user_id, has_all_campus_access=True, permissions=["finance.*"]
            )
            eq_res = await record_partner_equity_contribution(
                EquityContributionCreate(
                    campus_id=self.campus1_id,
                    partner_code="PTR-01",
                    partner_name_en="Founder One",
                    partner_name_ar="المؤسس الأول",
                    role_type="FOUNDER",
                    shares_count=Decimal("10"),
                    capital_amount=Decimal("25000.00"),
                    ownership_pct=Decimal("50.000"),
                    currency_code="USD",
                    effective_date=date(2026, 9, 15),
                    payment_method="BANK_TRANSFER",
                ),
                tenant=self.tenant,
                current_user=all_campus_fm,
                db=db,
            )
            self.assertEqual(eq_res["partner_code"], "PTR-01")
            self.assertEqual(eq_res["journal_entry"]["status"], "POSTED")

            # Post distinct revenue on Campus 1 ($1,000) and Campus 2 ($7,777)
            await gl.post_journal_entry(
                db,
                campus_id=self.campus1_id,
                entry_date=date(2026, 10, 10),
                reference_type="INVOICE",
                reference_id=uuid4(),
                description="Campus 1 tuition",
                lines=[
                    gl.JournalLineInput("1200", debit=Decimal("1000.00")),
                    gl.JournalLineInput("4100", credit=Decimal("1000.00")),
                ],
                created_by=self.maker_user_id,
                currency_code="USD",
                fx_rate_used=Decimal("1.000000"),
                base_currency="USD",
            )
            await gl.post_journal_entry(
                db,
                campus_id=self.campus2_id,
                entry_date=date(2026, 10, 10),
                reference_type="INVOICE",
                reference_id=uuid4(),
                description="Campus 2 tuition (must not leak to campus-1 user)",
                lines=[
                    gl.JournalLineInput("1200", debit=Decimal("7777.00")),
                    gl.JournalLineInput("4100", credit=Decimal("7777.00")),
                ],
                created_by=self.maker_user_id,
                currency_code="USD",
                fx_rate_used=Decimal("1.000000"),
                base_currency="USD",
            )
            await db.commit()

            # 6c. Campus-1-restricted user omitting campus_id sees ONLY Campus 1!
            campus1_user = _make_user(
                self.maker_user_id,
                campus_ids=[str(self.campus1_id)],
                has_all_campus_access=False,
                permissions=["finance.gl.read"],
            )
            tb_c1 = await get_trial_balance_report(
                campus_id=None, as_of_date=date(2026, 10, 31), tenant=self.tenant, current_user=campus1_user, db=db
            )
            pnl_c1 = await get_income_statement_report(
                start_date=date(2026, 10, 1), end_date=date(2026, 10, 31), campus_id=None,
                tenant=self.tenant, current_user=campus1_user, db=db,
            )
            bs_c1 = await get_balance_sheet_report(
                campus_id=None, as_of_date=date(2026, 10, 31), tenant=self.tenant, current_user=campus1_user, db=db
            )
            ledger_c1 = await get_account_ledger_report(
                account_code="4100", start_date=date(2026, 10, 1), end_date=date(2026, 10, 31),
                campus_id=None, tenant=self.tenant, current_user=campus1_user, db=db,
            )
            self.assertEqual(pnl_c1["total_revenue"], 1000.0)  # NOT 8777.0!
            self.assertEqual(bs_c1["total_assets"], 26000.0)   # 25,000 bank + 1,000 AR (NOT 33,777!)
            self.assertEqual(ledger_c1["closing_balance"], 1000.0)
            self.assertEqual({a["code"]: a["net_balance"] for a in tb_c1["accounts"]}["4100"], 1000.0)

            # Consolidated all-campus user omitting campus_id sees both campuses ($8,777)
            pnl_all = await get_income_statement_report(
                start_date=date(2026, 10, 1), end_date=date(2026, 10, 31), campus_id=None,
                tenant=self.tenant, current_user=all_campus_fm, db=db,
            )
            self.assertEqual(pnl_all["total_revenue"], 8777.0)


if __name__ == "__main__":
    unittest.main()
