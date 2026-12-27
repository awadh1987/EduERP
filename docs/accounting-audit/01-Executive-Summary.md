# 01 — Executive Summary / الملخص التنفيذي

**Engagement:** Independent, read-only Enterprise Accounting & ERP Audit of `/opt/school-erp` (branch `main`, HEAD `fafe1c2`)
**Audit date:** 2026-12-27
**Audit team roles:** ERP & Financial Accounting, Chartered Accountant (IFRS/IAS), GL / AR / AP, Cost Accounting, Financial Reporting, Financial Systems Architecture, DB Integrity, Security/RBAC, QA
**Method:** Every workflow traced `Frontend UI → API endpoint → service/domain → SQL / Alembic migration → automated test`. A screen, an entity, or a passing build was **never** accepted as proof that a feature works or posts balanced GL entries.
**Audit rules respected:** No application code, frontend, backend, config or database was modified. No migrations, seeds or deletes were executed. The only test run was the existing mock-based finance unit tests (`python -B -m unittest …`, 55 tests, **all pass**), with no database connection and no files written. Only `docs/accounting-audit/*.md` were created or overwritten.

> [!NOTE]
> This folder also holds an earlier generation of audit files (`02-Architecture-and-Data-Integrity-Review.md` … `11-Remediation-Roadmap-and-GoLive-Gates.md`) from commit `cc1e9de`. They were left untouched for history. The 12 files listed in §8 replace them, and wherever the two disagree, this audit wins.

---

## 1. Overall Verdict / الحكم العام

| Metric | Result |
|---|---|
| **Overall weighted score (16 domains A–P)** | **30.5 / 100** |
| **Maturity band** | **Level 1 — Initial / Ad-hoc (0–39): NOT production-ready** |
| **Cross-cutting technical quality gate (Domain Q)** | **42 / 100: FAIL** |
| **Go-live recommendation** | **HOLD: do not run live school finances on this build** |
| Findings | **52** (CRITICAL 7 · HIGH 19 · MEDIUM 17 · LOW 9) |
| Go-live blockers | **17** (see §4) |

**بالعربية:** النظام المحاسبي يمتلك نواة قيد مزدوج سليمة على مستوى الإدخال: أرقام `Decimal`، وفحص توازن المدين والدائن داخل التطبيق وداخل قاعدة البيانات عبر Trigger مؤجل، ومنع تعديل القيود المرحّلة، وسجل تدقيق غير قابل للتعديل. لكن التقارير المالية الناتجة عنها **غير موثوقة** بسبب خلل في معالجة القيود العكسية. كما أن مسار صرف الرواتب يُرحَّل إلى حساب خاطئ (إيرادات رسوم مقدمة 2100). ومحرك الاعتمادات لا يرحّل أي قيد بعد الموافقة. والإيراد يُعترف به دفعة واحدة عند إصدار الفاتورة، خلافًا لمعيار IFRS 15. ولا توجد إدارة للبنوك ولا تسويات بنكية. **لا يُنصح بالتشغيل الحي.**

---

## 2. Weighted Domain Scorecard / بطاقة الأداء الموزونة

Scale per domain: 0 = absent, 50 = partially usable, 100 = enterprise-grade and verified by tests. Weights reflect materiality for a K-12 / multi-campus School ERP.

