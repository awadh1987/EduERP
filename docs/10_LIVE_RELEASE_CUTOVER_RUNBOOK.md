# 10 — Live Release Cutover, Restore-Drill & Pilot Go-Live Runbook

> **Platform:** `school-erp-saas` (Python 3.12 · FastAPI · SQLAlchemy 2.0 Async · Alembic · Celery + Redis · PostgreSQL 16 + PgBouncer · Next.js App Router RTL/LTR · Nginx · Hybrid Campus Edge)  
> **Scope:** Controlled production launch for **two initial pilot schools**:
> 1. **Private K–12 Pilot:** `future-academy-ye` (Academic Year `2026-2027`, Base Currency `YER`, Reporting Currency `USD`, Locked FX Rate `530.000000 YER/USD`, Partner Capital `39,538,000 YER`, Tuition Plan `36,000,000 YER`, 35 separated grade/section rows from Pre-0 to Postgrad).
> 2. **Public / Hybrid Campus Edge Pilot:** `sanaa-public-01` (`MINISTRY_GRANT` funding source, `EDGE_MODE=true` campus server running `deploy/docker-compose.edge.yml` + `edge_agent.py` syncing to Cloud `/api/v1/sync/push`).

---

## 0. Mandatory Safeguards Preserved Throughout Cutover

- **Non-Root Runtime:** `backend/Dockerfile` executes under non-root `USER eduerp`.
- **Credential-Free CLI & Imports:** Zero database passwords or API keys on command-line arguments (`argv`). All secrets come strictly from `backend/.env`, `PGPASSFILE`, or Control Plane Fernet-encrypted columns.
- **RBAC & Campus ABAC:** Wildcard permission checks (`require_permission`), `assert_campus_access`, and PostgreSQL `SET LOCAL app.current_user_id` remain active.
- **Immutable Audit Trail:** `trg_audit_logs_immutable` (`BEFORE UPDATE OR DELETE ON audit_logs`) and financial table triggers stay enabled on every tenant DB.
- **Financial & Webhook Integrity:** Locked `fx_rates` snapshots on invoices/receipts/journal lines, `SUM(debit) == SUM(credit)` double-entry enforcement, and HMAC-SHA256 + `±300s` `X-Webhook-Timestamp` replay window on payment webhooks.
- **Media Hardening:** Nginx `/media/` serves tenant uploads with `autoindex off`, `X-Content-Type-Options: nosniff`, and `sandbox;` CSP.

---

## 1. T-24h Pre-Cutover Release Gate Execution

Run the automated release gate script from the repository root on the release staging/deployment host:

```bash
bash deploy/verify_release_gates.sh
```

Verify all 5 gates return `[PASS]`:
1. `pytest backend/tests/test_release_contracts.py backend/tests/test_edge_sync_chaos.py -v`
2. `alembic -c backend/alembic_control.ini heads` (single head) and `alembic -c backend/alembic_tenant.ini heads` (single head)
3. `cd frontend && npx next typegen && npx tsc --noEmit && npm run build`
4. `docker compose -f deploy/docker-compose.prod.yml config -q` and `docker compose -f deploy/docker-compose.edge.yml config -q`
5. Phase 7–9 security baseline checks (non-root Dockerfile, `/media/` CSP, webhook replay verifier, audit trigger DDL)

Then verify multi-tenant database isolation on the Control Plane:

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python manage.py verify-isolation
```

---

## 2. Pre-Cutover Backup, AES-256 Checksum Check, Staging Restore Drill & S3/R2 Mirror

Never switch live DNS until an encrypted backup has been verified and successfully restored into an isolated staging database.

### 2.1 Take Encrypted Full Pre-Cutover Backup
```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python backup_all_tenants.py --tier daily
```

### 2.2 Verify AES-256-CBC Ciphertext & `.sha256` Sidecar Integrity
```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python -c "from pathlib import Path; import offsite_s3_r2_sync as s; r = s.verify_encrypted_backup_bundles(Path('/var/backups/school-erp')); print(r); assert r['valid']"
```

### 2.3 Isolated Staging Restore Drill & Parity Verification
Restore the latest encrypted archive for `future-academy-ye` into an isolated staging database (`tenant_restore_drill_stage`) using `PGPASSFILE` (never passing passwords on CLI):

```bash
# 1. Decrypt into a private 0700 temp file (reading passphrase from env)
umask 077
openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 \
  -pass env:BACKUP_ENCRYPTION_PASSPHRASE \
  -in /var/backups/school-erp/daily/tenant_future_academy_ye_*.dump.enc \
  -out /tmp/future_academy_drill.dump

