import { useMemo, useState } from 'react';
import {
  CheckCircle2,
  Container,
  Globe,
  Play,
  ShieldCheck,
  Terminal,
  XCircle,
} from 'lucide-react';
import {
  EDGE_STACK_SERVICES,
  PROD_STACK_SERVICES,
  resolveNginxRoute,
  runTenantIsolationAudit,
  simulateFleetMigration,
  type FleetTenantTarget,
  type TenantMigrationLogEntry,
} from '../utils/devopsInfraLogic';
import type { TenantRecord } from '../utils/schemaParser';

interface DevOpsInfraViewProps {
  tenants: TenantRecord[];
  onOpenFile: (fileId: string) => void;
}

const FILE_SHORTCUTS = [
  { id: 'devops-dockerfile', label: 'backend/Dockerfile' },
  { id: 'devops-manage-py', label: 'backend/manage.py' },
  { id: 'devops-compose-prod', label: 'docker-compose.prod.yml' },
  { id: 'devops-compose-edge', label: 'docker-compose.edge.yml' },
  { id: 'devops-nginx-conf', label: 'nginx/default.conf' },
  { id: 'devops-backup-cron', label: 'setup_backup_cron.sh' },
];

export function DevOpsInfraView({ tenants, onOpenFile }: DevOpsInfraViewProps) {
  const [stackMode, setStackMode] = useState<'prod' | 'edge'>('prod');
  const [batchSize, setBatchSize] = useState(2);
  const [targetRevision, setTargetRevision] = useState('0002_cms_comms_and_audit');
  const [fleetTargets, setFleetTargets] = useState<FleetTenantTarget[]>(() =>
    tenants.map((t) => ({
      id: t.id,
      slug: t.slug,
      customDomain: t.customDomain,
      dbHost: t.dbHost,
      dbPort: t.dbPort,
      dbName: t.dbName,
      dbUser: `usr_${t.slug.replace(/-/g, '_')}`,
      dbSslMode: t.dbSslMode,
      status: t.status,
      schemaVersion: '0001_init_tenant_schema',
    })),
  );
  const [migrationLogs, setMigrationLogs] = useState<TenantMigrationLogEntry[]>([]);
  const [isolationAudit, setIsolationAudit] = useState(() =>
    runTenantIsolationAudit(
      tenants.map((t) => ({
        id: t.id,
        slug: t.slug,
        customDomain: t.customDomain,
        dbHost: t.dbHost,
        dbPort: t.dbPort,
        dbName: t.dbName,
        dbUser: `usr_${t.slug.replace(/-/g, '_')}`,
        dbSslMode: t.dbSslMode,
        status: t.status,
        schemaVersion: '0001_init_tenant_schema',
      })),
    ),
  );
  const [nginxHost, setNginxHost] = useState('erp.alnoor.edu.ye');
  const [nginxPath, setNginxPath] = useState('/api/v1/branding/public');

  const routeResult = useMemo(
    () => resolveNginxRoute(nginxHost, nginxPath),
    [nginxHost, nginxPath],
  );

  const stackServices = stackMode === 'prod' ? PROD_STACK_SERVICES : EDGE_STACK_SERVICES;

  function handleRunFleetMigration() {
    const res = simulateFleetMigration(fleetTargets, {
      batchSize,
      targetRevision,
    });
    setFleetTargets(res.updatedTenants);
    setMigrationLogs(res.logs);
    setIsolationAudit(runTenantIsolationAudit(res.updatedTenants));
  }

  function handleRunIsolationAudit() {
    setIsolationAudit(runTenantIsolationAudit(fleetTargets));
  }

  return (
    <div className="space-y-6">
      {/* Header + Artifact Shortcuts */}
      <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Deployment Stacks, Fleet CLI (manage.py) &amp; Nginx v2 Reverse Proxy
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Production Cloud SaaS &amp; Campus Edge Docker Compose topologies, Python 3.12 WeasyPrint/Arabic
              image, batched tenant migrations, isolation auditing, and custom-domain routing.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {FILE_SHORTCUTS.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => onOpenFile(f.id)}
                className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 whitespace-nowrap"
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-4 text-xs">
          <div>
            <div className="text-slate-500">Backend Runtime</div>
            <div className="mt-0.5 font-semibold text-slate-900">Python 3.12-slim + WeasyPrint</div>
          </div>
          <div>
            <div className="text-slate-500">PgBouncer Mode</div>
            <div className="mt-0.5 font-mono font-semibold text-slate-900">transaction (500 conn)</div>
          </div>
          <div>
            <div className="text-slate-500">Registered Routers</div>
            <div className="mt-0.5 font-semibold text-emerald-700">15/15 verified in main.py</div>
          </div>
          <div>
            <div className="text-slate-500">Offsite Mirror Script</div>
            <div className="mt-0.5 font-mono font-semibold text-slate-900">offsite_s3_r2_sync.py</div>
          </div>
        </div>
      </div>

      {/* Fleet CLI: migrate-all-tenants + verify-isolation */}
      <div className="grid gap-6 lg:grid-cols-12">
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-5 lg:col-span-7 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Terminal className="h-4 w-4 shrink-0 text-[#1E3A8A]" aria-hidden="true" />
              <h3 className="text-sm font-semibold text-slate-900">
                Fleet CLI: python manage.py migrate-all-tenants
              </h3>
            </div>
            <button
              type="button"
              onClick={handleRunFleetMigration}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A8A] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#1E3A8A]/90 whitespace-nowrap"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              Run Batched Migration
            </button>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 text-xs">
            <div>
              <label htmlFor="fleet-batch-size" className="block font-medium text-slate-700">
                Batch Size (--batch-size)
              </label>
              <input
                id="fleet-batch-size"
                type="number"
                min={1}
                max={25}
                value={batchSize}
                onChange={(e) => setBatchSize(Number(e.target.value) || 1)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 font-mono"
              />
            </div>
            <div>
              <label htmlFor="fleet-target-rev" className="block font-medium text-slate-700">
                Target Alembic Head Revision
              </label>
              <select
                id="fleet-target-rev"
                value={targetRevision}
                onChange={(e) => setTargetRevision(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono"
              >
                <option value="0001_init_tenant_schema">0001_init_tenant_schema</option>
                <option value="0002_cms_comms_and_audit">0002_cms_comms_and_audit</option>
              </select>
            </div>
          </div>

          <div className="rounded-md bg-slate-900 px-3.5 py-2.5 font-mono text-[11px] text-slate-200 overflow-x-auto">
            $ python backend/manage.py migrate-all-tenants --batch-size {batchSize}
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="pb-2 pe-3 text-start font-medium">Tenant &amp; Direct PG Target</th>
                  <th className="pb-2 px-3 text-start font-medium whitespace-nowrap">Batch</th>
                  <th className="pb-2 px-3 text-start font-medium whitespace-nowrap">Revision</th>
                  <th className="pb-2 ps-3 text-start font-medium whitespace-nowrap">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {migrationLogs.length === 0 ? (
                  fleetTargets.map((t) => (
                    <tr key={t.id}>
                      <td className="py-2.5 pe-3">
                        <div className="font-mono font-semibold text-slate-900">{t.slug}</div>
                        <div className="font-mono text-[11px] text-slate-500 break-all">
                          {t.dbName}@{t.dbHost === 'pgbouncer' ? 'postgres:5432' : `${t.dbHost}:${t.dbPort}`}
                        </div>
                      </td>
                      <td className="py-2.5 px-3 text-slate-400 whitespace-nowrap">—</td>
                      <td className="py-2.5 px-3 font-mono text-slate-700 whitespace-nowrap">
                        {t.schemaVersion ?? 'none'}
                      </td>
                      <td className="py-2.5 ps-3 text-slate-500 whitespace-nowrap">
                        {t.status === 'ACTIVE' ? 'READY' : `SKIPPED (${t.status})`}
                      </td>
                    </tr>
                  ))
                ) : (
                  migrationLogs.map((log) => (
                    <tr key={log.id}>
                      <td className="py-2.5 pe-3">
                        <div className="font-mono font-semibold text-slate-900">{log.slug}</div>
                        <div className="font-mono text-[11px] text-slate-500 break-all">
                          {log.directTarget}
                        </div>
                      </td>
                      <td className="py-2.5 px-3 font-mono tabular-nums whitespace-nowrap">
                        #{log.batchNumber}
                      </td>
                      <td className="py-2.5 px-3 font-mono text-slate-800 whitespace-nowrap">
                        {log.toRevision}
                      </td>
                      <td className="py-2.5 ps-3 font-semibold whitespace-nowrap">
                        <span
                          className={
                            log.status === 'SUCCEEDED' ? 'text-emerald-700' : 'text-rose-700'
                          }
                        >
                          {log.status} ({log.durationMs}ms)
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Isolation Audit */}
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-5 lg:col-span-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-700" aria-hidden="true" />
              <h3 className="text-sm font-semibold text-slate-900">
                verify-isolation Audit
              </h3>
            </div>
            <button
              type="button"
              onClick={handleRunIsolationAudit}
              className="rounded-md border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Run verify-isolation
            </button>
          </div>

          <div
            className={`flex items-center gap-2 rounded-md border px-3 py-2 text-xs font-medium ${
              isolationAudit.passed
                ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                : 'border-rose-200 bg-rose-50 text-rose-800'
            }`}
          >
            {isolationAudit.passed ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
            ) : (
              <XCircle className="h-4 w-4 shrink-0 text-rose-700" aria-hidden="true" />
            )}
            <span>
              {isolationAudit.passed
                ? `Strict Database-per-Tenant isolation verified across ${isolationAudit.checkedCount} tenant(s).`
                : `${isolationAudit.violations.length} isolation violation(s) detected.`}
            </span>
          </div>

          <ul className="divide-y divide-slate-100 text-xs">
            {isolationAudit.perTenant.map((item) => (
              <li key={item.slug} className="flex items-center justify-between gap-2 py-2.5">
                <div className="min-w-0">
                  <div className="font-mono font-semibold text-slate-900">{item.slug}</div>
                  <div className="truncate font-mono text-[11px] text-slate-500">
                    {item.directTarget}
                  </div>
                </div>
                <span
                  className={`shrink-0 font-mono text-xs font-semibold ${
                    item.status === 'PASS'
                      ? 'text-emerald-700'
                      : item.status === 'SKIPPED'
                        ? 'text-slate-500'
                        : 'text-rose-700'
                  }`}
                >
                  {item.status}
                </span>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {/* Docker Compose Topology Switcher (Prod vs Edge) */}
      <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Container className="h-4 w-4 text-[#1E3A8A]" aria-hidden="true" />
            <h3 className="text-sm font-semibold text-slate-900">
              Container Stack Topology
            </h3>
          </div>
          <div
            role="tablist"
            aria-label="Docker Compose stack mode"
            className="inline-flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1 text-xs"
          >
            <button
              type="button"
              role="tab"
              aria-selected={stackMode === 'prod'}
              onClick={() => setStackMode('prod')}
              className={`rounded-md px-3 py-1.5 font-medium ${
                stackMode === 'prod' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
              }`}
            >
              Cloud Prod (docker-compose.prod.yml)
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={stackMode === 'edge'}
              onClick={() => setStackMode('edge')}
              className={`rounded-md px-3 py-1.5 font-medium ${
                stackMode === 'edge' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
              }`}
            >
              Campus Edge (EDGE_MODE=true)
            </button>
          </div>
        </div>

        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {stackServices.map((svc) => (
            <div key={svc.name} className="min-w-0 rounded-lg border border-slate-200 p-3.5 text-xs space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-sm font-bold text-slate-900">{svc.name}</span>
                <span className="font-mono text-[11px] text-slate-500">{svc.ports}</span>
              </div>
              <div className="font-mono text-[11px] text-[#1E3A8A] break-all">{svc.imageOrBuild}</div>
              <p className="text-slate-600 leading-relaxed">{svc.role}</p>
              {svc.volumes.length > 0 && (
                <div className="border-t border-slate-100 pt-2 font-mono text-[11px] text-slate-500 break-all">
                  {svc.volumes.join(' · ')}
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Nginx v2 Custom Domain & /media/ Router Simulator */}
      <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Globe className="h-4 w-4 text-[#0D9488]" aria-hidden="true" />
          <h3 className="text-sm font-semibold text-slate-900">
            Nginx v2 Reverse Proxy Tester (Wildcard Subdomains, Custom Domains &amp; /media/)
          </h3>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 text-xs">
          <div>
            <label htmlFor="nginx-host-input" className="block font-medium text-slate-700">
              Incoming Host Header
            </label>
            <input
              id="nginx-host-input"
              value={nginxHost}
              onChange={(e) => setNginxHost(e.target.value)}
              placeholder="erp.schoolname.edu.ye or alnoor.erpdomain.com"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 font-mono"
            />
          </div>
          <div>
            <label htmlFor="nginx-path-input" className="block font-medium text-slate-700">
              Request Path
            </label>
            <input
              id="nginx-path-input"
              value={nginxPath}
              onChange={(e) => setNginxPath(e.target.value)}
              placeholder="/media/alnoor/logo.png or /api/v1/sync/push"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 font-mono"
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-2 text-xs">
          <button
            type="button"
            onClick={() => {
              setNginxHost('alnoor-academy.erpdomain.com');
              setNginxPath('/dashboard');
            }}
            className="rounded-md border border-slate-200 px-2.5 py-1 text-slate-700 hover:bg-slate-50"
          >
            Wildcard Next.js
          </button>
          <button
            type="button"
            onClick={() => {
              setNginxHost('erp.schoolname.edu.ye');
              setNginxPath('/media/alnoor-academy/branding/logo.png');
            }}
            className="rounded-md border border-slate-200 px-2.5 py-1 text-slate-700 hover:bg-slate-50"
          >
            Custom Domain /media/
          </button>
          <button
            type="button"
            onClick={() => {
              setNginxHost('erp.schoolname.edu.ye');
              setNginxPath('/api/v1/sync/push');
            }}
            className="rounded-md border border-slate-200 px-2.5 py-1 text-slate-700 hover:bg-slate-50"
          >
            Custom Domain Sync API
          </button>
        </div>

        <div className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 sm:grid-cols-3 text-xs">
          <div>
            <div className="text-slate-500">Matched Nginx Block</div>
            <div className="mt-1 font-mono font-semibold text-slate-900 break-all">
              {routeResult.matchedLocation}
            </div>
          </div>
          <div>
            <div className="text-slate-500">Upstream Target</div>
            <div className="mt-1 font-mono font-semibold text-[#1E3A8A]">
              {routeResult.upstream}
            </div>
          </div>
          <div>
            <div className="text-slate-500">Tenant Resolution Mode</div>
            <div className="mt-1 font-mono font-semibold text-emerald-700">
              {routeResult.tenantLookupMode}
              {routeResult.tenantIdentifier ? ` (${routeResult.tenantIdentifier})` : ''}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
