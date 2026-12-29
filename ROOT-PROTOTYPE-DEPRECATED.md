# Deprecated Root Vite Prototype Notice (`SCH-MED-015`)

The root-level `src/`, `index.html`, `vite.config.ts`, and root `package.json` belong to an **unused early prototype** and are **NOT** deployed in production.

- **Live Production Web Application:** `/opt/school-erp/frontend/` (Next.js App Router, served via `school-erp-web.service`)
- **Live Production API:** `/opt/school-erp/backend/` (FastAPI + Celery, served via `school-erp-api.service` / `school-erp-worker.service`)
- **Preserved Utilities:** Root `src/utils/*.test.ts` remain intact solely so legacy release-gate checks continue to pass without breaking scripts.

Do **not** add new production features under root `src/`. After migrating any remaining utility tests into `frontend/`, root `src/`, `dist/`, and root `node_modules/` can be archived/removed in a dedicated cleanup PR (~223 MB savings).
