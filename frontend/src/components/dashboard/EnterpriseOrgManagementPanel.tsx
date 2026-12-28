"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { normalizeInstitutionType } from "@/lib/institutionTerms";
import { CrudModal } from "@/components/shared/CrudPrimitives";

export type OrgUnitType =
  | "HEADQUARTERS"
  | "CAMPUS_BRANCH"
  | "FACULTY_STAGE"
  | "ACADEMIC_DEPT"
  | "ADMIN_DEPT"
  | "COST_CENTER";

export interface OrgUnitNode {
  id: string;
  parent_id: string | null;
  unit_type: OrgUnitType;
  code: string;
  name_ar: string;
  name_en: string;
  campus_id?: string | null;
  faculty_id?: string | null;
  manager_user_id?: string | null;
  manager_name_ar?: string | null;
  manager_name_en?: string | null;
  cost_center_code?: string | null;
  phone?: string | null;
  email?: string | null;
  location_text?: string | null;
  is_active: boolean;
  sort_order: number;
  children?: OrgUnitNode[];
}

interface OrgTreePayload {
  tenant_slug: string;
  institution_type: string;
  sector_labels: Record<OrgUnitType, { ar: string; en: string }>;
  total_units: number;
  counts_by_type: Record<string, number>;
  flat_units: OrgUnitNode[];
  tree: OrgUnitNode[];
}

const UNIT_BADGE_TONES: Record<OrgUnitType, string> = {
  HEADQUARTERS:
    "border-indigo-500/40 bg-indigo-500/15 text-indigo-700 dark:text-indigo-200",
  CAMPUS_BRANCH:
    "border-cyan-500/40 bg-cyan-500/15 text-cyan-700 dark:text-cyan-200",
  FACULTY_STAGE:
    "border-violet-500/40 bg-violet-500/15 text-violet-700 dark:text-violet-200",
  ACADEMIC_DEPT:
    "border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-200",
  ADMIN_DEPT:
    "border-sky-500/40 bg-sky-500/15 text-sky-700 dark:text-sky-200",
  COST_CENTER:
    "border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-200",
};

const UNIT_TYPE_ORDER: OrgUnitType[] = [
  "HEADQUARTERS",
  "CAMPUS_BRANCH",
  "FACULTY_STAGE",
  "ACADEMIC_DEPT",
  "ADMIN_DEPT",
  "COST_CENTER",
];

function getDefaultSectorLabels(institutionType?: string): Record<OrgUnitType, { ar: string; en: string }> {
  const inst = normalizeInstitutionType(institutionType);
  if (inst === "COLLEGE_UNIVERSITY") {
    return {
      HEADQUARTERS: { ar: "رئاسة الجامعة", en: "University Presidency" },
      CAMPUS_BRANCH: { ar: "الحرم الجامعي", en: "University Campus" },
      FACULTY_STAGE: { ar: "الكليات", en: "Faculties & Colleges" },
      ACADEMIC_DEPT: { ar: "الأقسام العلمية", en: "Academic Departments" },
      ADMIN_DEPT: { ar: "الأقسام الإدارية والعمادات", en: "Deanships & Admin Units" },
      COST_CENTER: { ar: "مراكز التكلفة", en: "Cost Centers" },
    };
  }
  if (inst === "TRAINING_INSTITUTE") {
    return {
      HEADQUARTERS: { ar: "إدارة المعهد", en: "Institute Directorate" },
      CAMPUS_BRANCH: { ar: "فروع التدريب", en: "Training Branches" },
      FACULTY_STAGE: { ar: "مسارات التدريب", en: "Training Tracks" },
      ACADEMIC_DEPT: { ar: "أقسام التدريب", en: "Training Departments" },
      ADMIN_DEPT: { ar: "الأقسام الإدارية", en: "Admin Units" },
      COST_CENTER: { ar: "مراكز التكلفة", en: "Cost Centers" },
    };
  }
  return {
    HEADQUARTERS: { ar: "الإدارة العامة", en: "General Administration" },
    CAMPUS_BRANCH: { ar: "الفروع والمجمعات", en: "Branches & Campuses" },
    FACULTY_STAGE: { ar: "المراحل الدراسية", en: "Academic Stages" },
    ACADEMIC_DEPT: { ar: "الأقسام التعليمية", en: "Instructional Departments" },
    ADMIN_DEPT: { ar: "الأقسام الإدارية", en: "Administrative Units" },
    COST_CENTER: { ar: "مراكز التكلفة", en: "Cost Centers" },
  };
}

