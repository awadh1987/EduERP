"""Platform Refinement Phase P6: Tenant Payment Methods & Student Payment Submissions.

Revision ID: 0037_tenant_payment_methods_and_payment_submissions
Revises: 0036_user_profiles_avatars_and_password_recovery
Create Date: 2026-12-28

Schema additions in each isolated tenant database:
  1. `tenant_payment_methods`:
       Structured per-tenant payment method configurations (Yemeni wallets, bank/exchange transfers,
       cashier/POS, regional & global card gateways) with Fernet-encrypted secrets, GL asset account
       mapping (`gl_accounts.id`), portal checkout visibility, and proof requirements.
  2. `student_payment_submissions`:
       Student & guardian transfer-proof / online payment submissions linked to `student_invoices`,
       `students`, `tenant_payment_methods`, `payment_receipts`, and `journal_entries` with atomic
       accountant Maker-Checker review state (`PENDING_REVIEW`, `APPROVED_POSTED`, `REJECTED`, `FAILED`).
  3. Attach immutable `record_row_audit_event()` triggers to both tables.
  4. Backfill RBAC permissions `finance.payment_methods.manage` and `finance.payment_submissions.review`.
  5. Seed sensible default payment method templates (`CASHIER_POS`, `KURAIMI_MFLOOS`, `JAWALI`,
     `BANK_EXCHANGE_TRANSFER`) linked to tenant treasury/bank GL accounts (`ON CONFLICT DO NOTHING`).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0037_tenant_payment_methods_and_payment_submissions"
down_revision: Union[str, None] = "0036_user_profiles_avatars_and_password_recovery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Structured Per-Tenant Payment Methods (`tenant_payment_methods`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS tenant_payment_methods (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            provider_code           VARCHAR(64) NOT NULL UNIQUE,
            category                VARCHAR(32) NOT NULL
                                    CHECK (category IN (
                                        'MOBILE_WALLET', 'BANK_TRANSFER', 'CARD_GATEWAY', 'CASHIER_POS'
                                    )),
            name_ar                 VARCHAR(160) NOT NULL,
            name_en                 VARCHAR(160) NOT NULL,
            supported_currencies    JSONB NOT NULL DEFAULT '["YER","SAR","USD"]'::jsonb
                                    CHECK (jsonb_typeof(supported_currencies) = 'array'),
            public_config           JSONB NOT NULL DEFAULT '{}'::jsonb
                                    CHECK (jsonb_typeof(public_config) = 'object'),
            encrypted_secrets       TEXT,
            gl_account_id           UUID REFERENCES gl_accounts(id) ON DELETE SET NULL,
            is_enabled              BOOLEAN NOT NULL DEFAULT FALSE,
            is_sandbox              BOOLEAN NOT NULL DEFAULT TRUE,
            allow_portal_checkout   BOOLEAN NOT NULL DEFAULT TRUE,
            require_transfer_proof  BOOLEAN NOT NULL DEFAULT TRUE,
            sort_order              INTEGER NOT NULL DEFAULT 100,
            updated_by_user_id      UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_tenant_payment_methods_enabled_sort
            ON tenant_payment_methods (is_enabled, allow_portal_checkout, sort_order, provider_code);

        -- ------------------------------------------------------------------
        -- 2. Student / Guardian Payment Submissions (`student_payment_submissions`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS student_payment_submissions (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            invoice_id              UUID NOT NULL REFERENCES student_invoices(id) ON DELETE RESTRICT,
            student_id              UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
            payment_method_id       UUID NOT NULL REFERENCES tenant_payment_methods(id) ON DELETE RESTRICT,
            amount                  NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            currency_code           VARCHAR(8) NOT NULL DEFAULT 'YER',
            exchange_rate           NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (exchange_rate > 0),
            reference_number        VARCHAR(120) NOT NULL,
            payer_phone_or_account  VARCHAR(120),
            proof_file_url          VARCHAR(512),
            flow_type               VARCHAR(24) NOT NULL DEFAULT 'TRANSFER_PROOF'
                                    CHECK (flow_type IN ('ONLINE_API', 'TRANSFER_PROOF')),
            status                  VARCHAR(24) NOT NULL DEFAULT 'PENDING_REVIEW'
                                    CHECK (status IN (
                                        'PENDING_REVIEW', 'APPROVED_POSTED', 'REJECTED', 'FAILED'
                                    )),
            reviewer_user_id        UUID REFERENCES users(id) ON DELETE SET NULL,
            review_note             TEXT,
            reviewed_at             TIMESTAMPTZ,
            receipt_id              UUID REFERENCES payment_receipts(id) ON DELETE SET NULL,
            receipt_number          VARCHAR(64),
            journal_entry_id        UUID REFERENCES journal_entries(id) ON DELETE SET NULL,
            created_by_user_id      UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_student_payment_submissions_status_created
            ON student_payment_submissions (status, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_student_payment_submissions_student
            ON student_payment_submissions (student_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_student_payment_submissions_invoice
            ON student_payment_submissions (invoice_id, created_at DESC);

        -- ------------------------------------------------------------------
        -- 3. Attach Immutable Row Audit Triggers (`record_row_audit_event`)
        -- ------------------------------------------------------------------
        DO $$
        DECLARE
            tbl TEXT;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                FOREACH tbl IN ARRAY ARRAY[
                    'tenant_payment_methods',
                    'student_payment_submissions'
                ]
                LOOP
                    EXECUTE format('DROP TRIGGER IF EXISTS trg_audit_%I ON %I;', tbl, tbl);
                    EXECUTE format(
                        'CREATE TRIGGER trg_audit_%I AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();',
                        tbl, tbl
                    );
                END LOOP;
            END IF;
        END $$;

        -- ------------------------------------------------------------------
        -- 4. Backfill RBAC Permissions (`finance.payment_methods.manage`, `finance.payment_submissions.review`)
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('SUPER_ADMIN', 'finance.payment_methods.manage'),
                ('SUPER_ADMIN', 'finance.payment_submissions.review'),
                ('PRINCIPAL', 'finance.payment_methods.manage'),
                ('PRINCIPAL', 'finance.payment_submissions.review'),
                ('FINANCE_MANAGER', 'finance.payment_methods.manage'),
                ('FINANCE_MANAGER', 'finance.payment_submissions.review'),
                ('ACCOUNTANT', 'finance.payment_methods.manage'),
                ('ACCOUNTANT', 'finance.payment_submissions.review'),
                ('BURSAR', 'finance.payment_submissions.review')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;

        -- ------------------------------------------------------------------
        -- 5. Seed Default Tenant Payment Method Templates (ON CONFLICT DO NOTHING)
        -- ------------------------------------------------------------------
        INSERT INTO tenant_payment_methods (
            provider_code, category, name_ar, name_en, supported_currencies,
            public_config, gl_account_id, is_enabled, is_sandbox,
            allow_portal_checkout, require_transfer_proof, sort_order
        )
        VALUES
            (
                'CASHIER_POS',
                'CASHIER_POS',
                'الدفع المباشر لدى أمين الصندوق / البطاقة',
                'Direct Cashier / Campus POS',
                '["YER","SAR","USD"]'::jsonb,
                '{"pos_terminal_label":"الصندوق الرئيسي","instructions_ar":"يمكنك السداد نقداً أو عبر البطاقة لدى أمين الصندوق في الإدارة المالية.","instructions_en":"Pay in person at the main finance cashier desk."}'::jsonb,
                (SELECT id FROM gl_accounts WHERE code = '1101' LIMIT 1),
                TRUE,
                FALSE,
                TRUE,
                FALSE,
                10
            ),
            (
                'KURAIMI_MFLOOS',
                'MOBILE_WALLET',
                'بنك الكريمي / ام فلوس',
                'Al-Kuraimi Bank / Mfloos',
                '["YER","SAR","USD"]'::jsonb,
                '{"instructions_ar":"حوّل المبلغ لحساب المؤسسة في بنك الكريمي أو ام فلوس ثم أرفق صورة الإيصال ورقم العملية.","instructions_en":"Transfer to our Al-Kuraimi / Mfloos account and upload the transfer receipt."}'::jsonb,
                (SELECT id FROM gl_accounts WHERE code = '1102' LIMIT 1),
                FALSE,
                TRUE,
                TRUE,
                TRUE,
                20
            ),
            (
                'JAWALI',
                'MOBILE_WALLET',
                'محفظة جوالي',
                'Jawali Mobile Wallet',
                '["YER","SAR","USD"]'::jsonb,
                '{"instructions_ar":"حوّل عبر محفظة جوالي إلى رقم المؤسسة وأدخل رقم السند مع إرفاق لقطة الشاشة.","instructions_en":"Send payment via Jawali wallet and attach the transaction screenshot."}'::jsonb,
                COALESCE(
                    (SELECT id FROM gl_accounts WHERE code = '1103' LIMIT 1),
                    (SELECT id FROM gl_accounts WHERE code = '1102' LIMIT 1)
                ),
                FALSE,
                TRUE,
                TRUE,
                TRUE,
                30
            ),
            (
                'BANK_EXCHANGE_TRANSFER',
                'BANK_TRANSFER',
                'حوالة بنكية أو صرافة محلية',
                'Bank or Local Exchange Transfer',
                '["YER","SAR","USD"]'::jsonb,
                '{"bank_name":"بنك الكريمي / النجم / التضامن","instructions_ar":"أرسل حوالة بنكية أو عبر شبكات الصرافة المحلية وأرفق صورة السند ورقم الحوالة.","instructions_en":"Send a bank or local exchange transfer and upload the deposit slip."}'::jsonb,
                (SELECT id FROM gl_accounts WHERE code = '1102' LIMIT 1),
                FALSE,
                FALSE,
                TRUE,
                TRUE,
                40
            )
        ON CONFLICT (provider_code) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_student_payment_submissions ON student_payment_submissions;
        DROP TRIGGER IF EXISTS trg_audit_tenant_payment_methods ON tenant_payment_methods;
        DROP TABLE IF EXISTS student_payment_submissions CASCADE;
        DROP TABLE IF EXISTS tenant_payment_methods CASCADE;
        """
    )
