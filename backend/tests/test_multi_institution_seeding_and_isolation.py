"""Real PostgreSQL Integration Tests: Multi-Institution Seeding, Templates, PDF Branding & Worker.

Creates isolated temporary PostgreSQL databases migrated with `alembic_tenant` to `head`
(`0029_institution_program_level_types`) and verifies:
  1. `COLLEGE_UNIVERSITY` seeding produces 0 `K12_GRADE` rows and seeds `UNIVERSITY_PROGRAM`,
     `MOHE-CREDIT` (`Ministry of Higher Education / Academic Accreditation`), and `Fall/Spring Semester`.
  2. `K12_SCHOOL` seeding produces `K12_GRADE` rows (`PRE0`, `KG1`..`G12`), 0 `UNIVERSITY_PROGRAM`
     rows, and `NAT-STD` (`Ministry of Education`).
  3. `TRAINING_INSTITUTE` seeds `TRAINING_PROGRAM` + `TVET-STD` (0 `K12_GRADE`).
  4. `KINDERGARTEN_NURSERY` seeds `EARLY_CHILDHOOD` (`INFANT`, `TODDLER`, `KG1`, `KG2`) + `ECE-STD`.
  5. Institution-aware CSV/XLSX bulk template headers (`Program / Major`, `Course Code`,
     `Credit Hours`, `Instructor`, `Cohort / Group` vs. `Grade`, `Section`, `Subject`).
  6. Institution-aware PDF labels (`pdf_engine._render_single_document_body_fragment`) never
     print K-12 terms (`المدرسة`, `School Principal`, `الصف / الشعبة`) for `COLLEGE_UNIVERSITY`.
  7. `scan_and_enqueue_lms_reminders` runs against a real migrated tenant DB with 0 SQL errors.
"""
from __future__ import annotations

import asyncio
import os
import secrets
import subprocess
import sys
import unittest
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_ENV_FILE = BACKEND_DIR / ".env"
if _ENV_FILE.exists():
    for _raw in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        _line = _raw.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

from app.core.tenancy import TenantContext  # noqa: E402
from app.modules.documents.bulk_adapters import get_module_spec  # noqa: E402
from app.modules.documents.bulk_router import build_smart_csv_template  # noqa: E402
from app.modules.documents.pdf_engine import (  # noqa: E402
    _pdf_institution_labels,
    _render_single_document_body_fragment,
)
from app.worker import _report_card_labels, _scan_tenant_lms_reminders_async  # noqa: E402
from seed_tenant import seed_tenant_database  # noqa: E402


def _admin_async_url() -> str:
    raw = os.getenv("POSTGRES_ADMIN_URL") or os.getenv("TEST_PG_ADMIN_URL")
    if not raw:
        raise RuntimeError("POSTGRES_ADMIN_URL is not configured.")
    return make_url(raw).set(drivername="postgresql+asyncpg", database="postgres").render_as_string(hide_password=False)


def _db_url_for(db_name: str, driver: str = "postgresql+asyncpg") -> str:
    raw = os.getenv("POSTGRES_ADMIN_URL") or os.getenv("TEST_PG_ADMIN_URL")
    if not raw:
        raise RuntimeError("POSTGRES_ADMIN_URL is not configured.")
    return make_url(raw).set(drivername=driver, database=db_name).render_as_string(hide_password=False)


async def _create_and_migrate_temp_db(prefix: str) -> tuple[str, str]:
    db_name = f"test_{prefix}_{secrets.token_hex(4)}"
    admin_engine = create_async_engine(_admin_async_url(), isolation_level="AUTOCOMMIT")
    try:
        async with admin_engine.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    finally:
        await admin_engine.dispose()

    db_url = _db_url_for(db_name)
    env = {**os.environ, "TENANT_DATABASE_URL": _db_url_for(db_name, driver="postgresql+psycopg2")}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        await _drop_temp_db(db_name)
        raise RuntimeError(f"alembic_tenant upgrade head failed:\n{proc.stdout}\n{proc.stderr}")
    return db_name, db_url


async def _drop_temp_db(db_name: str) -> None:
    admin_engine = create_async_engine(_admin_async_url(), isolation_level="AUTOCOMMIT")
    try:
        async with admin_engine.connect() as conn:
            await conn.execute(
                text(
                    """
                    SELECT pg_terminate_backend(pid)
                    FROM pg_stat_activity
                    WHERE datname = :db AND pid <> pg_backend_pid()
                    """
                ),
                {"db": db_name},
            )
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    finally:
        await admin_engine.dispose()


