"""Verification suite for the Enterprise Online Learning Suite (Migration 0006, ORM, Domain & Seeds)."""

from __future__ import annotations

import ast
import py_compile
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.modules.lms.domain import (  # noqa: E402
    auto_grade_assessment_attempt,
    compute_late_assignment_score,
    evaluate_course_completion,
    generate_certificate_verification_token,
    validate_assessment_attempt_transition,
    validate_assignment_submission_transition,
    validate_idempotency_key,
    validate_lesson_progress_transition,
    validate_live_meeting_url,
    validate_live_session_transition,
    validate_lms_media_url,
    verify_certificate_token,
)
from app.modules.lms.seed_lms import PILOT_LMS_SEED_CATALOG  # noqa: E402


EXPECTED_14_LMS_TABLES = (
    "lms_courses",
    "lms_modules",
    "lms_lessons",
    "lms_lesson_progress",
    "lms_question_bank",
    "lms_assessments",
    "lms_assessment_attempts",
    "lms_assignments",
    "lms_assignment_submissions",
    "lms_live_sessions",
    "lms_live_attendance",
    "lms_discussions",
    "lms_discussion_replies",
    "lms_certificates",
)

EXPECTED_4_AUDIT_TRIGGERS = (
    "trg_audit_lms_assessments",
    "trg_audit_lms_assessment_attempts",
    "trg_audit_lms_assignment_submissions",
    "trg_audit_lms_certificates",
)


class OnlineLearningMigrationAndModelTests(unittest.TestCase):
    def test_alembic_tenant_single_head_linear_dag_ends_at_0006(self) -> None:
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
        self.assertEqual(revs["0006_online_learning_suite"], "0005_state_machines_and_35_grades")

    def test_migration_0006_contains_all_tables_fks_triggers_and_legacy_extension(self) -> None:
        mig_path = BACKEND_ROOT / "alembic_tenant" / "versions" / "0006_online_learning_suite.py"
        sql_source = mig_path.read_text(encoding="utf-8")

        for table in EXPECTED_14_LMS_TABLES:
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table}", sql_source)
            self.assertIn(f"DROP TABLE IF EXISTS {table};", sql_source)

        for trigger in EXPECTED_4_AUDIT_TRIGGERS:
            self.assertIn(f"CREATE TRIGGER {trigger}", sql_source)
            self.assertIn(f"DROP TRIGGER IF EXISTS {trigger}", sql_source)

        self.assertIn("EXECUTE FUNCTION record_row_audit_event()", sql_source)
        self.assertIn("ALTER TABLE lms_activities", sql_source)
        self.assertIn("ADD COLUMN IF NOT EXISTS course_id UUID REFERENCES lms_courses(id)", sql_source)
        self.assertIn("ADD COLUMN IF NOT EXISTS lesson_id UUID REFERENCES lms_lessons(id)", sql_source)

        # Verify exact parent table FKs from 0001_init_tenant_schema.py
        for parent_ref in (
            "REFERENCES campuses(id)",
            "REFERENCES programs_or_grades(id)",
            "REFERENCES sections(id)",
            "REFERENCES subjects_courses(id)",
            "REFERENCES users(id)",
            "REFERENCES academic_terms(id)",
            "REFERENCES students(id)",
            "REFERENCES exams(id)",
            "REFERENCES student_attendance(id)",
        ):
            self.assertIn(parent_ref, sql_source)

    def test_sqlalchemy_orm_models_match_all_14_tables_plus_legacy(self) -> None:
        models_path = BACKEND_ROOT / "app" / "modules" / "lms" / "models.py"
        py_compile.compile(str(models_path), doraise=True)
        tree = ast.parse(models_path.read_text(encoding="utf-8"))

        tablenames: set[str] = set()
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for stmt in node.body:
                    if isinstance(stmt, ast.Assign):
                        for target in stmt.targets:
                            if isinstance(target, ast.Name) and target.id == "__tablename__":
                                tablenames.add(ast.literal_eval(stmt.value))

        for table in (*EXPECTED_14_LMS_TABLES, "lms_activities", "lms_submissions"):
            self.assertIn(table, tablenames, f"Missing SQLAlchemy model for table {table}")