# 2. Restore into isolated staging DB
pg_restore --clean --if-exists --no-owner --dbname=tenant_restore_drill_stage /tmp/future_academy_drill.dump
rm -f /tmp/future_academy_drill.dump

# 3. Verify Row-Count Parity & Balanced Trial Balance (SUM(debit) == SUM(credit))
psql --dbname=tenant_restore_drill_stage -c "
SELECT 'students' AS table_name, COUNT(*) AS row_count FROM students
UNION ALL
SELECT 'student_invoices', COUNT(*) FROM student_invoices
UNION ALL
SELECT 'journal_lines', COUNT(*) FROM journal_lines;

SELECT
  COALESCE(SUM(debit), 0.00) AS total_debit,
  COALESCE(SUM(credit), 0.00) AS total_credit,
  COALESCE(SUM(debit), 0.00) - COALESCE(SUM(credit), 0.00) AS imbalance
FROM journal_lines;
"
```

**Pass Criteria for Restore Drill:**
- `students`, `student_invoices`, and `journal_lines` row counts match the production/source snapshot 100%.
- `imbalance` equals `0.00`.

### 2.4 Off-Site S3 / Cloudflare R2 Mirror Verification
```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python -c "import offsite_s3_r2_sync as s; print(s.sync_backups_to_offsite(prune_remote=False, dry_run=False))"
```
Confirm `bundles_verified >= 1`, `missing_checksums == []`, and `checksum_mismatches == []`.

---

## 3. Pilot School #1 Cutover — Private K–12 (`future-academy-ye`, `2026-2027`)

### 3.1 Provision Isolated Database & Run Tenant Migrations
```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python manage.py provision-tenant \
    --slug future-academy-ye \
    --name-en "Future Academy Yemen" \
    --name-ar "أكاديمية المستقبل الدولية" \
    --institution-type K12 \
    --sector PRIVATE \
    --currency YER \
    --locale ar
```

### 3.2 Dry-Run & Credential-Free Financial / Academic Seed Import (`530.00 YER/USD`)
```bash
# Dry-run reconciliation check first (zero DB writes)
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python scripts/import_budget_xlsx.py --tenant-slug future-academy-ye --dry-run

# Live idempotent import using TENANT_DATABASE_URL from environment (no CLI passwords)
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python scripts/import_budget_xlsx.py --tenant-slug future-academy-ye --apply
```

Verify key pilot figures in the School Admin Dashboard (`/dashboard`):
- Locked FX rate: `530.000000 YER/USD` (`fx_rates`).
- Annual tuition plan: `36,000,000 YER` (`67,924.53 USD` equivalent).
- Partner Paid-in Capital (`GL 3100`): `39,538,000 YER` (`100%` ownership across partners).
- Academic hierarchy: 35 separated grade/section records (`Pre-0` through `Postgrad`).

---

## 4. Pilot School #2 Cutover — Public / Hybrid Campus Edge (`sanaa-public-01`)

### 4.1 Provision Cloud Tenant & Register Campus Edge Node
```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python manage.py provision-tenant \
    --slug sanaa-public-01 \
    --name-en "Sanaa Public Secondary School 01" \
    --name-ar "ثانوية صنعاء الحكومية 01" \
    --institution-type K12 \
    --sector PUBLIC \
    --currency YER \
    --locale ar
```

Register `EDGE-CAMPUS-1` via `POST /api/v1/sync/nodes` (authenticated as School Admin), capture the one-time `sync_token_once`, and write it into the Campus Edge server's `backend/.env` (`EDGE_SYNC_TOKEN`) with `chmod 600`.

### 4.2 Boot Campus Edge Stack & Verify Offline + Reconnect Sync
```bash
# On the on-campus Linux mini-PC / server:
docker compose -f deploy/docker-compose.edge.yml --env-file backend/.env up -d --build
docker compose -f deploy/docker-compose.edge.yml --env-file backend/.env ps
```

Verify hybrid resilience before student admission traffic:
1. Mark attendance and issue a test `MINISTRY_GRANT` or local receipt on the LAN (`http://campus.local`).
2. Confirm `sync-agent` pushes batched events to `https://sanaa-public-01.erpdomain.com/api/v1/sync/push` and advances `last_pushed_seq` / `last_pulled_seq` in `erp_control_plane.edge_sync_nodes`.

