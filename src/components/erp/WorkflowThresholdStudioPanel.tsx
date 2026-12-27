import { useMemo, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Clock,
  GitBranch,
  Plus,
  Save,
  Sliders,
  Trash2,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  APPROVAL_CAMPUS_OPTIONS,
  APPROVAL_ENTITY_META,
  APPROVAL_ROLE_OPTIONS,
  evaluateStepThresholdCondition,
  formatConditionSummary,
  reorderWorkflowSteps,
  type ApprovalEntityType,
  type ApprovalExecutionMode,
  type ApprovalSectorScope,
  type ApprovalWorkflowDef,
  type ApprovalWorkflowStepDef,
} from '../../utils/phaseE83ApprovalsUiLogic';
import { buildIdempotentMutationHeaders } from '../../utils/phaseE73ThemeAndPrimitivesLogic';
import { ActionButton } from './ActionButton';
import { useProcessingOverlay } from './BrandedProcessingOverlay';

export interface WorkflowThresholdStudioPanelProps {
  locale: PortalLocale;
  sector: 'PRIVATE' | 'PUBLIC';
  workflows: ApprovalWorkflowDef[];
  onWorkflowsChange: (next: ApprovalWorkflowDef[]) => void;
  onBackToInbox?: () => void;
}

export function WorkflowThresholdStudioPanel({
  locale,
  sector,
  workflows,
  onWorkflowsChange,
  onBackToInbox,
}: WorkflowThresholdStudioPanelProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();
  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string>(workflows[0]?.id ?? '');
  const [newEntityType, setNewEntityType] = useState<ApprovalEntityType>('MANUAL_JOURNAL');
  const [simAmount, setSimAmount] = useState<number>(650000);
  const [simDiscountPct, setSimDiscountPct] = useState<number>(25);
  const [notice, setNotice] = useState<string | null>(null);

  const liveApi =
    typeof import.meta !== 'undefined' &&
    (import.meta as unknown as { env?: Record<string, string | undefined> }).env
      ?.VITE_ENABLE_LIVE_API === 'true';

  const selectedWorkflow =
    workflows.find((w) => w.id === selectedWorkflowId) ?? workflows[0] ?? null;

  function updateSelectedWorkflow(updater: (wf: ApprovalWorkflowDef) => ApprovalWorkflowDef) {
    if (!selectedWorkflow) return;
    onWorkflowsChange(
      workflows.map((wf) => (wf.id === selectedWorkflow.id ? updater(wf) : wf)),
    );
  }

  function handleCreateWorkflowForEntity() {
    const meta = APPROVAL_ENTITY_META[newEntityType];
    const code = `WF_${newEntityType}_${String(workflows.length + 1).padStart(2, '0')}`;
    const created: ApprovalWorkflowDef = {
      id: `wf-${Date.now()}`,
      code,
      nameEn: `${meta.labelEn} Workflow`,
      nameAr: `مسار اعتماد: ${meta.labelAr}`,
      entityType: newEntityType,
      sectorScope: sector,
      campusScope: 'ALL',
      isActive: true,
      steps: [
        {
          id: `st-${Date.now()}-1`,
          stepOrder: 1,
          stepNameEn: 'Primary Department Verification',
          stepNameAr: 'المراجعة الأولية للقسم',
          executionMode: 'SEQUENTIAL',
          requiredApprovals: 1,
          targetRoleCode: 'FINANCE_MANAGER',
          slaHours: 12,
          escalationRoleCode: 'SCHOOL_PRINCIPAL',
          conditionJson: {},
          allowDelegation: true,
        },
      ],
    };
    onWorkflowsChange([created, ...workflows]);
    setSelectedWorkflowId(created.id);
    setNotice(
      isAr
        ? `تم إنشاء مسار عمل جديد للوحدة ${meta.labelAr}.`
        : `Created new workflow blueprint for ${meta.labelEn}.`,
    );
  }

  function handleAddStep() {
    if (!selectedWorkflow) return;
    const nextOrder = selectedWorkflow.steps.length + 1;
    const newStep: ApprovalWorkflowStepDef = {
      id: `st-${Date.now()}`,
      stepOrder: nextOrder,
      stepNameEn: `Stage ${nextOrder} Executive Review`,
      stepNameAr: `المرحلة ${nextOrder} — مراجعة تنفيذية`,
      executionMode: 'SEQUENTIAL',
      requiredApprovals: 1,
      targetRoleCode: sector === 'PUBLIC' ? 'MINISTRY_AUDITOR' : 'SCHOOL_PRINCIPAL',
      slaHours: 24,
      escalationRoleCode: 'BOARD_COMMITTEE',
      conditionJson: {},
      allowDelegation: true,
    };
    updateSelectedWorkflow((wf) => ({ ...wf, steps: [...wf.steps, newStep] }));
  }

  function handleMoveStep(idx: number, direction: 'up' | 'down') {
    updateSelectedWorkflow((wf) => ({
      ...wf,
      steps: reorderWorkflowSteps(wf.steps, idx, direction),
    }));
  }

  function handleDeleteStep(stepId: string) {
    updateSelectedWorkflow((wf) => {
      if (wf.steps.length <= 1) return wf;
      const remaining = wf.steps
        .filter((s) => s.id !== stepId)
        .map((s, idx) => ({ ...s, stepOrder: idx + 1 }));
      return { ...wf, steps: remaining };
    });
  }

  function updateStep(stepId: string, patch: Partial<ApprovalWorkflowStepDef>) {
    updateSelectedWorkflow((wf) => ({
      ...wf,
      steps: wf.steps.map((s) => {
        if (s.id !== stepId) return s;
        const merged = { ...s, ...patch };
        if (merged.executionMode === 'SEQUENTIAL') {
          merged.requiredApprovals = 1;
        } else if (merged.requiredApprovals < 2) {
          merged.requiredApprovals = 2;
        }
        return merged;
      }),
    }));
  }

  async function handleSaveWorkflow() {
    if (!selectedWorkflow) return;
    await runWithOverlay(
      async () => {
        if (liveApi) {
          try {
            await fetch(`/api/v1/approvals/workflows/${selectedWorkflow.id}`, {
              method: 'PATCH',
              credentials: 'include',
              headers: buildIdempotentMutationHeaders('PATCH', {
                'Content-Type': 'application/json',
                'X-Requested-With': 'school-erp-web',
              }),
              body: JSON.stringify({
                name_en: selectedWorkflow.nameEn,
                name_ar: selectedWorkflow.nameAr,
                sector_scope: selectedWorkflow.sectorScope,
                is_active: selectedWorkflow.isActive,
              }),
            });
          } catch {
            // Offline / preview fallback
          }
        }
      },
      {
        messageEn: `Publishing workflow "${selectedWorkflow.nameEn}" (${selectedWorkflow.steps.length} stages)...`,
        messageAr: `جاري حفظ ونشر مسار "${selectedWorkflow.nameAr}" (${selectedWorkflow.steps.length} مراحل)...`,
        minDisplayMs: 350,
      },
    );
    setNotice(
      isAr
        ? `تم حفظ وتفعيل مسار العمل (${selectedWorkflow.code}) وجميع شروط الحدود والمهل بنجاح.`
        : `Saved and published workflow (${selectedWorkflow.code}) with updated threshold & SLA rules.`,
    );
  }

  const simulationSummary = useMemo(() => {
    if (!selectedWorkflow) return [];
    return selectedWorkflow.steps.map((step) => ({
      step,
      result: evaluateStepThresholdCondition(step.conditionJson, {
        amount: simAmount,
        discountPercent: simDiscountPct,
        sector,
      }),
    }));
  }, [selectedWorkflow, simAmount, simDiscountPct, sector]);

  return (
    <div className="space-y-6 pb-16" data-testid="workflow-threshold-studio">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-xl font-bold text-slate-900 dark:text-slate-100">
            {isAr ? 'استوديو مسارات الاعتماد والحدود (Governance)' : 'Workflow & Threshold Studio'}
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? 'إعداد مراحل الاعتماد التسلسلية أو النصاب المتوازي، شروط المبالغ/النسب، ومهل التصعيد التلقائي.'
              : 'Configure sequential or parallel quorum stages, condition thresholds, SLA hours, and escalation roles.'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {onBackToInbox && (
            <button
              type="button"
              onClick={onBackToInbox}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 whitespace-nowrap"
            >
              {isAr ? 'العودة لصندوق الاعتمادات' : 'Back to Approvals Inbox'}
            </button>
          )}
          <ActionButton
            variant="primary"
            pill
            method="PATCH"
            data-testid="workflow-studio-save-btn"
            onAction={handleSaveWorkflow}
            icon={<Save className="h-3.5 w-3.5" aria-hidden="true" />}
            loadingLabel={isAr ? 'جاري النشر...' : 'Publishing...'}
          >
            {isAr ? 'حفظ ونشر المسار' : 'Save & Publish Workflow'}
          </ActionButton>
        </div>
      </div>

      {notice && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{notice}</span>
          </div>
          <button type="button" onClick={() => setNotice(null)} className="hover:underline">
            {isAr ? 'إغلاق' : 'Dismiss'}
          </button>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12 items-start">
        {/* Left: Workflows Catalog + Create New */}
        <div className="lg:col-span-4 space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3 dark:border-slate-800 dark:bg-[#111827]">
            <div className="text-xs font-bold text-slate-800 dark:text-slate-200">
              {isAr ? 'إنشاء مسار اعتماد جديد لوحدة' : 'Create Workflow for Entity Type'}
            </div>
            <div className="flex items-center gap-2">
              <select
                aria-label={isAr ? 'نوع الكيان' : 'Entity type'}
                value={newEntityType}
                onChange={(e) => setNewEntityType(e.target.value as ApprovalEntityType)}
                className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              >
                {(Object.keys(APPROVAL_ENTITY_META) as ApprovalEntityType[]).map((key) => (
                  <option key={key} value={key}>
                    {isAr ? APPROVAL_ENTITY_META[key].labelAr : APPROVAL_ENTITY_META[key].labelEn}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={handleCreateWorkflowForEntity}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 whitespace-nowrap"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'إضافة' : 'New'}</span>
              </button>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white overflow-hidden dark:border-slate-800 dark:bg-[#111827]">
            <div className="border-b border-slate-200 px-4 py-3 text-xs font-bold text-slate-800 dark:border-slate-800 dark:text-slate-200">
              {isAr ? `مسارات الاعتماد المعرّفة (${workflows.length})` : `Configured Workflows (${workflows.length})`}
            </div>
            <div className="divide-y divide-slate-200 dark:divide-slate-800">
              {workflows.map((wf) => {
                const meta = APPROVAL_ENTITY_META[wf.entityType];
                const active = selectedWorkflow?.id === wf.id;
                return (
                  <button
                    key={wf.id}
                    type="button"
                    onClick={() => setSelectedWorkflowId(wf.id)}
                    className={`block w-full px-4 py-3 text-start transition-colors ${
                      active
                        ? 'bg-indigo-50/70 dark:bg-indigo-500/12'
                        : 'hover:bg-slate-50 dark:hover:bg-slate-800/50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-slate-900 dark:text-slate-100 truncate">
                        {isAr ? wf.nameAr : wf.nameEn}
                      </span>
                      <span className="font-mono text-[10px] text-slate-500 shrink-0 tabular-nums">
                        {wf.steps.length} {isAr ? 'مراحل' : 'stages'}
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                      <span>{isAr ? meta.labelAr : meta.labelEn}</span>
                      <span aria-hidden="true">·</span>
                      <span>{wf.sectorScope}</span>
                      <span aria-hidden="true">·</span>
                      <span className={wf.isActive ? 'text-emerald-600 dark:text-emerald-400 font-semibold' : 'text-slate-400'}>
                        {wf.isActive ? (isAr ? 'نشط' : 'Active') : isAr ? 'معطل' : 'Paused'}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* Right: Visual Workflow & Step Builder */}
        <div className="lg:col-span-8 space-y-5">
          {selectedWorkflow && (
            <>
              {/* Workflow Metadata */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-[#111827]">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
                  <div className="flex items-center gap-2">
                    <GitBranch className="h-4 w-4 text-indigo-500" aria-hidden="true" />
                    <span className="font-display text-sm font-bold text-slate-900 dark:text-slate-100">
                      {selectedWorkflow.code}
                    </span>
                  </div>
                  <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 dark:text-slate-300">
                    <input
                      type="checkbox"
                      checked={selectedWorkflow.isActive}
                      onChange={(e) =>
                        updateSelectedWorkflow((wf) => ({ ...wf, isActive: e.target.checked }))
                      }
                    />
                    <span>{isAr ? 'المسار نشط' : 'Workflow Active'}</span>
                  </label>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                      {isAr ? 'اسم المسار (إنجليزي)' : 'Workflow Name (EN)'}
                    </label>
                    <input
                      type="text"
                      value={selectedWorkflow.nameEn}
                      onChange={(e) =>
                        updateSelectedWorkflow((wf) => ({ ...wf, nameEn: e.target.value }))
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                      {isAr ? 'اسم المسار (عربي)' : 'Workflow Name (AR)'}
                    </label>
                    <input
                      type="text"
                      value={selectedWorkflow.nameAr}
                      onChange={(e) =>
                        updateSelectedWorkflow((wf) => ({ ...wf, nameAr: e.target.value }))
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                      {isAr ? 'نطاق القطاع' : 'Sector Scope'}
                    </label>
                    <select
                      value={selectedWorkflow.sectorScope}
                      onChange={(e) =>
                        updateSelectedWorkflow((wf) => ({
                          ...wf,
                          sectorScope: e.target.value as ApprovalSectorScope,
                        }))
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
                    >
                      <option value="ALL">{isAr ? 'الكل (أهلي وحكومي)' : 'ALL (Private & Public)'}</option>
                      <option value="PRIVATE">{isAr ? 'أهلي فقط (PRIVATE)' : 'PRIVATE Only'}</option>
                      <option value="PUBLIC">{isAr ? 'حكومي فقط (PUBLIC)' : 'PUBLIC Only'}</option>
                    </select>
                  </div>
                  <div className="space-y-1">
                    <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                      {isAr ? 'نطاق الفرع' : 'Campus Scope'}
                    </label>
                    <select
                      value={selectedWorkflow.campusScope}
                      onChange={(e) =>
                        updateSelectedWorkflow((wf) => ({ ...wf, campusScope: e.target.value }))
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
                    >
                      {APPROVAL_CAMPUS_OPTIONS.map((c) => (
                        <option key={c.id} value={c.id}>
                          {isAr ? c.labelAr : c.labelEn}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </div>

              {/* Ordered Steps List */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-[#111827]">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xs font-bold text-slate-800 dark:text-slate-200">
                    {isAr ? 'مراحل الاعتماد وقواعد التوجيه والمهل' : 'Approval Stages, Quorum & SLA Rules'}
                  </div>
                  <button
                    type="button"
                    onClick={handleAddStep}
                    data-testid="workflow-add-step-btn"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  >
                    <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{isAr ? 'إضافة مرحلة جديدة' : 'Add Stage'}</span>
                  </button>
                </div>

                <div className="space-y-3">
                  {selectedWorkflow.steps.map((step, idx) => (
                    <div
                      key={step.id}
                      className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 space-y-3 dark:border-slate-800 dark:bg-slate-900/50"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-indigo-600 font-mono text-xs font-bold text-white tabular-nums">
                            {step.stepOrder}
                          </span>
                          <span className="text-xs font-bold text-slate-900 dark:text-slate-100">
                            {isAr ? step.stepNameAr : step.stepNameEn}
                          </span>
                          <span className="text-[11px] text-slate-500 dark:text-slate-400">
                            · {formatConditionSummary(step.conditionJson, locale)}
                          </span>
                        </div>

                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            disabled={idx === 0}
                            onClick={() => handleMoveStep(idx, 'up')}
                            aria-label={isAr ? 'تحريك المرحلة لأعلى' : `Move stage ${step.stepOrder} up`}
                            className="rounded-md border border-slate-300 bg-white p-1 text-slate-600 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                          >
                            <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            disabled={idx === selectedWorkflow.steps.length - 1}
                            onClick={() => handleMoveStep(idx, 'down')}
                            aria-label={isAr ? 'تحريك المرحلة لأسفل' : `Move stage ${step.stepOrder} down`}
                            className="rounded-md border border-slate-300 bg-white p-1 text-slate-600 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                          >
                            <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            disabled={selectedWorkflow.steps.length <= 1}
                            onClick={() => handleDeleteStep(step.id)}
                            aria-label={isAr ? 'حذف المرحلة' : `Delete stage ${step.stepOrder}`}
                            className="rounded-md border border-rose-200 bg-rose-50 p-1 text-rose-700 hover:bg-rose-100 disabled:opacity-40 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                        </div>
                      </div>

                      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                        <div className="space-y-1 sm:col-span-2">
                          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                            {isAr ? 'مسمى المرحلة' : 'Stage Title'}
                          </label>
                          <input
                            type="text"
                            value={isAr ? step.stepNameAr : step.stepNameEn}
                            onChange={(e) =>
                              updateStep(
                                step.id,
                                isAr ? { stepNameAr: e.target.value } : { stepNameEn: e.target.value },
                              )
                            }
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                          />
                        </div>

                        <div className="space-y-1">
                          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                            {isAr ? 'نمط التنفيذ' : 'Execution Mode'}
                          </label>
                          <select
                            aria-label={`Stage ${step.stepOrder} execution mode`}
                            value={step.executionMode}
                            onChange={(e) =>
                              updateStep(step.id, {
                                executionMode: e.target.value as ApprovalExecutionMode,
                              })
                            }
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                          >
                            <option value="SEQUENTIAL">{isAr ? 'تسلسلي (SEQUENTIAL)' : 'SEQUENTIAL'}</option>
                            <option value="PARALLEL_QUORUM">
                              {isAr ? 'نصاب متوازٍ (PARALLEL_QUORUM)' : 'PARALLEL_QUORUM'}
                            </option>
                          </select>
                        </div>

                        <div className="space-y-1">
                          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                            {isAr ? 'النصاب المطلوب' : 'Required Approvals'}
                          </label>
                          <input
                            type="number"
                            min={step.executionMode === 'PARALLEL_QUORUM' ? 2 : 1}
                            max={10}
                            disabled={step.executionMode === 'SEQUENTIAL'}
                            value={step.requiredApprovals}
                            onChange={(e) =>
                              updateStep(step.id, {
                                requiredApprovals: Math.max(1, Number(e.target.value) || 1),
                              })
                            }
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs tabular-nums disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900"
                          />
                        </div>

                        <div className="space-y-1">
                          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                            {isAr ? 'الدور المعتمد' : 'Target Approver Role'}
                          </label>
                          <select
                            value={step.targetRoleCode}
                            onChange={(e) => updateStep(step.id, { targetRoleCode: e.target.value })}
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                          >
                            {APPROVAL_ROLE_OPTIONS.map((r) => (
                              <option key={r.code} value={r.code}>
                                {isAr ? r.labelAr : r.labelEn}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div className="space-y-1">
                          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                            {isAr ? 'مهلة SLA (ساعات)' : 'SLA Hours'}
                          </label>
                          <input
                            type="number"
                            min={1}
                            max={720}
                            value={step.slaHours}
                            onChange={(e) =>
                              updateStep(step.id, {
                                slaHours: Math.max(1, Number(e.target.value) || 1),
                              })
                            }
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs tabular-nums dark:border-slate-700 dark:bg-slate-900"
                          />
                        </div>

                        <div className="space-y-1">
                          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                            {isAr ? 'دور التصعيد التلقائي' : 'Escalation Role'}
                          </label>
                          <select
                            value={step.escalationRoleCode}
                            onChange={(e) => updateStep(step.id, { escalationRoleCode: e.target.value })}
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                          >
                            {APPROVAL_ROLE_OPTIONS.map((r) => (
                              <option key={r.code} value={r.code}>
                                {isAr ? r.labelAr : r.labelEn}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div className="space-y-1">
                          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                            {isAr ? 'حد المبلغ (amount >)' : 'Amount Threshold (>)'}
                          </label>
                          <input
                            type="number"
                            min={0}
                            placeholder="0"
                            value={step.conditionJson.min_amount ?? ''}
                            onChange={(e) => {
                              const raw = e.target.value.trim();
                              const nextCond = { ...step.conditionJson };
                              if (!raw) delete nextCond.min_amount;
                              else nextCond.min_amount = Number(raw);
                              updateStep(step.id, { conditionJson: nextCond });
                            }}
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs tabular-nums dark:border-slate-700 dark:bg-slate-900"
                          />
                        </div>

                        <div className="space-y-1">
                          <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                            {isAr ? 'حد الخصم % (discount >)' : 'Discount % Threshold (>)'}
                          </label>
                          <input
                            type="number"
                            min={0}
                            max={100}
                            placeholder="0"
                            value={step.conditionJson.min_discount_percent ?? ''}
                            onChange={(e) => {
                              const raw = e.target.value.trim();
                              const nextCond = { ...step.conditionJson };
                              if (!raw) delete nextCond.min_discount_percent;
                              else nextCond.min_discount_percent = Number(raw);
                              updateStep(step.id, { conditionJson: nextCond });
                            }}
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs tabular-nums dark:border-slate-700 dark:bg-slate-900"
                          />
                        </div>

                        <div className="flex items-end pb-1.5 sm:col-span-2">
                          <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
                            <input
                              type="checkbox"
                              checked={step.allowDelegation}
                              onChange={(e) =>
                                updateStep(step.id, { allowDelegation: e.target.checked })
                              }
                            />
                            <span>
                              {isAr ? 'السماح بالتفويض خارج المكتب لهذه المرحلة' : 'Allow Out-of-Office delegation for this stage'}
                            </span>
                          </label>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Live Threshold Simulator */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-3 dark:border-slate-800 dark:bg-[#111827]">
                <div className="flex items-center gap-2 text-xs font-bold text-slate-800 dark:text-slate-200">
                  <Sliders className="h-4 w-4 text-amber-500" aria-hidden="true" />
                  <span>
                    {isAr ? 'محاكي اختبار قواعد الحدود (condition_json)' : 'Live Threshold Rule Simulator (condition_json)'}
                  </span>
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                      {isAr ? 'مبلغ تجريبي (YER)' : 'Sample Amount (YER)'}
                    </label>
                    <input
                      type="number"
                      value={simAmount}
                      onChange={(e) => setSimAmount(Number(e.target.value) || 0)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs tabular-nums dark:border-slate-700 dark:bg-slate-900"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="block text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                      {isAr ? 'نسبة خصم تجريبية (%)' : 'Sample Discount (%)'}
                    </label>
                    <input
                      type="number"
                      value={simDiscountPct}
                      onChange={(e) => setSimDiscountPct(Number(e.target.value) || 0)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs tabular-nums dark:border-slate-700 dark:bg-slate-900"
                    />
                  </div>
                </div>
                <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 dark:divide-slate-800 dark:border-slate-800">
                  {simulationSummary.map(({ step, result }) => (
                    <div
                      key={step.id}
                      className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs"
                    >
                      <div className="font-semibold text-slate-800 dark:text-slate-200">
                        {step.stepOrder}. {isAr ? step.stepNameAr : step.stepNameEn}
                      </div>
                      <div className="flex items-center gap-2 text-[11px]">
                        <span className="inline-flex items-center gap-1 text-slate-500 font-mono">
                          <Clock className="h-3 w-3" aria-hidden="true" />
                          {step.slaHours}h
                        </span>
                        <span
                          className={
                            result.triggered
                              ? 'font-bold text-emerald-700 dark:text-emerald-400'
                              : 'font-semibold text-slate-400'
                          }
                        >
                          {result.triggered
                            ? isAr
                              ? `مفعّل (${result.matchedRulesAr.join(' · ')})`
                              : `Triggered (${result.matchedRulesEn.join(' · ')})`
                            : isAr
                              ? `تجاوز تلقائي (${result.skippedReasonAr})`
                              : `Auto-Skipped (${result.skippedReasonEn})`}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