class OnlineLearningDomainLogicTests(unittest.TestCase):
    def test_state_machines_enforce_valid_and_reject_illegal_transitions(self) -> None:
        self.assertEqual(validate_lesson_progress_transition("NOT_STARTED", "IN_PROGRESS"), "IN_PROGRESS")
        self.assertEqual(validate_lesson_progress_transition("IN_PROGRESS", "COMPLETED"), "COMPLETED")
        with self.assertRaises(ValueError):
            validate_lesson_progress_transition("COMPLETED", "NOT_STARTED")

        self.assertEqual(validate_assessment_attempt_transition("IN_PROGRESS", "SUBMITTED"), "SUBMITTED")
        self.assertEqual(
            validate_assessment_attempt_transition("SUBMITTED", "MANUAL_REVIEW_REQUIRED"),
            "MANUAL_REVIEW_REQUIRED",
        )
        self.assertEqual(validate_assessment_attempt_transition("MANUAL_REVIEW_REQUIRED", "GRADED"), "GRADED")
        with self.assertRaises(ValueError):
            validate_assessment_attempt_transition("GRADED", "IN_PROGRESS")

        self.assertEqual(validate_assignment_submission_transition("DRAFT", "SUBMITTED"), "SUBMITTED")
        self.assertEqual(validate_assignment_submission_transition("GRADED", "RESUBMITTED"), "RESUBMITTED")
        with self.assertRaises(ValueError):
            validate_assignment_submission_transition("SUBMITTED", "DRAFT")

        self.assertEqual(validate_live_session_transition("SCHEDULED", "LIVE"), "LIVE")
        self.assertEqual(validate_live_session_transition("LIVE", "ENDED"), "ENDED")
        with self.assertRaises(ValueError):
            validate_live_session_transition("ENDED", "LIVE")

    def test_auto_grader_objective_and_manual_review_essay_paths(self) -> None:
        objective_questions = [
            {
                "id": "q1",
                "question_type": "MCQ_SINGLE",
                "points": "5.00",
                "correct_answer_json": {"option_id": "A"},
            },
            {
                "id": "q2",
                "question_type": "MCQ_MULTI",
                "points": "10.00",
                "correct_answer_json": {"option_ids": ["A", "B"]},
            },
            {
                "id": "q3",
                "question_type": "TRUE_FALSE",
                "points": "2.00",
                "correct_answer_json": {"value": True},
            },
            {
                "id": "q4",
                "question_type": "SHORT_ANSWER",
                "points": "4.00",
                "correct_answer_json": {"accepted": ["أحمد", "newton"]},
            },
            {
                "id": "q5",
                "question_type": "MATCHING",
                "points": "6.00",
                "correct_answer_json": {"pairs": {"Oxygen": "O", "Sodium": "Na"}},
            },
        ]
        answers = {
            "q1": "A",
            "q2": ["B", "A"],
            "q3": True,
            "q4": "  احمد ",  # Arabic alef normalization check
            "q5": {"Oxygen": "O", "Sodium": "K"},  # 50% matching credit = 3.00
        }
        res = auto_grade_assessment_attempt(objective_questions, answers)
        self.assertEqual(res.status, "AUTO_GRADED")
        self.assertFalse(res.needs_manual_review)
        self.assertEqual(res.raw_score, Decimal("24.00"))
        self.assertEqual(res.max_possible_score, Decimal("27.00"))

        with_essay = [
            *objective_questions,
            {"id": "q6", "question_type": "ESSAY", "points": "15.00", "correct_answer_json": {}},
        ]
        res_essay = auto_grade_assessment_attempt(with_essay, {**answers, "q6": "My analysis..."})
        self.assertEqual(res_essay.status, "MANUAL_REVIEW_REQUIRED")
        self.assertTrue(res_essay.needs_manual_review)
        self.assertEqual(res_essay.raw_score, Decimal("24.00"))
        self.assertEqual(res_essay.max_possible_score, Decimal("42.00"))

    def test_late_assignment_policy_and_course_completion_rules(self) -> None:
        due = datetime(2026, 10, 10, 23, 59, tzinfo=timezone.utc)
        on_time = compute_late_assignment_score(
            raw_score=Decimal("90.00"),
            due_at=due,
            submitted_at=due - timedelta(hours=1),
            late_policy="PENALTY_PER_DAY",
        )
        self.assertFalse(on_time.is_late)
        self.assertEqual(on_time.final_score, Decimal("90.00"))

        two_days_late = compute_late_assignment_score(
            raw_score=Decimal("90.00"),
            due_at=due,
            submitted_at=due + timedelta(hours=26),
            late_policy="PENALTY_PER_DAY",
            late_penalty_pct_per_day=Decimal("10.00"),
            max_late_days=5,
        )
        self.assertTrue(two_days_late.is_late)
        self.assertEqual(two_days_late.late_days, 2)
        self.assertEqual(two_days_late.final_score, Decimal("72.00"))

        with self.assertRaises(ValueError):
            compute_late_assignment_score(
                raw_score=Decimal("90.00"),
                due_at=due,
                submitted_at=due + timedelta(minutes=5),
                late_policy="REJECT_LATE",
            )

        self.assertTrue(
            evaluate_course_completion(
                completion_rule="ALL_LESSONS_AND_ASSESSMENTS",
                mandatory_lessons_total=4,
                mandatory_lessons_completed=4,
                required_assessments_passed=True,
            )
        )
        self.assertFalse(
            evaluate_course_completion(
                completion_rule="MIN_SCORE_THRESHOLD",
                mandatory_lessons_total=4,
                mandatory_lessons_completed=4,
                required_assessments_passed=True,
                aggregate_grade_pct=Decimal("55.00"),
                min_score_threshold_pct=Decimal("60.00"),
            )
        )

    def test_security_validators_media_confinement_live_urls_and_qr_tokens(self) -> None:
        self.assertEqual(
            validate_lms_media_url("/media/future-academy-ye/lms/g4/video.mp4", "future-academy-ye"),
            "/media/future-academy-ye/lms/g4/video.mp4",
        )
        for bad_media in (
            "/media/sanaa-public-01/lms/g4/video.mp4",  # cross-tenant
            "/media/future-academy-ye/../etc/passwd.pdf",  # traversal
            "/media/future-academy-ye/lms/shell.php",  # script execution
            "/media/future-academy-ye/lms/xss.svg",  # unsafe svg
            "https://evil.example/video.mp4",  # external URL
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad_media}"):
                validate_lms_media_url(bad_media, "future-academy-ye")

        self.assertEqual(
            validate_live_meeting_url("https://meet.jit.si/future-academy-ye-room1"),
            "https://meet.jit.si/future-academy-ye-room1",
        )
        for bad_live in (
            "http://meet.jit.si/insecure",
            "https://localhost/room",
            "https://127.0.0.1/room",
            "https://10.0.0.12/room",
            "https://user:pass@zoom.us/j/123",
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad_live}"):
                validate_live_meeting_url(bad_live)

        valid_key = str(uuid4())
        self.assertEqual(str(validate_idempotency_key(valid_key)), valid_key)
        with self.assertRaises(ValueError):
            validate_idempotency_key("00000000-0000-1000-8000-000000000000")

        token = generate_certificate_verification_token(
            tenant_slug="future-academy-ye",
            certificate_no="CERT-2026-0001",
            student_id="stu-1001",
            secret_key="prod-secret-signing-key-2026",
        )
        self.assertTrue(token.startswith("CERT-"))
        self.assertTrue(
            verify_certificate_token(
                token=token,
                tenant_slug="future-academy-ye",
                certificate_no="CERT-2026-0001",
                student_id="stu-1001",
                secret_key="prod-secret-signing-key-2026",
            )
        )
        self.assertFalse(
            verify_certificate_token(
                token=token,
                tenant_slug="sanaa-public-01",
                certificate_no="CERT-2026-0001",
                student_id="stu-1001",
                secret_key="prod-secret-signing-key-2026",
            )
        )


