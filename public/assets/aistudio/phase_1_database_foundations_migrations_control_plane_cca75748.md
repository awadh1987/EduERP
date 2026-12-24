# Phase 1: Database Foundations, Migrations & Control Plane

## Objective
Establish the isolated **Database-per-Tenant** foundation with a central Control Plane database (`erp_control_plane`), per-school tenant databases (`tenant_{school_id}`), dual Alembic migration environments, and FastAPI router registration.

## Target Files in Monorepo
- `backend/alembic_control.ini`
- `backend/alembic_tenant.ini`
- `backend/alembic_control/versions/0001_init_control_plane.py`
- `backend/alembic_tenant/versions/0001_init_tenant_schema.py`
- `backend/app/main.py`

## 1. Alembic Configuration Files

### `backend/alembic_control.ini`
```ini
[alembic]
script_location = alembic_control
prepend_sys_path = .
version_path_separator = os

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console

[logger_sqlalchemy]
level = WARN
handlers = console
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers = console
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
```

### `backend/alembic_tenant.ini`
```ini
[alembic]
script_location = alembic_tenant
prepend_sys_path = .
version_path_separator = os

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console

[logger_sqlalchemy]
level = WARN
handlers = console
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers = console
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
```

## 2. Control Plane Schema (`erp_control_plane`)
Revision: `0001_init_control_plane`

### Core Tables
1. **`tenants`**: Stores `slug`, `custom_domain`, `name_en`, `name_ar`, `institution_type` (`K12`, `COLLEGE`, `MULTI_CAMPUS`), `institution_sector` (`PRIVATE`, `PUBLIC`), `deployment_mode` (`CLOUD`, `SELF_HOSTED`, `HYBRID_EDGE`), encrypted DB connection fields (`db_host`, `db_port`, `db_name`, `db_user`, `db_password_encrypted`, `db_ssl_mode`), `status` (`PROVISIONING`, `ACTIVE`, `SUSPENDED`), `enabled_modules` JSONB, `branding_config` JSONB, `hide_platform_branding`, `storage_quota_mb`, `default_locale`, `timezone`, `currency_code`, and `schema_version`.
2. **`tenant_subscriptions`**: Plan code, `max_students`, `max_campuses`, `valid_until`, `billing_status`.
3. **`global_user_directory`**: SSO/lookup mapping (`identifier`, `tenant_id`, `role_summary`).
4. **`platform_users`**: Central super-admin accounts.
5. **`edge_sync_nodes`**: Registered local campus edge servers (`node_code`, `sequence_prefix`, `last_pulled_seq`, `last_pushed_seq`, `last_seen_at`).
6. **`platform_audit_logs`**: Immutable control-plane action trail.
7. **`tenant_migrations`**: Fleet migration status log per tenant revision.

## 3. Isolated Tenant Schema (`tenant_{school_id}`)
Revision: `0001_init_tenant_schema`

### Table Groups
- **Core & RBAC:** `campuses`, `users`, `roles`, `role_permissions`, `user_role_assignments`.
- **Admissions & SIS:** `academic_years`, `academic_terms`, `programs_or_grades`, `sections`, `guardians`, `admission_applications`, `students`, `student_guardians`, `student_enrollments`.
- **Academics & LMS:** `subjects_courses`, `timetable_slots`, `exams`, `exam_results`, `lms_activities`.
- **Attendance & Behavior:** `student_attendance`, `behavior_logs`.
- **Double-Entry Finance:** `gl_accounts`, `journal_entries`, `journal_lines`, `student_invoices`, `payment_receipts`.
- **HR, Transport, Inventory & Sync:** `staff_profiles`, `payroll_runs`, `transport_routes`, `transport_boarding_events`, `inventory_items`, `outbox_events`, `processed_sync_events`.
- **CMS, Comms & Audit:** `cms_pages`, `communication_channels`, `notification_outbox`, `audit_logs` (paired with `0002_cms_comms_and_audit.sql`).

## 4. `backend/app/main.py` Router Registration
Register:
- `branding_router` -> `/api/v1/branding`
- `comms_router` -> `/api/v1/communications`
- `super_admin_router` -> `/control/v1`
- `cms_router` -> `/api/v1/cms`
- `school_backup_router` -> `/api/v1/backups`
- `super_admin_backup_router` -> `/control/v1/backups`
- Health endpoint: `GET /healthz`
- Tenant discovery endpoint: `GET /control/v1/tenants/{slug}/resolve`

## Verification Checklist
- [ ] `erp_control_plane` database created and migrated via `alembic -c alembic_control.ini upgrade head`.
- [ ] Isolated test tenant DB created and migrated via `alembic -c alembic_tenant.ini upgrade head`.
- [ ] `backend/app/core/tenancy.py` uses `tenancy_v2.py` (custom domain + `/media/` support).
- [ ] `GET /healthz` returns `{"status": "ok"}`.