| # | Domain | Weight | Raw /100 | Weighted | Classification | Main drivers |
|---|---|---:|---:|---:|---|---|
| A | Financial Foundation & Configuration | 6 | 35 | 2.10 | PARTIALLY IMPLEMENTED | CoA seeded only (no CoA API), hard-coded posting rules, header accounts postable on new tenants, random document numbers |
| B | General Ledger | 10 | 40 | 4.00 | IMPLEMENTED BUT DEFECTIVE | Strong DR=CR + immutability triggers, but reversals corrupt TB/P&L; no draft/approval, recurring, accrual, ledger view |
| C | Accounts Receivable & Tuition Billing | 14 | 42 | 5.88 | IMPLEMENTED BUT DEFECTIVE | Fee structures, installments, scholarships, receipts exist; revenue recognized up front, no credit notes/refunds/advances/write-off |
| D | Accounts Payable | 7 | 35 | 2.45 | PARTIALLY IMPLEMENTED | PO/GRN/bill/pay + 3-way match; no duplicate detection, GRN re-billing, no tax/WHT, no notes, no UI |
| E | Cash & Bank Management | 7 | 10 | 0.70 | MISSING | No bank master, reconciliation, PDC, petty cash, statement import |
| F | Multi-Currency | 5 | 25 | 1.25 | IMPLEMENTED BUT DEFECTIVE | FX snapshot columns exist; silent 530 fallback, no realized/unrealized FX, no revaluation, rate 1.0 bugs |
| G | Fixed Assets | 5 | 35 | 1.75 | PARTIALLY IMPLEMENTED | Capitalize / SL depreciation / dispose; gain/loss posted to FX accounts, no categories, transfer, impairment |
| H | Cost & Management Accounting | 3 | 12 | 0.36 | MISSING (campus only) | No cost/profit centers, allocation or profitability; `program_grade_id` dimension never populated |
| I | Budgeting & Planning | 4 | 30 | 1.20 | IMPLEMENTED BUT DEFECTIVE | BvA H1/H2 report works; ANNUAL lines crash, currency not converted, no approval/control |
| J | Tax Management | 4 | 8 | 0.32 | MISSING | No tax engine; AP tax expensed; payroll deductions mis-booked to tax payable |
| K | Closing & Fiscal Year | 7 | 30 | 2.10 | IMPLEMENTED BUT DEFECTIVE | Period lock exists; no period means open, closing entry pollutes P&L, cross-campus lock, no reopen |
| L | Financial Statements & Reporting | 9 | 25 | 2.25 | PARTIALLY IMPLEMENTED | TB/IS/BS/AR/AP aging via API only; no Cash Flow, SoCE, notes, ledger, drill-down, export |
| M | Consolidation / Multi-Campus | 3 | 15 | 0.45 | PARTIALLY IMPLEMENTED | Campus filter only; no multi-entity, inter-company or eliminations |
| N | Internal Control & Governance | 7 | 45 | 3.15 | IMPLEMENTED BUT DEFECTIVE | Good SoD on some flows, audit triggers; manual JEs unapproved, approval engine non-executing, ABAC bypass |
| O | Accounting Standards Compliance | 3 | 25 | 0.75 | PARTIALLY IMPLEMENTED | IFRS 15, IAS 21, IAS 7, IAS 1 gaps |
| P | ERP Financial Integration | 6 | 30 | 1.80 | IMPLEMENTED BUT DEFECTIVE | Tuition/HR/inventory post; canteen, library, transport do not; payouts mis-posted |
| | **Total** | **100** | | **30.51** | | |

**Domain Q (cross-cutting technical integrity, UI/UX and testing): 42/100.** Reported separately as a quality gate and not included in the 16-domain total. Strengths: `NUMERIC(14,2)`, `Decimal` with `ROUND_HALF_UP`, deferred balance trigger, `FOR UPDATE` row locks, idempotency keys, database-per-tenant isolation. Weaknesses: float API contracts, schema/runtime CHECK mismatches, no DB-backed tests, finance UI covers about 25% of endpoints.

**Maturity bands:** 0–39 Initial · 40–59 Developing · 60–74 Defined · 75–89 Managed · 90–100 Optimized.

---

## 3. Verified Strengths / نقاط القوة المُتحقق منها

1. **Double-entry invariants in two layers.** `validate_balanced_lines()` ([gl_service.py](../../backend/app/modules/finance/gl_service.py) L159–199) plus the deferred PostgreSQL constraint trigger `trg_gl_entry_balanced` (migration `0004` L120–181) check transaction-currency **and** base-currency balance, at least 2 lines, and no posting to non-posting accounts.
2. **Posted-journal immutability.** Triggers `trg_prevent_posted_je_mutation` and `trg_prevent_posted_jl_mutation` block UPDATE/DELETE on posted entries, and `journal_lines` FK is `ON DELETE RESTRICT`.
3. **Append-only audit trail.** `audit_logs` has an immutability trigger, and row-audit triggers are attached to more than 20 financial tables.
4. **Concurrency and idempotency.** `SELECT … FOR UPDATE` on invoices, bills and assets. Idempotency keys are UNIQUE on invoices, receipts, AP payments and payroll batches. Webhooks use HMAC-SHA256 with a replay window.
5. **Some real SoD controls.** The bank-transfer submitter cannot verify it. The AP bill creator cannot pay it. The payroll generator cannot post it. The DB CHECK `requested_by <> reviewed_by` on `approval_requests` blocks self-approval.
6. **Database-per-tenant isolation** through the control plane, with Fernet-encrypted credentials.

