"""Commercial SaaS Plans, Coupons, Usage Metering, VAT Invoices & Billing Gates (Phase E10.1).

Revision ID: 0005_saas_billing_and_gates
Revises: 0004_platform_landing_motion
Create Date: 2026-12-27 01:20:00.000000

Control-Plane Schema (`erp_control_plane`) additions & upgrades:
  - saas_plans              (Commercial plans, per-student/per-teacher pricing, module & infra gates, sector scope)
  - saas_coupons            (Percentage & fixed-amount promotional / ministry coupons with redemption limits)
  - tenant_subscriptions    (Upgraded in-place with plan_id, lifecycle status incl. READ_ONLY_GRACE,
                             period windows, grace_ends_at, auto_renew, coupon_id, custom_overrides_json)
  - saas_usage_snapshots    (Daily per-tenant metered active students, teachers, storage MB, AI tokens & overages)
  - saas_invoices           (Bilingual platform VAT invoices with ZATCA-style QR verification digest & proration items)
  - saas_payments           (Idempotent payment ledger keyed by UUIDv4 Idempotency-Key)

Also seeds default School Education Cloud (سحابة التعليم المدرسي) bilingual plans
covering PRIVATE, PUBLIC, and BOTH sectors.
"""
from __future__ import annotations

import json
from typing import Sequence, Union

from alembic import op

revision: str = "0005_saas_billing_and_gates"
down_revision: Union[str, None] = "0004_platform_landing_motion"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


