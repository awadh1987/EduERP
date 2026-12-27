"""Real PostgreSQL Integration Tests for Phase A: Unified Branded PDF Engine,
QR Verification Registry, Document Print Branding & Smart Bulk Import/Export Engine (ZERO Mocks).

Spins up an isolated temporary PostgreSQL 16 database via ``POSTGRES_ADMIN_URL``, runs the full
``alembic_tenant`` chain through ``0021_phase_a_docs_and_bulk_jobs``, executes
``seed_tenant_database(...)``, and verifies end-to-end:

  1. Migration 0021 audited tables (`bulk_import_jobs`, `tenant_document_branding`, `document_verifications`).
  2. Smart XLSX template generation with live tenant DB dropdowns (`_Lookups` + `DataValidation`) & UTF-8 BOM CSV.
  3. Magic-byte validation + Dry-run preview with valid + invalid rows -> Error-Only `.xlsx` download.
  4. Atomic `all_or_nothing` rollback vs `skip_errors` commit + upsert (`UPDATE`) + balanced multi-line `journal_entries`.
  5. ZIP bulk photo upload matched by `admission_no` confined strictly to `/media/{tenant_slug}/avatars/`.
  6. Campus ABAC enforcement across preview & scoped export.
  7. Tenant-Branded PDF generation + QR verification (`/verify/{token}`) + Revocation + Platform PDF isolation + Batch PDF/ZIP.
  8. Scoped XLSX / CSV / Branded PDF export across live committed DB records.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg2
from fastapi import HTTPException, UploadFile
from openpyxl import Workbook, load_workbook
from PIL import Image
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

from app.core.security import AuthenticatedUser
from app.core.tenancy import TenantContext
from app.modules.branding.branding_router import (
    DocumentBrandingUpdateRequest,
    get_document_branding_settings,
    preview_sample_branded_pdf,
    update_document_branding_settings,
)
from app.modules.documents import bulk_router as bulk_mod
from app.modules.documents import pdf_engine as pdf_mod
from app.modules.documents.bulk_router import (
    BulkCommitRequest,
    ScopedExportRequest,
    commit_bulk_import_job,
    download_bulk_import_errors_xlsx,
    download_smart_template,
    get_bulk_import_job_status,
    list_bulk_import_jobs,
    list_bulk_modules,
    preview_bulk_import,
    scoped_bulk_export,
)
from app.modules.documents.pdf_engine import render_batch_branded_pdfs, render_branded_pdf
from app.modules.documents.router import public_verify_document_qr, revoke_document_verification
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
    has_all_campus_access: bool = True,
    campus_ids: list[str] | None = None,
    permissions: list[str] | None = None,
) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=str(user_id),
        tenant_id=str(uuid4()),
        username=f"pa_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@phasea.test",
        phone=None,
        full_name_en="Phase A Admin",
        full_name_ar="مدير المرحلة الأولى",
        preferred_locale="ar",
        roles=["SUPER_ADMIN" if has_all_campus_access else "REGISTRAR"],
        campus_ids=campus_ids or [],
        has_all_campus_access=has_all_campus_access,
        permissions=permissions or ["*"],
        token_jti=str(uuid4()),
    )


def _make_request(locale: str = "ar") -> SimpleNamespace:
    return SimpleNamespace(state=SimpleNamespace(locale=locale))


def _make_upload(filename: str, content: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(content))


def _make_png_bytes(color: tuple[int, int, int] = (30, 58, 138)) -> bytes:
    img = Image.new("RGB", (48, 48), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@unittest.skipUnless(
    _admin_sync_url() is not None,
    "POSTGRES_ADMIN_URL not configured; skipping live PostgreSQL Phase A tests.",
)
class TestPhaseADocsAndBulkIntegration(unittest.IsolatedAsyncioTestCase):
    db_name: str = ""
    tenant_db_url: str = ""
    tmp_media_dir: Path
    orig_bulk_media: Path
    orig_pdf_media: Path
    tenant_ctx: TenantContext
    campus_main_id: str
    campus_branch_id: str
    ay_id: str
    admin_user: AuthenticatedUser
    branch_only_user: AuthenticatedUser

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"test_phase_a_{uuid4().hex[:10]}"
        cls.tmp_media_dir = Path(tempfile.mkdtemp(prefix="phase_a_media_"))
        cls.orig_bulk_media = bulk_mod.MEDIA_ROOT
        cls.orig_pdf_media = pdf_mod.MEDIA_ROOT
        bulk_mod.MEDIA_ROOT = cls.tmp_media_dir
        pdf_mod.MEDIA_ROOT = cls.tmp_media_dir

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

        os.environ["MEDIA_ROOT"] = str(cls.tmp_media_dir)
        asyncio.run(
            seed_tenant_database(
                tenant_db_url=cls.tenant_db_url,
                institution_sector="PRIVATE",
                institution_type="K12",
                name_en="Phase A Horizon Academy",
                name_ar="أكاديمية الأفق للمرحلة الأولى",
                tenant_slug="phasea-horizon",
            )
        )

        async def _bootstrap() -> tuple[str, str, str, UUID, UUID]:
            engine = create_async_engine(cls.tenant_db_url, future=True)
            admin_uid = uuid4()
            branch_uid = uuid4()
            async with engine.begin() as c:
                main_cid = (
                    await c.execute(text("SELECT id::text FROM campuses WHERE code = 'MAIN' LIMIT 1"))
                ).scalar_one()
                branch_cid = (
                    await c.execute(
                        text(
                            """
                            INSERT INTO campuses (code, name_en, name_ar, phone)
                            VALUES ('NORTH', 'North Girls Campus', 'فرع الشمال للبنات', '+9671234567')
                            RETURNING id::text
                            """
                        )
                    )
                ).scalar_one()
                ay_id = (
                    await c.execute(text("SELECT id::text FROM academic_years WHERE is_current = TRUE LIMIT 1"))
                ).scalar_one()
                for uid, uname in ((admin_uid, "pa_admin"), (branch_uid, "pa_branch")):
                    await c.execute(
                        text(
                            """
                            INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES (:id, :u, :e, 'hash', :en, 'مسؤول', TRUE)
                            """
                        ),
                        {"id": uid, "u": uname, "e": f"{uname}@phasea.test", "en": uname},
                    )
            await engine.dispose()
            return main_cid, branch_cid, ay_id, admin_uid, branch_uid

        cls.campus_main_id, cls.campus_branch_id, cls.ay_id, admin_uid, branch_uid = asyncio.run(_bootstrap())
        cls.admin_user = _make_user(admin_uid, has_all_campus_access=True)
        cls.branch_only_user = _make_user(
            branch_uid,
            has_all_campus_access=False,
            campus_ids=[cls.campus_branch_id],
            permissions=["admin.import_export.read", "admin.import_export.write"],
        )
        cls.tenant_ctx = TenantContext(
            tenant_id=str(uuid4()),
            slug="phasea-horizon",
            custom_domain=None,
            institution_type="K12",
            institution_sector="PRIVATE",
            status="ACTIVE",
            db_uri=cls.tenant_db_url,
            db_ssl_mode="disable",
            default_locale="ar",
            currency_code="USD",
            enabled_modules={"sis": True, "academics": True, "finance": True, "documents": True},
            branding_config={
                "brand_name_en": "Phase A Horizon Academy",
                "brand_name_ar": "أكاديمية الأفق للمرحلة الأولى",
                "primary_color": "#1E3A8A",
                "secondary_color": "#0D9488",
                "accent_color": "#D97706",
            },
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
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                    (cls.db_name,),
                )
                cur.execute(f'DROP DATABASE IF EXISTS "{cls.db_name}"')
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls) -> None:
        bulk_mod.MEDIA_ROOT = cls.orig_bulk_media
        pdf_mod.MEDIA_ROOT = cls.orig_pdf_media
        shutil.rmtree(cls.tmp_media_dir, ignore_errors=True)
        cls._drop_db()

    def _session_maker(self):
        engine = create_async_engine(self.tenant_db_url, future=True)
        return engine, async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    async def test_01_all_13_modules_and_smart_xlsx_csv_templates(self) -> None:
        modules = await list_bulk_modules(_user=self.admin_user)
        keys = {m["module_key"] for m in modules}
        expected_13 = {
            "students_and_guardians",
            "admissions",
            "hr_staff",
            "academics_structure",
            "attendance",
            "gradebook_marks",
            "coa_accounts",
            "journal_entries",
            "fee_structures",
            "student_tuition_assignments",
            "vendors",
            "library_books",
            "inventory_items",
            "budget_lines",
            "fixed_assets",
        }
        self.assertEqual(keys, expected_13)

        engine, sm = self._session_maker()
        try:
            async with sm() as db:
                # XLSX template with live DB dropdowns
                resp = await download_smart_template(
                    module_key="students_and_guardians",
                    format="xlsx",
                    campus_id=None,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertTrue(resp.body.startswith(b"PK\x03\x04"))
                wb = load_workbook(io.BytesIO(resp.body))
                self.assertIn("Data", wb.sheetnames)
                self.assertIn("_Lookups", wb.sheetnames)
                self.assertEqual(wb["_Lookups"].sheet_state, "hidden")
                ws_data = wb["Data"]
                self.assertGreater(len(ws_data.data_validations.dataValidation), 0)
                # Confirm live campus codes & grade codes exist in _Lookups
                lookup_vals = {
                    str(cell)
                    for row in wb["_Lookups"].iter_rows(values_only=True)
                    for cell in row
                    if cell is not None
                }
                self.assertIn("MAIN", lookup_vals)
                self.assertIn("2026-2027", lookup_vals)
                self.assertIn("G1", lookup_vals)
                # Confirm 2 example rows and zero Al-Noor demo contamination
                self.assertEqual(ws_data.max_row, 3)
                all_text = " ".join(str(v) for row in ws_data.iter_rows(values_only=True) for v in row if v)
                self.assertNotIn("Al-Noor", all_text)
                self.assertNotIn("النور", all_text)

                # UTF-8 BOM CSV template
                csv_resp = await download_smart_template(
                    module_key="fee_structures",
                    format="csv",
                    campus_id=None,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertTrue(csv_resp.body.startswith(b"\xef\xbb\xbf"))
        finally:
            await engine.dispose()

    async def test_02_preview_errors_xlsx_atomic_rollback_and_skip_errors_commit(self) -> None:
        engine, sm = self._session_maker()
        try:
            async with sm() as db:
                # 1. Spoofed XLSX magic bytes must be rejected
                with self.assertRaises(HTTPException) as ctx:
                    await preview_bulk_import(
                        module_key="students_and_guardians",
                        file=_make_upload("spoof.xlsx", b"NOT_A_REAL_ZIP_XLSX"),
                        campus_id=None,
                        academic_year_id=None,
                        tenant=self.tenant_ctx,
                        db=db,
                        user=self.admin_user,
                    )
                self.assertEqual(ctx.exception.status_code, 400)

                # 2. Build real XLSX with 2 valid rows + 1 invalid row
                wb = Workbook()
                ws = wb.active
                ws.title = "Data"
                ws.append([
                    "Admission No * | رقم القيد",
                    "Student Name (EN) * | اسم الطالب (إنجليزي)",
                    "Student Name (AR) * | اسم الطالب (عربي)",
                    "Date of Birth * | تاريخ الميلاد",
                    "Gender * | الجنس",
                    "Campus Code | رمز الفرع",
                    "Academic Year | السنة الدراسية",
                    "Grade Code | رمز الصف",
                    "Guardian Name (EN) | اسم ولي الأمر (إنجليزي)",
                    "Guardian Phone | هاتف ولي الأمر",
                ])
                ws.append(["STD-PA-001", "Omar Zaid", "عمر زيد", "2015-04-10", "MALE", "MAIN", "2026-2027", "G1", "Zaid Mansour", "+967771001001"])
                ws.append(["STD-PA-002", "Sara Hadi", "سارة هادي", "2016-06-15", "FEMALE", "MAIN", "2026-2027", "G2", "Hadi Noman", "+967771001002"])
                ws.append(["STD-PA-BAD", "Broken Student", "طالب خطأ", "not-a-date", "INVALID_GENDER", "NONEXISTENT_CAMPUS", "2026-2027", "G999", "", ""])
                buf = io.BytesIO()
                wb.save(buf)

                preview = await preview_bulk_import(
                    module_key="students_and_guardians",
                    file=_make_upload("students_batch.xlsx", buf.getvalue()),
                    campus_id=self.campus_main_id,
                    academic_year_id=self.ay_id,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(preview["status"], "PREVIEWED")
                self.assertEqual(preview["total_rows"], 3)
                self.assertEqual(preview["valid_rows"], 2)
                self.assertEqual(preview["error_rows"], 1)
                self.assertEqual(preview["create_count"], 2)
                self.assertTrue(preview["error_report_available"])
                job_id = preview["job_id"]

                # 3. Download Error-Only .xlsx and confirm it contains ONLY the 1 invalid row
                err_resp = await download_bulk_import_errors_xlsx(
                    job_id=job_id,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertTrue(err_resp.body.startswith(b"PK\x03\x04"))
                err_wb = load_workbook(io.BytesIO(err_resp.body))
                err_ws = err_wb["Errors"]
                self.assertEqual(err_ws.max_row, 2)  # Header + 1 error row
                self.assertEqual(err_ws.cell(row=2, column=1).value, 3)

                # 4. Atomic all_or_nothing commit must ROLL BACK cleanly
                rb = await commit_bulk_import_job(
                    job_id=job_id,
                    payload=BulkCommitRequest(mode="all_or_nothing", force_sync=True),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(rb["status"], "ROLLED_BACK")
                self.assertEqual(rb["created_count"], 0)
                cnt = (await db.execute(text("SELECT COUNT(*) FROM students WHERE admission_no LIKE 'STD-PA-%'"))).scalar_one()
                self.assertEqual(cnt, 0)

                # 5. Re-preview and commit with skip_errors -> 2 students + guardians created!
                preview2 = await preview_bulk_import(
                    module_key="students_and_guardians",
                    file=_make_upload("students_batch2.xlsx", buf.getvalue()),
                    campus_id=self.campus_main_id,
                    academic_year_id=self.ay_id,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                commit2 = await commit_bulk_import_job(
                    job_id=preview2["job_id"],
                    payload=BulkCommitRequest(mode="skip_errors", force_sync=True),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(commit2["status"], "COMPLETED")
                self.assertEqual(commit2["created_count"], 2)
                self.assertEqual(commit2["updated_count"], 0)

                # 6. Verify upsert classifies existing student as UPDATE and updates name
                update_json = json.dumps([
                    {
                        "admission_no": "STD-PA-001",
                        "full_name_en": "Omar Zaid Updated",
                        "full_name_ar": "عمر زيد المحدث",
                        "date_of_birth": "2015-04-10",
                        "gender": "MALE",
                        "campus_code": "MAIN",
                    }
                ]).encode("utf-8")
                prev_upd = await preview_bulk_import(
                    module_key="students_and_guardians",
                    file=_make_upload("update_one.json", update_json),
                    campus_id=self.campus_main_id,
                    academic_year_id=self.ay_id,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(prev_upd["update_count"], 1)
                self.assertEqual(prev_upd["rows"][0]["status"], "UPDATE")
                com_upd = await commit_bulk_import_job(
                    job_id=prev_upd["job_id"],
                    payload=BulkCommitRequest(mode="all_or_nothing", force_sync=True),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(com_upd["updated_count"], 1)
                new_name = (
                    await db.execute(text("SELECT full_name_en FROM students WHERE admission_no = 'STD-PA-001'"))
                ).scalar_one()
                self.assertEqual(new_name, "Omar Zaid Updated")

                # 7. Check job polling & history endpoints
                job_status = await get_bulk_import_job_status(job_id=prev_upd["job_id"], db=db, user=self.admin_user)
                self.assertEqual(job_status["status"], "COMPLETED")
                hist = await list_bulk_import_jobs(module_key="students_and_guardians", limit=10, db=db, user=self.admin_user)
                self.assertGreaterEqual(len(hist), 3)
        finally:
            await engine.dispose()

    async def test_03_balanced_journals_zip_photos_and_campus_abac(self) -> None:
        engine, sm = self._session_maker()
        try:
            async with sm() as db:
                # 1. Unbalanced journal entry must be rejected during preview
                unbalanced_csv = (
                    "entry_ref,campus_code,entry_date,description,account_code,debit,credit,currency_code\n"
                    "JV-UNBAL-1,MAIN,2026-10-12,Unbalanced test,5300,300.00,0,USD\n"
                    "JV-UNBAL-1,MAIN,2026-10-12,Unbalanced test,1104,0,250.00,USD\n"
                ).encode("utf-8")
                prev_unbal = await preview_bulk_import(
                    module_key="journal_entries",
                    file=_make_upload("unbalanced.csv", unbalanced_csv),
                    campus_id=self.campus_main_id,
                    academic_year_id=None,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(prev_unbal["error_rows"], 2)

                # 2. Balanced multi-line journal entry commits cleanly into journal_entries + journal_lines
                balanced_csv = (
                    "entry_ref,campus_code,entry_date,description,account_code,debit,credit,currency_code\n"
                    "JV-BAL-1,MAIN,2026-10-12,Lab consumables purchase,5300,175.50,0,USD\n"
                    "JV-BAL-1,MAIN,2026-10-12,Lab consumables purchase,1104,0,175.50,USD\n"
                ).encode("utf-8")
                prev_bal = await preview_bulk_import(
                    module_key="journal_entries",
                    file=_make_upload("balanced.csv", balanced_csv),
                    campus_id=self.campus_main_id,
                    academic_year_id=None,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(prev_bal["error_rows"], 0)
                com_bal = await commit_bulk_import_job(
                    job_id=prev_bal["job_id"],
                    payload=BulkCommitRequest(mode="all_or_nothing", force_sync=True),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(com_bal["status"], "COMPLETED")
                self.assertEqual(com_bal["created_count"], 1)

                # 3. Bulk ZIP student photos matched by admission_no
                zbuf = io.BytesIO()
                with zipfile.ZipFile(zbuf, "w") as zf:
                    zf.writestr("STD-PA-001.png", _make_png_bytes())
                    zf.writestr("UNKNOWN-999.png", _make_png_bytes())
                prev_zip = await preview_bulk_import(
                    module_key="students_and_guardians",
                    file=_make_upload("student_photos.zip", zbuf.getvalue()),
                    campus_id=self.campus_main_id,
                    academic_year_id=None,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(prev_zip["valid_rows"], 1)
                self.assertEqual(prev_zip["error_rows"], 1)
                com_zip = await commit_bulk_import_job(
                    job_id=prev_zip["job_id"],
                    payload=BulkCommitRequest(mode="skip_errors", force_sync=True),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(com_zip["updated_count"], 1)
                photo_url = (
                    await db.execute(text("SELECT photo_url FROM students WHERE admission_no = 'STD-PA-001'"))
                ).scalar_one()
                self.assertTrue(photo_url.startswith("/media/phasea-horizon/avatars/"))

                # 4. Campus ABAC: branch-only user cannot export MAIN campus
                with self.assertRaises(HTTPException) as abac_ctx:
                    await scoped_bulk_export(
                        module_key="students_and_guardians",
                        payload=ScopedExportRequest(format="XLSX", campus_id=self.campus_main_id),
                        request=_make_request("ar"),
                        tenant=self.tenant_ctx,
                        db=db,
                        user=self.branch_only_user,
                    )
                self.assertEqual(abac_ctx.exception.status_code, 403)
        finally:
            await engine.dispose()

    async def test_04_branded_pdf_qr_verification_platform_isolation_batch_and_scoped_exports(self) -> None:
        engine, sm = self._session_maker()
        try:
            async with sm() as db:
                # 1. Configure Document & Print Branding
                upd = await update_document_branding_settings(
                    payload=DocumentBrandingUpdateRequest(
                        principal_title_en="Academy Principal",
                        principal_title_ar="مدير الأكاديمية",
                        accountant_title_en="Finance Director",
                        accountant_title_ar="المدير المالي",
                        footer_note_en="Official Document — Phase A Horizon Academy",
                        footer_note_ar="وثيقة رسمية صادرة عن أكاديمية الأفق",
                        license_ministry_no="MOE-2026-991",
                        watermark_enabled=True,
                        watermark_text_en="OFFICIAL COPY",
                        watermark_text_ar="نسخة رسمية",
                        paper_size="A4",
                    ),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertEqual(upd["status"], "updated")
                loaded = await get_document_branding_settings(
                    campus_id=None,
                    tenant=self.tenant_ctx,
                    db=db,
                    _user=self.admin_user,
                )
                self.assertEqual(loaded["license_ministry_no"], "MOE-2026-991")
                self.assertTrue(loaded["watermark_enabled"])

                # 2. Render Sample Tenant-Branded PDF with QR verification
                sample_resp = await preview_sample_branded_pdf(
                    request=_make_request("ar"),
                    locale="ar",
                    campus_id=self.campus_main_id,
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertTrue(sample_resp.body.startswith(b"%PDF-"))
                token = sample_resp.headers["X-Document-Verification-Token"]
                sha = sample_resp.headers["X-Document-SHA256"]
                self.assertEqual(sha, hashlib.sha256(sample_resp.body).hexdigest())

                # 3. Verify public QR token endpoint & revocation
                ver = await public_verify_document_qr(token=token, tenant=self.tenant_ctx, db=db)
                self.assertTrue(ver["valid"])
                self.assertFalse(ver["is_revoked"])
                self.assertEqual(ver["sha256_hash"], sha)
                self.assertEqual(ver["school_slug"], "phasea-horizon")

                rev = await revoke_document_verification(token=token, db=db, user=self.admin_user)
                self.assertTrue(rev["is_revoked"])
                ver_after = await public_verify_document_qr(token=token, tenant=self.tenant_ctx, db=db)
                self.assertFalse(ver_after["valid"])
                self.assertTrue(ver_after["is_revoked"])

                # 4. Platform-branded PDF must NEVER mix tenant identity
                plat_pdf = await render_branded_pdf(
                    db=None,
                    tenant=None,
                    doc_type="PLATFORM_INVOICE",
                    title_en="SaaS Platform Statement",
                    title_ar="كشف حساب منصة سحابة التعليم المدرسي",
                    locale="en",
                    branding_scope="platform",
                    issued_to="Platform Operator",
                )
                self.assertTrue(plat_pdf.pdf_bytes.startswith(b"%PDF-"))
                self.assertEqual(plat_pdf.branding_scope, "platform")
                self.assertIn("edu-ye.online/verify/", plat_pdf.verify_url or "")
                self.assertNotIn("phasea-horizon", plat_pdf.verify_url or "")

                # 5. Batch Multi-Page PDF & Batch ZIP Pack
                batch_items = [
                    {"doc_type": "STUDENT_ID_CARD", "title_en": "Student ID Card", "title_ar": "بطاقة طالب", "issued_to": "Omar Zaid", "document_no": "ID-001"},
                    {"doc_type": "STUDENT_ID_CARD", "title_en": "Student ID Card", "title_ar": "بطاقة طالب", "issued_to": "Sara Hadi", "document_no": "ID-002"},
                ]
                batch_pdf = await render_batch_branded_pdfs(
                    db=db,
                    tenant=self.tenant_ctx,
                    items=batch_items,
                    output_format="PDF",
                    locale="ar",
                    campus_id=self.campus_main_id,
                    batch_name="grade1_ids",
                    created_by=self.admin_user.user_id,
                )
                self.assertTrue(batch_pdf.content_bytes.startswith(b"%PDF-"))
                self.assertEqual(batch_pdf.document_count, 2)

                batch_zip = await render_batch_branded_pdfs(
                    db=db,
                    tenant=self.tenant_ctx,
                    items=batch_items,
                    output_format="ZIP",
                    locale="en",
                    campus_id=self.campus_main_id,
                    batch_name="grade1_ids_pack",
                    created_by=self.admin_user.user_id,
                )
                self.assertTrue(batch_zip.content_bytes.startswith(b"PK\x03\x04"))
                with zipfile.ZipFile(io.BytesIO(batch_zip.content_bytes), "r") as zf:
                    names = zf.namelist()
                    self.assertIn("manifest.json", names)
                    self.assertEqual(len([n for n in names if n.endswith(".pdf")]), 2)

                # 6. Scoped Exports: XLSX, CSV, Branded PDF
                exp_xlsx = await scoped_bulk_export(
                    module_key="students_and_guardians",
                    payload=ScopedExportRequest(format="XLSX", campus_id=self.campus_main_id, locale="ar"),
                    request=_make_request("ar"),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertTrue(exp_xlsx.body.startswith(b"PK\x03\x04"))
                self.assertGreaterEqual(int(exp_xlsx.headers["X-Export-Row-Count"]), 2)
                ewb = load_workbook(io.BytesIO(exp_xlsx.body))
                ews = ewb.active
                self.assertIn("Phase A Horizon Academy", str(ews["A1"].value))

                exp_csv = await scoped_bulk_export(
                    module_key="students_and_guardians",
                    payload=ScopedExportRequest(format="CSV", campus_id=self.campus_main_id, locale="en"),
                    request=_make_request("en"),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertTrue(exp_csv.body.startswith(b"\xef\xbb\xbf"))
                self.assertIn(b"STD-PA-001", exp_csv.body)

                exp_pdf = await scoped_bulk_export(
                    module_key="students_and_guardians",
                    payload=ScopedExportRequest(format="PDF", campus_id=self.campus_main_id, locale="ar"),
                    request=_make_request("ar"),
                    tenant=self.tenant_ctx,
                    db=db,
                    user=self.admin_user,
                )
                self.assertTrue(exp_pdf.body.startswith(b"%PDF-"))
                exp_tok = exp_pdf.headers["X-Document-Verification-Token"]
                ver_exp = await public_verify_document_qr(token=exp_tok, tenant=self.tenant_ctx, db=db)
                self.assertTrue(ver_exp["valid"])
        finally:
            await engine.dispose()


if __name__ == "__main__":
    unittest.main()
