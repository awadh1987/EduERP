/**
 * Pure domain logic for Phase 7: Infrastructure, Fleet CLI (`manage.py`),
 * Tenant Isolation Audits, and Nginx v2 Wildcard/Custom-Domain Routing.
 */

export interface FleetTenantTarget {
  id: string;
  slug: string;
  customDomain: string | null;
  dbHost: string;
  dbPort: number;
  dbName: string;
  dbUser: string;
  dbSslMode: string;
  status: 'ACTIVE' | 'SUSPENDED' | 'PROVISIONING' | 'ARCHIVED';
  schemaVersion: string | null;
}

export interface TenantMigrationLogEntry {
  id: string;
  tenantId: string;
  slug: string;
  batchNumber: number;
  directTarget: string;
  fromRevision: string | null;
  toRevision: string;
  status: 'SUCCEEDED' | 'FAILED' | 'SKIPPED';
  durationMs: number;
  errorMessage?: string;
}

export interface IsolationAuditResult {
  passed: boolean;
  checkedCount: number;
  violations: string[];
  perTenant: Array<{
    slug: string;
    directTarget: string;
    uniqueDb: boolean;
    notControlPlane: boolean;
    noControlPlaneLeak: boolean;
    alembicVersionPresent: boolean;
    status: 'PASS' | 'FAIL' | 'SKIPPED';
  }>;
}

export interface NginxRouteResolution {
  host: string;
  path: string;
  matchedLocation: string;
  upstream: string;
  tenantLookupMode: 'WILDCARD_SUBDOMAIN' | 'CUSTOM_DOMAIN' | 'STATIC_MEDIA' | 'PLATFORM_ROOT';
  tenantIdentifier: string | null;
  headers: Record<string, string>;
  websocketUpgrade: boolean;
}

export interface ComposeServiceSummary {
  name: string;
  imageOrBuild: string;
  role: string;
  ports: string;
  volumes: string[];
  keyEnv: string[];
}

export const PROD_STACK_SERVICES: ComposeServiceSummary[] = [
  {
    name: 'postgres',
    imageOrBuild: 'postgres:16-alpine',
    role: 'Primary Control Plane & Managed Tenant PostgreSQL cluster',
    ports: 'internal:5432',
    volumes: ['pg_data:/var/lib/postgresql/data'],
    keyEnv: ['POSTGRES_DB=erp_control_plane', 'POSTGRES_USER', 'POSTGRES_PASSWORD'],
  },
  {
    name: 'pgbouncer',
    imageOrBuild: 'edoburu/pgbouncer:1.22.1-p0',
    role: 'Transaction-mode connection pooler (500 clients / 40 pool size)',
    ports: 'internal:6432',
    volumes: [],
    keyEnv: ['POOL_MODE=transaction', 'MAX_CLIENT_CONN=500', 'AUTH_TYPE=scram-sha-256'],
  },
  {
    name: 'redis',
    imageOrBuild: 'redis:7-alpine',
    role: 'Tenant metadata cache & Celery broker (AOF persistence)',
    ports: 'internal:6379',
    volumes: ['redis_data:/data'],
    keyEnv: ['--appendonly yes', '--maxmemory-policy noeviction'],
  },
  {
    name: 'api',
    imageOrBuild: 'build: ../backend/Dockerfile',
    role: 'FastAPI/Uvicorn 4-worker API + WeasyPrint Arabic PDFs + 15 routers',
    ports: 'internal:8000',
    volumes: ['media_data:/app/media', 'backup_data:/var/backups/school-erp'],
    keyEnv: ['EDGE_MODE=false', 'env_file: ../backend/.env'],
  },
  {
    name: 'worker',
    imageOrBuild: 'build: ../backend/Dockerfile',
    role: 'Celery worker (notifications, batch report cards, S3/R2 backups)',
    ports: 'internal',
    volumes: ['media_data:/app/media', 'backup_data:/var/backups/school-erp'],
    keyEnv: ['celery -A app.worker.celery_app worker -Q default,notifications,reports,backups'],
  },
  {
    name: 'frontend',
    imageOrBuild: 'node:20-alpine (Next.js App Router)',
    role: 'Bilingual RTL/LTR portals & server-proxied Super Admin UI',
    ports: 'internal:3000',
    volumes: ['../frontend:/app'],
    keyEnv: ['INTERNAL_API_URL=http://api:8000', 'PLATFORM_ADMIN_API_KEY'],
  },
  {
    name: 'nginx',
    imageOrBuild: 'nginx:1.27-alpine',
    role: 'Wildcard + custom domain TLS reverse proxy & /media/ static server',
    ports: '80:80, 443:443',
    volumes: ['./nginx/default.conf:/etc/nginx/conf.d/default.conf:ro', 'media_data:/app/media:ro'],
    keyEnv: ['server_name _ *.erpdomain.com erp.schoolname.edu.ye'],
  },
];

