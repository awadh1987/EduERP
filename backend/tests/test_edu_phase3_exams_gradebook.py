"""Real PostgreSQL Integration Tests for Education Upgrade Phase 3 (ZERO Mocks):
  - Migration 0025 (`0025_edu_phase3_exams_ai_proctoring_gradebook`) tables, columns & audit triggers
  - Question Bank CRUD + Bulk XLSX Import
  - AI / Blueprint Multi-Version Exam Generation (Versions A & B) + Printable Branded Exam Paper & Answer Key PDFs
  - Proctored Attempt Lifecycle: Server-side Timer, Deterministic Shuffle, Tab-Switch/Copy/Webcam Snapshot Risk Scoring,
    Tenant Media Confinement, Live Proctor Monitor (Warn, +10m Extend, Force-Submit), Server-Authoritative Auto-Grading,
    Subjective Essay Grading Queue & Published Results
  - Enterprise Weighted Gradebook: 100% Weight Enforcement, Bulk Score Upsert, One-Click Online Exam -> Gradebook Sync,
    Weighted Final % / Letter / GPA / Class Rank Calculation, Moderation Lock Enforcement, Parent/Student Portal Isolation,
    and Batch Tenant-Branded Report Card PDF Generation
"""
from __future__ import annotations

import asyncio
import base64
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import psycopg2
from fastapi import HTTPException, UploadFile
from openpyxl import Workbook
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
from app.modules.academics.router import (
    GradebookBulkScoresRequest,
    GradebookCategoryCreate,
    GradebookCategoryPresetRequest,
    GradebookEntryCreate,
    GradebookModerateLockRequest,
    GradebookPublishRequest,
    GradebookScoreUpsertItem,
    GradebookSyncSourceRequest,
    apply_standard_gradebook_preset,
    bulk_upsert_gradebook_scores,
    create_gradebook_category,
    create_gradebook_entry,
    get_portal_student_weighted_gradebook,
    get_weighted_gradebook_grid,
    moderate_lock_gradebook,
    publish_gradebook_to_portal,
    sync_scores_from_exam_or_lms,
)
from app.modules.documents.batch_router import (
    BatchPrintReportCardsRequest,
    batch_print_report_cards,
)
from app.modules.remote_exams import phase3_service as p3_svc
from app.modules.remote_exams.router import (
    CreateExamSessionRequest,
    GenerateAIExamRequest,
    GradeManualAnswerRequest,
    LogProctorEventRequest,
    ProctorExtendTimeRequest,
    ProctorWarnRequest,
    QuestionBankCreate,
    QuestionBankUpdate,
    QuestionMixSlot,
    SaveAnswerRequest,
    StartAttemptV3Request,
    bulk_import_question_bank_xlsx,
    create_question_bank_item,
    create_remote_exam_session,
    delete_question_bank_item,
    export_exam_template_pdf,
    generate_ai_multi_version_exams,
    get_attempt_published_result,
    get_exam_grading_queue,
    get_live_proctor_monitor,
    grade_manual_exam_answer,
    list_question_bank,
    log_proctor_telemetry_event,
    proctor_extend_attempt_time,
    proctor_warn_student_attempt,
    publish_exam_session_results,
    save_student_exam_answer,
    start_or_resume_proctored_attempt,
    stream_proctoring_snapshot,
    submit_proctored_attempt,
    update_question_bank_item,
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
        username=f"edu3_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@edu3.test",
        phone=None,
        full_name_en="Edu Phase 3 User",
        full_name_ar="مستخدم المرحلة الثالثة",
        preferred_locale="ar",
        roles=roles or ["SUPER_ADMIN"],
        campus_ids=campus_ids or [],
        has_all_campus_access=has_all_campus_access,
        permissions=permissions if permissions is not None else ["*"],
        token_jti=uuid4().hex,
    )


