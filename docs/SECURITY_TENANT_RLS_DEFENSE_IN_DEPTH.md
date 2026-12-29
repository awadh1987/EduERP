# Tenant Isolation & Optional PostgreSQL RLS Defense-in-Depth (`SCH-LOW-001`)

## Current Isolation Architecture (Primary Control)
EduCloud ERP uses **Database-per-Tenant isolation** (`erp_control_plane` + isolated `tenant_<slug>` PostgreSQL databases with dedicated DB roles and Fernet-encrypted credentials). Cross-tenant isolation is therefore enforced structurally at the database connection boundary.

## Optional Intra-Tenant Campus/Role RLS Policy Template
Because each tenant DB currently contains 0 Row-Level Security (RLS) policies, organizations requiring extra defense-in-depth for **intra-tenant campus isolation** (`campus_id`) alongside application-layer `assert_campus_access()` checks can enable PostgreSQL RLS per table during a planned migration window:

```sql
-- 1. Ensure application sets session context inside each transaction:
--    SET LOCAL app.current_campus_ids = 'uuid1,uuid2';
--    SET LOCAL app.has_all_campus_access = 'false';

-- 2. Enable RLS on a campus-scoped table (example: students):
ALTER TABLE students ENABLE ROW LEVEL SECURITY;

CREATE POLICY students_campus_isolation ON students
    USING (
        current_setting('app.has_all_campus_access', true) = 'true'
        OR campus_id = ANY(
            string_to_array(COALESCE(current_setting('app.current_campus_ids', true), ''), ',')::uuid[]
        )
    );
```

## Rollout Caveats
- Always test with `BYPASSRLS` disabled for runtime app roles while keeping `alembic` migration/admin roles privileged.
- Audit Celery worker/background jobs and reporting views so they explicitly set `app.has_all_campus_access = 'true'` within trusted system transactions.
- Ensure PgBouncer runs in `transaction` pool mode so `SET LOCAL` automatically clears between transactions.
