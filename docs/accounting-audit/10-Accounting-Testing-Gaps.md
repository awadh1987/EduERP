# 10 — Accounting Testing Gaps / فجوات الاختبار المحاسبي

## 1. Current Test Estate (finance-relevant)

| Test file | Tests | Style | What it really proves |
|---|---:|---|---|
| `backend/tests/test_accounting_remediation.py` (900 lines) | ~18 | `unittest` + `AsyncMock`/`MagicMock`, dependency shims for FastAPI/SQLAlchemy, regex scans of source/migrations | Pure functions (balance validation, depreciation, 3-way match, disposal calc); that SQL strings **contain** expected fragments; mocked call sequences |
| `backend/tests/test_release_contracts.py` | ~16 | Static/pure | Balanced-journal validator, FX positivity, HMAC replay window, RBAC wildcard matching |
| `backend/tests/test_phase_e10_3_payment_gateways.py` | ~11 | Mocks | GL line builders return balanced lines; idempotency on mocked sessions |
| `backend/tests/test_phase_e8_2_approval_wiring_and_sla.py` | ~7 | Mocks | Approval execution returns `gl_balanced=True` (it does not assert that a journal was posted) |
| `backend/tests/test_edge_sync_chaos.py` | 4 | In-memory ledger simulator (`InMemoryTenantLedger`) | Simulator behavior, not the real sync router SQL |
| `backend/tests/test_phase_c3_signoff_and_edge_receipts.py` | 5 | Static | Receipt prefix validation, document presence |
| `frontend/tests/smoke.spec.ts` | 6 routes | Playwright | Routes render without console errors; **no finance interaction** |

**Execution result during audit:** `python -B -m unittest tests.test_accounting_remediation tests.test_release_contracts tests.test_phase_e10_3_payment_gateways tests.test_phase_e8_2_approval_wiring_and_sla tests.test_edge_sync_chaos` ran **55 tests, all OK** (0.32 s), with no database involved.

## 2. Defects That Pass the Current Suite

| Finding | Why tests miss it |
|---|---|
| ACC-C01 reversal double-count | Tests assert the SQL contains `status = 'POSTED'` and use mocked rows; no post→reverse→report scenario |
| ACC-C02 payouts debit 2100 | Test asserts lines are balanced and liability equals `PAYROLL_LIABILITY_GL_ACCOUNT`, so the wrong constant is self-confirming |
| ACC-C03 approvals don't post | Test checks `result["gl_balanced"] is True`; never checks `journal_entries` |
| ACC-C04 revenue timing | No test on recognition schedule |
| ACC-C06 webhook on VOIDED invoice / FX 1.0 | Mocks return an ISSUED invoice; no FX assertion on `base_currency_amount` |
| ACC-H04 equity endpoint CHECK violation | No DB; CHECK constraints never evaluated |
| ACC-H07 header accounts postable | Unit test mocks `allow_posting=False` row; real seed order never exercised |
| ACC-H14 budget ANNUAL CHECK failure | No DB |
| ACC-H05 closing entry pollutes P&L | No multi-step closing scenario |
| ACC-M06 FX rounding imbalance | DB trigger never runs |

## 3. Coverage Gap Matrix

| Area | Unit (pure) | Service with real DB | API contract (HTTP) | UI E2E | Gap severity |
|---|---|---|---|---|---|
| Balanced posting & triggers | Yes | **No** | No | — | HIGH |
| Immutability triggers | Static only | **No** | No | — | HIGH |
| Reversal & reporting | No | **No** | No | No | CRITICAL |
| Invoice lifecycle (draft/issue/pay/void) | Partial | **No** | No | No | HIGH |
| Installments & batch billing | No | **No** | No | No | HIGH |
| Discounts/scholarships | No | **No** | No | No | MEDIUM |
| Receipts & bank verification SoD | Partial | **No** | No | No | HIGH |
| Gateway webhooks (status, FX, idempotency) | Partial | **No** | Partial (HMAC) | — | CRITICAL |
| Payroll accrual/disbursement accounts | Partial | **No** | No | No | CRITICAL |
| AP 3-way match / duplicates | Pure only | **No** | No | — | HIGH |
| Fixed assets depreciation/disposal | Pure only | **No** | No | — | MEDIUM |
| Fiscal period lock / year-end | Mocked | **No** | No | — | HIGH |
| FX conversion & revaluation | Pure only | **No** | No | — | HIGH |
| Budget vs actual | Mocked | **No** | No | No | MEDIUM |
| Campus ABAC on reports | Pure (assert fn) | **No** | **No** | — | HIGH |
| Approval engine → GL | Mocked | **No** | No | No | CRITICAL |
| Concurrency (parallel receipts on one invoice) | No | **No** | No | — | HIGH |
| Migration up/down on clean DB + seed | No | **No** | — | — | HIGH |
| Financial reports UI | — | — | — | **No** | HIGH |

