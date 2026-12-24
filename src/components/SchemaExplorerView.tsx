import { useMemo, useState } from 'react';
import { Copy, Check, Search } from 'lucide-react';
import { CONTROL_SCHEMA, TENANT_SCHEMA } from '../data/phase1Artifacts';
import type { ParsedTable } from '../utils/schemaParser';

interface SchemaExplorerViewProps {
  onOpenMigrationFile: (fileId: string) => void;
}

export function SchemaExplorerView({ onOpenMigrationFile }: SchemaExplorerViewProps) {
  const [plane, setPlane] = useState<'control' | 'tenant'>('control');
  const [selectedDomain, setSelectedDomain] = useState<string>('All');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedTableName, setSelectedTableName] = useState<string>('tenants');
  const [showRawSql, setShowRawSql] = useState(false);
  const [copiedSql, setCopiedSql] = useState(false);

  const activeSchema = plane === 'control' ? CONTROL_SCHEMA : TENANT_SCHEMA;

  const domains = useMemo(() => {
    const seen = new Set<string>();
    for (const tbl of activeSchema.tables) {
      seen.add(tbl.domain);
    }
    return ['All', ...Array.from(seen)];
  }, [activeSchema]);

  const filteredTables = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return activeSchema.tables.filter((tbl) => {
      if (selectedDomain !== 'All' && tbl.domain !== selectedDomain) return false;
      if (!q) return true;
      if (tbl.name.toLowerCase().includes(q)) return true;
      if (tbl.domain.toLowerCase().includes(q)) return true;
      return tbl.columns.some((c) => c.name.toLowerCase().includes(q) || c.dataType.toLowerCase().includes(q));
    });
  }, [activeSchema, selectedDomain, searchQuery]);

  const selectedTable: ParsedTable | undefined = useMemo(() => {
    return (
      filteredTables.find((t) => t.name === selectedTableName) ??
      filteredTables[0] ??
      activeSchema.tables[0]
    );
  }, [filteredTables, selectedTableName, activeSchema]);

  const tableTriggers = useMemo(() => {
    if (!selectedTable) return [];
    return activeSchema.triggers.filter((trg) => trg.table === selectedTable.name);
  }, [activeSchema, selectedTable]);

  function handlePlaneSwitch(nextPlane: 'control' | 'tenant') {
    setPlane(nextPlane);
    setSelectedDomain('All');
    setSearchQuery('');
    setShowRawSql(false);
    setSelectedTableName(nextPlane === 'control' ? 'tenants' : 'campuses');
  }

  async function handleCopySql(sql: string) {
    try {
      await navigator.clipboard.writeText(sql);
      setCopiedSql(true);
      window.setTimeout(() => setCopiedSql(false), 1800);
    } catch {
      setCopiedSql(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Top Architecture Summary Strip */}
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-slate-200 bg-slate-200 lg:grid-cols-4">
        <div className="bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Control Plane Tables</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-semibold text-slate-900 tabular-nums">
              {CONTROL_SCHEMA.tables.length}
            </span>
            <span className="text-xs text-slate-500">erp_control_plane</span>
          </div>
        </div>
        <div className="bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Isolated Tenant Tables</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-semibold text-slate-900 tabular-nums">
              {TENANT_SCHEMA.tables.length}
            </span>
            <span className="text-xs text-slate-500">tenant_&#123;school_id&#125;</span>
          </div>
        </div>
        <div className="bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Database Audit Triggers</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-semibold text-slate-900 tabular-nums">
              {CONTROL_SCHEMA.triggers.length + TENANT_SCHEMA.triggers.length}
            </span>
            <span className="text-xs text-slate-500">Immutable append-only</span>
          </div>
        </div>
        <div className="bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Indexed Lookups</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-semibold text-slate-900 tabular-nums">
              {CONTROL_SCHEMA.indexes.length + TENANT_SCHEMA.indexes.length}
            </span>
            <span className="text-xs text-slate-500">B-Tree &amp; Partial</span>
          </div>
        </div>
      </div>

      {/* Plane Selector & Search Toolbar */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div
          role="tablist"
          aria-label="Database Plane Selector"
          className="inline-flex w-fit items-center gap-1 rounded-lg bg-slate-200/70 p-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={plane === 'control'}
            onClick={() => handlePlaneSwitch('control')}
            className={`rounded-md px-3.5 py-2 text-sm font-medium whitespace-nowrap shrink-0 transition-colors ${
              plane === 'control'
                ? 'bg-white text-slate-900 shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Control Plane ({CONTROL_SCHEMA.tables.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={plane === 'tenant'}
            onClick={() => handlePlaneSwitch('tenant')}
            className={`rounded-md px-3.5 py-2 text-sm font-medium whitespace-nowrap shrink-0 transition-colors ${
              plane === 'tenant'
                ? 'bg-white text-slate-900 shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Isolated Tenant DB ({TENANT_SCHEMA.tables.length})
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-[260px] flex-1 sm:flex-initial">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
            />
            <input
              type="search"
              aria-label="Filter tables or columns"
              placeholder="Search tables or columns..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-[#1E3A8A] focus:outline-none focus:ring-2 focus:ring-[#1E3A8A]/15"
            />
          </div>
          <button
            type="button"
            onClick={() =>
              onOpenMigrationFile(plane === 'control' ? 'mig-control-0001' : 'mig-tenant-0001')
            }
            className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 whitespace-nowrap shrink-0 hover:bg-slate-50 hover:text-slate-900"
          >
            Open Migration Script
          </button>
        </div>
      </div>

      {/* Domain Filter Bar */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-200 pb-3">
        {domains.map((dom) => {
          const active = selectedDomain === dom;
          return (
            <button
              key={dom}
              type="button"
              onClick={() => setSelectedDomain(dom)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap shrink-0 transition-colors ${
                active
                  ? 'bg-[#1E3A8A] text-white'
                  : 'text-slate-600 hover:bg-slate-200/60 hover:text-slate-900'
              }`}
            >
              {dom}
            </button>
          );
        })}
      </div>

      {/* Split Master-Detail Schema Inspector */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Table Directory */}
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-4">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50/70 px-4 py-3">
            <h2 className="text-sm font-semibold text-slate-900">
              {plane === 'control' ? 'erp_control_plane' : 'tenant_{school_id}'}
            </h2>
            <span className="font-mono text-xs text-slate-500 tabular-nums">
              {filteredTables.length} {filteredTables.length === 1 ? 'table' : 'tables'}
            </span>
          </div>

          {filteredTables.length === 0 ? (
            <div className="px-5 py-10 text-center">
              <p className="text-sm font-medium text-slate-700">No matching tables found</p>
              <p className="mt-1 text-xs text-slate-500">
                Try clearing your search query or switching domain filters.
              </p>
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('');
                  setSelectedDomain('All');
                }}
                className="mt-4 rounded-lg border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Reset Filters
              </button>
            </div>
          ) : (
            <ul className="max-h-[560px] divide-y divide-slate-100 overflow-y-auto">
              {filteredTables.map((tbl) => {
                const isSelected = selectedTable?.name === tbl.name;
                return (
                  <li key={tbl.name}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedTableName(tbl.name);
                        setShowRawSql(false);
                      }}
                      className={`flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition-colors ${
                        isSelected
                          ? 'bg-[#1E3A8A]/6 text-[#1E3A8A]'
                          : 'text-slate-700 hover:bg-slate-50'
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="truncate font-mono text-sm font-medium">{tbl.name}</div>
                        <div className="mt-0.5 truncate text-xs text-slate-500">{tbl.domain}</div>
                      </div>
                      <span className="font-mono text-xs text-slate-500 tabular-nums shrink-0">
                        {tbl.columns.length} cols
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {/* Selected Table Specification */}
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-8">
          {selectedTable ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 px-5 py-4">
                <div>
                  <h3 className="font-mono text-lg font-semibold text-slate-900">
                    {selectedTable.name}
                  </h3>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                    <span>{selectedTable.domain}</span>
                    <span aria-hidden="true">·</span>
                    <span className="tabular-nums">{selectedTable.columns.length} columns</span>
                    <span aria-hidden="true">·</span>
                    <span className="tabular-nums">
                      {(() => {
                        const fkCount = selectedTable.columns.filter((c) => c.references).length;
                        return `${fkCount} ${fkCount === 1 ? 'foreign key' : 'foreign keys'}`;
                      })()}
                    </span>
                    {tableTriggers.length > 0 && (
                      <>
                        <span aria-hidden="true">·</span>
                        <span className="font-medium text-emerald-700">
                          {tableTriggers.length} audit trigger
                        </span>
                      </>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setShowRawSql((prev) => !prev)}
                    className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap shrink-0 hover:bg-slate-50"
                  >
                    {showRawSql ? 'Show Columns' : 'View DDL'}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleCopySql(selectedTable.rawSql)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap shrink-0 hover:bg-slate-50"
                  >
                    {copiedSql ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
                        Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                        Copy DDL
                      </>
                    )}
                  </button>
                </div>
              </div>

              {showRawSql ? (
                <pre className="max-h-[520px] overflow-auto bg-slate-950 p-5 font-mono text-xs leading-relaxed text-slate-100">
                  <code>{selectedTable.rawSql}</code>
                </pre>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50/70 text-xs font-medium text-slate-500">
                      <tr>
                        <th className="px-5 py-2.5">Column</th>
                        <th className="px-4 py-2.5">Type</th>
                        <th className="px-4 py-2.5">Nullability</th>
                        <th className="px-4 py-2.5">Keys &amp; References</th>
                        <th className="px-5 py-2.5">Default</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {selectedTable.columns.map((col) => {
                        const keyNotes: string[] = [];
                        if (col.isPrimaryKey) keyNotes.push('PK');
                        if (col.isUnique) keyNotes.push('UNIQUE');
                        if (col.references) keyNotes.push(`FK -> ${col.references}`);

                        return (
                          <tr key={col.name} className="hover:bg-slate-50/80">
                            <td className="px-5 py-2.5 font-mono text-xs font-medium text-slate-900">
                              {col.name}
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs text-slate-600">
                              {col.dataType}
                            </td>
                            <td className="px-4 py-2.5 text-xs text-slate-600">
                              {col.nullable ? 'Nullable' : 'NOT NULL'}
                            </td>
                            <td className="px-4 py-2.5 font-mono text-xs text-[#1E3A8A]">
                              {keyNotes.length > 0 ? keyNotes.join(' · ') : '—'}
                            </td>
                            <td
                              title={col.defaultValue ?? undefined}
                              className="max-w-[220px] truncate px-5 py-2.5 font-mono text-xs text-slate-500"
                            >
                              {col.defaultValue ?? '—'}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>

                  {(selectedTable.constraints.length > 0 || tableTriggers.length > 0) && (
                    <div className="border-t border-slate-200 bg-slate-50/50 px-5 py-4 space-y-3">
                      {selectedTable.constraints.length > 0 && (
                        <div>
                          <h4 className="text-xs font-semibold text-slate-700">Table Constraints</h4>
                          <ul className="mt-1.5 space-y-1 font-mono text-xs text-slate-600">
                            {selectedTable.constraints.map((c, idx) => (
                              <li key={idx}>{c}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {tableTriggers.length > 0 && (
                        <div>
                          <h4 className="text-xs font-semibold text-slate-700">
                            Attached PostgreSQL Triggers
                          </h4>
                          <ul className="mt-1.5 space-y-1 font-mono text-xs text-emerald-800">
                            {tableTriggers.map((trg) => (
                              <li key={trg.name}>
                                {trg.name} · {trg.timing} · {trg.functionName}()
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
