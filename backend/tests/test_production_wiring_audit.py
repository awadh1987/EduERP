"""Production Audit & Full-Stack Wiring Regression Tests."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


class TestZeroMocksAndProductionRoutes(unittest.TestCase):
    def test_no_hardcoded_demo_arrays_in_wired_dashboards_and_portal(self) -> None:
        targets = [
            REPO_ROOT / "frontend/src/components/dashboard/SchoolAdminDashboard.tsx",
            REPO_ROOT / "frontend/src/components/dashboard/LiveModulePanels.tsx",
            REPO_ROOT / "frontend/src/components/dashboard/LiveOperationsPanels.tsx",
            REPO_ROOT / "frontend/src/components/dashboard/TenantBillingInfraHub.tsx",
            REPO_ROOT / "frontend/src/components/portal/ParentStudentPortal.tsx",
            REPO_ROOT / "frontend/src/components/super-admin/SuperAdminDashboard.tsx",
            REPO_ROOT / "frontend/src/components/super-admin/SuperAdminCommercialConsole.tsx",
            REPO_ROOT / "frontend/src/components/shared/PhaseE72DossiersPanels.tsx",
            REPO_ROOT / "frontend/src/components/shared/NextAICopilotDrawer.tsx",
        ]
        forbidden = (
            "RCP-2026-0081",
            "RCP-2026-0082",
            "Omar Tariq",
            "Sara Nadia",
            "EMP-2019-006",
            "EMP-2021-014",
            "أ. هدى الشريف",
            "أ. عمر باوزير",
            "alnoor-academy",
            "Al-Noor International Academy",
            "تمت معالجة الاستعلام ضمن سياسة HYBRID_FALLBACK",
        )
        for path in targets:
            src = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, src, f"Forbidden mock token '{token}' found in {path.name}")

    def test_all_newly_wired_fastapi_routes_registered(self) -> None:
        from app.main import app

        paths = {getattr(r, "path", "") for r in app.routes}
        expected_paths = {
            "/api/v1/public/onboarding/plans",
            "/api/v1/public/onboarding/probe-external-db",
            "/api/v1/public/admissions/catalog",
            "/api/v1/campuses",
            "/api/v1/portal/me/overview",
            "/api/v1/super-admin/tenants",
            "/api/v1/super-admin/system-health",
            "/api/v1/super-admin/audit-logs",
            "/api/v1/super-admin/tenants/{slug}/impersonate",
            "/api/v1/super-admin/tenants/{slug}/isolation-check",
            "/api/v1/super-admin/billing/subscriptions",
            "/api/v1/super-admin/billing/analytics",
            "/api/v1/super-admin/payment-gateways/bank-slips",
            "/api/v1/super-admin/backups",
            "/api/v1/academics/exams",
            "/api/v1/attendance/daily",
            "/api/v1/finance/receipts",
            "/api/v1/finance/journals",
            "/api/v1/finance/budgets",
            "/api/v1/hr/leaves",
            "/api/v1/hr/payroll/runs",
            "/api/v1/operations/transport/assignments",
            "/api/v1/library/items",
            "/api/v1/campus-life/substitutions",
            "/api/v1/campus-life/counseling/cases",
            "/api/v1/campus-life/clinic/visits",
            "/api/v1/campus-life/canteen/wallets",
            "/api/v1/campus-life/hostel/allocations",
            "/api/v1/campus-life/events",
            "/api/v1/campus-life/qa-packs",
            "/api/v1/curricula",
            "/api/v1/curricula/units",
            "/api/v1/remote-exams/sessions",
            "/api/v1/remote-exams/submissions",
            "/api/v1/lms/insights",
            "/api/v1/documents/search",
            "/api/v1/cms/media/{asset_id}",
            "/api/v1/system/backups/{bundle_name}/download",
        }
        missing = sorted(expected_paths - paths)
        self.assertEqual(missing, [], f"Missing expected FastAPI routes: {missing}")

    def test_forgot_and_reset_password_pages_exist(self) -> None:
        self.assertTrue((REPO_ROOT / "frontend/src/app/forgot-password/page.tsx").is_file())
        self.assertTrue((REPO_ROOT / "frontend/src/app/reset-password/page.tsx").is_file())

    def test_full_crud_endpoints_registered(self) -> None:
        from app.main import app

        route_methods: dict[str, set[str]] = {}
        for r in app.routes:
            p = getattr(r, "path", "")
            m = getattr(r, "methods", set())
            if p and m:
                route_methods.setdefault(p, set()).update(m)

        required_pairs = [
            ("/api/v1/super-admin/tenants/{slug}", {"PATCH", "DELETE"}),
            ("/api/v1/super-admin/users", {"GET", "POST"}),
            ("/api/v1/super-admin/users/{user_id}", {"PATCH", "DELETE"}),
            ("/api/v1/super-admin/billing/plans/{plan_id}", {"PATCH", "DELETE"}),
            ("/api/v1/super-admin/billing/coupons/{coupon_id}", {"PATCH", "DELETE"}),
            ("/api/v1/super-admin/payment-gateways/{provider}", {"PUT", "DELETE"}),
            ("/api/v1/hr/staff/{staff_id}", {"PATCH", "DELETE"}),
            ("/api/v1/hr/leaves/{leave_id}", {"DELETE"}),
            ("/api/v1/hr/payroll/runs/{run_id}", {"DELETE"}),
            ("/api/v1/campuses/{campus_id}", {"PATCH", "DELETE"}),
            ("/api/v1/sis/students/{student_id}", {"PATCH", "DELETE"}),
            ("/api/v1/sis/admissions/{application_id}", {"PATCH", "DELETE"}),
            ("/api/v1/academics/years/{year_id}", {"PATCH", "DELETE"}),
            ("/api/v1/academics/programs/{program_id}", {"PATCH", "DELETE"}),
            ("/api/v1/academics/sections/{section_id}", {"PATCH", "DELETE"}),
            ("/api/v1/academics/subjects/{subject_id}", {"PATCH", "DELETE"}),
            ("/api/v1/academics/exams/{exam_id}", {"PATCH", "DELETE"}),
            ("/api/v1/academics/timetable/slots/{slot_id}", {"PATCH", "DELETE"}),
            ("/api/v1/finance/budgets/{budget_id}", {"PATCH", "DELETE"}),
            ("/api/v1/finance/fee-structures/{fee_id}", {"PATCH", "DELETE"}),
            ("/api/v1/finance/equity/shareholders/{entry_id}", {"PATCH", "DELETE"}),
            ("/api/v1/finance/payment-gateways/{provider}", {"PUT", "DELETE"}),
            ("/api/v1/operations/transport/routes/{route_id}", {"PATCH", "DELETE"}),
            ("/api/v1/operations/inventory/items/{item_id}", {"PATCH", "DELETE"}),
            ("/api/v1/library/collections/{collection_id}", {"PATCH", "DELETE"}),
            ("/api/v1/library/items/{item_id}", {"DELETE"}),
            ("/api/v1/campus-life/qa-packs/{pack_id}", {"PATCH", "DELETE"}),
            ("/api/v1/communications/templates/{template_id}", {"DELETE"}),
        ]
        for path, methods in required_pairs:
            present = route_methods.get(path, set())
            missing = methods - present
            self.assertEqual(missing, set(), f"Missing {missing} on {path} (found {present})")


if __name__ == "__main__":
    unittest.main()
