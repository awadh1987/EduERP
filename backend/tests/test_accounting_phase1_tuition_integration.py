"""Real PostgreSQL Integration Tests for Phase 1 Tuition Pricing, Multi-Part Installments & IFRS 15 (ZERO Mocks).

Spins up an isolated temporary PostgreSQL database via ``POSTGRES_ADMIN_URL``, runs the full
``alembic_tenant`` migration chain through ``0018_phase1_tuition_installments_ifrs15``, executes
``seed_tenant_database(...)``, and verifies end-to-end against PostgreSQL 16:

  1. Per-Grade Fee Structure CRUD (deferred tuition + point-in-time books) & Installment Plan CRUD.
  2. Per-Student Tuition Assignment with automatic 10% Sibling Discount -> posts DR 1200 / CR 2100
     Unearned Tuition (ZERO premature 4100 revenue on invoice date, ZERO 5100 expense).
  3. 3-Part Installment Schedule sums penny-exact to net_payable; SPLIT & EXTEND_DUE_DATE preserve exact sum.
  4. Partial payment on Installment #1 (UNPAID -> PARTIALLY_PAID) + lump-sum FIFO payment + Overpayment
     Advance Credit booked to student_advances & GL 2320.
  5. Credit Note (reducing AR 1200 + creating refundable advance 2320) & Student Refund (DR 2320 / CR 1102).
  6. Monthly IFRS 15 Revenue Recognition Preview (dry-run, zero DB writes) + Batch Runs (DR 2100 +
     DR 4190 Contra-Revenue / CR 4100 Tuition Revenue) with idempotency and exact zeroing of 2100.
  7. Student Account Statement, AR Aging reconciliation with GL 1200, and Portal Schedule + Bank Transfer.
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
from app.modules.finance.tuition_router import (
    CreditNoteCreateRequest,
    GradeFeeStructureCreate,
    GradeFeeStructurePatch,
    InstallmentAmendRequest,
    InstallmentPartSpec,
    InstallmentPaymentCollectRequest,
    InstallmentPlanTemplateCreate,
    PortalInstallmentBankTransferRequest,
    RevenueRecognitionRunRequest,
    StudentRefundCreateRequest,
    StudentTuitionAssignRequest,
    amend_student_installment,
    assign_tuition_to_student,
    collect_installment_payment,
    create_grade_fee_structure,
    create_installment_plan_template,
    create_student_credit_note,
    create_student_refund,
    export_student_account_statement,
    get_portal_student_tuition_schedule,
    get_student_account_statement,
    get_student_installments,
    list_grade_fee_structures,
    run_tuition_revenue_recognition,
    submit_portal_installment_bank_transfer,
    update_grade_fee_structure,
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


def _make_user(
    user_id: UUID,
    *,
    campus_ids: list[str] | None = None,
    has_all_campus_access: bool = True,
    permissions: list[str] | None = None,
    roles: list[str] | None = None,
) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=str(user_id),
        tenant_id=str(uuid4()),
        username=f"p1_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@test.local",
        phone=None,
        full_name_en="Finance Admin",
        full_name_ar="مدير مالي",
        preferred_locale="en",
        roles=roles or ["ACCOUNTANT"],
        campus_ids=campus_ids or [],
        has_all_campus_access=has_all_campus_access,
        permissions=permissions or ["finance.*", "portal.*"],
        token_jti=str(uuid4()),
    )


def _make_tenant(db_uri: str, currency_code: str = "USD") -> TenantContext:
    return TenantContext(
        tenant_id=str(uuid4()),
        slug="phase1-tuition-test",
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
class TestAccountingPhase1TuitionIntegration(unittest.IsolatedAsyncioTestCase):
    db_name: str = ""
    tenant_async_url: str = ""
    campus_id: UUID
    academic_year_id: UUID
    grade_id: UUID
    admin_user_id: UUID
    guardian_user_id: UUID
    student1_id: UUID
    student2_id: UUID

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"school_erp_phase1_test_{uuid4().hex[:10]}"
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
            name_en="Phase 1 Tuition School",
            name_ar="مدرسة اختبار المرحلة الأولى",
        )
        engine = create_async_engine(cls.tenant_async_url, pool_pre_ping=True)
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        try:
            async with factory() as db:
                cls.campus_id = (
                    await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
                ).scalar_one()
                cls.academic_year_id = (
                    await db.execute(text("SELECT id FROM academic_years ORDER BY is_current DESC LIMIT 1"))
                ).scalar_one()
                cls.admin_user_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES ('admin_p1', 'admin_p1@phase1.test', 'x', 'Finance Admin', 'مدير مالي', TRUE)
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                cls.grade_id = (
                    await db.execute(text("SELECT id FROM programs_or_grades ORDER BY sequence_order ASC LIMIT 1"))
                ).scalar_one()

                # Ensure open fiscal periods cover 2026-09..2027-08 plus current year
                await db.execute(
                    text("SELECT gl_ensure_monthly_fiscal_periods(CAST(:ay AS uuid), DATE '2026-01-01', 24)"),
                    {"ay": str(cls.academic_year_id)},
                )

                # Create Guardian user + record + 2 sibling students (triggers 10% sibling discount!)
                cls.guardian_user_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES ('parent_p1', 'parent_p1@phase1.test', 'x', 'Parent One', 'ولي الأمر الأول', TRUE)
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                guardian_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO guardians (user_id, full_name_en, full_name_ar, phone_primary)
                            VALUES (:uid, 'Parent One', 'ولي الأمر الأول', '+967771111111')
                            RETURNING id
                            """
                        ),
                        {"uid": cls.guardian_user_id},
                    )
                ).scalar_one()

                cls.student1_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO students (admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token)
                            VALUES ('P1-S01', 'Omar Ali', 'عمر علي', '2015-03-10', 'MALE', :tok)
                            RETURNING id
                            """
                        ),
                        {"tok": f"qr-{uuid4().hex[:12]}"},
                    )
                ).scalar_one()
                cls.student2_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO students (admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token)
                            VALUES ('P1-S02', 'Sara Ali', 'سارة علي', '2016-05-12', 'FEMALE', :tok)
                            RETURNING id
                            """
                        ),
                        {"tok": f"qr-{uuid4().hex[:12]}"},
                    )
                ).scalar_one()

                for sid in (cls.student1_id, cls.student2_id):
                    await db.execute(
                        text(
                            """
                            INSERT INTO student_guardians (student_id, guardian_id, relationship, is_financial_sponsor)
                            VALUES (:sid, :gid, 'FATHER', TRUE)
                            """
                        ),
                        {"sid": sid, "gid": guardian_id},
                    )
                await db.execute(
                    text(
                        """
                        INSERT INTO scholarships_and_grants (
                            code, name_en, name_ar, grant_type, discount_mode, discount_value, is_active
                        )
                        VALUES ('SIB-10', 'Sibling Discount 10%', 'خصم الأخوة 10%', 'SIBLING_DISCOUNT', 'PERCENT', 10.00, TRUE)
                        ON CONFLICT (code) DO NOTHING
                        """
                    )
                )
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
        self.tenant = _make_tenant(self.tenant_async_url, "USD")
        self.admin = _make_user(self.admin_user_id)
        self.guardian = _make_user(
            self.guardian_user_id,
            has_all_campus_access=False,
            permissions=["portal.receipts.upload"],
            roles=["PARENT"],
        )

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()

    async def _gl_account_net_dr_cr(self, db: AsyncSession, code: str) -> tuple[Decimal, Decimal]:
        row = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(SUM(jl.debit), 0.00) AS dr, COALESCE(SUM(jl.credit), 0.00) AS cr
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    JOIN gl_accounts ga ON ga.id = jl.account_id
                    WHERE ga.code = :code AND je.status = 'POSTED'
                    """
                ),
                {"code": code},
            )
        ).mappings().one()
        return Decimal(str(row["dr"])), Decimal(str(row["cr"]))

    async def test_full_phase1_tuition_installments_and_ifrs15_lifecycle(self) -> None:
        async with self.factory() as db:
            # 1. Per-Grade Fee Structure CRUD
            tuition_fee = await create_grade_fee_structure(
                GradeFeeStructureCreate(
                    campus_id=self.campus_id,
                    academic_year_id=self.academic_year_id,
                    program_grade_id=self.grade_id,
                    fee_category="TUITION",
                    name_en="Grade 5 Annual Tuition",
                    name_ar="الرسوم الدراسية للصف الخامس",
                    amount=Decimal("1000.00"),
                    currency_code="USD",
                    revenue_account_code="4100",
                    is_mandatory=True,
                    is_deferred_revenue=True,
                    recognition_months=3,
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(tuition_fee["amount"], 1000.0)
            self.assertTrue(tuition_fee["is_deferred_revenue"])

            # Patch amount -> 1200.00
            patched = await update_grade_fee_structure(
                UUID(tuition_fee["id"]),
                GradeFeeStructurePatch(amount=Decimal("1200.00")),
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(patched["amount"], 1200.0)

            listed = await list_grade_fee_structures(
                campus_id=self.campus_id,
                academic_year_id=self.academic_year_id,
                program_grade_id=self.grade_id,
                include_inactive=False,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["amount"], 1200.0)

            # 2. Installment Plan Template CRUD (reject bad % sum, accept 40/35/25)
            with self.assertRaises(HTTPException) as bad_pct:
                await create_installment_plan_template(
                    InstallmentPlanTemplateCreate(
                        campus_id=self.campus_id,
                        academic_year_id=self.academic_year_id,
                        code="BAD-PLAN",
                        name_en="Bad Plan",
                        name_ar="خطة غير صالحة",
                        plan_type="CUSTOM",
                        schedule_spec=[
                            InstallmentPartSpec(label_en="P1", label_ar="ق1", percentage=Decimal("40"), offset_days=0),
                            InstallmentPartSpec(label_en="P2", label_ar="ق2", percentage=Decimal("40"), offset_days=60),
                        ],
                    ),
                    current_user=self.admin,
                    db=db,
                )
            self.assertEqual(bad_pct.exception.status_code, 422)

            plan = await create_installment_plan_template(
                InstallmentPlanTemplateCreate(
                    campus_id=self.campus_id,
                    academic_year_id=self.academic_year_id,
                    code="PLAN-G5-3PART",
                    name_en="3-Part Custom (40/35/25)",
                    name_ar="خطة 3 دفعات مخصصة",
                    plan_type="CUSTOM",
                    schedule_spec=[
                        InstallmentPartSpec(label_en="Term 1", label_ar="قسط 1", percentage=Decimal("40"), offset_days=0),
                        InstallmentPartSpec(label_en="Term 2", label_ar="قسط 2", percentage=Decimal("35"), offset_days=30),
                        InstallmentPartSpec(label_en="Term 3", label_ar="قسط 3", percentage=Decimal("25"), offset_days=60),
                    ],
                ),
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(plan["parts_count"], 3)

            # 3. Assign Tuition to Student 1 (automatic 10% sibling discount = 120.00 -> net 1080.00)
            s1_assign = await assign_tuition_to_student(
                StudentTuitionAssignRequest(
                    student_id=self.student1_id,
                    campus_id=self.campus_id,
                    academic_year_id=self.academic_year_id,
                    program_grade_id=self.grade_id,
                    fee_structure_ids=[UUID(tuition_fee["id"])],
                    installment_plan_id=UUID(plan["id"]),
                    auto_apply_sibling_discount=True,
                    first_due_date=date(2026, 9, 5),
                    service_start_date=date(2026, 9, 1),
                    service_end_date=date(2026, 11, 30),
                    recognition_months=3,
                    entry_date=date(2026, 9, 1),
                    idempotency_key="p1-assign-s1",
                ),
                idempotency_header=None,
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(s1_assign["gross_amount"], 1200.0)
            self.assertEqual(s1_assign["discount_amount"], 120.0)
            self.assertEqual(s1_assign["net_amount"], 1080.0)
            self.assertTrue(s1_assign["deferred_revenue"])
            self.assertEqual(len(s1_assign["installments"]), 3)
            inst_sum = sum(Decimal(str(i["amount"])) for i in s1_assign["installments"])
            self.assertEqual(inst_sum, Decimal("1080.00"))

            # Verify IFRS 15 on Invoice Issue Date: DR 1200 = 1080, CR 2100 = 1080, 4100 = 0, 5100 = 0
            dr1200, cr1200 = await self._gl_account_net_dr_cr(db, "1200")
            dr2100, cr2100 = await self._gl_account_net_dr_cr(db, "2100")
            dr4100, cr4100 = await self._gl_account_net_dr_cr(db, "4100")
            dr5100, _ = await self._gl_account_net_dr_cr(db, "5100")
            self.assertEqual(dr1200 - cr1200, Decimal("1080.00"))
            self.assertEqual(cr2100 - dr2100, Decimal("1080.00"))
            self.assertEqual(cr4100 - dr4100, Decimal("0.00"))
            self.assertEqual(dr5100, Decimal("0.00"))

            # Amend Installment #3 (270.00): SPLIT into 135 + 135, then EXTEND_DUE_DATE
            inst3_id = UUID(s1_assign["installments"][2]["id"])
            split_res = await amend_student_installment(
                inst3_id,
                InstallmentAmendRequest(
                    action="SPLIT",
                    split_parts=[
                        {"amount": Decimal("135.00"), "due_date": "2026-11-01", "label_en": "Term 3A", "label_ar": "قسط 3أ"},
                        {"amount": Decimal("135.00"), "due_date": "2026-11-20", "label_en": "Term 3B", "label_ar": "قسط 3ب"},
                    ],
                    reason="Guardian requested 2-part split on final term",
                ),
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(len(split_res["installment_ids"]), 2)
            await amend_student_installment(
                UUID(split_res["installment_ids"][1]),
                InstallmentAmendRequest(
                    action="EXTEND_DUE_DATE",
                    new_due_date=date(2026, 11, 28),
                    reason="Approved 8-day extension",
                ),
                current_user=self.admin,
                db=db,
            )
            s1_insts = await get_student_installments(
                self.student1_id, invoice_id=None, _current_user=self.admin, db=db
            )
            self.assertEqual(len(s1_insts), 4)
            self.assertEqual(sum(Decimal(str(i["amount"])) for i in s1_insts), Decimal("1080.00"))

            # 4. Partial Payment (200.00 on Inst #1 of 432.00) + FIFO Lump Sum (1000.00 -> 880 applied + 120 advance)
            p1 = await collect_installment_payment(
                InstallmentPaymentCollectRequest(
                    student_id=self.student1_id,
                    installment_id=UUID(s1_insts[0]["id"]),
                    amount=Decimal("200.00"),
                    payment_method="CASH",
                    auto_allocate_fifo=False,
                    payment_date=date(2026, 9, 6),
                    idempotency_key="p1-pay-1",
                ),
                idempotency_header=None,
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(p1["allocations"][0]["new_status"], "PARTIALLY_PAID")
            self.assertIsNone(p1["overpayment_advance"])

            p2 = await collect_installment_payment(
                InstallmentPaymentCollectRequest(
                    student_id=self.student1_id,
                    amount=Decimal("1000.00"),
                    payment_method="CASH",
                    auto_allocate_fifo=True,
                    payment_date=date(2026, 9, 10),
                    idempotency_key="p1-pay-2",
                ),
                idempotency_header=None,
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(p2["applied_to_installments"], 880.0)
            self.assertIsNotNone(p2["overpayment_advance"])
            self.assertEqual(p2["overpayment_advance"]["amount"], 120.0)

            s1_insts_after = await get_student_installments(
                self.student1_id, invoice_id=None, _current_user=self.admin, db=db
            )
            self.assertTrue(all(i["status"] == "PAID" for i in s1_insts_after))

            # 5. Assign Student 2 (1200 gross - 120 sibling = 1080 net), pay 500, Credit Note 680, Refund 100
            s2_assign = await assign_tuition_to_student(
                StudentTuitionAssignRequest(
                    student_id=self.student2_id,
                    campus_id=self.campus_id,
                    academic_year_id=self.academic_year_id,
                    program_grade_id=self.grade_id,
                    fee_structure_ids=[UUID(tuition_fee["id"])],
                    installment_plan_id=UUID(plan["id"]),
                    auto_apply_sibling_discount=True,
                    first_due_date=date(2026, 9, 5),
                    service_start_date=date(2026, 9, 1),
                    service_end_date=date(2026, 11, 30),
                    recognition_months=3,
                    entry_date=date(2026, 9, 1),
                    idempotency_key="p1-assign-s2",
                ),
                idempotency_header=None,
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            await collect_installment_payment(
                InstallmentPaymentCollectRequest(
                    student_id=self.student2_id,
                    amount=Decimal("500.00"),
                    payment_method="BANK_TRANSFER",
                    auto_allocate_fifo=True,
                    payment_date=date(2026, 9, 12),
                    idempotency_key="p1-s2-pay-1",
                ),
                idempotency_header=None,
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            cn = await create_student_credit_note(
                CreditNoteCreateRequest(
                    invoice_id=UUID(s2_assign["invoice_id"]),
                    amount=Decimal("680.00"),
                    issue_date=date(2026, 9, 15),
                    reason="Mid-term scholarship adjustment",
                    idempotency_key="p1-cn-s2",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(cn["ar_reduced"], 580.0)
            self.assertEqual(cn["refundable_advance_created"], 100.0)

            # Refund exceeding available 100.00 must fail with 409
            with self.assertRaises(HTTPException) as bad_ref:
                await create_student_refund(
                    StudentRefundCreateRequest(
                        student_id=self.student2_id,
                        amount=Decimal("150.00"),
                        refund_method="BANK_TRANSFER",
                        refund_date=date(2026, 9, 16),
                        reason="Over-refund attempt",
                    ),
                    tenant=self.tenant,
                    current_user=self.admin,
                    db=db,
                )
            self.assertEqual(bad_ref.exception.status_code, 409)

            ref = await create_student_refund(
                StudentRefundCreateRequest(
                    student_id=self.student2_id,
                    invoice_id=UUID(s2_assign["invoice_id"]),
                    credit_note_id=UUID(cn["id"]),
                    amount=Decimal("100.00"),
                    refund_method="BANK_TRANSFER",
                    refund_date=date(2026, 9, 16),
                    reason="Refund excess after credit note",
                    idempotency_key="p1-ref-s2",
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertEqual(ref["amount"], 100.0)

            # 6. IFRS 15 Monthly Revenue Recognition: Preview (dry-run) + 3 Months Full Amortization
            preview = await run_tuition_revenue_recognition(
                RevenueRecognitionRunRequest(
                    campus_id=self.campus_id,
                    period_month="2026-09",
                    dry_run=True,
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertTrue(preview["dry_run"])
            self.assertEqual(preview["invoices_processed"], 2)
            # Confirm dry-run did not persist any run row
            run_cnt = (await db.execute(text("SELECT COUNT(*) FROM tuition_revenue_recognition_runs"))).scalar_one()
            self.assertEqual(run_cnt, 0)

            for pm in ("2026-09", "2026-10", "2026-11"):
                run_res = await run_tuition_revenue_recognition(
                    RevenueRecognitionRunRequest(
                        campus_id=self.campus_id,
                        period_month=pm,
                        dry_run=False,
                    ),
                    tenant=self.tenant,
                    current_user=self.admin,
                    db=db,
                )
                self.assertFalse(run_res["idempotent_replay"])
                self.assertEqual(run_res["invoices_processed"], 2)

            # Idempotent replay of 2026-09 must not double-post
            replay = await run_tuition_revenue_recognition(
                RevenueRecognitionRunRequest(
                    campus_id=self.campus_id,
                    period_month="2026-09",
                    dry_run=False,
                ),
                tenant=self.tenant,
                current_user=self.admin,
                db=db,
            )
            self.assertTrue(replay["idempotent_replay"])

            # After 3 months:
            # S1 net = 1080, disc = 120; S2 net after CN = 1080 - 680 = 400, disc = 120
            # Total Unearned 2100 must amortize to EXACTLY 0.00!
            dr2100, cr2100 = await self._gl_account_net_dr_cr(db, "2100")
            dr4190, cr4190 = await self._gl_account_net_dr_cr(db, "4190")
            dr4100, cr4100 = await self._gl_account_net_dr_cr(db, "4100")
            dr5100, _ = await self._gl_account_net_dr_cr(db, "5100")
            self.assertEqual(cr2100 - dr2100, Decimal("0.00"))
            self.assertEqual(dr4190 - cr4190, Decimal("240.00"))
            self.assertEqual((cr4100 - dr4100) - (dr4190 - cr4190), Decimal("1480.00"))
            self.assertEqual(dr5100, Decimal("0.00"))

            # 7. Student Statement, AR Aging vs GL 1200, and Portal Schedule + Bank Transfer
            stmt1 = await get_student_account_statement(
                self.student1_id, tenant=self.tenant, _current_user=self.admin, db=db
            )
            self.assertEqual(stmt1["closing_ar_balance"], 0.0)
            self.assertEqual(stmt1["advance_credit_balance"], 120.0)

            csv_resp = await export_student_account_statement(
                self.student1_id,
                format="csv",
                lang="ar",
                tenant=self.tenant,
                current_user=self.guardian,
                db=db,
            )
            self.assertEqual(csv_resp.media_type, "text/csv; charset=utf-8")
            self.assertIn("TUI-", csv_resp.body.decode("utf-8-sig"))

            aging = await gl.compute_ar_aging(db, as_of_date=date(2026, 12, 1), campus_id=self.campus_id)
            dr1200, cr1200 = await self._gl_account_net_dr_cr(db, "1200")
            self.assertEqual(Decimal(str(aging["total_receivable"])), dr1200 - cr1200)

            portal_sched = await get_portal_student_tuition_schedule(
                self.student1_id, tenant=self.tenant, current_user=self.guardian, db=db
            )
            self.assertEqual(len(portal_sched["installments"]), 4)
            self.assertEqual(len(portal_sched["itemized_lines"]), 1)

            bt = await submit_portal_installment_bank_transfer(
                PortalInstallmentBankTransferRequest(
                    invoice_id=UUID(s2_assign["invoice_id"]),
                    installment_id=UUID(s2_assign["installments"][0]["id"]),
                    amount=Decimal("50.00"),
                    external_reference="WIRE-P1-9988",
                    currency_code="USD",
                ),
                idempotency_key=str(uuid4()),
                tenant=self.tenant,
                current_user=self.guardian,
                db=db,
            )
            self.assertEqual(bt["verification_status"], "PENDING_VERIFICATION")


if __name__ == "__main__":
    unittest.main()
