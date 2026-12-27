"""Real PostgreSQL regression tests for Celery worker LMS reminders & enrollment_status SQL.

Covers:
- No `se.status` references remain in `app/worker.py` (schema uses `student_enrollments.enrollment_status`).
- `_scan_tenant_lms_reminders_async` and `scan_and_enqueue_lms_reminders` execute cleanly against a
  real migrated PostgreSQL tenant database, enqueueing `LIVE_CLASS_REMINDER` and `ASSIGNMENT_DUE`
  notifications for `ENROLLED` and `PROMOTED` students while excluding `TRANSFERRED` students and
  students who already submitted an assignment.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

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

from app.core.tenancy import TenantContext, dispose_all_engines
from app.worker import _run_async, _scan_tenant_lms_reminders_async, scan_and_enqueue_lms_reminders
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


class TestWorkerEnrollmentStatusStaticGuard(unittest.TestCase):
    def test_worker_has_no_se_status_column_references(self) -> None:
        worker_src = (BACKEND_ROOT / "app" / "worker.py").read_text(encoding="utf-8")
        self.assertNotIn("se.status", worker_src)
        self.assertIn("se.enrollment_status IN ('ENROLLED', 'PROMOTED')", worker_src)


@unittest.skipUnless(_admin_sync_url(), "POSTGRES_ADMIN_URL not configured")
class TestWorkerLmsRemindersPostgres(unittest.TestCase):
    db_name: str
    tenant_slug: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"school_erp_worker_lms_{uuid4().hex[:10]}"
        cls.tenant_slug = f"worker-lms-{uuid4().hex[:8]}"

        conn = psycopg2.connect(**_pg_connect_params("postgres"))
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        try:
            with conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE "{cls.db_name}"')
        finally:
            conn.close()

        env = os.environ.copy()
        env["TENANT_DATABASE_URL"] = _db_url_for(cls.db_name, "postgresql+psycopg2")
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
                name_en="Worker LMS Regression School",
                name_ar="مدرسة اختبار تذكيرات النظام",
                tenant_slug=cls.tenant_slug,
            )
        )

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            _run_async(dispose_all_engines())
        except Exception:
            pass
        try:
            conn = psycopg2.connect(**_pg_connect_params("postgres"))
            conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = %s AND pid <> pg_backend_pid()",
                        (cls.db_name,),
                    )
                    cur.execute(f'DROP DATABASE IF EXISTS "{cls.db_name}"')
            finally:
                conn.close()
        except Exception:
            pass

    def _build_tenant(self) -> TenantContext:
        return TenantContext(
            tenant_id=str(uuid4()),
            slug=self.tenant_slug,
            custom_domain=None,
            institution_type="K12",
            institution_sector="PRIVATE",
            status="ACTIVE",
            db_uri=_db_url_for(self.db_name),
            db_ssl_mode="disable",
            default_locale="en",
            currency_code="USD",
            enabled_modules={"lms": True, "academics": True},
            branding_config={},
            hide_platform_branding=False,
        )

    def test_scan_and_enqueue_lms_reminders_uses_enrollment_status(self) -> None:
        tenant = self._build_tenant()

        async def _seed_fixtures() -> dict[str, str]:
            engine = create_async_engine(_db_url_for(self.db_name), future=True)
            session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
            try:
                async with session_factory() as db:
                    campus_id = (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
                    ay_id = (await db.execute(text("SELECT id::text FROM academic_years LIMIT 1"))).scalar_one()
                    term_id = (
                        await db.execute(
                            text(
                                """
                                INSERT INTO academic_terms (
                                    academic_year_id, name_en, name_ar, start_date, end_date
                                )
                                VALUES (
                                    CAST(:ay AS uuid), 'Term 1', 'الفصل الأول', '2026-09-01', '2027-01-15'
                                )
                                RETURNING id::text
                                """
                            ),
                            {"ay": ay_id},
                        )
                    ).scalar_one()
                    grade_id = (
                        await db.execute(text("SELECT id::text FROM programs_or_grades LIMIT 1"))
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
                                VALUES (CAST(:gid AS uuid), 'MATH-REM', 'Mathematics', 'الرياضيات')
                                RETURNING id::text
                                """
                            ),
                            {"gid": grade_id},
                        )
                    ).scalar_one()

                    teacher_uid = str(uuid4())
                    enrolled_uid = str(uuid4())
                    promoted_uid = str(uuid4())
                    transferred_uid = str(uuid4())

                    for uid, uname, email, name_en, name_ar in [
                        (teacher_uid, "teacher_rem", "teacher_rem@test.edu", "Teacher Rem", "معلم"),
                        (enrolled_uid, "stu_enrolled", "enrolled@test.edu", "Enrolled Student", "طالب مقيد"),
                        (promoted_uid, "stu_promoted", "promoted@test.edu", "Promoted Student", "طالب مترقي"),
                        (transferred_uid, "stu_transferred", "transferred@test.edu", "Transferred Student", "طالب منقول"),
                    ]:
                        await db.execute(
                            text(
                                """
                                INSERT INTO users (
                                    id, username, email, password_hash, full_name_en, full_name_ar, is_active
                                )
                                VALUES (
                                    CAST(:id AS uuid), :u, :e, 'pbkdf2_test_hash', :en, :ar, TRUE
                                )
                                """
                            ),
                            {"id": uid, "u": uname, "e": email, "en": name_en, "ar": name_ar},
                        )

                    student_ids: dict[str, str] = {}
                    for key, uid, adm, en_status in [
                        ("enrolled", enrolled_uid, "ADM-REM-01", "ENROLLED"),
                        ("promoted", promoted_uid, "ADM-REM-02", "PROMOTED"),
                        ("transferred", transferred_uid, "ADM-REM-03", "TRANSFERRED"),
                    ]:
                        sid = (
                            await db.execute(
                                text(
                                    """
                                    INSERT INTO students (
                                        user_id, admission_no, qr_badge_token,
                                        full_name_en, full_name_ar, date_of_birth, gender, status
                                    )
                                    VALUES (
                                        CAST(:uid AS uuid), :adm, :qr,
                                        :name_en, :name_ar, '2014-01-01', 'MALE', 'ACTIVE'
                                    )
                                    RETURNING id::text
                                    """
                                ),
                                {
                                    "uid": uid,
                                    "adm": adm,
                                    "qr": f"QR-{uuid4().hex[:12]}",
                                    "name_en": f"Student {key}",
                                    "name_ar": f"طالب {key}",
                                },
                            )
                        ).scalar_one()
                        student_ids[key] = sid
                        await db.execute(
                            text(
                                """
                                INSERT INTO student_enrollments (
                                    student_id, campus_id, academic_year_id,
                                    program_grade_id, section_id, enrollment_status
                                )
                                VALUES (
                                    CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid),
                                    CAST(:gid AS uuid), CAST(:sec AS uuid), :est
                                )
                                """
                            ),
                            {
                                "sid": sid,
                                "cid": campus_id,
                                "ay": ay_id,
                                "gid": grade_id,
                                "sec": section_id,
                                "est": en_status,
                            },
                        )

                    course_id = (
                        await db.execute(
                            text(
                                """
                                INSERT INTO lms_courses (
                                    campus_id, program_grade_id, section_id, subject_id,
                                    teacher_id, academic_term_id, code,
                                    title_ar, title_en, is_published
                                )
                                VALUES (
                                    CAST(:cid AS uuid), CAST(:gid AS uuid), CAST(:sec AS uuid),
                                    CAST(:sub AS uuid), CAST(:tid AS uuid), CAST(:term AS uuid),
                                    'REM-101', 'الرياضيات المباشرة', 'Live Mathematics', TRUE
                                )
                                RETURNING id::text
                                """
                            ),
                            {
                                "cid": campus_id,
                                "gid": grade_id,
                                "sec": section_id,
                                "sub": subject_id,
                                "tid": teacher_uid,
                                "term": term_id,
                            },
                        )
                    ).scalar_one()

                    now_utc = datetime.now(timezone.utc)
                    await db.execute(
                        text(
                            """
                            INSERT INTO lms_live_sessions (
                                campus_id, course_id, host_teacher_id,
                                title_ar, title_en, provider, meeting_url,
                                scheduled_start, scheduled_end, status
                            )
                            VALUES (
                                CAST(:cid AS uuid), CAST(:course AS uuid), CAST(:tid AS uuid),
                                'حصة الجبر', 'Algebra Live Class', 'JITSI',
                                'https://meet.example.edu/algebra-101',
                                :start_at, :end_at, 'SCHEDULED'
                            )
                            """
                        ),
                        {
                            "cid": campus_id,
                            "course": course_id,
                            "tid": teacher_uid,
                            "start_at": now_utc + timedelta(minutes=15),
                            "end_at": now_utc + timedelta(minutes=60),
                        },
                    )

                    assignment_id = (
                        await db.execute(
                            text(
                                """
                                INSERT INTO lms_assignments (
                                    course_id, created_by, title_ar, title_en,
                                    due_at, is_published
                                )
                                VALUES (
                                    CAST(:course AS uuid), CAST(:tid AS uuid),
                                    'واجب المعادلات', 'Equations Homework',
                                    :due_at, TRUE
                                )
                                RETURNING id::text
                                """
                            ),
                            {
                                "course": course_id,
                                "tid": teacher_uid,
                                "due_at": now_utc + timedelta(hours=6),
                            },
                        )
                    ).scalar_one()

                    # Promoted student already submitted the assignment -> should not get ASSIGNMENT_DUE
                    await db.execute(
                        text(
                            """
                            INSERT INTO lms_assignment_submissions (
                                assignment_id, student_id, version_number, status, submitted_at
                            )
                            VALUES (
                                CAST(:aid AS uuid), CAST(:sid AS uuid), 1, 'SUBMITTED', NOW()
                            )
                            """
                        ),
                        {"aid": assignment_id, "sid": student_ids["promoted"]},
                    )

                    await db.commit()
                    return student_ids
            finally:
                await engine.dispose()

        async def _verify_outbox_and_clear() -> list[dict[str, str]]:
            engine = create_async_engine(_db_url_for(self.db_name), future=True)
            session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
            try:
                async with session_factory() as db:
                    rows = (
                        await db.execute(
                            text(
                                """
                                SELECT recipient, subject, status
                                FROM notification_outbox
                                ORDER BY recipient ASC, subject ASC
                                """
                            )
                        )
                    ).mappings().all()
                    await db.execute(text("DELETE FROM notification_outbox"))
                    await db.commit()
                    return [dict(r) for r in rows]
            finally:
                await engine.dispose()

        asyncio.run(_seed_fixtures())

        # 1. Direct async scanner test (run on worker event loop to avoid cross-loop pool reuse)
        scan_res = _run_async(
            _scan_tenant_lms_reminders_async(
                tenant,
                live_window_minutes=30,
                assignment_due_hours=24,
            )
        )
        self.assertEqual(scan_res["tenant_slug"], self.tenant_slug)
        self.assertEqual(scan_res["live_reminders_queued"], 2)
        self.assertEqual(scan_res["assignment_due_queued"], 1)

        outbox_rows = _run_async(_verify_outbox_and_clear())
        self.assertEqual(len(outbox_rows), 3)
        live_recipients = sorted(
            r["recipient"] for r in outbox_rows if "Upcoming Live Class" in (r["subject"] or "")
        )
        assignment_recipients = sorted(
            r["recipient"] for r in outbox_rows if "Assignment Due Soon" in (r["subject"] or "")
        )
        self.assertEqual(live_recipients, ["enrolled@test.edu", "promoted@test.edu"])
        self.assertEqual(assignment_recipients, ["enrolled@test.edu"])
        self.assertTrue(all(r["status"] == "QUEUED" for r in outbox_rows))

        # 2. Celery task entrypoint test with mocked tenant loader pointing at the real test DB
        async def _fake_load_tenants(slug_filter: str | None = None) -> list[TenantContext]:
            return [tenant]

        with patch("app.worker._load_active_tenants", side_effect=_fake_load_tenants):
            task_res = scan_and_enqueue_lms_reminders(
                live_window_minutes=30,
                assignment_due_hours=24,
            )

        self.assertEqual(task_res["tenants_scanned"], 1)
        self.assertEqual(len(task_res["results"]), 1)
        self.assertNotIn("error", task_res["results"][0])
        self.assertEqual(task_res["results"][0]["live_reminders_queued"], 2)
        self.assertEqual(task_res["results"][0]["assignment_due_queued"], 1)


if __name__ == "__main__":
    unittest.main()