class TestMultiInstitutionSeedingAndIsolation(unittest.TestCase):
    def test_university_seeding_zero_k12_and_worker_lms_reminders(self) -> None:
        async def _run() -> None:
            db_name, db_url = await _create_and_migrate_temp_db("uni_iso")
            try:
                await seed_tenant_database(
                    tenant_db_url=db_url,
                    institution_sector="PRIVATE",
                    institution_type="COLLEGE_UNIVERSITY",
                    name_en="Test Specialized University",
                    name_ar="الجامعة التخصصية التجريبية",
                )
                engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
                try:
                    async with engine.connect() as conn:
                        progs = (
                            await conn.execute(
                                text("SELECT code, level_type, stage_code FROM programs_or_grades ORDER BY sequence_order")
                            )
                        ).mappings().all()
                        fws = (
                            await conn.execute(
                                text("SELECT code, framework_type, authority_name FROM curriculum_frameworks")
                            )
                        ).mappings().all()
                        terms = (
                            await conn.execute(
                                text("SELECT name_en, name_ar FROM academic_terms ORDER BY start_date")
                            )
                        ).mappings().all()
                        doc_brand = (
                            await conn.execute(
                                text("SELECT principal_title_en, principal_title_ar FROM tenant_document_branding LIMIT 1")
                            )
                        ).mappings().first()
                finally:
                    await engine.dispose()

                k12_rows = [p for p in progs if p["level_type"] == "K12_GRADE"]
                uni_rows = [p for p in progs if p["level_type"] == "UNIVERSITY_PROGRAM"]
                self.assertEqual(len(k12_rows), 0, f"University DB leaked K12_GRADE rows: {k12_rows}")
                self.assertGreaterEqual(len(uni_rows), 4)
                codes = {p["code"] for p in uni_rows}
                self.assertTrue({"GEN-PREP", "CS-BSC", "BUS-BBA", "ENG-BSC"}.issubset(codes))

                fw_codes = {f["code"] for f in fws}
                self.assertIn("MOHE-CREDIT", fw_codes)
                self.assertNotIn("NAT-STD", fw_codes)
                self.assertEqual(fws[0]["authority_name"], "Ministry of Higher Education / Academic Accreditation")

                term_names_en = [t["name_en"] for t in terms]
                self.assertIn("Fall Semester", term_names_en)
                self.assertIn("Spring Semester", term_names_en)

                self.assertIsNotNone(doc_brand)
                self.assertNotIn("School", doc_brand["principal_title_en"])
                self.assertNotIn("المدرسة", doc_brand["principal_title_ar"])

                # Verify Celery LMS reminders query runs cleanly with 0 SQL errors on real schema
                tenant_ctx = TenantContext(
                    tenant_id="00000000-0000-0000-0000-000000000099",
                    slug="test-uni",
                    custom_domain=None,
                    institution_type="COLLEGE_UNIVERSITY",
                    institution_sector="PRIVATE",
                    status="ACTIVE",
                    db_uri=db_url,
                    db_ssl_mode="prefer",
                    default_locale="ar",
                    currency_code="USD",
                    enabled_modules={},
                    branding_config={},
                    hide_platform_branding=False,
                )
                rem_res = await _scan_tenant_lms_reminders_async(tenant_ctx)
                self.assertEqual(rem_res["tenant_slug"], "test-uni")
                self.assertEqual(rem_res["live_reminders_queued"], 0)
                self.assertEqual(rem_res["assignment_due_queued"], 0)
            finally:
                await _drop_temp_db(db_name)

        asyncio.run(_run())

    def test_k12_seeding_zero_university_programs(self) -> None:
        async def _run() -> None:
            db_name, db_url = await _create_and_migrate_temp_db("k12_iso")
            try:
                await seed_tenant_database(
                    tenant_db_url=db_url,
                    institution_sector="PRIVATE",
                    institution_type="K12_SCHOOL",
                    name_en="Al-Amal K12 School",
                    name_ar="مدارس الأمل",
                )
                engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
                try:
                    async with engine.connect() as conn:
                        progs = (
                            await conn.execute(text("SELECT code, level_type FROM programs_or_grades"))
                        ).mappings().all()
                        fws = (
                            await conn.execute(text("SELECT code, authority_name FROM curriculum_frameworks"))
                        ).mappings().all()
                finally:
                    await engine.dispose()

                k12_rows = [p for p in progs if p["level_type"] == "K12_GRADE"]
                uni_rows = [p for p in progs if p["level_type"] in {"UNIVERSITY_PROGRAM", "COLLEGE_PROGRAM"}]
                self.assertEqual(len(k12_rows), 15)
                self.assertEqual(len(uni_rows), 0)
                self.assertIn("NAT-STD", {f["code"] for f in fws})
                self.assertNotIn("MOHE-CREDIT", {f["code"] for f in fws})
            finally:
                await _drop_temp_db(db_name)

        asyncio.run(_run())

    def test_training_and_kindergarten_isolated_seeding(self) -> None:
        async def _run() -> None:
            for prefix, inst_type, expected_level, expected_codes, expected_fw in (
                ("trn_iso", "TRAINING_INSTITUTE", "TRAINING_PROGRAM", {"ENG-PRO", "IT-BOOT", "MGMT-CERT"}, "TVET-STD"),
                ("kg_iso", "KINDERGARTEN_NURSERY", "EARLY_CHILDHOOD", {"INFANT", "TODDLER", "KG1", "KG2"}, "ECE-STD"),
            ):
                db_name, db_url = await _create_and_migrate_temp_db(prefix)
                try:
                    await seed_tenant_database(
                        tenant_db_url=db_url,
                        institution_sector="PRIVATE",
                        institution_type=inst_type,
                        name_en=f"Test {inst_type}",
                        name_ar=f"تجربة {inst_type}",
                    )
                    engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
                    try:
                        async with engine.connect() as conn:
                            progs = (
                                await conn.execute(text("SELECT code, level_type FROM programs_or_grades"))
                            ).mappings().all()
                            fw_codes = {
                                r["code"]
                                for r in (await conn.execute(text("SELECT code FROM curriculum_frameworks"))).mappings().all()
                            }
                    finally:
                        await engine.dispose()

                    self.assertTrue(all(p["level_type"] == expected_level for p in progs), f"Unexpected levels in {inst_type}: {progs}")
                    self.assertEqual({p["code"] for p in progs}, expected_codes)
                    self.assertIn(expected_fw, fw_codes)
                    self.assertNotIn("NAT-STD", fw_codes)
                finally:
                    await _drop_temp_db(db_name)

        asyncio.run(_run())

    def test_institution_aware_templates_and_pdf_labels(self) -> None:
        uni_acad = get_module_spec("academics_structure", institution_type="COLLEGE_UNIVERSITY")
        uni_csv = build_smart_csv_template(uni_acad, {"dropdown_values": {}}).decode("utf-8-sig")
        self.assertIn("Program / Major", uni_csv)
        self.assertIn("Credit Hours", uni_csv)
        self.assertIn("CS-BSC", uni_csv)
        self.assertNotIn("Grade Code", uni_csv)

        k12_acad = get_module_spec("academics_structure", institution_type="K12_SCHOOL")
        k12_csv = build_smart_csv_template(k12_acad, {"dropdown_values": {}}).decode("utf-8-sig")
        self.assertIn("Grade Code", k12_csv)

        uni_marks = get_module_spec("gradebook_marks", institution_type="COLLEGE_UNIVERSITY")
        marks_headers = [c.label_en for c in uni_marks.columns]
        self.assertIn("Course Code", marks_headers)

        uni_labels = _pdf_institution_labels("COLLEGE_UNIVERSITY")
        html_ar = _render_single_document_body_fragment(
            branding={
                "institution_type": "COLLEGE_UNIVERSITY",
                "pdf_labels": uni_labels,
                "brand_name_en": "Modern Specialized University",
                "brand_name_ar": "الجامعة التخصصية الحديثة",
                "campus_name_ar": "الحرم الجامعي الرئيسي",
                "academic_year_name_ar": "2026-2027",
                "section_label_ar": "علوم الحاسوب — المجموعة 1",
                "principal_title_en": uni_labels["principal_title_en"],
                "principal_title_ar": uni_labels["principal_title_ar"],
                "accountant_title_en": "Chief Accountant",
                "accountant_title_ar": "المحاسب المالي",
            },
            locale="ar",
            doc_type="TRANSCRIPT",
            title_en="Official Transcript",
            title_ar="كشف الدرجات الجامعي",
        )
        self.assertIn("الكلية / الفرع", html_ar)
        self.assertIn("التخصص / المجموعة", html_ar)
        self.assertIn("رئيس الجامعة / العميد", html_ar)
        self.assertNotIn("المدرسة", html_ar)
        self.assertNotIn("الصف / الشعبة", html_ar)

        rc_ar = _report_card_labels(True, institution_type="COLLEGE_UNIVERSITY")
        self.assertEqual(rc_ar["program_grade"], "التخصص / البرنامج")
        self.assertEqual(rc_ar["subject_name"], "المقرر الدراسي")
        self.assertNotIn("المدرسة", rc_ar["official_stamp"])


if __name__ == "__main__":
    unittest.main()
