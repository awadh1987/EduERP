# Repository Packaging, Workspace Separation & Pre-Staging Cleanup Guide

This guide documents how `school-erp-saas` separates its **production deployable stack** (`backend/`, `frontend/`, `deploy/`) from the **AI Studio interactive preview shell** (`src/`, `public/assets/aistudio/`), and provides the repeatable pre-staging cleanup and secret-hygiene checklist.

---

## 1. Repository Boundary Map

| Directory / File | Target Environment | Included in Docker / Staging Build? | Notes |
| --- | --- | --- | --- |
| `backend/` | **Production API & Celery Workers** | Yes (`backend/Dockerfile`) | FastAPI, SQLAlchemy 2.0 Async, PgBouncer transaction mode (`statement_cache_size=0`), Alembic control & tenant migrations, Fleet CLI (`manage.py`). |
| `frontend/` | **Production Web App** | Yes (`frontend/Dockerfile`) | Next.js App Router (RTL Arabic / LTR English), white-label branding, real `/api/v1/auth/login` HttpOnly cookie + Bearer integration, zero demo shortcuts. |
| `deploy/` | **Production Infrastructure** | Yes (`docker-compose.prod.yml`) | PostgreSQL 16, PgBouncer, Redis, Nginx reverse proxy (`default.conf`), release gate script (`verify_release_gates.sh`), safe cleanup script (`cleanup_staging_assets.sh`). |
| `docs/` | **Architecture & Compliance Docs** | Reference only | Accounting Audit reports (`01`–`12`), Requirements Traceability Matrix, ADR Register, Live Release Runbook, this Packaging Guide. |
| `src/` & `index.html` | **AI Studio Vite Preview Shell** | **No** (excluded from production Dockerfiles) | Interactive live preview of the ERP portals and Dev Inspector. Demo role shortcuts are strictly gated behind `isDemoLoginEnabled()` (`NODE_ENV !== 'production'` and `ALLOW_DEMO_LOGIN !== 'false'`). |
| `public/assets/aistudio/` | **Uploaded Design/Spec Reference Copies** | **No** | Contains hash-suffixed / duplicate uploaded reference snapshots (`*__1__<hash>.*`). Safe to prune before staging/production Git tagging. |
| `.tempmediaStorage/` | **Transient Local Media Cache** | **No** | Ephemeral upload cache if generated locally; never commit or ship to staging. |

---

## 2. Cleaning Duplicate Hash-Suffixed Assets & `.tempmediaStorage/`

Always run the cleanup script in **dry-run mode first** to inspect every candidate file before deleting anything:

```bash
# 1. Inspect candidates (default dry-run — modifies nothing)
bash deploy/cleanup_staging_assets.sh --dry-run

# 2. Apply cleanup once reviewed
bash deploy/cleanup_staging_assets.sh --apply
```

### Guarantees
- Only targets hash-suffixed / duplicate uploads in `public/assets/aistudio/` and transient files in `.tempmediaStorage/`.
- **Never** touches `backend/`, `frontend/`, `deploy/`, `docs/`, or `src/` runtime images under `src/assets/images/`.
- Recommended `.gitignore` / `.dockerignore` entries for CI/CD staging archives:
  ```gitignore
  .tempmediaStorage/
  public/assets/aistudio/*__[0-9]*__*.md
  public/assets/aistudio/*__[0-9]*__*.py
  public/assets/aistudio/*__[0-9]*__*.example
  ```

---

## 3. Production Packaging & Build Separation

### Production Backend Image (`backend/Dockerfile`)
- Build context is isolated to `./backend` (`docker compose -f deploy/docker-compose.prod.yml build api worker`).
- Runs as a non-root user (`appuser`), installs Cairo/Pango/Arabic fonts for WeasyPrint, `postgresql-client`, `openssl`, and `boto3`.

### Production Frontend Image (`frontend/Dockerfile`)
- Build context is isolated to `./frontend` (Next.js App Router only — root Vite `src/` files are never copied into the production container).
- `frontend/src/lib/api.ts` sends `credentials: "include"` and `X-Requested-With: school-erp-web` so HttpOnly JWT cookies and CSRF checks work seamlessly behind Nginx.

---

## 4. Pre-Staging DevSecOps Verification Checklist

Before promoting a release tag to staging or production, confirm every P0 gate passes:

1. **Environment & Secret Hygiene (`backend/.env`):**
   - `APP_ENV=production`
   - `ALLOW_DEMO_LOGIN=false`
   - `COOKIE_SECURE=true`
   - `JWT_SECRET_KEY` (>= 32 random chars, no `CHANGE_ME*` prefix)
   - `TENANT_DB_ENCRYPTION_KEY` (>= 32 random chars, no `CHANGE_ME*` prefix)
   - `PLATFORM_ADMIN_API_KEY` (>= 24 random chars, no `CHANGE_ME*` prefix)
   - `PAYMENT_WEBHOOK_SECRET` (>= 24 random chars, no `CHANGE_ME*` prefix)
   - `CORS_ALLOWED_ORIGINS` set to explicit HTTPS origins (no `*` wildcard)
   - FastAPI lifespan startup automatically calls `validate_production_secrets()` and fails fast if any item above is missing or weak.

2. **Authentication, RBAC & Cookie Security:**
   - `POST /api/v1/auth/login` and `/refresh` set `HttpOnly`, `SameSite=Lax`, and `Secure` (HTTPS/production) cookies (`erp_access_token`, `erp_refresh_token`); `POST /api/v1/auth/logout` revokes tokens in Redis and clears cookies.
   - Cookie-authenticated mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) enforce same-origin / `X-Requested-With` CSRF validation.
   - Protected tenant endpoints—including backups (`/api/v1/system/backups/*`), branding mutations (`PUT /api/v1/branding`, `POST /api/v1/branding/assets/*`), and CMS mutations/media (`PUT /api/v1/cms/landing-page`, `GET/POST /api/v1/cms/media*`)—enforce `require_permission(...)`, extension allowlists, and `.resolve().is_relative_to(...)` path confinement.

3. **Nginx Transport & `/media/` Hardening (`deploy/nginx/default.conf`):**
   - Explicit `location ~* ^/media/.*\.(php|phtml|pl|py|jsp|asp|aspx|sh|bash|cgi|exe|html|htm|xhtml|js|mjs|cjs)$ { return 403; }` blocks script execution.
   - `autoindex off;`, `X-Content-Type-Options "nosniff"`, sandboxed `Content-Security-Policy`, `Strict-Transport-Security`, `Referrer-Policy`, `Permissions-Policy`, and `server_tokens off;` are all active.

4. **Automated Test & Build Gates:**
   - Backend unit & P0 hardening tests: `python3 -m unittest discover -s backend/tests -v`
   - Frontend TypeScript unit tests: `npx tsx --test src/utils/*.test.ts`
   - Typecheck & production bundle: `npm run lint` (`tsc --noEmit`) & `npm run build`
   - Staging release gate script: `bash deploy/verify_release_gates.sh`
