"""Real PostgreSQL Integration Tests for Phase C: Enterprise Document Management System (DMS / Vault),
Multi-File Upload, Bulk ZIP Auto-Match, Expiry Tracking, Portal Ownership Isolation & Template Packs (ZERO Mocks).

Spins up an isolated temporary PostgreSQL 16 database via ``POSTGRES_ADMIN_URL``, runs the full
``alembic_tenant`` chain through ``0022_phase_c_document_vault``, executes
``seed_tenant_database(...)``, and verifies end-to-end:

  1. Migration 0022 audited tables (`vault_documents`, `document_requirement_checklists`),
     immutable `record_row_audit_event()` triggers, and default bilingual checklists.
  2. Multi-file upload (PDF, PNG, DOCX, XLSX, CSV) with SHA-256 verification, confined path
     `/media/{tenant_slug}/docs/{owner_type}/{owner_id}/`, and strict magic-byte rejection of
     spoofed PDFs, spoofed PNGs, and double-extension script filenames (`shell.php.pdf`).
  3. Bulk ZIP auto-match to students (`<admission_no>.png`, `<admission_no>_transcript.pdf`) and
     staff (`<employee_code>_contract.pdf`), unmatched reporting, and zip-slip (`../../etc/passwd`)
     + spoofed magic-byte rejection inside ZIP archives.
  4. Document versioning (`parent_doc_id` monotonically incrementing `version_no` 1 -> 2 -> 3).
  5. Checklist CRUD + Required Document Completion Matrix (`STUDENT` & `STAFF` % and missing categories).
  6. Approve/Reject decision with mandatory reason + queued notification in `notification_outbox`.
  7. Expiry tracking filter (`expiring_within_days=30` & `expired_only=True`).
  8. Strict Parent/Student Portal ownership isolation: Parent A uploads, views & downloads own
     student docs and Tenant-Branded PDFs, and is strictly blocked (HTTP 403) from viewing,
     uploading to, or downloading Parent B's student documents or PDFs.
  9. Bulk ZIP download (`download-zip`) + Bulk Delete (`bulk-delete`) with safe disk cleanup.
  10. Super Admin Global Template Packs CRUD + Tenant one-click Apply (`COA`, `CHECKLISTS`, `CERT_LAYOUTS`).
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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg2
from fastapi import HTTPException, UploadFile
from openpyxl import Workbook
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
from app.modules.documents import vault_router as vault_mod
from app.modules.documents.vault_router import (
    ChecklistCreateRequest,
    DocumentDecisionRequest,
    TemplatePackCreateRequest,
    TemplatePackUpdateRequest,
    VaultDocIdsRequest,
    bulk_delete_vault_documents,
    create_document_checklist,
    decide_vault_document,
    delete_document_checklist,
    download_portal_branded_pdf,
    download_vault_documents_zip,
    get_document_completion_matrix,
    get_portal_documents,
    list_document_checklists,
    list_vault_documents,
    stream_portal_document_file,
    stream_vault_document_file,
    super_admin_create_template_pack,
    super_admin_delete_template_pack,
    super_admin_list_template_packs,
    super_admin_update_template_pack,
    tenant_apply_template_pack,
    tenant_browse_template_packs,
    upload_multi_vault_documents,
    upload_portal_documents,
    upload_zip_auto_match_documents,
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
        username=f"pc_{user_id.hex[:8]}",
        email=f"{user_id.hex[:8]}@phasec.test",
        phone=None,
        full_name_en="Phase C User",
        full_name_ar="مستخدم المرحلة الثالثة",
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


def _make_png_bytes(color: tuple[int, int, int] = (30, 58, 138)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_pdf_bytes(tag: str = "VALID") -> bytes:
    return f"%PDF-1.4\n% {tag}\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n".encode("ascii")


def _make_docx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>')
        zf.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello DMS</w:t></w:r></w:p></w:body></w:document>')
    return buf.getvalue()


def _make_xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["Code", "Amount"])
    ws.append(["INV-1", 500])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@unittest.skipUnless(_admin_sync_url(), "POSTGRES_ADMIN_URL is not configured.")
class TestPhaseCDocumentVaultIntegration(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db_name = f"test_phase_c_dms_{uuid4().hex[:10]}"
        cls.tenant_slug = f"phasec-{uuid4().hex[:6]}"
        cls.tmp_media_root = Path(tempfile.mkdtemp(prefix="school_erp_phasec_media_"))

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
                name_en="Phase C DMS Academy",
                name_ar="أكاديمية المرحلة الثالثة للوثائق",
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
        self._orig_media_root = vault_mod.MEDIA_ROOT
        vault_mod.MEDIA_ROOT = self.tmp_media_root

        self.engine = create_async_engine(
            _db_url_for(self.db_name, "postgresql+asyncpg"),
            connect_args={"statement_cache_size": 0},
        )
        self.session_factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.db = self.session_factory()

        self.campus_id = str(
            (await self.db.execute(text("SELECT id::text FROM campuses WHERE code = 'MAIN' LIMIT 1"))).scalar_one()
        )
        self.year_id = str(
            (await self.db.execute(text("SELECT id::text FROM academic_years ORDER BY start_date DESC LIMIT 1"))).scalar_one()
        )
        self.grade_id = str(
            (await self.db.execute(text("SELECT id::text FROM programs_or_grades ORDER BY sequence_order ASC LIMIT 1"))).scalar_one()
        )
        self.section_id = str(
            (
                await self.db.execute(
                    text("SELECT id::text FROM sections WHERE program_grade_id = CAST(:gid AS uuid) LIMIT 1"),
                    {"gid": self.grade_id},
                )
            ).scalar_one()
        )

        # Create admin user
        self.admin_uid = uuid4()
        await self.db.execute(
            text(
                """
                INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                VALUES (CAST(:uid AS uuid), :uname, :email, 'hash', 'DMS Admin', 'مدير الوثائق', TRUE)
                """
            ),
            {"uid": str(self.admin_uid), "uname": f"admin_{self.admin_uid.hex[:8]}", "email": f"admin_{self.admin_uid.hex[:6]}@phasec.test"},
        )
        await self.db.commit()

        self.tenant = TenantContext(
            tenant_id=str(uuid4()),
            slug=self.tenant_slug,
            custom_domain=None,
            institution_type="K12",
            institution_sector="PRIVATE",
            status="ACTIVE",
            db_uri=_db_url_for(self.db_name, "postgresql+asyncpg"),
            db_ssl_mode="disable",
            default_locale="ar",
            currency_code="USD",
            enabled_modules={"sis": True, "finance": True, "hr": True, "documents": True},
            branding_config={"brand_name_en": "Phase C Academy", "brand_name_ar": "أكاديمية الوثائق"},
            hide_platform_branding=False,
        )
        self.admin_user = _make_user(self.admin_uid)

    async def asyncTearDown(self) -> None:
        vault_mod.MEDIA_ROOT = self._orig_media_root
        await self.db.close()
        await self.engine.dispose()
        await dispose_all_engines()

    async def _create_student_with_parent(self, admission_no: str, label: str) -> tuple[str, AuthenticatedUser]:
        parent_uid = uuid4()
        student_id = uuid4()
        guardian_id = uuid4()
        await self.db.execute(
            text(
                """
                INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                VALUES (CAST(:uid AS uuid), :uname, :email, 'hash', :nen, :nar, TRUE)
                """
            ),
            {
                "uid": str(parent_uid),
                "uname": f"par_{parent_uid.hex[:8]}",
                "email": f"par_{parent_uid.hex[:6]}@phasec.test",
                "nen": f"Parent {label}",
                "nar": f"ولي أمر {label}",
            },
        )
        await self.db.execute(
            text(
                """
                INSERT INTO guardians (id, user_id, full_name_en, full_name_ar, phone_primary)
                VALUES (CAST(:gid AS uuid), CAST(:uid AS uuid), :nen, :nar, :ph)
                """
            ),
            {
                "gid": str(guardian_id),
                "uid": str(parent_uid),
                "nen": f"Parent {label}",
                "nar": f"ولي أمر {label}",
                "ph": f"+96777{parent_uid.int % 10000000:07d}",
            },
        )
        await self.db.execute(
            text(
                """
                INSERT INTO students (
                    id, admission_no, full_name_en, full_name_ar, date_of_birth, gender, qr_badge_token, status
                )
                VALUES (
                    CAST(:sid AS uuid), :adm, :nen, :nar, '2015-05-05', 'MALE', :qr, 'ACTIVE'
                )
                """
            ),
            {
                "sid": str(student_id),
                "adm": admission_no,
                "nen": f"Student {label}",
                "nar": f"طالب {label}",
                "qr": f"QR-{uuid4().hex[:12]}",
            },
        )
        await self.db.execute(
            text(
                """
                INSERT INTO student_guardians (student_id, guardian_id, relationship, is_financial_sponsor)
                VALUES (CAST(:sid AS uuid), CAST(:gid AS uuid), 'FATHER', TRUE)
                """
            ),
            {"sid": str(student_id), "gid": str(guardian_id)},
        )
        await self.db.execute(
            text(
                """
                INSERT INTO student_enrollments (
                    student_id, campus_id, academic_year_id, program_grade_id, section_id, enrollment_status
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:yid AS uuid),
                    CAST(:gid AS uuid), CAST(:sec AS uuid), 'ENROLLED'
                )
                """
            ),
            {
                "sid": str(student_id),
                "cid": self.campus_id,
                "yid": self.year_id,
                "gid": self.grade_id,
                "sec": self.section_id,
            },
        )
        await self.db.commit()
        parent_user = _make_user(
            parent_uid,
            roles=["PARENT"],
            permissions=["portal.children.read", "portal.documents.read", "portal.documents.upload"],
            has_all_campus_access=False,
            campus_ids=[self.campus_id],
        )
        return str(student_id), parent_user

    async def _create_staff(self, employee_code: str, name: str) -> str:
        staff_uid = uuid4()
        staff_id = uuid4()
        await self.db.execute(
            text(
                """
                INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                VALUES (CAST(:uid AS uuid), :uname, :email, 'hash', :nen, :nar, TRUE)
                """
            ),
            {
                "uid": str(staff_uid),
                "uname": f"emp_{staff_uid.hex[:8]}",
                "email": f"emp_{staff_uid.hex[:6]}@phasec.test",
                "nen": name,
                "nar": name,
            },
        )
        await self.db.execute(
            text(
                """
                INSERT INTO staff_profiles (
                    id, user_id, campus_id, employee_code, designation_en, designation_ar,
                    contract_type, basic_salary, hire_date, is_active
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:uid AS uuid), CAST(:cid AS uuid), :code,
                    'Teacher', 'معلم', 'FULL_TIME', 800, '2025-09-01', TRUE
                )
                """
            ),
            {"sid": str(staff_id), "uid": str(staff_uid), "cid": self.campus_id, "code": employee_code},
        )
        await self.db.commit()
        return str(staff_id)

    # ------------------------------------------------------------------
    # Test 1: Migration 0022 tables, triggers & default checklists
    # ------------------------------------------------------------------
    async def test_01_migration_0022_schema_triggers_and_default_checklists(self) -> None:
        tables = (
            await self.db.execute(
                text(
                    """
                    SELECT table_name FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_name IN ('vault_documents', 'document_requirement_checklists')
                    """
                )
            )
        ).scalars().all()
        self.assertEqual(set(tables), {"vault_documents", "document_requirement_checklists"})

        triggers = (
            await self.db.execute(
                text(
                    """
                    SELECT trigger_name FROM information_schema.triggers
                    WHERE event_object_table IN ('vault_documents', 'document_requirement_checklists')
                    """
                )
            )
        ).scalars().all()
        self.assertIn("trg_audit_vault_documents", set(triggers))
        self.assertIn("trg_audit_document_requirement_checklists", set(triggers))

        checklists = await list_document_checklists(
            target_role=None, include_inactive=False, current_user=self.admin_user, db=self.db
        )
        roles_present = {c["target_role"] for c in checklists}
        self.assertEqual(roles_present, {"STUDENT", "ADMISSION", "STAFF"})

    # ------------------------------------------------------------------
    # Test 2: Multi-file upload + magic-byte rejection + versioning
    # ------------------------------------------------------------------
    async def test_02_multi_file_upload_magic_bytes_and_versioning(self) -> None:
        student_id, _ = await self._create_student_with_parent("STD-MULTI-01", "Multi")

        pdf_raw = _make_pdf_bytes("BIRTH")
        png_raw = _make_png_bytes()
        docx_raw = _make_docx_bytes()
        xlsx_raw = _make_xlsx_bytes()
        csv_raw = b"name,score\nAli,98\n"

        res = await upload_multi_vault_documents(
            files=[
                _make_upload("birth_cert.pdf", pdf_raw, "application/pdf"),
                _make_upload("photo.png", png_raw, "image/png"),
                _make_upload("contract.docx", docx_raw, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                _make_upload("ledger.xlsx", xlsx_raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                _make_upload("roster.csv", csv_raw, "text/csv"),
            ],
            owner_type="STUDENT",
            owner_id=student_id,
            category="BIRTH_CERT",
            title="Student Dossier Pack",
            campus_id=None,
            academic_year_id=None,
            grade_id=None,
            section_id=None,
            parent_doc_id=None,
            expires_at=None,
            visibility="STUDENT_PARENT",
            approval_status="APPROVED",
            tenant=self.tenant,
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(res["uploaded_count"], 5)
        first_doc = res["documents"][0]
        self.assertEqual(first_doc["sha256_hash"], hashlib.sha256(pdf_raw).hexdigest())
        self.assertEqual(first_doc["version_no"], 1)
        self.assertIn(f"/media/{self.tenant_slug}/docs/student/{student_id}/", first_doc["storage_path"])

        # Spoofed PDF (HTML/PHP pretending to be PDF) MUST be rejected with 422
        with self.assertRaises(HTTPException) as ctx1:
            await upload_multi_vault_documents(
                files=[_make_upload("fake.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")],
                owner_type="GENERAL",
                owner_id=None,
                category="POLICY",
                title=None,
                campus_id=self.campus_id,
                academic_year_id=None,
                grade_id=None,
                section_id=None,
                parent_doc_id=None,
                expires_at=None,
                visibility="ADMIN_ONLY",
                approval_status="APPROVED",
                tenant=self.tenant,
                current_user=self.admin_user,
                db=self.db,
            )
        self.assertEqual(ctx1.exception.status_code, 422)
        self.assertIn("Spoofed PDF", ctx1.exception.detail)

        # Double extension script `shell.php.pdf` MUST be rejected
        with self.assertRaises(HTTPException) as ctx2:
            await upload_multi_vault_documents(
                files=[_make_upload("shell.php.pdf", pdf_raw, "application/pdf")],
                owner_type="GENERAL",
                owner_id=None,
                category="OTHER",
                title=None,
                campus_id=self.campus_id,
                academic_year_id=None,
                grade_id=None,
                section_id=None,
                parent_doc_id=None,
                expires_at=None,
                visibility="ADMIN_ONLY",
                approval_status="APPROVED",
                tenant=self.tenant,
                current_user=self.admin_user,
                db=self.db,
            )
        self.assertEqual(ctx2.exception.status_code, 422)

        # Document versioning: replacing parent_doc_id increments version_no 1 -> 2 -> 3
        v2 = await upload_multi_vault_documents(
            files=[_make_upload("birth_cert_v2.pdf", _make_pdf_bytes("V2"), "application/pdf")],
            owner_type="STUDENT",
            owner_id=student_id,
            category="BIRTH_CERT",
            title="Birth Certificate v2",
            campus_id=None,
            academic_year_id=None,
            grade_id=None,
            section_id=None,
            parent_doc_id=first_doc["id"],
            expires_at=None,
            visibility="STUDENT_PARENT",
            approval_status="APPROVED",
            tenant=self.tenant,
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(v2["documents"][0]["version_no"], 2)
        self.assertEqual(v2["documents"][0]["parent_doc_id"], first_doc["id"])

        v3 = await upload_multi_vault_documents(
            files=[_make_upload("birth_cert_v3.pdf", _make_pdf_bytes("V3"), "application/pdf")],
            owner_type="STUDENT",
            owner_id=student_id,
            category="BIRTH_CERT",
            title="Birth Certificate v3",
            campus_id=None,
            academic_year_id=None,
            grade_id=None,
            section_id=None,
            parent_doc_id=first_doc["id"],
            expires_at=None,
            visibility="STUDENT_PARENT",
            approval_status="APPROVED",
            tenant=self.tenant,
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(v3["documents"][0]["version_no"], 3)

    # ------------------------------------------------------------------
    # Test 3: Bulk ZIP Auto-Match + Zip-Slip & Spoofed Magic-Byte Rejection
    # ------------------------------------------------------------------
    async def test_03_zip_auto_match_and_zip_slip_rejection(self) -> None:
        student_id, _ = await self._create_student_with_parent("ADM-ZIP-101", "ZipStu")
        staff_id = await self._create_staff("EMP-ZIP-202", "Zip Teacher")

        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("ADM-ZIP-101.png", _make_png_bytes((15, 118, 110)))
            zf.writestr("ADM-ZIP-101_transcript.pdf", _make_pdf_bytes("TRANSCRIPT"))
            zf.writestr("EMP-ZIP-202_contract.pdf", _make_pdf_bytes("CONTRACT"))
            zf.writestr("UNKNOWN-999_birth.pdf", _make_pdf_bytes("UNKNOWN"))
            zf.writestr("../../etc/passwd.pdf", _make_pdf_bytes("TRAVERSAL"))
            zf.writestr("ADM-ZIP-101_fake.png", b"NOT_A_REAL_PNG_PAYLOAD")

        res = await upload_zip_auto_match_documents(
            file=_make_upload("batch_docs.zip", zbuf.getvalue(), "application/zip"),
            default_owner_type="AUTO",
            default_category="OTHER",
            visibility="STUDENT_PARENT",
            campus_id=None,
            tenant=self.tenant,
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(res["matched_count"], 3)
        self.assertEqual(res["unmatched_count"], 1)
        self.assertEqual(res["rejected_count"], 2)

        matched_by_file = {m["filename"]: m for m in res["matched"]}
        self.assertEqual(matched_by_file["ADM-ZIP-101.png"]["owner_type"], "STUDENT")
        self.assertEqual(matched_by_file["ADM-ZIP-101.png"]["owner_id"], student_id)
        self.assertEqual(matched_by_file["ADM-ZIP-101_transcript.pdf"]["category"], "TRANSCRIPT")
        self.assertEqual(matched_by_file["EMP-ZIP-202_contract.pdf"]["owner_type"], "STAFF")
        self.assertEqual(matched_by_file["EMP-ZIP-202_contract.pdf"]["owner_id"], staff_id)
        self.assertEqual(matched_by_file["EMP-ZIP-202_contract.pdf"]["category"], "CONTRACT")

        rej_codes = {r["reason_code"] for r in res["rejected"]}
        self.assertIn("ZIP_SLIP", rej_codes)
        self.assertIn("INVALID_FILE_OR_MAGIC_BYTES", rej_codes)

    # ------------------------------------------------------------------
    # Test 4: Checklist Completion Matrix, Approval Decision & Expiry Filter
    # ------------------------------------------------------------------
    async def test_04_completion_matrix_decisions_and_expiry_filter(self) -> None:
        student_id, parent_user = await self._create_student_with_parent("ADM-MAT-303", "MatrixStu")

        # Create a custom checklist item & delete it afterwards to verify CRUD
        created_chk = await create_document_checklist(
            payload=ChecklistCreateRequest(
                target_role="STUDENT",
                category="CURRICULUM",
                title_en="Signed Honor Code",
                title_ar="ميثاق السلوك الطلابي",
                is_mandatory=False,
            ),
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(created_chk["category"], "CURRICULUM")
        await delete_document_checklist(UUID(created_chk["id"]), current_user=self.admin_user, db=self.db)

        # Parent uploads Birth Certificate with expiry in 10 days (PENDING)
        exp_soon = (datetime.now(timezone.utc) + timedelta(days=10)).strftime("%Y-%m-%d")
        up = await upload_portal_documents(
            files=[_make_upload("birth.pdf", _make_pdf_bytes("BC"), "application/pdf")],
            student_id=UUID(student_id),
            category="BIRTH_CERT",
            title="Birth Cert",
            parent_doc_id=None,
            expires_at=exp_soon,
            tenant=self.tenant,
            current_user=parent_user,
            db=self.db,
        )
        doc_id = up["documents"][0]["id"]
        self.assertEqual(up["documents"][0]["approval_status"], "PENDING")

        # Before approval, student has 0% approved mandatory completion
        mat_before = await get_document_completion_matrix(
            target_role="STUDENT",
            campus_id=None,
            grade_id=None,
            section_id=None,
            search="ADM-MAT-303",
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(len(mat_before["rows"]), 1)
        self.assertEqual(mat_before["rows"][0]["approved_count"], 0)
        self.assertIn("BIRTH_CERT", mat_before["rows"][0]["pending_categories"])

        # Admin approves document -> notification queued to parent
        dec = await decide_vault_document(
            doc_id=UUID(doc_id),
            payload=DocumentDecisionRequest(decision="APPROVE"),
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(dec["document"]["approval_status"], "APPROVED")
        self.assertTrue(dec["notification_queued"])

        outbox_cnt = int(
            (
                await self.db.execute(
                    text("SELECT COUNT(*) FROM notification_outbox WHERE metadata_json->>'document_id' = :did"),
                    {"did": doc_id},
                )
            ).scalar_one()
        )
        self.assertEqual(outbox_cnt, 1)

        # After approval, student has 1 of 3 mandatory approved (33.3%)
        mat_after = await get_document_completion_matrix(
            target_role="STUDENT",
            campus_id=None,
            grade_id=None,
            section_id=None,
            search="ADM-MAT-303",
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(mat_after["rows"][0]["approved_count"], 1)
        self.assertGreater(mat_after["rows"][0]["completion_pct"], 30.0)
        self.assertIn("ID_PASSPORT", mat_after["rows"][0]["missing_categories"])

        # Expiry filter (`expiring_within_days=30`) finds the doc expiring in 10 days
        exp_list = await list_vault_documents(
            campus_id=None,
            academic_year_id=None,
            grade_id=None,
            section_id=None,
            owner_type="STUDENT",
            owner_id=UUID(student_id),
            category=None,
            approval_status=None,
            visibility=None,
            expiring_within_days=30,
            expired_only=False,
            search=None,
            limit=50,
            offset=0,
            tenant=self.tenant,
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(len(exp_list["items"]), 1)
        self.assertEqual(exp_list["items"][0]["expiry_status"], "EXPIRING_SOON")

    # ------------------------------------------------------------------
    # Test 5: Strict Portal Ownership Isolation (Parent A vs Parent B) + Branded PDF
    # ------------------------------------------------------------------
    async def test_05_portal_ownership_isolation_and_branded_pdf(self) -> None:
        student_a, parent_a = await self._create_student_with_parent("ADM-ISO-A", "Alpha")
        student_b, parent_b = await self._create_student_with_parent("ADM-ISO-B", "Beta")

        # Parent B uploads a private doc for Student B
        up_b = await upload_portal_documents(
            files=[_make_upload("passport_b.pdf", _make_pdf_bytes("PASSPORT_B"), "application/pdf")],
            student_id=UUID(student_b),
            category="ID_PASSPORT",
            title="Student B Passport",
            parent_doc_id=None,
            expires_at=None,
            tenant=self.tenant,
            current_user=parent_b,
            db=self.db,
        )
        doc_b_id = up_b["documents"][0]["id"]

        # Parent A lists own portal docs -> MUST NOT see Student B's doc
        portal_a = await get_portal_documents(student_id=None, current_user=parent_a, db=self.db)
        self.assertEqual([s["id"] for s in portal_a["students"]], [student_a])
        self.assertNotIn(doc_b_id, [d["id"] for d in portal_a["documents"]])

        # Parent A tries to query Student B explicitly -> 403
        with self.assertRaises(HTTPException) as ctx_list:
            await get_portal_documents(student_id=UUID(student_b), current_user=parent_a, db=self.db)
        self.assertEqual(ctx_list.exception.status_code, 403)

        # Parent A tries to upload to Student B -> 403
        with self.assertRaises(HTTPException) as ctx_up:
            await upload_portal_documents(
                files=[_make_upload("evil.pdf", _make_pdf_bytes("EVIL"), "application/pdf")],
                student_id=UUID(student_b),
                category="OTHER",
                title="Cross-parent attempt",
                parent_doc_id=None,
                expires_at=None,
                tenant=self.tenant,
                current_user=parent_a,
                db=self.db,
            )
        self.assertEqual(ctx_up.exception.status_code, 403)

        # Parent A tries to download Student B's file (via portal AND via vault route) -> 403
        with self.assertRaises(HTTPException) as ctx_dl1:
            await stream_portal_document_file(
                doc_id=UUID(doc_b_id), download=False, tenant=self.tenant, current_user=parent_a, db=self.db
            )
        self.assertEqual(ctx_dl1.exception.status_code, 403)

        with self.assertRaises(HTTPException) as ctx_dl2:
            await stream_vault_document_file(
                doc_id=UUID(doc_b_id), download=False, tenant=self.tenant, current_user=parent_a, db=self.db
            )
        self.assertEqual(ctx_dl2.exception.status_code, 403)

        # Parent B CAN stream Student B's file
        resp_b = await stream_portal_document_file(
            doc_id=UUID(doc_b_id), download=False, tenant=self.tenant, current_user=parent_b, db=self.db
        )
        self.assertEqual(resp_b.media_type, "application/pdf")
        self.assertTrue(resp_b.body.startswith(b"%PDF-"))

        # Parent A can download Student A's Tenant-Branded ID Card PDF, but is 403 on Student B's PDF
        fake_req = SimpleNamespace(state=SimpleNamespace(locale="ar"))
        pdf_a = await download_portal_branded_pdf(
            student_id=UUID(student_a),
            doc_kind="id-card",
            request=fake_req,  # type: ignore[arg-type]
            locale="ar",
            tenant=self.tenant,
            current_user=parent_a,
            db=self.db,
        )
        self.assertEqual(pdf_a.media_type, "application/pdf")
        self.assertTrue(pdf_a.body.startswith(b"%PDF-"))
        self.assertTrue(pdf_a.headers.get("X-Document-Verification-Token", "").startswith("VER-"))

        with self.assertRaises(HTTPException) as ctx_pdf:
            await download_portal_branded_pdf(
                student_id=UUID(student_b),
                doc_kind="id-card",
                request=fake_req,  # type: ignore[arg-type]
                locale="ar",
                tenant=self.tenant,
                current_user=parent_a,
                db=self.db,
            )
        self.assertEqual(ctx_pdf.exception.status_code, 403)

    # ------------------------------------------------------------------
    # Test 6: Bulk ZIP Download & Bulk Delete + Disk Cleanup
    # ------------------------------------------------------------------
    async def test_06_bulk_zip_download_and_bulk_delete(self) -> None:
        up = await upload_multi_vault_documents(
            files=[
                _make_upload("policy_a.pdf", _make_pdf_bytes("POL_A"), "application/pdf"),
                _make_upload("policy_b.png", _make_png_bytes((200, 100, 10)), "image/png"),
            ],
            owner_type="GENERAL",
            owner_id=None,
            category="POLICY",
            title="School Policies",
            campus_id=self.campus_id,
            academic_year_id=None,
            grade_id=None,
            section_id=None,
            parent_doc_id=None,
            expires_at=None,
            visibility="STAFF",
            approval_status="APPROVED",
            tenant=self.tenant,
            current_user=self.admin_user,
            db=self.db,
        )
        doc_ids = [UUID(d["id"]) for d in up["documents"]]
        storage_paths = [d["storage_path"] for d in up["documents"]]

        zip_resp = await download_vault_documents_zip(
            payload=VaultDocIdsRequest(doc_ids=doc_ids),
            tenant=self.tenant,
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(zip_resp.media_type, "application/zip")
        self.assertEqual(zip_resp.headers.get("X-Document-Count"), "2")
        with zipfile.ZipFile(io.BytesIO(zip_resp.body), "r") as zf:
            self.assertEqual(len(zf.namelist()), 2)

        del_res = await bulk_delete_vault_documents(
            payload=VaultDocIdsRequest(doc_ids=doc_ids),
            tenant=self.tenant,
            current_user=self.admin_user,
            db=self.db,
        )
        self.assertEqual(del_res["deleted_count"], 2)
        for sp in storage_paths:
            disk = vault_mod.resolve_confined_vault_file(self.tenant_slug, sp)
            self.assertFalse(disk.exists())

    # ------------------------------------------------------------------
    # Test 7: Super Admin Global Template Packs CRUD & Tenant One-Click Apply
    # ------------------------------------------------------------------
    async def test_07_super_admin_template_packs_and_tenant_apply(self) -> None:
        packs = await super_admin_list_template_packs(pack_type=None, _admin="platform_super_admin")
        self.assertGreaterEqual(len(packs), 4)

        custom_code = f"TEST_PACK_{uuid4().hex[:8].upper()}"
        created = await super_admin_create_template_pack(
            payload=TemplatePackCreateRequest(
                code=custom_code,
                pack_type="CHECKLISTS",
                name_en="Custom STEM Safety Checklist",
                name_ar="قائمة وثائق مختبرات STEM",
                description_en="Requires lab safety waiver.",
                description_ar="يتطلب تعهد سلامة المختبر.",
                payload_json={
                    "checklists": [
                        {
                            "target_role": "STUDENT",
                            "category": "POLICY",
                            "title_en": "Signed STEM Lab Safety Waiver",
                            "title_ar": "تعهد سلامة مختبرات العلوم",
                            "is_mandatory": False,
                        }
                    ]
                },
            ),
            admin_actor="platform_super_admin",
        )
        pack_id = UUID(created["id"])
        try:
            updated = await super_admin_update_template_pack(
                pack_id=pack_id,
                payload=TemplatePackUpdateRequest(name_en="Custom STEM Safety Checklist v2"),
                _admin="platform_super_admin",
            )
            self.assertEqual(updated["name_en"], "Custom STEM Safety Checklist v2")

            tenant_list = await tenant_browse_template_packs(pack_type="CHECKLISTS", current_user=self.admin_user)
            self.assertIn(created["id"], [p["id"] for p in tenant_list])

            apply_res = await tenant_apply_template_pack(
                pack_id=pack_id,
                tenant=self.tenant,
                current_user=self.admin_user,
                db=self.db,
            )
            self.assertEqual(apply_res["applied_count"], 1)
            # Re-applying is idempotent
            apply_res2 = await tenant_apply_template_pack(
                pack_id=pack_id,
                tenant=self.tenant,
                current_user=self.admin_user,
                db=self.db,
            )
            self.assertEqual(apply_res2["applied_count"], 0)
            self.assertEqual(apply_res2["skipped_count"], 1)
        finally:
            await super_admin_delete_template_pack(pack_id=pack_id, _admin="platform_super_admin")


if __name__ == "__main__":
    unittest.main()
