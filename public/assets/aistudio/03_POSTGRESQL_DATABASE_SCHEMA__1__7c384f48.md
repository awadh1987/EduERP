# PostgreSQL Database Schema Specification

This specification defines two separate PostgreSQL schemas:
1. **Control Plane Database (`erp_control_plane`):** Single central database managing tenants, routing, subscriptions, and global settings.
2. **Tenant Database (`tenant_{school_id}`):** Isolated PostgreSQL database instantiated once per school/institution.

---

## 1. Control Plane Schema (`erp_control_plane`)

```sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE tenants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug VARCHAR(63) UNIQUE NOT NULL,          -- Subdomain identifier
    name_en VARCHAR(255) NOT NULL,
    name_ar VARCHAR(255) NOT NULL,
    institution_type VARCHAR(30) NOT NULL,     -- 'K12', 'COLLEGE', 'MULTI_CAMPUS'
    institution_sector VARCHAR(20) NOT NULL,   -- 'PRIVATE', 'PUBLIC'
    deployment_mode VARCHAR(20) NOT NULL,      -- 'CLOUD', 'SELF_HOSTED', 'HYBRID_EDGE'
    db_host VARCHAR(255) NOT NULL,
    db_port INT NOT NULL DEFAULT 5432,
    db_name VARCHAR(100) UNIQUE NOT NULL,
    db_user VARCHAR(100) NOT NULL,
    db_password_encrypted TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PROVISIONING', -- 'PROVISIONING', 'ACTIVE', 'SUSPENDED'
    enabled_modules JSONB NOT NULL DEFAULT '{"lms": true, "transport": true, "library": true, "inventory": true, "hr": true}',
    default_locale VARCHAR(5) NOT NULL DEFAULT 'ar',
    timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Aden',
    currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
    schema_version VARCHAR(50),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE tenant_subscriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    plan_code VARCHAR(50) NOT NULL,
    max_students INT NOT NULL,
    max_campuses INT NOT NULL DEFAULT 1,
    valid_until DATE NOT NULL,
    billing_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
);

CREATE TABLE global_user_directory (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    identifier VARCHAR(255) NOT NULL,          -- Email or Phone (E.164)
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    role_summary VARCHAR(50) NOT NULL,
    UNIQUE (identifier, tenant_id)
);
```

---

## 2. Isolated School Tenant Schema (`tenant_{school_id}`)

### 2.1 Core, Campuses, Users & RBAC
```sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE campuses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(20) UNIQUE NOT NULL,
    name_en VARCHAR(255) NOT NULL,
    name_ar VARCHAR(255) NOT NULL,
    address_en TEXT,
    address_ar TEXT,
    phone VARCHAR(50),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username VARCHAR(100) UNIQUE NOT NULL,
    email VARCHAR(255) UNIQUE,
    phone VARCHAR(50) UNIQUE,
    password_hash TEXT NOT NULL,
    full_name_en VARCHAR(255) NOT NULL,
    full_name_ar VARCHAR(255) NOT NULL,
    preferred_locale VARCHAR(5) NOT NULL DEFAULT 'ar',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE roles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(50) UNIQUE NOT NULL,          -- 'SUPER_ADMIN', 'PRINCIPAL', 'ACCOUNTANT', 'TEACHER', 'PARENT', 'STUDENT'
    name_en VARCHAR(100) NOT NULL,
    name_ar VARCHAR(100) NOT NULL,
    is_system BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE role_permissions (
    role_id UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_code VARCHAR(100) NOT NULL,     -- e.g., 'finance.invoice.create', 'grades.approve'
    PRIMARY KEY (role_id, permission_code)
);

CREATE TABLE user_role_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    campus_id UUID REFERENCES campuses(id) ON DELETE CASCADE -- NULL means all campuses
);
```

