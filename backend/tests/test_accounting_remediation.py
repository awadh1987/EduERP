"""Automated Accounting Audit Remediation & Subledger Verification Tests.

Covers CRITICAL and HIGH findings from docs/accounting-audit/ (01-12):
- Schema vs. runtime SQL contract validation (Alembic 0001-0004)
- PgBouncer prepared-statement safety & secrets hardening
- Campus ABAC UUID/str normalization (AUD-CRIT-09)
- GL 2150 vs 2200 separation, fiscal period lock, allow_posting guard, reversals
- Multi-currency Trial Balance (INNER JOIN + base_currency_amount), BvA pro-rata non-double-counting,
  Balance Sheet & AR Aging
- Gross-to-net payroll posting & disbursement, IAS 2 COGS & Stock-In GL posting
- AP 3-way match, IAS 16 monthly depreciation & disposal gain/loss
- Campus Edge sync (_apply_payment_receipt, _apply_inventory_transaction, _apply_cloud_delta_events)
- Frontend finance API contract alignment (SchoolAdminDashboard & ParentStudentPortal)

Runs under both `python3 -m unittest discover -s backend/tests -v` (even without FastAPI/SQLAlchemy
installed in minimal containers) and `pytest`.
"""
from __future__ import annotations

import importlib
import re
import sys
import types
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


# ------------------------------------------------------------------
# Lightweight Dependency Shims (Only when optional runtime packages are absent)
# ------------------------------------------------------------------
def _install_optional_stubs() -> None:
    if "fastapi" not in sys.modules:
        try:
            importlib.import_module("fastapi")
        except ImportError:
            fastapi_mod = types.ModuleType("fastapi")

            class HTTPException(Exception):
                def __init__(self, status_code: int, detail: str = ""):
                    super().__init__(detail)
                    self.status_code = status_code
                    self.detail = detail

            class _Status:
                HTTP_200_OK = 200
                HTTP_201_CREATED = 201
                HTTP_400_BAD_REQUEST = 400
                HTTP_401_UNAUTHORIZED = 401
                HTTP_403_FORBIDDEN = 403
                HTTP_404_NOT_FOUND = 404
                HTTP_409_CONFLICT = 409
                HTTP_422_UNPROCESSABLE_ENTITY = 422

            class APIRouter:
                def __init__(self, *args, **kwargs):
                    self.routes = []

                def _dec(self, *args, **kwargs):
                    def wrap(fn):
                        return fn

                    return wrap

                get = post = put = patch = delete = _dec

            def _noop(*args, **kwargs):
                return None

            fastapi_mod.APIRouter = APIRouter
            fastapi_mod.Depends = _noop
            fastapi_mod.Header = _noop
            fastapi_mod.HTTPException = HTTPException
            fastapi_mod.Query = _noop
            fastapi_mod.Request = object
            fastapi_mod.UploadFile = object
            fastapi_mod.File = _noop
            fastapi_mod.Form = _noop
            fastapi_mod.status = _Status
            sys.modules["fastapi"] = fastapi_mod

            sec_mod = types.ModuleType("fastapi.security")
            sec_mod.HTTPAuthorizationCredentials = object
            sec_mod.HTTPBearer = lambda *a, **kw: None
            sys.modules["fastapi.security"] = sec_mod

            resp_mod = types.ModuleType("fastapi.responses")
            resp_mod.Response = object
            resp_mod.HTMLResponse = object
            resp_mod.JSONResponse = object
            sys.modules["fastapi.responses"] = resp_mod

    if "pydantic" not in sys.modules:
        try:
            importlib.import_module("pydantic")
        except ImportError:
            pyd_mod = types.ModuleType("pydantic")

            class BaseModel:
                def __init__(self, **kwargs):
                    for k, v in kwargs.items():
                        setattr(self, k, v)

            pyd_mod.BaseModel = BaseModel
            pyd_mod.Field = lambda *a, **kw: kw.get("default")
            pyd_mod.EmailStr = str
            sys.modules["pydantic"] = pyd_mod

    if "sqlalchemy" not in sys.modules:
        try:
            importlib.import_module("sqlalchemy")
        except ImportError:
            sa_mod = types.ModuleType("sqlalchemy")

            class _TextClause(str):
                pass

            sa_mod.text = lambda sql: _TextClause(sql)
            sa_mod.Column = lambda *a, **kw: None
            sa_mod.String = sa_mod.Text = sa_mod.Boolean = sa_mod.Integer = sa_mod.Numeric = object
            sa_mod.DateTime = sa_mod.Date = sa_mod.ForeignKey = object
            sys.modules["sqlalchemy"] = sa_mod

            sa_ext = types.ModuleType("sqlalchemy.ext")
            sa_async = types.ModuleType("sqlalchemy.ext.asyncio")
            sa_async.AsyncSession = object
            sa_async.AsyncEngine = object
            sa_async.async_sessionmaker = lambda *a, **kw: None
            sa_async.create_async_engine = lambda *a, **kw: None
            sys.modules["sqlalchemy.ext"] = sa_ext
            sys.modules["sqlalchemy.ext.asyncio"] = sa_async

            sa_orm = types.ModuleType("sqlalchemy.orm")
            sa_orm.DeclarativeBase = object
            sys.modules["sqlalchemy.orm"] = sa_orm

    if "jose" not in sys.modules:
        try:
            importlib.import_module("jose")
        except ImportError:
            jose_mod = types.ModuleType("jose")
            jose_mod.JWTError = Exception
            jose_mod.jwt = types.SimpleNamespace(decode=lambda *a, **kw: {}, encode=lambda *a, **kw: "tok")
            sys.modules["jose"] = jose_mod

    if "passlib" not in sys.modules:
        try:
            importlib.import_module("passlib")
        except ImportError:
            pl = types.ModuleType("passlib")
            pl_ctx = types.ModuleType("passlib.context")

            class CryptContext:
                def __init__(self, *a, **kw):
                    pass

                def hash(self, v):
                    return f"hashed:{v}"

                def verify(self, p, h):
                    return h == f"hashed:{p}"

            pl_ctx.CryptContext = CryptContext
            sys.modules["passlib"] = pl
            sys.modules["passlib.context"] = pl_ctx

    if "cryptography" not in sys.modules:
        try:
            importlib.import_module("cryptography")
        except ImportError:
            cr = types.ModuleType("cryptography")
            cr_f = types.ModuleType("cryptography.fernet")

            class Fernet:
                def __init__(self, key):
                    self.key = key

                def encrypt(self, data: bytes) -> bytes:
                    return data

                def decrypt(self, data: bytes) -> bytes:
                    return data

            cr_f.Fernet = Fernet
            sys.modules["cryptography"] = cr
            sys.modules["cryptography.fernet"] = cr_f

    if "httpx" not in sys.modules:
        try:
            importlib.import_module("httpx")
        except ImportError:
            hx = types.ModuleType("httpx")
            hx.AsyncClient = object
            sys.modules["httpx"] = hx

    if "asyncpg" not in sys.modules:
        try:
            importlib.import_module("asyncpg")
        except ImportError:
            apg = types.ModuleType("asyncpg")
            apg.connect = AsyncMock()
            sys.modules["asyncpg"] = apg

    if "pydantic_settings" not in sys.modules:
        try:
            importlib.import_module("pydantic_settings")
        except ImportError:
            ps = types.ModuleType("pydantic_settings")

            class BaseSettings:
                def __init__(self, **kwargs):
                    for k, v in kwargs.items():
                        setattr(self, k, v)

            ps.BaseSettings = BaseSettings
            ps.SettingsConfigDict = dict
            sys.modules["pydantic_settings"] = ps

    if "redis" not in sys.modules:
        try:
            importlib.import_module("redis")
        except ImportError:
            r_mod = types.ModuleType("redis")
            r_async = types.ModuleType("redis.asyncio")

            class Redis:
                @classmethod
                def from_url(cls, *a, **kw):
                    return cls()

            r_async.Redis = Redis
            sys.modules["redis"] = r_mod
            sys.modules["redis.asyncio"] = r_async


