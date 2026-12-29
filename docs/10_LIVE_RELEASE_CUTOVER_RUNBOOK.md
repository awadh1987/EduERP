# 10 — School Education Cloud Live Release Cutover, Restore-Drill & Pilot Go-Live Runbook

> **Platform:** **School Education Cloud** (`سحابة التعليم المدرسي` · `school-erp-saas` · Python 3.12 · FastAPI · SQLAlchemy 2.0 Async · Alembic · Celery + Redis · PostgreSQL 16 + PgBouncer · Next.js App Router RTL/LTR · Nginx · Hybrid Campus Edge)  
> **Scope:** Controlled production launch for **two initial pilot schools**:
>
> 1. **Private K–12 Pilot:** `future-academy-ye` (Academic Year `2026-2027`, Base Currency `YER`, Reporting Currency `USD`, Locked FX Rate `530.000000 YER/USD`, Partner Capital `39,538,000 YER`, Tuition Plan `36,000,000 YER`, 35 separated grade/section rows from Pre-0 to Postgrad).
> 2. **Public / Hybrid Campus Edge Pilot:** `sanaa-public-01` (`MINISTRY_GRANT` funding source, `EDGE_MODE=true` campus server running `deploy/docker-compose.edge.yml` + `edge_agent.py` syncing to Cloud `/api/v1/sync/push`).

---

## 0. Mandatory Safeguards Preserved Throughout Cutover

- **Non-Root Runtime:** `backend/Dockerfile` executes under non-root `USER appuser`.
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

1. `python3 -m unittest discover -s backend/tests -v` (plus `pytest backend/tests/test_release_contracts.py backend/tests/test_edge_sync_chaos.py -v` when installed) and `npx tsx --test src/utils/*.test.ts`
2. `alembic -c backend/alembic_control.ini heads` (single head) and `alembic -c backend/alembic_tenant.ini heads` (single head covering `0001` -> `0003` equity/budget/FX -> `0004` accounting remediation & subledgers -> `0005` state machines & 35 grades)
3. `cd frontend && npx next typegen && npx tsc --noEmit && npm run build`
4. `docker compose -f deploy/docker-compose.prod.yml config -q` and `docker compose -f deploy/docker-compose.edge.yml config -q`
5. Phase 7–C1 security baseline checks (non-root Dockerfile `USER appuser`, Nginx `/media/` script block + `nosniff` + `sandbox;` CSP, webhook HMAC/timestamp replay verifier, `trg_audit_logs_immutable`, fail-fast `validate_production_secrets()`)

Then verify multi-tenant database isolation on the Control Plane:

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python manage.py verify-isolation
```

---

## 2. Pre-Cutover Backup, AES-256 Checksum Check, Staging Restore Drill & S3/R2 Mirror

Never switch live DNS until an encrypted backup has been verified and successfully restored into an isolated staging database.

> **Live Host Note (2026-12-29):** Primary production runs directly on the VPS via systemd units (`school-erp-{api,web,worker}.service`, `school-erp-backup.timer`) behind `/etc/nginx/sites-enabled/edu-ye.online` (not Docker Compose). Hardened unit templates live in `deploy/systemd/*.hardened`.

### 2.1 Take Encrypted Full Pre-Cutover Backup

```bash
PYTHONDONTWRITEBYTECODE=1 /opt/school-erp/.venv/bin/python3 \
  /opt/school-erp/backend/backup_and_recovery_manager.py backup-system --tier daily
```

### 2.2 Verify AES-256-CBC Ciphertext & `.sha256` Sidecar Integrity

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python -c "from pathlib import Path; import offsite_s3_r2_sync as s; r = s.verify_encrypted_backup_bundles(Path('/var/backups/school-erp')); print(r); assert r['valid']"
```

### 2.3 Automated Isolated Staging Restore Drill & Parity Verification (`verify_restore_drill.py`)

Run the automated restore-drill CLI (which verifies `.sha256`, decrypts `.dump.enc` via OpenSSL using `env:BACKUP_ENCRYPTION_PASSPHRASE`, runs `pg_restore` into `tenant_restore_drill_stage` using `PGPASSFILE`, validates row-count parity for `students`, `student_invoices`, `journal_lines`, confirms balanced Trial Balance `SUM(debit) == SUM(credit)`, verifies S3/R2 bundles, and shreds temporary decrypted dumps):

```bash
# Dry-run AES-256 + SHA-256 round-trip check before staging access
python3 backend/scripts/verify_restore_drill.py --dry-run --json

# Live isolated staging restore drill for future-academy-ye (exit 0 = READY FOR CUTOVER)
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python3 scripts/verify_restore_drill.py \
    --tenant future-academy-ye \
    --enc-file /var/backups/school-erp/daily/tenant_future_academy_ye.dump.enc \
    --target-db tenant_restore_drill_stage \
    --source-students 420 \
    --source-invoices 840 \
    --source-journal-lines 2520 \
    --check-offsite-sync
```

Manual equivalent commands (if running step-by-step via `PGPASSFILE`, never passing passwords on CLI):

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
  COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_debit,
  COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_credit,
  COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00)
    - COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS imbalance
FROM journal_lines jl
JOIN journal_entries je ON je.id = jl.journal_entry_id
WHERE je.status = 'POSTED';
"
```

**Pass Criteria for Restore Drill:**

- `.sha256` sidecar matches `.dump.enc` ciphertext and AES-256-CBC decryption succeeds.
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
    --type K12_SCHOOL \
    --sector PRIVATE \
    --currency YER \
    --locale ar
```

### 3.2 Dry-Run & Credential-Free Financial / Academic Seed Import (`530.00 YER/USD`)

```bash
# Verify XLSX import flags with --help before running (uses TENANT_DATABASE_URL from env)
PYTHONDONTWRITEBYTECODE=1 /opt/school-erp/.venv/bin/python3 /opt/school-erp/backend/scripts/import_budget_xlsx.py --help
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
    --type K12_SCHOOL \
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

1. Mark attendance and issue a test `MINISTRY_GRANT` or local receipt on the LAN (`http://campus.local`), confirming offline receipts use the `EDGE1-RCP-...` numbering prefix.
2. Confirm `sync-agent` pushes batched events to `https://sanaa-public-01.erpdomain.com/api/v1/sync/push` and advances `last_pushed_seq` / `last_pulled_seq` in `erp_control_plane.edge_sync_nodes`.
3. Replay the exact same `client_event_id` payload to `POST /api/v1/sync/push` and verify the response returns `status: "DUPLICATE_IGNORED"` (recorded in `processed_sync_events` with zero duplicate receipts or GL lines).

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

- Every active tenant DB is reachable (strictly `TRANSACTION READ ONLY`), routed to its expected `db_name`, and at Alembic head (`0005_state_machines_and_35_grades`).
- `SUM(debit) == SUM(credit)` across posted `journal_lines`.
- Every active `edge_sync_nodes` heartbeat is fresh (`<= 15 min` lag), campus receipts preserve `EDGE1-RCP-...` prefixes, and `POST /api/v1/sync/push` duplicate replay returns `DUPLICATE_IGNORED` (`processed_sync_events` deduplication active).
- Zero `DEAD_LETTER` items in `notification_outbox`.
- `trg_audit_logs_immutable` and all financial/academic audit triggers are enabled.

> **One-Command Live Staging & Sign-Off Orchestrator:** Execute `bash deploy/execute_phase_c3_cutover.sh --mode live ...` on the Staging VPS and record final sign-off in `docs/11_PHASE_C3_PILOT_CUTOVER_SIGN_OFF.md`.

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
