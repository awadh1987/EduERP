"""Phase E4 Unit & Contract Tests:
  - Single-head tenant Alembic migration 0010 + append-only audit triggers
  - Enhanced Registration: dynamic wizard validation, sibling auto-linking, zero-PII QR status, MINISTRY_INTAKE bulk import
  - Multi-Scope Libraries: tenant/campus/grade/digital scopes, /media/ confinement, balanced DR 1200 / CR 4150 fine GL posting
  - Extended Campus-Life: enabled_modules gating, clash-free substitutions, strict ABAC counseling isolation,
    canteen wallet balanced Double-Entry GL & automatic Health/Clinic allergy blocking, Jitsi PTC room URL
"""
from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.modules.campus_life.router import (  # noqa: E402
    assert_counseling_abac_access,
    assert_module_enabled,
    build_ptc_jitsi_room_url,
    build_wallet_gl_journal,
    evaluate_canteen_pos_checkout,
    find_clash_free_substitutes,
)
from app.modules.documents.router import validate_bulk_import_rows  # noqa: E402
from app.modules.library.router import (  # noqa: E402
    build_library_fine_gl_entry,
    validate_digital_library_asset_url,
    validate_library_scope,
)
from app.modules.sis.router import (  # noqa: E402
    build_application_status_token,
    build_public_application_status_view,
    validate_dynamic_registration_intake,
)


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        rev_val = None
        down_val = None
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                    if target.id == "revision" and isinstance(node.value.value, str):
                        rev_val = node.value.value
                    elif target.id == "down_revision" and isinstance(node.value.value, str):
                        down_val = node.value.value
        if rev_val:
            revs[rev_val] = down_val
    downs = {d for d in revs.values() if d}
    heads = sorted(set(revs.keys()) - downs)
    return heads, revs


class TestPhaseE4MigrationAndRegistration(unittest.TestCase):
    def test_single_head_migration_0010_and_audit_triggers(self) -> None:
        heads, revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(heads), 1)
        self.assertIn("0010_registration_libraries_and_campus_life", revs)
        self.assertEqual(
            revs["0010_registration_libraries_and_campus_life"],
            "0009_curricula_and_remote_exams",
        )
        src = (
            BACKEND_ROOT
            / "alembic_tenant"
            / "versions"
            / "0010_registration_libraries_and_campus_life.py"
        ).read_text(encoding="utf-8")
        for trigger_name in (
            "trg_audit_library_fines",
            "trg_audit_counseling_safeguarding_cases",
            "trg_audit_student_wallets",
            "trg_audit_canteen_pos_transactions",
        ):
            self.assertIn(trigger_name, src)

        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("app.include_router(library_router)", main_src)
        self.assertIn("app.include_router(campus_life_router)", main_src)

    def test_dynamic_registration_sibling_linking_and_sector_rules(self) -> None:
        priv = validate_dynamic_registration_intake(
            sector="PRIVATE",
            tenant_slug="future-academy-ye",
            guardian_phone="+967 777 412 880",
            existing_guardian_phones={"+967777412880"},
            public_zoning_code=None,
            seat_deposit_amount=50000,
            document_urls=["/media/future-academy-ye/admissions/birth-cert.pdf"],
            allergies=["Peanuts"],
        )
        self.assertTrue(priv["auto_linked_sibling"])
        self.assertEqual(priv["seat_deposit_status"], "PENDING")

        with self.assertRaises(ValueError):
            validate_dynamic_registration_intake(
                sector="PUBLIC",
                tenant_slug="sanaa-public-01",
                guardian_phone="+967 771 000 111",
                existing_guardian_phones=set(),
                public_zoning_code="",
                seat_deposit_amount=0,
                document_urls=[],
            )

        with self.assertRaises(ValueError):
            validate_dynamic_registration_intake(
                sector="PRIVATE",
                tenant_slug="future-academy-ye",
                guardian_phone="+967 771 000 111",
                existing_guardian_phones=set(),
                public_zoning_code=None,
                seat_deposit_amount=0,
                document_urls=["/media/other-school/evil.pdf"],
            )

    def test_public_application_status_view_leaks_zero_pii_and_ministry_intake_bulk(self) -> None:
        tok = build_application_status_token("future-academy-ye", "APP-2026-0101")
        self.assertTrue(tok.startswith("APPTRK-APP-2026-0101-"))

        safe = build_public_application_status_view(
            {
                "reference_no": "APP-2026-0101",
                "status": "EXAM",
                "institution_sector": "PRIVATE",
                "grade_label": "Grade 7 Preparatory",
                "campus_code": "MAIN-BOYS",
                "waitlist_position": 2,
                "interview_scheduled_at": "2026-12-30T09:00:00Z",
                "seat_deposit_status": "PAID",
                "linked_sibling_student_id": "stu-1",
                "student_name_en": "SECRET NAME",
                "guardian_phone": "+967777000000",
                "national_id": "0101010101",
            }
        )
        self.assertNotIn("student_name_en", safe)
        self.assertNotIn("guardian_phone", safe)
        self.assertNotIn("national_id", safe)
        self.assertTrue(safe["sibling_linked"])

        report = validate_bulk_import_rows(
            "MINISTRY_INTAKE",
            [
                {
                    "ministry_ref_no": "MOE-2026-001",
                    "student_name_ar": "خالد محمد",
                    "student_name_en": "Khaled Mohammed",
                    "grade_code": "G10",
                    "public_zoning_code": "SAN-ZONE-04",
                    "guardian_phone": "+967771234567",
                }
            ],
        )
        self.assertTrue(report["can_commit"])