class OnlineLearningSeedFixtureTests(unittest.TestCase):
    def test_pilot_seed_catalogs_cover_pre0_through_post_college_and_hybrid_edge(self) -> None:
        self.assertIn("future-academy-ye", PILOT_LMS_SEED_CATALOG)
        self.assertIn("sanaa-public-01", PILOT_LMS_SEED_CATALOG)

        for slug, courses in PILOT_LMS_SEED_CATALOG.items():
            stages = {c.stage_code for c in courses}
            self.assertEqual(
                stages,
                {"PRE_K", "PRIMARY", "PREP", "SECONDARY", "COLLEGE", "POSTGRAD"},
                f"{slug} must span Pre-0 through Post-College",
            )
            lesson_types = {
                lesson.lesson_type
                for c in courses
                for mod in c.modules
                for lesson in mod.lessons
            }
            self.assertEqual(
                lesson_types,
                {"VIDEO", "DOCUMENT", "SLIDE", "AUDIO", "LINK", "SCORM_H5P", "TEXT_RICH"},
            )
            bloom_levels = {q.bloom_level for c in courses for q in c.questions}
            self.assertEqual(
                bloom_levels,
                {"REMEMBER", "UNDERSTAND", "APPLY", "ANALYZE", "EVALUATE", "CREATE"},
            )
            question_types = {q.question_type for c in courses for q in c.questions}
            self.assertEqual(
                question_types,
                {"MCQ_SINGLE", "MCQ_MULTI", "TRUE_FALSE", "SHORT_ANSWER", "ESSAY", "MATCHING"},
            )
            live_providers = {c.live_provider for c in courses}
            self.assertEqual(
                live_providers,
                {"JITSI", "ZOOM", "BIGBLUEBUTTON", "TEAMS", "CUSTOM_WEBRTC"},
            )
            for c in courses:
                self.assertTrue(c.title_ar and c.title_en)
                self.assertTrue(c.certificate_title_ar and c.certificate_title_en)

        # Hybrid Edge school must have offline bundles enabled across all courses
        self.assertTrue(all(c.offline_bundle_enabled for c in PILOT_LMS_SEED_CATALOG["sanaa-public-01"]))


