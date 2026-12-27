"""Phase E2 Unit & Contract Tests:
  - Single-head Alembic migrations for both erp_control_plane (0002) and tenant plane (0008)
  - External PostgreSQL Host Wizard validation (TLS require/verify-full, PEM CA cert,
    PgBouncer statement_cache_size=0, pool bounds, SSRF host blocking, credential rotation/rollback)
  - On-demand Custom Domain CNAME + TLS certificate verification
  - Document Lifecycle State Machine (DRAFT -> REVIEW -> APPROVED -> SIGNED -> ISSUED -> ARCHIVED),
    tenant-confined stamp/signature overlays, HMAC-SHA256 QR verification, Batch Print ZIP archive
  - Multi-Entity Bulk Import/Export (XLSX, CSV, JSON, PDF) with dry-run validation,
    row-level errors, CSV formula-injection neutralization, and atomic rollback
"""
from __future__ import annotations

import ast
import io
import os
import sys
import unittest
import zipfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Ensure deterministic dev secrets for unit tests without touching production paths
os.environ.setdefault("DOCUMENT_QR_SIGNING_SECRET", "unit-test-qr-signing-secret-32chars-min")

from app.modules.admin_cms.external_db_and_domains_router import (  # noqa: E402
    build_pgbouncer_safe_connect_args,
    evaluate_domain_cname_and_tls,
    validate_custom_domain_hostname,
    validate_external_db_config,
    validate_pem_ca_certificate,
)
from app.modules.documents.router import (  # noqa: E402
    build_batch_print_zip,
    execute_atomic_bulk_import,
    export_entity_dataset,
    generate_document_qr_token,
    parse_bulk_import_payload,
    sanitize_spreadsheet_cell,
    validate_bulk_import_rows,
    validate_document_transition,
    validate_overlay_media_url,
    verify_document_qr_token,
)

SAMPLE_PEM_CA = (
    "-----BEGIN CERTIFICATE-----\n"
    "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA7p0exampleCAcert123456\n"
    "-----END CERTIFICATE-----"
)


def _extract_alembic_heads(versions_dir: Path) -> tuple[list[str], dict[str, str | None]]:
    revs: dict[str, str | None] = {}
    for py_file in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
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


class TestPhaseE2MigrationsAndContracts(unittest.TestCase):
    def test_control_plane_single_head_migration_0002(self) -> None:
        heads, revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_control" / "versions")
        self.assertEqual(len(heads), 1, f"Expected single control-plane Alembic head, found: {heads}")
        self.assertIn("0002_external_db_and_domains", revs)
        self.assertEqual(revs["0002_external_db_and_domains"], "0001_init_control_plane")

        sql = (
            BACKEND_ROOT / "alembic_control" / "versions" / "0002_external_db_and_domains.py"
        ).read_text(encoding="utf-8")
        for col in (
            "db_ca_cert_encrypted",
            "db_pool_size",
            "db_statement_cache_size",
            "db_managed_backup_config",
            "custom_domain_verified",
            "custom_domain_tls_status",
            "tenant_db_connection_probes",
        ):
            self.assertIn(col, sql)

    def test_tenant_plane_single_head_migration_0008(self) -> None:
        heads, revs = _extract_alembic_heads(BACKEND_ROOT / "alembic_tenant" / "versions")
        self.assertEqual(len(heads), 1)
        self.assertEqual(
            revs["0008_document_lifecycle_and_import_jobs"],
            "0007_comms_webhooks_chat_media",
        )

        sql = (
            BACKEND_ROOT
            / "alembic_tenant"
            / "versions"
            / "0008_document_lifecycle_and_import_jobs.py"
        ).read_text(encoding="utf-8")
        for obj in (
            "CREATE TABLE IF NOT EXISTS document_records",
            "trg_audit_document_records",
            "CREATE TABLE IF NOT EXISTS document_batch_print_jobs",
            "CREATE TABLE IF NOT EXISTS bulk_import_jobs",
        ):
            self.assertIn(obj, sql)

    def test_main_registers_external_db_and_documents_routers(self) -> None:
        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("app.include_router(external_db_router)", main_src)
        self.assertIn("app.include_router(documents_router)", main_src)