### 2.2 Admissions, SIS & Multi-Campus Enrollment
```sql
CREATE TABLE academic_years (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(20) UNIQUE NOT NULL,          -- '2026-2027'
    name_en VARCHAR(100) NOT NULL,
    name_ar VARCHAR(100) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    is_current BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE academic_terms (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
    name_en VARCHAR(100) NOT NULL,
    name_ar VARCHAR(100) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    weight_percent NUMERIC(5,2) NOT NULL DEFAULT 50.00
);

CREATE TABLE programs_or_grades (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
    level_type VARCHAR(20) NOT NULL,           -- 'K12_GRADE', 'COLLEGE_PROGRAM'
    code VARCHAR(30) NOT NULL,
    name_en VARCHAR(150) NOT NULL,
    name_ar VARCHAR(150) NOT NULL,
    sequence_order INT NOT NULL DEFAULT 1,
    UNIQUE (campus_id, code)
);

CREATE TABLE sections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id) ON DELETE CASCADE,
    academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
    name_en VARCHAR(50) NOT NULL,
    name_ar VARCHAR(50) NOT NULL,
    capacity INT NOT NULL DEFAULT 30,
    homeroom_teacher_id UUID REFERENCES users(id)
);

CREATE TABLE guardians (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID UNIQUE REFERENCES users(id),
    national_id VARCHAR(50),
    full_name_en VARCHAR(255) NOT NULL,
    full_name_ar VARCHAR(255) NOT NULL,
    phone_primary VARCHAR(50) NOT NULL,
    phone_whatsapp VARCHAR(50),
    occupation VARCHAR(100),
    address TEXT
);

CREATE TABLE admission_applications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    application_no VARCHAR(40) UNIQUE NOT NULL,
    campus_id UUID NOT NULL REFERENCES campuses(id),
    target_academic_year_id UUID NOT NULL REFERENCES academic_years(id),
    target_program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id),
    student_name_en VARCHAR(255) NOT NULL,
    student_name_ar VARCHAR(255) NOT NULL,
    date_of_birth DATE NOT NULL,
    gender VARCHAR(10) NOT NULL,
    guardian_info JSONB NOT NULL,
    documents_checklist JSONB NOT NULL DEFAULT '[]',
    status VARCHAR(30) NOT NULL DEFAULT 'APPLIED', -- 'INQUIRY','APPLIED','DOC_REVIEW','EXAM','ACCEPTED','REJECTED','ENROLLED'
    public_zoning_code VARCHAR(50),            -- Used for public school catchment verification
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE students (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID UNIQUE REFERENCES users(id),
    admission_no VARCHAR(40) UNIQUE NOT NULL,
    national_id VARCHAR(50),
    full_name_en VARCHAR(255) NOT NULL,
    full_name_ar VARCHAR(255) NOT NULL,
    date_of_birth DATE NOT NULL,
    gender VARCHAR(10) NOT NULL,
    qr_badge_token VARCHAR(128) UNIQUE NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE', -- 'ACTIVE','TRANSFERRED','GRADUATED','WITHDRAWN'
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE student_guardians (
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    guardian_id UUID NOT NULL REFERENCES guardians(id) ON DELETE CASCADE,
    relationship VARCHAR(30) NOT NULL,         -- 'FATHER', 'MOTHER', 'GUARDIAN'
    is_financial_sponsor BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (student_id, guardian_id)
);

CREATE TABLE student_enrollments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    campus_id UUID NOT NULL REFERENCES campuses(id),
    academic_year_id UUID NOT NULL REFERENCES academic_years(id),
    program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id),
    section_id UUID REFERENCES sections(id),
    roll_number VARCHAR(30),
    enrollment_status VARCHAR(20) NOT NULL DEFAULT 'ENROLLED', -- 'ENROLLED','PROMOTED','RETAINED','TRANSFERRED'
    enrolled_at DATE NOT NULL DEFAULT CURRENT_DATE,
    UNIQUE (student_id, academic_year_id)
);
```

