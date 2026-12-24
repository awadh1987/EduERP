import { useMemo, useState } from 'react';
import { Check, Copy, Download, Search } from 'lucide-react';
import { PHASE1_FILES, type ArtifactFile } from '../data/phase1Artifacts';

interface MigrationFilesViewProps {
  selectedFileId: string;
  onSelectFile: (id: string) => void;
}

export function MigrationFilesView({
  selectedFileId,
  onSelectFile,
}: MigrationFilesViewProps) {
  const [groupFilter, setGroupFilter] = useState<'All' | ArtifactFile['group']>('All');
  const [codeQuery, setCodeQuery] = useState('');
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const visibleFiles = useMemo(() => {
    if (groupFilter === 'All') return PHASE1_FILES;
    return PHASE1_FILES.filter((f) => f.group === groupFilter);
  }, [groupFilter]);

  const activeFile = useMemo(() => {
    return (
      PHASE1_FILES.find((f) => f.id === selectedFileId) ??
      visibleFiles[0] ??
      PHASE1_FILES[0]
    );
  }, [selectedFileId, visibleFiles]);

  const lines = useMemo(() => activeFile.content.split('\n'), [activeFile]);

  const matchCount = useMemo(() => {
    const q = codeQuery.trim().toLowerCase();
    if (!q) return 0;
    return lines.filter((l) => l.toLowerCase().includes(q)).length;
  }, [lines, codeQuery]);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(activeFile.content);
      setCopiedId(activeFile.id);
      window.setTimeout(() => setCopiedId(null), 1800);
    } catch {
      setCopiedId(null);
    }
  }

  function handleDownload() {
    const blob = new Blob([activeFile.content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = activeFile.path.split('/').pop() || 'file.txt';
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  const groups: Array<'All' | ArtifactFile['group']> = [
    'All',
    'Alembic Config',
    'Migrations',
    'FastAPI App & Routers',
    'Next.js Frontend',
    'DevOps & Deploy',
    'QA & Contracts',
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Artifact file category filter"
          className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-200/70 p-1"
        >
          {groups.map((grp) => (
            <button
              key={grp}
              type="button"
              role="tab"
              aria-selected={groupFilter === grp}
              onClick={() => setGroupFilter(grp)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap shrink-0 transition-colors ${
                groupFilter === grp
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {grp}
            </button>
          ))}
        </div>

        <div className="relative min-w-[240px]">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
          />
          <input
            type="search"
            aria-label="Search inside selected file"
            placeholder="Find text in file..."
            value={codeQuery}
            onChange={(e) => setCodeQuery(e.target.value)}
            className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-[#1E3A8A] focus:outline-none focus:ring-2 focus:ring-[#1E3A8A]/15"
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* File List */}
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-4">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50/70 px-4 py-3">
            <h2 className="text-sm font-semibold text-slate-900">Generated Backend Files</h2>
            <span className="font-mono text-xs text-slate-500 tabular-nums">
              {visibleFiles.length} files
            </span>
          </div>
          <ul className="max-h-[600px] divide-y divide-slate-100 overflow-y-auto">
            {visibleFiles.map((file) => {
              const isSelected = activeFile.id === file.id;
              const lineCount = file.content.split('\n').length;
              const segments = file.path.split('/');
              const fileName = segments[segments.length - 1];
              const dirPath = segments.slice(0, -1).join('/');
              return (
                <li key={file.id}>
                  <button
                    type="button"
                    title={file.path}
                    onClick={() => onSelectFile(file.id)}
                    className={`block w-full px-4 py-3 text-left transition-colors ${
                      isSelected
                        ? 'bg-[#1E3A8A]/6 text-[#1E3A8A]'
                        : 'text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    <div className="truncate font-mono text-xs font-semibold">{fileName}</div>
                    <div className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                      {dirPath}
                    </div>
                    <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
                      <span>{file.group}</span>
                      <span aria-hidden="true">·</span>
                      <span className="tabular-nums">{lineCount} lines</span>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>

        {/* Code Viewer */}
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3.5">
            <div className="min-w-0">
              <h3 className="truncate font-mono text-sm font-semibold text-slate-900">
                {activeFile.path}
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">{activeFile.summary}</p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {codeQuery.trim() && (
                <span className="font-mono text-xs text-slate-600 tabular-nums">
                  {matchCount} {matchCount === 1 ? 'match' : 'matches'}
                </span>
              )}
              <button
                type="button"
                onClick={handleCopy}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap shrink-0 hover:bg-slate-50"
              >
                {copiedId === activeFile.id ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                    Copy
                  </>
                )}
              </button>
              <button
                type="button"
                onClick={handleDownload}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A8A] px-3 py-1.5 text-xs font-medium text-white whitespace-nowrap shrink-0 hover:bg-[#1E3A8A]/90"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                Download
              </button>
            </div>
          </div>

          <div className="max-h-[580px] overflow-auto bg-slate-950 font-mono text-xs leading-relaxed text-slate-100">
            <table className="w-full border-collapse">
              <tbody>
                {lines.map((line, idx) => {
                  const isMatch =
                    codeQuery.trim().length > 0 &&
                    line.toLowerCase().includes(codeQuery.trim().toLowerCase());
                  return (
                    <tr
                      key={idx}
                      className={isMatch ? 'bg-amber-500/20' : 'hover:bg-slate-900/80'}
                    >
                      <td className="w-12 select-none border-r border-slate-800 px-3 py-0.5 text-right text-slate-500 tabular-nums">
                        {idx + 1}
                      </td>
                      <td className="whitespace-pre px-4 py-0.5 text-slate-100">{line || ' '}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
