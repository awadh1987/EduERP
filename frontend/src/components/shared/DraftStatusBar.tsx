"use client";

import React from "react";

export interface DraftStatusBarProps {
  isAr: boolean;
  hasRestoredDraft: boolean;
  isDirty: boolean;
  lastSavedAt: number | null;
  onReset: () => void;
  className?: string;
}

function formatSavedTime(ts: number | null, isAr: boolean): string {
  if (!ts) return "";
  try {
    return new Date(ts).toLocaleTimeString(isAr ? "ar-YE" : "en-US", {
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function DraftStatusBar({
  isAr,
  hasRestoredDraft,
  isDirty,
  lastSavedAt,
  onReset,
  className = "",
}: DraftStatusBarProps) {
  if (!hasRestoredDraft && !isDirty) return null;

  const savedClock = formatSavedTime(lastSavedAt, isAr);

  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2 text-[11px] font-semibold ${
        hasRestoredDraft
          ? "border-indigo-200 bg-indigo-50/80 text-indigo-800 dark:border-indigo-500/35 dark:bg-indigo-500/15 dark:text-indigo-200"
          : "border-emerald-200 bg-emerald-50/80 text-emerald-800 dark:border-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-200"
      } ${className}`}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <span>💾</span>
        <span>
          {hasRestoredDraft
            ? isAr
              ? "تم حفظ المسودة تلقائياً (مستعادة)"
              : "Draft auto-saved (restored)"
            : isAr
              ? "تم حفظ المسودة تلقائياً"
              : "Draft auto-saved"}
        </span>
        {savedClock && (
          <span className="font-mono text-[10px] opacity-75" dir="ltr">
            · {savedClock}
          </span>
        )}
      </div>
      <button
        type="button"
        onClick={onReset}
        className="rounded-lg border border-current/25 bg-white/80 px-2.5 py-1 text-[11px] font-bold transition hover:bg-white dark:bg-slate-900/70 dark:hover:bg-slate-900"
      >
        {isAr ? "مسح المسودة / تفريغ الحقول" : "Reset Form"}
      </button>
    </div>
  );
}

export const DraftStatusPill = DraftStatusBar;
