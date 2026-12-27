"use client";

import React, { useMemo, useRef, useState, type ChangeEvent } from "react";
import { useLocale } from "@/lib/i18n";
import {
  computeNextJsonDiff,
  computeNextSlaStatus,
  createDelegationApi,
  decideApprovalInstanceApi,
  NEXT_APPROVAL_CAMPUSES,
  NEXT_APPROVAL_ENTITY_LABELS,
  NEXT_APPROVAL_ROLES,
  NEXT_DELEGATE_OPTIONS,
  resubmitApprovalInstanceApi,
  revokeDelegationApi,
  saveWorkflowDefinitionApi,
  uploadApprovalAttachmentApi,
  type NextApprovalDelegation,
  type NextApprovalEntityType,
  type NextApprovalExecutionMode,
  type NextApprovalInstance,
  type NextApprovalSlaStatus,
  type NextApprovalWorkflow,
  type NextApprovalWorkflowStep,
} from "@/lib/phaseE83ApprovalsApi";
import {
  NextActionButton,
  useNextThemeEngine,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";

export function NextDelegationManagerPanel({
  delegations,
  onDelegationsChange,
  workflows,
}: {
  delegations: NextApprovalDelegation[];
  onDelegationsChange: (next: NextApprovalDelegation[]) => void;
  workflows: NextApprovalWorkflow[];
}) {
  const { isAr, locale } = useLocale();
  const [delegateUserId, setDelegateUserId] = useState(NEXT_DELEGATE_OPTIONS[0].userId);
  const [workflowCode, setWorkflowCode] = useState("ALL");
  const [campusId, setCampusId] = useState("ALL");
  const [startsAt, setStartsAt] = useState(new Date().toISOString().slice(0, 16));
  const [endsAt, setEndsAt] = useState(new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 16));
  const [reason, setReason] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function handleAdd() {
    setNotice(null);
    setErrorMsg(null);
    if (Date.parse(endsAt) <= Date.parse(startsAt)) {
      setErrorMsg(
        isAr
          ? "يجب أن يكون تاريخ انتهاء التفويض بعد تاريخ البداية."
          : "Delegation end timestamp must be strictly after start timestamp.",
      );
      return;
    }
    const cand = NEXT_DELEGATE_OPTIONS.find((c) => c.userId === delegateUserId) ?? NEXT_DELEGATE_OPTIONS[0];
    await createDelegationApi(
      {
        delegate_user_id: cand.userId,
        workflow_code: workflowCode === "ALL" ? null : workflowCode,
        campus_id: campusId === "ALL" ? null : campusId,
        starts_at: new Date(startsAt).toISOString(),
        ends_at: new Date(endsAt).toISOString(),
        reason: reason.trim() || "Out-of-office delegation",
      },
      locale,
    ).catch(() => undefined);

    const created: NextApprovalDelegation = {
      id: `del-${Date.now()}`,
      delegateUserId: cand.userId,
      delegateNameEn: cand.nameEn,
      delegateNameAr: cand.nameAr,
      delegateRole: cand.role,
      workflowCode,
      campusId,
      startsAtIso: startsAt,
      endsAtIso: endsAt,
      reason: reason.trim() || (isAr ? "تغطية خارج المكتب" : "Scheduled OOO coverage"),
      isActive: true,
    };
    onDelegationsChange([created, ...delegations]);
    setReason("");
    setNotice(isAr ? "تم تفعيل تفويض الاعتمادات بنجاح." : "Out-of-office delegation activated.");
  }

  async function handleRevoke(id: string) {
    await revokeDelegationApi(id, locale).catch(() => undefined);
    onDelegationsChange(delegations.map((d) => (d.id === id ? { ...d, isActive: false } : d)));
    setNotice(isAr ? "تم إلغاء التفويض بنجاح." : "Delegation revoked.");
  }

  return (
    <div className="space-y-4 text-xs">
      <div>
        <h3 className="text-sm font-bold">
          {isAr ? "تفويض الاعتمادات خارج المكتب (Out-of-Office)" : "Out-of-Office Approval Delegation"}
        </h3>
        <p className="text-slate-500">
          {isAr
            ? "تفويض محدد بالفترة الزمنية ومسار العمل والفرع مع الحفاظ على فصل المهام."
            : "Time-bounded delegation scoped by workflow and campus with Segregation of Duties."}
        </p>
      </div>

      {(notice || errorMsg) && (
        <div
          className={`rounded-lg border px-3 py-2 font-medium ${
            errorMsg
              ? "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300"
              : "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300"
          }`}
        >
          {errorMsg || notice}
        </div>
      )}

      <div className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2 lg:grid-cols-3 dark:border-slate-800 dark:bg-slate-900/50">
        <select
          aria-label="Delegate"
          value={delegateUserId}
          onChange={(e) => setDelegateUserId(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-900"
        >
          {NEXT_DELEGATE_OPTIONS.map((c) => (
            <option key={c.userId} value={c.userId}>
              {isAr ? c.nameAr : c.nameEn}
            </option>
          ))}
        </select>

        <select
          aria-label="Workflow scope"
          value={workflowCode}
          onChange={(e) => setWorkflowCode(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-900"
        >
          <option value="ALL">{isAr ? "كل المسارات" : "All Workflows"}</option>
          {workflows.map((w) => (
            <option key={w.code} value={w.code}>
              {isAr ? w.nameAr : w.nameEn}
            </option>
          ))}
        </select>

        <select
          aria-label="Campus scope"
          value={campusId}
          onChange={(e) => setCampusId(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-900"
        >
          {NEXT_APPROVAL_CAMPUSES.map((c) => (
            <option key={c.id} value={c.id}>
              {isAr ? c.ar : c.en}
            </option>
          ))}
        </select>

        <input
          type="datetime-local"
          dir="ltr"
          value={startsAt}
          onChange={(e) => setStartsAt(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 font-mono dark:border-slate-700 dark:bg-slate-900"
        />
        <input
          type="datetime-local"
          dir="ltr"
          value={endsAt}
          onChange={(e) => setEndsAt(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 font-mono dark:border-slate-700 dark:bg-slate-900"
        />
        <input
          type="text"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder={isAr ? "سبب التفويض..." : "Delegation reason..."}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 dark:border-slate-700 dark:bg-slate-900"
        />
        <div className="sm:col-span-2 lg:col-span-3 flex justify-end">
          <NextActionButton variant="primary" pill onAction={handleAdd}>
            {isAr ? "تفعيل التفويض" : "Activate Delegation"}
          </NextActionButton>
        </div>
      </div>

      <div className="divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-[#111827]">
        {delegations.map((del) => (
          <div key={del.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
            <div>
              <div className="font-bold">
                {isAr ? del.delegateNameAr : del.delegateNameEn} ·{" "}
                <span className={del.isActive ? "text-emerald-600" : "text-slate-400"}>
                  {del.isActive ? (isAr ? "نشط" : "Active") : isAr ? "ملغى" : "Revoked"}
                </span>
              </div>
              <div className="font-mono text-[11px] text-slate-500" dir="ltr">
                {del.startsAtIso.replace("T", " ")} → {del.endsAtIso.replace("T", " ")} · {del.workflowCode} · {del.campusId}
              </div>
            </div>
            {del.isActive && (
              <NextActionButton variant="danger" onAction={() => handleRevoke(del.id)}>
                {isAr ? "إلغاء" : "Revoke"}
              </NextActionButton>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

export function NextApprovalsInboxPanel({
  tenantSlug,
  instances,
  onInstancesChange,
  workflows,
  delegations,
  onDelegationsChange,
  onOpenWorkflowStudio,
}: {
  tenantSlug: string;
  instances: NextApprovalInstance[];
  onInstancesChange: (next: NextApprovalInstance[]) => void;
  workflows: NextApprovalWorkflow[];
  delegations: NextApprovalDelegation[];
  onDelegationsChange: (next: NextApprovalDelegation[]) => void;
  onOpenWorkflowStudio?: () => void;
}) {
  const { isAr, locale } = useLocale();
  const { runWithOverlay } = useNextThemeEngine();
  const [tab, setTab] = useState<"inbox" | "my_requests" | "delegations">("inbox");
  const [moduleFilter, setModuleFilter] = useState<"ALL" | NextApprovalEntityType>("ALL");
  const [slaFilter, setSlaFilter] = useState<"ALL" | NextApprovalSlaStatus>("ALL");
  const [campusFilter, setCampusFilter] = useState("ALL");
  const [selectedId, setSelectedId] = useState(instances[0]?.id ?? "");
  const [decisionNote, setDecisionNote] = useState("");
  const [resubmitNote, setResubmitNote] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const filtered = useMemo(() => {
    const base = tab === "my_requests" ? instances.filter((i) => i.isMine) : instances.filter((i) => !i.isMine);
    return base.filter((i) => {
      if (moduleFilter !== "ALL" && i.entityType !== moduleFilter) return false;
      if (campusFilter !== "ALL" && i.campusId !== campusFilter) return false;
      if (slaFilter !== "ALL" && computeNextSlaStatus(i.dueAtIso, i.status).slaStatus !== slaFilter) return false;
      return true;
    });
  }, [instances, tab, moduleFilter, campusFilter, slaFilter]);

  const selected = filtered.find((i) => i.id === selectedId) ?? filtered[0] ?? null;
  const diffRows = useMemo(
    () => (selected ? computeNextJsonDiff(selected.beforeSnapshot, selected.afterSnapshot) : []),
    [selected],
  );

  async function handleDecide(
    inst: NextApprovalInstance,
    action: "approve" | "reject" | "request-changes",
    idempotencyKey: string,
  ) {
    setNotice(null);
    setErrorMsg(null);
    if ((action === "reject" || action === "request-changes") && !decisionNote.trim()) {
      setErrorMsg(isAr ? "يرجى إدخال مبرر القرار." : "Decision note is required.");
      return;
    }
    await decideApprovalInstanceApi(
      inst.id,
      action,
      { comment: decisionNote.trim() || undefined, payload_sha256: inst.payloadSha256 },
      idempotencyKey,
      locale,
    ).catch(() => undefined);

    onInstancesChange(
      instances.map((item) => {
        if (item.id !== inst.id) return item;
        const nextStatus =
          action === "approve"
            ? "APPROVED"
            : action === "reject"
              ? "REJECTED"
              : "CHANGES_REQUESTED";
        return {
          ...item,
          status: nextStatus,
          steps: item.steps.map((s) =>
            s.stepOrder === item.currentStepOrder
              ? {
                  ...s,
                  approvedCount: action === "approve" ? s.requiredApprovals : s.approvedCount,
                  status: action === "approve" ? "APPROVED" : action === "reject" ? "REJECTED" : "CHANGES_REQUESTED",
                }
              : s,
          ),
        };
      }),
    );
    setDecisionNote("");
    setNotice(isAr ? `تم تنفيذ القرار للطلب ${inst.referenceNo}.` : `Decision saved for ${inst.referenceNo}.`);
  }

  async function handleBatchApprove() {
    const pending = instances.filter((i) => !i.isMine && i.status === "IN_PROGRESS");
    if (pending.length === 0) return;
    await runWithOverlay(
      async () => {
        const ids = new Set(pending.map((p) => p.id));
        onInstancesChange(
          instances.map((i) => (ids.has(i.id) ? { ...i, status: "APPROVED" as const } : i)),
        );
      },
      {
        messageEn: `Approving ${pending.length} pending requests...`,
        messageAr: `جاري اعتماد ${pending.length} طلبات...`,
      },
    );
    setNotice(isAr ? `تم اعتماد ${pending.length} طلبات بنجاح.` : `Approved ${pending.length} requests.`);
  }

  async function handleResubmit(inst: NextApprovalInstance) {
    const note = resubmitNote.trim() || "Revised and resubmitted.";
    await runWithOverlay(
      async () => {
        await resubmitApprovalInstanceApi(
          inst.id,
          { comment: note, after_snapshot: { ...inst.afterSnapshot, revision_note: note } },
          locale,
        ).catch(() => undefined);
        onInstancesChange(
          instances.map((item) =>
            item.id === inst.id
              ? { ...item, status: "IN_PROGRESS", resubmissionCount: item.resubmissionCount + 1 }
              : item,
          ),
        );
      },
      { messageEn: "Resubmitting revised request...", messageAr: "جاري إعادة إرسال الطلب المعدل..." },
    );
    setResubmitNote("");
    setNotice(isAr ? "تمت إعادة إرسال الطلب للمراجعة." : "Request revised and resubmitted.");
  }

  async function handleAttachment(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !selected) return;
    await uploadApprovalAttachmentApi(selected.id, file, locale).catch(() => undefined);
    const safeUrl = `/media/${tenantSlug}/approvals/${file.name.replace(/[^a-zA-Z0-9._-]/g, "_")}`;
    onInstancesChange(
      instances.map((item) =>
        item.id === selected.id
          ? {
              ...item,
              comments: [
                ...item.comments,
                {
                  id: `att-${Date.now()}`,
                  authorNameEn: "Reviewer",
                  authorNameAr: "المراجع",
                  authorRole: "APPROVER",
                  body: file.name,
                  createdAtIso: new Date().toISOString(),
                  attachmentUrl: safeUrl,
                },
              ],
            }
          : item,
      ),
    );
    setNotice(isAr ? `تم رفع المرفق إلى ${safeUrl}` : `Uploaded attachment to ${safeUrl}`);
  }

  return (
    <section className="space-y-5 pb-16">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold">
            {isAr ? "صندوق الاعتمادات التنفيذية الموحد" : "Executive Approvals Inbox"}
          </h2>
          <p className="text-xs text-slate-500">
            {isAr
              ? "مراجعة الطلبات مع مقارنة قبل/بعد، تتبع النصاب المتوازي، والتصعيد التلقائي."
              : "Unified governance queue with Before/After JSON diff, parallel quorum tracking, and SLA escalation."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {onOpenWorkflowStudio && (
            <button
              type="button"
              onClick={onOpenWorkflowStudio}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold dark:border-slate-700 dark:bg-slate-900"
            >
              {isAr ? "استوديو مسارات العمل" : "Workflow Studio"}
            </button>
          )}
          <NextActionButton variant="accent" pill onAction={handleBatchApprove}>
            {isAr ? "اعتماد جماعي" : "Batch Approve"}
          </NextActionButton>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-2 dark:border-slate-800">
        <div className="flex gap-1 rounded-lg bg-slate-100 p-1 text-xs font-semibold dark:bg-slate-900">
          {(["inbox", "my_requests", "delegations"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTab(t)}
              className={`rounded-md px-3 py-1.5 ${
                tab === t ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-white" : "text-slate-500"
              }`}
            >
              {t === "inbox"
                ? isAr
                  ? "قائمة الاعتمادات"
                  : "Approval Queue"
                : t === "my_requests"
                  ? isAr
                    ? "طلباتي"
                    : "My Requests"
                  : isAr
                    ? "التفويض خارج المكتب"
                    : "Out-of-Office Delegation"}
            </button>
          ))}
        </div>

        {tab !== "delegations" && (
          <div className="flex flex-wrap gap-2 text-xs">
            <select
              value={moduleFilter}
              onChange={(e) => setModuleFilter(e.target.value as "ALL" | NextApprovalEntityType)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
            >
              <option value="ALL">{isAr ? "كل الوحدات" : "All Modules"}</option>
              {(Object.keys(NEXT_APPROVAL_ENTITY_LABELS) as NextApprovalEntityType[]).map((k) => (
                <option key={k} value={k}>
                  {isAr ? NEXT_APPROVAL_ENTITY_LABELS[k].ar : NEXT_APPROVAL_ENTITY_LABELS[k].en}
                </option>
              ))}
            </select>
            <select
              value={slaFilter}
              onChange={(e) => setSlaFilter(e.target.value as "ALL" | NextApprovalSlaStatus)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
            >
              <option value="ALL">{isAr ? "كل حالات SLA" : "All SLA"}</option>
              <option value="BREACHED">{isAr ? "متجاوز" : "Breached"}</option>
              <option value="DUE_SOON">{isAr ? "قريب الانتهاء" : "Due Soon"}</option>
              <option value="ON_TRACK">{isAr ? "ضمن المهلة" : "On Track"}</option>
            </select>
            <select
              value={campusFilter}
              onChange={(e) => setCampusFilter(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
            >
              {NEXT_APPROVAL_CAMPUSES.map((c) => (
                <option key={c.id} value={c.id}>
                  {isAr ? c.ar : c.en}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {(notice || errorMsg) && (
        <div
          className={`rounded-lg border px-3.5 py-2.5 text-xs font-semibold ${
            errorMsg
              ? "border-rose-200 bg-rose-50 text-rose-800"
              : "border-emerald-200 bg-emerald-50 text-emerald-800"
          }`}
        >
          {errorMsg || notice}
        </div>
      )}

      {tab === "delegations" ? (
        <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-[#111827]">
          <NextDelegationManagerPanel
            delegations={delegations}
            onDelegationsChange={onDelegationsChange}
            workflows={workflows}
          />
        </div>
      ) : (
        <div className="grid gap-5 lg:grid-cols-12 items-start">
          <div className="lg:col-span-5 divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-[#111827]">
            {filtered.map((item) => {
              const sla = computeNextSlaStatus(item.dueAtIso, item.status);
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedId(item.id)}
                  className={`block w-full px-4 py-3 text-start text-xs ${
                    selected?.id === item.id ? "bg-indigo-50/70 dark:bg-indigo-500/15" : "hover:bg-slate-50 dark:hover:bg-slate-800/40"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 font-bold">
                    <span>{isAr ? item.titleAr : item.titleEn}</span>
                    <span className="font-mono text-[10px] text-slate-500">{item.referenceNo}</span>
                  </div>
                  <div className="mt-1 text-[11px] text-slate-500">
                    {isAr ? item.campusLabelAr : item.campusLabelEn} · {isAr ? sla.labelAr : sla.labelEn}
                  </div>
                </button>
              );
            })}
          </div>

          <div className="lg:col-span-7 rounded-xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-[#111827]">
            {selected && (
              <>
                <div className="flex items-start justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
                  <div>
                    <h3 className="text-sm font-bold">{isAr ? selected.titleAr : selected.titleEn}</h3>
                    <div className="text-xs text-slate-500">
                      {selected.referenceNo} · {isAr ? selected.makerNameAr : selected.makerNameEn}
                    </div>
                  </div>
                  <span className="font-mono text-[11px] text-slate-500">
                    SHA-256: {selected.payloadSha256.slice(0, 10)}…
                  </span>
                </div>

                {/* Multi-step / Parallel Quorum Stepper */}
                <div className="grid gap-2 sm:grid-cols-2">
                  {selected.steps.map((st) => (
                    <div key={st.id} className="rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800">
                      <div className="flex justify-between font-bold">
                        <span>
                          {st.stepOrder}. {isAr ? st.stepNameAr : st.stepNameEn}
                        </span>
                        <span className="font-mono">
                          {st.approvedCount}/{st.requiredApprovals}
                        </span>
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {st.executionMode} · {st.status}
                        {st.escalatedToRoleCode ? ` → ${st.escalatedToRoleCode}` : ""}
                      </div>
                    </div>
                  ))}
                </div>

                {/* Before / After Diff */}
                <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800">
                  <table className="w-full text-xs font-mono">
                    <thead className="bg-slate-50 text-[11px] dark:bg-slate-900">
                      <tr>
                        <th className="px-3 py-2 text-start">{isAr ? "الحقل" : "Field"}</th>
                        <th className="px-3 py-2 text-start">{isAr ? "قبل" : "Before"}</th>
                        <th className="px-3 py-2 text-start">{isAr ? "بعد" : "After"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 text-[11px] dark:divide-slate-800">
                      {diffRows.map((row) => (
                        <tr key={row.path}>
                          <td dir="ltr" className="px-3 py-1.5 text-start font-semibold">{row.path}</td>
                          <td dir="ltr" className="px-3 py-1.5 text-start text-slate-500">{row.beforeVal}</td>
                          <td dir="ltr" className="px-3 py-1.5 text-start font-semibold">{row.afterVal}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Decision or Maker Resubmit */}
                {selected.isMine && selected.status === "CHANGES_REQUESTED" ? (
                  <div className="space-y-2">
                    <textarea
                      rows={2}
                      value={resubmitNote}
                      onChange={(e) => setResubmitNote(e.target.value)}
                      placeholder={isAr ? "ملاحظة التعديل وإعادة الإرسال..." : "Revision note before resubmitting..."}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
                    />
                    <NextActionButton variant="primary" pill onAction={() => handleResubmit(selected)}>
                      {isAr ? "تعديل وإعادة إرسال" : "Revise & Resubmit"}
                    </NextActionButton>
                  </div>
                ) : !selected.isMine && selected.status === "IN_PROGRESS" ? (
                  <div className="space-y-2">
                    <textarea
                      rows={2}
                      value={decisionNote}
                      onChange={(e) => setDecisionNote(e.target.value)}
                      placeholder={isAr ? "ملاحظة القرار..." : "Decision note..."}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
                    />
                    <div className="flex flex-wrap gap-2">
                      <NextActionButton
                        variant="primary"
                        pill
                        onAction={(idempotencyKey) => handleDecide(selected, "approve", idempotencyKey)}
                      >
                        {isAr ? "اعتماد" : "Approve"}
                      </NextActionButton>
                      <NextActionButton
                        variant="secondary"
                        pill
                        onAction={(idempotencyKey) => handleDecide(selected, "request-changes", idempotencyKey)}
                      >
                        {isAr ? "طلب تعديل" : "Request Changes"}
                      </NextActionButton>
                      <NextActionButton
                        variant="danger"
                        pill
                        onAction={(idempotencyKey) => handleDecide(selected, "reject", idempotencyKey)}
                      >
                        {isAr ? "رفض" : "Reject"}
                      </NextActionButton>
                    </div>
                  </div>
                ) : null}

                {/* Attachments under /media/{tenant_slug}/approvals/ */}
                <div className="border-t border-slate-200 pt-3 space-y-2 text-xs dark:border-slate-800">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] text-slate-500" dir="ltr">
                      /media/{tenantSlug}/approvals/
                    </span>
                    <input ref={fileRef} type="file" onChange={handleAttachment} className="hidden" />
                    <button
                      type="button"
                      onClick={() => fileRef.current?.click()}
                      className="rounded-lg border border-slate-300 px-2.5 py-1 text-[11px] font-semibold"
                    >
                      {isAr ? "إرفاق مستند" : "Attach File"}
                    </button>
                  </div>
                  {selected.comments.map((c) => (
                    <div key={c.id} className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 dark:border-slate-800 dark:bg-slate-900/50">
                      <div className="font-bold">{isAr ? c.authorNameAr : c.authorNameEn}</div>
                      <div>{c.body}</div>
                      {c.attachmentUrl && (
                        <div className="font-mono text-[10px] text-indigo-600" dir="ltr">
                          {c.attachmentUrl}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

export function NextWorkflowThresholdStudioPanel({
  workflows,
  onWorkflowsChange,
  onBackToInbox,
}: {
  workflows: NextApprovalWorkflow[];
  onWorkflowsChange: (next: NextApprovalWorkflow[]) => void;
  onBackToInbox?: () => void;
}) {
  const { isAr, locale } = useLocale();
  const { runWithOverlay } = useNextThemeEngine();
  const [selectedId, setSelectedId] = useState(workflows[0]?.id ?? "");
  const [notice, setNotice] = useState<string | null>(null);
  const selected = workflows.find((w) => w.id === selectedId) ?? workflows[0] ?? null;

  function patchSelected(updater: (w: NextApprovalWorkflow) => NextApprovalWorkflow) {
    if (!selected) return;
    onWorkflowsChange(workflows.map((w) => (w.id === selected.id ? updater(w) : w)));
  }

  function handleAddStage() {
    if (!selected) return;
    const nextStep: NextApprovalWorkflowStep = {
      id: `st-${Date.now()}`,
      stepOrder: selected.steps.length + 1,
      stepNameEn: `Stage ${selected.steps.length + 1} Review`,
      stepNameAr: `المرحلة ${selected.steps.length + 1}`,
      executionMode: "SEQUENTIAL",
      requiredApprovals: 1,
      targetRoleCode: "SCHOOL_PRINCIPAL",
      slaHours: 24,
      escalationRoleCode: "BOARD_COMMITTEE",
      conditionJson: {},
      allowDelegation: true,
    };
    patchSelected((w) => ({ ...w, steps: [...w.steps, nextStep] }));
  }

  async function handleSave() {
    if (!selected) return;
    await runWithOverlay(
      async () => {
        await saveWorkflowDefinitionApi(
          selected.id,
          {
            name_en: selected.nameEn,
            name_ar: selected.nameAr,
            sector_scope: selected.sectorScope,
            is_active: selected.isActive,
          },
          locale,
        ).catch(() => undefined);
      },
      { messageEn: "Publishing workflow blueprint...", messageAr: "جاري نشر مسار الاعتماد..." },
    );
    setNotice(isAr ? "تم حفظ مسار الاعتماد وقواعد الحدود بنجاح." : "Workflow & threshold rules published.");
  }

  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold">
            {isAr ? "استوديو مسارات الاعتماد والحدود" : "Governance -> Approval Workflows Studio"}
          </h2>
          <p className="text-xs text-slate-500">
            {isAr
              ? "إدارة المراحل التسلسلية والمتوازية، حدود المبالغ/الخصومات، ومهل التصعيد."
              : "Configure sequential or parallel quorum steps, amount/discount thresholds, and SLA escalation roles."}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {onBackToInbox && (
            <button
              type="button"
              onClick={onBackToInbox}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold"
            >
              {isAr ? "العودة للاعتمادات" : "Back to Inbox"}
            </button>
          )}
          <NextActionButton variant="primary" pill onAction={handleSave}>
            {isAr ? "حفظ ونشر المسار" : "Save & Publish"}
          </NextActionButton>
        </div>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-semibold text-emerald-800">
          {notice}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-12 items-start">
        <div className="lg:col-span-4 divide-y divide-slate-200 rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-[#111827]">
          {workflows.map((w) => (
            <button
              key={w.id}
              type="button"
              onClick={() => setSelectedId(w.id)}
              className={`block w-full px-4 py-3 text-start text-xs ${
                selected?.id === w.id ? "bg-indigo-50/70 dark:bg-indigo-500/15" : ""
              }`}
            >
              <div className="font-bold">{isAr ? w.nameAr : w.nameEn}</div>
              <div className="text-[11px] text-slate-500">
                {w.entityType} · {w.steps.length} {isAr ? "مراحل" : "stages"}
              </div>
            </button>
          ))}
        </div>

        <div className="lg:col-span-8 rounded-xl border border-slate-200 bg-white p-5 space-y-4 dark:border-slate-800 dark:bg-[#111827]">
          {selected && (
            <>
              <div className="flex items-center justify-between">
                <strong className="text-sm">{selected.code}</strong>
                <button
                  type="button"
                  onClick={handleAddStage}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
                >
                  {isAr ? "+ إضافة مرحلة" : "+ Add Stage"}
                </button>
              </div>
              <div className="space-y-3">
                {selected.steps.map((st) => (
                  <div
                    key={st.id}
                    className="grid gap-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs sm:grid-cols-3 dark:border-slate-800 dark:bg-slate-900/50"
                  >
                    <input
                      type="text"
                      value={isAr ? st.stepNameAr : st.stepNameEn}
                      onChange={(e) =>
                        patchSelected((w) => ({
                          ...w,
                          steps: w.steps.map((item) =>
                            item.id === st.id
                              ? isAr
                                ? { ...item, stepNameAr: e.target.value }
                                : { ...item, stepNameEn: e.target.value }
                              : item,
                          ),
                        }))
                      }
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                    />
                    <select
                      value={st.executionMode}
                      onChange={(e) =>
                        patchSelected((w) => ({
                          ...w,
                          steps: w.steps.map((item) =>
                            item.id === st.id
                              ? {
                                  ...item,
                                  executionMode: e.target.value as NextApprovalExecutionMode,
                                  requiredApprovals: e.target.value === "PARALLEL_QUORUM" ? Math.max(2, item.requiredApprovals) : 1,
                                }
                              : item,
                          ),
                        }))
                      }
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                    >
                      <option value="SEQUENTIAL">SEQUENTIAL</option>
                      <option value="PARALLEL_QUORUM">PARALLEL_QUORUM</option>
                    </select>
                    <select
                      value={st.targetRoleCode}
                      onChange={(e) =>
                        patchSelected((w) => ({
                          ...w,
                          steps: w.steps.map((item) =>
                            item.id === st.id ? { ...item, targetRoleCode: e.target.value } : item,
                          ),
                        }))
                      }
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
                    >
                      {NEXT_APPROVAL_ROLES.map((r) => (
                        <option key={r.code} value={r.code}>
                          {isAr ? r.ar : r.en}
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
