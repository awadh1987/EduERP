# 08 — Internal Controls, RBAC/ABAC & Audit Trail Audit (Domain N)

**Domain Audited:** Domain N — Internal Controls, Segregation of Duties (`Maker-Checker`), RBAC/ABAC, Cryptographic Security & Immutable Audit Trail  
**Weighted Score:** **50 / 100 (Weight 10% = 5.00 pts)**  
**Overall Classification:** `PARTIALLY IMPLEMENTED`

---

## 1. Access Control, RBAC & Multi-Campus ABAC Audit (`backend/app/core/security.py`)

### 1.1 Verified Security Controls (`IMPLEMENTED`)
1. **Live Database RBAC Resolution (`security.py:259-345`):** Permissions are queried live from `user_role_assignments` + `role_permissions` on every request rather than trusting stale JWT claims, ensuring immediate role revocation.
2. **Cross-Tenant JWT Forgery Guard (`security.py:363-368`):** Explicitly verifies `payload["tenant_id"] == tenant.tenant_id` and rejects cross-tenant tokens with `401 Unauthorized`.
3. **Redis JTI Token Revocation (`security.py:218-226, 370-375`):** Supports immediate logout / token invalidation via `jwt:revoked:{tenant_id}:{jti}`.
4. **Wildcard Permission Matcher (`security.py:82-105`):** Cleanly evaluates `*`, `<prefix>.*`, and exact permission codes (`finance.receipts.write`, `finance.gl.read`, `hr.payroll.write`, etc.).
5. **Transaction-Local Audit Actor Binding (`security.py:232-253, 394`):** Safely binds `app.current_user_id` and `app.client_ip` using parameterized `SELECT set_config('app.current_user_id', :uid, true)` (`is_local := true`), avoiding SQL injection and connection-pool leakage across PgBouncer sessions.

### 1.2 `[AUD-CRIT-09]` Critical Campus ABAC `UUID` vs. `str` Comparison Defect (`CRITICAL`)
- **Evidence:**
  - `backend/app/core/security.py:289, 310-311`: Loads `campus_ids` as **`list[str]`** (`ura.campus_id::text AS campus_id`).
  - `backend/app/core/security.py:108-116`:
    ```python
    def assert_campus_access(user: AuthenticatedUser, campus_id: str) -> None:
        if user.has_all_campus_access:
            return
        if campus_id not in user.campus_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied for the requested campus.")
    ```
  - **Every single financial, HR, and operations router passes a `uuid.UUID` object (NOT `str`) to `assert_campus_access()`:**
    - `finance/router.py`: lines `466`, `587`, `794`, `904`, `1005`, `1204`, `1383`, `1457`, `1532`, `1821`, `1982`, `2000`, `2017`
    - `hr/router.py`: lines `91`, `161`, `223`, `300`, `353`, `380`, `593`, `668`, `743`
    - `operations/router.py`: lines `108`, `158`, `225`, `308`, `373`, `447`, `498`, `554`, `629`
- **Forensic Proof:** In Python, `UUID('11111111-...') in ['11111111-...']` evaluates to **`False`**!
- **Impact:** Every campus-scoped Accountant, Cashier, HR Officer, Bursar, or Storekeeper (`has_all_campus_access == False`) is **100% locked out with HTTP `403 Forbidden` when accessing their own assigned campus**! The defect was masked in `test_release_contracts.py:241-269` because the test passed `str(uuid4())` instead of a `UUID` object.
- **Required Fix:** Normalize `str(campus_id)` inside `assert_campus_access(user, campus_id: str | UUID)`.

### 1.3 `[AUD-HIGH-15]` Role-Permission Deadlock for Parents (`seed_tenant.py` vs. `ParentStudentPortal.tsx`)
- `seed_tenant.py:55-58` grants `PARENT` only `["portal.children.read", "portal.receipts.upload", "portal.homework.read", "portal.grades.read"]`.
- `ParentStudentPortal.tsx:135` calls `POST /api/v1/finance/receipts`, which requires `finance.receipts.write` (`finance/router.py:1143`) — guaranteeing `403 Forbidden` for all parents attempting to submit bank transfer details before uploading their deposit slip (`POST /api/v1/finance/receipts/{id}/proof`).

---

## 2. Segregation of Duties (SoD) & Maker-Checker Audit

### 2.1 `[AUD-HIGH-04]` `approval_requests` Is a Dead Table & Zero SoD Enforcement Exists (`HIGH`)
- **Schema Evidence (`0001_init_tenant_schema.py:853-866`):** `approval_requests` table exists with `requested_by`, `reviewed_by`, `entity_table`, `entity_id`, `action_type`, and `status`.
- **Forensic Verification (`grep` across entire `backend/`):** Zero `INSERT`, `SELECT`, or `UPDATE` queries reference `approval_requests` anywhere in `backend/app/`!
- **Missing Database Constraint:** `approval_requests` has **no `CHECK (reviewed_by IS NULL OR requested_by <> reviewed_by)`** constraint preventing self-approval at the DB layer.
- **Concrete Segregation of Duties Failures in Active Financial Flows:**

