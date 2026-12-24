import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  resolveDirectPostgresHost,
  resolveNginxRoute,
  runTenantIsolationAudit,
  simulateFleetMigration,
  type FleetTenantTarget,
} from './devopsInfraLogic';

const ROOT = process.cwd();

function readProjectFile(relPath: string): string {
  return fs.readFileSync(path.join(ROOT, relPath), 'utf8');
}

const SAMPLE_TENANTS: FleetTenantTarget[] = [
  {
    id: 't-1',
    slug: 'alnoor-academy',
    customDomain: 'erp.alnoor.edu.ye',
    dbHost: 'pgbouncer',
    dbPort: 6432,
    dbName: 'tenant_alnoor_academy',
    dbUser: 'usr_alnoor_academy',
    dbSslMode: 'prefer',
    status: 'ACTIVE',
    schemaVersion: '0001_init_tenant_schema',
  },
  {
    id: 't-2',
    slug: 'sanaa-public-01',
    customDomain: null,
    dbHost: 'pgbouncer',
    dbPort: 6432,
    dbName: 'tenant_sanaa_public_01',
    dbUser: 'usr_sanaa_public_01',
    dbSslMode: 'prefer',
    status: 'ACTIVE',
    schemaVersion: '0001_init_tenant_schema',
  },
  {
    id: 't-3',
    slug: 'aden-college-eng',
    customDomain: 'portal.aden-eng.edu.ye',
    dbHost: 'db.aden-eng.edu.ye',
    dbPort: 5432,
    dbName: 'eduerp_aden_college',
    dbUser: 'eduerp_svc',
    dbSslMode: 'verify-full',
    status: 'SUSPENDED',
    schemaVersion: '0001_init_tenant_schema',
  },
];

test('simulateFleetMigration batches active tenants, bypasses PgBouncer, and records failure cleanly', () => {
  assert.deepEqual(resolveDirectPostgresHost('pgbouncer', 6432), { host: 'postgres', port: 5432 });
  assert.deepEqual(resolveDirectPostgresHost('db.aden-eng.edu.ye', 5432), {
    host: 'db.aden-eng.edu.ye',
    port: 5432,
  });

  const res = simulateFleetMigration(SAMPLE_TENANTS, {
    batchSize: 1,
    targetRevision: '0002_cms_comms_and_audit',
    failSlug: 'sanaa-public-01',
  });

  assert.equal(res.logs.length, 2); // SUSPENDED tenant skipped
  assert.equal(res.succeededCount, 1);
  assert.equal(res.failedCount, 1);
  assert.equal(res.logs[0].batchNumber, 1);
  assert.equal(res.logs[0].directTarget, 'tenant_alnoor_academy@postgres:5432');
  assert.equal(res.logs[1].batchNumber, 2);
  assert.equal(res.logs[1].status, 'FAILED');
  assert.equal(
    res.updatedTenants.find((t) => t.slug === 'alnoor-academy')?.schemaVersion,
    '0002_cms_comms_and_audit',
  );
  assert.equal(
    res.updatedTenants.find((t) => t.slug === 'sanaa-public-01')?.schemaVersion,
    '0001_init_tenant_schema',
  );
});

test('runTenantIsolationAudit passes isolated fleet and flags shared DBs or control-plane leakage', () => {
  const clean = runTenantIsolationAudit(SAMPLE_TENANTS);
  assert.equal(clean.passed, true);
  assert.equal(clean.violations.length, 0);

  const dirty = runTenantIsolationAudit(
    [
      ...SAMPLE_TENANTS,
      {
        ...SAMPLE_TENANTS[0],
        id: 't-dup',
        slug: 'rogue-school',
      },
    ],
    {
      leakedTablesBySlug: {
        'sanaa-public-01': ['platform_audit_logs'],
      },
    },
  );
  assert.equal(dirty.passed, false);
  assert.ok(dirty.violations.some((v) => v.includes('shares isolated database')));
  assert.ok(dirty.violations.some((v) => v.includes('platform_audit_logs')));
});

