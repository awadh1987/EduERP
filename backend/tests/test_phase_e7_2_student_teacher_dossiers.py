"""Phase E7.2 Tests — Student & Teacher/Staff 360° Profiles, Personal Photos & Official Dossiers."""
from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.modules.sis.dossier_service import (  # noqa: E402
    MAX_ENTITY_PHOTO_BYTES,
    assert_confined_entity_media_url,
    assert_dossier_access,
    calculate_dossier_completeness,
    cleanup_replaced_entity_photo,
    compute_expiry_flag,
    render_staff_id_badge_and_dossier_html,
    render_student_id_card_and_dossier_html,
    store_entity_dossier_file,
    store_entity_photo,
    validate_document_verification_transition,
)

VALID_PNG_1 = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"1" * 32
VALID_PNG_2 = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"2" * 32
VALID_WEBP = b"RIFF\x24\x00\x00\x00WEBP" + b"\x00" * 24
VALID_PDF = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
VALID_SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><circle cx="5" cy="5" r="4"/></svg>'


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rev = down = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "revision":
                        rev = ast.literal_eval(node.value)
                    elif isinstance(target, ast.Name) and target.id == "down_revision":
                        down = ast.literal_eval(node.value)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id == "revision" and node.value is not None:
                    rev = ast.literal_eval(node.value)
                elif node.target.id == "down_revision" and node.value is not None:
                    down = ast.literal_eval(node.value)
        if rev:
            revs[str(rev)] = str(down) if down is not None else None
    referenced = {d for d in revs.values() if d is not None}
    heads = [r for r in revs if r not in referenced]
    return heads, revs


class TestPhaseE72MigrationAndRouterContracts(unittest.TestCase):
    def test_tenant_single_head_migration_0013_and_audit_triggers(self) -> None:
        heads, revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(heads), 1, f"Expected single tenant Alembic head, found: {heads}")
        self.assertIn("0013_student_teacher_dossiers", revs)
        self.assertEqual(
            revs["0013_student_teacher_dossiers"],
            "0012_user_profiles_and_security",
        )
        src = (
            BACKEND_ROOT / "alembic_tenant" / "versions" / "0013_student_teacher_dossiers.py"
        ).read_text(encoding="utf-8")
        for token in (
            "photo_url",
            "nationality",
            "blood_group",
            "emergency_contact_json",
            "address",
            "student_documents",
            "BIRTH_CERTIFICATE",
            "CUSTODY_GUARDIAN_PROOF",
            "qualifications_json",
            "specializations_json",
            "max_weekly_periods",
            "civil_service_grade",
            "staff_documents",
            "TEACHING_LICENSE",
            "BACKGROUND_MEDICAL_CLEARANCE",
            "trg_audit_student_documents",
            "trg_audit_staff_documents",
        ):
            self.assertIn(token, src)

    def test_sis_and_hr_router_endpoint_contracts(self) -> None:
        sis_src = (BACKEND_ROOT / "app" / "modules" / "sis" / "router.py").read_text(encoding="utf-8")
        for sig in (
            "/api/v1/sis/students/{student_id}/profile",
            "/api/v1/sis/students/{student_id}/photo",
            "/api/v1/sis/students/{student_id}/documents",
            "/api/v1/sis/students/{student_id}/documents/{document_id}/verify",
            "/api/v1/sis/students/{student_id}/id-card-pdf",
            "assert_campus_access",
            ".is_relative_to(",
        ):
            self.assertIn(sig, sis_src)

        hr_src = (BACKEND_ROOT / "app" / "modules" / "hr" / "router.py").read_text(encoding="utf-8")
        for sig in (
            '"/staff/{staff_id}"',
            '"/staff/{staff_id}/profile"',
            '"/staff/{staff_id}/photo"',
            '"/staff/{staff_id}/documents"',
            '"/staff/{staff_id}/documents/{document_id}/verify"',
            '"/staff/{staff_id}/id-badge-pdf"',
            "assert_campus_access",
            ".is_relative_to(",
        ):
            self.assertIn(sig, hr_src)