export default function EnterpriseOrgManagementPanel({
  compact = false,
}: {
  compact?: boolean;
}) {
  const { isAr, locale, brand } = useLocale();
  const [data, setData] = useState<OrgTreePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState<string>("ALL");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingUnit, setEditingUnit] = useState<OrgUnitNode | null>(null);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    parent_id: "",
    unit_type: "CAMPUS_BRANCH" as OrgUnitType,
    code: "",
    name_ar: "",
    name_en: "",
    cost_center_code: "",
    phone: "",
    email: "",
    location_text: "",
    sort_order: 100,
    is_active: true,
  });

  const instType = normalizeInstitutionType(data?.institution_type || brand.institution_type);
  const sectorLabels = useMemo(
    () => data?.sector_labels || getDefaultSectorLabels(instType),
    [data?.sector_labels, instType],
  );

  const loadTree = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await clientApiFetch<OrgTreePayload>("/api/v1/tenant-settings/org-tree", {
        locale,
      });
      setData(res);
      setExpanded((prev) => {
        const next = { ...prev };
        for (const u of res.flat_units || []) {
          if (next[u.id] === undefined) next[u.id] = true;
        }
        return next;
      });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load enterprise org tree.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    loadTree();
  }, [loadTree]);

  async function handleSyncDefaults() {
    setSyncing(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<OrgTreePayload & { created_count?: number }>(
        "/api/v1/tenant-settings/org-tree/sync-defaults",
        { method: "POST", locale },
      );
      setData(res);
      const nextExp: Record<string, boolean> = {};
      for (const u of res.flat_units || []) nextExp[u.id] = true;
      setExpanded(nextExp);
      setNotice(
        isAr
          ? `تمت المزامنة التلقائية بنجاح (${res.created_count ?? 0} وحدة جديدة، الإجمالي ${res.total_units}).`
          : `Auto-sync completed (${res.created_count ?? 0} new units created, ${res.total_units} total).`,
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Sync failed.");
    } finally {
      setSyncing(false);
    }
  }

  function openCreateModal(parentUnit?: OrgUnitNode) {
    setEditingUnit(null);
    const defaultChildType: OrgUnitType = !parentUnit
      ? "HEADQUARTERS"
      : parentUnit.unit_type === "HEADQUARTERS"
        ? "CAMPUS_BRANCH"
        : parentUnit.unit_type === "CAMPUS_BRANCH"
          ? "FACULTY_STAGE"
          : parentUnit.unit_type === "FACULTY_STAGE"
            ? "ACADEMIC_DEPT"
            : "ADMIN_DEPT";
    setForm({
      parent_id: parentUnit?.id || "",
      unit_type: defaultChildType,
      code: "",
      name_ar: "",
      name_en: "",
      cost_center_code: "",
      phone: "",
      email: "",
      location_text: "",
      sort_order: 100,
      is_active: true,
    });
    setModalOpen(true);
  }

  function openEditModal(unit: OrgUnitNode) {
    setEditingUnit(unit);
    setForm({
      parent_id: unit.parent_id || "",
      unit_type: unit.unit_type,
      code: unit.code,
      name_ar: unit.name_ar,
      name_en: unit.name_en,
      cost_center_code: unit.cost_center_code || "",
      phone: unit.phone || "",
      email: unit.email || "",
      location_text: unit.location_text || "",
      sort_order: unit.sort_order ?? 100,
      is_active: unit.is_active,
    });
    setModalOpen(true);
  }

  async function handleSaveUnit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      if (editingUnit) {
        await clientApiFetch(`/api/v1/tenant-settings/org-units/${editingUnit.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            parent_id: form.parent_id || null,
            clear_parent: !form.parent_id,
            unit_type: form.unit_type,
            code: form.code.trim().toUpperCase(),
            name_ar: form.name_ar.trim(),
            name_en: form.name_en.trim(),
            cost_center_code: form.cost_center_code.trim() || null,
            phone: form.phone.trim() || null,
            email: form.email.trim() || null,
            location_text: form.location_text.trim() || null,
            sort_order: Number(form.sort_order) || 100,
            is_active: form.is_active,
          }),
        });
        setNotice(isAr ? "تم تحديث الوحدة التنظيمية بنجاح." : "Org unit updated successfully.");
      } else {
        await clientApiFetch("/api/v1/tenant-settings/org-units", {
          method: "POST",
          locale,
          body: JSON.stringify({
            parent_id: form.parent_id || null,
            unit_type: form.unit_type,
            code: form.code.trim().toUpperCase(),
            name_ar: form.name_ar.trim(),
            name_en: form.name_en.trim(),
            cost_center_code: form.cost_center_code.trim() || null,
            phone: form.phone.trim() || null,
            email: form.email.trim() || null,
            location_text: form.location_text.trim() || null,
            sort_order: Number(form.sort_order) || 100,
            is_active: form.is_active,
          }),
        });
        setNotice(isAr ? "تمت إضافة الوحدة التنظيمية بنجاح." : "Org unit created successfully.");
      }
      setModalOpen(false);
      await loadTree();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save org unit.");
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteUnit(unit: OrgUnitNode) {
    const label = isAr ? unit.name_ar : unit.name_en;
    if (
      !window.confirm(
        isAr
          ? `هل أنت متأكد من حذف الوحدة "${label}"؟ يجب ألا تحتوي على وحدات فرعية.`
          : `Delete organizational unit "${label}"? It must have no child units.`,
      )
    ) {
      return;
    }
    setError(null);
    setNotice(null);
    try {
      await clientApiFetch(`/api/v1/tenant-settings/org-units/${unit.id}`, {
        method: "DELETE",
        locale,
      });
      setNotice(isAr ? "تم حذف الوحدة بنجاح." : "Org unit deleted.");
      await loadTree();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete org unit.");
    }
  }

  function expandAll(val: boolean) {
    const next: Record<string, boolean> = {};
    for (const u of data?.flat_units || []) next[u.id] = val;
    setExpanded(next);
  }

  const normalizedQuery = search.trim().toLowerCase();

  function nodeMatches(node: OrgUnitNode): boolean {
    const typeOk = typeFilter === "ALL" || node.unit_type === typeFilter;
    const textOk =
      !normalizedQuery ||
      node.name_ar.toLowerCase().includes(normalizedQuery) ||
      node.name_en.toLowerCase().includes(normalizedQuery) ||
      node.code.toLowerCase().includes(normalizedQuery) ||
      (node.cost_center_code || "").toLowerCase().includes(normalizedQuery);
    if (typeOk && textOk) return true;
    return (node.children || []).some((ch) => nodeMatches(ch));
  }

  function renderTreeNode(node: OrgUnitNode, depth = 0): React.ReactNode {
    if (!nodeMatches(node)) return null;
    const children = (node.children || []).filter((ch) => nodeMatches(ch));
    const isExp = expanded[node.id] !== false;
    const typeLabel = sectorLabels[node.unit_type] || { ar: node.unit_type, en: node.unit_type };

    return (
      <div key={node.id} className={depth > 0 ? "ms-5 border-s border-slate-200 ps-3 dark:border-slate-700/80" : ""}>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-white/80 px-3.5 py-2.5 shadow-xs transition hover:border-indigo-400/60 dark:border-white/10 dark:bg-slate-900/70">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              onClick={() => setExpanded((prev) => ({ ...prev, [node.id]: !isExp }))}
              disabled={children.length === 0}
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-md border text-xs font-bold transition ${
                children.length > 0
                  ? "border-slate-300 bg-slate-100 text-slate-700 hover:bg-indigo-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                  : "border-transparent text-slate-400 opacity-40"
              }`}
              aria-label="Toggle children"
            >
              {children.length > 0 ? (isExp ? "▾" : isAr ? "◂" : "▸") : "•"}
            </button>

            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-bold text-slate-900 dark:text-white">
                  {isAr ? node.name_ar : node.name_en}
                </span>
                <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${UNIT_BADGE_TONES[node.unit_type]}`}>
                  {isAr ? typeLabel.ar : typeLabel.en}
                </span>
                <span dir="ltr" className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                  {node.code}
                </span>
                {node.cost_center_code && (
                  <span dir="ltr" className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-700 dark:text-amber-300">
                    CC: {node.cost_center_code}
                  </span>
                )}
                {!node.is_active && (
                  <span className="rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-bold text-rose-600 dark:text-rose-300">
                    {isAr ? "غير نشط" : "Inactive"}
                  </span>
                )}
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-3 text-[11px] text-slate-500 dark:text-slate-400">
                <span>{isAr ? node.name_en : node.name_ar}</span>
                {(node.manager_name_ar || node.manager_name_en) && (
                  <span>
                    👤 {isAr ? node.manager_name_ar || node.manager_name_en : node.manager_name_en || node.manager_name_ar}
                  </span>
                )}
                {node.location_text && <span>📍 {node.location_text}</span>}
                {node.phone && <span dir="ltr">📞 {node.phone}</span>}
              </div>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={() => openCreateModal(node)}
              className="rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-500/20 dark:text-indigo-300"
            >
              + {isAr ? "فرع" : "Child"}
            </button>
            <button
              type="button"
              onClick={() => openEditModal(node)}
              className="rounded-lg border border-slate-300 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {isAr ? "تعديل" : "Edit"}
            </button>
            <button
              type="button"
              onClick={() => handleDeleteUnit(node)}
              className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2 py-1 text-[11px] font-semibold text-rose-600 hover:bg-rose-500/20 dark:text-rose-300"
            >
              {isAr ? "حذف" : "Delete"}
            </button>
          </div>
        </div>

        {isExp && children.length > 0 && (
          <div className="mt-1">{children.map((ch) => renderTreeNode(ch, depth + 1))}</div>
        )}
      </div>
    );
  }

  const syncButtonLabel =
    instType === "COLLEGE_UNIVERSITY"
      ? isAr
        ? "⚡ مزامنة تلقائية مع الكليات والفروع"
        : "⚡ Auto-Sync Campuses & Faculties"
      : instType === "TRAINING_INSTITUTE"
        ? isAr
          ? "⚡ مزامنة تلقائية مع الفروع ومسارات التدريب"
          : "⚡ Auto-Sync Branches & Tracks"
        : isAr
          ? "⚡ مزامنة تلقائية مع الفروع والمراحل"
          : "⚡ Auto-Sync Branches & Stages";

  return (
    <div className="space-y-5">
      {!compact && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200/80 bg-white/80 p-5 shadow-xs dark:border-white/10 dark:bg-slate-900/70">
          <div>
            <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
              {isAr ? "الهيكل المؤسسي والفروع ومراكز التكلفة" : "Enterprise Organizational Management"}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              {instType === "COLLEGE_UNIVERSITY"
                ? isAr
                  ? "شجرة هرمية تفاعلية لربط رئاسة الجامعة والحرم الجامعي والكليات والأقسام العلمية والإدارية ومراكز التكلفة."
                  : "Interactive hierarchy linking University Presidency, Campuses, Faculties, Academic/Admin Departments & Cost Centers."
                : isAr
                  ? "شجرة هرمية تفاعلية لربط الإدارة العامة والفروع والمراحل الدراسية والأقسام الإدارية ومراكز التكلفة."
                  : "Interactive hierarchy linking General Administration, Branches, Academic Stages, Admin Departments & Cost Centers."}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleSyncDefaults}
              disabled={syncing}
              className="rounded-xl border border-indigo-500/40 bg-indigo-500/15 px-3.5 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-500/25 disabled:opacity-50 dark:text-indigo-200"
            >
              {syncing ? (isAr ? "جاري المزامنة..." : "Syncing...") : syncButtonLabel}
            </button>
            <button
              type="button"
              onClick={() => openCreateModal()}
              className="rounded-xl px-4 py-2 text-xs font-bold text-white shadow-sm hover:opacity-95"
              style={{ backgroundColor: "var(--brand-primary, #3730A3)" }}
            >
              + {isAr ? "إضافة وحدة تنظيمية" : "Add Org Unit"}
            </button>
          </div>
        </div>
      )}

      {compact && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs font-bold text-slate-600 dark:text-slate-300">
            {isAr ? "شجرة الهيكل التنظيمي التفاعلية" : "Interactive Enterprise Org Hierarchy"}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleSyncDefaults}
              disabled={syncing}
              className="rounded-xl border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-bold text-indigo-700 hover:bg-indigo-500/25 disabled:opacity-50 dark:text-indigo-200"
            >
              {syncing ? (isAr ? "جاري المزامنة..." : "Syncing...") : syncButtonLabel}
            </button>
            <button
              type="button"
              onClick={() => openCreateModal()}
              className="rounded-xl px-3.5 py-1.5 text-xs font-bold text-white"
              style={{ backgroundColor: "var(--brand-primary, #3730A3)" }}
            >
              + {isAr ? "وحدة جديدة" : "New Unit"}
            </button>
          </div>
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-300/60 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200">
          ✅ {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-300/60 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-700 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200">
          ⚠️ {error}
        </div>
      )}

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-slate-200/80 bg-white/75 p-3.5 dark:border-white/10 dark:bg-slate-900/60">
          <div className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
            {isAr ? "إجمالي الوحدات" : "Total Org Units"}
          </div>
          <div className="mt-1 font-mono text-xl font-extrabold text-slate-900 dark:text-white">
            {data?.total_units ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200/80 bg-white/75 p-3.5 dark:border-white/10 dark:bg-slate-900/60">
          <div className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
            {isAr ? sectorLabels.CAMPUS_BRANCH.ar : sectorLabels.CAMPUS_BRANCH.en}
          </div>
          <div className="mt-1 font-mono text-xl font-extrabold text-cyan-600 dark:text-cyan-400">
            {data?.counts_by_type?.CAMPUS_BRANCH ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200/80 bg-white/75 p-3.5 dark:border-white/10 dark:bg-slate-900/60">
          <div className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
            {isAr ? sectorLabels.FACULTY_STAGE.ar : sectorLabels.FACULTY_STAGE.en}
          </div>
          <div className="mt-1 font-mono text-xl font-extrabold text-violet-600 dark:text-violet-400">
            {data?.counts_by_type?.FACULTY_STAGE ?? 0}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200/80 bg-white/75 p-3.5 dark:border-white/10 dark:bg-slate-900/60">
          <div className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
            {isAr ? sectorLabels.COST_CENTER.ar : sectorLabels.COST_CENTER.en}
          </div>
          <div className="mt-1 font-mono text-xl font-extrabold text-amber-600 dark:text-amber-400">
            {data?.counts_by_type?.COST_CENTER ?? 0}
          </div>
        </div>
      </div>

      {/* Filter & Tree Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-1 flex-wrap items-center gap-2">
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={isAr ? "ابحث بالاسم أو الكود أو مركز التكلفة..." : "Search by name, code, or cost center..."}
            className="min-w-[220px] flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900 dark:text-white"
          />
          <select
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900 dark:text-white"
          >
            <option value="ALL">{isAr ? "كافة المستويات" : "All Unit Levels"}</option>
            {UNIT_TYPE_ORDER.map((ut) => (
              <option key={ut} value={ut}>
                {isAr ? sectorLabels[ut].ar : sectorLabels[ut].en}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => expandAll(true)}
            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            {isAr ? "توسيع الكل" : "Expand All"}
          </button>
          <button
            type="button"
            onClick={() => expandAll(false)}
            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            {isAr ? "طي الكل" : "Collapse All"}
          </button>
        </div>
      </div>

      {/* Hierarchy Tree Body */}
      <div className="rounded-2xl border border-slate-200/80 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-slate-950/50">
        {loading ? (
          <div className="py-10 text-center text-xs text-slate-500">
            {isAr ? "جاري تحميل الهيكل التنظيمي..." : "Loading enterprise org tree..."}
          </div>
        ) : !data?.tree || data.tree.length === 0 ? (
          <div className="space-y-3 py-10 text-center">
            <div className="text-sm font-bold text-slate-700 dark:text-slate-200">
              {isAr ? "لم يتم بناء الهيكل التنظيمي بعد" : "No organizational units configured yet"}
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {isAr
                ? "اضغط على زر المزامنة التلقائية لإنشاء الشجرة الهرمية فوراً من الفروع والكليات/المراحل ومراكز التكلفة الحالية."
                : "Click Auto-Sync to instantly build your org hierarchy from existing campuses, faculties/stages, and cost centers."}
            </p>
            <button
              type="button"
              onClick={handleSyncDefaults}
              disabled={syncing}
              className="rounded-xl px-4 py-2 text-xs font-bold text-white"
              style={{ backgroundColor: "var(--brand-primary, #3730A3)" }}
            >
              {syncButtonLabel}
            </button>
          </div>
        ) : (
          <div className="space-y-1">{data.tree.map((root) => renderTreeNode(root, 0))}</div>
        )}
      </div>

      {/* Add / Edit Org Unit Modal */}
      <CrudModal
        open={modalOpen}
        isAr={isAr}
        onClose={() => setModalOpen(false)}
        title={
          editingUnit
            ? isAr
              ? "تعديل الوحدة التنظيمية"
              : "Edit Organizational Unit"
            : isAr
              ? "إضافة وحدة تنظيمية جديدة"
              : "Add Organizational Unit"
        }
        maxWidthClass="max-w-xl"
      >
        <form onSubmit={handleSaveUnit} className="space-y-3.5 text-xs">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "نوع الوحدة" : "Unit Type"}
              </label>
              <select
                value={form.unit_type}
                onChange={(e) => setForm({ ...form, unit_type: e.target.value as OrgUnitType })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              >
                {UNIT_TYPE_ORDER.map((ut) => (
                  <option key={ut} value={ut}>
                    {isAr ? sectorLabels[ut].ar : sectorLabels[ut].en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "الوحدة الأب (التبعية)" : "Parent Unit"}
              </label>
              <select
                value={form.parent_id}
                onChange={(e) => setForm({ ...form, parent_id: e.target.value })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              >
                <option value="">{isAr ? "— مستوى جذري (بدون أب) —" : "— Root Level (No Parent) —"}</option>
                {(data?.flat_units || [])
                  .filter((u) => !editingUnit || u.id !== editingUnit.id)
                  .map((u) => (
                    <option key={u.id} value={u.id}>
                      [{u.code}] {isAr ? u.name_ar : u.name_en}
                    </option>
                  ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "كود الوحدة (Code)" : "Unit Code"}
              </label>
              <input
                type="text"
                required
                dir="ltr"
                value={form.code}
                onChange={(e) => setForm({ ...form, code: e.target.value })}
                placeholder="e.g. FAC-ENG or DEPT-CS"
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "رمز مركز التكلفة (اختياري)" : "Cost Center Code (optional)"}
              </label>
              <input
                type="text"
                dir="ltr"
                value={form.cost_center_code}
                onChange={(e) => setForm({ ...form, cost_center_code: e.target.value })}
                placeholder="CC-100"
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "الاسم بالعربية" : "Name (Arabic)"}
              </label>
              <input
                type="text"
                required
                value={form.name_ar}
                onChange={(e) => setForm({ ...form, name_ar: e.target.value })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "الاسم بالإنجليزية" : "Name (English)"}
              </label>
              <input
                type="text"
                required
                dir="ltr"
                value={form.name_en}
                onChange={(e) => setForm({ ...form, name_en: e.target.value })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "الهاتف" : "Phone"}
              </label>
              <input
                type="text"
                dir="ltr"
                value={form.phone}
                onChange={(e) => setForm({ ...form, phone: e.target.value })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "البريد الإلكتروني" : "Email"}
              </label>
              <input
                type="email"
                dir="ltr"
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "الترتيب" : "Sort Order"}
              </label>
              <input
                type="number"
                min={0}
                max={9999}
                value={form.sort_order}
                onChange={(e) => setForm({ ...form, sort_order: Number(e.target.value) })}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
              {isAr ? "الموقع / المبنى" : "Location / Building"}
            </label>
            <input
              type="text"
              value={form.location_text}
              onChange={(e) => setForm({ ...form, location_text: e.target.value })}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
            />
          </div>

          <label className="flex items-center gap-2 font-semibold text-slate-700 dark:text-slate-200">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
            />
            <span>{isAr ? "وحدة نشطة" : "Unit Active"}</span>
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setModalOpen(false)}
              className="rounded-xl border border-slate-300 px-4 py-2 font-semibold text-slate-700 dark:border-slate-700 dark:text-slate-200"
            >
              {isAr ? "إلغاء" : "Cancel"}
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-xl px-5 py-2 font-bold text-white disabled:opacity-50"
              style={{ backgroundColor: "var(--brand-primary, #3730A3)" }}
            >
              {saving ? (isAr ? "جاري الحفظ..." : "Saving...") : isAr ? "حفظ الوحدة" : "Save Unit"}
            </button>
          </div>
        </form>
      </CrudModal>
    </div>
  );
}