export const EDGE_STACK_SERVICES: ComposeServiceSummary[] = [
  {
    name: 'postgres-edge',
    imageOrBuild: 'postgres:16-alpine',
    role: 'Autonomous local Campus PostgreSQL DB (up to 14 days offline)',
    ports: 'campus_lan:5432',
    volumes: ['edge_pg_data:/var/lib/postgresql/data'],
    keyEnv: ['POSTGRES_DB=tenant_edge_local', 'EDGE_DB_USER', 'EDGE_DB_PASSWORD'],
  },
  {
    name: 'redis-edge',
    imageOrBuild: 'redis:7-alpine',
    role: 'Local cache & task coordination on campus LAN',
    ports: 'campus_lan:6379',
    volumes: ['edge_redis_data:/data'],
    keyEnv: ['--appendonly yes'],
  },
  {
    name: 'api-edge',
    imageOrBuild: 'build: ../backend/Dockerfile',
    role: 'FastAPI running in EDGE_MODE=true with campus LAN alias "api"',
    ports: 'campus_lan:8000',
    volumes: ['edge_media_data:/app/media', 'edge_backup_data:/var/backups/school-erp'],
    keyEnv: ['EDGE_MODE=true', 'EDGE_NODE_ID=campus-01-edge', 'EDGE_TENANT_DB_URL'],
  },
  {
    name: 'sync-agent',
    imageOrBuild: 'build: ../backend/Dockerfile',
    role: 'Deterministic outbox push & delta pull daemon (edge_agent.py)',
    ports: 'outbound HTTPS',
    volumes: ['edge_sync_state:/var/lib/eduerp'],
    keyEnv: ['CLOUD_SYNC_URL', 'EDGE_SYNC_TOKEN', 'EDGE_SYNC_STATE_FILE'],
  },
  {
    name: 'frontend-edge',
    imageOrBuild: 'node:20-alpine (Next.js App Router)',
    role: 'Local RTL/LTR web portals on campus LAN alias "frontend"',
    ports: 'campus_lan:3000',
    volumes: ['../frontend:/app'],
    keyEnv: ['INTERNAL_API_URL=http://api-edge:8000', 'NEXT_PUBLIC_BASE_DOMAIN=campus.local'],
  },
  {
    name: 'nginx-edge',
    imageOrBuild: 'nginx:1.27-alpine',
    role: 'LAN HTTP reverse proxy routing /api/v1/, /media/, and / on port 80',
    ports: '80:80',
    volumes: ['./nginx/default.conf:/etc/nginx/conf.d/default.conf:ro', 'edge_media_data:/app/media:ro'],
    keyEnv: ['upstream api:8000 -> api-edge', 'upstream frontend:3000 -> frontend-edge'],
  },
];

export function resolveDirectPostgresHost(dbHost: string, dbPort: number): { host: string; port: number } {
  if (dbHost === 'pgbouncer' || dbHost === 'pgbouncer-prod') {
    return { host: 'postgres', port: 5432 };
  }
  return { host: dbHost, port: dbPort };
}

