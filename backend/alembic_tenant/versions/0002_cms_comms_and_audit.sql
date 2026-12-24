-- ============================================================================
-- Migration: 0002_cms_comms_and_audit.sql
-- Scope: Isolated School Tenant Database (tenant_{school_id})
-- Description: Adds client-first omnichannel communications, standalone school
--              landing page CMS, per-school media manager, Maker-Checker
--              approvals, and immutable financial/academic audit logs.
-- ============================================================================

BEGIN;

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ----------------------------------------------------------------------------
-- 1. Client-First Omnichannel Communications (WhatsApp, SMS, Email, Push)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS communication_channels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel VARCHAR(20) UNIQUE NOT NULL,        -- 'WHATSAPP', 'SMS', 'EMAIL', 'PUSH'
    provider_name VARCHAR(60) NOT NULL,         -- 'META_WHATSAPP', 'TWILIO', 'LOCAL_HTTP_SMS', 'SMTP', 'FCM'
    endpoint_url TEXT,
    sender_id VARCHAR(100),
    api_key_encrypted TEXT,
    extra_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS communication_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_code VARCHAR(60) NOT NULL,            -- 'ABSENCE_ALERT', 'FEE_RECEIPT', 'FEE_REMINDER', 'EXAM_PUBLISHED'
    channel VARCHAR(20) NOT NULL,               -- 'WHATSAPP', 'SMS', 'EMAIL', 'PUSH'
    subject_en VARCHAR(255),
    subject_ar VARCHAR(255),
    body_en TEXT NOT NULL,
    body_ar TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (event_code, channel)
);

CREATE TABLE IF NOT EXISTS notification_outbox (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel VARCHAR(20) NOT NULL,
    recipient VARCHAR(255) NOT NULL,
    subject VARCHAR(255),
    body TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'QUEUED', -- 'QUEUED', 'SENT', 'DELIVERED', 'FAILED'
    retry_count INT NOT NULL DEFAULT 0,
    provider_message_id VARCHAR(150),
    error_message TEXT,
    scheduled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_notification_outbox_queue
    ON notification_outbox (status, scheduled_at)
    WHERE status IN ('QUEUED', 'FAILED');

-- ----------------------------------------------------------------------------
-- 2. Standalone School Public Landing Page (CMS)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS school_landing_pages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID UNIQUE REFERENCES campuses(id) ON DELETE CASCADE, -- NULL = Main school site
    hero_title_en VARCHAR(255) NOT NULL,
    hero_title_ar VARCHAR(255) NOT NULL,
    hero_subtitle_en TEXT,
    hero_subtitle_ar TEXT,
    about_en TEXT,
    about_ar TEXT,
    admissions_open BOOLEAN NOT NULL DEFAULT TRUE,
    sections_json JSONB NOT NULL DEFAULT '[]'::jsonb,   -- Gallery, Programs, News, Testimonials
    contact_json JSONB NOT NULL DEFAULT '{}'::jsonb,    -- Phone, WhatsApp, Email, Map coordinates, Socials
    seo_meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_published BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ----------------------------------------------------------------------------
-- 3. Per-School Media Control Plane
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS media_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    folder VARCHAR(60) NOT NULL DEFAULT 'general',      -- 'branding', 'admissions', 'lms', 'receipts', 'cms'
    original_filename VARCHAR(255) NOT NULL,
    public_url TEXT NOT NULL,
    mime_type VARCHAR(100) NOT NULL,
    size_bytes BIGINT NOT NULL DEFAULT 0,
    checksum_sha256 VARCHAR(64),
    uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_media_assets_folder ON media_assets (folder, created_at DESC);

-- ----------------------------------------------------------------------------
-- 4. Maker-Checker Dual Approval Workflow (Sensitive Financial/Academic Actions)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS approval_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID REFERENCES campuses(id) ON DELETE CASCADE,
    request_type VARCHAR(60) NOT NULL,          -- 'FEE_DISCOUNT', 'RECEIPT_VOID', 'GRADE_OVERRIDE', 'PAYROLL_APPROVE'
    target_table VARCHAR(100) NOT NULL,
    target_id UUID NOT NULL,
    payload_json JSONB NOT NULL,
    reason TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING', -- 'PENDING', 'APPROVED', 'REJECTED'
    requested_by UUID NOT NULL REFERENCES users(id),
    reviewed_by UUID REFERENCES users(id),
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_approval_requests_status ON approval_requests (status, created_at DESC);

-- ----------------------------------------------------------------------------
-- 5. Immutable Financial & Academic Audit Trail
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_user_id UUID,
    actor_ip INET,
    action VARCHAR(20) NOT NULL,                -- 'INSERT', 'UPDATE', 'DELETE', 'APPROVE', 'LOGIN'
    entity_table VARCHAR(100) NOT NULL,
    entity_id UUID,
    old_values JSONB,
    new_values JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_entity ON audit_logs (entity_table, entity_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_actor ON audit_logs (actor_user_id, created_at DESC);

-- Prevent UPDATE or DELETE on audit_logs to enforce immutability
CREATE OR REPLACE FUNCTION prevent_audit_log_modification()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only; UPDATE and DELETE operations are forbidden.';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;
CREATE TRIGGER trg_audit_logs_immutable
    BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW
    EXECUTE FUNCTION prevent_audit_log_modification();

-- Generic row-level audit trigger for sensitive tables
CREATE OR REPLACE FUNCTION record_row_audit_event()
RETURNS TRIGGER AS $$
DECLARE
    v_actor UUID;
    v_entity_id UUID;
BEGIN
    BEGIN
        v_actor := NULLIF(current_setting('app.current_user_id', TRUE), '')::UUID;
    EXCEPTION WHEN OTHERS THEN
        v_actor := NULL;
    END;

    IF TG_OP = 'DELETE' THEN
        v_entity_id := OLD.id;
        INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, old_values)
        VALUES (v_actor, 'DELETE', TG_TABLE_NAME, v_entity_id, to_jsonb(OLD));
        RETURN OLD;
    ELSIF TG_OP = 'UPDATE' THEN
        v_entity_id := NEW.id;
        INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, old_values, new_values)
        VALUES (v_actor, 'UPDATE', TG_TABLE_NAME, v_entity_id, to_jsonb(OLD), to_jsonb(NEW));
        RETURN NEW;
    ELSIF TG_OP = 'INSERT' THEN
        v_entity_id := NEW.id;
        INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, new_values)
        VALUES (v_actor, 'INSERT', TG_TABLE_NAME, v_entity_id, to_jsonb(NEW));
        RETURN NEW;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

