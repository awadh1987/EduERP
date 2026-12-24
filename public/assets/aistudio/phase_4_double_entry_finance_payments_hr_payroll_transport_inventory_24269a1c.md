# Phase 4: Double-Entry Finance, Payments, HR/Payroll, Transport & Inventory

## Objective
Implement the double-entry General Ledger (GL) billing engine supporting both **Private** (tuition/installments/sibling discounts) and **Public** (ministry grants/free textbook loans) school modes, idempotent payment collection, HR/payroll runs, transport boarding logs, and inventory/library management.

## Target Files in Monorepo
- `backend/app/modules/finance/router.py`
- `backend/app/modules/finance/gl_service.py`
- `backend/app/modules/hr/router.py`
- `backend/app/modules/operations/router.py`

## 1. Finance & Double-Entry GL (`backend/app/modules/finance/router.py`)
- `POST /api/v1/finance/invoices/generate-batch` — Generates installment schedules per campus/year/grade with automatic sibling discounts and `PARENT` vs. `MINISTRY_GRANT` funding sources. Auto-posts balanced journal entries (`DR 1200 Accounts Receivable` / `CR 4100 Tuition Revenue` or `4200 Ministry Grant Revenue`).
- `POST /api/v1/finance/receipts` — Idempotent receipt recording for `CASH`, `BANK_TRANSFER`, `CHEQUE`, `ONLINE_GATEWAY`, `MOBILE_WALLET`. `BANK_TRANSFER` and `CHEQUE` enter `PENDING_VERIFICATION` queue; instant methods post directly to GL (`DR 1101 Cash & Bank` / `CR 1200 AR`).
- `PATCH /api/v1/finance/receipts/{receipt_id}/verify` — Accountant approves/rejects bank transfer slips and posts GL entries on approval.
- `POST /api/v1/finance/webhooks/{gateway}` — HMAC-SHA256 verified, idempotent payment gateway webhook handler.
- `GET /api/v1/finance/receipts/{receipt_id}/pdf?lang=ar|en` — Bilingual fee receipt PDF.
- `GET /api/v1/finance/reports/trial-balance` — Verifies `total_debit == total_credit`.
- `GET /api/v1/finance/reports/income-statement` — Computes Revenue, Expenses, and Net Income.

## 2. HR & Payroll (`backend/app/modules/hr/router.py`)
- `POST /api/v1/hr/staff` — Creates staff profile with `employment_type`, `grade_scale`, and `base_salary`.
- `POST /api/v1/hr/leaves` — Submits leave requests (`ANNUAL`, `SICK`, `EMERGENCY`, `MATERNITY`).
- `POST /api/v1/hr/payroll/run` — Calculates monthly gross, deductions, and net payroll; posts balanced GL entry (`DR 5100 Salaries & Wages Expense` / `CR 2100 Payroll Liabilities`). Supports `export_civil_service_sheet: true` for public school Ministry HR exports.

## 3. Operations (`backend/app/modules/operations/router.py`)
- `POST /api/v1/transport/routes` — Registers bus routes and vehicle plates.
- `POST /api/v1/transport/boarding-events` — Logs `BOARD`/`ALIGHT` events via `QR_SCAN`, `RFID`, or `MANUAL`.
- `POST /api/v1/inventory/items` — Manages `UNIFORM`, `TEXTBOOK`, `LIBRARY_BOOK`, and `LAB_ASSET` items.
- `POST /api/v1/inventory/transactions` — Handles `STOCK_IN`, `LOAN`, `RETURN`, and `SALE` with negative-stock prevention and `low_stock_alert` flags.

## Verification Checklist
- [ ] Every invoice, verified receipt, and payroll run produces a balanced journal entry (`SUM(debit) == SUM(credit)`).
- [ ] Replaying a payment gateway webhook with the same `event_id` returns `duplicate_ignored`.
- [ ] `GET /api/v1/finance/reports/trial-balance` returns `balanced: true`.