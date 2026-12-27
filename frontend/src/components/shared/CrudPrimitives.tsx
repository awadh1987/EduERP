"use client";

import React, { useEffect } from "react";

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
}: CrudToolbarProps) {
  return (
    <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-slate-50/80 p-3.5 sm:p-4">
      {(title || onAdd || onRefresh || extraActions) && (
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
  busy = false,
  error,
  maxWidthClass = "max-w-xl",
  children,
}: CrudModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, busy, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/55 p-4 backdrop-blur-xs"
      dir={isAr ? "rtl" : "ltr"}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div
        className={`w-full ${maxWidthClass} max-h-[90vh] overflow-y-auto rounded-2xl border border-slate-200 bg-white shadow-2xl`}
      >
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 border-b border-slate-200 bg-white px-5 py-4">
          <div>
            <h3 className="text-base font-bold text-slate-900">{title}</h3>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            aria-label={isAr ? "إغلاق" : "Close"}
            className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-bold text-slate-500 hover:bg-slate-100 disabled:opacity-50"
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
          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700">
              {error}
            </div>
          )}
          {children}
          {onSubmit && (
            <div className="flex items-center justify-end gap-2 border-t border-slate-100 pt-4">
              <button
                type="button"
                onClick={onClose}
                disabled={busy}
                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                {isAr ? "إلغاء" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={busy}
                className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-blue-700 disabled:opacity-60"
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
      dir={isAr ? "rtl" : "ltr"}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <div className="w-full max-w-md rounded-2xl border border-rose-200 bg-white p-5 shadow-2xl">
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
}: CrudEmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-slate-50/70 px-6 py-10 text-center">
      <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-50 text-xl font-bold text-blue-600">
        +
      </div>
      <h4 className="text-sm font-bold text-slate-800">{isAr ? titleAr : titleEn}</h4>
      <p className="mt-1 max-w-md text-xs text-slate-500">{isAr ? descAr : descEn}</p>
      {onAdd && (
        <button
          type="button"
          onClick={onAdd}
          className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-blue-700"
        >
          <span>+</span>
          <span>{isAr ? ctaLabelAr : ctaLabelEn}</span>
        </button>
      )}
    </div>
  );
}
