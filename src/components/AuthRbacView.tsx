import { useMemo, useState } from 'react';
import { Check, Copy, ShieldCheck, ShieldX } from 'lucide-react';
import { INITIAL_CAMPUSES } from '../data/phase1Artifacts';
import {
  SAMPLE_PERMISSIONS,
  SEEDED_ROLES,
  buildJwtPayloadPreview,
  canAccessCampus,
  evaluatePermission,
} from '../utils/authSisLogic';

interface AuthRbacViewProps {
  onOpenFile: (fileId: string) => void;
}

const DEMO_TENANT_ID = '9e40c7a2-3b18-4f10-81c9-4e921b60a001';
const DEMO_USER_ID = '5b1e9c04-7d2a-4c8f-9012-1a4b8c3d5e6f';

export function AuthRbacView({ onOpenFile }: AuthRbacViewProps) {
  const [selectedRoleCode, setSelectedRoleCode] = useState<string>('REGISTRAR');
  const [selectedCampusIds, setSelectedCampusIds] = useState<string[]>(['cmp-main']);
  const [allCampuses, setAllCampuses] = useState<boolean>(false);
  const [tokenType, setTokenType] = useState<'access' | 'refresh'>('access');
  const [permissionInput, setPermissionInput] = useState<string>('sis.admissions.approve');
  const [targetCampusId, setTargetCampusId] = useState<string>('cmp-main');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const activeRole = useMemo(
    () => SEEDED_ROLES.find((r) => r.code === selectedRoleCode) ?? SEEDED_ROLES[0],
    [selectedRoleCode],
  );

  const effectiveAllCampuses = activeRole.code === 'SUPER_ADMIN' || allCampuses;
  const effectiveCampusIds = effectiveAllCampuses ? [] : selectedCampusIds;

  const permEvaluation = useMemo(
    () => evaluatePermission(activeRole.permissions, permissionInput),
    [activeRole.permissions, permissionInput],
  );

  const campusAllowed = useMemo(
    () => canAccessCampus(effectiveCampusIds, effectiveAllCampuses, targetCampusId),
    [effectiveCampusIds, effectiveAllCampuses, targetCampusId],
  );

  const jwtPreview = useMemo(
    () =>
      buildJwtPayloadPreview({
        tenantId: DEMO_TENANT_ID,
        userId: DEMO_USER_ID,
        campusIds: effectiveCampusIds,
        roles: [activeRole.code],
        locale: 'ar',
        tokenType,
        nowEpochSec: 1798120800,
      }),
    [activeRole.code, effectiveCampusIds, tokenType],
  );

  function handleRoleChange(roleCode: string) {
    setSelectedRoleCode(roleCode);
    const nextRole = SEEDED_ROLES.find((r) => r.code === roleCode);
    if (nextRole) {
      setAllCampuses(nextRole.defaultAllCampuses);
      if (!nextRole.defaultAllCampuses && selectedCampusIds.length === 0) {
        setSelectedCampusIds(['cmp-main']);
      }
    }
  }

  function toggleCampus(campusId: string) {
    setAllCampuses(false);
    setSelectedCampusIds((prev) =>
      prev.includes(campusId) ? prev.filter((id) => id !== campusId) : [...prev, campusId],
    );
  }

  async function copyText(key: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 1600);
    } catch {
      // Clipboard unavailable in restricted context
    }
  }

  return (
    <div className="space-y-6">
      {/* Header Summary Card */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-slate-200 bg-white px-6 py-4">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            JWT Identity, Wildcard RBAC Guard &amp; Audit Actor Context
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Simulates <code className="font-mono text-slate-700">require_permission(perm_code)</code>{' '}
            and transaction-local{' '}
            <code className="font-mono text-slate-700">SET LOCAL app.current_user_id</code> from{' '}
            <code className="font-mono text-slate-700">backend/app/core/security.py</code>.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => onOpenFile('core-security')}
            className="rounded-lg border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap hover:bg-slate-50"
          >
            Inspect security.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('router-auth')}
            className="rounded-lg border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap hover:bg-slate-50"
          >
            Inspect auth/router.py
          </button>
        </div>
      </div>

      {/* Main Split Workspace */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left: Role & Wildcard Permission Evaluator */}
        <div className="space-y-6 lg:col-span-6">
          <div className="rounded-lg border border-slate-200 bg-white p-6 space-y-5">
            <div>
              <label htmlFor="rbac-role-select" className="block text-xs font-medium text-slate-700">
                Active Seeded Role (from seed_tenant.py)
              </label>
              <select
                id="rbac-role-select"
                value={selectedRoleCode}
                onChange={(e) => handleRoleChange(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              >
                {SEEDED_ROLES.map((r) => (
                  <option key={r.code} value={r.code}>
                    {r.code} — {r.nameEn}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <div className="text-xs font-medium text-slate-700">Granted Permission Rules</div>
              <div className="mt-2 flex flex-wrap gap-2">
                {activeRole.permissions.map((perm) => (
                  <code
                    key={perm}
                    className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono text-xs text-slate-800"
                  >
                    {perm}
                  </code>
                ))}
              </div>
            </div>

            <div className="border-t border-slate-100 pt-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-700">Assigned Campus Scope</span>
                <label className="inline-flex items-center gap-2 text-xs text-slate-600">
                  <input
                    type="checkbox"
                    checked={effectiveAllCampuses}
                    disabled={activeRole.code === 'SUPER_ADMIN'}
                    onChange={(e) => setAllCampuses(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-[#1E3A8A]"
                  />
                  All Campuses (NULL scope)
                </label>
              </div>
              <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-3">
                {INITIAL_CAMPUSES.map((campus) => {
                  const checked = effectiveAllCampuses || selectedCampusIds.includes(campus.id);
                  return (
                    <label
                      key={campus.id}
                      className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs ${
                        checked
                          ? 'border-[#1E3A8A]/40 bg-[#1E3A8A]/5 text-slate-900'
                          : 'border-slate-200 bg-white text-slate-600'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={effectiveAllCampuses}
                        onChange={() => toggleCampus(campus.id)}
                        className="h-3.5 w-3.5 rounded border-slate-300 text-[#1E3A8A]"
                      />
                      <span className="truncate font-medium">{campus.code}</span>
                    </label>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Interactive Guard Evaluation */}
          <div className="rounded-lg border border-slate-200 bg-white p-6 space-y-4">
            <h3 className="text-sm font-semibold text-slate-900">
              Evaluate require_permission() &amp; Campus Access
            </h3>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="perm-code-input"
                  className="block text-xs font-medium text-slate-700"
                >
                  Required Permission Code
                </label>
                <input
                  id="perm-code-input"
                  type="text"
                  value={permissionInput}
                  onChange={(e) => setPermissionInput(e.target.value)}
                  className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="target-campus-select"
                  className="block text-xs font-medium text-slate-700"
                >
                  Target Request Campus
                </label>
                <select
                  id="target-campus-select"
                  value={targetCampusId}
                  onChange={(e) => setTargetCampusId(e.target.value)}
                  className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                >
                  {INITIAL_CAMPUSES.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.code} — {c.nameEn}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {SAMPLE_PERMISSIONS.map((perm) => (
                <button
                  key={perm}
                  type="button"
                  onClick={() => setPermissionInput(perm)}
                  className={`rounded-md border px-2 py-1 font-mono text-[11px] transition-colors ${
                    permissionInput === perm
                      ? 'border-[#1E3A8A] bg-[#1E3A8A] text-white'
                      : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  {perm}
                </button>
              ))}
            </div>

            <div className="grid grid-cols-1 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-2">
              <div
                data-testid="permission-decision"
                className={`flex items-start gap-2.5 rounded-lg border p-3.5 ${
                  permEvaluation.allowed
                    ? 'border-emerald-200 bg-emerald-50/60'
                    : 'border-rose-200 bg-rose-50/60'
                }`}
              >
                {permEvaluation.allowed ? (
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
                ) : (
                  <ShieldX className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" aria-hidden="true" />
                )}
                <div className="min-w-0 text-xs">
                  <div
                    className={`font-semibold ${
                      permEvaluation.allowed ? 'text-emerald-800' : 'text-rose-800'
                    }`}
                  >
                    {permEvaluation.allowed ? 'ALLOWED (200 OK)' : 'DENIED (403 Forbidden)'}
                  </div>
                  <div className="mt-0.5 text-slate-600">
                    {permEvaluation.matchedRule
                      ? `Matched rule: ${permEvaluation.matchedRule}`
                      : `No wildcard or exact match for ${permissionInput || '(empty)'}`}
                  </div>
                </div>
              </div>

              <div
                data-testid="campus-decision"
                className={`flex items-start gap-2.5 rounded-lg border p-3.5 ${
                  campusAllowed
                    ? 'border-emerald-200 bg-emerald-50/60'
                    : 'border-rose-200 bg-rose-50/60'
                }`}
              >
                {campusAllowed ? (
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
                ) : (
                  <ShieldX className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" aria-hidden="true" />
                )}
                <div className="min-w-0 text-xs">
                  <div className={`font-semibold ${campusAllowed ? 'text-emerald-800' : 'text-rose-800'}`}>
                    {campusAllowed ? 'Campus Scope Verified' : 'Cross-Campus Blocked (403)'}
                  </div>
                  <div className="mt-0.5 text-slate-600">
                    {effectiveAllCampuses
                      ? 'All-campus authority active'
                      : campusAllowed
                        ? 'Target campus is in user campus_ids'
                        : 'Target campus not in assigned campus_ids'}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Right: JWT Claims & PostgreSQL Audit Context Preview */}
        <div className="space-y-6 lg:col-span-6">
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3.5">
              <div
                role="tablist"
                aria-label="JWT token type"
                className="inline-flex items-center gap-1 rounded-lg bg-slate-200/70 p-1"
              >
                {(['access', 'refresh'] as const).map((t) => (
                  <button
                    key={t}
                    type="button"
                    role="tab"
                    aria-selected={tokenType === t}
                    onClick={() => setTokenType(t)}
                    className={`rounded-md px-3 py-1 text-xs font-medium capitalize transition-colors ${
                      tokenType === t
                        ? 'bg-white text-slate-900 shadow-xs'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    {t} JWT Claims
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() =>
                  copyText('jwt', JSON.stringify(jwtPreview.claims, null, 2))
                }
                className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                {copiedKey === 'jwt' ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                    Copy JSON
                  </>
                )}
              </button>
            </div>
            <pre className="overflow-x-auto bg-slate-950 p-5 font-mono text-xs leading-relaxed text-slate-100">
              {JSON.stringify(jwtPreview.claims, null, 2)}
            </pre>
          </div>

          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  PostgreSQL Transaction-Local Audit Binding
                </h3>
                <p className="mt-0.5 text-xs text-slate-500">
                  Executed on every authenticated session before router handlers run so{' '}
                  <code className="font-mono">record_row_audit_event()</code> captures{' '}
                  <code className="font-mono">actor_user_id</code>.
                </p>
              </div>
              <button
                type="button"
                onClick={() => copyText('pg', jwtPreview.pgAuditSql)}
                className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 shrink-0 hover:bg-slate-50"
              >
                {copiedKey === 'pg' ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
                    Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                    Copy SQL
                  </>
                )}
              </button>
            </div>
            <pre className="overflow-x-auto bg-slate-950 px-5 py-4 font-mono text-xs text-emerald-300">
              {jwtPreview.pgAuditSql}
            </pre>
          </div>
        </div>
      </div>
    </div>
  );
}
