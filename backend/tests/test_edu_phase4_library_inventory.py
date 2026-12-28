"""Real PostgreSQL Integration Tests for Education Upgrade Phase 4 (ZERO Mocks):
  - Migration 0026 (`0026_edu_phase4_library_and_textbooks_inventory`) schema, triggers & immutability
  - Smart Library Studio:
      * Collections with loan/fine policies & campus/grade scope
      * Cataloged Titles with cover image & digital PDF upload (magic-byte enforcement + tenant confinement)
      * Authenticated inline digital PDF eBook streaming
      * Sequential physical copy barcode generation & Printable Barcode/Spine Labels PDF (`pdf_engine.py`)
      * Atomic Barcode Check-Out (enforcing `max_loans_per_student`), Reservations Hold Queue,
        Overdue Check-In -> Balanced Phase 2 GL Fine (`DR 1200 / CR 4150`) -> Fine Collection (`DR 1101 / CR 1200`),
        and Portal OPAC with strict cross-student isolation
  - Inventory & Textbooks Fulfillment:
      * Inventory item CRUD linked to `programs_or_grades` & `subjects_courses` + photo/spec-sheet upload
      * Immutable `inventory_stock_movements` ledger (`STOCK_IN`, `STOCK_OUT`, negative-stock block, Campus `TRANSFER`)
      * Grade Textbook Kit bundling -> Bulk Issue to Students -> Atomic stock decrement ->
        Tenant-Branded Textbook Handover Receipt PDF (`pdf_engine.py`) + Batch PDF ->
        Portal Issued Textbooks (cross-student isolation) -> Year-End Return restoring stock
"""
from __future__ import annotations

import asyncio
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import psycopg2
from fastapi import HTTPException, UploadFile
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

os.environ.setdefault("BASE_DOMAIN", "edu-ye.online")

from app.core.security import AuthenticatedUser
from app.core.tenancy import TenantContext, dispose_all_engines
from app.modules.library.router import (
    BarcodeLabelsPdfRequest,
    CirculationCheckinRequest,
    CirculationCheckoutRequest,
    CirculationRenewRequest,
    LibraryCollectionCreate,
    LibraryCopyBatchCreate,
    LibraryItemCreate,
    PortalReservationCreateRequest,
    add_library_item_copies,
    checkin_library_copy,
    checkout_library_copy,
    collect_library_fine,
    create_library_collection,
    create_library_item,
    export_library_barcode_labels_pdf,
    fulfill_library_reservation,
    list_library_collections,
    list_library_copies,
    list_library_items,
    portal_create_reservation,
    portal_get_my_library_activity,
    portal_search_opac,
    renew_library_loan,
    stream_library_item_digital_ebook,
    upload_library_item_cover,
    upload_library_item_digital_ebook,
)
from app.modules.operations.router import (
    BatchDistributionReceiptsRequest,
    BulkIssueTextbookKitRequest,
    InventoryItemCreate,
    InventoryStockMovementCreate,
    ReturnTextbookDistributionRequest,
    TextbookKitCreate,
    TextbookKitItemSpec,
    bulk_issue_textbook_kit,
    create_inventory_item,
    create_inventory_stock_movement,
    create_textbook_kit,
    download_batch_textbook_handover_receipts_pdf,
    download_textbook_handover_receipt_pdf,
    export_inventory_movements,
    list_inventory_items,
    list_inventory_stock_movements,
    list_textbook_kits,
    portal_get_my_issued_textbooks,
    return_student_textbook_kit,
    upload_inventory_item_media,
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
    roles: list[str] | None = None,
    permissions: list[str] | None = None,
    has_all_campus_access: bool = True,
    campus_ids: list[str] | None = None,
) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=str(user_id),
        tenant_id=str(uuid4()),
        username=f"edu4_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@edu4.test",
        phone=None,
        full_name_en="Edu Phase 4 User",
        full_name_ar="مستخدم المرحلة الرابعة",
        preferred_locale="ar",
        roles=roles or ["SUPER_ADMIN"],
        campus_ids=campus_ids or [],
        has_all_campus_access=has_all_campus_access,
        permissions=permissions if permissions is not None else ["*"],
        token_jti=uuid4().hex,
    )