DEFAULT_SAAS_PLANS = [
    {
        "code": "STARTER",
        "name_en": "Starter School Cloud",
        "name_ar": "الباقة الأساسية للمدارس",
        "description_en": "Core SIS, Admissions, Attendance, Finance, and Parent Portal for growing schools.",
        "description_ar": "النظام الأساسي لشؤون الطلاب والقبول والحضور والمالية وبوابة أولياء الأمور للمدارس الناشئة.",
        "billing_cycle": "MONTHLY",
        "currency_code": "USD",
        "base_price": "99.00",
        "price_per_student": "0.0000",
        "price_per_teacher": "0.0000",
        "included_students": 250,
        "included_teachers": 25,
        "allow_overage_billing": False,
        "storage_quota_mb": 5120,
        "ai_token_quota": 100000,
        "trial_days": 14,
        "included_modules_json": {
            "sis": True,
            "academics": True,
            "attendance": True,
            "finance": True,
            "hr": True,
            "lms": False,
            "remote_exams": False,
            "library": True,
            "transport": False,
            "inventory": False,
            "campus_life": False,
            "ai": False,
            "ai_copilot": False,
        },
        "allow_external_db": False,
        "allow_custom_domain": False,
        "hide_platform_branding": False,
        "sector_scope": "PRIVATE",
        "sort_order": 10,
    },
    {
        "code": "GROWTH",
        "name_en": "Growth Campus & LMS",
        "name_ar": "باقة النمو والتعليم الإلكتروني",
        "description_en": "Full ERP + LMS, Live Classrooms, Custom Domain, AI Copilot, and metered overage scaling.",
        "description_ar": "نظام ERP متكامل مع التعليم الإلكتروني والفصول المباشرة والنطاق المخصص والمساعد الذكي والتوسع المرن.",
        "billing_cycle": "MONTHLY",
        "currency_code": "USD",
        "base_price": "249.00",
        "price_per_student": "0.5000",
        "price_per_teacher": "2.0000",
        "included_students": 1000,
        "included_teachers": 100,
        "allow_overage_billing": True,
        "storage_quota_mb": 25600,
        "ai_token_quota": 2000000,
        "trial_days": 14,
        "included_modules_json": {
            "sis": True,
            "academics": True,
            "attendance": True,
            "finance": True,
            "hr": True,
            "lms": True,
            "remote_exams": True,
            "library": True,
            "transport": True,
            "inventory": True,
            "campus_life": True,
            "ai": True,
            "ai_copilot": True,
        },
        "allow_external_db": False,
        "allow_custom_domain": True,
        "hide_platform_branding": True,
        "sector_scope": "BOTH",
        "sort_order": 20,
    },
    {
        "code": "ENTERPRISE",
        "name_en": "Enterprise Sovereign Cloud",
        "name_ar": "باقة المؤسسات والسحابة السيادية",
        "description_en": "Dedicated External PostgreSQL DB support, full white-label branding, custom domains, unlimited scaling.",
        "description_ar": "دعم قواعد بيانات PostgreSQL الخارجية المستقلة، العلامة البيضاء الكاملة، النطاقات المخصصة، وتوسع مؤسسي شامل.",
        "billing_cycle": "ANNUAL",
        "currency_code": "USD",
        "base_price": "5990.00",
        "price_per_student": "0.3500",
        "price_per_teacher": "1.5000",
        "included_students": 5000,
        "included_teachers": 400,
        "allow_overage_billing": True,
        "storage_quota_mb": 102400,
        "ai_token_quota": 20000000,
        "trial_days": 30,
        "included_modules_json": {
            "sis": True,
            "academics": True,
            "attendance": True,
            "finance": True,
            "hr": True,
            "lms": True,
            "remote_exams": True,
            "library": True,
            "transport": True,
            "inventory": True,
            "campus_life": True,
            "ai": True,
            "ai_copilot": True,
            "approvals": True,
            "edge_sync": True,
        },
        "allow_external_db": True,
        "allow_custom_domain": True,
        "hide_platform_branding": True,
        "sector_scope": "BOTH",
        "sort_order": 30,
    },
    {
        "code": "PUBLIC_MINISTRY",
        "name_en": "Public Sector & Ministry Edition",
        "name_ar": "إصدار المدارس الحكومية والوزارات",
        "description_en": "Tailored for public schools & directorates with civil-service HR, catchment zoning, and sovereign DB hosting.",
        "description_ar": "مخصص للمدارس الحكومية ومكاتب التربية مع شؤون الموظفين الحكوميين والتوزيع الجغرافي والاستضافة السيادية.",
        "billing_cycle": "TERM",
        "currency_code": "USD",
        "base_price": "450.00",
        "price_per_student": "0.1000",
        "price_per_teacher": "0.5000",
        "included_students": 2000,
        "included_teachers": 150,
        "allow_overage_billing": True,
        "storage_quota_mb": 51200,
        "ai_token_quota": 5000000,
        "trial_days": 30,
        "included_modules_json": {
            "sis": True,
            "academics": True,
            "attendance": True,
            "finance": True,
            "hr": True,
            "lms": True,
            "remote_exams": True,
            "library": True,
            "transport": True,
            "inventory": True,
            "campus_life": True,
            "ai": True,
            "ai_copilot": True,
            "public_school_mode": True,
        },
        "allow_external_db": True,
        "allow_custom_domain": True,
        "hide_platform_branding": True,
        "sector_scope": "PUBLIC",
        "sort_order": 40,
    },
]


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Commercial SaaS Plans Catalog (`saas_plans`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS saas_plans (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(50) UNIQUE NOT NULL,
            name_en VARCHAR(255) NOT NULL,
            name_ar VARCHAR(255) NOT NULL,
            description_en TEXT,
            description_ar TEXT,
            billing_cycle VARCHAR(20) NOT NULL DEFAULT 'MONTHLY'
                CHECK (billing_cycle IN ('MONTHLY', 'ANNUAL', 'TERM')),
            currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
            base_price NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (base_price >= 0),
            price_per_student NUMERIC(12,4) NOT NULL DEFAULT 0.0000 CHECK (price_per_student >= 0),
            price_per_teacher NUMERIC(12,4) NOT NULL DEFAULT 0.0000 CHECK (price_per_teacher >= 0),
            included_students INT NOT NULL DEFAULT 250 CHECK (included_students >= 0),
            included_teachers INT NOT NULL DEFAULT 25 CHECK (included_teachers >= 0),
            allow_overage_billing BOOLEAN NOT NULL DEFAULT FALSE,
            storage_quota_mb INT NOT NULL DEFAULT 5120 CHECK (storage_quota_mb >= 256),
            ai_token_quota BIGINT NOT NULL DEFAULT 0 CHECK (ai_token_quota >= 0),
            trial_days INT NOT NULL DEFAULT 14 CHECK (trial_days >= 0),
            included_modules_json JSONB NOT NULL DEFAULT '{}'::jsonb
                CHECK (jsonb_typeof(included_modules_json) = 'object'),
            allow_external_db BOOLEAN NOT NULL DEFAULT FALSE,
            allow_custom_domain BOOLEAN NOT NULL DEFAULT FALSE,
            hide_platform_branding BOOLEAN NOT NULL DEFAULT FALSE,
            sector_scope VARCHAR(20) NOT NULL DEFAULT 'BOTH'
                CHECK (sector_scope IN ('PRIVATE', 'PUBLIC', 'BOTH')),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            sort_order INT NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_saas_plans_active_sector
            ON saas_plans (is_active, sector_scope, sort_order);
        """
    )

    # Seed default School Education Cloud plans idempotently
    for plan in DEFAULT_SAAS_PLANS:
        mods = json.dumps(plan["included_modules_json"]).replace("'", "''")
        name_en = plan["name_en"].replace("'", "''")
        name_ar = plan["name_ar"].replace("'", "''")
        desc_en = plan["description_en"].replace("'", "''")
        desc_ar = plan["description_ar"].replace("'", "''")
        op.execute(
            f"""
            INSERT INTO saas_plans (
                code, name_en, name_ar, description_en, description_ar,
                billing_cycle, currency_code, base_price, price_per_student, price_per_teacher,
                included_students, included_teachers, allow_overage_billing,
                storage_quota_mb, ai_token_quota, trial_days, included_modules_json,
                allow_external_db, allow_custom_domain, hide_platform_branding,
                sector_scope, sort_order
            ) VALUES (
                '{plan["code"]}', '{name_en}', '{name_ar}', '{desc_en}', '{desc_ar}',
                '{plan["billing_cycle"]}', '{plan["currency_code"]}',
                {plan["base_price"]}, {plan["price_per_student"]}, {plan["price_per_teacher"]},
                {plan["included_students"]}, {plan["included_teachers"]},
                {'TRUE' if plan['allow_overage_billing'] else 'FALSE'},
                {plan["storage_quota_mb"]}, {plan["ai_token_quota"]}, {plan["trial_days"]},
                '{mods}'::jsonb,
                {'TRUE' if plan['allow_external_db'] else 'FALSE'},
                {'TRUE' if plan['allow_custom_domain'] else 'FALSE'},
                {'TRUE' if plan['hide_platform_branding'] else 'FALSE'},
                '{plan["sector_scope"]}', {plan["sort_order"]}
            )
            ON CONFLICT (code) DO NOTHING;
            """
        )

    # ------------------------------------------------------------------
    # 2. SaaS Promotional & Ministry Coupons (`saas_coupons`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS saas_coupons (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(64) UNIQUE NOT NULL,
            name_en VARCHAR(255),
            name_ar VARCHAR(255),
            discount_type VARCHAR(20) NOT NULL
                CHECK (discount_type IN ('PERCENT', 'FIXED')),
            discount_value NUMERIC(14,2) NOT NULL CHECK (discount_value > 0),
            currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
            max_redemptions INT CHECK (max_redemptions IS NULL OR max_redemptions > 0),
            redemptions_count INT NOT NULL DEFAULT 0 CHECK (redemptions_count >= 0),
            valid_until TIMESTAMPTZ,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT chk_saas_coupons_percent_bound
                CHECK (discount_type <> 'PERCENT' OR discount_value <= 100.00)
        );

        CREATE INDEX IF NOT EXISTS idx_saas_coupons_code_active
            ON saas_coupons (UPPER(code), is_active);
        """
    )

    # ------------------------------------------------------------------
    # 3. Upgrade `tenant_subscriptions` with Full Phase E10.1 Lifecycle & Overrides
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE tenant_subscriptions
            ALTER COLUMN valid_until DROP NOT NULL;

        ALTER TABLE tenant_subscriptions
            ADD COLUMN IF NOT EXISTS plan_id UUID REFERENCES saas_plans(id) ON DELETE RESTRICT,
            ADD COLUMN IF NOT EXISTS status VARCHAR(30) NOT NULL DEFAULT 'ACTIVE',
            ADD COLUMN IF NOT EXISTS current_period_start TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            ADD COLUMN IF NOT EXISTS current_period_end TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '30 days'),
            ADD COLUMN IF NOT EXISTS grace_ends_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS auto_renew BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS coupon_id UUID REFERENCES saas_coupons(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS custom_overrides_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS last_dunning_stage VARCHAR(30),
            ADD COLUMN IF NOT EXISTS last_dunning_at TIMESTAMPTZ;

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_tenant_subscriptions_status_v2'
            ) THEN
                ALTER TABLE tenant_subscriptions
                    ADD CONSTRAINT chk_tenant_subscriptions_status_v2
                    CHECK (status IN ('TRIALING', 'ACTIVE', 'PAST_DUE', 'READ_ONLY_GRACE', 'SUSPENDED', 'CANCELLED'));
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_tenant_subscriptions_overrides_obj'
            ) THEN
                ALTER TABLE tenant_subscriptions
                    ADD CONSTRAINT chk_tenant_subscriptions_overrides_obj
                    CHECK (jsonb_typeof(custom_overrides_json) = 'object');
            END IF;
        END $$;

        -- Backfill legacy rows (if any) cleanly from 0001_init_control_plane columns
        UPDATE tenant_subscriptions ts
        SET plan_id = COALESCE(
                ts.plan_id,
                (SELECT p.id FROM saas_plans p WHERE p.code = UPPER(ts.plan_code) LIMIT 1),
                (SELECT p.id FROM saas_plans p WHERE p.code = 'GROWTH' LIMIT 1)
            ),
            status = CASE UPPER(COALESCE(ts.billing_status, 'ACTIVE'))
                WHEN 'TRIAL' THEN 'TRIALING'
                WHEN 'ACTIVE' THEN 'ACTIVE'
                WHEN 'PAST_DUE' THEN 'PAST_DUE'
                WHEN 'CANCELLED' THEN 'CANCELLED'
                WHEN 'EXPIRED' THEN 'SUSPENDED'
                ELSE 'ACTIVE'
            END,
            current_period_end = COALESCE(
                ts.valid_until::timestamptz,
                ts.current_period_end
            )
        WHERE ts.plan_id IS NULL;

        CREATE INDEX IF NOT EXISTS idx_tenant_subscriptions_status_period
            ON tenant_subscriptions (status, current_period_end);
        CREATE INDEX IF NOT EXISTS idx_tenant_subscriptions_tenant_status_v2
            ON tenant_subscriptions (tenant_id, status);
        CREATE INDEX IF NOT EXISTS idx_tenant_subscriptions_grace_ends
            ON tenant_subscriptions (status, grace_ends_at)
            WHERE grace_ends_at IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 4. Daily Per-Tenant Usage Metering Snapshots (`saas_usage_snapshots`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS saas_usage_snapshots (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            subscription_id UUID REFERENCES tenant_subscriptions(id) ON DELETE SET NULL,
            snapshot_date DATE NOT NULL,
            active_students_count INT NOT NULL DEFAULT 0 CHECK (active_students_count >= 0),
            active_teachers_count INT NOT NULL DEFAULT 0 CHECK (active_teachers_count >= 0),
            storage_used_mb NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (storage_used_mb >= 0),
            ai_tokens_used BIGINT NOT NULL DEFAULT 0 CHECK (ai_tokens_used >= 0),
            billable_overage_students INT NOT NULL DEFAULT 0 CHECK (billable_overage_students >= 0),
            billable_overage_teachers INT NOT NULL DEFAULT 0 CHECK (billable_overage_teachers >= 0),
            calculated_overage_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (calculated_overage_amount >= 0),
            currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
            metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (tenant_id, snapshot_date)
        );

        CREATE INDEX IF NOT EXISTS idx_saas_usage_snapshots_tenant_date
            ON saas_usage_snapshots (tenant_id, snapshot_date DESC);
        """
    )

    # ------------------------------------------------------------------
    # 5. Platform-Level Bilingual VAT Invoices (`saas_invoices`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS saas_invoices (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            invoice_number VARCHAR(64) UNIQUE NOT NULL,
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            subscription_id UUID REFERENCES tenant_subscriptions(id) ON DELETE SET NULL,
            plan_id UUID REFERENCES saas_plans(id) ON DELETE SET NULL,
            coupon_id UUID REFERENCES saas_coupons(id) ON DELETE SET NULL,
            invoice_type VARCHAR(30) NOT NULL DEFAULT 'RENEWAL'
                CHECK (invoice_type IN ('NEW_SUBSCRIPTION', 'RENEWAL', 'PRORATION_UPGRADE', 'OVERAGE', 'MANUAL')),
            status VARCHAR(20) NOT NULL DEFAULT 'ISSUED'
                CHECK (status IN ('DRAFT', 'ISSUED', 'PARTIALLY_PAID', 'PAID', 'OVERDUE', 'VOIDED')),
            currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
            billing_period_start TIMESTAMPTZ,
            billing_period_end TIMESTAMPTZ,
            issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            due_date DATE NOT NULL,
            paid_at TIMESTAMPTZ,
            subtotal_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (subtotal_amount >= 0),
            discount_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (discount_amount >= 0),
            tax_rate_percent NUMERIC(6,3) NOT NULL DEFAULT 15.000 CHECK (tax_rate_percent >= 0 AND tax_rate_percent <= 100),
            vat_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (vat_amount >= 0),
            total_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (total_amount >= 0),
            amount_paid NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (amount_paid >= 0),
            line_items_json JSONB NOT NULL DEFAULT '[]'::jsonb
                CHECK (jsonb_typeof(line_items_json) = 'array'),
            title_en VARCHAR(255) NOT NULL DEFAULT 'School Education Cloud Subscription Invoice',
            title_ar VARCHAR(255) NOT NULL DEFAULT 'فاتورة اشتراك سحابة التعليم المدرسي',
            seller_vat_number VARCHAR(64),
            buyer_vat_number VARCHAR(64),
            qr_verification_digest VARCHAR(128) NOT NULL,
            qr_payload_base64 TEXT,
            notes_en TEXT,
            notes_ar TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_saas_invoices_tenant_status
            ON saas_invoices (tenant_id, status, due_date DESC);
        CREATE INDEX IF NOT EXISTS idx_saas_invoices_subscription_period
            ON saas_invoices (subscription_id, billing_period_start, billing_period_end);
        """
    )

    # ------------------------------------------------------------------
    # 6. Idempotent Platform Payment Records (`saas_payments`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS saas_payments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            invoice_id UUID NOT NULL REFERENCES saas_invoices(id) ON DELETE RESTRICT,
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            idempotency_key VARCHAR(128) UNIQUE NOT NULL,
            payment_method VARCHAR(30) NOT NULL DEFAULT 'BANK_TRANSFER'
                CHECK (payment_method IN ('CARD', 'BANK_TRANSFER', 'LOCAL_WALLET', 'CASH', 'CHEQUE', 'GATEWAY_WEBHOOK', 'CREDIT_NOTE')),
            provider_reference VARCHAR(150),
            currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
            amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            status VARCHAR(20) NOT NULL DEFAULT 'COMPLETED'
                CHECK (status IN ('PENDING', 'COMPLETED', 'FAILED', 'REFUNDED')),
            paid_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            recorded_by VARCHAR(150),
            metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_saas_payments_invoice
            ON saas_payments (invoice_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_saas_payments_tenant
            ON saas_payments (tenant_id, created_at DESC);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS saas_payments CASCADE;")
    op.execute("DROP TABLE IF EXISTS saas_invoices CASCADE;")
    op.execute("DROP TABLE IF EXISTS saas_usage_snapshots CASCADE;")

    op.execute(
        """
        DROP INDEX IF EXISTS idx_tenant_subscriptions_grace_ends;
        DROP INDEX IF EXISTS idx_tenant_subscriptions_tenant_status_v2;
        DROP INDEX IF EXISTS idx_tenant_subscriptions_status_period;

        ALTER TABLE tenant_subscriptions
            DROP CONSTRAINT IF EXISTS chk_tenant_subscriptions_overrides_obj,
            DROP CONSTRAINT IF EXISTS chk_tenant_subscriptions_status_v2;

        ALTER TABLE tenant_subscriptions
            DROP COLUMN IF EXISTS last_dunning_at,
            DROP COLUMN IF EXISTS last_dunning_stage,
            DROP COLUMN IF EXISTS custom_overrides_json,
            DROP COLUMN IF EXISTS coupon_id,
            DROP COLUMN IF EXISTS auto_renew,
            DROP COLUMN IF EXISTS grace_ends_at,
            DROP COLUMN IF EXISTS current_period_end,
            DROP COLUMN IF EXISTS current_period_start,
            DROP COLUMN IF EXISTS status,
            DROP COLUMN IF EXISTS plan_id;
        """
    )

    op.execute("DROP TABLE IF EXISTS saas_coupons CASCADE;")
    op.execute("DROP TABLE IF EXISTS saas_plans CASCADE;")
