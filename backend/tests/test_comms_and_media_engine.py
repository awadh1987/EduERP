"""
Automated Unit & Security Contract Tests for Omnichannel Communications & Multi-Type Media Engine.
Covers:
1. Tenant Alembic migration 0007_comms_webhooks_chat_media single-head integrity & schema DDL.
2. Signed Outbound Webhooks (HMAC-SHA256 signing/verification, replay window, SSRF blocking, backoff & DLQ).
3. Campus- & Role-Scoped In-App Messaging (RBAC/campus isolation, teacher office-hour quiet rules, multi-attachments).
4. Extended External Sharing Adapters (WhatsApp, Telegram, Email threads, SMS, FCM Push).
5. Multi-Type Chunked Upload, SHA-256 Deduplication, Tenant /media/ Confinement, Script Blocking & Signed Downloads.
"""

from __future__ import annotations

import ast
import hashlib
import os
import struct
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.security import AuthenticatedUser
from app.modules.communications.webhooks_and_chat_service import (
    assert_chat_participant_access,
    build_external_share_payload,
    canonical_webhook_body,
    classify_webhook_delivery_failure,
    compute_webhook_backoff_seconds,
    evaluate_office_hours_policy,
    sign_webhook_payload,
    validate_message_attachments,
    validate_webhook_target_url,
    verify_webhook_signature,
)
from app.modules.media.media_pipeline_router import (
    assemble_chunks_and_hash,
    extract_preview_metadata,
    generate_signed_download_token,
    public_url_to_tenant_subpath,
    resolve_confined_media_path,
    validate_chunked_upload_init,
    validate_safe_media_filename,
    verify_signed_download_token,
)


class TestMigration0007CommsAndMedia(unittest.TestCase):
    def test_single_head_revision_chain_reaches_0007(self) -> None:
        versions_dir = BACKEND_ROOT / "alembic_tenant" / "versions"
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
        self.assertEqual(len(heads), 1)
        self.assertEqual(revs["0007_comms_webhooks_chat_media"], "0006_online_learning_suite")

    def test_migration_0007_contains_all_required_tables_and_extensions(self) -> None:
        sql = (
            BACKEND_ROOT / "alembic_tenant" / "versions" / "0007_comms_webhooks_chat_media.py"
        ).read_text(encoding="utf-8")
        for table in (
            "webhook_subscriptions",
            "webhook_deliveries",
            "chat_threads",
            "chat_participants",
            "chat_messages",
            "media_upload_sessions",
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table}", sql)
            self.assertIn(f"DROP TABLE IF EXISTS {table};", sql)
        self.assertIn("ALTER TABLE media_assets", sql)
        self.assertIn("dedup_hit_count", sql)
        self.assertIn("ALTER TABLE notification_outbox", sql)
        self.assertIn("attachments_json", sql)


class TestSignedWebhooksAndSSRF(unittest.TestCase):
    def test_hmac_sha256_signing_verification_and_replay_window(self) -> None:
        secret = "whsec_enterprise_school_erp_secret_2026"
        ts = 1757241000
        raw_body = canonical_webhook_body({"event_type": "invoice.paid", "amount": 145000})
        sig = sign_webhook_payload(secret, ts, raw_body)

        self.assertTrue(sig.startswith("sha256="))
        self.assertEqual(len(sig), 7 + 64)
        self.assertTrue(verify_webhook_signature(secret, ts, raw_body, sig, now_ts=ts + 120))
        # Tampered body fails
        self.assertFalse(verify_webhook_signature(secret, ts, raw_body + "x", sig, now_ts=ts + 10))
        # Wrong secret fails
        self.assertFalse(verify_webhook_signature("whsec_wrong_secret_value_1234", ts, raw_body, sig, now_ts=ts + 10))
        # Outside 300s replay window fails
        self.assertFalse(verify_webhook_signature(secret, ts, raw_body, sig, now_ts=ts + 500))

    def test_ssrf_target_url_validation(self) -> None:
        self.assertEqual(
            validate_webhook_target_url("https://hooks.partner-erp.org/v1/school"),
            "https://hooks.partner-erp.org/v1/school",
        )
        for bad_url in (
            "http://hooks.partner-erp.org/v1/school",
            "https://localhost/webhook",
            "https://127.0.0.1:8443/hook",
            "https://169.254.169.254/latest/meta-data",
            "https://10.0.0.12/internal",
            "https://192.168.1.50/hook",
            "https://db.internal/hook",
            "https://user:pass@hooks.partner-erp.org/v1/school",
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad_url}"):
                validate_webhook_target_url(bad_url)

    def test_exponential_backoff_and_dead_letter_classification(self) -> None:
        self.assertEqual(compute_webhook_backoff_seconds(1), 30)
        self.assertEqual(compute_webhook_backoff_seconds(2), 120)
        self.assertEqual(compute_webhook_backoff_seconds(5), 3600)

        retry_res = classify_webhook_delivery_failure(1, 5, "HTTP 503", http_status=503)
        self.assertEqual(retry_res["next_status"], "RETRYING")
        self.assertFalse(retry_res["dead_lettered"])
        self.assertEqual(retry_res["retry_delay_seconds"], 120)

        dlq_max = classify_webhook_delivery_failure(4, 5, "HTTP 503", http_status=503)
        self.assertEqual(dlq_max["next_status"], "DEAD_LETTER")
        self.assertTrue(dlq_max["dead_lettered"])

        dlq_400 = classify_webhook_delivery_failure(0, 5, "HTTP 400 Bad Request", http_status=400)
        self.assertEqual(dlq_400["next_status"], "DEAD_LETTER")
        self.assertTrue(dlq_400["dead_lettered"])