class TestPhotoAndDossierPathConfinement(unittest.TestCase):
    def test_student_and_staff_photo_confinement_and_auto_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            media_root = Path(tmpdir)
            sid = "11111111-2222-3333-4444-555555555555"
            other_sid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

            url1, path1, cleaned1 = store_entity_photo(
                media_root=media_root,
                tenant_slug="future-academy-ye",
                entity_kind="students",
                entity_id=sid,
                raw_bytes=VALID_PNG_1,
                content_type="image/png",
            )
            self.assertTrue(url1.startswith(f"/media/future-academy-ye/students/{sid}/photo."))
            self.assertTrue(path1.is_file())
            self.assertFalse(cleaned1)

            # Replacing photo cleans up old photo inside same student directory
            url2, path2, cleaned2 = store_entity_photo(
                media_root=media_root,
                tenant_slug="future-academy-ye",
                entity_kind="students",
                entity_id=sid,
                raw_bytes=VALID_WEBP,
                content_type="image/webp",
                old_photo_url=url1,
            )
            self.assertTrue(url2.endswith(".webp"))
            self.assertTrue(cleaned2)
            self.assertFalse(path1.exists())
            self.assertTrue(path2.is_file())

            # Forged cross-student cleanup attempt must NEVER delete another student's photo
            deleted_other = cleanup_replaced_entity_photo(
                media_root=media_root,
                tenant_slug="future-academy-ye",
                entity_kind="students",
                entity_id=other_sid,
                old_photo_url=url2,
                new_photo_url=f"/media/future-academy-ye/students/{other_sid}/photo.123456.png",
            )
            self.assertFalse(deleted_other)
            self.assertTrue(path2.is_file())

            # Staff photo strictly under /media/{slug}/staff/{id}/photo.*
            staff_id = "99999999-8888-7777-6666-555555555555"
            st_url, st_path, _ = store_entity_photo(
                media_root=media_root,
                tenant_slug="future-academy-ye",
                entity_kind="staff",
                entity_id=staff_id,
                raw_bytes=VALID_PNG_2,
                content_type="image/png",
            )
            self.assertTrue(st_url.startswith(f"/media/future-academy-ye/staff/{staff_id}/photo."))
            self.assertTrue(st_path.is_file())

            # SVG and >2MB uploads must be rejected for personal photos
            with self.assertRaises(ValueError):
                store_entity_photo(
                    media_root=media_root,
                    tenant_slug="future-academy-ye",
                    entity_kind="students",
                    entity_id=sid,
                    raw_bytes=VALID_SVG,
                    content_type="image/svg+xml",
                )
            with self.assertRaises(ValueError):
                store_entity_photo(
                    media_root=media_root,
                    tenant_slug="future-academy-ye",
                    entity_kind="staff",
                    entity_id=staff_id,
                    raw_bytes=VALID_PNG_1 + (b"\x00" * (MAX_ENTITY_PHOTO_BYTES + 1)),
                    content_type="image/png",
                )

    def test_official_dossier_files_confinement_and_traversal_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            media_root = Path(tmpdir)
            sid = "11111111-2222-3333-4444-555555555555"
            emp_id = "99999999-8888-7777-6666-555555555555"

            stu_url, stu_path, sha_s, size_s, mime_s = store_entity_dossier_file(
                media_root=media_root,
                tenant_slug="future-academy-ye",
                entity_kind="students",
                entity_id=sid,
                document_type="BIRTH_CERTIFICATE",
                raw_bytes=VALID_PDF,
                content_type="application/pdf",
            )
            self.assertTrue(
                stu_url.startswith(f"/media/future-academy-ye/students/{sid}/files/birth-certificate-")
            )
            self.assertTrue(stu_path.is_file())
            self.assertEqual(len(sha_s), 64)
            self.assertEqual(size_s, len(VALID_PDF))
            self.assertEqual(mime_s, "application/pdf")

            stf_url, stf_path, _, _, _ = store_entity_dossier_file(
                media_root=media_root,
                tenant_slug="future-academy-ye",
                entity_kind="staff",
                entity_id=emp_id,
                document_type="TEACHING_LICENSE",
                raw_bytes=VALID_PDF,
                content_type="application/pdf",
            )
            self.assertTrue(
                stf_url.startswith(f"/media/future-academy-ye/staff/{emp_id}/files/teaching-license-")
            )
            self.assertTrue(stf_path.is_file())

            # Path traversal, cross-tenant, and forged PDF header must fail
            with self.assertRaises(ValueError):
                assert_confined_entity_media_url(
                    f"/media/other-school/students/{sid}/files/birth-certificate-123.pdf",
                    tenant_slug="future-academy-ye",
                    entity_kind="students",
                    entity_id=sid,
                    subfolder="files",
                )
            with self.assertRaises(ValueError):
                assert_confined_entity_media_url(
                    f"/media/future-academy-ye/students/{sid}/files/../photo.png",
                    tenant_slug="future-academy-ye",
                    entity_kind="students",
                    entity_id=sid,
                    subfolder="files",
                )
            with self.assertRaises(ValueError):
                store_entity_dossier_file(
                    media_root=media_root,
                    tenant_slug="future-academy-ye",
                    entity_kind="students",
                    entity_id=sid,
                    document_type="BIRTH_CERTIFICATE",
                    raw_bytes=b"<script>alert(1)</script>",
                    content_type="application/pdf",
                )


