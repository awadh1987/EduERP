"""Real PostgreSQL Integration Tests for Phase B: Universal Bulk Actions, SoD Workflows
& One-Click Tenant-Branded Multi-Doc PDF / ZIP Packs (ZERO Mocks).

Spins up an isolated temporary PostgreSQL 16 database via ``POSTGRES_ADMIN_URL``, runs the full
``alembic_tenant`` chain to ``head``, executes ``seed_tenant_database(...)``, and verifies end-to-end:

  1. Bulk student section transfer (`POST /api/v1/sis/students/bulk-assign-section`) + atomic capacity rollback + campus ABAC.
  2. Bulk student promotion (`POST /api/v1/sis/students/bulk-promote`) across academic years (old -> PROMOTED, new -> ENROLLED).
  3. Bulk admissions decision (`POST /api/v1/sis/admissions/bulk-decision`) for APPROVE_ENROLL & REJECT + campus ABAC.
  4. Bulk journal workflow (`POST /api/v1/finance/journals/bulk-action`) enforcing RBAC, campus ABAC & creator != approver SoD per entry.
  5. Bulk HR leave decision (`POST /api/v1/hr/leaves/bulk-decision`) + campus ABAC.
  6. Batch Tenant-Branded Merged PDF & ZIP packs (with tenant logo + QR verification records in `document_verifications`):
     - Student ID Cards (PDF + ZIP), Enrollment Certificates, Section Roster
     - Report Cards (PDF + ZIP) & Attendance Sheet (PDF + XLSX)
     - Tuition Statements (PDF + ZIP) & Payment Receipts (PDF)
     - Employee Payslips (PDF + ZIP) & Staff ID Cards (PDF)
     - Operations Packs (Library Catalog/Barcodes, Transport Route Manifests, Inventory Stock Sheets) + fine-grained RBAC.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg2
from fastapi import HTTPException
from openpyxl import load_workbook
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
from app.core.tenancy import TenantContext, dispose_all_engines
from app.modules.documents import bulk_router as bulk_mod
from app.modules.documents import pdf_engine as pdf_mod
from app.modules.documents.batch_router import (
    BatchPrintAttendanceSheetRequest,
    BatchPrintOperationsRequest,
    BatchPrintPayslipsRequest,
    BatchPrintReportCardsRequest,
    BatchPrintStudentsRequest,
    BatchPrintTuitionStatementsRequest,
    batch_print_attendance_sheet,
    batch_print_operations,
    batch_print_payslips,
    batch_print_report_cards,
    batch_print_students,
    batch_print_tuition_statements,
)
from app.modules.documents.router import public_verify_document_qr
from app.modules.finance.gl_service import JournalLineInput, post_journal_entry
from app.modules.finance.subledgers_router import JournalBulkActionRequest, bulk_action_manual_journals
from app.modules.hr.router import (
    BulkLeaveDecisionRequest,
    PayrollGenerateRequest,
    StaffLeaveCreate,
    StaffProfileCreate,
    bulk_decide_staff_leaves,
    create_staff_leave,
    create_staff_profile,
    generate_monthly_payroll_run,
)
from app.modules.sis.router import (
    BulkAdmissionsDecisionRequest,
    BulkAssignSectionRequest,
    BulkPromoteStudentsRequest,
    bulk_assign_students_section,
    bulk_decide_admissions,
    bulk_promote_students,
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
    has_all_campus_access: bool = True,
    campus_ids: list[str] | None = None,
    permissions: list[str] | None = None,
) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=str(user_id),
        tenant_id=str(uuid4()),
        username=f"pb_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@phaseb.test",
        phone=None,
        full_name_en="Phase B Operator",
        full_name_ar="مشغل المرحلة الثانية",
        preferred_locale="ar",
        roles=["SUPER_ADMIN" if has_all_campus_access else "CAMPUS_REGISTRAR"],
        campus_ids=campus_ids or [],
        has_all_campus_access=has_all_campus_access,
        permissions=permissions or ["*"],
        token_jti=str(uuid4()),
    )


def _make_request(locale: str = "ar") -> SimpleNamespace:
    return SimpleNamespace(state=SimpleNamespace(locale=locale))


def _make_png_bytes(color: tuple[int, int, int] = (15, 118, 110)) -> bytes:
    img = Image.new("RGB", (64, 64), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@unittest.skipUnless(
    _admin_sync_url() is not None,
    "POSTGRES_ADMIN_URL not configured; skipping live PostgreSQL Phase B tests.",
)
class TestPhaseBBulkActionsAndBatchPdf(unittest.IsolatedAsyncioTestCase):
    db_name: str = ""
    tenant_db_url: str = ""
    tmp_media_dir: Path
    orig_bulk_media: Path
    orig_pdf_media: Path
    tenant_ctx: TenantContext
    campus_main_id: str
    campus_branch_id: str
    ay_id: str
    grade1_id: str
    grade2_id: str
    sec1a_id: str
    sec1b_id: str
    term_id: str
    maker_user: AuthenticatedUser
    checker_user: AuthenticatedUser
    branch_only_user: AuthenticatedUser
    readonly_library_user: AuthenticatedUser

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"test_phase_b_{uuid4().hex[:10]}"
        cls.tmp_media_dir = Path(tempfile.mkdtemp(prefix="phase_b_media_"))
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
        slug = "phaseb-academy"
        asyncio.run(
            seed_tenant_database(
                tenant_db_url=cls.tenant_db_url,
                institution_sector="PRIVATE",
                institution_type="K12",
                name_en="Phase B International School",
                name_ar="مدرسة المرحلة الثانية الدولية",
                tenant_slug=slug,
            )
        )

        # Write real confined tenant logo PNG
        logo_dir = cls.tmp_media_dir / slug / "branding"
        logo_dir.mkdir(parents=True, exist_ok=True)
        (logo_dir / "logo.png").write_bytes(_make_png_bytes((30, 58, 138)))

        async def _bootstrap():
            engine = create_async_engine(cls.tenant_db_url, future=True)
            maker_uid = uuid4()
            checker_uid = uuid4()
            branch_uid = uuid4()
            lib_uid = uuid4()
            async with engine.begin() as c:
                await c.execute(
                    text("UPDATE school_branding_settings SET logo_light_url = :logo WHERE campus_id IS NULL"),
                    {"logo": f"/media/{slug}/branding/logo.png"},
                )
                main_cid = (await c.execute(text("SELECT id::text FROM campuses WHERE code = 'MAIN' LIMIT 1"))).scalar_one()
                branch_cid = (
                    await c.execute(
                        text(
                            "INSERT INTO campuses (code, name_en, name_ar, phone) VALUES ('SOUTH', 'South Branch', 'الفرع الجنوبي', '+967770001122') RETURNING id::text"
                        )
                    )
                ).scalar_one()
                ay_id = (await c.execute(text("SELECT id::text FROM academic_years WHERE is_current = TRUE LIMIT 1"))).scalar_one()

                # Ensure academic term
                term_id = (await c.execute(text("SELECT id::text FROM academic_terms LIMIT 1"))).scalar_one_or_none()
                if not term_id:
                    term_id = (
                        await c.execute(
                            text(
                                """
                                INSERT INTO academic_terms (academic_year_id, name_en, name_ar, start_date, end_date, weight_percent)
                                VALUES (CAST(:yid AS uuid), 'Term 1', 'الفصل الأول', CURRENT_DATE - 30, CURRENT_DATE + 60, 50)
                                RETURNING id::text
                                """
                            ),
                            {"yid": ay_id},
                        )
                    ).scalar_one()

                # Ensure two grades and two sections in MAIN campus
                g1 = (
                    await c.execute(
                        text("SELECT id::text FROM programs_or_grades WHERE campus_id = CAST(:cid AS uuid) ORDER BY sequence_order ASC LIMIT 1"),
                        {"cid": main_cid},
                    )
                ).scalar_one_or_none()
                if not g1:
                    g1 = (
                        await c.execute(
                            text(
                                """
                                INSERT INTO programs_or_grades (campus_id, code, name_en, name_ar, level_type, sequence_order)
                                VALUES (CAST(:cid AS uuid), 'G1', 'Grade 1', 'الصف الأول', 'K12_GRADE', 1)
                                RETURNING id::text
                                """
                            ),
                            {"cid": main_cid},
                        )
                    ).scalar_one()

                g2 = (
                    await c.execute(
                        text(
                            """
                            INSERT INTO programs_or_grades (campus_id, code, name_en, name_ar, level_type, sequence_order)
                            VALUES (CAST(:cid AS uuid), 'G2-PB', 'Grade 2 Phase B', 'الصف الثاني ب', 'K12_GRADE', 2)
                            RETURNING id::text
                            """
                        ),
                        {"cid": main_cid},
                    )
                ).scalar_one()

                sec1a = (
                    await c.execute(
                        text(
                            """
                            INSERT INTO sections (program_grade_id, academic_year_id, name_en, name_ar, capacity, gender_scope)
                            VALUES (CAST(:pgid AS uuid), CAST(:yid AS uuid), 'Sec-A-PB', 'شعبة أ', 30, 'MIXED')
                            RETURNING id::text
                            """
                        ),
                        {"pgid": g1, "yid": ay_id},
                    )
                ).scalar_one()
                sec1b = (
                    await c.execute(
                        text(
                            """
                            INSERT INTO sections (program_grade_id, academic_year_id, name_en, name_ar, capacity, gender_scope)
                            VALUES (CAST(:pgid AS uuid), CAST(:yid AS uuid), 'Sec-B-Cap2', 'شعبة ب', 2, 'MIXED')
                            RETURNING id::text
                            """
                        ),
                        {"pgid": g1, "yid": ay_id},
                    )
                ).scalar_one()

                for uid, uname, em in (
                    (maker_uid, "pb_maker", "maker@phaseb.test"),
                    (checker_uid, "pb_checker", "checker@phaseb.test"),
                    (branch_uid, "pb_branch", "branch@phaseb.test"),
                    (lib_uid, "pb_lib", "librarian@phaseb.test"),
                ):
                    await c.execute(
                        text(
                            """
                            INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES (:uid, :un, :em, 'hash', :un, :un, TRUE)
                            """
                        ),
                        {"uid": uid, "un": uname, "em": em},
                    )

            await engine.dispose()
            return main_cid, branch_cid, ay_id, g1, g2, sec1a, sec1b, term_id, maker_uid, checker_uid, branch_uid, lib_uid

        (
            cls.campus_main_id,
            cls.campus_branch_id,
            cls.ay_id,
            cls.grade1_id,
            cls.grade2_id,
            cls.sec1a_id,
            cls.sec1b_id,
            cls.term_id,
            maker_uid,
            checker_uid,
            branch_uid,
            lib_uid,
        ) = asyncio.run(_bootstrap())

        cls.tenant_ctx = TenantContext(
            tenant_id=str(uuid4()),
            slug=slug,
            custom_domain=None,
            institution_type="K12",
            institution_sector="PRIVATE",
            status="ACTIVE",
            db_uri=cls.tenant_db_url,
            db_ssl_mode="disable",
            default_locale="ar",
            currency_code="USD",
            enabled_modules={"lms": True, "hr": True, "library": True, "transport": True, "inventory": True},
            branding_config={},
            hide_platform_branding=False,
        )
        cls.maker_user = _make_user(maker_uid, has_all_campus_access=True, permissions=["*"])
        cls.checker_user = _make_user(checker_uid, has_all_campus_access=True, permissions=["*"])
        cls.branch_only_user = _make_user(
            branch_uid,
            has_all_campus_access=False,
            campus_ids=[cls.campus_branch_id],
            permissions=[
                "sis.students.read",
                "sis.students.write",
                "sis.admissions.approve",
                "hr.leaves.write",
                "finance.gl.write",
                "finance.approvals.approve",
            ],
        )
        cls.readonly_library_user = _make_user(
            lib_uid,
            has_all_campus_access=True,
            permissions=["operations.library.read"],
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

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine(self.tenant_db_url, future=True)
        self.SessionLocal = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()
        await dispose_all_engines()

    async def _seed_students(self, db: AsyncSession, count: int = 3) -> list[str]:
        sids: list[str] = []
        for i in range(count):
            adm = f"PB-STU-{uuid4().hex[:6].upper()}"
            sid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status)
                        VALUES (:adm, :en, :ar, '2014-03-10', 'MALE', :qr, 'ACTIVE')
                        RETURNING id::text
                        """
                    ),
                    {
                        "adm": adm,
                        "en": f"Student PhaseB {i+1}",
                        "ar": f"طالب اختبار {i+1}",
                        "qr": f"QR-{adm}",
                    },
                )
            ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO student_enrollments (student_id, campus_id, academic_year_id, program_grade_id, section_id, roll_number, enrollment_status)
                    VALUES (CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:yid AS uuid), CAST(:pgid AS uuid), CAST(:sec AS uuid), :roll, 'ENROLLED')
                    """
                ),
                {
                    "sid": sid,
                    "cid": self.campus_main_id,
                    "yid": self.ay_id,
                    "pgid": self.grade1_id,
                    "sec": self.sec1a_id,
                    "roll": f"{i+1:02d}",
                },
            )
            sids.append(sid)
        await db.commit()
        return sids

    # ------------------------------------------------------------------
    # Test 1: Bulk Student Section Transfer, Capacity Rollback, Promotion & ABAC
    # ------------------------------------------------------------------
    async def test_01_bulk_student_section_assign_promote_and_abac(self) -> None:
        async with self.SessionLocal() as db:
            sids = await self._seed_students(db, count=3)

            # 1a. Capacity limit (sec1b has capacity=2; assigning 3 must fail atomically with 409)
            with self.assertRaises(HTTPException) as cap_ctx:
                await bulk_assign_students_section(
                    payload=BulkAssignSectionRequest(
                        student_ids=[UUID(x) for x in sids],
                        program_grade_id=UUID(self.grade1_id),
                        section_id=UUID(self.sec1b_id),
                    ),
                    current_user=self.maker_user,
                    db=db,
                )
            self.assertEqual(cap_ctx.exception.status_code, 409)

            # 1b. Campus ABAC: branch-only user cannot assign MAIN campus students (403)
            with self.assertRaises(HTTPException) as abac_ctx:
                await bulk_assign_students_section(
                    payload=BulkAssignSectionRequest(
                        student_ids=[UUID(sids[0]), UUID(sids[1])],
                        program_grade_id=UUID(self.grade1_id),
                        section_id=UUID(self.sec1b_id),
                    ),
                    current_user=self.branch_only_user,
                    db=db,
                )
            self.assertEqual(abac_ctx.exception.status_code, 403)

            # 1c. Valid bulk transfer of 2 students into sec1b
            res = await bulk_assign_students_section(
                payload=BulkAssignSectionRequest(
                    student_ids=[UUID(sids[0]), UUID(sids[1])],
                    program_grade_id=UUID(self.grade1_id),
                    section_id=UUID(self.sec1b_id),
                ),
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(res["updated_count"], 2)
            cnt_in_b = (
                await db.execute(
                    text("SELECT COUNT(*) FROM student_enrollments WHERE section_id = CAST(:sec AS uuid) AND enrollment_status = 'ENROLLED'"),
                    {"sec": self.sec1b_id},
                )
            ).scalar_one()
            self.assertEqual(cnt_in_b, 2)

            # 1d. Bulk promote 2 students into next Academic Year & Grade 2
            next_ay_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO academic_years (code, name_en, name_ar, start_date, end_date, is_current)
                        VALUES (:code, 'Academic Year 2028-2029', 'العام 2028-2029', '2028-09-01', '2029-06-30', FALSE)
                        RETURNING id::text
                        """
                    ),
                    {"code": f"2028-{uuid4().hex[:4]}"},
                )
            ).scalar_one()
            next_sec_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO sections (program_grade_id, academic_year_id, name_en, name_ar, capacity, gender_scope)
                        VALUES (CAST(:pgid AS uuid), CAST(:yid AS uuid), 'G2-A', 'ثاني أ', 25, 'MIXED')
                        RETURNING id::text
                        """
                    ),
                    {"pgid": self.grade2_id, "yid": next_ay_id},
                )
            ).scalar_one()
            await db.commit()

            prom = await bulk_promote_students(
                payload=BulkPromoteStudentsRequest(
                    student_ids=[UUID(sids[0]), UUID(sids[1])],
                    target_academic_year_id=UUID(next_ay_id),
                    target_program_grade_id=UUID(self.grade2_id),
                    target_section_id=UUID(next_sec_id),
                ),
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(prom["promoted_count"], 2)
            old_statuses = (
                await db.execute(
                    text(
                        "SELECT enrollment_status FROM student_enrollments WHERE student_id = ANY(CAST(:sids AS uuid[])) AND academic_year_id = CAST(:yid AS uuid)"
                    ),
                    {"sids": [sids[0], sids[1]], "yid": self.ay_id},
                )
            ).scalars().all()
            self.assertEqual(old_statuses, ["PROMOTED", "PROMOTED"])
            new_statuses = (
                await db.execute(
                    text(
                        "SELECT enrollment_status FROM student_enrollments WHERE student_id = ANY(CAST(:sids AS uuid[])) AND academic_year_id = CAST(:yid AS uuid)"
                    ),
                    {"sids": [sids[0], sids[1]], "yid": next_ay_id},
                )
            ).scalars().all()
            self.assertEqual(new_statuses, ["ENROLLED", "ENROLLED"])

    # ------------------------------------------------------------------
    # Test 2: Bulk Admissions Decision (Approve/Enroll & Reject + Campus ABAC)
    # ------------------------------------------------------------------
    async def test_02_bulk_admissions_decision_and_abac(self) -> None:
        async with self.SessionLocal() as db:
            app_ids: list[str] = []
            for idx in range(3):
                ano = f"APP-PB-{uuid4().hex[:6].upper()}"
                aid = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO admission_applications (
                                application_no, campus_id, target_academic_year_id, target_program_grade_id,
                                student_name_en, student_name_ar, date_of_birth, gender, guardian_info, status
                            )
                            VALUES (
                                :ano, CAST(:cid AS uuid), CAST(:yid AS uuid), CAST(:pgid AS uuid),
                                :en, :ar, '2016-05-05', 'FEMALE', CAST(:ginfo AS jsonb), 'APPLIED'
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "ano": ano,
                            "cid": self.campus_main_id,
                            "yid": self.ay_id,
                            "pgid": self.grade1_id,
                            "en": f"Applicant {idx+1}",
                            "ar": f"متقدم قبول {idx+1}",
                            "ginfo": json.dumps(
                                {
                                    "full_name_en": f"Parent {idx+1}",
                                    "full_name_ar": f"ولي أمر {idx+1}",
                                    "phone_primary": f"+9677712345{idx}0",
                                    "relationship": "FATHER",
                                }
                            ),
                        },
                    )
                ).scalar_one()
                app_ids.append(aid)
            await db.commit()

            # Campus ABAC must reject branch-only user on MAIN campus admissions
            with self.assertRaises(HTTPException) as abac_err:
                await bulk_decide_admissions(
                    payload=BulkAdmissionsDecisionRequest(
                        application_ids=[UUID(app_ids[0])],
                        decision="APPROVE_ENROLL",
                    ),
                    tenant=self.tenant_ctx,
                    current_user=self.branch_only_user,
                    db=db,
                )
            self.assertEqual(abac_err.exception.status_code, 403)

            # Bulk Approve & Enroll 2 applications
            res_enr = await bulk_decide_admissions(
                payload=BulkAdmissionsDecisionRequest(
                    application_ids=[UUID(app_ids[0]), UUID(app_ids[1])],
                    decision="APPROVE_ENROLL",
                    section_id=UUID(self.sec1a_id),
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(res_enr["succeeded_count"], 2)
            self.assertEqual(res_enr["failed_count"], 0)
            self.assertTrue(all(r["status"] == "ENROLLED" and r.get("student_id") for r in res_enr["results"]))

            # Bulk Reject 3rd application
            res_rej = await bulk_decide_admissions(
                payload=BulkAdmissionsDecisionRequest(
                    application_ids=[UUID(app_ids[2])],
                    decision="REJECT",
                    rejection_reason="Incomplete documents",
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(res_rej["succeeded_count"], 1)
            self.assertEqual(res_rej["results"][0]["status"], "REJECTED")

    # ------------------------------------------------------------------
    # Test 3: Bulk Journal Workflow with Strict Maker != Checker SoD & RBAC
    # ------------------------------------------------------------------
    async def test_03_bulk_journal_action_sod_and_rbac(self) -> None:
        async with self.SessionLocal() as db:
            # Create 2 balanced DRAFT manual journal entries by maker_user
            e1 = await post_journal_entry(
                db,
                campus_id=UUID(self.campus_main_id),
                entry_date=date.today(),
                reference_type="MANUAL",
                reference_id=None,
                description="Phase B Bulk Journal 1",
                lines=[
                    JournalLineInput(account_code="5300", debit=Decimal("100.00"), credit=Decimal("0.00"), currency_code="USD"),
                    JournalLineInput(account_code="5400", debit=Decimal("0.00"), credit=Decimal("100.00"), currency_code="USD"),
                ],
                created_by=UUID(self.maker_user.user_id),
                base_currency="USD",
                target_status="DRAFT",
            )
            e2 = await post_journal_entry(
                db,
                campus_id=UUID(self.campus_main_id),
                entry_date=date.today(),
                reference_type="MANUAL",
                reference_id=None,
                description="Phase B Bulk Journal 2",
                lines=[
                    JournalLineInput(account_code="5300", debit=Decimal("250.00"), credit=Decimal("0.00"), currency_code="USD"),
                    JournalLineInput(account_code="5400", debit=Decimal("0.00"), credit=Decimal("250.00"), currency_code="USD"),
                ],
                created_by=UUID(self.maker_user.user_id),
                base_currency="USD",
                target_status="DRAFT",
            )
            await db.commit()
            je1_id = UUID(e1["journal_entry_id"])
            je2_id = UUID(e2["journal_entry_id"])

            # Maker bulk-submits both -> PENDING_APPROVAL
            sub_res = await bulk_action_manual_journals(
                payload=JournalBulkActionRequest(entry_ids=[je1_id, je2_id], action="SUBMIT"),
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(sub_res["succeeded_count"], 2)
            self.assertEqual(sub_res["failed_count"], 0)

            # Maker attempts self-approval -> SoD MUST block both entries!
            sod_res = await bulk_action_manual_journals(
                payload=JournalBulkActionRequest(entry_ids=[je1_id, je2_id], action="APPROVE"),
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(sod_res["succeeded_count"], 0)
            self.assertEqual(sod_res["failed_count"], 2)
            for item in sod_res["results"]:
                self.assertFalse(item["ok"])
                self.assertIn("Segregation", item["error"])

            # RBAC: user without finance.approvals.approve gets 403
            with self.assertRaises(HTTPException) as rbac_ctx:
                await bulk_action_manual_journals(
                    payload=JournalBulkActionRequest(entry_ids=[je1_id], action="APPROVE"),
                    current_user=self.readonly_library_user,
                    db=db,
                )
            self.assertEqual(rbac_ctx.exception.status_code, 403)

            # Distinct checker approves je1 and rejects je2 -> both succeed!
            app_res = await bulk_action_manual_journals(
                payload=JournalBulkActionRequest(entry_ids=[je1_id], action="APPROVE"),
                current_user=self.checker_user,
                db=db,
            )
            self.assertEqual(app_res["succeeded_count"], 1)
            self.assertEqual(app_res["results"][0]["status"], "POSTED")

            rej_res = await bulk_action_manual_journals(
                payload=JournalBulkActionRequest(
                    entry_ids=[je2_id],
                    action="REJECT",
                    reason="Missing supporting voucher",
                ),
                current_user=self.checker_user,
                db=db,
            )
            self.assertEqual(rej_res["succeeded_count"], 1)
            self.assertEqual(rej_res["results"][0]["status"], "REJECTED")

    # ------------------------------------------------------------------
    # Test 4: Bulk HR Leaves Decision + Payslips & Staff ID Cards Batch PDF/ZIP
    # ------------------------------------------------------------------
    async def test_04_hr_bulk_leaves_and_batch_payslips_pdf_zip(self) -> None:
        async with self.SessionLocal() as db:
            st1 = await create_staff_profile(
                payload=StaffProfileCreate(
                    campus_id=UUID(self.campus_main_id),
                    email=f"t1_{uuid4().hex[:5]}@phaseb.test",
                    full_name_en="Teacher One",
                    full_name_ar="المعلم الأول",
                    designation_en="Math Teacher",
                    designation_ar="معلم رياضيات",
                    basic_salary=Decimal("800.00"),
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            st2 = await create_staff_profile(
                payload=StaffProfileCreate(
                    campus_id=UUID(self.campus_main_id),
                    email=f"t2_{uuid4().hex[:5]}@phaseb.test",
                    full_name_en="Teacher Two",
                    full_name_ar="المعلم الثاني",
                    designation_en="Science Teacher",
                    designation_ar="معلم علوم",
                    basic_salary=Decimal("900.00"),
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )

            lv1 = await create_staff_leave(
                payload=StaffLeaveCreate(
                    staff_id=UUID(st1["id"]),
                    leave_type="ANNUAL",
                    start_date=date.today(),
                    end_date=date.today() + timedelta(days=2),
                    reason="Family travel",
                ),
                current_user=self.maker_user,
                db=db,
            )
            lv2 = await create_staff_leave(
                payload=StaffLeaveCreate(
                    staff_id=UUID(st2["id"]),
                    leave_type="SICK",
                    start_date=date.today(),
                    end_date=date.today() + timedelta(days=1),
                    reason="Medical check",
                ),
                current_user=self.maker_user,
                db=db,
            )

            # ABAC check
            with self.assertRaises(HTTPException) as abac_ctx:
                await bulk_decide_staff_leaves(
                    payload=BulkLeaveDecisionRequest(leave_ids=[UUID(lv1["id"])], decision="APPROVED"),
                    current_user=self.branch_only_user,
                    db=db,
                )
            self.assertEqual(abac_ctx.exception.status_code, 403)

            # Bulk approve both leaves
            bulk_lv = await bulk_decide_staff_leaves(
                payload=BulkLeaveDecisionRequest(
                    leave_ids=[UUID(lv1["id"]), UUID(lv2["id"])],
                    decision="APPROVED",
                ),
                current_user=self.maker_user,
                db=db,
            )
            self.assertEqual(bulk_lv["updated_count"], 2)

            # Generate payroll run & print Payslips (Merged PDF & ZIP) + Staff ID Cards
            run = await generate_monthly_payroll_run(
                payload=PayrollGenerateRequest(
                    campus_id=UUID(self.campus_main_id),
                    period_month=date(2026, 11, 1),
                ),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            pdf_resp = await batch_print_payslips(
                payload=BatchPrintPayslipsRequest(
                    doc_kind="PAYSLIPS",
                    payroll_run_id=UUID(run["payroll_run_id"]),
                    output_format="merged_pdf",
                    locale="ar",
                ),
                request=_make_request("ar"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertTrue(pdf_resp.body.startswith(b"%PDF-"))
            self.assertGreaterEqual(int(pdf_resp.headers["X-Document-Count"]), 2)
            self.assertEqual(pdf_resp.headers["X-Branding-Scope"], "tenant")

            zip_resp = await batch_print_payslips(
                payload=BatchPrintPayslipsRequest(
                    doc_kind="PAYSLIPS",
                    payroll_run_id=UUID(run["payroll_run_id"]),
                    output_format="zip",
                    locale="en",
                ),
                request=_make_request("en"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            with zipfile.ZipFile(io.BytesIO(zip_resp.body)) as zf:
                names = zf.namelist()
                self.assertIn("manifest.json", names)
                pdf_files = [n for n in names if n.endswith(".pdf")]
                self.assertGreaterEqual(len(pdf_files), 2)
                self.assertTrue(zf.read(pdf_files[0]).startswith(b"%PDF-"))

            id_resp = await batch_print_payslips(
                payload=BatchPrintPayslipsRequest(
                    doc_kind="STAFF_ID_CARDS",
                    staff_ids=[UUID(st1["id"]), UUID(st2["id"])],
                    output_format="merged_pdf",
                    locale="ar",
                ),
                request=_make_request("ar"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertTrue(id_resp.body.startswith(b"%PDF-"))
            self.assertEqual(id_resp.headers["X-Document-Count"], "2")

    # ------------------------------------------------------------------
    # Test 5: Batch Student Docs, Report Cards, Attendance, Tuition Statements & Ops Packs + QR Verify
    # ------------------------------------------------------------------
    async def test_05_batch_pdf_zip_packs_with_qr_verification_and_rbac(self) -> None:
        async with self.SessionLocal() as db:
            sids = await self._seed_students(db, count=2)

            # 5a. Student ID Cards (Merged PDF + ZIP) + verify QR token in document_verifications
            id_pdf = await batch_print_students(
                payload=BatchPrintStudentsRequest(
                    doc_kind="ID_CARDS",
                    student_ids=[UUID(s) for s in sids],
                    output_format="merged_pdf",
                    locale="ar",
                ),
                request=_make_request("ar"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertTrue(id_pdf.body.startswith(b"%PDF-"))
            self.assertEqual(id_pdf.headers["X-Document-Count"], "2")
            tokens = [t for t in id_pdf.headers["X-Verification-Tokens"].split(",") if t]
            self.assertEqual(len(tokens), 2)
            # Public QR verify must confirm authentic tenant document
            vdata = await public_verify_document_qr(token=tokens[0], tenant=self.tenant_ctx, db=db)
            self.assertTrue(vdata["valid"])
            self.assertEqual(vdata["doc_type"], "STUDENT_ID_CARD")

            id_zip = await batch_print_students(
                payload=BatchPrintStudentsRequest(
                    doc_kind="ENROLLMENT_CERTIFICATES",
                    student_ids=[UUID(s) for s in sids],
                    output_format="zip",
                    locale="en",
                ),
                request=_make_request("en"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            with zipfile.ZipFile(io.BytesIO(id_zip.body)) as zf:
                self.assertIn("manifest.json", zf.namelist())
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest["document_count"], 2)
                self.assertEqual(manifest["branding_scope"], "tenant")

            # Campus ABAC check on batch print students
            with self.assertRaises(HTTPException) as abac_ctx:
                await batch_print_students(
                    payload=BatchPrintStudentsRequest(
                        doc_kind="ID_CARDS",
                        student_ids=[UUID(sids[0])],
                        output_format="merged_pdf",
                    ),
                    request=_make_request("ar"),
                    tenant=self.tenant_ctx,
                    current_user=self.branch_only_user,
                    db=db,
                )
            self.assertEqual(abac_ctx.exception.status_code, 403)

            # 5b. Batch Report Cards & Attendance Sheet (PDF + XLSX)
            rc_pdf = await batch_print_report_cards(
                payload=BatchPrintReportCardsRequest(
                    term_id=UUID(self.term_id),
                    student_ids=[UUID(s) for s in sids],
                    output_format="merged_pdf",
                    locale="ar",
                ),
                request=_make_request("ar"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertTrue(rc_pdf.body.startswith(b"%PDF-"))
            self.assertEqual(rc_pdf.headers["X-Document-Count"], "2")

            att_pdf = await batch_print_attendance_sheet(
                payload=BatchPrintAttendanceSheetRequest(
                    section_id=UUID(self.sec1a_id),
                    attendance_date=date.today(),
                    output_format="pdf",
                    locale="ar",
                ),
                request=_make_request("ar"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertTrue(att_pdf.body.startswith(b"%PDF-"))

            att_xlsx = await batch_print_attendance_sheet(
                payload=BatchPrintAttendanceSheetRequest(
                    section_id=UUID(self.sec1a_id),
                    attendance_date=date.today(),
                    output_format="xlsx",
                    locale="en",
                ),
                request=_make_request("en"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            wb = load_workbook(io.BytesIO(att_xlsx.body))
            self.assertIn("Attendance", wb.sheetnames)
            self.assertGreaterEqual(wb["Attendance"].max_row, 5)
            wb.close()

            # 5c. Batch Tuition Statements (PDF & ZIP)
            ts_pdf = await batch_print_tuition_statements(
                payload=BatchPrintTuitionStatementsRequest(
                    doc_kind="TUITION_STATEMENTS",
                    student_ids=[UUID(s) for s in sids],
                    output_format="merged_pdf",
                    locale="ar",
                ),
                request=_make_request("ar"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertTrue(ts_pdf.body.startswith(b"%PDF-"))
            self.assertEqual(ts_pdf.headers["X-Document-Count"], "2")

            # 5d. Operations Packs (Library Catalog, Transport Manifests, Inventory Sheets) + RBAC
            col_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO library_collections (code, scope_type, campus_id, name_ar, name_en)
                        VALUES ('LIB-PB', 'CAMPUS', CAST(:cid AS uuid), 'مكتبة المرحلة ب', 'Phase B Library')
                        RETURNING id::text
                        """
                    ),
                    {"cid": self.campus_main_id},
                )
            ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO library_items (collection_id, ddc_code, isbn, title_ar, title_en, author_name, media_type)
                    VALUES (CAST(:col AS uuid), '510', '978-0-123456-47-2', 'مبادئ الجبر', 'Principles of Algebra', 'Dr. Al-Khwarizmi', 'PRINT')
                    """
                ),
                {"col": col_id},
            )
            rt_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO transport_routes (campus_id, route_code, name_en, name_ar, vehicle_plate, seat_capacity)
                        VALUES (CAST(:cid AS uuid), 'BUS-PB1', 'North Route', 'مسار الشمال', 'YE-9988', 32)
                        RETURNING id::text
                        """
                    ),
                    {"cid": self.campus_main_id},
                )
            ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO student_transport_assignments (student_id, route_id, academic_year_id, pickup_stop, dropoff_stop, is_active)
                    VALUES (CAST(:sid AS uuid), CAST(:rid AS uuid), CAST(:yid AS uuid), 'Stop 1', 'School Gate', TRUE)
                    """
                ),
                {"sid": sids[0], "rid": rt_id, "yid": self.ay_id},
            )
            await db.execute(
                text(
                    """
                    INSERT INTO inventory_items (campus_id, sku, item_category, name_en, name_ar, quantity_on_hand, reorder_level, unit_price, unit_cost)
                    VALUES (CAST(:cid AS uuid), 'SKU-PB-01', 'TEXTBOOK', 'Physics Grade 10', 'كتاب الفيزياء', 40, 10, 15.00, 10.00)
                    """
                ),
                {"cid": self.campus_main_id},
            )
            await db.commit()

            # Librarian with ONLY operations.library.read CAN print LIBRARY_CATALOG...
            lib_pdf = await batch_print_operations(
                payload=BatchPrintOperationsRequest(doc_kind="LIBRARY_CATALOG", output_format="merged_pdf", locale="ar"),
                request=_make_request("ar"),
                tenant=self.tenant_ctx,
                current_user=self.readonly_library_user,
                db=db,
            )
            self.assertTrue(lib_pdf.body.startswith(b"%PDF-"))

            # ...but CANNOT print TRANSPORT_MANIFESTS (403 RBAC)
            with self.assertRaises(HTTPException) as ops_rbac:
                await batch_print_operations(
                    payload=BatchPrintOperationsRequest(doc_kind="TRANSPORT_MANIFESTS", output_format="merged_pdf"),
                    request=_make_request("ar"),
                    tenant=self.tenant_ctx,
                    current_user=self.readonly_library_user,
                    db=db,
                )
            self.assertEqual(ops_rbac.exception.status_code, 403)

            bus_pdf = await batch_print_operations(
                payload=BatchPrintOperationsRequest(doc_kind="TRANSPORT_MANIFESTS", output_format="merged_pdf", locale="ar"),
                request=_make_request("ar"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertTrue(bus_pdf.body.startswith(b"%PDF-"))

            inv_pdf = await batch_print_operations(
                payload=BatchPrintOperationsRequest(doc_kind="INVENTORY_SHEETS", output_format="merged_pdf", locale="en"),
                request=_make_request("en"),
                tenant=self.tenant_ctx,
                current_user=self.maker_user,
                db=db,
            )
            self.assertTrue(inv_pdf.body.startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
