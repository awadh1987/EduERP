import { useMemo, useState } from 'react';
import { FASTAPI_ENDPOINTS, REGISTERED_ROUTERS } from '../data/phase1Artifacts';

interface RouterRegistryViewProps {
  onOpenFile: (fileId: string) => void;
}

const ROUTER_FILE_MAP: Record<string, string> = {
  branding_router: 'router-branding',
  comms_router: 'router-comms',
  super_admin_router: 'router-admin-cms',
  cms_router: 'router-admin-cms',
  school_backup_router: 'router-backup',
  super_admin_backup_router: 'router-backup',
  auth_router: 'router-auth',
  sis_router: 'router-sis',
  academics_router: 'router-academics',
  attendance_router: 'router-attendance',
  lms_router: 'router-lms',
  finance_router: 'router-finance',
  hr_router: 'router-hr',
  operations_router: 'router-operations',
  cloud_sync_router: 'router-sync',
};

const METHOD_COLOR_MAP: Record<string, string> = {
  GET: 'text-emerald-700',
  POST: 'text-[#1E3A8A]',
  PUT: 'text-amber-700',
  PATCH: 'text-amber-700',
};

export function RouterRegistryView({ onOpenFile }: RouterRegistryViewProps) {
  const [planeFilter, setPlaneFilter] = useState<'All' | 'Control Plane' | 'Tenant Plane'>('All');
  const [routerFilter, setRouterFilter] = useState<string>('All');
  const [methodFilter, setMethodFilter] = useState<string>('All');

  const filteredEndpoints = useMemo(() => {
    return FASTAPI_ENDPOINTS.filter((ep) => {
      if (planeFilter !== 'All' && ep.plane !== planeFilter) return false;
      if (routerFilter !== 'All' && ep.routerName !== routerFilter) return false;
      if (methodFilter !== 'All' && ep.method !== methodFilter) return false;
      return true;
    });
  }, [planeFilter, routerFilter, methodFilter]);

  return (
    <div className="space-y-6">
      {/* Registered Routers Grid parsed directly from backend/app/main.py */}
      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              FastAPI Registered Routers in backend/app/main.py
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Parsed directly from app.include_router(...) calls in the generated FastAPI entrypoint.
            </p>
          </div>
          <button
            type="button"
            onClick={() => onOpenFile('app-main')}
            className="rounded-lg border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap shrink-0 hover:bg-slate-50"
          >
            Inspect main.py
          </button>
        </div>

        <div className="grid grid-cols-1 divide-y divide-slate-200 sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-3">
          {REGISTERED_ROUTERS.map((routerName) => {
            const count = FASTAPI_ENDPOINTS.filter((e) => e.routerName === routerName).length;
            const isActive = routerFilter === routerName;
            return (
              <div
                key={routerName}
                className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4 sm:border-r last:border-r-0"
              >
                <div className="min-w-0">
                  <div className="truncate font-mono text-sm font-semibold text-slate-900">
                    {routerName}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-500 tabular-nums">
                    Registered · {count} routes
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    aria-label={`Filter ${routerName} routes`}
                    onClick={() => setRouterFilter(isActive ? 'All' : routerName)}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap transition-colors ${
                      isActive
                        ? 'bg-[#1E3A8A] text-white'
                        : 'border border-slate-200 text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    {isActive ? 'Filtered' : 'Filter'}
                  </button>
                  {ROUTER_FILE_MAP[routerName] && (
                    <button
                      type="button"
                      aria-label={`Open ${routerName} source`}
                      onClick={() => onOpenFile(ROUTER_FILE_MAP[routerName])}
                      className="text-xs font-medium text-[#1E3A8A] hover:underline whitespace-nowrap"
                    >
                      Source
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Filter endpoints by architectural plane"
          className="inline-flex items-center gap-1 rounded-lg bg-slate-200/70 p-1"
        >
          {(['All', 'Control Plane', 'Tenant Plane'] as const).map((p) => (
            <button
              key={p}
              type="button"
              role="tab"
              aria-selected={planeFilter === p}
              onClick={() => setPlaneFilter(p)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap shrink-0 transition-colors ${
                planeFilter === p
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {p}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="method-select" className="text-xs font-medium text-slate-600">
            Method
          </label>
          <select
            id="method-select"
            value={methodFilter}
            onChange={(e) => setMethodFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 focus:border-[#1E3A8A] focus:outline-none"
          >
            <option value="All">All Methods</option>
            <option value="GET">GET</option>
            <option value="POST">POST</option>
            <option value="PUT">PUT</option>
            <option value="PATCH">PATCH</option>
          </select>

          {routerFilter !== 'All' && (
            <button
              type="button"
              onClick={() => setRouterFilter('All')}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Clear Router ({routerFilter})
            </button>
          )}
        </div>
      </div>

      {/* Endpoint Catalog Table */}
      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50/70 text-xs font-medium text-slate-500">
              <tr>
                <th className="px-5 py-3">Method</th>
                <th className="px-4 py-3">Endpoint Path</th>
                <th className="px-4 py-3">Router &amp; Plane</th>
                <th className="px-4 py-3">Auth / Resolution</th>
                <th className="px-5 py-3">Behavior</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredEndpoints.map((ep) => (
                <tr key={`${ep.method}-${ep.path}`} className="hover:bg-slate-50/80">
                  <td className="px-5 py-3 font-mono text-xs font-semibold">
                    <span className={METHOD_COLOR_MAP[ep.method] ?? 'text-slate-700'}>
                      {ep.method}
                    </span>
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-900">{ep.path}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">
                    <div className="font-mono font-medium text-slate-800">{ep.routerName}</div>
                    <div className="text-slate-500">{ep.plane}</div>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600">{ep.authScope}</td>
                  <td className="px-5 py-3 text-xs text-slate-600">{ep.summary}</td>
                </tr>
              ))}
              {filteredEndpoints.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-5 py-8 text-center text-sm text-slate-500">
                    No endpoints match the selected filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