class TestPhaseE4LibrariesAndCampusLife(unittest.TestCase):
    def test_multi_scope_library_and_balanced_fine_to_ar_gl_posting(self) -> None:
        self.assertEqual(
            validate_library_scope("GRADE", grade_code="PG-PHD")["grade_code"],
            "PG-PHD",
        )
        with self.assertRaises(ValueError):
            validate_library_scope("GRADE", grade_code="INVALID-99")

        self.assertEqual(
            validate_digital_library_asset_url(
                "/media/future-academy-ye/library/physics-g10.pdf",
                "future-academy-ye",
            ),
            "/media/future-academy-ye/library/physics-g10.pdf",
        )
        with self.assertRaises(ValueError):
            validate_digital_library_asset_url(
                "/media/future-academy-ye/library/shell.php",
                "future-academy-ye",
            )

        gl = build_library_fine_gl_entry(
            student_id="stu-1",
            loan_id="loan-9",
            overdue_days=5,
            daily_rate=500,
        )
        self.assertTrue(gl["balanced"])
        self.assertEqual(gl["debit_gl_code"], "1200")
        self.assertEqual(gl["credit_gl_code"], "4150")
        self.assertEqual(gl["total_debit"], 2500.0)
        self.assertEqual(gl["total_credit"], 2500.0)

    def test_canteen_wallet_gl_balance_allergy_blocking_and_daily_cap(self) -> None:
        blocked = evaluate_canteen_pos_checkout(
            wallet_balance=10000,
            daily_spent_today=500,
            daily_spend_cap=4000,
            is_frozen=False,
            student_allergies=["Peanuts", "Sesame"],
            cart_items=[{"name": "Peanut Butter Sandwich", "price": 1200, "qty": 1, "allergens": ["peanuts"]}],
        )
        self.assertFalse(blocked["allowed"])
        self.assertEqual(blocked["reason_code"], "ALLERGY_BLOCKED")

        cap_hit = evaluate_canteen_pos_checkout(
            wallet_balance=10000,
            daily_spent_today=3500,
            daily_spend_cap=4000,
            is_frozen=False,
            student_allergies=["Peanuts"],
            cart_items=[{"name": "Fresh Fruit Cup", "price": 800, "qty": 1, "allergens": []}],
        )
        self.assertFalse(cap_hit["allowed"])
        self.assertEqual(cap_hit["reason_code"], "DAILY_CAP_EXCEEDED")

        ok = evaluate_canteen_pos_checkout(
            wallet_balance=10000,
            daily_spent_today=1000,
            daily_spend_cap=4000,
            is_frozen=False,
            student_allergies=["Peanuts"],
            cart_items=[{"name": "Fresh Fruit Cup", "price": 800, "qty": 1, "allergens": []}],
        )
        self.assertTrue(ok["allowed"])
        self.assertEqual(ok["remaining_balance"], 9200.0)

        topup_gl = build_wallet_gl_journal(tx_type="TOPUP", amount=15000)
        purchase_gl = build_wallet_gl_journal(tx_type="PURCHASE", amount=800)
        self.assertTrue(topup_gl["balanced"])
        self.assertEqual(topup_gl["lines"][0]["gl_account_code"], "1110")
        self.assertEqual(topup_gl["lines"][1]["gl_account_code"], "2150")
        self.assertTrue(purchase_gl["balanced"])
        self.assertEqual(purchase_gl["lines"][0]["gl_account_code"], "2150")
        self.assertEqual(purchase_gl["lines"][1]["gl_account_code"], "4160")

    def test_strict_abac_counseling_isolation_substitutions_and_module_gating(self) -> None:
        # Teacher and Accountant MUST be denied counseling access
        with self.assertRaises(PermissionError):
            assert_counseling_abac_access(
                user_roles=["TEACHER"],
                confidentiality_level="RESTRICTED_COUNSELOR",
                user_campus_ids=["campus-1"],
                case_campus_id="campus-1",
            )
        # Principal denied SAFEGUARDING_LEAD_ONLY case
        with self.assertRaises(PermissionError):
            assert_counseling_abac_access(
                user_roles=["SCHOOL_PRINCIPAL"],
                confidentiality_level="SAFEGUARDING_LEAD_ONLY",
                user_campus_ids=["campus-1"],
                case_campus_id="campus-1",
            )
        # Counselor out-of-campus denied
        with self.assertRaises(PermissionError):
            assert_counseling_abac_access(
                user_roles=["SCHOOL_COUNSELOR"],
                confidentiality_level="RESTRICTED_COUNSELOR",
                user_campus_ids=["campus-2"],
                case_campus_id="campus-1",
            )
        # In-campus counselor allowed for RESTRICTED_COUNSELOR
        assert_counseling_abac_access(
            user_roles=["SCHOOL_COUNSELOR"],
            confidentiality_level="RESTRICTED_COUNSELOR",
            user_campus_ids=["campus-1"],
            case_campus_id="campus-1",
        )

        # Clash-free substitutions filter out busy, on-leave, and absent teachers
        free = find_clash_free_substitutes(
            day_of_week="MON",
            period_no=2,
            absent_teacher_id="t-1",
            candidate_teachers=[
                {"teacher_id": "t-1", "name": "Absent"},
                {"teacher_id": "t-2", "name": "Busy"},
                {"teacher_id": "t-3", "name": "On Leave"},
                {"teacher_id": "t-4", "name": "Free"},
            ],
            occupied_teacher_ids_at_slot={"t-2"},
            on_approved_leave_ids={"t-3"},
        )
        self.assertEqual([t["teacher_id"] for t in free], ["t-4"])

        # enabled_modules feature gate & Jitsi PTC room URL
        assert_module_enabled(["canteen_wallet", "library"], "canteen_wallet")
        url = build_ptc_jitsi_room_url("future-academy-ye", "PTC-2026-T1")
        self.assertTrue(url.startswith("https://meet."))
        self.assertIn("future-academy-ye-ptc-2026-t1", url)


if __name__ == "__main__":
    unittest.main()