export function simulateFleetMigration(
  tenants: FleetTenantTarget[],
  options: {
    batchSize: number;
    targetRevision: string;
    failSlug?: string | null;
  },
): {
  logs: TenantMigrationLogEntry[];
  updatedTenants: FleetTenantTarget[];
  succeededCount: number;
  failedCount: number;
} {
  const safeBatch = Math.max(1, Math.min(25, Math.floor(options.batchSize || 1)));
  const active = tenants.filter((t) => t.status === 'ACTIVE');
  const logs: TenantMigrationLogEntry[] = [];
  const nextVersions = new Map<string, string>();

  for (let i = 0; i < active.length; i += safeBatch) {
    const batchNumber = Math.floor(i / safeBatch) + 1;
    const chunk = active.slice(i, i + safeBatch);
    for (const tenant of chunk) {
      const direct = resolveDirectPostgresHost(tenant.dbHost, tenant.dbPort);
      const isFailure = Boolean(options.failSlug && options.failSlug === tenant.slug);
      const durationMs = 140 + ((tenant.slug.length * 37) % 260);
      if (isFailure) {
        logs.push({
          id: `mig-${tenant.slug}-${batchNumber}`,
          tenantId: tenant.id,
          slug: tenant.slug,
          batchNumber,
          directTarget: `${tenant.dbName}@${direct.host}:${direct.port}`,
          fromRevision: tenant.schemaVersion,
          toRevision: options.targetRevision,
          status: 'FAILED',
          durationMs,
          errorMessage: `Simulated migration lock timeout on ${tenant.dbName}`,
        });
      } else {
        nextVersions.set(tenant.id, options.targetRevision);
        logs.push({
          id: `mig-${tenant.slug}-${batchNumber}`,
          tenantId: tenant.id,
          slug: tenant.slug,
          batchNumber,
          directTarget: `${tenant.dbName}@${direct.host}:${direct.port}`,
          fromRevision: tenant.schemaVersion,
          toRevision: options.targetRevision,
          status: 'SUCCEEDED',
          durationMs,
        });
      }
    }
  }

  const updatedTenants = tenants.map((t) => {
    const nextRev = nextVersions.get(t.id);
    return nextRev ? { ...t, schemaVersion: nextRev } : t;
  });

  return {
    logs,
    updatedTenants,
    succeededCount: logs.filter((l) => l.status === 'SUCCEEDED').length,
    failedCount: logs.filter((l) => l.status === 'FAILED').length,
  };
}