class TestRbacAbacVerificationCompletenessAndPdf(unittest.TestCase):
    def test_rbac_and_campus_abac_denial(self) -> None:
        # Cross-campus access denied (403)
        with self.assertRaises(PermissionError):
            assert_dossier_access(
                actor_permissions={"sis.students.read"},
                actor_campus_ids={"campus-boys"},
                has_all_campus_access=False,
                target_campus_ids={"campus-girls"},
                required_permission="sis.students.read",
            )

        # Missing permission denied (403)
        with self.assertRaises(PermissionError):
            assert_dossier_access(
                actor_permissions={"sis.students.read"},
                actor_campus_ids={"campus-girls"},
                has_all_campus_access=False,
                target_campus_ids={"campus-girls"},
                required_permission="sis.students.write",
            )

        # Matching campus + permission succeeds
        assert_dossier_access(
            actor_permissions={"hr.staff.write"},
            actor_campus_ids={"campus-boys"},
            has_all_campus_access=False,
            target_campus_ids={"campus-boys"},
            required_permission="hr.staff.write",
        )

        # Self read allowed for teacher/staff self-view
        assert_dossier_access(
            actor_permissions=set(),
            actor_campus_ids=set(),
            has_all_campus_access=False,
            target_campus_ids={"campus-boys"},
            required_permission="hr.staff.read",
            is_self_owner=True,
            allow_self_read=True,
        )

    def test_verification_state_machine_and_dossier_completeness(self) -> None:
        self.assertEqual(validate_document_verification_transition("PENDING", "VERIFIED"), "VERIFIED")
        self.assertEqual(
            validate_document_verification_transition(
                "PENDING", "REJECTED", rejection_reason="Expired ID copy"
            ),
            "REJECTED",
        )
        self.assertEqual(validate_document_verification_transition("REJECTED", "VERIFIED"), "VERIFIED")

        # Missing rejection reason or illegal VERIFIED -> PENDING rejected
        with self.assertRaises(ValueError):
            validate_document_verification_transition("PENDING", "REJECTED")
        with self.assertRaises(ValueError):
            validate_document_verification_transition("VERIFIED", "PENDING")

        # Expiry flags
        ref = date(2026, 12, 26)
        self.assertEqual(compute_expiry_flag(None, today=ref), "NONE")
        self.assertEqual(compute_expiry_flag(date(2026, 12, 20), today=ref), "EXPIRED")
        self.assertEqual(compute_expiry_flag(date(2027, 1, 10), today=ref), "EXPIRING_SOON")
        self.assertEqual(compute_expiry_flag(date(2028, 5, 1), today=ref), "VALID")

        # Completeness calculation for staff dossier (5 required docs + photo = 6 slots)
        staff_docs = [
            {"document_type": "NATIONAL_ID_PASSPORT", "verification_status": "VERIFIED", "expires_at": date(2028, 4, 1)},
            {"document_type": "ACADEMIC_DEGREE", "verification_status": "VERIFIED", "expires_at": None},
            {"document_type": "TEACHING_LICENSE", "verification_status": "VERIFIED", "expires_at": date(2027, 1, 10)},
            {"document_type": "EMPLOYMENT_CONTRACT", "verification_status": "VERIFIED", "expires_at": date(2027, 7, 31)},
            {"document_type": "BACKGROUND_MEDICAL_CLEARANCE", "verification_status": "PENDING", "expires_at": date(2026, 12, 20)},
        ]
        summary = calculate_dossier_completeness("staff", staff_docs, has_photo=True, today=ref)
        self.assertEqual(summary["required_documents"], 5)
        self.assertEqual(summary["verified_required"], 4)
        self.assertEqual(summary["expiring_soon_count"], 1)
        self.assertEqual(summary["expired_count"], 1)
        self.assertEqual(summary["completeness_pct"], 83)
        self.assertFalse(summary["is_complete"])

    def test_printable_bilingual_id_card_and_badge_html_escaping(self) -> None:
        student_html = render_student_id_card_and_dossier_html(
            {
                "full_name_ar": "سلمى <script>alert(1)</script>",
                "full_name_en": "Salma Al-Yafei",
                "admission_no": "ADM-2026-0041",
                "grade_label": "Grade 6 - B",
                "campus_label": "Girls Wing",
                "blood_group": "O+",
                "nationality": "Yemeni",
                "qr_badge_token": "STU-QR-0041",
                "photo_url": "/media/future-academy-ye/students/st-1/photo.123.jpg",
                "documents": [{"title_ar": "شهادة الميلاد", "title_en": "Birth Cert", "verification_status": "VERIFIED"}],
            },
            tenant_slug="future-academy-ye",
            school_name_ar="أكاديمية المستقبل",
            school_name_en="Future Academy",
            locale="ar",
        )
        self.assertIn("dir='rtl'", student_html)
        self.assertNotIn("<script>", student_html)
        self.assertIn("/media/future-academy-ye/students/st-1/photo.123.jpg", student_html)

        staff_html = render_staff_id_badge_and_dossier_html(
            {
                "full_name_ar": "أ. عمر باوزير",
                "full_name_en": "Omar Bawazir",
                "employee_code": "EMP-2021-014",
                "designation_en": "Senior Math Teacher",
                "contract_type": "FULL_TIME",
                "civil_service_grade": "Grade 4",
                "max_weekly_periods": 24,
                "photo_url": "https://evil.example/steal.png",  # must be stripped!
                "documents": [],
            },
            tenant_slug="future-academy-ye",
            school_name_ar="أكاديمية المستقبل",
            school_name_en="Future Academy",
            locale="en",
        )
        self.assertIn("dir='ltr'", staff_html)
        self.assertNotIn("https://evil.example", staff_html)


if __name__ == "__main__":
    unittest.main()