### 2.3 Academics, Timetable, Exams & LMS
```sql
CREATE TABLE subjects_courses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    program_grade_id UUID REFERENCES programs_or_grades(id),
    code VARCHAR(30) NOT NULL,
    name_en VARCHAR(150) NOT NULL,
    name_ar VARCHAR(150) NOT NULL,
    credit_hours NUMERIC(4,2) NOT NULL DEFAULT 1.00,
    is_elective BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE timetable_slots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID NOT NULL REFERENCES campuses(id),
    academic_year_id UUID NOT NULL REFERENCES academic_years(id),
    section_id UUID NOT NULL REFERENCES sections(id),
    subject_id UUID NOT NULL REFERENCES subjects_courses(id),
    teacher_id UUID NOT NULL REFERENCES users(id),
    day_of_week SMALLINT NOT NULL,             -- 0=Sunday .. 6=Saturday
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    room_code VARCHAR(50)
);

CREATE TABLE exams (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_term_id UUID NOT NULL REFERENCES academic_terms(id),
    program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id),
    subject_id UUID NOT NULL REFERENCES subjects_courses(id),
    title_en VARCHAR(150) NOT NULL,
    title_ar VARCHAR(150) NOT NULL,
    max_marks NUMERIC(6,2) NOT NULL,
    weight_percent NUMERIC(5,2) NOT NULL,
    exam_date DATE
);

CREATE TABLE exam_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    marks_obtained NUMERIC(6,2),
    grade_letter VARCHAR(10),
    remarks TEXT,
    is_approved BOOLEAN NOT NULL DEFAULT FALSE,
    entered_by UUID REFERENCES users(id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (exam_id, student_id)
);

CREATE TABLE lms_activities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    section_id UUID NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
    subject_id UUID NOT NULL REFERENCES subjects_courses(id),
    teacher_id UUID NOT NULL REFERENCES users(id),
    activity_type VARCHAR(20) NOT NULL,        -- 'HOMEWORK', 'QUIZ', 'MATERIAL'
    title_en VARCHAR(255) NOT NULL,
    title_ar VARCHAR(255) NOT NULL,
    content_json JSONB NOT NULL,
    due_at TIMESTAMPTZ,
    max_score NUMERIC(6,2)
);
```

### 2.4 Attendance & Behavior
```sql
CREATE TABLE student_attendance (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    section_id UUID NOT NULL REFERENCES sections(id),
    timetable_slot_id UUID REFERENCES timetable_slots(id), -- NULL = daily attendance
    attendance_date DATE NOT NULL,
    status VARCHAR(20) NOT NULL,               -- 'PRESENT', 'ABSENT', 'LATE', 'EXCUSED'
    check_in_method VARCHAR(20) NOT NULL,      -- 'MANUAL', 'QR_SCAN', 'BIOMETRIC', 'MOBILE'
    check_in_time TIMESTAMPTZ,
    recorded_by UUID REFERENCES users(id),
    alert_sent BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (student_id, attendance_date, timetable_slot_id)
);

CREATE TABLE behavior_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    recorded_by UUID NOT NULL REFERENCES users(id),
    log_type VARCHAR(20) NOT NULL,             -- 'MERIT', 'INFRACTION'
    points INT NOT NULL DEFAULT 0,
    description_en TEXT NOT NULL,
    description_ar TEXT,
    parent_notified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 2.5 Finance, Billing & Double-Entry General Ledger
```sql
CREATE TABLE gl_accounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(30) UNIQUE NOT NULL,          -- e.g., '1101 Cash', '1200 Accounts Receivable', '4100 Tuition Revenue'
    name_en VARCHAR(150) NOT NULL,
    name_ar VARCHAR(150) NOT NULL,
    account_type VARCHAR(20) NOT NULL,         -- 'ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE'
    parent_id UUID REFERENCES gl_accounts(id),
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE journal_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entry_no VARCHAR(40) UNIQUE NOT NULL,
    campus_id UUID NOT NULL REFERENCES campuses(id),
    entry_date DATE NOT NULL,
    reference_type VARCHAR(40),                -- 'INVOICE', 'PAYMENT', 'PAYROLL', 'INVENTORY', 'MANUAL'
    reference_id UUID,
    description TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'POSTED',
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE journal_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    journal_entry_id UUID NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
    account_id UUID NOT NULL REFERENCES gl_accounts(id),
    debit NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    credit NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    CHECK (debit >= 0 AND credit >= 0 AND (debit > 0 OR credit > 0))
);