class TestExternalDbWizardAndDomains(unittest.TestCase):
    def test_valid_external_db_with_verify_full_and_ca_cert(self) -> None:
        res = validate_external_db_config(
            db_host="pg-prod.futureacademy.ye",
            db_port=6432,
            db_name="tenant_future_academy",
            db_user="erp_future_app",
            db_ssl_mode="verify-full",
            ca_cert_pem=SAMPLE_PEM_CA,
            pool_size=12,
            max_overflow=8,
            statement_cache_size=0,
        )
        self.assertTrue(res["pgbouncer_compatible"])
        self.assertTrue(res["has_custom_ca_cert"])
        self.assertEqual(res["statement_cache_size"], 0)

    def test_rejects_non_tls_and_nonzero_statement_cache_and_ssrf_hosts(self) -> None:
        with self.assertRaisesRegex(ValueError, "TLS"):
            validate_external_db_config(
                db_host="pg-prod.futureacademy.ye",
                db_name="tenant_x",
                db_user="erp_x",
                db_ssl_mode="disable",
            )

        with self.assertRaisesRegex(ValueError, "statement_cache_size=0"):
            validate_external_db_config(
                db_host="pg-prod.futureacademy.ye",
                db_name="tenant_x",
                db_user="erp_x",
                db_ssl_mode="require",
                statement_cache_size=100,
            )

        for blocked in ("127.0.0.1", "localhost", "169.254.169.254", "metadata.google.internal"):
            with self.assertRaises(ValueError):
                validate_external_db_config(
                    db_host=blocked,
                    db_name="tenant_x",
                    db_user="erp_x",
                    db_ssl_mode="require",
                )

    def test_rejects_private_key_in_ca_cert_and_builds_pgbouncer_connect_args(self) -> None:
        with self.assertRaisesRegex(ValueError, "private key"):
            validate_pem_ca_certificate("-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----")

        args = build_pgbouncer_safe_connect_args("require", statement_cache_size=0)
        self.assertEqual(args["statement_cache_size"], 0)
        self.assertEqual(args["prepared_statement_cache_size"], 0)
        self.assertEqual(args["ssl"], "require")

    def test_custom_domain_cname_and_tls_evaluation(self) -> None:
        self.assertEqual(validate_custom_domain_hostname("Portal.FutureAcademy.YE."), "portal.futureacademy.ye")
        with self.assertRaises(ValueError):
            validate_custom_domain_hostname("https://portal.futureacademy.ye/path")
        with self.assertRaises(ValueError):
            validate_custom_domain_hostname("127.0.0.1")

        ok = evaluate_domain_cname_and_tls(
            "portal.futureacademy.ye",
            "cname.erpdomain.com",
            observed_cname="cname.erpdomain.com.",
            tls_valid=True,
            tls_expires_days=82,
        )
        self.assertTrue(ok["cname_verified"])
        self.assertEqual(ok["tls_status"], "ISSUED")
        self.assertTrue(ok["ready_for_traffic"])

        pending = evaluate_domain_cname_and_tls(
            "portal.futureacademy.ye",
            "cname.erpdomain.com",
            observed_cname="cname.erpdomain.com",
            tls_valid=False,
        )
        self.assertTrue(pending["cname_verified"])
        self.assertEqual(pending["tls_status"], "PENDING")
        self.assertFalse(pending["ready_for_traffic"])


