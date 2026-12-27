"""Phase U1-U4: Yemeni University Admissions/Portal + Self-Paced Audio Chapters, Stackable Credentials, CEFR & Team Seats

Revision ID: 0029_higher_ed_portal_and_stackable_credentials
Revises: 0028_phase_s2_nursery_care_and_group_ops
Create Date: 2026-12-27
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0029_higher_ed_portal_and_stackable_credentials"
down_revision = "0028_phase_s2_nursery_care_and_group_ops"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Higher-Ed Faculties & Specializations Catalog (MOHE Eligibility Rules)
    op.create_table(
        "university_faculties",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("campus_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name_ar", sa.String(200), nullable=False),
        sa.Column("name_en", sa.String(200), nullable=False),
        sa.Column("dean_name_ar", sa.String(160), nullable=True),
        sa.Column("dean_name_en", sa.String(160), nullable=True),
        sa.Column("description_ar", sa.Text(), nullable=True),
        sa.Column("description_en", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )

    op.create_table(
        "university_specializations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("faculty_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("university_faculties.id", ondelete="CASCADE"), nullable=False),
        sa.Column("program_grade_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name_ar", sa.String(200), nullable=False),
        sa.Column("name_en", sa.String(200), nullable=False),
        sa.Column("degree_level", sa.String(40), nullable=False, server_default="BACHELOR"),  # DIPLOMA | BACHELOR | MASTER | PHD | PROFESSIONAL_CERT
        sa.Column("allowed_high_school_streams", postgresql.JSONB(), nullable=False, server_default=sa.text("'["SCIENTIFIC", "LITERARY", "TECHNICAL"]'::jsonb")),
        sa.Column("min_high_school_gpa", sa.Numeric(5, 2), nullable=False, server_default="60.00"),
        sa.Column("total_credit_hours", sa.Integer(), nullable=False, server_default="132"),
        sa.Column("credit_hour_fee", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("annual_tuition_fee", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("seat_capacity", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("is_published_online", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )

    # 2. Yemeni Electronic Admission Applications (رقم الجلوس + معدل الثانوية + التنسيق)
    op.create_table(
        "university_admission_applications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("application_no", sa.String(40), nullable=False, unique=True),
        sa.Column("academic_year_label", sa.String(32), nullable=False, server_default="2026-2027"),
        sa.Column("first_name_ar", sa.String(120), nullable=False),
        sa.Column("last_name_ar", sa.String(120), nullable=False),
        sa.Column("full_name_en", sa.String(220), nullable=True),
        sa.Column("phone_whatsapp", sa.String(40), nullable=False),
        sa.Column("email", sa.String(180), nullable=True),
        sa.Column("national_id_no", sa.String(60), nullable=True),
        sa.Column("high_school_seat_no", sa.String(60), nullable=True),
        sa.Column("high_school_grad_year", sa.Integer(), nullable=True),
        sa.Column("high_school_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("high_school_stream", sa.String(32), nullable=False, server_default="SCIENTIFIC"),
        sa.Column("high_school_name", sa.String(220), nullable=True),
        sa.Column("primary_specialization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("university_specializations.id"), nullable=False),
        sa.Column("secondary_specialization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("university_specializations.id"), nullable=True),
        sa.Column("eligibility_passed", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("documents_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(32), nullable=False, server_default="SUBMITTED"),  # SUBMITTED | UNDER_REVIEW | ACCEPTED | PROVISIONED_STUDENT | REJECTED
        sa.Column("issued_academic_no", sa.String(48), nullable=True, unique=True),
        sa.Column("provisioned_student_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewer_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )

    # 3. Digital Student Affairs Requests (نماذج شؤون الطلاب + إخلاء الطرف)
    op.create_table(
        "university_student_service_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("student_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_type", sa.String(48), nullable=False),  # ENROLLMENT_PROOF | FREEZE_SEMESTER | MAJOR_TRANSFER | GRADE_APPEAL | EXAM_ENTRY_CARD | CLEARANCE
        sa.Column("semester_label", sa.String(64), nullable=True),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("financial_clearance_ok", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
        sa.Column("decision_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )

    # 4. Self-Paced Chapter + Topic + Audio Micro-Learning Engine
    op.create_table(
        "self_paced_chapters",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lms_course_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chapter_order", sa.Integer(), nullable=False),
        sa.Column("title_ar", sa.String(240), nullable=False),
        sa.Column("title_en", sa.String(240), nullable=False),
        sa.Column("estimated_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("summary_ar", sa.Text(), nullable=True),
        sa.Column("summary_en", sa.Text(), nullable=True),
        sa.Column("process_steps_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),  # e.g. ["Plan", "Ask", "Rate", "Decide"]
        sa.Column("audio_url_ar", sa.String(500), nullable=True),
        sa.Column("audio_url_en", sa.String(500), nullable=True),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )

    op.create_table(
        "self_paced_topics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("chapter_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("self_paced_chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("topic_order", sa.Integer(), nullable=False),
        sa.Column("title_ar", sa.String(240), nullable=False),
        sa.Column("title_en", sa.String(240), nullable=False),
        sa.Column("body_markdown_ar", sa.Text(), nullable=False),
        sa.Column("body_markdown_en", sa.Text(), nullable=False),
        sa.Column("real_world_case_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("audio_url_ar", sa.String(500), nullable=True),
        sa.Column("audio_url_en", sa.String(500), nullable=True),
    )

    op.create_table(
        "learner_chapter_progress",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lms_course_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("last_chapter_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("last_topic_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("completed_topic_ids_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("audio_position_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("scroll_percent", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("progress_percent", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("quiz_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("best_quiz_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.UniqueConstraint("user_id", "lms_course_id", name="uq_learner_course_progress"),
    )

    # 5. Stackable Credential Programs (Mini-MBA / Executive Master / Professional Tracks) & Public Verification
    op.create_table(
        "stackable_credential_programs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("code", sa.String(40), nullable=False, unique=True),
        sa.Column("program_type", sa.String(40), nullable=False, server_default="PROGRAM_CERTIFICATE"),  # PROGRAM_CERTIFICATE | MINI_MBA | EXECUTIVE_MASTER | DIPLOMA
        sa.Column("title_ar", sa.String(240), nullable=False),
        sa.Column("title_en", sa.String(240), nullable=False),
        sa.Column("description_ar", sa.Text(), nullable=True),
        sa.Column("description_en", sa.Text(), nullable=True),
        sa.Column("auto_issue_on_completion", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("include_confirmation_letter", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )

    op.create_table(
        "stackable_program_courses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stackable_credential_programs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lms_course_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.UniqueConstraint("program_id", "lms_course_id", name="uq_stackable_program_course"),
    )

    op.create_table(
        "issued_verifiable_credentials",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("verification_code", sa.String(40), nullable=False, unique=True),  # e.g. 1-482-910-375 or EDU-MSU-482-910
        sa.Column("credential_kind", sa.String(40), nullable=False),  # COURSE_CERT | PROGRAM_CERT | MASTER_DEGREE_CERT | CONFIRMATION_LETTER | CEFR_LANGUAGE_CERT
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("holder_full_name", sa.String(220), nullable=False),
        sa.Column("holder_email", sa.String(180), nullable=True),
        sa.Column("title_ar", sa.String(240), nullable=False),
        sa.Column("title_en", sa.String(240), nullable=False),
        sa.Column("lms_course_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("score_percent", sa.Numeric(5, 2), nullable=True),
        sa.Column("cefr_level", sa.String(8), nullable=True),  # A1..C2 for language tests
        sa.Column("course_breakdown_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("signature_sha256", sa.String(128), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )

    # 6. Corporate & Organization Team Seat Licenses ("For Teams")
    op.create_table(
        "corporate_team_licenses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("organization_name", sa.String(220), nullable=False),
        sa.Column("tax_vat_number", sa.String(64), nullable=True),
        sa.Column("manager_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("purchased_seats", sa.Integer(), nullable=False),
        sa.Column("price_per_seat", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("currency_code", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("lifetime_access", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("invoice_journal_entry_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )

    op.create_table(
        "corporate_team_seat_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("license_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("corporate_team_licenses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_email", sa.String(180), nullable=False),
        sa.Column("member_name", sa.String(200), nullable=False),
        sa.Column("member_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("seat_status", sa.String(24), nullable=False, server_default="INVITED"),  # INVITED | ACTIVE | RELEASED
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    for tbl in [
        "corporate_team_seat_assignments",
        "corporate_team_licenses",
        "issued_verifiable_credentials",
        "stackable_program_courses",
        "stackable_credential_programs",
        "learner_chapter_progress",
        "self_paced_topics",
        "self_paced_chapters",
        "university_student_service_requests",
        "university_admission_applications",
        "university_specializations",
        "university_faculties",
    ]:
        op.drop_table(tbl)