def _make_png_b64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=(15, 118, 110)).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _make_sample_xlsx_upload() -> UploadFile:
    wb = Workbook()
    ws = wb.active
    ws.append(
        [
            "question_type",
            "prompt_en",
            "prompt_ar",
            "option_a_en",
            "option_a_ar",
            "option_b_en",
            "option_b_ar",
            "option_c_en",
            "option_c_ar",
            "option_d_en",
            "option_d_ar",
            "correct_answer",
            "difficulty",
            "blooms_level",
            "default_marks",
        ]
    )
    ws.append(
        [
            "MCQ",
            "What is 7 * 8?",
            "ما ناتج 7 × 8؟",
            "54",
            "54",
            "56",
            "56",
            "64",
            "64",
            "48",
            "48",
            "B",
            "EASY",
            "REMEMBER",
            2,
        ]
    )
    ws.append(
        [
            "TRUE_FALSE",
            "A prime number has exactly two distinct positive divisors.",
            "العدد الأولي له قاسمان موجبان مختلفان فقط.",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "true",
            "EASY",
            "UNDERSTAND",
            1,
        ]
    )
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return UploadFile(
        file=buf,
        filename="questions_bulk.xlsx",
        headers={"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    )


def _make_http_request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/remote-exams/test",
            "headers": [],
            "client": ("127.0.0.1", 55000),
        }
    )