class TestChatRbacOfficeHoursAndAttachments(unittest.TestCase):
    def _make_user(self, user_id: str, roles: list[str], campus_ids: list[str]) -> AuthenticatedUser:
        return AuthenticatedUser(
            user_id=user_id,
            tenant_id="tenant-future-academy-ye",
            username=user_id,
            email=f"{user_id}@future-academy.ye",
            phone=None,
            full_name_en="Test User",
            full_name_ar="مستخدم اختبار",
            preferred_locale="ar",
            roles=roles,
            campus_ids=campus_ids,
            has_all_campus_access=False,
            permissions=["comms.view", "comms.send"],
            token_jti="jti-test-001",
        )

    def test_chat_rbac_and_campus_isolation(self) -> None:
        parent_ok = self._make_user("u-parent-1", ["PARENT"], ["campus-a"])
        parent_outsider = self._make_user("u-parent-2", ["PARENT"], ["campus-a"])
        parent_other_campus = self._make_user("u-parent-1", ["PARENT"], ["campus-b"])
        admin_same_campus = self._make_user("u-admin-1", ["SCHOOL_ADMIN"], ["campus-a"])

        assert_chat_participant_access(parent_ok, "campus-a", ["u-teacher-1", "u-parent-1"])
        assert_chat_participant_access(admin_same_campus, "campus-a", ["u-teacher-1", "u-parent-1"])

        with self.assertRaises(HTTPException) as ctx1:
            assert_chat_participant_access(parent_outsider, "campus-a", ["u-teacher-1", "u-parent-1"])
        self.assertEqual(ctx1.exception.status_code, 403)

        with self.assertRaises(HTTPException) as ctx2:
            assert_chat_participant_access(parent_other_campus, "campus-a", ["u-teacher-1", "u-parent-1"])
        self.assertEqual(ctx2.exception.status_code, 403)

    def test_teacher_office_hours_quiet_rules(self) -> None:
        cfg = {
            "enabled": True,
            "start_hour": 7,
            "end_hour": 16,
            "days": [6, 0, 1, 2, 3],  # Sun-Thu in Python weekday
            "timezone": "Asia/Aden",
            "allow_urgent_override": True,
        }
        # Monday 10:00 Asia/Aden (07:00 UTC) -> inside office hours
        in_hours = evaluate_office_hours_policy(
            cfg, datetime(2026, 9, 7, 7, 0, tzinfo=timezone.utc), ["PARENT"], is_urgent=False
        )
        self.assertTrue(in_hours["allowed_now"])
        self.assertFalse(in_hours["queued_for_office_hours"])

        # Monday 20:00 Asia/Aden (17:00 UTC) -> outside office hours
        after_hours = evaluate_office_hours_policy(
            cfg, datetime(2026, 9, 7, 17, 0, tzinfo=timezone.utc), ["PARENT"], is_urgent=False
        )
        self.assertFalse(after_hours["allowed_now"])
        self.assertTrue(after_hours["queued_for_office_hours"])
        self.assertIsNotNone(after_hours["release_at"])
        self.assertIn("07:00", after_hours["notice_en"])

        # Urgent override delivers immediately
        urgent = evaluate_office_hours_policy(
            cfg, datetime(2026, 9, 7, 17, 0, tzinfo=timezone.utc), ["PARENT"], is_urgent=True
        )
        self.assertTrue(urgent["allowed_now"])
        self.assertFalse(urgent["queued_for_office_hours"])

        # Teacher always bypasses quiet rule
        teacher = evaluate_office_hours_policy(
            cfg, datetime(2026, 9, 7, 17, 0, tzinfo=timezone.utc), ["TEACHER"], is_urgent=False
        )
        self.assertTrue(teacher["allowed_now"])

    def test_multi_attachment_validation_and_external_share_adapters(self) -> None:
        attachments = [
            {
                "filename": "schedule.pdf",
                "url": "/media/future-academy-ye/reports/schedule.pdf",
                "mime_type": "application/pdf",
                "size_bytes": 512_000,
            },
            {
                "filename": "lesson-pack.zip",
                "url": "/media/future-academy-ye/packets/lesson-pack.zip",
                "mime_type": "application/zip",
                "size_bytes": 2_000_000,
            },
        ]
        safe = validate_message_attachments(attachments, "future-academy-ye")
        self.assertEqual(len(safe), 2)
        self.assertEqual(safe[0]["category"], "PDF")
        self.assertEqual(safe[1]["category"], "ARCHIVE")

        # Reject >5 chat attachments
        with self.assertRaises(ValueError):
            validate_message_attachments(attachments * 3, "future-academy-ye", max_count=5)

        # Reject cross-tenant URL & script extension
        with self.assertRaises(ValueError):
            validate_message_attachments(
                [{"filename": "a.pdf", "url": "/media/other-school/a.pdf", "size_bytes": 100}],
                "future-academy-ye",
            )
        with self.assertRaises(ValueError):
            validate_message_attachments(
                [{"filename": "shell.php", "url": "/media/future-academy-ye/uploads/shell.php", "size_bytes": 100}],
                "future-academy-ye",
            )

        # External sharing adapters
        wa = build_external_share_payload(
            channel="WHATSAPP",
            recipient="+967771234567",
            body="Exam materials",
            attachments=attachments,
            tenant_slug="future-academy-ye",
            locale="en",
            public_base_url="https://future.school.ye",
        )
        self.assertEqual(len(wa["api_messages"]), 2)
        self.assertIn("https://wa.me/967771234567", wa["click_to_share_url"])

        tg = build_external_share_payload(
            channel="TELEGRAM",
            recipient="99887766",
            body="Exam materials",
            attachments=attachments,
            tenant_slug="future-academy-ye",
        )
        self.assertEqual(tg["method"], "sendMediaGroup")
        self.assertEqual(len(tg["media_group"]), 2)

        em = build_external_share_payload(
            channel="EMAIL",
            recipient="parent@example.com",
            body="Attached files",
            attachments=attachments,
            tenant_slug="future-academy-ye",
            thread_ref="<thread-42@future.school.ye>",
        )
        self.assertEqual(em["headers"]["In-Reply-To"], "<thread-42@future.school.ye>")


