"""Real PostgreSQL Integration Tests for Education Upgrade Phase 2 (ZERO Mocks):
  - Migration 0024 (`0024_edu_phase2_lms_live_video_studio`) tables, columns & audit triggers
  - Structured LMS Course -> Module -> Lesson -> Assignment submission & grading -> Q&A -> Analytics
  - Video Media Studio: MP4/WebM magic-byte validation, double-extension rejection, thumbnail & VTT subtitles,
    HTTP Range byte-range streaming (`206 Partial Content`), external YouTube registration, watch heartbeats
  - Live Video Classroom lifecycle: SCHEDULED -> LIVE -> host control toggles -> student join/heartbeat ->
    daily attendance sync -> ENDED -> recording attached to Media Studio & Course Lesson
  - Strict Tenant Isolation (cross-tenant media blocked), Campus ABAC, and Student/Portal Isolation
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
from datetime import datetime, timedelta, timezone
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
from starlette.requests import Request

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
from app.modules.lms import router as lms_mod
from app.modules.lms.router import (
    attach_live_session_recording,
    create_course_discussion,
    create_discussion_reply,
    create_live_session,
    create_lms_assignment,
    create_lms_course,
    create_lms_lesson,
    create_lms_module,
    download_assignment_submission_file,
    end_live_session,
    get_course_analytics,
    get_live_session_detail,
    get_lms_analytics_overview,
    get_lms_course_detail,
    get_lms_grading_queue,
    get_media_video_subtitles,
    get_media_video_thumbnail,
    get_portal_my_courses,
    grade_lms_assignment_submission,
    heartbeat_live_session,
    list_course_discussions,
    list_live_sessions,
    list_lms_courses,
    list_media_studio_videos,
    moderate_discussion,
    post_join_live_session,
    record_video_watch_heartbeat,
    register_external_media_video,
    reorder_course_modules,
    reorder_module_lessons,
    start_live_session,
    stream_media_studio_video,
    toggle_live_session_control,
    upload_assignment_submission_file,
    upload_course_cover_image,
    upload_media_studio_video,
)
from app.modules.lms.schemas import (
    AssignmentCreate,
    CourseCreate,
    DiscussionCreate,
    DiscussionModeratePayload,
    DiscussionReplyCreate,
    GradeAssignmentPayload,
    LessonCreate,
    LiveSessionAttachRecordingPayload,
    LiveSessionCreate,
    LiveSessionToggleControlPayload,
    MediaVideoCreate,
    ModuleCreate,
    ReorderIdsPayload,
    VideoChapterItem,
    VideoWatchHeartbeatPayload,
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
        username=f"edu2_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@edu2.test",
        phone=None,
        full_name_en="Edu Phase 2 User",
        full_name_ar="مستخدم المرحلة الثانية",
        preferred_locale="ar",
        roles=roles or ["SUPER_ADMIN"],
        campus_ids=campus_ids or [],
        has_all_campus_access=has_all_campus_access,
        permissions=permissions if permissions is not None else ["*"],
        token_jti=uuid4().hex,
    )


def _make_upload(filename: str, content: bytes, content_type: str) -> UploadFile:
    return UploadFile(
        file=io.BytesIO(content),
        filename=filename,
        headers={"content-type": content_type},
    )


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(30, 64, 175)).save(buf, format="PNG")
    return buf.getvalue()


def _make_valid_mp4_bytes(payload_size: int = 16384) -> bytes:
    # ISO BMFF ftyp box (20 bytes) + deterministic mdat payload for byte-range checks
    ftyp = b"\x00\x00\x00\x14ftypisom\x00\x00\x02\x00isom"
    body = bytes((i % 251) for i in range(payload_size))
    return ftyp + body


def _make_pdf_bytes() -> bytes:
    return b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n3 0 obj << /Type /Page /Parent 2 0 R >> endobj\n%%EOF\n"


def _make_request(range_header: str | None = None) -> Request:
    headers = []
    if range_header is not None:
        headers.append((b"range", range_header.encode("ascii")))
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/lms/videos/stream",
            "headers": headers,
        }
    )


async def _collect_streaming_body(resp) -> bytes:
    chunks: list[bytes] = []
    async for chunk in resp.body_iterator:
        chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode("utf-8"))
    return b"".join(chunks)


@unittest.skipUnless(_admin_sync_url(), "POSTGRES_ADMIN_URL not configured")
class TestEduPhase2LmsLiveVideoStudioIntegration(unittest.TestCase):
    db_name: str
    tenant_slug: str
    media_tmpdir: Path
    orig_media_root: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"school_erp_edu2_test_{uuid4().hex[:10]}"
        cls.tenant_slug = f"edu2-{uuid4().hex[:8]}"
        cls.media_tmpdir = Path(tempfile.mkdtemp(prefix="edu2_media_"))
        cls.orig_media_root = lms_mod.MEDIA_ROOT
        lms_mod.MEDIA_ROOT = cls.media_tmpdir

        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE "{cls.db_name}"')
        finally:
            conn.close()

        env = os.environ.copy()
        env["TENANT_DATABASE_URL"] = _db_url_for(cls.db_name, "postgresql+psycopg2")
        env["MEDIA_ROOT"] = str(cls.media_tmpdir)
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                str(BACKEND_ROOT / "alembic_tenant.ini"),
                "upgrade",
                "head",
            ],
            cwd=str(BACKEND_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Tenant alembic upgrade head failed:\n{proc.stdout}\n{proc.stderr}")

        asyncio.run(
            seed_tenant_database(
                _db_url_for(cls.db_name, "postgresql+asyncpg"),
                institution_sector="PRIVATE",
                institution_type="K12",
                name_en="Al-Waha Edu Phase 2 Academy",
                name_ar="أكاديمية الواحة - المرحلة الثانية",
                tenant_slug=cls.tenant_slug,
            )
        )

    @classmethod
    def tearDownClass(cls) -> None:
        lms_mod.MEDIA_ROOT = cls.orig_media_root
        try:
            asyncio.run(dispose_all_engines())
        except Exception:
            pass
        shutil.rmtree(cls.media_tmpdir, ignore_errors=True)
        try:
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
        except Exception:
            pass

    def _run(self, coro):
        async def _wrapped():
            engine = create_async_engine(_db_url_for(self.db_name), future=True)
            session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
            try:
                async with session_factory() as session:
                    return await coro(session)
            finally:
                await engine.dispose()

        return asyncio.run(_wrapped())

    def test_end_to_end_lms_video_studio_live_classrooms_and_isolation(self) -> None:
        async def _scenario(db: AsyncSession) -> None:
            tenant = TenantContext(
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
                enabled_modules={"lms": True, "academics": True},
                branding_config={"brand_name_en": "Al-Waha Academy", "brand_name_ar": "أكاديمية الواحة"},
                hide_platform_branding=False,
            )
            other_tenant = TenantContext(
                tenant_id=str(uuid4()),
                slug="other-school",
                custom_domain=None,
                institution_type="K12",
                institution_sector="PRIVATE",
                status="ACTIVE",
                db_uri=_db_url_for(self.db_name),
                db_ssl_mode="disable",
                default_locale="ar",
                currency_code="USD",
                enabled_modules={"lms": True},
                branding_config={},
                hide_platform_branding=False,
            )

            # 1. Verify Migration 0024+ head & triggers
            ver = (await db.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
            self.assertIn(
                ver,
                {
                    "0024_edu_phase2_lms_live_video_studio",
                    "0025_edu_phase3_exams_ai_proctoring_gradebook",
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
            trig_count = int(
                (
                    await db.execute(
                        text(
                            """
                            SELECT COUNT(*) FROM pg_trigger
                            WHERE tgname IN (
                                'trg_audit_media_studio_videos',
                                'trg_audit_lms_courses',
                                'trg_audit_lms_modules',
                                'trg_audit_lms_lessons',
                                'trg_audit_lms_assignments',
                                'trg_audit_lms_live_sessions',
                                'trg_audit_lms_live_attendance'
                            )
                            """
                        )
                    )
                ).scalar_one()
            )
            self.assertEqual(trig_count, 7)

            # Prepare campus, academic year, term, grade, section, subject, teacher, 2 students
            campus_id = (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
            ay_id = (await db.execute(text("SELECT id::text FROM academic_years LIMIT 1"))).scalar_one()
            term_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO academic_terms (academic_year_id, name_en, name_ar, start_date, end_date)
                        VALUES (CAST(:ay AS uuid), 'Term 1', 'الفصل الأول', '2026-09-01', '2027-01-15')
                        RETURNING id::text
                        """
                    ),
                    {"ay": ay_id},
                )
            ).scalar_one()
            grade_id = (
                await db.execute(text("SELECT id::text FROM programs_or_grades WHERE code = 'G7' LIMIT 1"))
            ).scalar_one()
            section_id = (
                await db.execute(
                    text("SELECT id::text FROM sections WHERE program_grade_id = CAST(:gid AS uuid) LIMIT 1"),
                    {"gid": grade_id},
                )
            ).scalar_one()
            subject_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO subjects_courses (program_grade_id, code, name_en, name_ar)
                        VALUES (CAST(:gid AS uuid), 'PHY-7', 'Physics G7', 'الفيزياء سابع')
                        RETURNING id::text
                        """
                    ),
                    {"gid": grade_id},
                )
            ).scalar_one()

            teacher_uid = uuid4()
            student1_uid = uuid4()
            student2_uid = uuid4()
            for uid, uname, name_en, name_ar in [
                (teacher_uid, "teacher_edu2", "Dr. Tariq", "د. طارق"),
                (student1_uid, "student1_edu2", "Omar Student", "عمر الطالب"),
                (student2_uid, "student2_edu2", "Sara Student", "سارة الطالبة"),
            ]:
                await db.execute(
                    text(
                        """
                        INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (CAST(:id AS uuid), :u, :e, 'pbkdf2_test_hash', :en, :ar, TRUE)
                        """
                    ),
                    {"id": str(uid), "u": uname, "e": f"{uname}@test.edu", "en": name_en, "ar": name_ar},
                )

            student1_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (user_id, admission_no, qr_badge_token, full_name_en, full_name_ar, date_of_birth, gender, status)
                        VALUES (CAST(:uid AS uuid), 'ADM-EDU2-01', :qr, 'Omar Student', 'عمر الطالب', '2014-05-01', 'MALE', 'ACTIVE')
                        RETURNING id::text
                        """
                    ),
                    {"uid": str(student1_uid), "qr": f"QR-{uuid4().hex[:12]}"},
                )
            ).scalar_one()
            student2_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (user_id, admission_no, qr_badge_token, full_name_en, full_name_ar, date_of_birth, gender, status)
                        VALUES (CAST(:uid AS uuid), 'ADM-EDU2-02', :qr, 'Sara Student', 'سارة الطالبة', '2014-06-01', 'FEMALE', 'ACTIVE')
                        RETURNING id::text
                        """
                    ),
                    {"uid": str(student2_uid), "qr": f"QR-{uuid4().hex[:12]}"},
                )
            ).scalar_one()
            for sid in (student1_id, student2_id):
                await db.execute(
                    text(
                        """
                        INSERT INTO student_enrollments (
                            student_id, campus_id, academic_year_id, program_grade_id, section_id, enrollment_status
                        )
                        VALUES (
                            CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid),
                            CAST(:gid AS uuid), CAST(:sec AS uuid), 'ENROLLED'
                        )
                        """
                    ),
                    {"sid": sid, "cid": campus_id, "ay": ay_id, "gid": grade_id, "sec": section_id},
                )
            await db.commit()

            teacher = _make_user(teacher_uid, roles=["TEACHER"], permissions=["lms.*", "academics.*"])
            student1 = _make_user(
                student1_uid,
                roles=["STUDENT"],
                permissions=["portal.self.read", "lms.courses.read", "lms.live.join", "lms.videos.read", "lms.assignments.submit"],
                has_all_campus_access=False,
                campus_ids=[campus_id],
            )
            student2 = _make_user(
                student2_uid,
                roles=["STUDENT"],
                permissions=["portal.self.read", "lms.courses.read", "lms.live.join", "lms.videos.read", "lms.assignments.submit"],
                has_all_campus_access=False,
                campus_ids=[campus_id],
            )

            # ------------------------------------------------------------------
            # 2. Video Media Studio: Magic-Byte Validation + Upload + HTTP 206 Byte-Range Streaming
            # ------------------------------------------------------------------
            # Reject fake MP4 (PHP payload disguised as .mp4)
            with self.assertRaises(HTTPException) as bad_mp4:
                await upload_media_studio_video(
                    file=_make_upload("fake.mp4", b"<?php echo 'pwned'; ?>", "video/mp4"),
                    title_en="Bad Video",
                    title_ar="فيديو خاطئ",
                    description_en=None,
                    description_ar=None,
                    subject_id=None,
                    grade_id=None,
                    teacher_id=None,
                    campus_id=None,
                    duration_seconds=0,
                    chapters_json="[]",
                    transcript_text=None,
                    visibility="STUDENT_PARENT",
                    is_published=True,
                    thumbnail=None,
                    subtitle=None,
                    tenant=tenant,
                    current_user=teacher,
                    db=db,
                )
            self.assertEqual(bad_mp4.exception.status_code, 400)

            # Reject double extension
            with self.assertRaises(HTTPException) as bad_ext:
                await upload_media_studio_video(
                    file=_make_upload("shell.php.mp4", _make_valid_mp4_bytes(1024), "video/mp4"),
                    title_en="Double Ext",
                    title_ar="امتداد مزدوج",
                    description_en=None,
                    description_ar=None,
                    subject_id=None,
                    grade_id=None,
                    teacher_id=None,
                    campus_id=None,
                    duration_seconds=0,
                    chapters_json="[]",
                    transcript_text=None,
                    visibility="STUDENT_PARENT",
                    is_published=True,
                    thumbnail=None,
                    subtitle=None,
                    tenant=tenant,
                    current_user=teacher,
                    db=db,
                )
            self.assertEqual(bad_ext.exception.status_code, 400)

            mp4_bytes = _make_valid_mp4_bytes(16384)
            vtt_bytes = b"WEBVTT\n\n00:00:00.000 --> 00:00:05.000\nWelcome to Physics!\n"
            uploaded_vid = await upload_media_studio_video(
                file=_make_upload("newton_laws.mp4", mp4_bytes, "video/mp4"),
                title_en="Newton Laws of Motion",
                title_ar="قوانين نيوتن للحركة",
                description_en="Core mechanics lecture",
                description_ar="محاضرة الميكانيكا الأساسية",
                subject_id=UUID(subject_id),
                grade_id=UUID(grade_id),
                teacher_id=teacher_uid,
                campus_id=UUID(campus_id),
                duration_seconds=600,
                chapters_json='[{"time_seconds":0,"title_en":"Intro","title_ar":"مقدمة"},{"time_seconds":180,"title_en":"First Law","title_ar":"القانون الأول"}]',
                transcript_text="Force equals mass times acceleration.",
                visibility="STUDENT_PARENT",
                is_published=True,
                thumbnail=_make_upload("thumb.png", _make_png_bytes(), "image/png"),
                subtitle=_make_upload("en.vtt", vtt_bytes, "text/vtt"),
                tenant=tenant,
                current_user=teacher,
                db=db,
            )
            vid_id = UUID(uploaded_vid["id"])
            self.assertTrue(uploaded_vid["storage_path"].startswith(f"/media/{self.tenant_slug}/videos/"))
            self.assertEqual(uploaded_vid["size_bytes"], len(mp4_bytes))

            # HTTP Range Byte-Range Streaming -> 206 Partial Content
            resp_206 = await stream_media_studio_video(
                vid_id,
                _make_request("bytes=0-1023"),
                tenant=tenant,
                current_user=student1,
                db=db,
            )
            self.assertEqual(resp_206.status_code, 206)
            self.assertEqual(resp_206.headers["accept-ranges"], "bytes")
            self.assertEqual(resp_206.headers["content-range"], f"bytes 0-1023/{len(mp4_bytes)}")
            self.assertEqual(resp_206.headers["content-length"], "1024")
            slice_bytes = await _collect_streaming_body(resp_206)
            self.assertEqual(slice_bytes, mp4_bytes[:1024])

            # Mid-file scrub range -> 206 Partial Content
            resp_mid = await stream_media_studio_video(
                vid_id,
                _make_request("bytes=4096-5119"),
                tenant=tenant,
                current_user=student1,
                db=db,
            )
            self.assertEqual(resp_mid.status_code, 206)
            mid_bytes = await _collect_streaming_body(resp_mid)
            self.assertEqual(mid_bytes, mp4_bytes[4096:5120])

            # Out-of-bounds range -> 416
            with self.assertRaises(HTTPException) as bad_range:
                await stream_media_studio_video(
                    vid_id,
                    _make_request("bytes=999999-1000000"),
                    tenant=tenant,
                    current_user=student1,
                    db=db,
                )
            self.assertEqual(bad_range.exception.status_code, 416)

            # Cross-tenant isolation check -> 403 Forbidden
            with self.assertRaises(HTTPException) as xtenant:
                await stream_media_studio_video(
                    vid_id,
                    _make_request("bytes=0-100"),
                    tenant=other_tenant,
                    current_user=student1,
                    db=db,
                )
            self.assertEqual(xtenant.exception.status_code, 403)

            # Subtitles & Thumbnail inline serving
            sub_resp = await get_media_video_subtitles(vid_id, tenant=tenant, current_user=student1, db=db)
            self.assertIn(b"WEBVTT", sub_resp.body)
            th_resp = await get_media_video_thumbnail(vid_id, tenant=tenant, current_user=student1, db=db)
            self.assertTrue(th_resp.body.startswith(b"\x89PNG"))

            # Register external YouTube video + ADMIN_ONLY visibility isolation test
            yt_vid = await register_external_media_video(
                MediaVideoCreate(
                    campus_id=UUID(campus_id),
                    subject_id=UUID(subject_id),
                    grade_id=UUID(grade_id),
                    title_en="Admin Training Video",
                    title_ar="فيديو تدريبي للإدارة",
                    source_type="YOUTUBE",
                    external_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    duration_seconds=300,
                    chapters_json=[VideoChapterItem(time_seconds=0, title_en="Start", title_ar="بداية")],
                    visibility="ADMIN_ONLY",
                ),
                tenant=tenant,
                current_user=teacher,
                db=db,
            )
            student_vids = await list_media_studio_videos(
                subject_id=None,
                grade_id=None,
                teacher_id=None,
                source_type=None,
                visibility=None,
                search=None,
                current_user=student1,
                db=db,
            )
            student_vid_ids = {v["id"] for v in student_vids}
            self.assertIn(str(vid_id), student_vid_ids)
            self.assertNotIn(yt_vid["id"], student_vid_ids)

            # ------------------------------------------------------------------
            # 3. Course -> Module -> Lesson -> Assignment -> Submission & Grading -> Q&A
            # ------------------------------------------------------------------
            course = await create_lms_course(
                CourseCreate(
                    campus_id=UUID(campus_id),
                    program_grade_id=UUID(grade_id),
                    section_id=UUID(section_id),
                    subject_id=UUID(subject_id),
                    teacher_id=teacher_uid,
                    academic_year_id=UUID(ay_id),
                    academic_term_id=UUID(term_id),
                    code="PHY-7-2026",
                    title_en="Grade 7 Physics Mastery",
                    title_ar="إتقان الفيزياء للصف السابع",
                    is_published=True,
                ),
                tenant=tenant,
                current_user=teacher,
                db=db,
            )
            course_id = UUID(course["id"])
            cover_res = await upload_course_cover_image(
                course_id,
                file=_make_upload("cover.png", _make_png_bytes(), "image/png"),
                tenant=tenant,
                current_user=teacher,
                db=db,
            )
            self.assertTrue(cover_res["cover_image_url"].startswith(f"/media/{self.tenant_slug}/lms/covers/"))

            mod1 = await create_lms_module(
                course_id,
                ModuleCreate(sequence_order=1, title_en="Mechanics", title_ar="الميكانيكا"),
                current_user=teacher,
                db=db,
            )
            mod2 = await create_lms_module(
                course_id,
                ModuleCreate(
                    sequence_order=2,
                    title_en="Optics",
                    title_ar="البصريات",
                    prerequisite_module_id=UUID(mod1["id"]),
                ),
                current_user=teacher,
                db=db,
            )
            reord = await reorder_course_modules(
                course_id,
                ReorderIdsPayload(ordered_ids=[UUID(mod2["id"]), UUID(mod1["id"])]),
                current_user=teacher,
                db=db,
            )
            self.assertEqual(reord["reordered_count"], 2)

            les1 = await create_lms_lesson(
                UUID(mod1["id"]),
                LessonCreate(
                    sequence_order=1,
                    title_en="Watch Newton Laws",
                    title_ar="مشاهدة قوانين نيوتن",
                    lesson_type="VIDEO",
                    media_video_id=vid_id,
                    duration_seconds=600,
                ),
                tenant=tenant,
                current_user=teacher,
                db=db,
            )
            les2 = await create_lms_lesson(
                UUID(mod1["id"]),
                LessonCreate(
                    sequence_order=2,
                    title_en="Summary Notes",
                    title_ar="ملخص الدرس",
                    lesson_type="RICH_TEXT",
                    body_html_en="F = m * a",
                    body_html_ar="القوة = الكتلة × التسارع",
                    duration_seconds=120,
                ),
                tenant=tenant,
                current_user=teacher,
                db=db,
            )
            await reorder_module_lessons(
                UUID(mod1["id"]),
                ReorderIdsPayload(ordered_ids=[UUID(les2["id"]), UUID(les1["id"])]),
                current_user=teacher,
                db=db,
            )

            # Student watch heartbeat syncs both media_studio_watch_logs & lms_lesson_progress
            hb_res = await record_video_watch_heartbeat(
                vid_id,
                VideoWatchHeartbeatPayload(
                    watched_seconds=550,
                    last_position_seconds=550,
                    duration_seconds=600,
                    completed=True,
                    lesson_id=UUID(les1["id"]),
                ),
                current_user=student1,
                db=db,
            )
            self.assertTrue(hb_res["view_count_incremented"])
            self.assertEqual(hb_res["completion_pct"], 100.0)

            detail_for_student = await get_lms_course_detail(course_id, current_user=student1, db=db)
            self.assertEqual(detail_for_student["student_completion_pct"], 50.0)

            # Assignment -> PDF upload -> Grading Queue -> Grade -> Peer isolation
            asgn = await create_lms_assignment(
                AssignmentCreate(
                    course_id=course_id,
                    module_id=UUID(mod1["id"]),
                    title_en="Force Lab Report",
                    title_ar="تقرير مختبر القوة",
                    max_score=Decimal("100.00"),
                    due_at=datetime.now(timezone.utc) + timedelta(days=3),
                    is_published=True,
                ),
                current_user=teacher,
                db=db,
            )
            asgn_id = UUID(asgn["id"])

            sub = await upload_assignment_submission_file(
                asgn_id,
                file=_make_upload("lab_report.pdf", _make_pdf_bytes(), "application/pdf"),
                submission_text="Completed all three Newton experiments.",
                tenant=tenant,
                current_user=student1,
                db=db,
            )
            sub_id = UUID(sub["id"])
            self.assertEqual(sub["status"], "SUBMITTED")

            # Student 2 cannot download Student 1's submission -> 403
            with self.assertRaises(HTTPException) as peer_dl:
                await download_assignment_submission_file(
                    sub_id, tenant=tenant, current_user=student2, db=db
                )
            self.assertEqual(peer_dl.exception.status_code, 403)

            queue = await get_lms_grading_queue(course_id=course_id, status_filter="PENDING", current_user=teacher, db=db)
            self.assertEqual(len(queue), 1)
            self.assertEqual(queue[0]["id"], str(sub_id))

            graded = await grade_lms_assignment_submission(
                sub_id,
                GradeAssignmentPayload(
                    raw_score=Decimal("94.50"),
                    instructor_feedback="Outstanding lab measurements.",
                ),
                current_user=teacher,
                db=db,
            )
            self.assertEqual(graded["status"], "GRADED")
            self.assertEqual(Decimal(str(graded["final_score"])), Decimal("94.50"))

            # Q&A Discussion + Reply + Moderation
            disc = await create_course_discussion(
                course_id,
                DiscussionCreate(
                    lesson_id=UUID(les1["id"]),
                    title_en="Question about Inertia",
                    title_ar="سؤال حول القصور الذاتي",
                    body="Does friction change inertia?",
                ),
                current_user=student1,
                db=db,
            )
            rep = await create_discussion_reply(
                UUID(disc["id"]),
                DiscussionReplyCreate(body="Inertia depends only on mass, not friction."),
                current_user=teacher,
                db=db,
            )
            await moderate_discussion(
                UUID(disc["id"]),
                DiscussionModeratePayload(is_resolved=True, endorse_reply_id=UUID(rep["id"])),
                current_user=teacher,
                db=db,
            )
            discs = await list_course_discussions(course_id, lesson_id=None, current_user=student1, db=db)
            self.assertEqual(len(discs), 1)
            self.assertTrue(discs[0]["replies"][0]["is_teacher_endorsed"])

            # Analytics endpoints
            c_analytics = await get_course_analytics(course_id, current_user=teacher, db=db)
            self.assertEqual(c_analytics["active_students"], 1)
            self.assertGreaterEqual(c_analytics["total_watch_seconds"], 550)
            ov_analytics = await get_lms_analytics_overview(current_user=teacher, db=db)
            self.assertGreaterEqual(ov_analytics["total_courses"], 1)

            # ------------------------------------------------------------------
            # 4. Live Video Classroom Lifecycle: SCHEDULED -> LIVE -> join/heartbeat -> ENDED -> recording attached
            # ------------------------------------------------------------------
            now_utc = datetime.now(timezone.utc)
            live_sess = await create_live_session(
                LiveSessionCreate(
                    campus_id=UUID(campus_id),
                    course_id=course_id,
                    grade_id=UUID(grade_id),
                    section_id=UUID(section_id),
                    subject_id=UUID(subject_id),
                    teacher_id=teacher_uid,
                    title_en="Live Physics Q&A",
                    title_ar="حصة فيزياء مباشرة",
                    provider="JITSI_EMBED",
                    scheduled_start=now_utc - timedelta(minutes=2),
                    scheduled_end=now_utc + timedelta(minutes=58),
                    attendance_auto_sync=True,
                ),
                tenant=tenant,
                current_user=teacher,
                db=db,
            )
            sess_id = UUID(live_sess["id"])
            self.assertEqual(live_sess["status"], "SCHEDULED")
            self.assertTrue(live_sess["join_url"].startswith("https://"))
            self.assertIn("meet.jit.si/", live_sess["join_url"])

            # Start -> LIVE
            started = await start_live_session(sess_id, current_user=teacher, db=db)
            self.assertEqual(started["status"], "LIVE")

            # Toggle host control (lobby: false -> true)
            toggled = await toggle_live_session_control(
                sess_id,
                LiveSessionToggleControlPayload(control="lobby", enabled=True),
                current_user=teacher,
                db=db,
            )
            self.assertTrue(toggled["host_controls_json"]["lobby"])

            # Student joins -> returns EMBED config + logs lms_live_attendance + syncs daily student_attendance
            joined = await post_join_live_session(sess_id, tenant=tenant, current_user=student1, db=db)
            self.assertEqual(joined["mode"], "EMBED")
            self.assertEqual(joined["provider"], "JITSI_EMBED")
            self.assertIsNotNone(joined["attendance"])
            self.assertIsNotNone(joined["attendance"]["synced_attendance_id"])

            # Student heartbeat
            hb_live = await heartbeat_live_session(sess_id, None, current_user=student1, db=db)
            self.assertGreaterEqual(hb_live["heartbeat_count"], 2)
            self.assertTrue(hb_live["is_online"])

            # Verify Portal Overview & Portal My-Courses surface the LIVE session
            portal_ov = await get_portal_overview(tenant=tenant, current_user=student1, db=db)
            self.assertTrue(any(s["id"] == str(sess_id) and s["status"] == "LIVE" for s in portal_ov["live_sessions"]))
            my_lms = await get_portal_my_courses(student_id=None, current_user=student1, db=db)
            self.assertTrue(any(c["id"] == str(course_id) for c in my_lms["courses"]))
            self.assertTrue(any(s["id"] == str(sess_id) and s["status"] == "LIVE" for s in my_lms["live_sessions"]))

            # End Live Classroom -> closes open attendance & syncs daily attendance
            ended = await end_live_session(sess_id, current_user=teacher, db=db)
            self.assertEqual(ended["status"], "ENDED")
            self.assertEqual(ended["closed_attendees"], 1)

            detail_sess = await get_live_session_detail(sess_id, current_user=teacher, db=db)
            self.assertEqual(len(detail_sess["attendees"]), 1)
            self.assertFalse(detail_sess["attendees"][0]["is_online"])
            self.assertIsNotNone(detail_sess["attendees"][0]["left_at"])

            # Attach Recording from Video Studio + create Course Lesson automatically
            rec_res = await attach_live_session_recording(
                sess_id,
                LiveSessionAttachRecordingPayload(
                    recording_video_id=vid_id,
                    attach_to_course_id=course_id,
                    attach_to_module_id=UUID(mod1["id"]),
                    lesson_title_en="Recorded Physics Q&A",
                    lesson_title_ar="تسجيل حصة الفيزياء المباشرة",
                ),
                current_user=teacher,
                db=db,
            )
            self.assertEqual(rec_res["recording_video_id"], str(vid_id))
            self.assertIsNotNone(rec_res["created_lesson_id"])

            # Verify listing filters work
            listed_courses = await list_lms_courses(
                program_grade_id=None,
                section_id=None,
                subject_id=UUID(subject_id),
                teacher_id=None,
                academic_year_id=None,
                academic_term_id=None,
                published_only=False,
                search=None,
                current_user=teacher,
                db=db,
            )
            self.assertEqual(len(listed_courses), 1)
            listed_live = await list_live_sessions(
                course_id=None,
                grade_id=None,
                section_id=None,
                subject_id=UUID(subject_id),
                teacher_id=None,
                session_status="ENDED",
                current_user=teacher,
                db=db,
            )
            self.assertEqual(len(listed_live), 1)
            self.assertEqual(listed_live[0]["recording_video_id"], str(vid_id))

            # Verify audit_logs captured Phase 2 mutations
            audit_rows = int(
                (
                    await db.execute(
                        text(
                            """
                            SELECT COUNT(*) FROM audit_logs
                            WHERE entity_table IN (
                                'media_studio_videos', 'lms_courses', 'lms_lessons',
                                'lms_live_sessions', 'lms_live_attendance'
                            )
                            """
                        )
                    )
                ).scalar_one()
            )
            self.assertGreaterEqual(audit_rows, 5)

        self._run(_scenario)


if __name__ == "__main__":
    unittest.main()
