# 09 — Accounting Standards Compliance / الامتثال للمعايير المحاسبية

Assessment of IFRS/IAS requirements relevant to a School ERP. Each standard is first evaluated for **applicability** to a typical private/public K-12 school operator, then for **system support**. The system is assessed, not any particular school's financial statements.

## 1. Applicability & Compliance Summary

| Standard | Topic | Applies to School ERP? | System status | Severity | Key gaps |
|---|---|---|---|---|---|
| IAS 1 | Presentation of FS | **Yes** | PARTIALLY IMPLEMENTED | HIGH | No SoCE, notes, current/non-current split, comparatives |
| IAS 2 | Inventories | **Yes** (books, uniforms, stationery) | PARTIALLY IMPLEMENTED | MEDIUM | COGS uses item `unit_cost` (no FIFO/weighted-average engine); no NRV write-down; adjustments not posted |
| IAS 7 | Statement of Cash Flows | **Yes** | MISSING | HIGH | No cash flow statement; no cash-flow classification of accounts |
| IAS 8 | Policies, estimates, errors | **Yes** | MISSING | MEDIUM | No prior-period adjustment journal type; reversals rewrite history (C01) |
| IAS 10 | Events after reporting period | Yes (process) | NOT APPLICABLE (system) | — | SOFT_CLOSED status allows adjusting entries; disclosure is a reporting process |
| IAS 12 | Income taxes | **Conditional** (for-profit operators only; many schools are exempt/non-profit) | NOT APPLICABLE / MISSING if for-profit | LOW | No current/deferred tax |
| IAS 16 | Property, plant & equipment | **Yes** (buildings, buses, IT, furniture) | PARTIALLY IMPLEMENTED | MEDIUM | Single asset class; no pro-rata; disposal gain/loss misclassified (H13); no component/revaluation |
| IAS 19 | Employee benefits | **Yes** (salaries, end-of-service, leave) | PARTIALLY IMPLEMENTED | HIGH | Short-term salary accrual only; no EOSB/gratuity, leave accrual, or employer social contributions |
| IAS 20 | Government grants | **Yes for public/subsidized schools** | PARTIALLY IMPLEMENTED | MEDIUM | Ministry capitation recognized as revenue on invoice; no deferral or conditions tracking |
| IAS 21 | Foreign exchange | **Yes** (YER/USD dual-currency environment) | IMPLEMENTED BUT DEFECTIVE | HIGH | No realized/unrealized FX, silent 530 fallback, 1.0 rate on tenant webhooks |
| IAS 36 | Impairment | Yes (limited) | MISSING | LOW | No impairment indicators/testing |
| IAS 37 | Provisions | Yes (legal claims, refunds obligations) | MISSING | LOW | No provisions register |
| IFRS 9 | Financial instruments (ECL on fee receivables) | **Yes** | MISSING | HIGH | No ECL provision or write-off |
| IFRS 15 | Revenue from contracts | **Yes (core)** | IMPLEMENTED BUT DEFECTIVE | CRITICAL | Revenue at invoice issue; discounts as expense; no contract liability |
| IFRS 16 | Leases | **Yes** (leased buildings, buses) | MISSING | MEDIUM | No ROU asset / lease liability |
| IAS 24 | Related parties | Yes (partners, staff-child discounts) | MISSING | LOW | Partner register exists off-ledger; no RP disclosure support |

## 2. Detailed Analysis

### 2.1 IFRS 15 — Revenue from Contracts with Customers (CRITICAL)
| IFRS 15 step | System behavior | Compliance |
|---|---|---|
| 1. Identify the contract | Enrollment + fee structure; no contract entity | Partial |
| 2. Performance obligations | Tuition, transport, books and uniforms are distinct, but single invoices carry no category (M02) | Defective |
| 3. Transaction price | Gross minus scholarships/sibling discounts. Discount is booked as **expense** 5100 rather than reducing revenue (M01) | Non-compliant |
| 4. Allocate price | No allocation across obligations | Missing |
| 5. Recognize when or as satisfied | Tuition is satisfied **over time** (IFRS 15.35(a)). System recognizes 100% at issue and recognizes all installments at batch generation (C04). Books/uniforms at sale (point in time) is correct | **Non-compliant** |
| Contract liability | 2100 exists but is unused by billing (and mis-debited by payroll payouts, C02) | Non-compliant |
| Refund liability | No refunds/credit notes | Missing |

**Required:** invoice to contract liability; periodic recognition run per academic term/month; discount as contra-revenue (4190); separate revenue accounts per fee category.

