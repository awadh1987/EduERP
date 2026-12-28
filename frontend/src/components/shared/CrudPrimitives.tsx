"use client";

import React, { useCallback, useEffect, useId, useMemo, useState } from "react";
import { BulkImportExportWizard } from "@/components/shared/BulkImportExportWizard";

// ------------------------------------------------------------------
// Shared Binary Download Helper (XLSX / CSV / Branded PDF / ZIP)
// ------------------------------------------------------------------
export async function downloadBulkBinary(
  url: string,
  options: {
    method?: "GET" | "POST";
    body?: Record<string, unknown>;
    locale?: string;
    fallbackFilename: string;
    openInTab?: boolean;
  },
): Promise<{ filename: string; docCount: string | null; verifyTokens: string | null }> {
  const { method = "POST", body, locale = "ar", fallbackFilename, openInTab = false } = options;
  const headers: Record<string, string> = {
    "Accept-Language": locale,
    "X-Requested-With": "school-erp-web",
  };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(url, {
    method,
    credentials: "include",
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = `Download failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") msg = data.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }
  const blob = await res.blob();
  const disp = res.headers.get("Content-Disposition") || "";
  const match = disp.match(/filename="?([^"]+)"?/i);
  const filename = match?.[1] || fallbackFilename;
  const objUrl = URL.createObjectURL(blob);
  if (openInTab) {
    window.open(objUrl, "_blank", "noopener,noreferrer");
  } else {
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
  }
  return {
    filename,
    docCount: res.headers.get("X-Document-Count") || res.headers.get("X-Export-Row-Count"),
    verifyTokens: res.headers.get("X-Verification-Tokens") || res.headers.get("X-Document-Verification-Token"),
  };
}

// ------------------------------------------------------------------
// Universal Bulk Selection Hook
// ------------------------------------------------------------------
export interface BulkSelectionState<T> {
  selectedIds: string[];
  selectedSet: Set<string>;
  selectedCount: number;
  selectedItems: T[];
  isSelected: (id: string) => boolean;
  toggleOne: (id: string) => void;
  selectAllVisible: () => void;
  selectAllMatching: (allIds: string[]) => void;
  clearSelection: () => void;
  allVisibleSelected: boolean;
  someVisibleSelected: boolean;
}

export function useBulkSelection<T extends { id?: string }>(
  items: T[],
  getId?: (item: T) => string,
): BulkSelectionState<T> {
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  const resolveId = useCallback(
    (item: T): string => (getId ? getId(item) : String(item.id ?? "")),
    [getId],
  );

  const visibleIds = useMemo(
    () => items.map(resolveId).filter((v) => v.length > 0),
    [items, resolveId],
  );

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  const isSelected = useCallback((id: string) => selectedSet.has(id), [selectedSet]);

  const toggleOne = useCallback((id: string) => {
    if (!id) return;
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  }, []);

  const allVisibleSelected = useMemo(
    () => visibleIds.length > 0 && visibleIds.every((id) => selectedSet.has(id)),
    [visibleIds, selectedSet],
  );

  const someVisibleSelected = useMemo(
    () => visibleIds.some((id) => selectedSet.has(id)) && !allVisibleSelected,
    [visibleIds, selectedSet, allVisibleSelected],
  );

  const selectAllVisible = useCallback(() => {
    setSelectedIds((prev) => {
      const prevSet = new Set(prev);
      const everyVisible = visibleIds.length > 0 && visibleIds.every((id) => prevSet.has(id));
      if (everyVisible) {
        const visSet = new Set(visibleIds);
        return prev.filter((id) => !visSet.has(id));
      }
      const merged = new Set(prev);
      for (const id of visibleIds) merged.add(id);
      return Array.from(merged);
    });
  }, [visibleIds]);

  const selectAllMatching = useCallback((allIds: string[]) => {
    setSelectedIds(Array.from(new Set(allIds.filter(Boolean))));
  }, []);

  const clearSelection = useCallback(() => {
    setSelectedIds([]);
  }, []);

  const selectedItems = useMemo(
    () => items.filter((item) => selectedSet.has(resolveId(item))),
    [items, selectedSet, resolveId],
  );

  return {
    selectedIds,
    selectedSet,
    selectedCount: selectedIds.length,
    selectedItems,
    isSelected,
    toggleOne,
    selectAllVisible,
    selectAllMatching,
    clearSelection,
    allVisibleSelected,
    someVisibleSelected,
  };
}

// ------------------------------------------------------------------
// Bilingual Sticky/Floating Bulk Action Bar
// ------------------------------------------------------------------
export interface BulkWorkflowAction {
  id: string;
  labelAr: string;
  labelEn: string;
  icon?: string;
  tone?: "primary" | "emerald" | "amber" | "rose" | "indigo" | "slate";
  disabled?: boolean;
  onClick: () => void;
}

export interface BulkPdfPackOption {
  id: string;
  labelAr: string;
  labelEn: string;
  onClick: () => void;
}

export interface BulkActionBarProps {
  isAr: boolean;
  selectedCount: number;
  totalMatchingCount?: number;
  onSelectAllMatching?: () => void;
  onClear: () => void;
  busy?: boolean;
  onExportXlsx?: () => void;
  onExportCsv?: () => void;
  onPrintPdfPack?: () => void;
  pdfPackLabelAr?: string;
  pdfPackLabelEn?: string;
  pdfPackOptions?: BulkPdfPackOption[];
  workflowActions?: BulkWorkflowAction[];
  onBulkDelete?: () => Promise<void> | void;
  deleteLabelAr?: string;
  deleteLabelEn?: string;
  deleteActionType?: "delete" | "archive" | "deactivate";
  deleteDetailMessageAr?: string;
  deleteDetailMessageEn?: string;
}

const TONE_CLASSES: Record<NonNullable<BulkWorkflowAction["tone"]>, string> = {
  primary: "bg-blue-600 text-white hover:bg-blue-500 border-blue-500",
  emerald: "bg-emerald-600 text-white hover:bg-emerald-500 border-emerald-500",
  amber: "bg-amber-500 text-slate-950 hover:bg-amber-400 border-amber-400",
  rose: "bg-rose-600 text-white hover:bg-rose-500 border-rose-500",
  indigo: "bg-indigo-600 text-white hover:bg-indigo-500 border-indigo-500",
  slate: "bg-slate-700 text-white hover:bg-slate-600 border-slate-600",
};

export function BulkActionBar({
  isAr,
  selectedCount,
  totalMatchingCount,
  onSelectAllMatching,
  onClear,
  busy = false,
  onExportXlsx,
  onExportCsv,
  onPrintPdfPack,
  pdfPackLabelAr = "طباعة حزمة PDF",
  pdfPackLabelEn = "Print Branded PDF Pack",
  pdfPackOptions,
  workflowActions,
  onBulkDelete,
  deleteLabelAr = "حذف / أرشفة المحدد",
  deleteLabelEn = "Bulk Delete / Archive",
  deleteActionType = "delete",
  deleteDetailMessageAr,
  deleteDetailMessageEn,
}: BulkActionBarProps) {
  const [pdfMenuOpen, setPdfMenuOpen] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteErr, setDeleteErr] = useState<string | null>(null);

  if (selectedCount <= 0) return null;

  async function handleConfirmBulkDelete() {
    if (!onBulkDelete) return;
    setDeleteBusy(true);
    setDeleteErr(null);
    try {
      await onBulkDelete();
      setConfirmOpen(false);
    } catch (err: unknown) {
      setDeleteErr(err instanceof Error ? err.message : "Bulk operation failed.");
    } finally {
      setDeleteBusy(false);
    }
  }

  return (
    <>
      <div
        dir={isAr ? "rtl" : "ltr"}
        className="sticky bottom-3 z-30 my-2 flex flex-wrap items-center justify-between gap-2.5 rounded-2xl border border-slate-700 bg-slate-900/95 px-4 py-3 text-white shadow-2xl backdrop-blur-md"
      >
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-500/20 px-3 py-1 text-xs font-extrabold text-blue-200 ring-1 ring-blue-400/40">
            <span>✓</span>
            <span>
              {isAr ? `تم تحديد ${selectedCount} سجل` : `${selectedCount} selected`}
            </span>
          </span>
          {typeof totalMatchingCount === "number" &&
            totalMatchingCount > selectedCount &&
            onSelectAllMatching && (
              <button
                type="button"
                disabled={busy}
                onClick={onSelectAllMatching}
                className="rounded-lg border border-slate-600 bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-blue-200 transition hover:bg-slate-700 disabled:opacity-50"
              >
                {isAr
                  ? `تحديد الكل المطابق (${totalMatchingCount})`
                  : `Select all matching (${totalMatchingCount})`}
              </button>
            )}
          <button
            type="button"
            disabled={busy}
            onClick={onClear}
            className="rounded-lg px-2 py-1 text-[11px] font-semibold text-slate-300 transition hover:bg-slate-800 hover:text-white disabled:opacity-50"
          >
            {isAr ? "إلغاء التحديد" : "Clear"}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {onExportXlsx && (
            <button
              type="button"
              disabled={busy}
              onClick={onExportXlsx}
              className="inline-flex items-center gap-1 rounded-xl border border-emerald-500/40 bg-emerald-600/90 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-emerald-500 disabled:opacity-50"
            >
              <span>📊</span>
              <span>{isAr ? "تصدير XLSX" : "Export XLSX"}</span>
            </button>
          )}
          {onExportCsv && (
            <button
              type="button"
              disabled={busy}
              onClick={onExportCsv}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-600 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-100 transition hover:bg-slate-700 disabled:opacity-50"
            >
              <span>📄</span>
              <span>{isAr ? "تصدير CSV" : "Export CSV"}</span>
            </button>
          )}
          {pdfPackOptions && pdfPackOptions.length > 0 ? (
            <div className="relative">
              <button
                type="button"
                disabled={busy}
                onClick={() => setPdfMenuOpen((o) => !o)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-400/50 bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-indigo-500 disabled:opacity-50"
              >
                <span>🖨️</span>
                <span>{isAr ? pdfPackLabelAr : pdfPackLabelEn}</span>
                <span className="text-[10px]">▾</span>
              </button>
              {pdfMenuOpen && (
                <div className="absolute bottom-full end-0 mb-2 w-64 rounded-xl border border-slate-200 bg-white p-1.5 text-slate-900 shadow-2xl">
                  {pdfPackOptions.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => {
                        setPdfMenuOpen(false);
                        opt.onClick();
                      }}
                      className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-start text-xs font-semibold text-slate-700 transition hover:bg-indigo-50 hover:text-indigo-700"
                    >
                      <span>{isAr ? opt.labelAr : opt.labelEn}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : (
            onPrintPdfPack && (
              <button
                type="button"
                disabled={busy}
                onClick={onPrintPdfPack}
                className="inline-flex items-center gap-1 rounded-xl border border-indigo-400/50 bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-indigo-500 disabled:opacity-50"
              >
                <span>🖨️</span>
                <span>{isAr ? pdfPackLabelAr : pdfPackLabelEn}</span>
              </button>
            )
          )}

          {workflowActions?.map((act) => (
            <button
              key={act.id}
              type="button"
              disabled={busy || act.disabled}
              onClick={act.onClick}
              className={`inline-flex items-center gap-1 rounded-xl border px-3 py-1.5 text-xs font-bold transition disabled:opacity-50 ${
                TONE_CLASSES[act.tone || "primary"]
              }`}
            >
              {act.icon && <span>{act.icon}</span>}
              <span>{isAr ? act.labelAr : act.labelEn}</span>
            </button>
          ))}

          {onBulkDelete && (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setDeleteErr(null);
                setConfirmOpen(true);
              }}
              className="inline-flex items-center gap-1 rounded-xl border border-rose-500/50 bg-rose-600/90 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-rose-500 disabled:opacity-50"
            >
              <span>🗑️</span>
              <span>{isAr ? deleteLabelAr : deleteLabelEn}</span>
            </button>
          )}
        </div>
      </div>

      {onBulkDelete && (
        <ConfirmDeleteModal
          open={confirmOpen}
          isAr={isAr}
          itemLabel={
            isAr ? `${selectedCount} سجل محدد` : `${selectedCount} selected records`
          }
          actionType={deleteActionType}
          detailMessage={isAr ? deleteDetailMessageAr : deleteDetailMessageEn}
          busy={deleteBusy}
          error={deleteErr}
          onCancel={() => setConfirmOpen(false)}
          onConfirm={() => void handleConfirmBulkDelete()}
        />
      )}
    </>
  );
}

// ------------------------------------------------------------------
// CrudToolbar (with inline Import XLSX/CSV & Export / Print PDF)
// ------------------------------------------------------------------
export interface CrudFilterOption {
  value: string;
  labelAr: string;
  labelEn: string;
}

export interface CrudToolbarProps {
  isAr: boolean;
  title?: string;
  subtitle?: string;
  totalCount?: number;
  search?: string;
  onSearchChange?: (val: string) => void;
  searchPlaceholderAr?: string;
  searchPlaceholderEn?: string;
  filterValue?: string;
  onFilterChange?: (val: string) => void;
  filterOptions?: CrudFilterOption[];
  addLabelAr?: string;
  addLabelEn?: string;
  onAdd?: () => void;
  onRefresh?: () => void;
  refreshing?: boolean;
  extraActions?: React.ReactNode;
  /** Phase B: Module key for inline BulkImportExportWizard (13 supported modules) */
  bulkModuleKey?: string;
  bulkCampusId?: string;
  bulkYearId?: string;
  onBulkImportClick?: () => void;
  onBulkExportClick?: () => void;
  onQuickPdfPack?: () => void;
  quickPdfLabelAr?: string;
  quickPdfLabelEn?: string;
  onBulkComplete?: () => void;
}

export function CrudToolbar({
  isAr,
  title,
  subtitle,
  totalCount,
  search,
  onSearchChange,
  searchPlaceholderAr = "بحث بالاسم أو الكود...",
  searchPlaceholderEn = "Search by name or code...",
  filterValue,
  onFilterChange,
  filterOptions,
  addLabelAr = "إضافة جديد",
  addLabelEn = "Add New",
  onAdd,
  onRefresh,
  refreshing = false,
  extraActions,
  bulkModuleKey,
  bulkCampusId,
  bulkYearId,
  onBulkImportClick,
  onBulkExportClick,
  onQuickPdfPack,
  quickPdfLabelAr = "حزمة PDF رسمية",
  quickPdfLabelEn = "Branded PDF Pack",
  onBulkComplete,
}: CrudToolbarProps) {
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardMode, setWizardMode] = useState<"import" | "export">("import");
  const toolbarUid = useId().replace(/:/g, "");
  const fieldPrefix = bulkModuleKey ? `crud-${bulkModuleKey}-${toolbarUid}` : `crud-${toolbarUid}`;

  const showImportBtn = Boolean(onBulkImportClick || bulkModuleKey);
  const showExportBtn = Boolean(onBulkExportClick || bulkModuleKey);

  return (
    <>
      <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-slate-50/80 p-3.5 sm:p-4">
        {(title || onAdd || onRefresh || extraActions || showImportBtn || showExportBtn || onQuickPdfPack) && (
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div>
              {title && (
                <div className="flex items-center gap-2">
                  <h3 className="text-base font-bold text-slate-900">{title}</h3>
                  {typeof totalCount === "number" && (
                    <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-[11px] font-bold text-slate-700">
                      {totalCount}
                    </span>
                  )}
                </div>
              )}
              {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {showImportBtn && (
                <button
                  type="button"
                  onClick={() => {
                    if (onBulkImportClick) {
                      onBulkImportClick();
                    } else {
                      setWizardMode("import");
                      setWizardOpen(true);
                    }
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-800 transition hover:bg-emerald-100"
                >
                  <span>📥</span>
                  <span>{isAr ? "استيراد (XLSX/CSV)" : "Import (XLSX/CSV)"}</span>
                </button>
              )}
              {showExportBtn && (
                <button
                  type="button"
                  onClick={() => {
                    if (onBulkExportClick) {
                      onBulkExportClick();
                    } else {
                      setWizardMode("export");
                      setWizardOpen(true);
                    }
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-bold text-indigo-800 transition hover:bg-indigo-100"
                >
                  <span>🖨️</span>
                  <span>{isAr ? "تصدير / طباعة PDF" : "Export / Print PDF"}</span>
                </button>
              )}
              {onQuickPdfPack && (
                <button
                  type="button"
                  onClick={onQuickPdfPack}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-violet-200 bg-violet-50 px-3 py-2 text-xs font-bold text-violet-800 transition hover:bg-violet-100"
                >
                  <span>📑</span>
                  <span>{isAr ? quickPdfLabelAr : quickPdfLabelEn}</span>
                </button>
              )}
              {extraActions}
              {onRefresh && (
                <button
                  type="button"
                  onClick={onRefresh}
                  disabled={refreshing}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100 disabled:opacity-50"
                >
                  <span className={refreshing ? "inline-block animate-spin" : ""}>↻</span>
                  <span>{isAr ? "تحديث" : "Refresh"}</span>
                </button>
              )}
              {onAdd && (
                <button
                  type="button"
                  onClick={onAdd}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-blue-700"
                >
                  <span className="text-sm leading-none">+</span>
                  <span>{isAr ? addLabelAr : addLabelEn}</span>
                </button>
              )}
            </div>
          </div>
        )}

        {(onSearchChange || (filterOptions && onFilterChange)) && (
          <div className="flex flex-wrap items-center gap-2">
            {onSearchChange && (
              <div className="relative min-w-[200px] flex-1">
                <input
                  id={`${fieldPrefix}-search`}
                  name={`${fieldPrefix}_search`}
                  aria-label={isAr ? searchPlaceholderAr : searchPlaceholderEn}
                  type="search"
                  value={search ?? ""}
                  onChange={(e) => onSearchChange(e.target.value)}
                  placeholder={isAr ? searchPlaceholderAr : searchPlaceholderEn}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs text-slate-900 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                />
              </div>
            )}
            {filterOptions && onFilterChange && (
              <select
                id={`${fieldPrefix}-filter`}
                name={`${fieldPrefix}_filter`}
                aria-label={isAr ? "تصفية النتائج" : "Filter records"}
                value={filterValue ?? ""}
                onChange={(e) => onFilterChange(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 outline-none focus:border-blue-500"
              >
                {filterOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {isAr ? opt.labelAr : opt.labelEn}
                  </option>
                ))}
              </select>
            )}
          </div>
        )}
      </div>

      {bulkModuleKey && wizardOpen && (
        <BulkImportExportWizard
          isOpen={wizardOpen}
          onClose={() => setWizardOpen(false)}
          activeCampusId={bulkCampusId}
          activeYearId={bulkYearId}
          initialModule={bulkModuleKey}
          initialMode={wizardMode}
          onCommitted={onBulkComplete}
        />
      )}
    </>
  );
}

export interface CrudModalProps {
  open: boolean;
  isAr: boolean;
  title: string;
  subtitle?: string;
  onClose: () => void;
  onSubmit?: (e: React.FormEvent) => void;
  submitLabelAr?: string;
  submitLabelEn?: string;
  submitDisabled?: boolean;
  /** When true, clicking the dark backdrop shows a non-destructive draft-saved guard before closing. */
  hasUnsavedDraft?: boolean;
  busy?: boolean;
  error?: string | null;
  maxWidthClass?: string;
  children: React.ReactNode;
}

export function CrudModal({
  open,
  isAr,
  title,
  subtitle,
  onClose,
  onSubmit,
  submitLabelAr = "حفظ التغييرات",
  submitLabelEn = "Save Changes",
  submitDisabled = false,
  hasUnsavedDraft = false,
  busy = false,
  error,
  maxWidthClass = "max-w-xl",
  children,
}: CrudModalProps) {
  const [backdropGuardArmed, setBackdropGuardArmed] = useState(false);

  useEffect(() => {
    if (!open) {
      setBackdropGuardArmed(false);
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, busy, onClose]);

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/55 px-4 pt-6 pb-6 backdrop-blur-xs"
      dir={isAr ? "rtl" : "ltr"}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) {
          if (hasUnsavedDraft && !backdropGuardArmed) {
            setBackdropGuardArmed(true);
            return;
          }
          setBackdropGuardArmed(false);
          onClose();
        }
      }}
    >
      <div
        className={`erp-thin-scroll w-full ${maxWidthClass} max-h-[88vh] overflow-y-auto rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-white/10 dark:bg-slate-900`}
      >
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 border-b border-slate-200 bg-white/95 px-5 py-4 backdrop-blur-md dark:border-white/10 dark:bg-slate-900/95">
          <div>
            <h3 className="text-base font-bold text-slate-900 dark:text-white">{title}</h3>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label={isAr ? "إغلاق" : "Close"}
            className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-bold text-slate-500 hover:bg-slate-100 disabled:opacity-50 dark:border-white/10 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            ✕
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            onSubmit?.(e);
          }}
          className="space-y-4 p-5"
        >
          {backdropGuardArmed && hasUnsavedDraft && (
            <div
              role="status"
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200"
            >
              <span>
                {isAr
                  ? "💾 تم حفظ مسودتك تلقائياً — انقر خارج النافذة مجدداً أو اضغط إغلاق للمتابعة لاحقاً دون فقدان بياناتك."
                  : "💾 Your draft is safely auto-saved — click outside again or press Close to resume later without losing work."}
              </span>
              <button
                type="button"
                onClick={() => setBackdropGuardArmed(false)}
                className="rounded-lg border border-amber-400/50 bg-white/80 px-2 py-0.5 text-[11px] font-bold text-amber-900 hover:bg-white dark:bg-slate-900/70 dark:text-amber-200"
              >
                {isAr ? "متابعة الإدخال" : "Keep Editing"}
              </button>
            </div>
          )}
          {error && (
            <div
              dir="auto"
              className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200"
            >
              {error}
            </div>
          )}
          {children}
          {onSubmit && (
            <div className="flex items-center justify-end gap-2 border-t border-slate-100 pt-4 dark:border-white/10">
              <button
                type="button"
                onClick={onClose}
                disabled={busy}
                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
              >
                {isAr ? "إلغاء" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={busy || submitDisabled}
                className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy && (
                  <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white" />
                )}
                <span>{isAr ? submitLabelAr : submitLabelEn}</span>
              </button>
            </div>
          )}
        </form>
      </div>
    </div>
  );
}

export interface ConfirmDeleteModalProps {
  open: boolean;
  isAr: boolean;
  itemLabel: string;
  actionType?: "delete" | "archive" | "deactivate";
  detailMessage?: string;
  busy?: boolean;
  error?: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ConfirmDeleteModal({
  open,
  isAr,
  itemLabel,
  actionType = "delete",
  detailMessage,
  busy = false,
  error,
  onCancel,
  onConfirm,
}: ConfirmDeleteModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, busy, onCancel]);

  if (!open) return null;

  const verbAr =
    actionType === "archive" ? "أرشفة" : actionType === "deactivate" ? "تعطيل" : "حذف";
  const verbEn =
    actionType === "archive" ? "Archive" : actionType === "deactivate" ? "Deactivate" : "Delete";

  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/60 px-4 pt-6 pb-6 backdrop-blur-xs"
      dir={isAr ? "rtl" : "ltr"}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div className="erp-thin-scroll max-h-[88vh] w-full max-w-md overflow-y-auto rounded-2xl border border-rose-200 bg-white p-5 shadow-2xl dark:border-rose-500/30 dark:bg-slate-900">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-rose-100 text-lg font-bold text-rose-700">
            !
          </div>
          <div className="space-y-1">
            <h3 className="text-base font-bold text-slate-900">
              {isAr ? `تأكيد ${verbAr} السجل` : `Confirm ${verbEn}`}
            </h3>
            <p className="text-xs leading-relaxed text-slate-600">
              {isAr
                ? `هل أنت متأكد من ${verbAr} "${itemLabel}"؟`
                : `Are you sure you want to ${verbEn.toLowerCase()} "${itemLabel}"?`}
            </p>
            {detailMessage && <p className="text-xs text-slate-500">{detailMessage}</p>}
          </div>
        </div>

        {error && (
          <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}

        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {isAr ? "إلغاء" : "Cancel"}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-rose-700 disabled:opacity-60"
          >
            {busy && (
              <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white" />
            )}
            <span>{isAr ? `تأكيد ${verbAr}` : `Confirm ${verbEn}`}</span>
          </button>
        </div>
      </div>
    </div>
  );
}

export interface CrudEmptyStateProps {
  isAr: boolean;
  titleAr: string;
  titleEn: string;
  descAr?: string;
  descEn?: string;
  ctaLabelAr?: string;
  ctaLabelEn?: string;
  onAdd?: () => void;
  /** Optional 3-Step Self-Guiding Workflow Pill shown above the action buttons */
  workflowSteps?: Array<{ ar: string; en: string }>;
  /** Optional 1-click Bulk Import shortcut */
  onBulkImport?: () => void;
  bulkImportLabelAr?: string;
  bulkImportLabelEn?: string;
  /** Optional 1-click Starter Template Pack shortcut */
  onApplyStarterPack?: () => void;
  starterPackLabelAr?: string;
  starterPackLabelEn?: string;
  starterPackBusy?: boolean;
}

export function CrudEmptyState({
  isAr,
  titleAr,
  titleEn,
  descAr = "لا توجد سجلات مطابقة بعد. ابدأ بإنشاء أول سجل ليظهر هنا ويُحفظ في قاعدة البيانات.",
  descEn = "No records found yet. Create the first record to persist it in PostgreSQL.",
  ctaLabelAr = "إضافة أول سجل",
  ctaLabelEn = "Add First Record",
  onAdd,
  workflowSteps,
  onBulkImport,
  bulkImportLabelAr = "استيراد جماعي (Excel / CSV)",
  bulkImportLabelEn = "Bulk Import (Excel / CSV)",
  onApplyStarterPack,
  starterPackLabelAr = "تطبيق حزمة البداية الجاهزة",
  starterPackLabelEn = "Apply Starter Pack",
  starterPackBusy = false,
}: CrudEmptyStateProps) {
  const steps =
    workflowSteps && workflowSteps.length > 0
      ? workflowSteps
      : [
          { ar: "1. أضف أول سجل أو استورد ملفاً", en: "1. Add first record or import" },
          { ar: "2. راجع البيانات والربط", en: "2. Review & verify mapping" },
          { ar: "3. ابدأ التشغيل والتقارير الفورية", en: "3. Go live with instant reports" },
        ];

  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-slate-50/70 px-6 py-9 text-center dark:border-white/15 dark:bg-slate-900/40">
      <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-xl font-bold text-indigo-600 dark:bg-indigo-500/20 dark:text-indigo-300">
        +
      </div>
      <h4 className="text-sm font-extrabold text-slate-800 dark:text-white">
        {isAr ? titleAr : titleEn}
      </h4>
      <p className="mt-1 max-w-lg text-xs text-slate-500 dark:text-slate-400">
        {isAr ? descAr : descEn}
      </p>

      {/* Self-Guiding 3-Step Workflow Pill */}
      <div className="mt-4 flex flex-wrap items-center justify-center gap-1.5 rounded-full border border-indigo-200/80 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-700 shadow-2xs dark:border-indigo-500/30 dark:bg-slate-900 dark:text-slate-200">
        {steps.map((st, idx) => (
          <React.Fragment key={idx}>
            <span className="inline-flex items-center gap-1">
              <span className="h-1.5 w-1.5 rounded-full bg-indigo-500" />
              <span>{isAr ? st.ar : st.en}</span>
            </span>
            {idx < steps.length - 1 && (
              <span className="px-1 text-slate-300 dark:text-slate-600">{isAr ? "←" : "→"}</span>
            )}
          </React.Fragment>
        ))}
      </div>

      {/* Primary Action + Optional 1-Click Import / Starter Pack Shortcuts */}
      {(onAdd || onBulkImport || onApplyStarterPack) && (
        <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
          {onAdd && (
            <button
              type="button"
              onClick={onAdd}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-indigo-700"
            >
              <span>+</span>
              <span>{isAr ? ctaLabelAr : ctaLabelEn}</span>
            </button>
          )}
          {onBulkImport && (
            <button
              type="button"
              onClick={onBulkImport}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-800 dark:text-slate-100"
            >
              <span>⇪</span>
              <span>{isAr ? bulkImportLabelAr : bulkImportLabelEn}</span>
            </button>
          )}
          {onApplyStarterPack && (
            <button
              type="button"
              disabled={starterPackBusy}
              onClick={onApplyStarterPack}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 text-xs font-bold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
            >
              <span>✦</span>
              <span>
                {starterPackBusy
                  ? isAr
                    ? "جاري التطبيق..."
                    : "Applying..."
                  : isAr
                    ? starterPackLabelAr
                    : starterPackLabelEn}
              </span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
