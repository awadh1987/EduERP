# 08 — Security & Internal Control Audit / تدقيق الأمن والرقابة الداخلية

## 1. Access Control Model

| Element | Implementation | Evidence | Assessment |
|---|---|---|---|
| Authentication | JWT (Bearer or HttpOnly cookie), revocation | `backend/app/core/security.py` L223+, L487 | IMPLEMENTED |
| Permission check | `require_permission(code)` dependency with wildcard matching (`*`, `prefix.*`) | `security.py` L181–204, L545–558 | IMPLEMENTED |
| Campus ABAC | `assert_campus_access(user, campus_id)` | `security.py` L207–217 | IMPLEMENTED BUT DEFECTIVE: only invoked when `campus_id` is supplied (ACC-H08) |
| Tenant isolation | Database per tenant, resolved by host/slug | `core/tenancy.py` L236–330 | IMPLEMENTED |
| Audit actor binding | `set_config('app.current_user_id', …, true)` | `security.py` L363–377 | IMPLEMENTED (transaction-scoped; L05 NOT VERIFIED) |

## 2. Finance Roles (as seeded, `backend/seed_tenant.py` `DEFAULT_ROLES_AND_PERMISSIONS`)

| Role | Finance permissions | Observation |
|---|---|---|
| SUPER_ADMIN | `*` | Expected |
| FINANCE_MANAGER | `finance.*`, `reports.finance.*` | Expected |
| ACCOUNTANT | `finance.invoices.*`, `finance.receipts.*`, `finance.gl.*`, `finance.scholarships.*`, `finance.ap.*`, `finance.assets.*`, `finance.periods.*`, `finance.approvals.*` | **Over-privileged (ACC-M12):** one role can bill, collect, post or reverse journals, run depreciation, lock periods, run year-end close, and approve (only person-level maker ≠ checker prevents self-approval) |
| PRINCIPAL | `finance.approvals.*` + read | Can approve; acceptable |
| PARENT | `portal.receipts.upload` | Ownership verified (`finance/router.py` L1702–1722; `subledgers_router.py` L638–660) |
| (none) | Cashier role | **Missing.** Cash collection, verification and GL posting are not separable by role |

## 3. Segregation of Duties (SoD) Matrix

| Conflict pair | Enforced? | Evidence |
|---|---|---|
| Bank-transfer submitter vs verifier | Yes | `finance/router.py` L1879–1883 |
| AP bill creator vs payer | Yes | `subledgers_router.py` L1123–1127 |
| Payroll generator vs GL poster | Yes | `hr/router.py` L795–799 |
| Approval requester vs reviewer | Yes (app + DB CHECK) | `core/state_machines.py` L216–242; mig0004 `chk_approval_maker_checker` |
| Manual journal preparer vs poster | **No** | `subledgers_router.py` L310 (ACC-C05) |
| Journal poster vs reverser | **No** | L347 |
| Cash collector vs receipt verifier (cash) | **No.** Cash is auto-VERIFIED by the collector | `finance/router.py` L1573–1574 |
| PO creator vs PO approver | **No** (`approved_by` never set; DB CHECK exists but unused) | mig0004 L357 |
| Vendor master maintainer vs payer | **No** | — |
| Period closer vs poster | **No** (same `finance.periods.*` + `finance.gl.*` in ACCOUNTANT) | — |
| Fee-structure / discount setter vs biller | **No** | `finance/router.py` L455, L691 |
| Budget preparer vs approver | **No** | `finance/router.py` L2599 |
| Payroll payout disbursement vs payroll approval | Partial (requires APPROVED run; disburser can be the approver) | `payments/service.py` L2165–2177 |

## 4. Approval Controls

| Control | Status | Evidence / Gap |
|---|---|---|
| Legacy finance maker-checker (`approval_requests`) for invoice void | IMPLEMENTED BUT DEFECTIVE | Works for `approval_requests`, but the alternative `approval_instances` path accepts `entity_type='RECEIPT_VOID'` for invoices and compares maker with the current user instead of the approver; approvals are not consumed (ACC-M08) |
| Enterprise approval engine with amount thresholds (`PRIV_FEE_DISCOUNT` >10%/25%, refunds >50k/100k, `PRIV_MANUAL_JOURNAL` >100k) | IMPLEMENTED BUT DEFECTIVE | `approvals/seed_workflows.py` L31–170. **Not enforced** on direct endpoints, and **execution posts nothing** (ACC-C03) |
| Manual JE approval | MISSING | ACC-C05 |
| Journal reversal approval | MISSING | `JOURNAL_REVERSAL` request type exists in `ApprovalRequestCreate` but `reverse_posted_journal` does not require it |
| Period reopen approval | MISSING | No reopen endpoint at all |
| Write-off / refund approval | MISSING | Features absent |
| Financial limits per user | MISSING | — |

## 5. Data Integrity & Immutability Controls

