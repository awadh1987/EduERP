# 11 — School Education Cloud Phase C3 → E9 Live Staging Execution, Restore Drill & Pilot Cutover Sign-Off

> **Release Target:** **School Education Cloud** (`سحابة التعليم المدرسي` · `school-erp-saas`) Master Baseline  
> **Production Domain & VPS Target:** `edu-ye.online` (`*.edu-ye.online` wildcard A-record → **`199.247.0.53`**, plus arbitrary school `custom_domain` CNAMEs → `cname.edu-ye.online`)  
> **Pilot Cohort:**
> 1. **`future-academy-ye`** (`https://future-academy-ye.edu-ye.online`) — Private K–12 Multi-Campus (`2026-2027`, Base Currency `YER`, Reporting Currency `USD`, Locked FX Snapshot `530.000000 YER/USD`, Partner Capital `39,538,000 YER`, Tuition Plan `36,000,000 YER`, 35 separated grade/section records `PRE0` → `PG-PHD`, Dual-Engine AI Copilot `HYBRID_FALLBACK` with pre-egress PII redaction).
> 2. **`sanaa-public-01`** (`https://sanaa-public-01.edu-ye.online` + Campus LAN `http://edge.school.local`) — Public / Hybrid Campus Edge (`MINISTRY_GRANT` funding, local `deploy/docker-compose.edge.yml` + `sync-agent`, offline receipts prefixed `EDGE1-RCP-...`, idempotent replay via `processed_sync_events` returning `DUPLICATE_IGNORED` on `POST /api/v1/sync/push`, AI locked to internal-only `EDGE_OLLAMA_ONLY` with zero external egress).
>
> **Verification Integrity Note:** Gates verified inside this repository build environment are marked **`PASS (Verified)`**. Live infrastructure gates requiring the external Production/Staging VPS at **`199.247.0.53`** (Docker daemon, PostgreSQL 16 + PgBouncer cluster, standalone `frontend/` Next.js dependencies, off-site S3/R2 bucket credentials, and live Let's Encrypt wildcard TLS for `*.edu-ye.online`) are explicitly tracked as **`PENDING_STAGING_HOST` (Waiver Required Until Executed on VPS)**—never simulated as live passes.

---

## 1. Production Sign-Off Summary Table (Phases C3–E6)

| Gate ID | Verification Domain | Evidence / Command | Status | Waiver / Owner Action |
| --- | --- | --- | --- | --- |
| **C3-01** | Backend Unit, Contract, Accounting, LMS, Comms, Curricula, Remote Exams, Campus-Life, AI & Offline Sync Tests (A2–E6) | `python3 -m unittest discover -s backend/tests -v` | **PASS (Verified)** | None — full `143/143` backend test suite green (all assertions including `RB-01`–`RB-04`, `EDGE1-RCP-`, `DUPLICATE_IGNORED`, `GREATEST()`, clamped `stock_delta`, pre-egress PII scrubbing, fail-fast secrets, RBAC/path confinement). |
| **C3-02** | Frontend TypeScript Domain, Portal, Curricula, Campus-Life, AI & Offline Client Unit Suite | `npx tsx --test src/utils/*.test.ts` | **PASS (Verified)** | None — full `91/91` TypeScript unit tests passed, including `isDemoLoginEnabled()` production gating, SQLCipher encryption config, UUIDv4 outbox serialization, and `edu-ye.online` dual-endpoint switching. |
| **C3-03** | Alembic Single-Head Migrations (`alembic_control`: `0002_external_db_and_domains`; `alembic_tenant`: `0001`→`0011_ai_copilot_suite`) | Static DAG verifier in `deploy/verify_release_gates.sh` (`0002_external_db_and_domains` & `0001 -> 0003 -> 0004 -> 0005 -> 0006 -> 0007 -> 0008 -> 0009 -> 0010 -> 0011_ai_copilot_suite`) | **PASS (Static DAG Verified)** / **WAIVER-01 (Live `alembic heads`)** | Execute `alembic -c backend/alembic_control.ini heads` & `alembic -c backend/alembic_tenant.ini heads` inside the VPS (`199.247.0.53`) `api` container (`--mode live`). |
| **C3-04** | Production Secret, Demo-Login, CORS & Server-Side AI Key Hygiene | `validate_production_secrets()` in `backend/app/main.py` lifespan + `backend/.env.example` (`APP_ENV=production`, `ALLOW_DEMO_LOGIN=false`, no `*` CORS, server-side `GEMINI_API_KEY`) + `isDemoLoginEnabled()` | **PASS (Verified)** | Confirm real VPS `backend/.env` (`BASE_DOMAIN=edu-ye.online`) passes `execute_phase_c3_cutover.sh --mode live` secret validator with zero `CHANGE_ME*` values. |
| **C3-05** | Non-Root Docker, Nginx `/media/` Hardening, `*.edu-ye.online` Routing & `audit_logs` Immutability | `backend/Dockerfile` (`USER appuser`), `deploy/nginx/default.conf` (`*.edu-ye.online`, 403 script block, `autoindex off`, `nosniff`, `sandbox;` CSP, HSTS), `trg_audit_logs_immutable` + `trg_immutable_ai_audit_events` | **PASS (Verified)** | Confirm `nginx -t` and live `curl -I https://future-academy-ye.edu-ye.online/media/...` headers during DNS cutover to `199.247.0.53`. |
| **C3-06** | Next.js Production Build (`frontend/`) & Strict `src/` vs. `frontend/` Separation | `cd frontend && npx next typegen && npx tsc --noEmit && npm run build` + `0` cross-imports check | **PASS (Separation & Preview Build)** / **WAIVER-02 (`PENDING_STAGING_HOST`)** | Preview `tsc --noEmit` & Vite build passed with 0 errors and 0 cross-imports; run Next.js build inside VPS CI (`deploy/verify_release_gates.sh`) where `frontend/node_modules` is installed. |
| **C3-07** | Docker Compose Config (`prod` & `edge` including `ollama` `ai-edge` internal-only profile) | `docker compose -f deploy/docker-compose.prod.yml config -q` & `docker-compose.edge.yml config -q` | **WAIVER-03 (`PENDING_STAGING_HOST`)** | Docker CLI/daemon is absent in preview container; run via `execute_phase_c3_cutover.sh --mode live` on VPS (`199.247.0.53`). |
| **C3-08** | Encrypted AES-256 `.dump.enc` + `.sha256` Restore Drill & S3/R2 Mirror | `backend/scripts/verify_restore_drill.py` + `backend/offsite_s3_r2_sync.py` | **PASS (Real OpenSSL AES-256 + SHA-256 Round-Trip)** / **WAIVER-04 (Live `pg_restore` + S3/R2)** | Real OpenSSL AES-256-CBC + SHA-256 decrypt/verify/shred verified locally (`exit 0`). Run live `pg_restore` against `tenant_restore_drill_stage` on `199.247.0.53` verifying `SUM(debit) == SUM(credit)`. |
| **C3-09** | Hybrid Edge Receipts (`EDGE1-RCP-...`), `DUPLICATE_IGNORED` Sync Replay & Offline Clients (`mobile_app/` + `desktop_app/`) | `backend/app/modules/sync/cloud_sync_router.py` + `mobile_app/` (Flutter Android `.apk`/`.aab`) + `desktop_app/` (Windows `.exe` Inno Setup) + `deploy/ci_build_standalone_clients.yml` | **PASS (Core, Scripts & Tests Verified)** / **WAIVER-05 (Live Campus Edge & Signed Binaries)** | Build signed Android `.apk`/`.aab` & Windows `.exe` via `deploy/ci_build_standalone_clients.yml` and confirm live `EDGE-CAMPUS-1` replay against `https://sanaa-public-01.edu-ye.online/api/v1/sync/push` returns `DUPLICATE_IGNORED`. |
| **C3-10** | 72-Hour Legacy Read-Only Standby & `RB-01`–`RB-04` Live Monitoring | `backend/scripts/post_cutover_audit.py` (every 4h for 72h) + `docs/10_LIVE_RELEASE_CUTOVER_RUNBOOK.md` | **WAIVER-06 (`PENDING_GO_LIVE_WINDOW`)** | Keep legacy spreadsheets/SIS read-only from `T+0` to `T+72h`; abort/rollback immediately if any `RB-01`–`RB-04` trigger fires. |

---

## 2. Production DNS & VPS Cutover Baseline (`edu-ye.online` → `199.247.0.53`)

| DNS Record | Type | Target | Purpose |
| --- | --- | --- | --- |
| `edu-ye.online` | `A` | `199.247.0.53` | Root SaaS portal & Super Admin console |
| `*.edu-ye.online` | `A` | `199.247.0.53` | Wildcard multi-tenant routing (`future-academy-ye.edu-ye.online`, `sanaa-public-01.edu-ye.online`) |
| `meet.edu-ye.online` | `A` | `199.247.0.53` | Self-hosted Jitsi Live Classroom & Parent-Teacher Conferences |
| `cname.edu-ye.online` | `A` | `199.247.0.53` | CNAME target for arbitrary school custom domains (e.g., `erp.schoolname.edu.ye`) |

---

## 3. Live VPS Execution Procedure (`199.247.0.53` — Zero-Waiver Promotion)

Run on the **Production/Staging VPS (`199.247.0.53`)** where Docker, PostgreSQL 16 + PgBouncer (`statement_cache_size=0`), `frontend/node_modules`, and `backend/.env` (`BASE_DOMAIN=edu-ye.online`) exist to close **WAIVER-01 through WAIVER-05** prior to opening live traffic:

```bash
# 1. Confirm production secrets & domain in backend/.env (chmod 600)
#    Required: APP_ENV=production, ALLOW_DEMO_LOGIN=false, COOKIE_SECURE=true,
#    BASE_DOMAIN=edu-ye.online, CORS_ALLOWED_ORIGINS=https://edu-ye.online,https://future-academy-ye.edu-ye.online,https://sanaa-public-01.edu-ye.online
#    strong JWT_SECRET_KEY, TENANT_DB_ENCRYPTION_KEY, PLATFORM_ADMIN_API_KEY,
#    PAYMENT_WEBHOOK_SECRET, GEMINI_API_KEY (server-side only), BACKUP_ENCRYPTION_PASSPHRASE.

# 2. Take a fresh encrypted backup of the pilot database
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python3 backup_all_tenants.py --tier daily

# 3. Execute full release gates & Phase C3->E6 cutover verification (zero skipped gates)
set -a && source backend/.env && set +a
bash deploy/verify_release_gates.sh
bash deploy/execute_phase_c3_cutover.sh \
  --mode live \
  --enc-file /var/backups/school-erp/daily/tenant_future_academy_ye.dump.enc \
  --target-db tenant_restore_drill_stage \
  --source-students 420 \
  --source-invoices 840 \
  --source-journal-lines 2520 \
  --evidence-dir /var/log/school-erp/e6-signoff-$(date -u +%Y%m%d)
```

### Mandatory Pre-DNS Go/No-Go Checks
1. `deploy/verify_release_gates.sh` ends with `ALL RELEASE GATES PASSED` (single heads `0002_external_db_and_domains` & `0011_ai_copilot_suite`, zero failures, zero skips).
2. `stage2_restore_drill.json` reports `"ready_for_cutover": true`, `"checksum_verified": true`, `"decryption_verified": true`, `"parity_passed": true`, `"trial_balance_balanced": true`, `"gl_imbalance": "0.00"`, and `"s3_mirror_verified": true`.
3. `stage3_post_cutover_audit.json` reports `"overall_status": "HEALTHY"`, `"read_only": true`, zero `rollback_triggers_fired`, `sanaa-public-01` `"edge_receipt_prefix_ok": true`, and `"outbox_dead_letter": 0`.
4. `python3 manage.py verify-isolation` returns exit code `0` confirming strict Database-per-Tenant isolation.

---

## 4. 72-Hour Pilot Cutover & Rollback Watch (`RB-01`–`RB-04`)

During the 72-hour stabilization window (`T+0` through `T+72h`), keep legacy school records online in **read-only standby** and run the read-only audit CLI every 4 hours:

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file backend/.env exec -T api \
  python3 scripts/post_cutover_audit.py \
    --max-edge-lag-minutes 15 \
    --max-dead-letters 0 \
    --max-p95-latency-ms 200 \
    --json
```

| Rollback Trigger | Condition | Automated Action / Commander Response |
| --- | --- | --- |
| **RB-01** | Unbalanced General Ledger (`ABS(SUM(debit) - SUM(credit)) > 0.00`) | Freeze writes immediately (`503` / tenant `SUSPENDED`), capture forensic backup, restore verified `.dump.enc`. |
| **RB-02** | Cross-Tenant Routing Mismatch (`current_database() != expected db_name`) | Halt Nginx traffic immediately, run `manage.py verify-isolation`, flush Redis tenant cache, revert release tag. |
| **RB-03** | CRUD API / DB P95 Latency `> 200ms` sustained `>= 5 minutes` | Inspect PgBouncer transaction pool (`statement_cache_size=0`), slow queries, and rollback image tag if regression persists. |
| **RB-04** | `trg_audit_logs_immutable` or `trg_immutable_ai_audit_events` missing/disabled | Halt writes immediately, restore trigger DDL from migration `0001`/`0004`/`0011`, audit log integrity. |

---

## 5. Formal Release Sign-Off Block (`edu-ye.online` / `199.247.0.53`)

| Role | Name | Verification Scope | Decision (`APPROVE` / `HOLD`) | Timestamp (UTC) |
| --- | --- | --- | --- | --- |
| Release Cutover Commander (SRE) | ________________________ | `C3-01`–`C3-10`, `edu-ye.online` → `199.247.0.53` | ________________ | _______________ |
| Financial Systems / DBA Lead | ________________________ | `530.00 YER/USD`, Balanced GL, `0011` Restore Parity | ________________ | _______________ |
| Security / Applied AI Lead | ________________________ | Secrets, PII Pre-Egress Gate, Edge Ollama-Only, `/media/` 403 | ________________ | _______________ |
| Offline Clients & Pilot School Ops | ________________________ | Flutter `.apk`/`.aab`, Windows `.exe`, `EDGE1-RCP-` Sync, 72h Standby | ________________ | _______________ |