def _make_pdf_upload(filename: str = "physics_book.pdf") -> UploadFile:
    raw = (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n"
        b"trailer << /Root 1 0 R /Size 4 >>\nstartxref\n180\n%%EOF\n"
    )
    return UploadFile(
        file=io.BytesIO(raw),
        filename=filename,
        headers={"content-type": "application/pdf"},
    )


def _make_png_upload(filename: str = "cover.png") -> UploadFile:
    buf = io.BytesIO()
    Image.new("RGB", (64, 96), color=(30, 58, 138)).save(buf, format="PNG")
    buf.seek(0)
    return UploadFile(
        file=buf,
        filename=filename,
        headers={"content-type": "image/png"},
    )


class TestEduPhase4LibraryAndInventory(unittest.IsolatedAsyncioTestCase):
    db_name: str = ""
    tenant_slug: str = ""
    media_tmpdir: Path = Path(".")
    orig_media_root: str | None = None
    engine = None
    SessionLocal = None
    tenant: TenantContext
    admin_user: AuthenticatedUser
    student_a_user: AuthenticatedUser
    student_b_user: AuthenticatedUser
    campus_id: UUID
    campus_2_id: UUID
    grade_id: UUID
    ay_id: UUID
    section_id: UUID
    subject_id: UUID
    student_a_id: UUID
    student_b_id: UUID

    @classmethod
    def setUpClass(cls) -> None:
        if not _admin_sync_url():
            raise unittest.SkipTest("POSTGRES_ADMIN_URL not set; skipping real PG integration test.")

        cls.db_name = f"test_edu_p4_{uuid4().hex[:10]}"
        cls.tenant_slug = f"edu4school{uuid4().hex[:6]}"
        cls.media_tmpdir = Path(tempfile.mkdtemp(prefix="edu_p4_media_"))
        cls.orig_media_root = os.environ.get("MEDIA_ROOT")
        os.environ["MEDIA_ROOT"] = str(cls.media_tmpdir)

        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE "{cls.db_name}"')
        finally:
            conn.close()

        # Run Alembic tenant migrations up to 0026 head
        env = os.environ.copy()
        env["TENANT_DATABASE_URL"] = _db_url_for(cls.db_name, driver="postgresql+psycopg2")
        alembic_bin = Path(sys.executable).parent / "alembic"
        proc = subprocess.run(
            [str(alembic_bin), "-c", str(BACKEND_ROOT / "alembic_tenant.ini"), "upgrade", "head"],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Tenant alembic upgrade head failed:\n{proc.stdout}\n{proc.stderr}")

        async def _bootstrap() -> None:
            await seed_tenant_database(
                tenant_db_url=_db_url_for(cls.db_name, driver="postgresql+asyncpg"),
                institution_sector="PRIVATE",
                institution_type="K12",
                name_en="Phase 4 Academy",
                name_ar="أكاديمية المرحلة الرابعة",
                tenant_slug=cls.tenant_slug,
            )

            eng = create_async_engine(_db_url_for(cls.db_name), future=True)
            sess_factory = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

            async with sess_factory() as db:
                # Primary campus
                c1 = (await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))).scalar_one()
                cls.campus_id = c1

                # Second campus for campus transfer test
                c2 = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO campuses (code, name_en, name_ar, is_active)
                            VALUES ('BR-EAST', 'East Branch', 'الفرع الشرقي', TRUE)
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                cls.campus_2_id = c2

                # Academic year, Grade, Section, Subject
                ay = (await db.execute(text("SELECT id FROM academic_years ORDER BY is_current DESC LIMIT 1"))).scalar_one()
                cls.ay_id = ay
                grd = (await db.execute(text("SELECT id FROM programs_or_grades WHERE code = 'G5' LIMIT 1"))).scalar_one_or_none()
                if grd is None:
                    grd = (await db.execute(text("SELECT id FROM programs_or_grades ORDER BY code ASC LIMIT 1"))).scalar_one()
                cls.grade_id = grd

                sec = (
                    await db.execute(
                        text("SELECT id FROM sections WHERE program_grade_id = :gid LIMIT 1"),
                        {"gid": grd},
                    )
                ).scalar_one_or_none()
                if sec is None:
                    sec = (await db.execute(text("SELECT id FROM sections LIMIT 1"))).scalar_one()
                cls.section_id = sec

                subj = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO subjects_courses (code, name_en, name_ar, credit_hours)
                            VALUES ('MATH-P4', 'Mathematics Grade 5', 'الرياضيات - الصف الخامس', 4.0)
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                cls.subject_id = subj

                # Admin + 2 Student users & profiles
                admin_uid = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES ('lib_admin', 'libadmin@edu4.test', 'x', 'Library Admin', 'مدير المكتبة', TRUE)
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                stu_a_uid = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES ('stu_a', 'stua@edu4.test', 'x', 'Ali Ahmed', 'علي أحمد', TRUE)
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()
                stu_b_uid = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES ('stu_b', 'stub@edu4.test', 'x', 'Sara Khaled', 'سارة خالد', TRUE)
                            RETURNING id
                            """
                        )
                    )
                ).scalar_one()

                cls.student_a_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO students (user_id, admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status)
                            VALUES (:uid, 'ADM-4001', 'Ali Ahmed', 'علي أحمد', '2014-05-10', 'MALE', 'QR-P4-001', 'ACTIVE')
                            RETURNING id
                            """
                        ),
                        {"uid": stu_a_uid},
                    )
                ).scalar_one()
                cls.student_b_id = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO students (user_id, admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status)
                            VALUES (:uid, 'ADM-4002', 'Sara Khaled', 'سارة خالد', '2014-08-14', 'FEMALE', 'QR-P4-002', 'ACTIVE')
                            RETURNING id
                            """
                        ),
                        {"uid": stu_b_uid},
                    )
                ).scalar_one()

                for idx, sid in enumerate((cls.student_a_id, cls.student_b_id), start=1):
                    await db.execute(
                        text(
                            """
                            INSERT INTO student_enrollments (
                                student_id, campus_id, academic_year_id, program_grade_id, section_id, roll_number, enrollment_status
                            )
                            VALUES (:sid, :cid, :ay, :gid, :sec, :rno, 'ENROLLED')
                            """
                        ),
                        {"sid": sid, "cid": c1, "ay": ay, "gid": grd, "sec": sec, "rno": f"{idx:02d}"},
                    )

                await db.commit()

                cls.admin_user = _make_user(admin_uid, roles=["SUPER_ADMIN"], permissions=["*"])
                cls.student_a_user = _make_user(
                    stu_a_uid,
                    roles=["STUDENT"],
                    permissions=["portal.self.read", "portal.library.read", "portal.library.reserve", "portal.textbooks.read"],
                    has_all_campus_access=False,
                    campus_ids=[str(c1)],
                )
                cls.student_b_user = _make_user(
                    stu_b_uid,
                    roles=["STUDENT"],
                    permissions=["portal.self.read", "portal.library.read", "portal.library.reserve", "portal.textbooks.read"],
                    has_all_campus_access=False,
                    campus_ids=[str(c1)],
                )

            await eng.dispose()

        asyncio.run(_bootstrap())

        cls.tenant = TenantContext(
            tenant_id=str(uuid4()),
            slug=cls.tenant_slug,
            custom_domain=None,
            institution_type="K12",
            institution_sector="PRIVATE",
            status="ACTIVE",
            db_uri=_db_url_for(cls.db_name),
            db_ssl_mode="disable",
            default_locale="ar",
            currency_code="USD",
            enabled_modules={"library": True, "inventory": True, "finance": True},
            branding_config={"brand_name_en": "Phase 4 Academy", "brand_name_ar": "أكاديمية المرحلة الرابعة"},
            hide_platform_branding=False,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.orig_media_root is not None:
            os.environ["MEDIA_ROOT"] = cls.orig_media_root
        else:
            os.environ.pop("MEDIA_ROOT", None)
        if cls.media_tmpdir.exists():
            shutil.rmtree(cls.media_tmpdir, ignore_errors=True)
        try:
            asyncio.run(dispose_all_engines())
        except Exception:
            pass
        if cls.db_name and _admin_sync_url():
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

    def _session(self):
        eng = create_async_engine(_db_url_for(self.db_name), future=True)
        return eng, async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

    # ------------------------------------------------------------------
    # 1. Migration 0026 Schema, Audit Triggers & Ledger Immutability
    # ------------------------------------------------------------------
    async def test_01_migration_0026_tables_and_audit_triggers(self) -> None:
        eng, sess_factory = self._session()
        try:
            async with sess_factory() as db:
                ver = (await db.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                self.assertIn(
                    ver,
                    {
                        "0026_edu_phase4_library_and_textbooks_inventory",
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

                for tbl in (
                    "library_collections",
                    "library_items",
                    "library_copies",
                    "library_copy_loans",
                    "library_reservations",
                    "inventory_items",
                    "inventory_stock_movements",
                    "textbook_kits",
                    "textbook_kit_items",
                    "student_kit_distributions",
                ):
                    exists = (
                        await db.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{tbl}"})
                    ).scalar_one()
                    self.assertTrue(exists, f"Missing expected Phase 4 table: {tbl}")

                # Verify audit triggers exist on new tables
                trg_cnt = (
                    await db.execute(
                        text(
                            """
                            SELECT COUNT(*) FROM pg_trigger
                            WHERE tgname IN (
                                'trg_audit_library_collections',
                                'trg_audit_library_items',
                                'trg_audit_library_copies',
                                'trg_audit_library_copy_loans',
                                'trg_audit_library_reservations',
                                'trg_audit_inventory_items',
                                'trg_audit_inventory_stock_movements',
                                'trg_immutable_inventory_stock_movements',
                                'trg_audit_textbook_kits',
                                'trg_audit_textbook_kit_items',
                                'trg_audit_student_kit_distributions'
                            )
                            """
                        )
                    )
                ).scalar_one()
                self.assertEqual(int(trg_cnt), 11)
        finally:
            await eng.dispose()

    # ------------------------------------------------------------------
    # 2. Library Collection + Book + Copies + Digital PDF Stream + Barcode PDF
    #    + Checkout -> Overdue Checkin -> GL Fine (1200/4150) & Collection (1101/1200)
    # ------------------------------------------------------------------
    async def test_02_library_full_lifecycle_opac_and_gl_fines(self) -> None:
        eng, sess_factory = self._session()
        try:
            async with sess_factory() as db:
                # 1. Create Collection with strict loan limit=1 and daily fine=2.50
                col = await create_library_collection(
                    LibraryCollectionCreate(
                        code="STEM-2026",
                        scope_type="CAMPUS",
                        campus_id=self.campus_id,
                        grade_id=self.grade_id,
                        name_en="STEM Science Library",
                        name_ar="مكتبة العلوم والتقنية",
                        description_en="Science & Physics collection",
                        description_ar="مجموعة العلوم والفيزياء",
                        loan_days_default=7,
                        daily_fine_amount=Decimal("2.50"),
                        max_loans_per_student=1,
                        is_digital_enabled=True,
                    ),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(col["loan_days_default"], 7)
                self.assertEqual(col["daily_fine_amount"], 2.5)
                self.assertEqual(col["max_loans_per_student"], 1)

                # 2. Catalog Book with 2 auto-generated physical copies
                book = await create_library_item(
                    LibraryItemCreate(
                        collection_id=UUID(col["id"]),
                        ddc_code="530.1",
                        ddc_call_number="530.1 PHY",
                        isbn_13="978-0-123456-78-9",
                        title_en="Modern Physics for Youth",
                        title_ar="الفيزياء الحديثة للناشئة",
                        author_name="Dr. Hassan Ali",
                        publisher="Al-Noor Press",
                        publish_year=2025,
                        language="ar",
                        subjects_tags=["Physics", "STEM"],
                        summary_en="Introductory physics handbook",
                        summary_ar="دليل الفيزياء الميسر",
                        initial_copies_count=2,
                        campus_id=self.campus_id,
                        aisle_location="A-2",
                        shelf_location="S-04",
                    ),
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(len(book["generated_copies"]), 2)
                bc1 = book["generated_copies"][0]["barcode"]
                bc2 = book["generated_copies"][1]["barcode"]
                self.assertNotEqual(bc1, bc2)

                # Add 1 extra copy via batch endpoint
                extra = await add_library_item_copies(
                    UUID(book["id"]),
                    LibraryCopyBatchCreate(count=1, campus_id=self.campus_id, shelf_location="S-05", condition="GOOD"),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(extra["created_count"], 1)

                # 3. Magic-byte validation: spoofed PDF & double-extension must fail with 422
                with self.assertRaises(HTTPException) as spoof_ctx:
                    await upload_library_item_digital_ebook(
                        UUID(book["id"]),
                        file=UploadFile(file=io.BytesIO(b"<html>not a pdf</html>"), filename="fake.pdf"),
                        tenant=self.tenant,
                        _user=self.admin_user,
                        db=db,
                    )
                self.assertEqual(spoof_ctx.exception.status_code, 422)

                with self.assertRaises(HTTPException) as dbl_ctx:
                    await upload_library_item_digital_ebook(
                        UUID(book["id"]),
                        file=UploadFile(file=io.BytesIO(b"%PDF-1.4\n"), filename="evil.php.pdf"),
                        tenant=self.tenant,
                        _user=self.admin_user,
                        db=db,
                    )
                self.assertEqual(dbl_ctx.exception.status_code, 422)

                # Upload real cover PNG + real digital PDF
                cov_res = await upload_library_item_cover(
                    UUID(book["id"]),
                    file=_make_png_upload(),
                    tenant=self.tenant,
                    _user=self.admin_user,
                    db=db,
                )
                self.assertTrue(cov_res["cover_image_url"].startswith(f"/media/{self.tenant_slug}/library/covers/"))

                dig_res = await upload_library_item_digital_ebook(
                    UUID(book["id"]),
                    file=_make_pdf_upload("modern_physics.pdf"),
                    is_downloadable=True,
                    tenant=self.tenant,
                    _user=self.admin_user,
                    db=db,
                )
                self.assertTrue(dig_res["digital_file_path"].startswith(f"/media/{self.tenant_slug}/library/ebooks/"))

                # Stream inline eBook as authenticated Student A
                stream_resp = await stream_library_item_digital_ebook(
                    UUID(book["id"]),
                    download=False,
                    tenant=self.tenant,
                    current_user=self.student_a_user,
                    db=db,
                )
                self.assertEqual(stream_resp.media_type, "application/pdf")
                self.assertIn("inline", stream_resp.headers["Content-Disposition"])
                self.assertTrue(Path(stream_resp.path).read_bytes().startswith(b"%PDF-"))

                # 4. Printable Barcode & Spine Labels PDF
                labels_pdf = await export_library_barcode_labels_pdf(
                    BarcodeLabelsPdfRequest(item_ids=[UUID(book["id"])], locale="ar"),
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(labels_pdf.media_type, "application/pdf")
                self.assertTrue(labels_pdf.body.startswith(b"%PDF-"))
                self.assertEqual(labels_pdf.headers["X-Document-Count"], "3")

                # 5. Checkout Copy 1 to Student A with overdue due_date (4 days ago)
                overdue_due = date.today() - timedelta(days=4)
                loan1 = await checkout_library_copy(
                    CirculationCheckoutRequest(
                        copy_barcode=bc1,
                        borrower_type="STUDENT",
                        student_code="ADM-4001",
                        due_date=overdue_due,
                    ),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(loan1["barcode"], bc1)

                # Collection max_loans_per_student=1 MUST block 2nd simultaneous loan to Student A
                with self.assertRaises(HTTPException) as limit_ctx:
                    await checkout_library_copy(
                        CirculationCheckoutRequest(
                            copy_barcode=bc2,
                            borrower_type="STUDENT",
                            student_id=self.student_a_id,
                        ),
                        current_user=self.admin_user,
                        db=db,
                    )
                self.assertEqual(limit_ctx.exception.status_code, 409)

                # Student B searches OPAC & places reservation via Portal
                opac = await portal_search_opac(
                    q="Physics",
                    collection_id=None,
                    language=None,
                    digital_only=False,
                    _user=self.student_b_user,
                    db=db,
                )
                self.assertGreaterEqual(opac["total"], 1)
                self.assertTrue(opac["items"][0]["has_digital_ebook"])

                res_b = await portal_create_reservation(
                    PortalReservationCreateRequest(item_id=UUID(book["id"])),
                    current_user=self.student_b_user,
                    db=db,
                )
                self.assertEqual(res_b["status"], "ACTIVE")

                # Cross-student portal isolation check: Student B cannot inspect Student A's library activity
                with self.assertRaises(HTTPException) as iso_ctx:
                    await portal_get_my_library_activity(
                        student_id=self.student_a_id,
                        current_user=self.student_b_user,
                        db=db,
                    )
                self.assertEqual(iso_ctx.exception.status_code, 403)

                # 6. Overdue Check-In -> Auto GL Fine (DR 1200 / CR 4150) & Auto-Reserve Copy for Student B!
                ci = await checkin_library_copy(
                    CirculationCheckinRequest(copy_barcode=bc1, return_condition="GOOD"),
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(ci["overdue_days"], 4)
                self.assertAlmostEqual(ci["fine_amount"], 10.0, places=2)
                self.assertEqual(ci["next_copy_status"], "RESERVED")
                self.assertEqual(ci["assigned_reservation_id"], res_b["id"])
                fine_id = ci["fine_id"]
                self.assertIsNotNone(fine_id)
                fine_je_id = ci["fine_gl"]["journal_entry_id"]

                # Verify balanced Double-Entry GL lines in PostgreSQL (DR 1200 = 10.00 / CR 4150 = 10.00)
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
                        {"je": fine_je_id},
                    )
                ).mappings().all()
                self.assertEqual(len(je_lines), 2)
                self.assertEqual(je_lines[0]["code"], "1200")
                self.assertAlmostEqual(je_lines[0]["debit"], 10.0, places=2)
                self.assertEqual(je_lines[1]["code"], "4150")
                self.assertAlmostEqual(je_lines[1]["credit"], 10.0, places=2)

                # 7. Collect Library Fine via Phase 2 endpoint -> Balanced GL (DR 1101 / CR 1200)
                col_fine = await collect_library_fine(
                    UUID(fine_id),
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(col_fine["status"], "PAID")
                col_je_id = col_fine["journal_entry"]["journal_entry_id"]
                col_lines = (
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
                        {"je": col_je_id},
                    )
                ).mappings().all()
                self.assertEqual(len(col_lines), 2)
                self.assertEqual(col_lines[0]["code"], "1101")
                self.assertAlmostEqual(col_lines[0]["debit"], 10.0, places=2)
                self.assertEqual(col_lines[1]["code"], "1200")
                self.assertAlmostEqual(col_lines[1]["credit"], 10.0, places=2)

                # 8. Fulfill Student B's reservation -> Renew once
                ful = await fulfill_library_reservation(
                    UUID(res_b["id"]),
                    copy_id=None,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(ful["status"], "FULFILLED")
                ren = await renew_library_loan(
                    CirculationRenewRequest(loan_id=UUID(ful["loan"]["id"]), extra_days=7),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(ren["renewed_count"], 1)

                # Verify collections & copies listing
                cols_list = await list_library_collections(
                    scope_type=None, grade_code=None, campus_id=None, current_user=self.admin_user, db=db
                )
                self.assertTrue(any(c["code"] == "STEM-2026" for c in cols_list))
                items_list = await list_library_items(_user=self.admin_user, db=db)
                self.assertTrue(any(i["id"] == book["id"] for i in items_list))
                copies_list = await list_library_copies(
                    item_id=UUID(book["id"]),
                    campus_id=None,
                    copy_status=None,
                    search=None,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(len(copies_list), 3)
        finally:
            await eng.dispose()

    # ------------------------------------------------------------------
    # 3. Inventory Stock In -> Campus Transfer -> Grade Textbook Kit ->
    #    Bulk Issue -> Handover Receipt PDF -> Portal -> Year-End Return
    # ------------------------------------------------------------------
    async def test_03_inventory_ledger_textbook_kits_bulk_issue_and_return(self) -> None:
        eng, sess_factory = self._session()
        try:
            async with sess_factory() as db:
                # 1. Create Textbook & Uniform items linked to Grade 5 & Math subject
                tb_item = await create_inventory_item(
                    InventoryItemCreate(
                        campus_id=self.campus_id,
                        sku="TXT-G5-MATH-26",
                        item_type="TEXTBOOK",
                        grade_id=self.grade_id,
                        subject_id=self.subject_id,
                        isbn_or_sku="978-9-00005-01-1",
                        name_en="Grade 5 Mathematics Textbook",
                        name_ar="كتاب الرياضيات - الصف الخامس",
                        warehouse_location="WH-A1",
                        unit_of_measure="BOOK",
                        quantity_on_hand=5,
                        reorder_level=3,
                        unit_cost=Decimal("4.50"),
                        sale_price=Decimal("7.00"),
                    ),
                    current_user=self.admin_user,
                    db=db,
                )
                uni_item = await create_inventory_item(
                    InventoryItemCreate(
                        campus_id=self.campus_id,
                        sku="UNI-G5-SHIRT-26",
                        item_type="UNIFORM",
                        grade_id=self.grade_id,
                        name_en="Grade 5 School Uniform Shirt",
                        name_ar="قميص الزي المدرسي - الصف الخامس",
                        warehouse_location="WH-B2",
                        unit_of_measure="PCS",
                        quantity_on_hand=10,
                        reorder_level=4,
                        unit_cost=Decimal("6.00"),
                        sale_price=Decimal("10.00"),
                    ),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(tb_item["item_type"], "TEXTBOOK")
                self.assertEqual(tb_item["quantity_on_hand"], 5)

                # Upload item photo + PDF spec sheet
                photo_up = await upload_inventory_item_media(
                    UUID(tb_item["id"]),
                    kind="photo",
                    file=_make_png_upload("math_book.png"),
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertTrue(photo_up["url"].startswith(f"/media/{self.tenant_slug}/inventory/photos/"))

                # 2. Stock In (+15) -> Balance becomes 20
                mov_in = await create_inventory_stock_movement(
                    InventoryStockMovementCreate(
                        item_id=UUID(tb_item["id"]),
                        movement_type="STOCK_IN",
                        quantity=15,
                        unit_cost=Decimal("4.50"),
                        reference_doc="PO-2026-101",
                        notes="Ministry textbook shipment",
                    ),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(mov_in["quantity_on_hand"], 20)

                # Immutable ledger check: direct SQL UPDATE on inventory_stock_movements MUST fail
                with self.assertRaises(Exception):
                    await db.execute(
                        text("UPDATE inventory_stock_movements SET quantity_delta = 999 WHERE id = CAST(:id AS uuid)"),
                        {"id": mov_in["id"]},
                    )
                await db.rollback()

                # Negative stock MUST be blocked with HTTP 409
                with self.assertRaises(HTTPException) as neg_ctx:
                    await create_inventory_stock_movement(
                        InventoryStockMovementCreate(
                            item_id=UUID(tb_item["id"]),
                            movement_type="STOCK_OUT",
                            quantity=999,
                            notes="Should be blocked",
                        ),
                        current_user=self.admin_user,
                        db=db,
                    )
                self.assertEqual(neg_ctx.exception.status_code, 409)

                # Campus Transfer (4 copies to East Branch) -> Main campus drops 20 -> 16
                xfer = await create_inventory_stock_movement(
                    InventoryStockMovementCreate(
                        item_id=UUID(tb_item["id"]),
                        movement_type="TRANSFER",
                        quantity=4,
                        target_campus_id=self.campus_2_id,
                        reference_doc="XFER-001",
                    ),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(xfer["quantity_on_hand"], 16)
                self.assertEqual(xfer["target_movement"]["balance_after"], 4)

                # 3. Create Grade 5 Textbook Kit (2 Math books + 1 Uniform per student)
                kit = await create_textbook_kit(
                    TextbookKitCreate(
                        campus_id=self.campus_id,
                        code="KIT-G5-2026",
                        name_en="Grade 5 Complete Textbook & Uniform Kit",
                        name_ar="حزمة كتب وزي الصف الخامس الكاملة",
                        grade_id=self.grade_id,
                        academic_year_id=self.ay_id,
                        is_returnable=True,
                        items=[
                            TextbookKitItemSpec(inventory_item_id=UUID(tb_item["id"]), quantity_per_student=2),
                            TextbookKitItemSpec(inventory_item_id=UUID(uni_item["id"]), quantity_per_student=1),
                        ],
                    ),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(kit["items_count"], 2)

                # 4. Bulk Issue Kit to Section G5-A (contains Student A & Student B = 2 students)
                # Stock before: tb_item=16, uni_item=10 -> after: tb_item=12 (-4), uni_item=8 (-2)
                bulk = await bulk_issue_textbook_kit(
                    UUID(kit["id"]),
                    BulkIssueTextbookKitRequest(section_id=self.section_id, issue_condition="NEW"),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(bulk["issued_count"], 2)
                stock_map = {s["inventory_item_id"]: s["quantity_on_hand"] for s in bulk["updated_stock"]}
                self.assertEqual(stock_map[tb_item["id"]], 12)
                self.assertEqual(stock_map[uni_item["id"]], 8)

                # Re-running bulk-issue skips already issued students cleanly
                bulk_replay = await bulk_issue_textbook_kit(
                    UUID(kit["id"]),
                    BulkIssueTextbookKitRequest(section_id=self.section_id, skip_already_issued=True),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(bulk_replay["issued_count"], 0)
                self.assertEqual(bulk_replay["skipped_count"], 2)

                # 5. Tenant-Branded Textbook Handover Receipt PDF (Single & Batch)
                dist_a = next(d for d in bulk["distributions"] if d["student_id"] == str(self.student_a_id))
                receipt_pdf = await download_textbook_handover_receipt_pdf(
                    UUID(dist_a["id"]),
                    locale="ar",
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(receipt_pdf.media_type, "application/pdf")
                self.assertTrue(receipt_pdf.body.startswith(b"%PDF-"))
                self.assertTrue(receipt_pdf.headers["X-Document-Verification-Token"].startswith("VER-"))

                batch_pdf = await download_batch_textbook_handover_receipts_pdf(
                    BatchDistributionReceiptsRequest(
                        distribution_ids=[UUID(d["id"]) for d in bulk["distributions"]],
                        locale="en",
                    ),
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertTrue(batch_pdf.body.startswith(b"%PDF-"))
                self.assertEqual(batch_pdf.headers["X-Document-Count"], "2")

                # 6. Portal Issued Textbooks + Cross-Student Isolation
                my_tb = await portal_get_my_issued_textbooks(
                    student_id=None,
                    current_user=self.student_a_user,
                    db=db,
                )
                self.assertEqual(len(my_tb["distributions"]), 1)
                self.assertEqual(my_tb["distributions"][0]["kit_code"], "KIT-G5-2026")

                with self.assertRaises(HTTPException) as tb_iso:
                    await portal_get_my_issued_textbooks(
                        student_id=self.student_a_id,
                        current_user=self.student_b_user,
                        db=db,
                    )
                self.assertEqual(tb_iso.exception.status_code, 403)

                # 7. Year-End Textbook Return for Student A -> Restores +2 tb_item (12->14) & +1 uni_item (8->9)
                ret = await return_student_textbook_kit(
                    UUID(dist_a["id"]),
                    ReturnTextbookDistributionRequest(return_condition="GOOD", notes="Returned cleanly at year end"),
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(ret["status"], "RETURNED")
                restored_map = {r["inventory_item_id"]: r["quantity_on_hand"] for r in ret["stock_restored"]}
                self.assertEqual(restored_map[tb_item["id"]], 14)
                self.assertEqual(restored_map[uni_item["id"]], 9)

                # 8. Export Stock Movement Ledger (CSV & Branded PDF)
                csv_resp = await export_inventory_movements(
                    fmt="csv",
                    item_id=UUID(tb_item["id"]),
                    campus_id=None,
                    movement_type=None,
                    locale="en",
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertIn("STOCK_IN", csv_resp.body.decode("utf-8"))
                self.assertIn("STUDENT_ISSUE", csv_resp.body.decode("utf-8"))
                self.assertIn("STUDENT_RETURN", csv_resp.body.decode("utf-8"))

                pdf_resp = await export_inventory_movements(
                    fmt="pdf",
                    item_id=UUID(tb_item["id"]),
                    campus_id=None,
                    movement_type=None,
                    locale="ar",
                    tenant=self.tenant,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertTrue(pdf_resp.body.startswith(b"%PDF-"))

                # Sanity check listings
                items_after = await list_inventory_items(
                    campus_id=None,
                    item_category=None,
                    item_type="TEXTBOOK",
                    grade_id=None,
                    subject_id=None,
                    low_stock_only=False,
                    isbn=None,
                    search=None,
                    include_inactive=False,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertTrue(any(i["sku"] == "TXT-G5-MATH-26" and i["quantity_on_hand"] == 14 for i in items_after))
                movs_after = await list_inventory_stock_movements(
                    item_id=UUID(tb_item["id"]),
                    campus_id=None,
                    movement_type=None,
                    student_id=None,
                    search=None,
                    limit=250,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertGreaterEqual(len(movs_after), 5)
                kits_after = await list_textbook_kits(
                    grade_id=None,
                    academic_year_id=None,
                    campus_id=None,
                    current_user=self.admin_user,
                    db=db,
                )
                self.assertEqual(len(kits_after), 1)
                self.assertEqual(kits_after[0]["returned_count"], 1)
        finally:
            await eng.dispose()


if __name__ == "__main__":
    unittest.main()