| Control | Status | Evidence |
|---|---|---|
| DR = CR in app | IMPLEMENTED | `gl_service.py` L159–199 |
| DR = CR in DB (txn and base), at least 2 lines, no header accounts | IMPLEMENTED | mig0004 L120–181 (deferred constraint trigger) |
| Header-account protection effective on new tenants | DEFECTIVE | ACC-H07 |
| Posted JE immutable (UPDATE/DELETE blocked) | IMPLEMENTED | mig0004 L183–245 |
| Journal lines FK `ON DELETE RESTRICT` | IMPLEMENTED | mig0004 L105–113 |
| Audit log append-only | IMPLEMENTED | mig0001 `trg_audit_logs_immutable` |
| Row audit on finance tables | IMPLEMENTED | mig0001, mig0003, mig0004 trigger loops (invoices, receipts, JE, JL, CoA, payroll, fee structures, periods, AP, FA, FX, budgets, equity) |
| Row audit on `student_wallets`, `canteen_pos_transactions`, `library_fines`, `scholarships_and_grants`, `fee_installment_schedules`, `payroll_disbursement_batches` | **MISSING** | Not in trigger arrays |
| Invoice overpayment bound | IMPLEMENTED | mig0004 `chk_student_invoices_paid_bounds` |
| Reversal cannot alter locked periods | DEFECTIVE | ACC-C01 |
| Duplicate prevention (idempotency) | IMPLEMENTED | UNIQUE keys on invoices, receipts, AP payments, payroll batches, webhook events |
| Duplicate vendor bill prevention | MISSING | ACC-H09 |
| Hard deletes of financial master data | PRESENT (risk) | `DELETE` on `fee_structures`, `budget_lines`, `shareholders_equity` (`finance/router.py` L2695, L2741, L2857) |

## 6. Application Security Observations (finance-relevant)

| Area | Status | Notes |
|---|---|---|
| Webhook authenticity | IMPLEMENTED | HMAC-SHA256 + timestamp window (`finance/router.py` L77–128); per-adapter verification in `payments/adapters/*` |
| Webhook secret scope | PARTIAL | Legacy finance webhook uses a single global `PAYMENT_WEBHOOK_SECRET` env for all tenants (L1997). Tenant gateways use per-tenant vault |
| Credential encryption | IMPLEMENTED | Fernet vault for gateway credentials and staff payout accounts (`payments/service.py` L97–135) |
| File-upload hardening (bank proofs) | IMPLEMENTED | Extension allowlist, 10 MB cap, confinement (`finance/router.py` L1725+) |
| SQL injection | Low risk | Parameterized `text()`. Dynamic `SET` clauses in PATCH endpoints build column names from Pydantic field names only (`finance/router.py` L2671, L2728) |
| CSV/formula injection on WPS exports | IMPLEMENTED | `neutralize_csv_cell` (`payments/service.py` L185) |
| Error leakage | LOW | Non-UUID AP idempotency key gives 500 (ACC-L01) |

## 7. Control Deficiency Summary

| ID | Deficiency | Type | Severity |
|---|---|---|---|
| ACC-C03 | Approvals do not execute financial postings | Design + operating | CRITICAL |
| ACC-C05 | No maker-checker on manual journals or reversals | Design | CRITICAL |
| ACC-C07 | No bank reconciliation (detective control) | Design | CRITICAL |
| ACC-H08 | Campus ABAC bypass | Operating | HIGH |
| ACC-H09 | No duplicate-bill control | Design | HIGH |
| ACC-H07 | Header accounts postable | Operating | HIGH |
| ACC-M12 | ACCOUNTANT role toxic combination | Design | MEDIUM |
| ACC-M08 | Weak void-approval linkage | Design | MEDIUM |
| — | No cashier role / till close | Design | MEDIUM |
| — | Missing row audit on wallets, fines, scholarships, installments, payout batches | Design | MEDIUM |
| — | Hard deletes of fee structures, budgets, shareholders | Design | MEDIUM |

## 8. Recommendations

1. Introduce journal lifecycle DRAFT → SUBMITTED → APPROVED → POSTED with threshold-based routing through the (fixed) approval engine. Apply the same to reversals.
2. Fix `execute_approved_entity_db` to post via `post_journal_entry` and update target documents atomically, and store `journal_entry_id` on approval instances.
3. Add `is_control_account` to `gl_accounts` and reject manual lines on control accounts.
4. Split roles: CASHIER (collect only), AR_ACCOUNTANT, AP_ACCOUNTANT, GL_ACCOUNTANT (draft JEs), FINANCE_MANAGER (approve, close periods), AUDITOR (read-only all).
5. Default campus scoping on every list and report. Consolidated views require `finance.reports.consolidated`.
6. Replace hard deletes with deactivate/version. Extend row-audit triggers to all monetary tables.
7. Add cashier sessions with opening float, collections, closing count and variance posting.