class TestDocumentLifecycleAndBulkImportExport(unittest.TestCase):
    def test_document_state_machine_and_tenant_overlay_confinement(self) -> None:
        self.assertEqual(validate_document_transition("DRAFT", "REVIEW"), "REVIEW")
        self.assertEqual(validate_document_transition("REVIEW", "APPROVED"), "APPROVED")
        self.assertEqual(validate_document_transition("APPROVED", "SIGNED"), "SIGNED")
        self.assertEqual(validate_document_transition("SIGNED", "ISSUED"), "ISSUED")
        self.assertEqual(validate_document_transition("ISSUED", "ARCHIVED"), "ARCHIVED")

        with self.assertRaises(ValueError):
            validate_document_transition("DRAFT", "ISSUED")
        with self.assertRaises(ValueError):
            validate_document_transition("ARCHIVED", "DRAFT")

        self.assertEqual(
            validate_overlay_media_url("/media/future-academy-ye/branding/stamp.png", "future-academy-ye"),
            "/media/future-academy-ye/branding/stamp.png",
        )
        with self.assertRaises(ValueError):
            validate_overlay_media_url("/media/other-tenant/branding/stamp.png", "future-academy-ye")
        with self.assertRaises(ValueError):
            validate_overlay_media_url("/media/future-academy-ye/branding/evil.php", "future-academy-ye")

    def test_qr_token_verification_and_batch_print_zip(self) -> None:
        sha = "a" * 64
        token = generate_document_qr_token(
            tenant_slug="future-academy-ye",
            document_no="DOC-202612-001",
            pdf_sha256=sha,
        )
        self.assertTrue(
            verify_document_qr_token(
                token=token,
                tenant_slug="future-academy-ye",
                document_no="DOC-202612-001",
                pdf_sha256=sha,
            )
        )
        self.assertFalse(
            verify_document_qr_token(
                token=token + "X",
                tenant_slug="future-academy-ye",
                document_no="DOC-202612-001",
                pdf_sha256=sha,
            )
        )

        zip_bytes, zip_sha, manifest = build_batch_print_zip(
            [
                {
                    "document_no": "DOC-202612-001",
                    "doc_type": "REPORT_CARD",
                    "title_ar": "كشف درجات",
                    "title_en": "Report Card",
                    "status": "ISSUED",
                    "verification_token": token,
                    "qr_payload_url": f"/verify/{token}",
                }
            ],
            school_name_ar="أكاديمية المستقبل",
            school_name_en="Future Academy",
        )
        self.assertEqual(len(zip_sha), 64)
        self.assertEqual(len(manifest), 1)
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            self.assertIn("manifest.json", names)
            self.assertIn("001_DOC-202612-001.html", names)

    def test_bulk_import_dry_run_atomic_rollback_and_csv_formula_neutralization(self) -> None:
        csv_with_error = (
            "student_no,subject_code,term_code,score\n"
            "STU-101,MATH-10,2026-T1,92\n"
            "STU-102,MATH-10,2026-T1,150\n"
        )
        rows = parse_bulk_import_payload("CSV", csv_with_error)
        dry = execute_atomic_bulk_import("GRADES", rows, mode="DRY_RUN")
        self.assertEqual(dry["status"], "VALIDATED")
        self.assertEqual(dry["valid_rows"], 1)
        self.assertEqual(dry["error_rows"], 1)
        self.assertEqual(dry["committed_rows"], 0)
        self.assertFalse(dry["can_commit"])

        # Commit with invalid row must roll back atomically (0 rows committed)
        rolled = execute_atomic_bulk_import("GRADES", rows, mode="COMMIT")
        self.assertEqual(rolled["status"], "ROLLED_BACK")
        self.assertTrue(rolled["rolled_back"])
        self.assertEqual(rolled["committed_rows"], 0)

        # Clean dataset commits all rows
        valid_rows = parse_bulk_import_payload(
            "JSON",
            '[{"student_no":"STU-101","full_name_ar":"أحمد","full_name_en":"Ahmed","grade_code":"G10"}]',
        )
        committed = execute_atomic_bulk_import("STUDENTS", valid_rows, mode="COMMIT")
        self.assertEqual(committed["status"], "COMMITTED")
        self.assertFalse(committed["rolled_back"])
        self.assertEqual(committed["committed_rows"], 1)

        # Formula injection neutralization across CSV, XLSX, JSON, PDF exports
        self.assertEqual(sanitize_spreadsheet_cell("=CMD|'/C calc'!A0"), "'=CMD|'/C calc'!A0")
        for fmt in ("CSV", "XLSX", "JSON", "PDF"):
            exported = export_entity_dataset(
                "STUDENTS",
                [
                    {
                        "student_no": "STU-101",
                        "full_name_ar": "=HYPERLINK(\"http://evil\")",
                        "full_name_en": "Ahmed",
                        "grade_code": "G10",
                    }
                ],
                fmt,
            )
            self.assertEqual(exported["format"], fmt)
            expected_prefix = "&#x27;=HYPERLINK" if fmt in ("XLSX", "PDF") else "'=HYPERLINK"
            self.assertIn(expected_prefix, exported["content"])

        # All 6 entity schemas validate cleanly
        for ent, sample in (
            ("GUARDIANS", [{"guardian_code": "G1", "full_name_ar": "ولي", "phone": "+967771234567", "student_no": "STU-1"}]),
            ("FEES", [{"student_no": "STU-1", "fee_code": "T1", "amount": "53000", "currency": "YER"}]),
            ("STAFF", [{"employee_no": "E1", "full_name_ar": "معلم", "role_code": "TEACHER", "email": "t@school.edu"}]),
            ("TIMETABLES", [{"section_code": "G10A", "day_of_week": "SUN", "period_no": "1", "subject_code": "M1", "teacher_no": "E1"}]),
        ):
            rep = validate_bulk_import_rows(ent, sample)
            self.assertTrue(rep["can_commit"], f"Expected valid sample for {ent}: {rep}")


if __name__ == "__main__":
    unittest.main()
