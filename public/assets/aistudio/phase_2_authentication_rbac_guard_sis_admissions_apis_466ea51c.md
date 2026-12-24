# Phase 2: Authentication, RBAC Guard & SIS / Admissions APIs

## Objective
Implement JWT authentication, wildcard RBAC + campus-scoped ABAC guards, PostgreSQL audit session tagging (`SET LOCAL app.current_user_id`), and the complete Admissions-to-Enrollment Student Information System (SIS).

## Target Files in Monorepo
- `backend/app/core/security.py`
- `backend/app/modules/auth/router.py`
- `backend/app/modules/sis/router.py`

## 1. Security & RBAC Guard (`backend/app/core/security.py`)
- **JWT Claims:**
  - `sub`: `user_id`
  - `tid`: `tenant_id`
  - `cid` / `campus_ids`: Allowed campus UUIDs
  - `roles`: List of role codes (e.g., `SUPER_ADMIN`, `PRINCIPAL`, `ACCOUNTANT`, `TEACHER`, `PARENT`, `STUDENT`)
  - `permissions`: Permission strings supporting wildcards (`sis.*`, `*`)
  - `locale`: `ar` or `en`
- **Audit Context:** `get_current_auth` executes `SELECT set_config('app.current_user_id', :uid, true)` on the tenant `AsyncSession` so PostgreSQL `audit_logs` triggers record the acting user automatically.
- **Tenant Validation:** Rejects requests if JWT `tid` mismatches the `X-Tenant-ID` header.

## 2. Authentication Router (`backend/app/modules/auth/router.py`)
- `POST /api/v1/auth/login` — Authenticates via `username`, `email`, or E.164 `phone`; returns access token, refresh token, `locale`, and `roles`.
- `POST /api/v1/auth/refresh` — Issues fresh access/refresh token pair.
- `POST /api/v1/auth/password-reset` — Updates bcrypt password hash.
- `GET /api/v1/auth/me` — Returns bilingual profile, roles, and campus scopes.

## 3. SIS & Admissions Router (`backend/app/modules/sis/router.py`)
- `POST /api/v1/public/admissions` — Public bilingual admission form intake (supports `Idempotency-Key` and `public_zoning_code` for public school catchment rules).
- `PATCH /api/v1/admissions/applications/{application_id}/verify-docs` — Updates `documents_checklist` and advances pipeline status (`DOC_REVIEW`, `EXAM`, `ACCEPTED`, `REJECTED`).
- `POST /api/v1/admissions/applications/{application_id}/enroll` — Atomic conversion:
  1. Creates `guardians` record.
  2. Creates `students` record with unique `admission_no` and `qr_badge_token`.
  3. Links `student_guardians`.
  4. Creates `student_enrollments`.
  5. Generates initial `student_invoices` (`PARENT` or `MINISTRY_GRANT`).
  6. Marks application `ENROLLED`.
- `POST /api/v1/students/{student_id}/transfer-certificate` — Issues Transfer Certificate (`TC-*`), sets student & enrollment status to `TRANSFERRED`, and writes an audit record.
- `GET /api/v1/students` — Multi-campus searchable student directory (`campus_id`, `q`, `limit`, `offset`).

## Verification Checklist
- [ ] Login returns valid JWT containing `tid`, `cid`, `roles`, and `locale`.
- [ ] `require_permission("sis.*")` allows `sis.admissions.review` and denies unrelated permissions with `403`.
- [ ] Enrolling an applicant creates guardian, student, enrollment, and optional initial invoice in a single transaction.