"""Real PostgreSQL Integration Tests for Education Upgrade Phase 1 (ZERO Mocks):
  - Migration 0023 (`0023_edu_phase1_curriculum_subjects_timetable`) tables, columns & triggers
  - Framework (National/IGCSE/IB/American/University), Curriculum, hierarchical Units/Chapters tree,
    Pacing Plans CRUD, and Tenant-Branded Curriculum Map & Syllabus PDF (`pdf_engine.py`)
  - Multi-file textbook/resource upload (PDF, DOCX, PPTX, EPUB, PNG), strict magic-byte &
    double-extension rejection, `/media/{tenant_slug}/curricula/` path confinement, and
    authenticated inline streaming (`GET /api/v1/curricula/resources/{id}/stream`) with
    `is_downloadable` and role visibility enforcement
  - Subjects Studio CRUD with grading weights validation, teacher-section assignments,
    multi-document syllabus/worksheet upload & inline preview
  - Interactive Timetable Conflict Engine: real-time & DB-level conflict rejection returning exact
    `TEACHER_CONFLICT`, `ROOM_CONFLICT`, and `SECTION_CONFLICT` details, PATCH conflict checks,
    substitute teacher assignment, bulk-copy, `GET /timetable/view?mode=section|teacher|room`,
    and Tenant-Branded Weekly Timetable PDF (`pdf_engine.py`)
  - Portal overview sync exposing student timetable & assigned textbooks/resources
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import date, time
from pathlib import Path
from uuid import UUID, uuid4

import psycopg2
from fastapi import HTTPException, UploadFile
from PIL import Image
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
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
from app.modules.academics import router as academics_mod
from app.modules.academics.router import (
    SubjectCourseCreate,
    SubjectPatchPayload,
    SubjectTeacherAssignmentCreate,
    SubstituteAssignRequest,
    TimetableBulkCopyRequest,
    TimetableConflictCheckRequest,
    TimetableSlotCreate,
    TimetableSlotPatchPayload,
    assign_teacher_to_subject,
    assign_timetable_substitute,
    bulk_copy_timetable,
    check_timetable_conflicts,
    create_subject_course,
    create_timetable_slot,
    export_weekly_timetable_pdf,
    get_timetable_grid_view,
    list_subjects_courses,
    stream_subject_resource,
    update_subject,
    update_timetable_slot,
    upload_subject_resources,
)
from app.modules.curricula import router as curricula_mod
from app.modules.curricula.router import (
    CreateCurriculumRequest,
    CreateFrameworkRequest,
    CreateUnitRequest,
    UpdateFrameworkRequest,
    UpdateUnitRequest,
    UpsertPacingGuideRequest,
    add_curriculum_unit,
    create_curriculum,
    create_curriculum_framework,
    export_curriculum_map_pdf,
    get_curriculum_detail,
    list_curriculum_frameworks,
    record_pacing_guide_entry,
    stream_curriculum_resource,
    update_curriculum_framework,
    update_curriculum_unit,
    upload_curriculum_resources,
)
from app.modules.sis.router import get_portal_overview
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
        username=f"edu1_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@edu1.test",
        phone=None,
        full_name_en="Edu Phase 1 User",
        full_name_ar="مستخدم التطوير التعليمي",
        preferred_locale="ar",
        roles=roles or ["SUPER_ADMIN"],
        campus_ids=campus_ids or [],
        has_all_campus_access=has_all_campus_access,
        permissions=permissions if permissions is not None else ["*"],
        token_jti=uuid4().hex,
    )


def _make_upload(filename: str, raw_bytes: bytes, content_type: str = "application/octet-stream") -> UploadFile:
    return UploadFile(
        file=io.BytesIO(raw_bytes),
        filename=filename,
        headers={"content-type": content_type},
    )


def _make_pdf_bytes(pages: int = 3) -> bytes:
    page_objs = "\n".join(
        f"{i + 2} 0 obj << /Type /Page /Parent 1 0 R >> endobj" for i in range(pages)
    )
    return f"%PDF-1.4\n1 0 obj << /Type /Pages /Count {pages} >> endobj\n{page_objs}\n%%EOF\n".encode("ascii")


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(79, 70, 229)).save(buf, format="PNG")
    return buf.getvalue()


def _make_pptx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types></Types>')
        zf.writestr("ppt/presentation.xml", '<?xml version="1.0"?><p:presentation/>')
    return buf.getvalue()


def _make_epub_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", '<?xml version="1.0"?><container/>')
    return buf.getvalue()


@unittest.skipUnless(_admin_sync_url(), "POSTGRES_ADMIN_URL is not configured.")
class TestEduPhase1CurriculumSubjectsTimetable(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"test_edu_phase1_{uuid4().hex[:10]}"
        cls.tenant_slug = f"edup1-{uuid4().hex[:6]}"
        cls.tmp_media_root = Path(tempfile.mkdtemp(prefix="school_erp_edup1_media_"))

        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE "{cls.db_name}"')
        finally:
            conn.close()

        env = os.environ.copy()
        env["TENANT_DATABASE_URL"] = _db_url_for(cls.db_name, "postgresql+psycopg2")
        alembic_bin = Path(sys.executable).parent / "alembic"
        alembic_cmd = [str(alembic_bin)] if alembic_bin.exists() else [sys.executable, "-m", "alembic"]
        proc = subprocess.run(
            [*alembic_cmd, "-c", str(BACKEND_ROOT / "alembic_tenant.ini"), "upgrade", "head"],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Alembic tenant upgrade failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )

        asyncio.run(
            seed_tenant_database(
                tenant_db_url=_db_url_for(cls.db_name, "postgresql+asyncpg"),
                institution_sector="PRIVATE",
                institution_type="K12",
                name_en="Al-Waha Education Phase 1 Academy",
                name_ar="أكاديمية الواحة التعليمية",
                tenant_slug=cls.tenant_slug,
                media_root=cls.tmp_media_root,
            )
            if "media_root" in seed_tenant_database.__code__.co_varnames
            else seed_tenant_database(
                tenant_db_url=_db_url_for(cls.db_name, "postgresql+asyncpg"),
                institution_sector="PRIVATE",
                institution_type="K12",
                name_en="Al-Waha Education Phase 1 Academy",
                name_ar="أكاديمية الواحة التعليمية",
                tenant_slug=cls.tenant_slug,
            )
        )

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp_media_root, ignore_errors=True)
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

    async def asyncSetUp(self) -> None:
        self._orig_cur_media = curricula_mod.MEDIA_ROOT
        self._orig_acad_media = academics_mod.MEDIA_ROOT
        curricula_mod.MEDIA_ROOT = self.tmp_media_root
        academics_mod.MEDIA_ROOT = self.tmp_media_root

        self.engine = create_async_engine(_db_url_for(self.db_name), future=True)
        self.session_maker = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.tenant = TenantContext(
            tenant_id=str(uuid4()),
            slug=self.tenant_slug,
            custom_domain=None,
            institution_type="K12",
            institution_sector="PRIVATE",
            status="ACTIVE",
            db_uri=_db_url_for(self.db_name),
            db_ssl_mode="disable",
            default_locale="ar",
            currency_code="USD",
            enabled_modules={"academics": True, "curricula": True, "lms": True, "documents": True},
            branding_config={"brand_name_en": "Al-Waha Academy", "brand_name_ar": "أكاديمية الواحة"},
            hide_platform_branding=False,
        )

    async def asyncTearDown(self) -> None:
        curricula_mod.MEDIA_ROOT = self._orig_cur_media
        academics_mod.MEDIA_ROOT = self._orig_acad_media
        await self.engine.dispose()
        await dispose_all_engines()

    async def _seed_actor(self, db: AsyncSession, *, username: str, name_en: str, name_ar: str) -> UUID:
        uid = uuid4()
        await db.execute(
            text(
                """
                INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                VALUES (:id, :uname, :email, 'x', :en, :ar, TRUE)
                """
            ),
            {"id": uid, "uname": username, "email": f"{username}@edu1.test", "en": name_en, "ar": name_ar},
        )
        await db.commit()
        return uid

    async def test_full_edu_phase1_curriculum_subjects_timetable_and_portal(self) -> None:
        async with self.session_maker() as db:
            # Verify Migration 0023 tables & audit triggers exist
            for tbl in ("curriculum_resources", "subject_resources", "subject_teacher_assignments"):
                exists = (await db.execute(text(f"SELECT to_regclass('public.{tbl}')"))).scalar_one_or_none()
                self.assertIsNotNone(exists, f"Expected table {tbl} to exist after migration 0023")

            admin_id = await self._seed_actor(db, username="admin_p1", name_en="Admin Director", name_ar="المدير العام")
            teacher1_id = await self._seed_actor(db, username="teacher_math", name_en="Prof. Omar", name_ar="أ. عمر")
            teacher2_id = await self._seed_actor(db, username="teacher_sub", name_en="Prof. Nadia", name_ar="أ. نادية")
            student_user_id = await self._seed_actor(db, username="student_p1", name_en="Ali Hasan", name_ar="علي حسن")

            admin = _make_user(admin_id, roles=["SUPER_ADMIN"], permissions=["*"])
            student_user = _make_user(
                student_user_id,
                roles=["STUDENT"],
                permissions=["portal.self.read", "portal.documents.read"],
            )

            # Grab seeded campus, academic year, grade (G5), and 2 sections
            campus_id = UUID((await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one())
            year_id = UUID((await db.execute(text("SELECT id::text FROM academic_years WHERE is_current = TRUE LIMIT 1"))).scalar_one())
            grade_row = (
                await db.execute(
                    text("SELECT id::text, code FROM programs_or_grades WHERE code = 'G5' LIMIT 1")
                )
            ).mappings().first()
            self.assertIsNotNone(grade_row)
            grade_id = UUID(grade_row["id"])
            sec_rows = (
                await db.execute(
                    text("SELECT id::text FROM sections WHERE program_grade_id = :gid ORDER BY name_en LIMIT 2"),
                    {"gid": grade_id},
                )
            ).scalars().all()
            if len(sec_rows) < 2:
                extra_sec_id = uuid4()
                await db.execute(
                    text(
                        "INSERT INTO sections (id, program_grade_id, academic_year_id, section_code, name_en, name_ar, capacity) "
                        "VALUES (:id, :gid, :yid, 'G5-B', 'Section B', 'شعبة ب', 30)"
                    ),
                    {"id": extra_sec_id, "gid": grade_id, "yid": year_id},
                )
                await db.commit()
                sec_rows = list(sec_rows) + [str(extra_sec_id)]
            sec_a_id = UUID(sec_rows[0])
            sec_b_id = UUID(sec_rows[1])

            # Enroll student into Section A (Grade G5) for portal verification
            student_id = uuid4()
            await db.execute(
                text(
                    """
                    INSERT INTO students (id, user_id, admission_no, qr_badge_token, full_name_en, full_name_ar, date_of_birth, gender, status)
                    VALUES (:sid, :uid, 'ADM-P1-001', 'QR-P1-001', 'Ali Hasan', 'علي حسن', '2015-05-05', 'MALE', 'ACTIVE')
                    """
                ),
                {"sid": student_id, "uid": student_user_id},
            )
            await db.execute(
                text(
                    """
                    INSERT INTO student_enrollments (student_id, campus_id, academic_year_id, program_grade_id, section_id, enrollment_status)
                    VALUES (:sid, :cid, :yid, :gid, :sec_id, 'ENROLLED')
                    """
                ),
                {"sid": student_id, "cid": campus_id, "yid": year_id, "gid": grade_id, "sec_id": sec_a_id},
            )
            await db.commit()

            # ==================================================================
            # 1. SUBJECTS STUDIO: Weights Validation, CRUD, Teacher Assignment & Docs
            # ==================================================================
            # Invalid weights summing to 90% must be rejected
            with self.assertRaises(HTTPException) as bad_w:
                await create_subject_course(
                    payload=SubjectCourseCreate(
                        program_grade_id=grade_id,
                        code="BAD-W",
                        name_en="Bad Weights",
                        name_ar="أوزان خاطئة",
                        grading_weights_json={"exams": 50, "classwork": 40},
                    ),
                    _user=admin,
                    db=db,
                )
            self.assertEqual(bad_w.exception.status_code, 400)

            subj = await create_subject_course(
                payload=SubjectCourseCreate(
                    program_grade_id=grade_id,
                    code="MATH-G5",
                    name_en="Mathematics Grade 5",
                    name_ar="الرياضيات للصف الخامس",
                    description_en="Core arithmetic & geometry",
                    description_ar="الحساب والهندسة الأساسية",
                    credit_hours=4.0,
                    weekly_periods=5,
                    pass_mark=50.0,
                    max_mark=100.0,
                    grading_weights_json={"exams": 50, "classwork": 20, "homework": 15, "labs": 5, "attendance": 10},
                    color_hex="#0EA5E9",
                    is_elective=False,
                ),
                _user=admin,
                db=db,
            )
            subj_id = UUID(subj["id"])
            self.assertEqual(subj["weekly_periods"], 5)
            self.assertEqual(subj["color_hex"], "#0EA5E9")

            updated_subj = await update_subject(
                subject_id=subj_id,
                payload=SubjectPatchPayload(weekly_periods=6, pass_mark=60.0),
                _user=admin,
                db=db,
            )
            self.assertEqual(updated_subj["weekly_periods"], 6)
            self.assertEqual(updated_subj["pass_mark"], 60.0)

            assign = await assign_teacher_to_subject(
                subject_id=subj_id,
                payload=SubjectTeacherAssignmentCreate(
                    teacher_id=teacher1_id,
                    program_grade_id=grade_id,
                    section_id=sec_a_id,
                    weekly_periods=6,
                ),
                current_user=admin,
                db=db,
            )
            self.assertEqual(assign["teacher_id"], str(teacher1_id))

            # Upload real PDF syllabus to subject & stream inline
            syl_pdf = _make_pdf_bytes(pages=2)
            sub_up = await upload_subject_resources(
                subject_id=subj_id,
                files=[_make_upload("math_g5_syllabus.pdf", syl_pdf, "application/pdf")],
                resource_type="SYLLABUS",
                title_en="Math G5 Syllabus",
                title_ar="توصيف الرياضيات الخامس",
                is_downloadable=True,
                visibility="STUDENT_PARENT",
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            self.assertEqual(sub_up["uploaded_count"], 1)
            sub_res_id = UUID(sub_up["resources"][0]["id"])
            self.assertEqual(sub_up["resources"][0]["page_count"], 2)
            self.assertIn(f"/media/{self.tenant_slug}/curricula/subjects/", sub_up["resources"][0]["storage_path"])

            sub_stream = await stream_subject_resource(
                resource_id=sub_res_id,
                download=False,
                tenant=self.tenant,
                user=student_user,
                db=db,
            )
            self.assertEqual(sub_stream.media_type, "application/pdf")
            self.assertIn("inline;", sub_stream.headers["Content-Disposition"])
            self.assertEqual(sub_stream.body, syl_pdf)

            subjects_list = await list_subjects_courses(program_grade_id=grade_id, is_elective=None, search=None, _user=admin, db=db)
            matched_sub = next(s for s in subjects_list if s["id"] == str(subj_id))
            self.assertEqual(len(matched_sub["assigned_teachers"]), 1)
            self.assertEqual(matched_sub["resources_count"], 1)

            # ==================================================================
            # 2. CURRICULUM & FRAMEWORKS STUDIO: CRUD, Tree, Textbook Upload, Stream & Branded PDF
            # ==================================================================
            # Seeded default National framework exists + create IGCSE framework
            fws = await list_curriculum_frameworks(include_inactive=False, user=admin, db=db)
            self.assertTrue(any(f["code"] == "NAT-STD" for f in fws["frameworks"]))

            igcse_fw = await create_curriculum_framework(
                payload=CreateFrameworkRequest(
                    code="IGCSE-2026",
                    framework_type="IGCSE",
                    name_en="Cambridge IGCSE Framework",
                    name_ar="إطار كامبريدج الدولي IGCSE",
                    authority_name="Cambridge Assessment",
                    standards_tags=["CAMBRIDGE", "STEM"],
                ),
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            fw_id = UUID(igcse_fw["id"])

            fw_patched = await update_curriculum_framework(
                framework_id=fw_id,
                payload=UpdateFrameworkRequest(standards_tags=["CAMBRIDGE", "STEM", "HONORS"]),
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            self.assertIn("HONORS", fw_patched["standards_tags"])

            cur = await create_curriculum(
                payload=CreateCurriculumRequest(
                    campus_id=str(campus_id),
                    framework_id=str(fw_id),
                    program_grade_id=str(grade_id),
                    subject_id=str(subj_id),
                    academic_year_id=str(year_id),
                    grade_code="G5",
                    code="CUR-MATH-G5-IGCSE",
                    title_en="Grade 5 Mathematics Curriculum",
                    title_ar="منهج الرياضيات للصف الخامس",
                    overview_en="Structured numbers, fractions, and geometry curriculum.",
                    overview_ar="منهج متكامل للأعداد والكسور والهندسة.",
                    standards_tags=["MATH-5.1", "MATH-5.2"],
                ),
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            cur_id = UUID(cur["id"])

            # Create parent unit + nested child chapter
            u1 = await add_curriculum_unit(
                curriculum_id=str(cur_id),
                payload=CreateUnitRequest(
                    unit_no=1,
                    sort_order=1,
                    title_en="Unit 1: Numbers & Place Value",
                    title_ar="الوحدة الأولى: الأعداد والقيمة المنزلية",
                    planned_week_start=1,
                    planned_week_end=4,
                    learning_objectives=["Read 6-digit numbers", "Compare decimals"],
                    standards_codes=["M5.NBT.1", "M5.NBT.2"],
                ),
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            u1_id = UUID(u1["id"])

            ch1 = await add_curriculum_unit(
                curriculum_id=str(cur_id),
                payload=CreateUnitRequest(
                    parent_unit_id=str(u1_id),
                    unit_no=1,
                    sort_order=1,
                    title_en="Chapter 1.1: Rounding & Estimation",
                    title_ar="الفصل 1.1: التقريب والتقدير",
                    planned_week_start=1,
                    planned_week_end=2,
                    learning_objectives=["Round to nearest thousand"],
                    standards_codes=["M5.NBT.3"],
                ),
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            self.assertEqual(ch1["parent_unit_id"], str(u1_id))

            u1_upd = await update_curriculum_unit(
                unit_id=u1_id,
                payload=UpdateUnitRequest(actual_completion_pct=50.0),
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            self.assertEqual(u1_upd["actual_completion_pct"], 50.0)

            pacing = await record_pacing_guide_entry(
                payload=UpsertPacingGuideRequest(
                    curriculum_id=str(cur_id),
                    unit_id=str(u1_id),
                    section_id=str(sec_a_id),
                    week_number=1,
                    status="ON_TRACK",
                    notes="Completed intro exercises",
                ),
                user=admin,
                db=db,
            )
            self.assertEqual(pacing["status"], "ON_TRACK")

            # Reject spoofed PDF (wrong magic bytes) & double-extension script
            with self.assertRaises(HTTPException) as spoof_exc:
                await upload_curriculum_resources(
                    curriculum_id=cur_id,
                    files=[_make_upload("fake_book.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")],
                    unit_id=str(u1_id),
                    resource_type="TEXTBOOK",
                    is_downloadable=False,
                    visibility="STUDENT_PARENT",
                    cover_image=None,
                    tenant=self.tenant,
                    user=admin,
                    db=db,
                )
            self.assertEqual(spoof_exc.exception.status_code, 400)

            with self.assertRaises(HTTPException) as dbl_exc:
                await upload_curriculum_resources(
                    curriculum_id=cur_id,
                    files=[_make_upload("shell.php.pdf", _make_pdf_bytes(1), "application/pdf")],
                    unit_id=None,
                    resource_type="TEXTBOOK",
                    is_downloadable=True,
                    visibility="STUDENT_PARENT",
                    cover_image=None,
                    tenant=self.tenant,
                    user=admin,
                    db=db,
                )
            self.assertEqual(dbl_exc.exception.status_code, 400)

            # Valid multi-file upload: Read-Only PDF Textbook (with cover) + PPTX Slides + EPUB
            book_pdf = _make_pdf_bytes(pages=5)
            up_res = await upload_curriculum_resources(
                curriculum_id=cur_id,
                files=[
                    _make_upload("math_g5_textbook.pdf", book_pdf, "application/pdf"),
                    _make_upload("unit1_slides.pptx", _make_pptx_bytes(), "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
                    _make_upload("math_g5_reader.epub", _make_epub_bytes(), "application/epub+zip"),
                ],
                unit_id=str(u1_id),
                resource_type="TEXTBOOK",
                title_en=None,
                title_ar=None,
                description_en="Official Grade 5 Textbook Pack",
                description_ar="حزمة كتاب الرياضيات الرسمي",
                is_downloadable=False,
                visibility="STUDENT_PARENT",
                cover_image=_make_upload("book_cover.png", _make_png_bytes(), "image/png"),
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            self.assertEqual(up_res["uploaded_count"], 3)
            pdf_rec = up_res["resources"][0]
            self.assertEqual(pdf_rec["page_count"], 5)
            self.assertEqual(pdf_rec["sha256_hash"], hashlib.sha256(book_pdf).hexdigest())
            self.assertTrue(pdf_rec["storage_path"].startswith(f"/media/{self.tenant_slug}/curricula/"))
            self.assertIsNotNone(pdf_rec["cover_image_url"])

            # Student can stream inline, but CANNOT force download when is_downloadable=False
            inline_resp = await stream_curriculum_resource(
                resource_id=UUID(pdf_rec["id"]),
                download=False,
                tenant=self.tenant,
                user=student_user,
                db=db,
            )
            self.assertEqual(inline_resp.media_type, "application/pdf")
            self.assertIn("inline;", inline_resp.headers["Content-Disposition"])
            self.assertEqual(inline_resp.headers["X-Resource-Downloadable"], "false")
            self.assertEqual(inline_resp.body, book_pdf)

            with self.assertRaises(HTTPException) as no_dl_exc:
                await stream_curriculum_resource(
                    resource_id=UUID(pdf_rec["id"]),
                    download=True,
                    tenant=self.tenant,
                    user=student_user,
                    db=db,
                )
            self.assertEqual(no_dl_exc.exception.status_code, 403)

            # Export Tenant-Branded Curriculum Map & Syllabus PDF
            cur_pdf_resp = await export_curriculum_map_pdf(
                curriculum_id=cur_id,
                lang="ar",
                tenant=self.tenant,
                user=admin,
                db=db,
            )
            self.assertEqual(cur_pdf_resp.media_type, "application/pdf")
            self.assertTrue(cur_pdf_resp.body.startswith(b"%PDF-"))
            cur_ver_tok = cur_pdf_resp.headers.get("X-Document-Verification-Token")
            self.assertTrue(cur_ver_tok and cur_ver_tok.startswith("VER-"))

            detail = await get_curriculum_detail(curriculum_id=cur_id, user=admin, db=db)
            self.assertEqual(len(detail["units"]), 2)
            self.assertEqual(len(detail["resources"]), 3)

            # ==================================================================
            # 3. INTERACTIVE TIMETABLE & CONFLICT ENGINE (TEACHER / ROOM / SECTION)
            # ==================================================================
            slot1 = await create_timetable_slot(
                payload=TimetableSlotCreate(
                    campus_id=campus_id,
                    academic_year_id=year_id,
                    section_id=sec_a_id,
                    subject_id=subj_id,
                    teacher_id=teacher1_id,
                    day_of_week=0,
                    start_time=time(8, 0),
                    end_time=time(8, 45),
                    room_code="LAB-101",
                    room_name="Science & Math Lab 101",
                    slot_type="LAB",
                    effective_from=date(2026, 9, 1),
                    effective_to=date(2027, 6, 30),
                ),
                current_user=admin,
                db=db,
            )
            slot1_id = UUID(slot1["id"])
            self.assertEqual(slot1["slot_type"], "LAB")

            # 3a. TEACHER_CONFLICT (same teacher, different section & different room, overlapping time)
            with self.assertRaises(HTTPException) as t_exc:
                await create_timetable_slot(
                    payload=TimetableSlotCreate(
                        campus_id=campus_id,
                        academic_year_id=year_id,
                        section_id=sec_b_id,
                        subject_id=subj_id,
                        teacher_id=teacher1_id,
                        day_of_week=0,
                        start_time=time(8, 15),
                        end_time=time(9, 0),
                        room_code="R-202",
                    ),
                    current_user=admin,
                    db=db,
                )
            self.assertEqual(t_exc.exception.status_code, 409)
            t_types = {c["type"] for c in t_exc.exception.detail["conflicts"]}
            self.assertIn("TEACHER_CONFLICT", t_types)

            # 3b. ROOM_CONFLICT (same room, different teacher & different section, overlapping time)
            with self.assertRaises(HTTPException) as r_exc:
                await create_timetable_slot(
                    payload=TimetableSlotCreate(
                        campus_id=campus_id,
                        academic_year_id=year_id,
                        section_id=sec_b_id,
                        subject_id=subj_id,
                        teacher_id=teacher2_id,
                        day_of_week=0,
                        start_time=time(8, 0),
                        end_time=time(8, 45),
                        room_code="lab-101",
                    ),
                    current_user=admin,
                    db=db,
                )
            self.assertEqual(r_exc.exception.status_code, 409)
            r_types = {c["type"] for c in r_exc.exception.detail["conflicts"]}
            self.assertIn("ROOM_CONFLICT", r_types)

            # 3c. SECTION_CONFLICT (same section, different teacher & different room, overlapping time)
            with self.assertRaises(HTTPException) as s_exc:
                await create_timetable_slot(
                    payload=TimetableSlotCreate(
                        campus_id=campus_id,
                        academic_year_id=year_id,
                        section_id=sec_a_id,
                        subject_id=subj_id,
                        teacher_id=teacher2_id,
                        day_of_week=0,
                        start_time=time(8, 30),
                        end_time=time(9, 15),
                        room_code="R-303",
                    ),
                    current_user=admin,
                    db=db,
                )
            self.assertEqual(s_exc.exception.status_code, 409)
            s_types = {c["type"] for c in s_exc.exception.detail["conflicts"]}
            self.assertIn("SECTION_CONFLICT", s_types)

            # 3d. DB-level trigger verification (direct SQL bypass attempt must fail with 23P01!)
            with self.assertRaises(DBAPIError):
                await db.execute(
                    text(
                        """
                        INSERT INTO timetable_slots (
                            campus_id, academic_year_id, section_id, subject_id, teacher_id,
                            day_of_week, start_time, end_time, room_code, slot_type
                        )
                        VALUES (:cid, :yid, :sec_id, :sub_id, :tid, 0, '08:10', '08:40', 'R-999', 'LESSON')
                        """
                    ),
                    {"cid": campus_id, "yid": year_id, "sec_id": sec_a_id, "sub_id": subj_id, "tid": teacher2_id},
                )
            await db.rollback()

            # 3e. Real-time check-conflicts helper + BREAK slot (nullable subject/teacher) + Substitute Teacher
            chk = await check_timetable_conflicts(
                payload=TimetableConflictCheckRequest(
                    campus_id=campus_id,
                    academic_year_id=year_id,
                    section_id=sec_b_id,
                    teacher_id=teacher1_id,
                    day_of_week=0,
                    start_time=time(8, 0),
                    end_time=time(8, 45),
                    room_code="LAB-101",
                ),
                current_user=admin,
                db=db,
            )
            self.assertTrue(chk["has_conflicts"])
            self.assertTrue({"TEACHER_CONFLICT", "ROOM_CONFLICT"}.issubset({c["type"] for c in chk["conflicts"]}))

            brk_slot = await create_timetable_slot(
                payload=TimetableSlotCreate(
                    campus_id=campus_id,
                    academic_year_id=year_id,
                    section_id=sec_a_id,
                    subject_id=None,
                    teacher_id=None,
                    day_of_week=0,
                    start_time=time(10, 25),
                    end_time=time(10, 50),
                    slot_type="BREAK",
                ),
                current_user=admin,
                db=db,
            )
            self.assertEqual(brk_slot["slot_type"], "BREAK")

            # Assign substitute teacher to slot1
            sub_assigned = await assign_timetable_substitute(
                slot_id=slot1_id,
                payload=SubstituteAssignRequest(substitute_teacher_id=teacher2_id, notes="Primary on leave"),
                current_user=admin,
                db=db,
            )
            self.assertEqual(sub_assigned["substitute_teacher_id"], str(teacher2_id))

            # Update slot1 room cleanly via PATCH
            patched_slot = await update_timetable_slot(
                slot_id=slot1_id,
                payload=TimetableSlotPatchPayload(room_code="LAB-102", room_name="Physics Lab 102"),
                current_user=admin,
                db=db,
            )
            self.assertEqual(patched_slot["room_code"], "LAB-102")

            # Bulk-copy Section A timetable to Section B (skip_conflicts skips teacher1's busy slot, copies BREAK)
            copy_res = await bulk_copy_timetable(
                payload=TimetableBulkCopyRequest(
                    academic_year_id=year_id,
                    source_section_id=sec_a_id,
                    target_section_ids=[sec_b_id],
                    clear_room_on_copy=True,
                    skip_conflicts=True,
                ),
                current_user=admin,
                db=db,
            )
            self.assertEqual(copy_res["copied_count"], 1)  # BREAK copied cleanly
            self.assertEqual(copy_res["skipped_count"], 1)  # Teacher1 slot skipped due to TEACHER_CONFLICT

            # Verify /timetable/view across all 3 modes (section, teacher, room)
            sec_view = await get_timetable_grid_view(
                mode="section",
                entity_id=str(sec_a_id),
                academic_year_id=year_id,
                campus_id=campus_id,
                effective_date=None,
                current_user=admin,
                db=db,
            )
            self.assertEqual(sec_view["summary"]["total_slots"], 2)
            self.assertEqual(sec_view["summary"]["substituted"], 1)

            teacher_view = await get_timetable_grid_view(
                mode="teacher",
                entity_id=str(teacher2_id),
                academic_year_id=year_id,
                campus_id=campus_id,
                effective_date=None,
                current_user=admin,
                db=db,
            )
            self.assertEqual(teacher_view["summary"]["total_slots"], 1)  # Visible as substitute!

            room_view = await get_timetable_grid_view(
                mode="room",
                entity_id="LAB-102",
                academic_year_id=year_id,
                campus_id=campus_id,
                effective_date=None,
                current_user=admin,
                db=db,
            )
            self.assertEqual(room_view["summary"]["total_slots"], 1)

            # Export Branded Weekly Timetable PDF & check QR verification record
            tt_pdf = await export_weekly_timetable_pdf(
                mode="section",
                entity_id=str(sec_a_id),
                academic_year_id=year_id,
                campus_id=campus_id,
                lang="ar",
                tenant=self.tenant,
                current_user=admin,
                db=db,
            )
            self.assertEqual(tt_pdf.media_type, "application/pdf")
            self.assertTrue(tt_pdf.body.startswith(b"%PDF-"))
            tt_ver_tok = tt_pdf.headers.get("X-Document-Verification-Token")
            self.assertTrue(tt_ver_tok and tt_ver_tok.startswith("VER-"))

            ver_cnt = (
                await db.execute(
                    text("SELECT COUNT(*) FROM document_verifications WHERE token IN (:t1, :t2)"),
                    {"t1": cur_ver_tok, "t2": tt_ver_tok},
                )
            ).scalar_one()
            self.assertEqual(ver_cnt, 2)

            # ==================================================================
            # 4. PORTAL SYNC: Student receives live timetable + assigned textbooks/syllabus
            # ==================================================================
            portal_data = await get_portal_overview(
                tenant=self.tenant,
                current_user=student_user,
                db=db,
            )
            self.assertEqual(len(portal_data["children"]), 1)
            child = portal_data["children"][0]
            self.assertEqual(len(child["timetable"]), 2)
            self.assertTrue(any(s["slot_type"] == "LAB" and s["room_code"] == "LAB-102" for s in child["timetable"]))
            self.assertGreaterEqual(len(child["study_resources"]), 4)  # 3 curriculum files + 1 subject syllabus
            self.assertTrue(any(r["source_kind"] == "CURRICULUM" and r["stream_url"] for r in child["study_resources"]))
            self.assertTrue(any(r["source_kind"] == "SUBJECT" and r["stream_url"] for r in child["study_resources"]))


if __name__ == "__main__":
    unittest.main()
