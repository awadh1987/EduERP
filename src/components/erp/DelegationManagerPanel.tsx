import { useState } from 'react';
import { CalendarClock, CheckCircle2, ShieldAlert, UserCheck, XCircle } from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  APPROVAL_CAMPUS_OPTIONS,
  DELEGATE_CANDIDATES,
  validateDelegationWindow,
  type ApprovalDelegationRecord,
  type ApprovalWorkflowDef,
} from '../../utils/phaseE83ApprovalsUiLogic';
import { buildIdempotentMutationHeaders } from '../../utils/phaseE73ThemeAndPrimitivesLogic';
import { ActionButton } from './ActionButton';

export interface DelegationManagerPanelProps {
  locale: PortalLocale;
  delegations: ApprovalDelegationRecord[];
  onDelegationsChange: (next: ApprovalDelegationRecord[]) => void;
  workflows: ApprovalWorkflowDef[];
  currentUserId?: string;
  currentUserNameEn?: string;
  currentUserNameAr?: string;
  compact?: boolean;
}

export function DelegationManagerPanel({
  locale,
  delegations,
  onDelegationsChange,
  workflows,
  currentUserId = 'usr-principal-me',
  currentUserNameEn = 'Dr. Nadia Al-Shami',
  currentUserNameAr = 'د. نادية الشامي',
  compact = false,
}: DelegationManagerPanelProps) {
  const isAr = locale === 'ar';
  const defaultStart = new Date().toISOString().slice(0, 16);
  const defaultEnd = new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 16);

  const [delegateUserId, setDelegateUserId] = useState(DELEGATE_CANDIDATES[0].userId);
  const [workflowCode, setWorkflowCode] = useState('ALL');
  const [campusId, setCampusId] = useState('ALL');
  const [startsAt, setStartsAt] = useState(defaultStart);
  const [endsAt, setEndsAt] = useState(defaultEnd);
  const [reason, setReason] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const liveApi =
    typeof import.meta !== 'undefined' &&
    (import.meta as unknown as { env?: Record<string, string | undefined> }).env
      ?.VITE_ENABLE_LIVE_API === 'true';

  async function handleCreateDelegation() {
    setNotice(null);
    setErrorMsg(null);
    const validation = validateDelegationWindow({
      delegateUserId,
      currentUserId,
      startsAtIso: startsAt,
      endsAtIso: endsAt,
    });
    if (!validation.ok) {
      setErrorMsg(isAr ? validation.errorAr : validation.errorEn);
      return;
    }

    const candidate =
      DELEGATE_CANDIDATES.find((c) => c.userId === delegateUserId) ?? DELEGATE_CANDIDATES[0];

    if (liveApi) {
      try {
        await fetch('/api/v1/approvals/delegations', {
          method: 'POST',
          credentials: 'include',
          headers: buildIdempotentMutationHeaders('POST', {
            'Content-Type': 'application/json',
            'X-Requested-With': 'school-erp-web',
          }),
          body: JSON.stringify({
            delegate_user_id: candidate.userId,
            workflow_code: workflowCode === 'ALL' ? null : workflowCode,
            campus_id: campusId === 'ALL' ? null : campusId,
            starts_at: new Date(startsAt).toISOString(),
            ends_at: new Date(endsAt).toISOString(),
            reason: reason.trim() || 'Out-of-office delegation',
          }),
        });
      } catch {
        // Offline / preview graceful state fallback
      }
    }

    const newItem: ApprovalDelegationRecord = {
      id: `del-${Date.now()}`,
      delegatorNameEn: currentUserNameEn,
      delegatorNameAr: currentUserNameAr,
      delegateUserId: candidate.userId,
      delegateNameEn: candidate.nameEn,
      delegateNameAr: candidate.nameAr,
      delegateRole: candidate.role,
      workflowCode,
      campusId,
      startsAtIso: startsAt,
      endsAtIso: endsAt,
      reason:
        reason.trim() ||
        (isAr ? 'تغطية الاعتمادات أثناء الإجازة الرسمية' : 'Scheduled out-of-office coverage'),
      isActive: true,
    };

    onDelegationsChange([newItem, ...delegations]);
    setReason('');
    setNotice(
      isAr
        ? `تم تفعيل التفويض لصالح ${candidate.nameAr} مع منع اعتماد الطلبات الذاتية.`
        : `Delegation activated for ${candidate.nameEn} with Segregation-of-Duties safeguards.`,
    );
  }

  async function handleRevokeDelegation(delegationId: string) {
    setNotice(null);
    setErrorMsg(null);
    if (liveApi) {
      try {
        await fetch(`/api/v1/approvals/delegations/${delegationId}/revoke`, {
          method: 'PATCH',
          credentials: 'include',
          headers: buildIdempotentMutationHeaders('PATCH', {
            'X-Requested-With': 'school-erp-web',
          }),
        });
      } catch {
        // Offline / preview fallback
      }
    }
    onDelegationsChange(
      delegations.map((d) => (d.id === delegationId ? { ...d, isActive: false } : d)),
    );
    setNotice(
      isAr ? 'تم إلغاء التفويض فوراً وتسجيل ذلك في سجل التدقيق.' : 'Delegation revoked immediately and logged.',
    );
  }

  return (
    <div className="space-y-4" data-testid="delegation-manager-panel">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-display text-sm font-bold text-slate-900 dark:text-slate-100">
            {isAr ? 'تفويض الاعتمادات خارج المكتب (Out-of-Office)' : 'Out-of-Office Approval Delegation'}
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? 'تفويض مؤقت محدد بالوقت والنطاق والفرع مع الحفاظ على فصل المهام (لا يمكن للمفوَّض اعتماد طلبات المُنشئ).'
              : 'Time-bounded delegation scoped by workflow and campus while enforcing Segregation of Duties.'}
          </p>
        </div>
      </div>

      {(notice || errorMsg) && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-3.5 py-2.5 text-xs font-medium ${
            errorMsg
              ? 'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300'
              : 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300'
          }`}
        >
          {errorMsg ? (
            <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          )}
          <span>{errorMsg || notice}</span>
        </div>
      )}

      {/* Creation Form */}
      <div
        className={`rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-900/50 space-y-3`}
      >
        <div className={`grid gap-3 ${compact ? 'grid-cols-1' : 'sm:grid-cols-2 lg:grid-cols-3'}`}>
          <div className="space-y-1">
            <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? 'الموظف المفوّض (النائب)' : 'Delegate Reviewer'}
            </label>
            <select
              aria-label={isAr ? 'الموظف المفوّض' : 'Delegate reviewer'}
              value={delegateUserId}
              onChange={(e) => setDelegateUserId(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              {DELEGATE_CANDIDATES.map((cand) => (
                <option key={cand.userId} value={cand.userId}>
                  {isAr ? cand.nameAr : cand.nameEn} ({cand.role.replace(/_/g, ' ')})
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? 'نطاق مسار العمل' : 'Workflow Scope'}
            </label>
            <select
              aria-label={isAr ? 'نطاق مسار العمل' : 'Workflow scope'}
              value={workflowCode}
              onChange={(e) => setWorkflowCode(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <option value="ALL">
                {isAr ? 'جميع مسارات الاعتماد المسموح بتفويضها' : 'All Delegatable Workflows'}
              </option>
              {workflows.map((wf) => (
                <option key={wf.code} value={wf.code}>
                  {isAr ? wf.nameAr : wf.nameEn}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? 'نطاق الفرع' : 'Campus Scope'}
            </label>
            <select
              aria-label={isAr ? 'نطاق الفرع' : 'Campus scope'}
              value={campusId}
              onChange={(e) => setCampusId(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              {APPROVAL_CAMPUS_OPTIONS.map((c) => (
                <option key={c.id} value={c.id}>
                  {isAr ? c.labelAr : c.labelEn}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? 'بداية التفويض (starts_at)' : 'Starts At'}
            </label>
            <input
              type="datetime-local"
              dir="ltr"
              value={startsAt}
              onChange={(e) => setStartsAt(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            />
          </div>

          <div className="space-y-1">
            <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? 'نهاية التفويض (ends_at)' : 'Ends At'}
            </label>
            <input
              type="datetime-local"
              dir="ltr"
              value={endsAt}
              onChange={(e) => setEndsAt(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            />
          </div>

          <div className="space-y-1">
            <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? 'السبب / ملاحظة التدقيق' : 'Reason / Audit Note'}
            </label>
            <input
              type="text"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={isAr ? 'مثال: إجازة سنوية أو سفر عمل...' : 'e.g. Annual leave or conference travel...'}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            />
          </div>
        </div>

        <div className="flex justify-end">
          <ActionButton
            variant="primary"
            method="POST"
            onAction={handleCreateDelegation}
            icon={<UserCheck className="h-3.5 w-3.5" aria-hidden="true" />}
            loadingLabel={isAr ? 'جاري التفعيل...' : 'Activating...'}
          >
            {isAr ? 'تفعيل تفويض جديد' : 'Activate Delegation'}
          </ActionButton>
        </div>
      </div>

      {/* Existing Delegations */}
      <div className="space-y-2">
        <div className="text-xs font-bold text-slate-800 dark:text-slate-200">
          {isAr
            ? `التفويضات المسجلة (${delegations.filter((d) => d.isActive).length} نشط)`
            : `Configured Delegations (${delegations.filter((d) => d.isActive).length} Active)`}
        </div>
        {delegations.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 p-5 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
            {isAr ? 'لا توجد تفويضات خارج المكتب حالياً.' : 'No out-of-office delegations configured.'}
          </div>
        ) : (
          <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-[#111827]">
            {delegations.map((del) => {
              const wf = workflows.find((w) => w.code === del.workflowCode);
              const campus = APPROVAL_CAMPUS_OPTIONS.find((c) => c.id === del.campusId);
              return (
                <div
                  key={del.id}
                  className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                >
                  <div className="space-y-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-bold text-slate-900 dark:text-slate-100">
                        {isAr ? del.delegateNameAr : del.delegateNameEn}
                      </span>
                      <span className="text-slate-400" aria-hidden="true">
                        ·
                      </span>
                      <span
                        className={
                          del.isActive
                            ? 'font-semibold text-emerald-700 dark:text-emerald-400'
                            : 'font-semibold text-slate-500 dark:text-slate-400'
                        }
                      >
                        {del.isActive
                          ? isAr
                            ? 'نشط'
                            : 'Active'
                          : isAr
                            ? 'ملغى'
                            : 'Revoked'}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                      <span className="inline-flex items-center gap-1 font-mono tabular-nums" dir="ltr">
                        <CalendarClock className="h-3 w-3 shrink-0" aria-hidden="true" />
                        {del.startsAtIso.replace('T', ' ')} → {del.endsAtIso.replace('T', ' ')}
                      </span>
                      <span aria-hidden="true">·</span>
                      <span>
                        {wf
                          ? isAr
                            ? wf.nameAr
                            : wf.nameEn
                          : isAr
                            ? 'كل المسارات'
                            : 'All Workflows'}
                      </span>
                      <span aria-hidden="true">·</span>
                      <span>
                        {campus ? (isAr ? campus.labelAr : campus.labelEn) : del.campusId}
                      </span>
                    </div>
                    {del.reason && (
                      <div className="text-[11px] text-slate-600 dark:text-slate-300">{del.reason}</div>
                    )}
                  </div>

                  {del.isActive && (
                    <ActionButton
                      variant="danger"
                      method="PATCH"
                      onAction={() => handleRevokeDelegation(del.id)}
                      icon={<XCircle className="h-3.5 w-3.5" aria-hidden="true" />}
                      loadingLabel={isAr ? 'جاري الإلغاء...' : 'Revoking...'}
                    >
                      {isAr ? 'إلغاء التفويض' : 'Revoke'}
                    </ActionButton>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
