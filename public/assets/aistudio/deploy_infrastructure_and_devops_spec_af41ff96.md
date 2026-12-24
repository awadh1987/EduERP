# Deployment, Infrastructure & DevOps Specification (`school-erp-saas`)

This specification supplies the missing deployment, fleet-management, and reverse-proxy files identified in `GAP_AUDIT_AND_REMEDIATION_PLAN.md` so the platform can run cleanly in **Cloud SaaS**, **Self-Hosted On-Premises**, and **Hybrid Campus Edge** modes.

## Target Files in Monorepo
- `backend/Dockerfile`
- `backend/manage.py`
- `deploy/docker-compose.prod.yml`
- `deploy/docker-compose.edge.yml`
- `deploy/nginx/default.conf`
- `deploy/setup_backup_cron.sh`

---

## 1. `backend/Dockerfile`
Includes system libraries required by **WeasyPrint** and Arabic RTL shaping (`fonts-noto-core`).

```dockerfile
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libcairo2 \
    libgdk-pixbuf-2.0-0 \
    libffi-dev \
    shared-mime-info \
    fonts-noto-core \
    postgresql-client \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
```

---

## 2. `backend/manage.py`
CLI runner for fleet-wide tenant migrations, seeding, and schema verification.

```python
from __future__ import annotations

import asyncio
import os
import subprocess
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

CONTROL_DB_URL = os.getenv(
    "CONTROL_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@pgbouncer:6432/erp_control_plane",
)


async def migrate_all_tenants() -> None:
    engine = create_async_engine(CONTROL_DB_URL, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, slug, db_host, db_port, db_name, db_user, db_password_encrypted
                        FROM tenants
                        WHERE status = 'ACTIVE'
                        ORDER BY slug
                        """
                    )
                )
            ).mappings().all()

        for row in rows:
            slug = row["slug"]
            password = os.getenv("TENANT_DB_PASSWORD", row["db_password_encrypted"])
            sync_url = (
                f"postgresql://{row['db_user']}:{password}"
                f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
            )
            env = os.environ.copy()
            env["TENANT_DATABASE_URL"] = sync_url
            print(f"[migrate] Applying alembic_tenant head -> {slug} ({row['db_name']})")
            res = subprocess.run(
                ["alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
                env=env,
                check=False,
            )
            if res.returncode != 0:
                print(f"[ERROR] Migration failed for tenant {slug}", file=sys.stderr)
                sys.exit(res.returncode)
    finally:
        await engine.dispose()
    print("[migrate] All active tenants are at head revision.")


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python manage.py [migrate-all-tenants]")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "migrate-all-tenants":
        asyncio.run(migrate_all_tenants())
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)


if __name__ == "__main__":
    main()
```

---

## 3. `deploy/docker-compose.prod.yml`
Production Cloud SaaS stack with Nginx, Next.js frontend, FastAPI API, Celery worker, PostgreSQL, PgBouncer (Transaction Mode), and Redis.

```yaml
services:
  postgres:
    image: postgres:16-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-postgres}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-postgres}
      POSTGRES_DB: erp_control_plane
    volumes:
      - pg_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-postgres}"]
      interval: 10s
      timeout: 5s
      retries: 5

  pgbouncer:
    image: edoburu/pgbouncer:1.22.1-p0
    restart: unless-stopped
    depends_on:
      postgres:
        condition: service_healthy
    environment:
      DB_HOST: postgres
      DB_PORT: 5432
      DB_USER: ${POSTGRES_USER:-postgres}
      DB_PASSWORD: ${POSTGRES_PASSWORD:-postgres}
      POOL_MODE: transaction
      MAX_CLIENT_CONN: 500
      DEFAULT_POOL_SIZE: 40

  redis:
    image: redis:7-alpine
    restart: unless-stopped
    volumes:
      - redis_data:/data

  api:
    build:
      context: ../backend
      dockerfile: Dockerfile
    restart: unless-stopped
    env_file:
      - ../backend/.env
    depends_on:
      - pgbouncer
      - redis
    volumes:
      - media_data:/var/lib/school-erp/media
      - backup_data:/var/lib/school-erp/backups

  worker:
    build:
      context: ../backend
      dockerfile: Dockerfile
    restart: unless-stopped
    command: ["celery", "-A", "app.worker.celery_app", "worker", "--loglevel=info"]
    env_file:
      - ../backend/.env
    depends_on:
      - pgbouncer
      - redis
    volumes:
      - media_data:/var/lib/school-erp/media
      - backup_data:/var/lib/school-erp/backups

  frontend:
    image: node:20-alpine
    working_dir: /app
    restart: unless-stopped
    command: sh -c "npm ci && npm run build && npm run start"
    volumes:
      - ../frontend:/app
    environment:
      NEXT_PUBLIC_API_BASE_URL: ${NEXT_PUBLIC_API_BASE_URL:-http://api:8000}

  nginx:
    image: nginx:1.27-alpine
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
    depends_on:
      - api
      - frontend
    volumes:
      - ./nginx/default.conf:/etc/nginx/conf.d/default.conf:ro
      - media_data:/var/lib/school-erp/media:ro

volumes:
  pg_data:
  redis_data:
  media_data:
  backup_data:
```

