# Frontend Pre-Launch Verification & Smoke Checklist

## 1. Automated Type & Production Build Verification

Run inside `frontend/` before every staging or production release:

```bash
npm ci
npx next typegen && npx tsc --noEmit && npm run build
# or via package.json shorthand:
npm run verify
```

## 2. Bilingual RTL/LTR Route Smoke Suite

Run against a staging or local build:

```bash
BASE_URL=http://localhost:3000 npm run test:smoke
```

| Route | Role / Access | RTL (`dir="rtl"`) & LTR (`dir="ltr"`) Check | Key Functional Assertion |
| --- | --- | --- | --- |
| `/` | Public | Instant toggle updates `<html dir>` & Arabic typography | White-label logo, colors (`--brand-primary`), announcements |
| `/apply` | Public | Form labels, validation errors, and submit CTA flip cleanly | Submits `POST /api/v1/public/admissions` |
| `/login` | Public | Tenant branding + password inputs align properly | Issues JWT & redirects by role |
| `/dashboard` | School Admin / Staff | Finance, Budget-vs-Actual (YER/USD @ 530), Equity & Comms tabs | Zero horizontal overflow; tabular numerals & `dir="ltr"` amounts |
| `/portal` | Parent & Student | Attendance, homework, report card PDF & bank-transfer proof upload | Receipt stays `PENDING_VERIFICATION` until bursar approval |
| `/super-admin` | Platform Admin | Tenant provisioning, backups & migrations overview | Cross-tenant isolation & backup status badges |

## 3. Security & Media Hardening Checks

- Verify `/media/` files are served with `X-Content-Type-Options: nosniff` and `Content-Disposition: attachment` for uploaded receipts.
- Confirm zero hardcoded API keys or tenant credentials in client bundles (`grep -R "sk_\|AKIA" .next/static`).
- Confirm `Accept-Language` and `Idempotency-Key` (UUIDv4) headers are attached on financial write requests.