## 4. Required Test Suites

### 4.1 PostgreSQL integration harness (P0)
- Ephemeral PostgreSQL (testcontainers or CI service). Run `alembic -c alembic_tenant.ini upgrade head`, then `seed_tenant_database`, then the tests. Never against production.
- Fixtures: campus, academic year with fiscal periods, students and guardians, CoA.

### 4.2 Golden accounting scenarios (P0)
| # | Scenario | Assertions |
|---|---|---|
| 1 | Issue invoice 1,000 with 10% scholarship, then void | TB nets to **zero** for 1200/4100/5100 (catches C01) |
| 2 | Post JE in period P1, lock P1, reverse in P2 | P1 TB unchanged after reversal |
| 3 | Payroll accrue, then disburse via **both** routes | 2150 returns to zero; 2100 untouched (catches C02) |
| 4 | Approval engine MANUAL_JOURNAL final approval | `journal_entries` row exists with lines (catches C03) |
| 5 | Annual tuition 12,000 billed in September | Revenue recognized 1,200/month (after IFRS 15 fix) |
| 6 | Webhook payment on VOIDED invoice | Rejected or routed to unapplied cash (catches C06) |
| 7 | USD 100 receipt at 530 | `base_currency_amount = 53,000` on lines (catches C06 FX) |
| 8 | Post to header account 1000 on a freshly seeded tenant | Rejected (catches H07) |
| 9 | Equity contribution | 201 Created and DR bank / CR 3100 (catches H04) |
| 10 | Budget line ANNUAL in USD | Persists with converted base (catches H14) |
| 11 | Year-end close, then IS for the closed year | Shows actual revenue/expense, not zero (catches H05) |
| 12 | Multi-line USD journal with uneven split | Posts with rounding line (M06) |
| 13 | Same vendor_invoice_ref twice | Second rejected (H09) |
| 14 | Campus-restricted user calls TB without campus_id | 403 or filtered (H08) |
| 15 | 20 concurrent receipts on one invoice | `paid_amount ≤ net_amount`; no duplicate GL |

### 4.3 Property-based tests (P1)
- Hypothesis-generated journals: any accepted entry has `Σdebit = Σcredit` in both currencies; TB always balances; reversal of reversal restores the original.

### 4.4 Contract tests (P1)
- OpenAPI schema snapshot for finance endpoints. Decimal-as-string money fields.

### 4.5 UI E2E (P1)
- Playwright flows: create fee structure, generate installments, batch invoices, collect cash receipt, verify bank transfer, view TB/IS/BS, drill to JE, void with approval, close period.

### 4.6 Migration tests (P1)
- Upgrade from empty DB to head, then seed, then assert header accounts non-postable, all CHECK enums match application literals (an automated scan comparing Pydantic `Literal` values to DB CHECKs would have caught H04/H14).

## 5. CI Quality Gates (recommended)

| Gate | Threshold |
|---|---|
| Golden accounting scenarios | 100% pass, blocking |
| Finance service line coverage (DB-backed) | ≥ 85% for `gl_service.py`, `finance/router.py`, `subledgers_router.py`, `payments/service.py` (GL paths) |
| Enum/CHECK drift scanner | Zero mismatches |
| TB balanced after full suite | Blocking |
| Playwright finance E2E | Blocking on `main` |