class TestChunkedMediaPipelineAndSignedDownloads(unittest.TestCase):
    def test_safe_filename_script_blocking_and_chunk_plan(self) -> None:
        base, ext, cat = validate_safe_media_filename("lecture-01.mp4")
        self.assertEqual((base, ext, cat), ("lecture-01.mp4", ".mp4", "VIDEO"))

        for blocked in ("evil.php", "xss.html", "script.js", "icon.svg", "run.sh", "trick.php.txt"):
            with self.assertRaises(ValueError, msg=f"Should block {blocked}"):
                validate_safe_media_filename(blocked)

        plan = validate_chunked_upload_init(
            filename="archive.zip",
            total_size_bytes=20 * 1024 * 1024,
            chunk_size_bytes=5 * 1024 * 1024,
            folder="packets",
        )
        self.assertEqual(plan["category"], "ARCHIVE")
        self.assertEqual(plan["total_chunks"], 4)

    def test_tenant_media_path_confinement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok = resolve_confined_media_path(root, "future-academy-ye", "lms/video.mp4")
            self.assertTrue(ok.is_relative_to((root / "future-academy-ye").resolve()))

            with self.assertRaises(ValueError):
                resolve_confined_media_path(root, "future-academy-ye", "../other-school/secret.pdf")
            with self.assertRaises(ValueError):
                public_url_to_tenant_subpath("future-academy-ye", "/media/other-school/lms/video.mp4")

    def test_chunk_assembly_sha256_and_png_preview_metadata(self) -> None:
        # Minimal valid 24-byte PNG header (width=320, height=180)
        png_header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 320, 180)
        chunk0 = png_header + b"A" * 100
        chunk1 = b"B" * 150
        expected_sha = hashlib.sha256(chunk0 + chunk1).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            chunks_dir = Path(tmp) / "chunks"
            chunks_dir.mkdir()
            (chunks_dir / "0.part").write_bytes(chunk0)
            (chunks_dir / "1.part").write_bytes(chunk1)
            dest = Path(tmp) / "assembled.png"

            size, digest, head = assemble_chunks_and_hash(chunks_dir, 2, dest)
            self.assertEqual(size, len(chunk0) + len(chunk1))
            self.assertEqual(digest, expected_sha)

            meta = extract_preview_metadata(
                filename="diagram.png",
                mime_type="image/png",
                size_bytes=size,
                category="IMAGE",
                header_bytes=head,
            )
            self.assertEqual(meta["width"], 320)
            self.assertEqual(meta["height"], 180)
            self.assertTrue(meta["download_attachment_enforced"])

    def test_signed_download_token_expiry_and_tenant_binding(self) -> None:
        secret = "server_side_media_signing_secret_key"
        token = generate_signed_download_token(
            tenant_slug="future-academy-ye",
            asset_id="asset-101",
            public_url="/media/future-academy-ye/lms/video.mp4",
            expires_in_seconds=300,
            secret=secret,
            now_ts=1757241000,
        )
        self.assertTrue(
            verify_signed_download_token(
                tenant_slug="future-academy-ye",
                asset_id="asset-101",
                public_url="/media/future-academy-ye/lms/video.mp4",
                expires=token["expires"],
                signature=token["sig"],
                secret=secret,
                now_ts=1757241200,
            )
        )
        # Expired link rejected
        self.assertFalse(
            verify_signed_download_token(
                tenant_slug="future-academy-ye",
                asset_id="asset-101",
                public_url="/media/future-academy-ye/lms/video.mp4",
                expires=token["expires"],
                signature=token["sig"],
                secret=secret,
                now_ts=1757241400,
            )
        )
        # Cross-tenant replay rejected
        self.assertFalse(
            verify_signed_download_token(
                tenant_slug="other-school",
                asset_id="asset-101",
                public_url="/media/future-academy-ye/lms/video.mp4",
                expires=token["expires"],
                signature=token["sig"],
                secret=secret,
                now_ts=1757241200,
            )
        )

    def test_routes_and_celery_schedule_registered(self) -> None:
        webhooks_src = (
            BACKEND_ROOT / "app" / "modules" / "communications" / "webhooks_and_chat_service.py"
        ).read_text(encoding="utf-8")
        comms_src = (
            BACKEND_ROOT / "app" / "modules" / "communications" / "communications_service.py"
        ).read_text(encoding="utf-8")
        media_src = (
            BACKEND_ROOT / "app" / "modules" / "media" / "media_pipeline_router.py"
        ).read_text(encoding="utf-8")
        main_src = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        worker_src = (BACKEND_ROOT / "app" / "worker.py").read_text(encoding="utf-8")

        for route in (
            '"/webhooks"',
            '"/webhooks/deliveries/{delivery_id}/replay"',
            '"/chat/threads"',
            '"/chat/threads/{thread_id}/messages"',
            '"/chat/threads/{thread_id}/read"',
            '"/share"',
        ):
            self.assertIn(route, webhooks_src)

        self.assertIn("comms_router.include_router(webhooks_chat_router)", comms_src)

        for route in (
            '"/uploads/init"',
            '"/uploads/{session_id}/chunks/{chunk_index}"',
            '"/uploads/{session_id}/complete"',
            '"/{asset_id}/signed-url"',
            '"/download/{asset_id}"',
        ):
            self.assertIn(route, media_src)

        self.assertIn("app.include_router(media_pipeline_router)", main_src)
        self.assertIn("dispatch-signed-webhooks-every-30s", worker_src)
        self.assertIn("def _send_telegram(", worker_src)
        self.assertIn("def dispatch_all_tenants_webhook_deliveries(", worker_src)


if __name__ == "__main__":
    unittest.main()