@unittest.skipUnless(_admin_sync_url(), "POSTGRES_ADMIN_URL not configured")
class TestEduPhase3ExamsAiProctoringGradebookIntegration(unittest.TestCase):
    db_name: str
    tenant_slug: str
    media_tmpdir: Path
    orig_media_root: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"school_erp_edu3_test_{uuid4().hex[:10]}"
        cls.tenant_slug = f"edu3-{uuid4().hex[:8]}"
        cls.media_tmpdir = Path(tempfile.mkdtemp(prefix="edu3_media_"))
        cls.orig_media_root = p3_svc.MEDIA_ROOT
        p3_svc.MEDIA_ROOT = cls.media_tmpdir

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
                name_en="Al-Waha Edu Phase 3 Academy",
                name_ar="أكاديمية الواحة - المرحلة الثالثة",
                tenant_slug=cls.tenant_slug,
            )
        )

    @classmethod
    def tearDownClass(cls) -> None:
        p3_svc.MEDIA_ROOT = cls.orig_media_root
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

    def test_end_to_end_phase3_exams_ai_proctoring_and_weighted_gradebook(self) -> None:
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
                enabled_modules={"academics": True, "remote_exams": True, "lms": True},
                branding_config={"brand_name_en": "Al-Waha Phase 3", "brand_name_ar": "مدارس الواحة"},
                hide_platform_branding=False,
            )
            other_tenant = TenantContext(
                tenant_id=str(uuid4()),
                slug="other-tenant-xyz",
                custom_domain=None,
                institution_type="K12",
                institution_sector="PRIVATE",
                status="ACTIVE",
                db_uri=_db_url_for(self.db_name),
                db_ssl_mode="disable",
                default_locale="ar",
                currency_code="USD",
                enabled_modules={"academics": True, "remote_exams": True},
                branding_config={},
                hide_platform_branding=False,
            )

            # 1. Verify Migration 0025+ head & all 10 audit triggers
            ver = (await db.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
            self.assertIn(
                ver,
                {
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
                                'trg_audit_grading_scales',
                                'trg_audit_gradebook_categories',
                                'trg_audit_gradebook_entries',
                                'trg_audit_gradebook_scores',
                                'trg_audit_exam_question_bank',
                                'trg_audit_exam_templates',
                                'trg_audit_exam_template_questions',
                                'trg_audit_exam_attempts',
                                'trg_audit_exam_attempt_answers',
                                'trg_audit_exam_proctor_events'
                            )
                            """
                        )
                    )
                ).scalar_one()
            )
            self.assertEqual(trig_count, 10)

            # Resolve seeded campus, academic year, term, grade, section, subject & create users/students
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
                await db.execute(text("SELECT id::text FROM programs_or_grades WHERE code = 'G10' LIMIT 1"))
            ).scalar_one()
            section_id = (
                await db.execute(
                    text(
                        """
                        SELECT id::text FROM sections
                        WHERE program_grade_id = CAST(:gid AS uuid)
                        LIMIT 1
                        """
                    ),
                    {"gid": grade_id},
                )
            ).scalar_one()
            subject_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO subjects_courses (code, name_en, name_ar, credit_hours)
                        VALUES ('MATH-P3', 'Mathematics Phase 3', 'الرياضيات المتقدمة', 4.0)
                        RETURNING id::text
                        """
                    )
                )
            ).scalar_one()

            admin_uid = uuid4()
            st1_uid = uuid4()
            st2_uid = uuid4()
            for uid, uname in [(admin_uid, "p3admin"), (st1_uid, "p3st1"), (st2_uid, "p3st2")]:
                await db.execute(
                    text(
                        """
                        INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (CAST(:id AS uuid), :u, :e, 'hash', :u, :u, TRUE)
                        """
                    ),
                    {"id": str(uid), "u": uname, "e": f"{uname}@test.local"},
                )

            st1_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (user_id, admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status)
                        VALUES (CAST(:uid AS uuid), 'ADM-P3-001', 'Ali Ahmed', 'علي أحمد', '2011-05-10', 'MALE', 'QR-P3-001', 'ACTIVE')
                        RETURNING id::text
                        """
                    ),
                    {"uid": str(st1_uid)},
                )
            ).scalar_one()
            st2_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (user_id, admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status)
                        VALUES (CAST(:uid AS uuid), 'ADM-P3-002', 'Sara Khaled', 'سارة خالد', '2011-08-14', 'FEMALE', 'QR-P3-002', 'ACTIVE')
                        RETURNING id::text
                        """
                    ),
                    {"uid": str(st2_uid)},
                )
            ).scalar_one()
            for sid, rno in [(st1_id, "01"), (st2_id, "02")]:
                await db.execute(
                    text(
                        """
                        INSERT INTO student_enrollments (
                            student_id, campus_id, academic_year_id, program_grade_id, section_id, roll_number, enrollment_status
                        )
                        VALUES (
                            CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid),
                            CAST(:gid AS uuid), CAST(:sec AS uuid), :rno, 'ENROLLED'
                        )
                        """
                    ),
                    {"sid": sid, "cid": campus_id, "ay": ay_id, "gid": grade_id, "sec": section_id, "rno": rno},
                )
            await db.commit()

            admin_user = _make_user(admin_uid, roles=["SUPER_ADMIN"], permissions=["*"])
            student1_user = _make_user(
                st1_uid,
                roles=["STUDENT"],
                permissions=["portal.self.read", "academics:exams:take", "remote_exams.take", "academics.gradebook.portal.read"],
            )
            student2_user = _make_user(
                st2_uid,
                roles=["STUDENT"],
                permissions=["portal.self.read", "academics:exams:take", "remote_exams.take", "academics.gradebook.portal.read"],
            )

            # 2. Question Bank CRUD + Bulk XLSX Import
            q1 = await create_question_bank_item(
                QuestionBankCreate(
                    campus_id=campus_id,
                    subject_id=subject_id,
                    grade_id=grade_id,
                    question_type="MCQ",
                    prompt_en="What is the value of 3x when x = 4?",
                    prompt_ar="ما قيمة 3س عندما س = 4؟",
                    options_json=[
                        {"key": "A", "text_en": "7", "text_ar": "7"},
                        {"key": "B", "text_en": "12", "text_ar": "12"},
                        {"key": "C", "text_en": "16", "text_ar": "16"},
                        {"key": "D", "text_en": "9", "text_ar": "9"},
                    ],
                    correct_answer_json={"selected": "B"},
                    difficulty="EASY",
                    blooms_level="APPLY",
                    default_marks=2.0,
                ),
                current_user=admin_user,
                db=db,
            )
            q2 = await create_question_bank_item(
                QuestionBankCreate(
                    campus_id=campus_id,
                    subject_id=subject_id,
                    grade_id=grade_id,
                    question_type="ESSAY",
                    prompt_en="Prove the Pythagorean theorem with an example.",
                    prompt_ar="برهن نظرية فيثاغورس مع ذكر مثال عددي.",
                    rubric_json=[
                        {"criterion_en": "Proof steps", "criterion_ar": "خطوات البرهان", "max_points": 3},
                        {"criterion_en": "Numerical example", "criterion_ar": "المثال العددي", "max_points": 2},
                    ],
                    difficulty="HARD",
                    blooms_level="EVALUATE",
                    default_marks=5.0,
                ),
                current_user=admin_user,
                db=db,
            )
            q_temp = await create_question_bank_item(
                QuestionBankCreate(
                    campus_id=campus_id,
                    subject_id=subject_id,
                    question_type="TRUE_FALSE",
                    prompt_en="Temporary question",
                    prompt_ar="سؤال مؤقت",
                    correct_answer_json={"value": True},
                ),
                current_user=admin_user,
                db=db,
            )
            updated_q1 = await update_question_bank_item(
                q1["id"],
                QuestionBankUpdate(default_marks=2.5),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(updated_q1["default_marks"], 2.5)
            await delete_question_bank_item(q_temp["id"], current_user=admin_user, db=db)

            xlsx_res = await bulk_import_question_bank_xlsx(
                subject_id=subject_id,
                grade_id=grade_id,
                curriculum_unit_id=None,
                campus_id=campus_id,
                file=_make_sample_xlsx_upload(),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(xlsx_res["imported_count"], 2)
            self.assertEqual(xlsx_res["error_count"], 0)

            qb_list = await list_question_bank(subject_id=subject_id, limit=200, current_user=admin_user, db=db)
            self.assertEqual(len(qb_list), 4)

            # 3. AI / Blueprint Multi-Version Exam Generation (Versions A & B) + Branded PDFs
            # Ensure deterministic fallback behavior if no external LLM key is active
            gen_res = await generate_ai_multi_version_exams(
                GenerateAIExamRequest(
                    campus_id=campus_id,
                    subject_id=subject_id,
                    grade_id=grade_id,
                    academic_year_id=ay_id,
                    academic_term_id=term_id,
                    title_en="Midterm Algebra Exam",
                    title_ar="الاختبار النصفي في الجبر",
                    topics_or_unit_ids=["Linear Equations", "Pythagorean Theorem"],
                    syllabus_text="Chapter 2 covers linear equations, prime numbers, and right-triangle proofs.",
                    question_mix=[
                        QuestionMixSlot(question_type="MCQ", difficulty="EASY", count=2, marks=2.0),
                        QuestionMixSlot(question_type="TRUE_FALSE", difficulty="EASY", count=1, marks=1.0),
                        QuestionMixSlot(question_type="ESSAY", difficulty="HARD", count=1, marks=5.0),
                    ],
                    num_versions=2,
                    language="bilingual",
                    duration_minutes=45,
                    save_templates=True,
                ),
                tenant=tenant,
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(len(gen_res["templates"]), 2)
            tpl_a, tpl_b = gen_res["templates"][0], gen_res["templates"][1]
            self.assertEqual(tpl_a["version_code"], "A")
            self.assertEqual(tpl_b["version_code"], "B")
            self.assertEqual(tpl_a["total_marks"], 10.0)
            self.assertEqual(tpl_b["total_marks"], 10.0)
            # Versions A & B should have distinct question prompts
            prompts_a = {q["prompt_en"] for q in tpl_a["questions"]}
            prompts_b = {q["prompt_en"] for q in tpl_b["questions"]}
            self.assertNotEqual(prompts_a, prompts_b)

            # Printable Tenant-Branded Student Paper PDF & Teacher Answer Key PDF
            student_pdf_resp = await export_exam_template_pdf(
                tpl_a["id"], mode="student", lang="ar", download=False, tenant=tenant, current_user=admin_user, db=db
            )
            self.assertTrue(student_pdf_resp.body.startswith(b"%PDF-"))
            self.assertTrue(len(student_pdf_resp.body) > 2000)

            key_pdf_resp = await export_exam_template_pdf(
                tpl_a["id"], mode="answer_key", lang="en", download=True, tenant=tenant, current_user=admin_user, db=db
            )
            self.assertTrue(key_pdf_resp.body.startswith(b"%PDF-"))
            self.assertTrue(bool(key_pdf_resp.headers.get("X-Document-Verification-Token")))

            # 4. Weighted Gradebook Categories Setup (15/15/25/45 = 100% + >100% rejection)
            preset_res = await apply_standard_gradebook_preset(
                GradebookCategoryPresetRequest(
                    campus_id=UUID(campus_id),
                    subject_id=UUID(subject_id),
                    academic_year_id=UUID(ay_id),
                    academic_term_id=UUID(term_id),
                ),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(preset_res["total_weight_pct"], 100.0)
            self.assertTrue(preset_res["is_valid_100_pct"])
            cats_by_code = {c["code"]: c["id"] for c in preset_res["categories"]}

            with self.assertRaises(HTTPException) as ctx_over:
                await create_gradebook_category(
                    GradebookCategoryCreate(
                        campus_id=UUID(campus_id),
                        subject_id=UUID(subject_id),
                        academic_year_id=UUID(ay_id),
                        academic_term_id=UUID(term_id),
                        name_en="Overflow Category",
                        name_ar="فئة زائدة",
                        weight_pct=5.0,
                    ),
                    current_user=admin_user,
                    db=db,
                )
            self.assertEqual(ctx_over.exception.status_code, 400)

            # 5. Schedule Proctored Session, Start Attempt, Telemetry & Risk Scoring, Auto-Grading & Essay Grading
            now_utc = datetime.now(timezone.utc)
            sess_res = await create_remote_exam_session(
                CreateExamSessionRequest(
                    campus_id=campus_id,
                    template_id=tpl_a["id"],
                    subject_id=subject_id,
                    program_grade_id=grade_id,
                    section_id=section_id,
                    title_en="Midterm Proctored Algebra Session",
                    title_ar="جلسة الاختبار النصفي المراقب",
                    window_start_at=now_utc - timedelta(minutes=10),
                    window_end_at=now_utc + timedelta(hours=2),
                    duration_minutes=45,
                    version_code="A",
                    grading_category_id=cats_by_code["MID"],
                    proctoring_config_json={
                        "require_fullscreen": True,
                        "block_copy_paste": True,
                        "max_tab_switches": 1,
                        "webcam_interval_sec": 30,
                        "ip_lock": False,
                    },
                    status="OPEN",
                ),
                tenant=tenant,
                user=admin_user,
                db=db,
            )
            session_id = sess_res["id"]

            # Student 1 starts attempt
            started = await start_or_resume_proctored_attempt(
                session_id,
                request=_make_http_request(),
                payload=StartAttemptV3Request(),
                current_user=student1_user,
                db=db,
            )
            attempt_id = started["attempt_id"]
            self.assertEqual(started["status"], "IN_PROGRESS")
            self.assertEqual(len(started["questions"]), 4)
            # Server must NEVER leak correct answers to student during attempt!
            for sq in started["questions"]:
                self.assertNotIn("correct_answer_json", sq)

            # Cross-student isolation: Student 2 cannot save answer on Student 1's attempt
            with self.assertRaises(HTTPException) as ctx_cross:
                await save_student_exam_answer(
                    attempt_id,
                    SaveAnswerRequest(
                        template_question_id=started["questions"][0]["template_question_id"],
                        answer_json={"selected": "A"},
                    ),
                    current_user=student2_user,
                    db=db,
                )
            self.assertEqual(ctx_cross.exception.status_code, 403)

            # Fetch canonical keys from DB (simulating Student 1 answering all objective items correctly + writing an essay)
            key_rows = (
                await db.execute(
                    text(
                        """
                        SELECT id::text, question_type, correct_answer_json
                        FROM exam_template_questions
                        WHERE template_id = CAST(:tid AS uuid)
                        """
                    ),
                    {"tid": tpl_a["id"]},
                )
            ).mappings().all()
            essay_tqid = None
            for kr in key_rows:
                qt = kr["question_type"]
                if qt == "MCQ":
                    ans_payload = {"selected": kr["correct_answer_json"].get("selected")}
                elif qt == "TRUE_FALSE":
                    ans_payload = {"value": kr["correct_answer_json"].get("value")}
                else:
                    essay_tqid = kr["id"]
                    ans_payload = {"text": "In a right triangle with sides 3, 4, 5: 3^2 + 4^2 = 9 + 16 = 25 = 5^2."}
                await save_student_exam_answer(
                    attempt_id,
                    SaveAnswerRequest(template_question_id=kr["id"], answer_json=ans_payload),
                    current_user=student1_user,
                    db=db,
                )
            self.assertIsNotNone(essay_tqid)

            # Log proctor telemetry events: 1 TAB_SWITCH + 1 WEBCAM_SNAPSHOT (confined to tenant media)
            ev1 = await log_proctor_telemetry_event(
                attempt_id,
                LogProctorEventRequest(event_type="TAB_SWITCH", payload_json={"reason": "blur"}),
                tenant=tenant,
                current_user=student1_user,
                db=db,
            )
            self.assertEqual(ev1["risk_score"], 15)
            self.assertFalse(ev1["flagged"])

            ev_cam = await log_proctor_telemetry_event(
                attempt_id,
                LogProctorEventRequest(
                    event_type="WEBCAM_SNAPSHOT",
                    webcam_snapshot_b64=_make_png_b64(),
                ),
                tenant=tenant,
                current_user=student1_user,
                db=db,
            )
            self.assertIsNotNone(ev_cam["snapshot_path"])
            self.assertTrue(ev_cam["snapshot_path"].startswith(f"/media/{self.tenant_slug}/proctoring/"))

            # Verify snapshot streaming works for owning tenant & is strictly blocked for another tenant
            snap_ok = await stream_proctoring_snapshot(ev_cam["event_id"], tenant=tenant, current_user=admin_user, db=db)
            self.assertTrue(Path(snap_ok.path).is_file())
            with self.assertRaises(HTTPException) as ctx_snap_iso:
                await stream_proctoring_snapshot(ev_cam["event_id"], tenant=other_tenant, current_user=admin_user, db=db)
            self.assertEqual(ctx_snap_iso.exception.status_code, 403)

            # Live Proctor Monitor + Warn + +10m Extend Time
            mon = await get_live_proctor_monitor(session_id, current_user=admin_user, db=db)
            self.assertEqual(mon["summary"]["total_attempts"], 1)
            self.assertEqual(mon["students"][0]["answered_count"], 4)
            self.assertEqual(mon["students"][0]["risk_score"], 15)

            warn_res = await proctor_warn_student_attempt(
                attempt_id,
                ProctorWarnRequest(message_en="Keep eyes on screen", message_ar="يرجى الالتزام بشاشة الاختبار"),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(warn_res["risk_score"], 25)

            ext_res = await proctor_extend_attempt_time(
                attempt_id,
                ProctorExtendTimeRequest(extra_minutes=10),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(ext_res["extra_minutes"], 10)

            # Student 1 submits -> Server auto-grades objective items (2 + 2 + 1 = 5.0) & queues Essay (5.0)
            sub_res = await submit_proctored_attempt(
                attempt_id,
                payload=None,
                current_user=student1_user,
                db=db,
            )
            self.assertEqual(sub_res["objective_score"], 5.0)
            self.assertEqual(sub_res["manual_score"], 0.0)
            self.assertEqual(sub_res["total_score"], 5.0)
            self.assertTrue(sub_res["pending_manual_grading"])
            self.assertEqual(sub_res["status"], "SUBMITTED")

            # Teacher grades Essay in Grading Queue -> 4.0 / 5.0 => Total 9.0 / 10.0 (GRADED)
            queue = await get_exam_grading_queue(session_id=session_id, only_pending=True, current_user=admin_user, db=db)
            self.assertEqual(len(queue), 1)
            self.assertEqual(queue[0]["template_question_id"], essay_tqid)

            graded = await grade_manual_exam_answer(
                attempt_id,
                GradeManualAnswerRequest(
                    template_question_id=essay_tqid,
                    manual_score=4.0,
                    grader_feedback="Clear proof and valid 3-4-5 right triangle example.",
                ),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(graded["attempt_objective_score"], 5.0)
            self.assertEqual(graded["attempt_manual_score"], 4.0)
            self.assertEqual(graded["attempt_total_score"], 9.0)
            self.assertEqual(graded["attempt_status"], "GRADED")

            # Publish exam results & verify student can read feedback
            await publish_exam_session_results(session_id, tenant=tenant, current_user=admin_user, db=db)
            res_view = await get_attempt_published_result(attempt_id, current_user=student1_user, db=db)
            self.assertEqual(res_view["total_score"], 9.0)
            self.assertEqual(res_view["percentage"], 90.0)

            # 6. Enterprise Weighted Gradebook: Entries + Bulk Scores + One-Click Exam Sync + Lock + Publish + Report Card PDF
            hw_entry = await create_gradebook_entry(
                GradebookEntryCreate(
                    campus_id=UUID(campus_id),
                    category_id=UUID(cats_by_code["HW"]),
                    subject_id=UUID(subject_id),
                    academic_year_id=UUID(ay_id),
                    academic_term_id=UUID(term_id),
                    section_id=UUID(section_id),
                    title_en="Homework 1",
                    title_ar="الواجب الأول",
                    max_score=20.0,
                ),
                current_user=admin_user,
                db=db,
            )
            final_entry = await create_gradebook_entry(
                GradebookEntryCreate(
                    campus_id=UUID(campus_id),
                    category_id=UUID(cats_by_code["FINAL"]),
                    subject_id=UUID(subject_id),
                    academic_year_id=UUID(ay_id),
                    academic_term_id=UUID(term_id),
                    section_id=UUID(section_id),
                    title_en="Final Exam",
                    title_ar="الاختبار النهائي",
                    max_score=100.0,
                ),
                current_user=admin_user,
                db=db,
            )

            # Bulk score upsert:
            # Student 1: HW 16/20 (80%), Final 96/100 (96%) + Midterm synced from exam 9/10 (90%)
            # Active weights: HW 15%, Midterm 25%, Final 45% (sum=85%)
            # Weighted % = (80*15 + 90*25 + 96*45) / 85 = (1200 + 2250 + 4320) / 85 = 7770 / 85 = 91.41% -> A (3.75) -> Rank #1
            # Student 2: HW 14/20 (70%), Final 80/100 (80%) -> Active weights 15+45=60% -> (70*15 + 80*45)/60 = 4650/60 = 77.5% -> C+ (2.50) -> Rank #2
            bulk_res = await bulk_upsert_gradebook_scores(
                GradebookBulkScoresRequest(
                    items=[
                        GradebookScoreUpsertItem(entry_id=UUID(hw_entry["id"]), student_id=UUID(st1_id), raw_score=16.0),
                        GradebookScoreUpsertItem(entry_id=UUID(final_entry["id"]), student_id=UUID(st1_id), raw_score=96.0),
                        GradebookScoreUpsertItem(entry_id=UUID(hw_entry["id"]), student_id=UUID(st2_id), raw_score=14.0),
                        GradebookScoreUpsertItem(entry_id=UUID(final_entry["id"]), student_id=UUID(st2_id), raw_score=80.0),
                    ]
                ),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(bulk_res["saved_count"], 4)

            # One-Click Sync Online Exam -> Gradebook Midterm category (25%)
            sync_res = await sync_scores_from_exam_or_lms(
                GradebookSyncSourceRequest(
                    source_type="REMOTE_EXAM",
                    source_id=UUID(session_id),
                    category_id=UUID(cats_by_code["MID"]),
                    subject_id=UUID(subject_id),
                    academic_year_id=UUID(ay_id),
                    academic_term_id=UUID(term_id),
                    section_id=UUID(section_id),
                    campus_id=UUID(campus_id),
                ),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(sync_res["synced_count"], 1)

            grid = await get_weighted_gradebook_grid(
                subject_id=UUID(subject_id),
                academic_year_id=UUID(ay_id),
                section_id=UUID(section_id),
                academic_term_id=UUID(term_id),
                campus_id=UUID(campus_id),
                current_user=admin_user,
                db=db,
            )
            by_st = {r["student_id"]: r for r in grid["students"]}
            self.assertAlmostEqual(by_st[st1_id]["weighted_percentage"], 91.41, places=2)
            self.assertEqual(by_st[st1_id]["letter_grade"], "A")
            self.assertEqual(by_st[st1_id]["gpa_points"], 3.75)
            self.assertEqual(by_st[st1_id]["class_rank"], 1)

            self.assertAlmostEqual(by_st[st2_id]["weighted_percentage"], 77.5, places=2)
            self.assertEqual(by_st[st2_id]["letter_grade"], "C+")
            self.assertEqual(by_st[st2_id]["class_rank"], 2)

            # Moderation Lock Enforcement
            lock_res = await moderate_lock_gradebook(
                GradebookModerateLockRequest(
                    subject_id=UUID(subject_id),
                    academic_year_id=UUID(ay_id),
                    section_id=UUID(section_id),
                    lock=True,
                ),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(lock_res["affected_entry_count"], 3)
            with self.assertRaises(HTTPException) as ctx_locked:
                await bulk_upsert_gradebook_scores(
                    GradebookBulkScoresRequest(
                        items=[GradebookScoreUpsertItem(entry_id=UUID(hw_entry["id"]), student_id=UUID(st1_id), raw_score=20.0)]
                    ),
                    current_user=admin_user,
                    db=db,
                )
            self.assertEqual(ctx_locked.exception.status_code, 409)

            # Publish to Portal + Portal Isolation Check
            pub_res = await publish_gradebook_to_portal(
                GradebookPublishRequest(
                    subject_id=UUID(subject_id),
                    academic_year_id=UUID(ay_id),
                    section_id=UUID(section_id),
                    publish=True,
                ),
                current_user=admin_user,
                db=db,
            )
            self.assertEqual(pub_res["affected_entry_count"], 3)

            portal_gb = await get_portal_student_weighted_gradebook(
                UUID(st1_id), academic_year_id=UUID(ay_id), current_user=student1_user, db=db
            )
            self.assertAlmostEqual(portal_gb["overall_percentage"], 91.41, places=2)
            self.assertEqual(portal_gb["overall_letter"], "A")

            with self.assertRaises(HTTPException) as ctx_portal_iso:
                await get_portal_student_weighted_gradebook(
                    UUID(st1_id), academic_year_id=UUID(ay_id), current_user=student2_user, db=db
                )
            self.assertEqual(ctx_portal_iso.exception.status_code, 403)

            # Batch Tenant-Branded Report Card PDF (weighted gradebook + class rank)
            rc_resp = await batch_print_report_cards(
                BatchPrintReportCardsRequest(
                    term_id=UUID(term_id),
                    section_id=UUID(section_id),
                    academic_year_id=UUID(ay_id),
                    campus_id=UUID(campus_id),
                    output_format="merged_pdf",
                    locale="ar",
                ),
                request=_make_http_request(),
                tenant=tenant,
                current_user=admin_user,
                db=db,
            )
            self.assertTrue(rc_resp.body.startswith(b"%PDF-"))
            self.assertEqual(rc_resp.headers.get("X-Document-Count"), "2")

        self._run(_scenario)


if __name__ == "__main__":
    unittest.main()