_install_optional_stubs()


def _make_mapping_result(rows: list[dict] | None = None, first_row: dict | None = None, scalar_val=None):
    res = MagicMock()
    mappings_mock = MagicMock()
    mappings_mock.all.return_value = rows if rows is not None else ([] if first_row is None else [first_row])
    mappings_mock.first.return_value = first_row if first_row is not None else (rows[0] if rows else None)
    mappings_mock.one_or_none.return_value = first_row if first_row is not None else (rows[0] if rows else None)
    res.mappings.return_value = mappings_mock
    res.scalar_one.return_value = scalar_val
    res.scalar_one_or_none.return_value = scalar_val
    res.first.return_value = first_row
    res.fetchall.return_value = []
    return res


# ------------------------------------------------------------------
# 1. Schema vs. Runtime SQL Contract & Security Guard Tests
# ------------------------------------------------------------------
class TestSchemaAndSecurityContracts(unittest.TestCase):
    def test_migration_0004_defines_double_entry_triggers_and_subledgers(self) -> None:
        mig_path = BACKEND_ROOT / "alembic_tenant/versions/0004_accounting_remediation_and_subledgers.py"
        self.assertTrue(mig_path.is_file(), "Migration 0004 must exist")
        src = mig_path.read_text(encoding="utf-8")

        for required_symbol in [
            'revision: str = "0004_accounting_remediation"',
            'down_revision: str | None = "0003_equity_budget_fx_and_stages"',
            "allow_posting",
            "2150",
            "2010",
            "1590",
            "5050",
            "5450",
            "5500",
            "trg_gl_entry_balanced",
            "DEFERRABLE INITIALLY DEFERRED",
            "trg_prevent_posted_je_mutation",
            "trg_prevent_posted_jl_mutation",
            "chk_approval_maker_checker",
            "CREATE TABLE IF NOT EXISTS fiscal_periods",
            "CREATE TABLE IF NOT EXISTS vendors",
            "CREATE TABLE IF NOT EXISTS purchase_orders",
            "CREATE TABLE IF NOT EXISTS goods_received_notes",
            "CREATE TABLE IF NOT EXISTS ap_invoices",
            "CREATE TABLE IF NOT EXISTS ap_payments",
            "CREATE TABLE IF NOT EXISTS fixed_assets",
            "CREATE TABLE IF NOT EXISTS asset_depreciation_entries",
            "unit_cost",
        ]:
            self.assertIn(required_symbol, src, f"Migration 0004 missing {required_symbol}")

    def test_runtime_sql_eliminates_all_audit_schema_drift_defects(self) -> None:
        gl_src = (BACKEND_ROOT / "app/modules/finance/gl_service.py").read_text(encoding="utf-8")
        fin_src = (BACKEND_ROOT / "app/modules/finance/router.py").read_text(encoding="utf-8")
        sync_src = (BACKEND_ROOT / "app/modules/sync/cloud_sync_router.py").read_text(encoding="utf-8")
        tenancy_src = (BACKEND_ROOT / "app/core/tenancy.py").read_text(encoding="utf-8")
        edge_src = (BACKEND_ROOT / "edge_agent.py").read_text(encoding="utf-8")
        import_src = (BACKEND_ROOT / "scripts/import_budget_xlsx.py").read_text(encoding="utf-8")

        # No broken columns anywhere in remediated runtime SQL
        self.assertNotIn("g.phone ", fin_src)
        self.assertIn("phone_whatsapp", fin_src)
        self.assertNotRegex(gl_src, r"academic_years[\s\S]{0,120}\bis_active\b")
        self.assertIn("ORDER BY is_current DESC", gl_src)
        self.assertNotIn("SET stock_qty", sync_src)
        self.assertIn("quantity_on_hand", sync_src)
        self.assertIn("validate_invoice_transition", sync_src)
        self.assertIn('"PARTIALLY_PAID"', sync_src)

        # PgBouncer prepared-statement cache disabled
        self.assertIn('"statement_cache_size": 0', tenancy_src)
        self.assertIn('"statement_cache_size": 0', edge_src)

        # Hardcoded weak passwords removed from tenancy & edge_agent
        self.assertNotIn("changeme", tenancy_src)
        self.assertNotIn("changeme", edge_src)
        self.assertNotIn("CHANGE_ME_32_BYTE_FERNET_KEY", tenancy_src)

        # Revenue budget cost_class uses REVENUE (not OPEX) and posts opening GL entries
        self.assertIn('"REVENUE"', import_src)
        self.assertIn("OPEN-EQ-2026-2027", import_src)
        self.assertIn("OPEN-CUST-2026-2027", import_src)

    def test_campus_abac_uuid_vs_string_normalization(self) -> None:
        from fastapi import HTTPException
        from app.core.security import AuthenticatedUser, assert_campus_access

        campus_uuid = uuid4()
        other_uuid = uuid4()
        user = AuthenticatedUser(
            user_id=str(uuid4()),
            tenant_id=str(uuid4()),
            username="accountant1",
            email="acct@future-academy.ye",
            phone=None,
            full_name_en="Campus Accountant",
            full_name_ar="محاسب الفرع",
            preferred_locale="ar",
            roles=["ACCOUNTANT"],
            campus_ids=[str(campus_uuid)],
            has_all_campus_access=False,
            permissions=["finance.invoices.write"],
            token_jti=str(uuid4()),
        )

        # Must allow matching UUID object against string campus_id (AUD-CRIT-09)
        assert_campus_access(user, campus_uuid)
        assert_campus_access(user, str(campus_uuid).upper())

        # Must still reject a different campus UUID
        with self.assertRaises(HTTPException) as ctx:
            assert_campus_access(user, other_uuid)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_frontend_api_contracts_remediated(self) -> None:
        dash_src = (REPO_ROOT / "frontend/src/components/dashboard/SchoolAdminDashboard.tsx").read_text(encoding="utf-8")
        hub_src = (REPO_ROOT / "frontend/src/components/dashboard/FinanceTuitionHub.tsx").read_text(encoding="utf-8")
        portal_src = (REPO_ROOT / "frontend/src/components/portal/ParentStudentPortal.tsx").read_text(encoding="utf-8")

        self.assertIn("FinanceTuitionHub", dash_src)
        self.assertIn('decision: "APPROVE" | "REJECT"', hub_src)
        self.assertIn("/api/v1/finance/receipts/${receiptId}/verify", hub_src)
        self.assertIn("/api/v1/finance/custodian-clearing/", dash_src)
        self.assertNotIn("• GET /api/v1/finance/reports/budget-vs-actual", dash_src)

        self.assertIn("/api/v1/finance/tuition/portal/bank-transfer", portal_src)
        self.assertIn("external_reference", portal_src)
        self.assertIn('"Idempotency-Key"', portal_src)