---

## 4. Go-Live Blockers / معوقات التشغيل الحي

| # | ID | Blocker | Severity |
|---|---|---|---|
| 1 | ACC-C01 | Reversed journals are excluded from reports while their reversal entries are included, so every void or reversal **double-counts** and rewrites locked-period history | CRITICAL |
| 2 | ACC-C02 | Payroll payout disbursement debits **2100 Unearned Tuition** instead of 2150 Salaries Payable | CRITICAL |
| 3 | ACC-C03 | Approval engine "executes" finance approvals (manual JE, receipt void, discount, payroll) **without posting anything** | CRITICAL |
| 4 | ACC-C04 | Tuition revenue, including all future installments, is recognized in full on the invoice issue date (IFRS 15) | CRITICAL |
| 5 | ACC-C05 | Manual journals post instantly with no draft or maker-checker and can hit control accounts | CRITICAL |
| 6 | ACC-C06 | Gateway webhooks pay VOIDED/DRAFT invoices and post foreign-currency amounts at rate 1.0 | CRITICAL |
| 7 | ACC-C07 | No bank accounts, bank reconciliation, cheque/PDC or petty-cash control | CRITICAL |
| 8 | ACC-H01 | Voiding a partially-paid invoice orphans the receipts and leaves a credit balance in AR | HIGH |
| 9 | ACC-H02 | Canteen wallet money is booked to Salaries Payable (2150); POS spend is never posted | HIGH |
| 10 | ACC-H05 | Year-end close pollutes the P&L, locks other campuses, and uses an account shared with contributions | HIGH |
| 11 | ACC-H06 | Postings are accepted when no fiscal period exists | HIGH |
| 12 | ACC-H08 | Campus-restricted users get all-campus TB/IS/BS/AR by omitting `campus_id` | HIGH |
| 13 | ACC-H11 | Silent FX fallback (530) and no realized/unrealized FX | HIGH |
| 14 | ACC-H12 | Absence deductions are credited to Taxes & Zakat Payable | HIGH |
| 15 | ACC-H15 | No credit notes, refunds, advances or write-off in AR | HIGH |
| 16 | ACC-H16 | No GL account ledger, drill-down, Cash Flow Statement or SoCE | HIGH |
| 17 | ACC-H18 | No DB-backed tests. The 55 passing tests did not catch any of the above | HIGH |

---

## 5. Answers to the 15 Final Audit Questions / الإجابة على أسئلة التدقيق الختامية الخمسة عشر