-- Attach automatic audit triggers to critical financial & grading tables
DROP TRIGGER IF EXISTS trg_audit_student_invoices ON student_invoices;
CREATE TRIGGER trg_audit_student_invoices
    AFTER INSERT OR UPDATE OR DELETE ON student_invoices
    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

DROP TRIGGER IF EXISTS trg_audit_payment_receipts ON payment_receipts;
CREATE TRIGGER trg_audit_payment_receipts
    AFTER INSERT OR UPDATE OR DELETE ON payment_receipts
    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

DROP TRIGGER IF EXISTS trg_audit_journal_entries ON journal_entries;
CREATE TRIGGER trg_audit_journal_entries
    AFTER INSERT OR UPDATE OR DELETE ON journal_entries
    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

DROP TRIGGER IF EXISTS trg_audit_exam_results ON exam_results;
CREATE TRIGGER trg_audit_exam_results
    AFTER INSERT OR UPDATE OR DELETE ON exam_results
    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

-- ----------------------------------------------------------------------------
-- 6. Seed Default Bilingual Communication Templates
-- ----------------------------------------------------------------------------
INSERT INTO communication_templates (event_code, channel, subject_en, subject_ar, body_en, body_ar)
VALUES
(
    'ABSENCE_ALERT',
    'WHATSAPP',
    NULL,
    NULL,
    'Dear Parent, {{student_name}} was marked {{attendance_status}} today ({{date}}). Please contact the school administration if excused.',
    'ولي الأمر الفاضل، نود إشعاركم بأن الطالب/ة {{student_name}} تم تسجيله {{attendance_status}} اليوم ({{date}}). يرجى التواصل مع إدارة المدرسة في حال وجود عذر.'
),
(
    'FEE_RECEIPT',
    'WHATSAPP',
    NULL,
    NULL,
    'Payment Received: Receipt #{{receipt_no}} for {{student_name}} — Amount: {{amount}} {{currency}}. Remaining Balance: {{balance}} {{currency}}.',
    'إيصال سداد: تم استلام مبلغ {{amount}} {{currency}} للطالب/ة {{student_name}} بموجب سند رقم {{receipt_no}}. المتبقي: {{balance}} {{currency}}.'
),
(
    'FEE_REMINDER',
    'SMS',
    NULL,
    NULL,
    'Reminder: Tuition installment of {{amount}} {{currency}} for {{student_name}} is due on {{due_date}}.',
    'تذكير: قسط الرسوم الدراسية بمبلغ {{amount}} {{currency}} للطالب/ة {{student_name}} يستحق بتاريخ {{due_date}}.'
),
(
    'EXAM_PUBLISHED',
    'EMAIL',
    'Term Report Card Published — {{student_name}}',
    'تم إصدار كشف الدرجات — {{student_name}}',
    'Dear Parent, the academic report card for {{student_name}} ({{term_name}}) is now available on the parent portal.',
    'ولي الأمر الفاضل، تم نشر كشف درجات الطالب/ة {{student_name}} للفصل ({{term_name}}) على بوابة أولياء الأمور.'
)
ON CONFLICT (event_code, channel) DO NOTHING;

COMMIT;