# ------------------------------------------------------------------
# 2. GL Engine, Payroll, Inventory & Financial Reporting Tests
# ------------------------------------------------------------------
class TestGLEngineAndReporting(unittest.IsolatedAsyncioTestCase):
    def test_gl_2150_and_2200_are_distinct_accounts(self) -> None:
        from app.modules.finance import gl_service as gl

        self.assertEqual(gl.ACCOUNT_SALARIES_PAYABLE, "2150")
        self.assertEqual(gl.ACCOUNT_TAXES_ZAKAT_PAYABLE, "2200")
        self.assertNotEqual(gl.ACCOUNT_SALARIES_PAYABLE, gl.ACCOUNT_TAXES_ZAKAT_PAYABLE)
        self.assertEqual(gl.ACCOUNT_COGS, "5050")
        self.assertEqual(gl.ACCOUNT_ACCOUNTS_PAYABLE, "2010")
        self.assertEqual(gl.ACCOUNT_FX_LOSS, "5450")
        self.assertEqual(gl.ACCOUNT_DEPRECIATION_EXPENSE, "5500")
        self.assertEqual(gl.ACCOUNT_ACCUMULATED_DEPRECIATION, "1590")

    async def test_post_journal_entry_rejects_locked_fiscal_period(self) -> None:
        from fastapi import HTTPException
        from app.modules.finance import gl_service as gl

        mock_db = MagicMock()
        mock_db.execute = AsyncMock(
            return_value=_make_mapping_result(
                first_row={"period_code": "2026-09", "status": "LOCKED"}
            )
        )

        with self.assertRaises(HTTPException) as ctx:
            await gl.post_journal_entry(
                mock_db,
                campus_id=uuid4(),
                entry_date=date(2026, 9, 15),
                description="Late adjustment into locked period",
                reference_type="MANUAL",
                reference_id=uuid4(),
                created_by=uuid4(),
                lines=[
                    gl.JournalLineInput("1101", debit=Decimal("100.00")),
                    gl.JournalLineInput("4100", credit=Decimal("100.00")),
                ],
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("LOCKED", str(ctx.exception.detail))

    async def test_post_journal_entry_rejects_non_postable_header_account(self) -> None:
        from fastapi import HTTPException
        from app.modules.finance import gl_service as gl

        mock_db = MagicMock()
        mock_db.execute = AsyncMock(
            side_effect=[
                _make_mapping_result(
                    first_row={"period_code": "2026-10", "status": "OPEN"}
                ),
                _make_mapping_result(
                    rows=[
                        {"id": uuid4(), "code": "1000", "allow_posting": False},
                        {"id": uuid4(), "code": "4100", "allow_posting": True},
                    ]
                ),
            ]
        )

        with self.assertRaises(HTTPException) as ctx:
            await gl.post_journal_entry(
                mock_db,
                campus_id=uuid4(),
                entry_date=date(2026, 10, 1),
                description="Attempt to post directly to header 1000",
                reference_type="MANUAL",
                reference_id=uuid4(),
                created_by=uuid4(),
                lines=[
                    gl.JournalLineInput("1000", debit=Decimal("250.00")),
                    gl.JournalLineInput("4100", credit=Decimal("250.00")),
                ],
            )
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertIn("1000", str(ctx.exception.detail))

    async def test_gross_to_net_payroll_posting_and_disbursement(self) -> None:
        from app.modules.finance import gl_service as gl

        captured_calls: list[dict] = []

        async def _fake_post(db, **kwargs):
            captured_calls.append(kwargs)
            return {"journal_entry_id": str(uuid4())}

        with patch.object(gl, "post_journal_entry", side_effect=_fake_post):
            await gl.post_payroll_journal(
                MagicMock(),
                campus_id=uuid4(),
                payroll_run_id=uuid4(),
                period_month=date(2026, 10, 31),
                total_gross=Decimal("1000000.00"),
                total_deductions=Decimal("120000.00"),
                total_net=Decimal("880000.00"),
                created_by=uuid4(),
                disburse_immediately=False,
            )
            await gl.post_payroll_disbursement_journal(
                MagicMock(),
                campus_id=uuid4(),
                payroll_run_id=uuid4(),
                disbursement_date=date(2026, 11, 2),
                total_net=Decimal("880000.00"),
                created_by=uuid4(),
                payment_method="BANK_TRANSFER",
            )

        self.assertEqual(len(captured_calls), 2)
        accrual_lines = captured_calls[0]["lines"]
        self.assertEqual(sum(l.debit for l in accrual_lines), Decimal("1000000.00"))
        self.assertEqual(sum(l.credit for l in accrual_lines), Decimal("1000000.00"))
        codes = {l.account_code: (l.debit, l.credit) for l in accrual_lines}
        self.assertEqual(codes["5200"], (Decimal("1000000.00"), Decimal("0.00")))
        self.assertEqual(codes["2200"], (Decimal("0.00"), Decimal("120000.00")))
        self.assertEqual(codes["2150"], (Decimal("0.00"), Decimal("880000.00")))

        disb_lines = captured_calls[1]["lines"]
        disb_codes = {l.account_code: (l.debit, l.credit) for l in disb_lines}
        self.assertEqual(disb_codes["2150"], (Decimal("880000.00"), Decimal("0.00")))
        self.assertEqual(disb_codes["1102"], (Decimal("0.00"), Decimal("880000.00")))

    async def test_inventory_sale_posts_revenue_and_cogs_and_stock_in_posts_ap(self) -> None:
        from app.modules.finance import gl_service as gl

        captured: list[dict] = []

        async def _fake_post(db, **kwargs):
            captured.append(kwargs)
            return {"journal_entry_id": str(uuid4())}

        with patch.object(gl, "post_journal_entry", side_effect=_fake_post):
            await gl.post_inventory_sale_journal(
                MagicMock(),
                campus_id=uuid4(),
                transaction_id=uuid4(),
                entry_date=date(2026, 10, 5),
                item_sku="BOOK-MATH-G6",
                sale_amount=Decimal("5000.00"),
                created_by=uuid4(),
                cost_of_goods_sold=Decimal("3200.00"),
            )
            await gl.post_inventory_stock_in_journal(
                MagicMock(),
                campus_id=uuid4(),
                transaction_id=uuid4(),
                entry_date=date(2026, 10, 4),
                item_sku="BOOK-MATH-G6",
                total_cost=Decimal("32000.00"),
                created_by=uuid4(),
                credit_account_code="2010",
            )

        sale_lines = captured[0]["lines"]
        self.assertEqual(len(sale_lines), 4)
        self.assertEqual(sum(l.debit for l in sale_lines), Decimal("8200.00"))
        self.assertEqual(sum(l.credit for l in sale_lines), Decimal("8200.00"))
        sale_map = {l.account_code: (l.debit, l.credit) for l in sale_lines}
        self.assertEqual(sale_map["1101"], (Decimal("5000.00"), Decimal("0.00")))
        self.assertEqual(sale_map["4300"], (Decimal("0.00"), Decimal("5000.00")))
        self.assertEqual(sale_map["5050"], (Decimal("3200.00"), Decimal("0.00")))
        self.assertEqual(sale_map["1300"], (Decimal("0.00"), Decimal("3200.00")))

        stock_in_map = {l.account_code: (l.debit, l.credit) for l in captured[1]["lines"]}
        self.assertEqual(stock_in_map["1300"], (Decimal("32000.00"), Decimal("0.00")))
        self.assertEqual(stock_in_map["2010"], (Decimal("0.00"), Decimal("32000.00")))

    async def test_trial_balance_uses_inner_join_and_base_currency_amount(self) -> None:
        from app.modules.finance import gl_service as gl

        executed_sql: list[str] = []

        async def _exec(stmt, params=None):
            executed_sql.append(str(stmt))
            return _make_mapping_result(
                rows=[
                    {
                        "code": "1101",
                        "name_en": "Main Cash",
                        "name_ar": "الصندوق",
                        "account_type": "ASSET",
                        "total_debit": Decimal("530000.00"),
                        "total_credit": Decimal("0.00"),
                    },
                    {
                        "code": "4100",
                        "name_en": "Tuition Revenue",
                        "name_ar": "إيرادات الرسوم",
                        "account_type": "REVENUE",
                        "total_debit": Decimal("0.00"),
                        "total_credit": Decimal("530000.00"),
                    },
                ]
            )

        mock_db = MagicMock()
        mock_db.execute = AsyncMock(side_effect=_exec)
        tb = await gl.compute_trial_balance(mock_db, as_of_date=date(2026, 12, 31))

        self.assertTrue(tb["is_balanced"])
        self.assertEqual(tb["total_debit"], 530000.0)
        self.assertEqual(tb["total_credit"], 530000.0)
        self.assertIn("INNER JOIN journal_entries", executed_sql[0])
        self.assertIn("base_currency_amount", executed_sql[0])

    async def test_budget_vs_actual_prevents_sibling_gl_double_counting(self) -> None:
        from app.modules.finance import gl_service as gl

        mock_db = MagicMock()
        mock_db.execute = AsyncMock(
            side_effect=[
                _make_mapping_result(
                    first_row={
                        "id": uuid4(),
                        "code": "2026-2027",
                        "name": "2026-2027",
                        "start_date": date(2026, 9, 1),
                        "end_date": date(2027, 8, 31),
                    }
                ),
                _make_mapping_result(scalar_val=Decimal("530.000000")),
                _make_mapping_result(
                    rows=[
                        {
                            "gl_code": "5200",
                            "category": "TEACHERS_SALARIES",
                            "cost_class": "OPEX",
                            "period_half": "H1",
                            "planned_yer": Decimal("3000000.00"),
                        },
                        {
                            "gl_code": "5200",
                            "category": "ADMIN_SALARIES",
                            "cost_class": "OPEX",
                            "period_half": "H1",
                            "planned_yer": Decimal("1000000.00"),
                        },
                    ]
                ),
                _make_mapping_result(
                    rows=[
                        {
                            "gl_code": "5200",
                            "account_type": "EXPENSE",
                            "period_half": "H1",
                            "total_debit": Decimal("2000000.00"),
                            "total_credit": Decimal("0.00"),
                        }
                    ]
                ),
            ]
        )

        report = await gl.compute_budget_vs_actual(mock_db)
        # Actual across both 5200 rows must sum to 2,000,000 (1,500,000 + 500,000), NOT 4,000,000!
        self.assertEqual(report["periods"]["annual"]["opex_actual_yer"], 2000000.0)
        by_cat = {r["category"]: r["annual"]["actual_yer"] for r in report["lines"]}
        self.assertEqual(by_cat["TEACHERS_SALARIES"], 1500000.0)
        self.assertEqual(by_cat["ADMIN_SALARIES"], 500000.0)

    async def test_balance_sheet_and_ar_aging_contracts(self) -> None:
        from app.modules.finance import gl_service as gl

        mock_db = MagicMock()
        mock_db.execute = AsyncMock(
            return_value=_make_mapping_result(
                rows=[
                    {"code": "1101", "name_en": "Cash", "name_ar": "الصندوق", "account_type": "ASSET", "total_debit": Decimal("1500000.00"), "total_credit": Decimal("0.00")},
                    {"code": "2010", "name_en": "AP", "name_ar": "الدائنون", "account_type": "LIABILITY", "total_debit": Decimal("0.00"), "total_credit": Decimal("300000.00")},
                    {"code": "3100", "name_en": "Capital", "name_ar": "رأس المال", "account_type": "EQUITY", "total_debit": Decimal("0.00"), "total_credit": Decimal("1000000.00")},
                    {"code": "4100", "name_en": "Tuition", "name_ar": "الرسوم", "account_type": "REVENUE", "total_debit": Decimal("0.00"), "total_credit": Decimal("250000.00")},
                    {"code": "5200", "name_en": "Salaries", "name_ar": "الرواتب", "account_type": "EXPENSE", "total_debit": Decimal("50000.00"), "total_credit": Decimal("0.00")},
                ]
            )
        )
        bs = await gl.compute_balance_sheet(mock_db, as_of_date=date(2026, 12, 31))
        self.assertTrue(bs["is_balanced"])
        self.assertEqual(bs["total_assets"], 1500000.0)
        self.assertEqual(bs["current_period_net_surplus"], 200000.0)
        self.assertEqual(bs["total_liabilities_and_equity"], 1500000.0)

        ar_db = MagicMock()
        ar_db.execute = AsyncMock(
            return_value=_make_mapping_result(
                rows=[
                    {"id": uuid4(), "invoice_no": "INV-1", "student_id": uuid4(), "full_name_en": "Omar", "full_name_ar": "عمر", "funding_source": "PARENT", "due_date": date(2027, 1, 15), "open_amount": Decimal("400.00"), "currency_code": "YER", "fx_rate_used": Decimal("1.000000")},
                    {"id": uuid4(), "invoice_no": "INV-2", "student_id": uuid4(), "full_name_en": "Sara", "full_name_ar": "سارة", "funding_source": "PARENT", "due_date": date(2026, 9, 1), "open_amount": Decimal("600.00"), "currency_code": "YER", "fx_rate_used": Decimal("1.000000")},
                ]
            )
        )
        aging = await gl.compute_ar_aging(ar_db, as_of_date=date(2026, 12, 31))
        self.assertEqual(aging["total_receivable"], 1000.0)
        self.assertEqual(aging["buckets"]["current"], 400.0)
        self.assertEqual(aging["buckets"]["days_90_plus"], 600.0)


# ------------------------------------------------------------------
# 3. AP 3-Way Match & Fixed Asset IAS 16 Pure Domain Tests
# ------------------------------------------------------------------
class TestSubledgerDomainLogic(unittest.TestCase):
    def test_ap_three_way_match_rules(self) -> None:
        from app.modules.finance.subledgers_router import validate_three_way_match

        ok = validate_three_way_match(
            po_total=Decimal("100000.00"),
            grn_received_value=Decimal("100000.00"),
            invoice_subtotal=Decimal("100500.00"),  # within 1% tolerance
        )
        self.assertTrue(ok["matched"])

        fail_zero_grn = validate_three_way_match(
            po_total=Decimal("100000.00"),
            grn_received_value=Decimal("0.00"),
            invoice_subtotal=Decimal("50000.00"),
        )
        self.assertFalse(fail_zero_grn["matched"])

        fail_over_grn = validate_three_way_match(
            po_total=Decimal("100000.00"),
            grn_received_value=Decimal("60000.00"),
            invoice_subtotal=Decimal("70000.00"),
        )
        self.assertFalse(fail_over_grn["matched"])

        fail_over_po = validate_three_way_match(
            po_total=Decimal("80000.00"),
            grn_received_value=Decimal("90000.00"),
            invoice_subtotal=Decimal("85000.00"),
        )
        self.assertFalse(fail_over_po["matched"])

    def test_fixed_asset_monthly_depreciation_and_disposal(self) -> None:
        from app.modules.finance.subledgers_router import (
            compute_asset_disposal_gain_loss,
            compute_monthly_depreciation,
        )

        # Normal month: (1,200,000 - 120,000) / 36 = 30,000/month
        m1 = compute_monthly_depreciation(
            acquisition_cost=Decimal("1200000.00"),
            residual_value=Decimal("120000.00"),
            useful_life_months=36,
            accumulated_depreciation=Decimal("0.00"),
        )
        self.assertEqual(m1, Decimal("30000.00"))

        # Final month capped at remaining depreciable base (10,000 left)
        final_m = compute_monthly_depreciation(
            acquisition_cost=Decimal("1200000.00"),
            residual_value=Decimal("120000.00"),
            useful_life_months=36,
            accumulated_depreciation=Decimal("1070000.00"),
        )
        self.assertEqual(final_m, Decimal("10000.00"))

        # Fully depreciated -> 0
        done_m = compute_monthly_depreciation(
            acquisition_cost=Decimal("1200000.00"),
            residual_value=Decimal("120000.00"),
            useful_life_months=36,
            accumulated_depreciation=Decimal("1080000.00"),
        )
        self.assertEqual(done_m, Decimal("0.00"))

        # Disposal gain: NBV = 1,200,000 - 800,000 = 400,000; proceeds = 550,000 => gain 150,000
        gain_res = compute_asset_disposal_gain_loss(
            acquisition_cost=Decimal("1200000.00"),
            accumulated_depreciation=Decimal("800000.00"),
            disposal_proceeds=Decimal("550000.00"),
        )
        self.assertEqual(gain_res["net_book_value"], Decimal("400000.00"))
        self.assertEqual(gain_res["gain"], Decimal("150000.00"))
        self.assertEqual(gain_res["loss"], Decimal("0.00"))

        # Disposal loss: NBV = 400,000; proceeds = 250,000 => loss 150,000
        loss_res = compute_asset_disposal_gain_loss(
            acquisition_cost=Decimal("1200000.00"),
            accumulated_depreciation=Decimal("800000.00"),
            disposal_proceeds=Decimal("250000.00"),
        )
        self.assertEqual(loss_res["gain"], Decimal("0.00"))
        self.assertEqual(loss_res["loss"], Decimal("150000.00"))


# ------------------------------------------------------------------
# 4. Campus Edge Sync Cloud & Local Pull-Apply Tests
# ------------------------------------------------------------------
class TestEdgeSyncRemediation(unittest.IsolatedAsyncioTestCase):
    async def test_cloud_sync_payment_receipt_rejects_overpayment_and_propagates_fx(self) -> None:
        from datetime import datetime, timezone
        from app.modules.sync import cloud_sync_router as sync_mod

        inv_id = uuid4()
        student_id = uuid4()
        campus_id = uuid4()
        ev_over = sync_mod.EdgeOutboxEvent(
            event_id=uuid4(),
            seq_no=1,
            entity_table="payment_receipts",
            entity_id=uuid4(),
            operation="INSERT",
            timestamp=datetime(2026, 10, 15, 9, 0, tzinfo=timezone.utc),
            payload={
                "invoice_id": str(inv_id),
                "amount": "500.00",
                "currency_code": "USD",
                "fx_rate_used": "530.00",
                "payment_method": "CASH",
                "receipt_no": "EDGE1-RCP-001",
            },
        )

        # Overpayment case: remaining balance is only 200.00
        db_over = MagicMock()
        db_over.execute = AsyncMock(
            return_value=_make_mapping_result(
                first_row={
                    "id": inv_id,
                    "campus_id": campus_id,
                    "student_id": student_id,
                    "net_amount": Decimal("500.00"),
                    "paid_amount": Decimal("300.00"),
                    "funding_source": "PARENT",
                    "currency_code": "USD",
                }
            )
        )
        with self.assertRaises(ValueError) as ctx:
            await sync_mod._apply_payment_receipt(db_over, ev_over)
        self.assertIn("Overpayment rejected", str(ctx.exception))

        # Valid partial payment in USD @ 530.00 YER/USD
        ev_ok = sync_mod.EdgeOutboxEvent(
            event_id=uuid4(),
            seq_no=2,
            entity_table="payment_receipts",
            entity_id=uuid4(),
            operation="INSERT",
            timestamp=datetime(2026, 10, 15, 9, 5, tzinfo=timezone.utc),
            payload={
                "invoice_id": str(inv_id),
                "amount": "100.00",
                "currency_code": "USD",
                "fx_rate_used": "530.00",
                "payment_method": "CASH",
                "receipt_no": "EDGE1-RCP-002",
            },
        )
        db_ok = MagicMock()
        db_ok.execute = AsyncMock(
            side_effect=[
                _make_mapping_result(
                    first_row={
                        "id": inv_id,
                        "campus_id": campus_id,
                        "student_id": student_id,
                        "net_amount": Decimal("500.00"),
                        "paid_amount": Decimal("100.00"),
                        "funding_source": "PARENT",
                        "currency_code": "USD",
                    }
                ),
                _make_mapping_result(
                    first_row={"id": ev_ok.entity_id, "receipt_no": "EDGE1-RCP-002"}
                ),  # INSERT payment_receipts RETURNING id, receipt_no
                _make_mapping_result(),  # UPDATE student_invoices
            ]
        )
        with patch.object(sync_mod, "post_receipt_journal", new_callable=AsyncMock) as mock_gl:
            conflict = await sync_mod._apply_payment_receipt(db_ok, ev_ok)
            self.assertIsNone(conflict)
            mock_gl.assert_awaited_once()
            _, gl_kwargs = mock_gl.call_args
            self.assertEqual(gl_kwargs["currency_code"], "USD")
            self.assertEqual(gl_kwargs["fx_rate_used"], Decimal("530.000000"))

    async def test_edge_agent_applies_pulled_cloud_receipt_and_skips_duplicates(self) -> None:
        import edge_agent

        ev_id = str(uuid4())
        rcp_id = str(uuid4())
        inv_id = str(uuid4())
        stu_id = str(uuid4())
        server_events = [
            {
                "event_id": ev_id,
                "entity_table": "payment_receipts",
                "entity_id": rcp_id,
                "origin_node_id": "CLOUD",
                "payload": {
                    "receipt_no": "CLD-RCP-010",
                    "invoice_id": inv_id,
                    "student_id": stu_id,
                    "amount": 250.0,
                    "payment_method": "ONLINE_GATEWAY",
                    "verification_status": "VERIFIED",
                    "currency_code": "USD",
                    "fx_rate_used": 530.0,
                    "base_currency_amount": 132500.0,
                },
            }
        ]

        # First pull: not yet processed -> inserts receipt, updates invoice, logs processed_sync_events
        db1 = MagicMock()
        db1.execute = AsyncMock(
            side_effect=[
                _make_mapping_result(scalar_val=None),  # not in processed_sync_events
                _make_mapping_result(scalar_val=rcp_id),  # INSERT payment_receipts
                _make_mapping_result(),  # UPDATE student_invoices
                _make_mapping_result(),  # INSERT processed_sync_events
            ]
        )
        applied1 = await edge_agent._apply_cloud_delta_events(db1, server_events)
        self.assertEqual(applied1, 1)
        self.assertEqual(db1.execute.await_count, 4)

        # Replay pull: already in processed_sync_events -> skipped idempotently
        db2 = MagicMock()
        db2.execute = AsyncMock(return_value=_make_mapping_result(scalar_val=1))
        applied2 = await edge_agent._apply_cloud_delta_events(db2, server_events)
        self.assertEqual(applied2, 0)
        self.assertEqual(db2.execute.await_count, 1)


if __name__ == "__main__":
    unittest.main()