test('resolveNginxRoute handles wildcard subdomains, custom domains, /media/ assets, and FastAPI endpoints', () => {
  const wildcard = resolveNginxRoute('alnoor-academy.erpdomain.com', '/dashboard');
  assert.equal(wildcard.tenantLookupMode, 'WILDCARD_SUBDOMAIN');
  assert.equal(wildcard.tenantIdentifier, 'alnoor-academy');
  assert.match(wildcard.upstream, /nextjs_frontend/);

  const customApi = resolveNginxRoute('erp.schoolname.edu.ye', '/api/v1/sync/push');
  assert.equal(customApi.tenantLookupMode, 'CUSTOM_DOMAIN');
  assert.equal(customApi.tenantIdentifier, 'erp.schoolname.edu.ye');
  assert.match(customApi.upstream, /fastapi_backend/);

  const media = resolveNginxRoute('erp.schoolname.edu.ye', '/media/alnoor/logo.png');
  assert.equal(media.tenantLookupMode, 'STATIC_MEDIA');
  assert.equal(media.headers['X-Content-Type-Options'], 'nosniff');
});

test('Phase 7 deployment files, Fleet CLI, boto3 requirement, and 15 routers satisfy contract', () => {
  const dockerfile = readProjectFile('backend/Dockerfile');
  assert.match(dockerfile, /FROM python:3\.12-slim/);
  assert.match(dockerfile, /libpango-1\.0-0/);
  assert.match(dockerfile, /libcairo2/);
  assert.match(dockerfile, /fonts-noto-core/);
  assert.match(dockerfile, /postgresql-client/);
  assert.match(dockerfile, /openssl/);
  assert.match(dockerfile, /requirements\.txt/);

  const reqs = readProjectFile('backend/requirements.txt');
  assert.match(reqs, /^boto3/m);

  const managePy = readProjectFile('backend/manage.py');
  assert.match(managePy, /migrate-all-tenants/);
  assert.match(managePy, /provision-tenant/);
  assert.match(managePy, /verify-isolation/);
  assert.match(managePy, /tenant_migrations/);
  assert.match(managePy, /alembic_tenant\.ini/);

  const prodCompose = readProjectFile('deploy/docker-compose.prod.yml');
  for (const svc of ['postgres:', 'pgbouncer:', 'redis:', 'api:', 'worker:', 'frontend:', 'nginx:']) {
    assert.ok(prodCompose.includes(svc), `Missing service ${svc} in docker-compose.prod.yml`);
  }
  assert.match(prodCompose, /POOL_MODE:\s*transaction/);
  assert.match(prodCompose, /\/var\/backups\/school-erp/);
  assert.match(prodCompose, /\/app\/media/);

  const edgeCompose = readProjectFile('deploy/docker-compose.edge.yml');
  assert.match(edgeCompose, /EDGE_MODE:\s*"true"/);
  assert.match(edgeCompose, /postgres-edge:/);
  assert.match(edgeCompose, /edge_agent\.py/);
  assert.match(edgeCompose, /nginx-edge:/);

  const nginxConf = readProjectFile('deploy/nginx/default.conf');
  assert.match(nginxConf, /\*\.erpdomain\.com/);
  assert.match(nginxConf, /erp\.schoolname\.edu\.ye/);
  assert.match(nginxConf, /location \/media\//);
  assert.match(nginxConf, /Strict-Transport-Security/);
  assert.match(nginxConf, /proxy_set_header Upgrade \$http_upgrade;/);

  const cronSh = readProjectFile('deploy/setup_backup_cron.sh');
  assert.match(cronSh, /offsite_s3_r2_sync\.py/);
  assert.doesNotMatch(cronSh, /offisite_s3_r2_sync/);

  const mainPy = readProjectFile('backend/app/main.py');
  for (const routerName of [
    'branding_router',
    'comms_router',
    'super_admin_router',
    'cms_router',
    'school_backup_router',
    'super_admin_backup_router',
    'auth_router',
    'sis_router',
    'academics_router',
    'attendance_router',
    'lms_router',
    'finance_router',
    'hr_router',
    'operations_router',
    'cloud_sync_router',
  ]) {
    assert.ok(
      mainPy.includes(`app.include_router(${routerName})`),
      `Expected ${routerName} registered in backend/app/main.py`,
    );
  }
  assert.match(mainPy, /@app\.get\("\/healthz"/);
});