export function runTenantIsolationAudit(
  tenants: FleetTenantTarget[],
  options?: { leakedTablesBySlug?: Record<string, string[]> },
): IsolationAuditResult {
  const violations: string[] = [];
  const seenTargets = new Map<string, string>();
  const perTenant: IsolationAuditResult['perTenant'] = [];
  const controlPlaneTables = new Set([
    'tenants',
    'platform_users',
    'platform_audit_logs',
    'tenant_migrations',
    'edge_sync_nodes',
  ]);

  for (const t of tenants) {
    const direct = resolveDirectPostgresHost(t.dbHost, t.dbPort);
    const key = `${direct.host.toLowerCase()}:${direct.port}/${t.dbName.toLowerCase()}`;
    const notControlPlane = t.dbName.toLowerCase() !== 'erp_control_plane';
    const uniqueDb = !seenTargets.has(key);

    if (!notControlPlane) {
      violations.push(`${t.slug}: points directly to erp_control_plane`);
    }
    if (!uniqueDb) {
      violations.push(`${t.slug}: shares isolated database ${key} with '${seenTargets.get(key)}'`);
    } else {
      seenTargets.set(key, t.slug);
    }

    if (t.status !== 'ACTIVE') {
      perTenant.push({
        slug: t.slug,
        directTarget: `${t.dbName}@${direct.host}:${direct.port}`,
        uniqueDb,
        notControlPlane,
        noControlPlaneLeak: true,
        alembicVersionPresent: Boolean(t.schemaVersion),
        status: uniqueDb && notControlPlane ? 'SKIPPED' : 'FAIL',
      });
      continue;
    }

    const extraTables = options?.leakedTablesBySlug?.[t.slug] ?? [];
    const leaked = extraTables.filter((tbl) => controlPlaneTables.has(tbl));
    const noControlPlaneLeak = leaked.length === 0;
    const alembicVersionPresent = Boolean(t.schemaVersion);

    if (!noControlPlaneLeak) {
      violations.push(`${t.slug}: control-plane tables found in tenant DB: ${leaked.join(', ')}`);
    }
    if (!alembicVersionPresent) {
      violations.push(`${t.slug}: missing alembic_version_tenant revision`);
    }

    const ok = uniqueDb && notControlPlane && noControlPlaneLeak && alembicVersionPresent;
    perTenant.push({
      slug: t.slug,
      directTarget: `${t.dbName}@${direct.host}:${direct.port}`,
      uniqueDb,
      notControlPlane,
      noControlPlaneLeak,
      alembicVersionPresent,
      status: ok ? 'PASS' : 'FAIL',
    });
  }

  return {
    passed: violations.length === 0,
    checkedCount: tenants.length,
    violations,
    perTenant,
  };
}

export function resolveNginxRoute(
  rawHost: string,
  rawPath: string,
  baseDomain = 'erpdomain.com',
): NginxRouteResolution {
  const host = rawHost.trim().toLowerCase().split(':')[0] || 'alnoor-academy.erpdomain.com';
  const path = rawPath.trim().startsWith('/') ? rawPath.trim() : `/${rawPath.trim()}`;
  const base = baseDomain.toLowerCase();

  let tenantLookupMode: NginxRouteResolution['tenantLookupMode'] = 'CUSTOM_DOMAIN';
  let tenantIdentifier: string | null = host;

  if (host === base || host === `www.${base}` || host === `admin.${base}` || host === `api.${base}`) {
    tenantLookupMode = 'PLATFORM_ROOT';
    tenantIdentifier = null;
  } else if (host.endsWith(`.${base}`)) {
    tenantLookupMode = 'WILDCARD_SUBDOMAIN';
    tenantIdentifier = host.slice(0, -(base.length + 1));
  }

  if (path.startsWith('/media/')) {
    return {
      host,
      path,
      matchedLocation: 'location /media/',
      upstream: 'static alias /app/media/ (autoindex off)',
      tenantLookupMode: 'STATIC_MEDIA',
      tenantIdentifier,
      websocketUpgrade: false,
      headers: {
        'Cache-Control': 'public, max-age=604800, immutable',
        'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox;",
      },
    };
  }

  const isBackendApi = /^\/(api\/v1|control\/v1|health|healthz|docs|openapi\.json)(\/|$)/.test(path);
  if (isBackendApi) {
    return {
      host,
      path,
      matchedLocation: 'location ~ ^/(api/v1|control/v1|health|healthz|docs|openapi\\.json)',
      upstream: 'http://fastapi_backend (api:8000)',
      tenantLookupMode,
      tenantIdentifier,
      websocketUpgrade: true,
      headers: {
        Host: host,
        'X-Forwarded-Host': host,
        'X-Forwarded-Proto': 'https',
        'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
      },
    };
  }

  return {
    host,
    path,
    matchedLocation: 'location /',
    upstream: 'http://nextjs_frontend (frontend:3000)',
    tenantLookupMode,
    tenantIdentifier,
    websocketUpgrade: true,
    headers: {
      Host: host,
      'X-Forwarded-Host': host,
      'X-Forwarded-Proto': 'https',
      Upgrade: '$http_upgrade',
      Connection: '$connection_upgrade',
    },
  };
}