---

## 5. DNS, Custom-Domain & TLS Cutover

1. **Wildcard SaaS DNS:** Point `*.erpdomain.com` (`A`/`AAAA`) to the production VPS / load balancer IP with low TTL (`300s`) 24 hours prior to cutover.
2. **School Custom Domain:** Point `erp.schoolname.edu.ye` (`CNAME` -> `future-academy-ye.erpdomain.com` or `A` -> VPS IP) and set `custom_domain = 'erp.schoolname.edu.ye'` on the tenant record in Control Plane.
3. **TLS Issuance (ACME HTTP-01):**
   ```bash
   certbot certonly --webroot -w /var/www/certbot -d erp.schoolname.edu.ye -d future-academy-ye.erpdomain.com
   docker compose -f deploy/docker-compose.prod.yml exec nginx nginx -t && \
   docker compose -f deploy/docker-compose.prod.yml exec nginx nginx -s reload
   ```
4. **Live Smoke Checks (RTL & LTR):**
   - `BASE_URL=https://erp.schoolname.edu.ye npm --prefix frontend run test:smoke`
   - Confirm `curl -fsSI https://erp.schoolname.edu.ye/media/<logo>` returns `X-Content-Type-Options: nosniff` and `Content-Security-Policy: ... sandbox;`.
   - Confirm `curl -fsS https://erp.schoolname.edu.ye/healthz` returns HTTP `200`.

---

## 6. 72-Hour Read-Only Legacy Standby & Post-Cutover Audit

Keep the schools' previous spreadsheets/legacy SIS online in **read-only standby mode for 72 hours** (`T+0` through `T+72h`) while running automated health audits every 4 hours:

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python scripts/post_cutover_audit.py --max-edge-lag-minutes 15 --max-dead-letters 0
```

Expected output: Exit code `0` (`OVERALL STATUS: HEALTHY`) confirming:
- Every active tenant DB is reachable and at Alembic head.
- `SUM(debit) == SUM(credit)` across `journal_lines`.
- Every active `edge_sync_nodes` heartbeat is fresh (`<= 15 min` lag).
- Zero `DEAD_LETTER` items in `notification_outbox`.
- `trg_audit_logs_immutable` and all financial/academic audit triggers are enabled.

---

## 7. Rollback Triggers & Immediate Recovery Procedure

Execute an **immediate rollback** if any of the following P0 conditions occur during the 72-hour stabilization window:

| Trigger ID | Condition | Threshold | Verification Command |
| --- | --- | --- | --- |
| **RB-01** | Unbalanced General Ledger | `ABS(SUM(debit) - SUM(credit)) > 0.00` | `python scripts/post_cutover_audit.py` |
| **RB-02** | Cross-Tenant Routing Mismatch / DB Leakage | Any tenant resolves to wrong slug/DB or control-plane table leaks | `python manage.py verify-isolation` |
| **RB-03** | API CRUD Latency Degradation | P95 CRUD API latency `> 200ms` sustained for `>= 5 minutes` | Nginx/APM latency histogram & `post_cutover_audit.py` |
| **RB-04** | Audit Trail Immutability Compromised | `trg_audit_logs_immutable` missing or disabled on any tenant DB | `python scripts/post_cutover_audit.py` |

### Rollback Execution Steps (Target RTO < 15 minutes)
1. **Freeze Writes:** Place Nginx into maintenance `503` (or switch tenant status to `SUSPENDED` in Control Plane) to halt incoming transactions cleanly.
2. **Capture Forensic Snapshot:** Run `python backup_all_tenants.py --tier daily` before modifying state.
3. **Revert Application / DNS:**
   - If caused by a release image regression, roll back `api`, `worker`, and `frontend` to the previous verified image tag and restart via `docker compose -f deploy/docker-compose.prod.yml up -d`.
   - If caused by tenant data corruption, restore the verified pre-cutover `.dump.enc` archive (validated in Section 2.3) after verifying its `.sha256` sidecar.
   - If pilot cutover must abort completely, re-enable write access on the 72-hour legacy standby and revert `erp.schoolname.edu.ye` DNS (TTL `300s`).
4. **Re-Verify:** Run `python manage.py verify-isolation` and `python scripts/post_cutover_audit.py` until exit code `0` is confirmed before reopening user traffic.
