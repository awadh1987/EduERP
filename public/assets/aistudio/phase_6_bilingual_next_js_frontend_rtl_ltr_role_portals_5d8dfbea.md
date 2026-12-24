# Phase 6: Bilingual Next.js Frontend (RTL/LTR) & Role Portals

## Objective
Build the **Next.js App Router + TypeScript + Tailwind CSS** web frontend featuring instant Arabic (`dir="rtl"`) / English (`dir="ltr"`) switching, per-school white-label CSS theme variables, and dedicated portals for Public Admissions, School Staff, Parents/Students, and Platform Super Admin.

## Target Files in Monorepo
- `frontend/src/app/layout.tsx`
- `frontend/src/app/page.tsx`
- `frontend/src/app/apply/page.tsx`
- `frontend/src/app/login/page.tsx`
- `frontend/src/app/dashboard/page.tsx`
- `frontend/src/app/portal/page.tsx`
- `frontend/src/app/super-admin/page.tsx`
- `frontend/src/components/public/SchoolLandingPage.tsx`
- `frontend/src/components/super-admin/SuperAdminDashboard.tsx`

## 1. Theme & Localization Architecture (`layout.tsx`)
- Reads `locale` cookie (`ar` default -> `dir="rtl"`, `en` -> `dir="ltr"`).
- Injects per-school CSS custom properties on `<html>`:
  - `--brand-primary`
  - `--brand-secondary`
  - `--brand-accent`
- Respects `hidePlatformBranding` flag for white-label tenants.
- Uses Tailwind logical properties (`ms-*`, `me-*`, `ps-*`, `pe-*`, `text-start`).

## 2. Public & Role-Based Routes
| Route | Component / Purpose |
| :--- | :--- |
| `/` | Renders `SchoolLandingPage` with instant Arabic/English toggle and Admissions/Login CTAs |
| `/apply` | Bilingual online admission form posting to `POST /api/v1/public/admissions` with `Idempotency-Key` |
| `/login` | Identifier/password login storing JWT access token and redirecting to `/dashboard` |
| `/dashboard` | School Admin & Staff workspace tabs: Admissions, Students, Attendance, Timetable, Gradebook, Finance & Receipts, HR & Payroll, Transport, Library & Inventory, Branding & CMS, Backups |
| `/portal` | Parent & Student Portal: attendance/homework summary, bilingual report card PDF link, and bank-transfer receipt proof upload |
| `/super-admin` | Powered by `SuperAdminDashboard` for tenant registry, status toggles, and fleet-wide Alembic migrations |

## Verification Checklist
- [ ] Toggling Arabic/English flips `document.documentElement.dir` between `rtl` and `ltr` immediately.
- [ ] CSS theme variables (`--brand-primary`, `--brand-secondary`, `--brand-accent`) apply across header, buttons, and hero sections.
- [ ] `npm run build` / `tsc --noEmit` completes with zero TypeScript errors.