| # | Question | Answer |
|---|---|---|
| 1 | Is the accounting system production-ready? | **No.** Score 30.5/100 (Initial). 7 CRITICAL and 17 go-live blockers. |
| 2 | Does every financial transaction create a balanced, immutable GL entry? | **Balanced and immutable once posted: yes**, enforced by app and DB. **But not every transaction posts:** canteen top-ups and spend, library fines, approval-engine finance actions, shareholder CRUD, and wallet upserts never reach the GL. Some that do post use wrong accounts (C02, H02, H12, H13). |
| 3 | Are the financial statements accurate and complete? | **No.** TB/IS/BS/BvA are distorted by reversal handling (C01) and closing entries (H05). Cash Flow, SoCE and Notes are missing (H16). There is no UI for TB/BS/IS. |
| 4 | Is tuition billing correct end-to-end? | **Partially.** Per-grade fee structures, installment schedules, scholarships and sibling discounts, partial payments and bank-proof queue work. But late fees are never applied, single invoices ignore the fee structure, there are no invoice lines, payment allocation is per invoice only, and there are no credit notes, refunds or advances. |
| 5 | Is revenue recognized under IFRS 15? | **No.** All revenue is recognized when the invoice is issued, and discounts are booked as expense (5100) instead of reducing the transaction price (4190). Unearned revenue 2100 is unused. |
| 6 | Do the AR/AP subledgers reconcile to GL control accounts? | **Not verifiable.** There is no reconciliation report. Control accounts accept manual JEs (C05). The opening-balance script credits AR 1200 with no subledger (H19). Voids create mismatches (H01). |
| 7 | Is multi-currency IAS 21-compliant? | **No.** Rate snapshots exist, but there is no rate-maintenance API, a silent 530 fallback, no realized or unrealized FX gain/loss, no revaluation, and a 1.0 rate on tenant webhooks. |
| 8 | Are fiscal periods and year-end controlled? | **Weakly.** Locks exist, but a missing period means open, overlaps are allowed, there is no reopen workflow or close checklist, reversals change locked-period reports, and year-end close is defective. |
| 9 | Are internal controls effective? | **Partially.** Good SoD on 3 flows. Manual JEs, reversals, budgets, fee structures and equity have no approval. Approval-engine limits are not enforced on the direct endpoints. The ACCOUNTANT role can lock periods and run year-end. Campus ABAC can be bypassed. |
| 10 | Are ERP modules integrated into the GL correctly? | **No.** Of 11 source flows, 5 post correctly, 3 post with wrong accounts, and 3 do not post at all (see 06). |
| 11 | Is the audit trail complete and tamper-proof? | **Mostly.** Append-only triggers are solid. The actor ID is bound per transaction (it may be lost after intermediate commits; NOT VERIFIED). Gaps: approval engine "executions" leave audit rows with no GL, and journal numbers are not sequential. |
| 12 | Is there cash and bank control? | **No** (C07). Cash and bank are single GL accounts mapped by payment method. |
| 13 | Is the test suite adequate? | **No.** 55 finance tests pass, all using mocks or static source scans. There is no PostgreSQL integration test. The equity endpoint, which always fails on a DB CHECK constraint, and the reversal double-count both pass the tests. |
| 14 | What are the go-live blockers? | 17 items in §4: 7 CRITICAL and 10 HIGH. |
| 15 | What is the minimum path to go-live? | Roadmap Phases 0–2 (file 11): about **10–12 engineering weeks** with 2–3 developers plus 1 accountant. Phase 0 (2 weeks) fixes C01–C06 data-corruption defects. Phase 1 (4 weeks) adds bank and cash, AR notes and refunds, IFRS 15 deferral, approvals and period controls. Phase 2 (4–6 weeks) delivers statements, ledger and drill-down, DB integration tests and UI. Then re-audit. |

---

## 6. Findings Summary by Severity

| Severity | Count | IDs |
|---|---:|---|
| CRITICAL | 7 | C01–C07 |
| HIGH | 19 | H01–H19 |
| MEDIUM | 17 | M01–M17 |
| LOW | 9 | L01–L09 |

Details are in [05-Accounting-Defects-and-Risks.md](05-Accounting-Defects-and-Risks.md). Evidence is in [12-Evidence-and-Source-References.md](12-Evidence-and-Source-References.md).

## 7. Classification Totals (Requirements Matrix, file 03)

| Status | Count |
|---|---:|
| IMPLEMENTED | 55 |
| PARTIALLY IMPLEMENTED | 24 |
| IMPLEMENTED BUT DEFECTIVE | 51 |
| MISSING | 101 |
| NOT VERIFIED | 4 |
| NOT APPLICABLE | 7 |
| **Total requirements assessed** | **242** |

## 8. Report Index

1. 01-Executive-Summary.md (this file)
2. [02-Accounting-Modules-Inventory.md](02-Accounting-Modules-Inventory.md)
3. [03-Accounting-Requirements-Matrix.md](03-Accounting-Requirements-Matrix.md)
4. [04-Missing-Features-Report.md](04-Missing-Features-Report.md)
5. [05-Accounting-Defects-and-Risks.md](05-Accounting-Defects-and-Risks.md)
6. [06-Financial-Integration-Audit.md](06-Financial-Integration-Audit.md)
7. [07-Financial-Reports-Audit.md](07-Financial-Reports-Audit.md)
8. [08-Security-and-Internal-Control-Audit.md](08-Security-and-Internal-Control-Audit.md)
9. [09-Accounting-Standards-Compliance.md](09-Accounting-Standards-Compliance.md)
10. [10-Accounting-Testing-Gaps.md](10-Accounting-Testing-Gaps.md)
11. [11-Recommended-Implementation-Roadmap.md](11-Recommended-Implementation-Roadmap.md)
12. [12-Evidence-and-Source-References.md](12-Evidence-and-Source-References.md)