---

## 4. `deploy/docker-compose.edge.yml`
Lightweight local **Campus Edge** stack for offline continuity up to 14 days.

```yaml
services:
  postgres-edge:
    image: postgres:16-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: ${EDGE_DB_USER:-edge_user}
      POSTGRES_PASSWORD: ${EDGE_DB_PASSWORD:-edge_pass}
      POSTGRES_DB: ${EDGE_DB_NAME:-tenant_edge_local}
    volumes:
      - edge_pg_data:/var/lib/postgresql/data

  redis-edge:
    image: redis:7-alpine
    restart: unless-stopped

  api-edge:
    build:
      context: ../backend
      dockerfile: Dockerfile
    restart: unless-stopped
    environment:
      DEPLOYMENT_MODE: HYBRID_EDGE
      EDGE_NODE_ID: ${EDGE_NODE_ID:-campus-01-edge}
      TENANT_DATABASE_URL: postgresql+asyncpg://${EDGE_DB_USER:-edge_user}:${EDGE_DB_PASSWORD:-edge_pass}@postgres-edge:5432/${EDGE_DB_NAME:-tenant_edge_local}
      REDIS_URL: redis://redis-edge:6379/0
    ports:
      - "8000:8000"
    depends_on:
      - postgres-edge
      - redis-edge

  sync-agent:
    build:
      context: ../backend
      dockerfile: Dockerfile
    restart: unless-stopped
    command: ["python", "edge_agent.py"]
    environment:
      EDGE_NODE_ID: ${EDGE_NODE_ID:-campus-01-edge}
      CLOUD_SYNC_URL: ${CLOUD_SYNC_URL:-https://erp.schoolname.edu.ye/api/v1/sync/push}
      EDGE_API_TOKEN: ${EDGE_API_TOKEN}
      LOCAL_DATABASE_URL: postgresql+asyncpg://${EDGE_DB_USER:-edge_user}:${EDGE_DB_PASSWORD:-edge_pass}@postgres-edge:5432/${EDGE_DB_NAME:-tenant_edge_local}
    depends_on:
      - api-edge

volumes:
  edge_pg_data:
```

---

## 5. `deploy/nginx/default.conf` (v2 — Custom Domains & `/media/`)
```nginx
upstream fastapi_backend {
    server api:8000;
}

upstream nextjs_frontend {
    server frontend:3000;
}

server {
    listen 80;
    server_name _;

    client_max_body_size 25M;

    # Tenant-scoped media assets (logos, favicons, stamps, bank transfer slips)
    location /media/ {
        alias /var/lib/school-erp/media/;
        expires 7d;
        add_header Cache-Control "public, max-age=604800";
        autoindex off;
    }

    # FastAPI endpoints & control plane
    location ~ ^/(api|control|healthz|docs|openapi\.json) {
        proxy_pass http://fastapi_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }

    # Next.js App Router frontend (wildcard subdomains + custom domains)
    location / {
        proxy_pass http://nextjs_frontend;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

---

## 6. `deploy/setup_backup_cron.sh`
Installs an automated daily encrypted backup & S3/R2 off-site mirror cron job.

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="${1:-/opt/school-erp-saas}"
CRON_SCHEDULE="${2:-0 2 * * *}"
LOG_FILE="/var/log/school-erp-backup.log"

CRON_CMD="${CRON_SCHEDULE} cd ${REPO_DIR}/backend && /usr/bin/env python3 backup_and_recovery_manager.py backup-all >> ${LOG_FILE} 2>&1 && /usr/bin/env python3 offsite_s3_r2_sync.py >> ${LOG_FILE} 2>&1"

(crontab -l 2>/dev/null | grep -v "backup_and_recovery_manager.py"; echo "${CRON_CMD}") | crontab -

echo "Installed daily backup & S3/R2 sync cron: ${CRON_SCHEDULE}"
echo "Logs will be written to: ${LOG_FILE}"
```