CREATE TABLE student_invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    invoice_no VARCHAR(40) UNIQUE NOT NULL,
    student_id UUID NOT NULL REFERENCES students(id),
    campus_id UUID NOT NULL REFERENCES campuses(id),
    academic_year_id UUID NOT NULL REFERENCES academic_years(id),
    funding_source VARCHAR(20) NOT NULL DEFAULT 'PARENT', -- 'PARENT', 'MINISTRY_GRANT', 'SCHOLARSHIP'
    gross_amount NUMERIC(14,2) NOT NULL,
    discount_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    net_amount NUMERIC(14,2) NOT NULL,
    paid_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    due_date DATE NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'UNPAID', -- 'UNPAID', 'PARTIAL', 'PAID', 'CANCELLED'
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE payment_receipts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    receipt_no VARCHAR(40) UNIQUE NOT NULL,
    invoice_id UUID NOT NULL REFERENCES student_invoices(id),
    student_id UUID NOT NULL REFERENCES students(id),
    amount NUMERIC(14,2) NOT NULL,
    payment_method VARCHAR(30) NOT NULL,       -- 'CASH', 'BANK_TRANSFER', 'CHEQUE', 'ONLINE_GATEWAY', 'MOBILE_WALLET'
    external_reference VARCHAR(150),           -- Bank slip ref or gateway transaction ID
    proof_attachment_url TEXT,
    verification_status VARCHAR(20) NOT NULL DEFAULT 'VERIFIED', -- 'PENDING_VERIFICATION', 'VERIFIED', 'REJECTED'
    received_by UUID REFERENCES users(id),
    paid_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 2.6 HR, Payroll, Transport, Library & Inventory
```sql
CREATE TABLE staff_profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID UNIQUE NOT NULL REFERENCES users(id),
    campus_id UUID NOT NULL REFERENCES campuses(id),
    employee_code VARCHAR(40) UNIQUE NOT NULL,
    designation_en VARCHAR(100) NOT NULL,
    designation_ar VARCHAR(100) NOT NULL,
    civil_service_grade VARCHAR(30),           -- Used for public school salary scales
    basic_salary NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    allowances_json JSONB NOT NULL DEFAULT '{}',
    hire_date DATE NOT NULL
);

CREATE TABLE payroll_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID NOT NULL REFERENCES campuses(id),
    period_month DATE NOT NULL,                -- First day of payroll month
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT', -- 'DRAFT', 'APPROVED', 'PAID', 'EXPORTED_MINISTRY'
    total_gross NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    total_net NUMERIC(14,2) NOT NULL DEFAULT 0.00,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE transport_routes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID NOT NULL REFERENCES campuses(id),
    route_code VARCHAR(30) UNIQUE NOT NULL,
    name_en VARCHAR(150) NOT NULL,
    name_ar VARCHAR(150) NOT NULL,
    vehicle_plate VARCHAR(30),
    driver_user_id UUID REFERENCES users(id),
    stops_json JSONB NOT NULL DEFAULT '[]'
);

CREATE TABLE inventory_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID NOT NULL REFERENCES campuses(id),
    sku VARCHAR(50) UNIQUE NOT NULL,
    item_category VARCHAR(30) NOT NULL,        -- 'UNIFORM', 'TEXTBOOK', 'LIBRARY_BOOK', 'LAB_ASSET'
    isbn VARCHAR(20),
    name_en VARCHAR(255) NOT NULL,
    name_ar VARCHAR(255) NOT NULL,
    quantity_on_hand INT NOT NULL DEFAULT 0,
    unit_price NUMERIC(12,2) NOT NULL DEFAULT 0.00
);

CREATE TABLE outbox_sync_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    origin_node_id VARCHAR(64) NOT NULL,
    entity_table VARCHAR(100) NOT NULL,
    entity_id UUID NOT NULL,
    operation VARCHAR(10) NOT NULL,            -- 'INSERT', 'UPDATE', 'DELETE'
    payload JSONB NOT NULL,
    synced_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```