| High-Risk Financial Action | Maker | Checker Required | Actual Code Behavior | SoD Verdict |
|---|---|---|---|---|
| **Bank Transfer Verification** (`PATCH /finance/receipts/{id}/verify`) | Cashier/Parent creating receipt (`received_by`) | Independent Accountant/Bursar | `finance/router.py:1506-1581` never checks `rec["received_by"] != current_user.user_id`. Maker can self-verify! | **FAILED** |
| **Payroll Generation -> GL Posting** (`POST /hr/payroll/runs/{id}/post-gl`) | HR Officer (`payroll_runs.created_by`) | Finance Director / Principal | `hr/router.py:645-716` uses the **exact same permission** (`hr.payroll.write`) and never checks `run["created_by"] != current_user.user_id`! Same person can generate, modify, approve, and post payroll! | **FAILED** |
| **Scholarships / Fee Waivers** (`POST /finance/scholarships`) | Registrar / Accountant | Principal / Finance Director | `finance/router.py:635-700` creates immediately active waivers with zero approval workflow. | **FAILED** |
| **Invoice Voiding / Credit Notes / Manual GL** | Accountant | Finance Director | Endpoints do not exist yet (`AUD-HIGH-01`, `AUD-MED-01`). | **MISSING** |

---

## 3. Immutable Audit Trail Coverage Audit (`0001_init_tenant_schema.py:876-925`)

### 3.1 What Is Protected (`IMPLEMENTED`)
- `audit_logs` table (`0001:840-851`) has `trg_audit_logs_immutable` (`BEFORE UPDATE OR DELETE`, `0001:882-885`) raising an exception on any tamper attempt.
- Row-level `AFTER INSERT OR UPDATE OR DELETE` audit triggers (`record_row_audit_event()`) are attached to **4 tables**:
  1. `student_invoices` (`trg_audit_student_invoices`)
  2. `payment_receipts` (`trg_audit_payment_receipts`)
  3. `journal_entries` (`trg_audit_journal_entries`)
  4. `exam_results` (`trg_audit_exam_results`)

### 3.2 `[AUD-HIGH-05]` Unaudited Financial Tables — Critical Forensic Blind Spots (`HIGH`)
The following **11 high-risk financial & master-data tables have ZERO audit triggers** in `0001` or `0003`:

| Unaudited Table | Risk Exposure |
|---|---|
| **`journal_lines`** | **Severe:** Modifying `debit`, `credit`, `account_id`, or `base_currency_amount` on a posted journal line triggers **no audit log** because only `journal_entries` (header) has a trigger! |
| **`gl_accounts`** | Chart of Accounts renaming, deactivation, or `account_type` tampering goes unlogged. |
| **`payroll_runs` & `payroll_items`** | Salary tampering, bonus injection, or status manipulation before/after payroll posting leaves no forensic trail. |
| **`staff_profiles`** | Unauthorized `basic_salary`, `allowances_json`, or `bank_iban` edits (classic payroll ghost-employee / IBAN-redirect fraud) are completely unlogged! |
| **`fee_structures` & `student_scholarships`** | Unauthorized tuition fee reductions or hidden scholarship grants go unlogged. |
| **`inventory_items` & `inventory_transactions`** | Store cash-sale shrinkage or stock write-offs go unlogged. |
| **`fx_rates`** | Altering locked exchange rates (`530.00 YER/USD`) goes unlogged. |
| **`budget_lines`** | Silent budget padding to hide CapEx/OpEx overruns goes unlogged. |
| **`shareholders_equity` & `custodian_clearing_entries`** | Partner ownership dilution or unauthorized clearing settlements go unlogged. |
| **`user_role_assignments` & `role_permissions`** | Privilege escalation (`*` grant) leaves no immutable audit record. |

### 3.3 Audit Attribution Gaps in Background/Webhook/Edge Flows
- `handle_payment_gateway_webhook()` (`finance/router.py:1626-1785`) and `push_edge_sync_batch()` (`cloud_sync_router.py:666-850`) do not call `set_pg_audit_actor()` (acceptable as system actors only if an explicit `app.actor_label` or system service UUID is logged; currently `actor_user_id` is `NULL`).
- `post_cutover_audit.py:39-45` only checks the 5 existing triggers and does not detect the missing triggers on `journal_lines`, `payroll_runs`, or `staff_profiles`.