### 2.2 IAS 21 — Effects of Changes in Foreign Exchange Rates (HIGH)
| Requirement | System | Status |
|---|---|---|
| Initial recognition at spot rate (21.21) | Locked rate snapshot per document/line | Implemented |
| Rate availability | Falls back to 530 for any missing pair | Defective |
| Monetary items retranslated at closing rate (21.23) | No revaluation; `FX_REVAL` never generated | Missing |
| Exchange differences in P&L on settlement (21.28) | Receipts/payments settle at their own or the bill's rate, with no FX line | Missing |
| Presentation currency translation (21.39) | BvA/equity divide YER by the locked USD rate (informational only) | Partial |

### 2.3 IAS 16 — PP&E (MEDIUM)
- Recognition at cost: yes. Residual value and useful life: yes. Straight-line: yes.
- Depreciation from when available for use (16.55): **no pro-rata**; any month can be run, including future months (M10).
- Derecognition gain/loss in P&L (16.68): posted to FX gain/loss accounts (H13); no catch-up depreciation to disposal date.
- Classes of PP&E (16.37): all assets capitalized to 1500 "IT & Equipment".
- Review of useful life/residual (16.51): no change workflow.

### 2.4 IAS 19 — Employee Benefits (HIGH)
- Short-term: monthly gross-to-net accrual exists (DR 5200 / CR 2150, 2200).
- **Defect:** absence deductions are credited to Taxes & Zakat Payable 2200 (H12), overstating expense and liabilities.
- Missing: annual leave accrual (19.13), end-of-service/gratuity (19.26+ / local labor law), employer social insurance, separate statutory deduction liabilities.

### 2.5 IAS 7 — Cash Flows (HIGH)
- No statement and no cash-flow tagging. The data model (GL accounts by type) could support an indirect-method statement once accounts carry an operating/investing/financing attribute and cash accounts are distinguished.

### 2.6 IAS 1 — Presentation (HIGH)
- BS: no current/non-current classification (1.60), no comparatives (1.38).
- No SoCE (1.106), no notes (1.112).
- Retained earnings and contributions mixed in 3110 (H05).

### 2.7 IFRS 9 — ECL on Receivables (HIGH)
- No loss allowance, no simplified matrix approach (aging buckets exist and could feed it), no write-off. Fee receivables in YER economies are often material with high default risk.

### 2.8 IAS 2 — Inventories (MEDIUM)
- Sale posts COGS at `unit_cost` stored on the item master. No costing method (weighted average/FIFO) recalculates `unit_cost` on stock-in at different costs. Adjustments (shrinkage) and textbook loans are not posted. No NRV test.

### 2.9 IAS 20 — Government Grants (MEDIUM, public sector)
- Ministry capitation invoiced as receivable 1210 / revenue 4400 at issue. For grants related to a period, recognize over the period. Conditions and repayment obligations are not tracked.

### 2.10 IFRS 16 — Leases (MEDIUM)
- School buildings and bus fleets are commonly leased. There is no lease register, ROU asset, liability amortization or interest.

## 3. Compliance Score by Standard (applicable only)

| Standard | Weight | Score /100 | Weighted |
|---|---:|---:|---:|
| IFRS 15 | 25 | 25 | 6.25 |
| IAS 1 | 12 | 35 | 4.20 |
| IAS 7 | 10 | 0 | 0.00 |
| IAS 21 | 10 | 30 | 3.00 |
| IAS 19 | 10 | 30 | 3.00 |
| IFRS 9 | 8 | 0 | 0.00 |
| IAS 16 | 8 | 45 | 3.60 |
| IAS 2 | 5 | 45 | 2.25 |
| IAS 20 | 4 | 40 | 1.60 |
| IFRS 16 | 4 | 0 | 0.00 |
| IAS 8 | 2 | 10 | 0.20 |
| IAS 36/37 | 2 | 0 | 0.00 |
| **Total** | **100** | | **24.1 / 100** |

This is consistent with Domain O raw score 25/100 in file 01.

## 4. Not-Applicable Justifications

| Item | Justification |
|---|---|
| IAS 10 (system feature) | A disclosure/judgement process; the system only needs to allow adjusting entries before final lock (SOFT_CLOSED supports this) |
| IAS 12 | Applies only to tax-paying operators; most schools are exempt or zakat-based. Re-assess per tenant |
| Consolidation standards (IFRS 10) for single-school tenants | One school = one entity per database; becomes applicable for school groups (Domain M) |
| IAS 41, IFRS 4/17, IFRS 6 | Agriculture, insurance, extractive activities are outside school operations |
