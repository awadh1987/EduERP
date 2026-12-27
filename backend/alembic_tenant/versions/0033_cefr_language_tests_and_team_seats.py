"""CEFR Language Placement & Corporate 'For Teams' Seat Licensing Upgrade Phase U4.

Revision ID: 0033_cefr_language_tests_and_team_seats
Revises: 0032_stackable_programs_and_verifiable_credentials
Create Date: 2026-12-27

Schema additions in each tenant database:
  1. Audited tables (wired to `record_row_audit_event()`):
       - `cefr_language_tests`
       - `cefr_test_attempts`
       - `corporate_team_licenses`
       - `corporate_team_seat_assignments`
  2. Idempotent Chart of Accounts account `4130` (Corporate Training & Team Seat Revenue).
  3. Backfill RBAC permissions (`cefr.tests.*`, `cefr.attempts.*`, `teams.licenses.*`, `teams.seats.*`)
     across existing tenant roles.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0033_cefr_language_tests_and_team_seats"
down_revision: Union[str, None] = "0032_stackable_programs_and_verifiable_credentials"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. CEFR 4-Skill Language & Placement Tests (`cefr_language_tests`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS cefr_language_tests (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code              VARCHAR(40) NOT NULL UNIQUE,
            language_code     VARCHAR(12) NOT NULL DEFAULT 'en'
                CHECK (language_code IN ('en', 'ar', 'de', 'fr', 'es')),
            title_ar          VARCHAR(240) NOT NULL,
            title_en          VARCHAR(240) NOT NULL,
            description_ar    TEXT,
            description_en    TEXT,
            duration_minutes  INTEGER NOT NULL DEFAULT 60 CHECK (duration_minutes >= 1 AND duration_minutes <= 600),
            free_retakes      BOOLEAN NOT NULL DEFAULT TRUE,
            is_placement_exam BOOLEAN NOT NULL DEFAULT TRUE,
            price_amount      NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (price_amount >= 0),
            currency_code     VARCHAR(8) NOT NULL DEFAULT 'USD',
            questions_json    JSONB NOT NULL DEFAULT '[]'::jsonb,
            is_published      BOOLEAN NOT NULL DEFAULT TRUE,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_cefr_language_tests_published_lang
            ON cefr_language_tests (is_published, language_code, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_cefr_language_tests ON cefr_language_tests;
        CREATE TRIGGER trg_audit_cefr_language_tests
            AFTER INSERT OR UPDATE OR DELETE ON cefr_language_tests
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 2. CEFR Test Attempts (`cefr_test_attempts`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS cefr_test_attempts (
            id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            test_id              UUID NOT NULL REFERENCES cefr_language_tests(id) ON DELETE CASCADE,
            user_id              UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            status               VARCHAR(24) NOT NULL DEFAULT 'IN_PROGRESS'
                CHECK (status IN ('IN_PROGRESS', 'PAUSED', 'COMPLETED')),
            listening_score      NUMERIC(5, 2)
                CHECK (listening_score IS NULL OR (listening_score >= 0 AND listening_score <= 100)),
            reading_score        NUMERIC(5, 2)
                CHECK (reading_score IS NULL OR (reading_score >= 0 AND reading_score <= 100)),
            grammar_score        NUMERIC(5, 2)
                CHECK (grammar_score IS NULL OR (grammar_score >= 0 AND grammar_score <= 100)),
            vocabulary_score     NUMERIC(5, 2)
                CHECK (vocabulary_score IS NULL OR (vocabulary_score >= 0 AND vocabulary_score <= 100)),
            total_score_100      NUMERIC(5, 2)
                CHECK (total_score_100 IS NULL OR (total_score_100 >= 0 AND total_score_100 <= 100)),
            cefr_level           VARCHAR(8)
                CHECK (cefr_level IS NULL OR cefr_level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')),
            answers_state_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
            elapsed_seconds      INTEGER NOT NULL DEFAULT 0 CHECK (elapsed_seconds >= 0),
            issued_credential_id UUID REFERENCES issued_verifiable_credentials(id) ON DELETE SET NULL,
            started_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            completed_at         TIMESTAMPTZ,
            updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_cefr_test_attempts_user_test
            ON cefr_test_attempts (user_id, test_id, started_at DESC);

        CREATE INDEX IF NOT EXISTS idx_cefr_test_attempts_test_level
            ON cefr_test_attempts (test_id, status, cefr_level);

        DROP TRIGGER IF EXISTS trg_audit_cefr_test_attempts ON cefr_test_attempts;
        CREATE TRIGGER trg_audit_cefr_test_attempts
            AFTER INSERT OR UPDATE OR DELETE ON cefr_test_attempts
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 3. Corporate & Ministry Team Seat Licenses (`corporate_team_licenses`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS corporate_team_licenses (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            license_code      VARCHAR(40) NOT NULL UNIQUE,
            organization_name VARCHAR(220) NOT NULL,
            tax_vat_number    VARCHAR(64),
            billing_email     VARCHAR(180) NOT NULL,
            billing_address   TEXT,
            manager_user_id   UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            purchased_seats   INTEGER NOT NULL CHECK (purchased_seats >= 3),
            price_per_seat    NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (price_per_seat >= 0),
            subtotal_amount   NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (subtotal_amount >= 0),
            vat_amount        NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (vat_amount >= 0),
            total_amount      NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (total_amount >= 0),
            currency_code     VARCHAR(8) NOT NULL DEFAULT 'USD',
            lifetime_access   BOOLEAN NOT NULL DEFAULT TRUE,
            invoice_number    VARCHAR(48) NOT NULL UNIQUE,
            journal_entry_id  UUID,
            status            VARCHAR(24) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'SUSPENDED')),
            created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_corporate_team_licenses_manager
            ON corporate_team_licenses (manager_user_id, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_corporate_team_licenses_status
            ON corporate_team_licenses (status, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_corporate_team_licenses ON corporate_team_licenses;
        CREATE TRIGGER trg_audit_corporate_team_licenses
            AFTER INSERT OR UPDATE OR DELETE ON corporate_team_licenses
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 4. Corporate Team Seat Assignments (`corporate_team_seat_assignments`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS corporate_team_seat_assignments (
            id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            license_id     UUID NOT NULL REFERENCES corporate_team_licenses(id) ON DELETE CASCADE,
            member_name    VARCHAR(200) NOT NULL,
            member_email   VARCHAR(180) NOT NULL,
            member_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            seat_status    VARCHAR(24) NOT NULL DEFAULT 'INVITED'
                CHECK (seat_status IN ('INVITED', 'ACTIVE', 'RELEASED')),
            invite_token   VARCHAR(96) UNIQUE,
            assigned_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            activated_at   TIMESTAMPTZ,
            released_at    TIMESTAMPTZ,
            release_reason VARCHAR(240)
        );

        CREATE INDEX IF NOT EXISTS idx_corporate_team_seats_license_status
            ON corporate_team_seat_assignments (license_id, seat_status, assigned_at DESC);

        CREATE INDEX IF NOT EXISTS idx_corporate_team_seats_member_user
            ON corporate_team_seat_assignments (member_user_id)
            WHERE member_user_id IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_corporate_team_seats_member_email
            ON corporate_team_seat_assignments (license_id, LOWER(member_email));

        DROP TRIGGER IF EXISTS trg_audit_corporate_team_seat_assignments ON corporate_team_seat_assignments;
        CREATE TRIGGER trg_audit_corporate_team_seat_assignments
            AFTER INSERT OR UPDATE OR DELETE ON corporate_team_seat_assignments
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 5. Idempotent Chart of Accounts 4130 (Corporate Training & Seat Revenue)
        -- ------------------------------------------------------------------
        INSERT INTO gl_accounts (
            code, name_en, name_ar, account_type, parent_id,
            allow_posting, is_control_account, is_active
        )
        SELECT
            '4130',
            'Corporate Training & Team Seat Revenue',
            'إيرادات تدريب المؤسسات ومقاعد الفرق',
            'REVENUE',
            (SELECT id FROM gl_accounts WHERE code = '4000' LIMIT 1),
            TRUE,
            FALSE,
            TRUE
        WHERE EXISTS (SELECT 1 FROM gl_accounts WHERE code = '4000')
        ON CONFLICT (code) DO NOTHING;

        -- ------------------------------------------------------------------
        -- 6. Backfill RBAC Permissions for CEFR & Corporate Team Licensing
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('PRINCIPAL', 'cefr.tests.read'),
                ('PRINCIPAL', 'cefr.tests.write'),
                ('PRINCIPAL', 'cefr.attempts.read'),
                ('PRINCIPAL', 'cefr.attempts.write'),
                ('PRINCIPAL', 'teams.licenses.read'),
                ('PRINCIPAL', 'teams.licenses.write'),
                ('PRINCIPAL', 'teams.seats.read'),
                ('PRINCIPAL', 'teams.seats.write'),
                ('ACADEMIC_COORDINATOR', 'cefr.tests.read'),
                ('ACADEMIC_COORDINATOR', 'cefr.tests.write'),
                ('ACADEMIC_COORDINATOR', 'cefr.attempts.read'),
                ('ACADEMIC_COORDINATOR', 'cefr.attempts.write'),
                ('ACADEMIC_COORDINATOR', 'teams.licenses.read'),
                ('ACADEMIC_COORDINATOR', 'teams.seats.read'),
                ('REGISTRAR', 'cefr.tests.read'),
                ('REGISTRAR', 'cefr.tests.write'),
                ('REGISTRAR', 'cefr.attempts.read'),
                ('REGISTRAR', 'cefr.attempts.write'),
                ('REGISTRAR', 'teams.licenses.read'),
                ('REGISTRAR', 'teams.licenses.write'),
                ('REGISTRAR', 'teams.seats.read'),
                ('REGISTRAR', 'teams.seats.write'),
                ('FINANCE_MANAGER', 'teams.licenses.read'),
                ('FINANCE_MANAGER', 'teams.licenses.write'),
                ('FINANCE_MANAGER', 'teams.seats.read'),
                ('ACCOUNTANT', 'teams.licenses.read'),
                ('ACCOUNTANT', 'teams.licenses.write'),
                ('ACCOUNTANT', 'teams.seats.read'),
                ('TEACHER', 'cefr.tests.read'),
                ('TEACHER', 'cefr.attempts.read'),
                ('TEACHER', 'cefr.attempts.write'),
                ('TEACHER', 'teams.licenses.read'),
                ('STUDENT', 'cefr.tests.read'),
                ('STUDENT', 'cefr.attempts.read'),
                ('STUDENT', 'cefr.attempts.write'),
                ('STUDENT', 'teams.licenses.read'),
                ('STUDENT', 'teams.seats.read'),
                ('STUDENT', 'teams.seats.write'),
                ('PARENT', 'cefr.tests.read'),
                ('PARENT', 'cefr.attempts.read'),
                ('PARENT', 'cefr.attempts.write'),
                ('PARENT', 'teams.licenses.read'),
                ('PARENT', 'teams.seats.read'),
                ('PARENT', 'teams.seats.write')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_corporate_team_seat_assignments ON corporate_team_seat_assignments;
        DROP TABLE IF EXISTS corporate_team_seat_assignments CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_corporate_team_licenses ON corporate_team_licenses;
        DROP TABLE IF EXISTS corporate_team_licenses CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_cefr_test_attempts ON cefr_test_attempts;
        DROP TABLE IF EXISTS cefr_test_attempts CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_cefr_language_tests ON cefr_language_tests;
        DROP TABLE IF EXISTS cefr_language_tests CASCADE;

        DELETE FROM role_permissions
        WHERE permission_code IN (
            'cefr.tests.read',
            'cefr.tests.write',
            'cefr.attempts.read',
            'cefr.attempts.write',
            'teams.licenses.read',
            'teams.licenses.write',
            'teams.seats.read',
            'teams.seats.write'
        );
        """
    )
