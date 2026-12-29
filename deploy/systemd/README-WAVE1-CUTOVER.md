# Wave 1 Maintenance-Window Cutover Guide (`SCH-HIGH-012`, `SCH-HIGH-014`, Nginx & App Reload)

Live systemd units and shared services were **not** restarted during Wave 1 remediation to avoid disrupting production traffic across the 8-app host. Execute the steps below during an approved maintenance window.

## 1. Activate Wave 1 Code & Nginx Changes
```bash
# 1. Verify Nginx config (already passed during Wave 1) and reload
nginx -t && systemctl reload nginx

# 2. Rebuild Next.js production bundle (middleware.ts, layout.tsx, page.tsx, dashboard/page.tsx, route.ts)
cd /opt/school-erp/frontend && nice -n 10 npm run build

# 3. Restart ONLY school-erp units
systemctl restart school-erp-api school-erp-worker school-erp-web
```

## 2. Apply Least-Privilege Systemd Hardening (`SCH-HIGH-014`)
```bash
# 1. Create dedicated unprivileged system account
useradd --system --home-dir /opt/school-erp --shell /usr/sbin/nologin schoolerp

# 2. Transfer ownership (keep .env readable only by root:schoolerp 0640)
chown -R schoolerp:schoolerp /opt/school-erp/media /opt/school-erp/backups /opt/school-erp/frontend/.next
chown schoolerp:schoolerp /opt/school-erp/backend/celerybeat-schedule
chown root:schoolerp /opt/school-erp/backend/.env && chmod 640 /opt/school-erp/backend/.env
chown -R schoolerp:schoolerp /opt/school-erp/backend /opt/school-erp/.venv /opt/school-erp/frontend

# 3. Install hardened unit files (back up originals first!)
for u in api web worker backup; do
  cp /etc/systemd/system/school-erp-${u}.service /root/school-erp-${u}.service.pre-wave1.bak
  cp /opt/school-erp/deploy/systemd/school-erp-${u}.service.hardened /etc/systemd/system/school-erp-${u}.service
done

systemctl daemon-reload
systemctl restart school-erp-api school-erp-worker school-erp-web
systemd-analyze security school-erp-api school-erp-web school-erp-worker
```

> **Note:** For `school-erp-backup.service`, confirm `school_erp_admin` in `backend/.env` has read/dump privileges on `erp_control_plane`, `tenant_alwaha`, and `tenant_msu` so `pg_dump` runs cleanly without `root`.

## 3. Cut Over `school-erp` to PgBouncer (`SCH-HIGH-012`)
Wave 1 code already enforces LRU capping (`TENANT_ENGINE_MAX_CACHED=40`), honors per-tenant `db_pool_size`/`db_max_overflow`, and auto-evicts engines when DB metadata fingerprints change across workers.
To stop bypassing PgBouncer on `127.0.0.1:6432`:
1. Confirm `school_erp_admin`, `usr_alwaha`, and `usr_msu` are present with `scram-sha-256` entries in `/etc/pgbouncer/userlist.txt` (coordinate with host DBA — shared PgBouncer!).
2. Update `CONTROL_DATABASE_URL` in `/opt/school-erp/backend/.env` from `:5432` to `:6432` (leave `POSTGRES_ADMIN_URL` on `:5432` for DDL/backups).
3. Update `db_port = 6432` on managed-cluster tenants (`alwaha`, `msu`) in `erp_control_plane.tenants` (and adjust `db_pool_size = 2, db_max_overflow = 3` per tenant since PgBouncer handles multiplexing).
4. Set `TENANT_DB_POOL_SIZE=2` and `TENANT_DB_MAX_OVERFLOW=3` in `/opt/school-erp/backend/.env`.
5. Restart `school-erp-api` and `school-erp-worker`, then verify connectivity and idle counts in `pg_stat_activity`.

## 4. Rollback
Restore any `.bak` file from `/opt/school-erp/COMPREHENSIVE-SYSTEM-AUDIT/AUDIT-2026-12-29-2131/remediation-backups/<FINDING_ID>/` and revert `/root/school-erp-*.service.pre-wave1.bak`, then run `systemctl daemon-reload && systemctl restart school-erp-api school-erp-worker school-erp-web` and `nginx -t && systemctl reload nginx`.