class OnlineLearningBackendServicesAndAdapterTests(unittest.TestCase):
    def test_attempt_isolation_timers_max_attempts_and_randomization(self) -> None:
        from app.modules.lms.service import (
            assert_attempt_owner,
            compute_course_progress_percentage,
            select_randomized_questions,
            validate_attempt_start,
            validate_attempt_timer,
        )

        # Student attempt isolation
        assert_attempt_owner(
            attempt_student_id="stu-1",
            caller_student_id="stu-1",
            caller_permissions={"lms.quizzes.attempt"},
        )
        with self.assertRaises(PermissionError):
            assert_attempt_owner(
                attempt_student_id="stu-1",
                caller_student_id="stu-2",
                caller_permissions={"lms.quizzes.attempt"},
            )
        assert_attempt_owner(
            attempt_student_id="stu-1",
            caller_student_id=None,
            caller_permissions={"lms.submissions.grade"},
            allow_grader_read=True,
        )

        # Max attempts & availability window
        now = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(
            validate_attempt_start(
                existing_attempts_count=1,
                max_attempts=2,
                available_from=now - timedelta(hours=1),
                available_until=now + timedelta(hours=1),
                now_utc=now,
            ),
            2,
        )
        with self.assertRaises(ValueError):
            validate_attempt_start(
                existing_attempts_count=2,
                max_attempts=2,
                available_from=None,
                available_until=None,
                now_utc=now,
            )
        with self.assertRaises(ValueError):
            validate_attempt_start(
                existing_attempts_count=0,
                max_attempts=3,
                available_from=now + timedelta(minutes=10),
                available_until=None,
                now_utc=now,
            )

        # Server-authoritative timer
        rem = validate_attempt_timer(
            started_at=now - timedelta(minutes=20),
            time_limit_minutes=30,
            now_utc=now,
        )
        self.assertEqual(rem, 600)
        with self.assertRaises(ValueError):
            validate_attempt_timer(
                started_at=now - timedelta(minutes=31),
                time_limit_minutes=30,
                now_utc=now,
                grace_seconds=30,
            )

        # Deterministic per-attempt randomization without mutating input
        qs = [
            {"id": f"q{i}", "options_json": [{"id": "A"}, {"id": "B"}, {"id": "C"}]}
            for i in range(6)
        ]
        shuffled_1 = select_randomized_questions(
            qs, shuffle_questions=True, shuffle_options=True, seed_key="attempt-1:stu-1"
        )
        shuffled_2 = select_randomized_questions(
            qs, shuffle_questions=True, shuffle_options=True, seed_key="attempt-1:stu-1"
        )
        self.assertEqual([q["id"] for q in shuffled_1], [q["id"] for q in shuffled_2])
        self.assertEqual([q["id"] for q in qs], [f"q{i}" for i in range(6)])

        # Course progress %
        self.assertEqual(
            compute_course_progress_percentage(total_mandatory_lessons=3, completed_mandatory_lessons=2),
            Decimal("66.67"),
        )
        self.assertEqual(
            compute_course_progress_percentage(total_mandatory_lessons=0, completed_mandatory_lessons=0),
            Decimal("0.00"),
        )

    def test_manual_grading_queue_for_short_answer_and_essay(self) -> None:
        from app.modules.lms.service import grade_attempt_with_manual_queue

        questions = [
            {
                "id": "q-mcq",
                "question_type": "MCQ_SINGLE",
                "points": "10.00",
                "correct_answer_json": {"option_id": "B"},
            },
            {
                "id": "q-short",
                "question_type": "SHORT_ANSWER",
                "points": "5.00",
                "correct_answer_json": {"accepted": ["osmosis"]},
            },
            {
                "id": "q-essay",
                "question_type": "ESSAY",
                "points": "15.00",
                "correct_answer_json": {},
            },
        ]
        res = grade_attempt_with_manual_queue(
            questions,
            {"q-mcq": "B", "q-short": "osmosis", "q-essay": "Detailed response"},
            manual_queue_short_answer=True,
        )
        self.assertEqual(res["status"], "MANUAL_REVIEW_REQUIRED")
        self.assertTrue(res["needs_manual_review"])
        self.assertEqual(res["raw_score"], Decimal("10.00"))
        self.assertEqual(res["max_possible_score"], Decimal("30.00"))
        self.assertEqual(res["manual_review_question_ids"], ["q-short", "q-essay"])

        # Objective-only assessment auto-grades immediately
        obj_res = grade_attempt_with_manual_queue(
            [questions[0]],
            {"q-mcq": "B"},
            manual_queue_short_answer=True,
        )
        self.assertEqual(obj_res["status"], "AUTO_GRADED")
        self.assertFalse(obj_res["needs_manual_review"])
        self.assertEqual(obj_res["raw_score"], Decimal("10.00"))

    def test_dual_mode_video_provider_adapter_jitsi_and_external_allowlists(self) -> None:
        from app.modules.lms.video_provider import VideoProviderAdapter

        # Mode 1: Self-hosted Jitsi using BASE_DOMAIN from env (never hardcoded)
        url = VideoProviderAdapter.prepare_session_url(
            provider="JITSI_SELF_HOSTED",
            meeting_url=None,
            tenant_slug="future-academy-ye",
            room_key="g12-physics-01",
            base_domain="erp-campus.example.edu",
        )
        self.assertEqual(url, "https://meet.erp-campus.example.edu/future-academy-ye-g12-physics-01")

        join_embed = VideoProviderAdapter.build_join_payload(
            provider="JITSI_SELF_HOSTED",
            meeting_url=url,
            tenant_slug="future-academy-ye",
            session_id="sess-1234",
            title_en="Physics Live",
            title_ar="فيزياء مباشر",
            user_display_name="Dr. Tariq",
            is_moderator=True,
            base_domain="erp-campus.example.edu",
        )
        self.assertEqual(join_embed.mode, "EMBED")
        self.assertEqual(join_embed.provider, "JITSI_SELF_HOSTED")
        self.assertIsNotNone(join_embed.embed_config)
        self.assertEqual(join_embed.embed_config["domain"], "meet.erp-campus.example.edu")
        self.assertTrue(join_embed.embed_config["is_moderator"])

        with self.assertRaises(ValueError):
            VideoProviderAdapter.resolve_jitsi_domain("")
        with self.assertRaises(ValueError):
            VideoProviderAdapter.resolve_jitsi_domain("localhost")

        # Mode 2: External allowlisted providers
        for prov, good_url in (
            ("ZOOM", "https://us05web.zoom.us/j/89234123456"),
            ("GOOGLE_MEET", "https://meet.google.com/abc-defg-hij"),
            ("MS_TEAMS", "https://teams.microsoft.com/l/meetup-join/19%3ameeting"),
            ("CUSTOM_URL", "https://class.academy.edu/room/42"),
        ):
            join_ext = VideoProviderAdapter.build_join_payload(
                provider=prov,
                meeting_url=good_url,
                tenant_slug="future-academy-ye",
                session_id="sess-ext",
                title_en="Live",
                title_ar="مباشر",
                user_display_name="Student",
                is_moderator=False,
            )
            self.assertEqual(join_ext.mode, "EXTERNAL_LINK")
            self.assertEqual(join_ext.launch_url, good_url)
            self.assertIsNone(join_ext.embed_config)

        # Reject dangerous schemes, host spoofing & SSRF targets
        for prov, bad_url in (
            ("ZOOM", "javascript:alert(1)"),
            ("GOOGLE_MEET", "data:text/html,<script>alert(1)</script>"),
            ("MS_TEAMS", "http://teams.microsoft.com/insecure"),
            ("ZOOM", "https://zoom.us.evil.example/j/12345"),
            ("GOOGLE_MEET", "https://evil.example/meet.google.com"),
            ("MS_TEAMS", "https://evil.example/teams"),
            ("CUSTOM_URL", "https://127.0.0.1/admin"),
            ("CUSTOM_URL", "https://169.254.169.254/latest/meta-data"),
            ("CUSTOM_URL", "https://10.0.0.5/internal"),
            ("CUSTOM_URL", "https://user:pass@class.academy.edu/room"),
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {prov}: {bad_url}"):
                VideoProviderAdapter.validate_external_url(prov, bad_url)

    def test_gradebook_sync_maker_checker_attendance_and_discussion_moderation(self) -> None:
        from app.modules.lms.service import (
            build_gradebook_sync_entry,
            can_moderate_discussion,
            compute_live_attendance_metrics,
            validate_discussion_content,
            validate_gradebook_publish_approval,
        )

        # Gradebook sync scaling + Maker-Checker pending gate
        entry = build_gradebook_sync_entry(
            score=Decimal("45.00"),
            max_score=Decimal("50.00"),
            exam_max_marks=Decimal("100.00"),
            require_maker_checker=True,
        )
        self.assertEqual(entry.marks_obtained, Decimal("90.00"))
        self.assertEqual(entry.grade_letter, "A")
        self.assertEqual(entry.gpa_points, Decimal("3.75"))
        self.assertFalse(entry.is_approved)

        # Self-approval blocked; distinct reviewer allowed
        with self.assertRaises(PermissionError):
            validate_gradebook_publish_approval(requested_by="usr-1", reviewer_id="usr-1")
        validate_gradebook_publish_approval(requested_by="usr-1", reviewer_id="usr-2")

        # Live attendance duration & PRESENT vs LATE derivation
        start = datetime(2026, 11, 2, 8, 0, tzinfo=timezone.utc)
        dur_ok, st_ok = compute_live_attendance_metrics(
            joined_at=start + timedelta(minutes=3),
            left_at=start + timedelta(minutes=48),
            scheduled_start=start,
        )
        self.assertEqual(dur_ok, 2700)
        self.assertEqual(st_ok, "PRESENT")

        dur_late, st_late = compute_live_attendance_metrics(
            joined_at=start + timedelta(minutes=15),
            left_at=start + timedelta(minutes=45),
            scheduled_start=start,
        )
        self.assertEqual(dur_late, 1800)
        self.assertEqual(st_late, "LATE")

        # Discussion moderation & XSS/lock protection
        self.assertTrue(can_moderate_discussion({"lms.*"}))
        self.assertTrue(can_moderate_discussion({"lms.discussions.moderate"}))
        self.assertFalse(can_moderate_discussion({"lms.courses.read"}))
        self.assertEqual(validate_discussion_content("  Great question!  ", is_locked=False), "Great question!")
        with self.assertRaises(ValueError):
            validate_discussion_content("Reply on locked thread", is_locked=True)
        with self.assertRaises(ValueError):
            validate_discussion_content("<script>alert(1)</script>", is_locked=False)

    def test_router_communications_and_celery_worker_contracts(self) -> None:
        router_src = (BACKEND_ROOT / "app" / "modules" / "lms" / "router.py").read_text(encoding="utf-8")
        comms_src = (
            BACKEND_ROOT / "app" / "modules" / "communications" / "communications_service.py"
        ).read_text(encoding="utf-8")
        worker_src = (BACKEND_ROOT / "app" / "worker.py").read_text(encoding="utf-8")

        for route in (
            '@lms_router.post("/courses"',
            '@lms_router.get("/courses")',
            '@lms_router.post("/courses/{course_id}/modules"',
            '@lms_router.post("/modules/{module_id}/lessons"',
            '@lms_router.post("/lessons/{lesson_id}/media"',
            '@lms_router.post("/lessons/{lesson_id}/progress")',
            '@lms_router.post("/question-bank"',
            '@lms_router.post("/assessments"',
            '@lms_router.post("/assessments/{assessment_id}/attempts/start"',
            '@lms_router.post("/attempts/{attempt_id}/save-answer")',
            '@lms_router.post("/attempts/{attempt_id}/submit")',
            '@lms_router.get("/assessments/{assessment_id}/manual-grading-queue")',
            '@lms_router.patch("/attempts/{attempt_id}/grade")',
            '@lms_router.post("/gradebook-sync")',
            '@lms_router.post("/gradebook-sync/{approval_request_id}/approve")',
            '@lms_router.post("/live-sessions"',
            '@lms_router.get("/live-sessions/{session_id}/join")',
            '@lms_router.post("/live-sessions/{session_id}/attendance")',
            '@lms_router.post("/courses/{course_id}/discussions"',
            '@lms_router.post("/discussions/{discussion_id}/replies"',
            '@lms_router.patch("/discussions/{discussion_id}/moderate")',
            '@lms_router.post("/courses/{course_id}/certificates/issue"',
        ):
            self.assertIn(route, router_src, f"Missing LMS endpoint: {route}")

        # Verify Campus-Edge safe GREATEST() timestamp guard on student_attendance sync
        self.assertIn("GREATEST(student_attendance.updated_at, EXCLUDED.updated_at)", router_src)
        self.assertIn("WHERE EXCLUDED.updated_at >= student_attendance.updated_at", router_src)

        # Verify all 4 LMS notification event codes & Celery worker tasks
        for event_code in (
            "LIVE_CLASS_REMINDER",
            "ASSIGNMENT_DUE",
            "ASSESSMENT_GRADED",
            "CERTIFICATE_ISSUED",
        ):
            self.assertIn(event_code, comms_src)
        self.assertIn("enqueue_lms_notification_event", worker_src)
        self.assertIn("scan_and_enqueue_lms_reminders", worker_src)
        self.assertIn("scan-lms-reminders-every-15m", worker_src)


if __name__ == "__main__":
    unittest.main()

