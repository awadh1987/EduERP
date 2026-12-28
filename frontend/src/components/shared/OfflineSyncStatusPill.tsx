"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useLocale } from "@/lib/i18n";
import {
  clearOfflineMutations,
  evaluateOfflineLease,
  listOfflineMutations,
  OFFLINE_LEASE_EVENT,
  OFFLINE_OUTBOX_EVENT,
  removeOfflineMutation,
  replayOfflineOutbox,
  type OfflineLeaseEvaluation,
  type OfflineOutboxItem,
} from "@/lib/offlineOutbox";
import { usePwaInstallPrompt } from "@/lib/usePwaInstall";
import { PwaInstallDialog } from "@/components/shared/PwaInstallDialog";

interface OfflineSyncStatusPillProps {
  tenantSlug?: string;
}

export function OfflineSyncStatusPill({ tenantSlug }: OfflineSyncStatusPillProps) {
  const { isAr, dir, brand } = useLocale();
  const effectiveSlug = tenantSlug || brand?.slug || "platform";
  const [isOnline, setIsOnline] = useState(true);
  const [items, setItems] = useState<OfflineOutboxItem[]>([]);
  const [leaseEval, setLeaseEval] = useState<OfflineLeaseEvaluation | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [open, setOpen] = useState(false);
  const [lastSyncNote, setLastSyncNote] = useState<string | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const pwa = usePwaInstallPrompt();

  const refreshQueue = useCallback(async () => {
    const rows = await listOfflineMutations(effectiveSlug);
    setItems(rows);
    setLeaseEval(evaluateOfflineLease(effectiveSlug));
  }, [effectiveSlug]);

  const handleSyncNow = useCallback(async () => {
    if (syncing) return;
    setSyncing(true);
    setLastSyncNote(null);
    try {
      const res = await replayOfflineOutbox(effectiveSlug);
      await refreshQueue();
      if (res.syncedCount > 0) {
        setLastSyncNote(
          isAr
            ? `تمت مزامنة ${res.syncedCount} عملية بنجاح.`
            : `Synced ${res.syncedCount} queued action(s).`,
        );
      } else if (res.remainingCount === 0) {
        setLastSyncNote(
          isAr ? "جميع البيانات متزامنة مع السحابة." : "All data is synced with cloud.",
        );
      } else if (res.failedCount > 0) {
        setLastSyncNote(
          isAr
            ? `تعذر ترحيل ${res.failedCount} عملية — راجع التفاصيل أدناه.`
            : `${res.failedCount} item(s) failed validation — inspect below.`,
        );
      }
    } finally {
      setSyncing(false);
    }
  }, [effectiveSlug, isAr, refreshQueue, syncing]);

  useEffect(() => {
    setIsOnline(typeof navigator !== "undefined" ? navigator.onLine : true);
    void refreshQueue();

    const onOnline = () => {
      setIsOnline(true);
      void handleSyncNow();
    };
    const onOffline = () => {
      setIsOnline(false);
    };
    const onOutboxChanged = () => {
      void refreshQueue();
    };

    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    window.addEventListener(OFFLINE_OUTBOX_EVENT, onOutboxChanged);
    window.addEventListener(OFFLINE_LEASE_EVENT, onOutboxChanged);

    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      window.removeEventListener(OFFLINE_OUTBOX_EVENT, onOutboxChanged);
      window.removeEventListener(OFFLINE_LEASE_EVENT, onOutboxChanged);
    };
  }, [refreshQueue, handleSyncNow]);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [open]);

  const queueCount = items.length;
  const isHealthyOnline = isOnline && queueCount === 0;

  const pillLabel = isHealthyOnline
    ? isAr
      ? "🟢 متصل"
      : "🟢 Online"
    : !isOnline
      ? isAr
        ? `🟠 بدون إنترنت (${queueCount} بالانتظار)`
        : `🟠 Offline (${queueCount} queued)`
      : isAr
        ? `🟠 بالانتظار (${queueCount})`
        : `🟠 Syncing (${queueCount} queued)`;

  return (
    <div ref={popoverRef} className="relative" dir={dir}>
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        title={
          isAr
            ? "حالة الاتصال وطابور المزامنة المحلي بدون إنترنت"
            : "Connectivity & Offline Sync Outbox"
        }
        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-bold transition ${
          isHealthyOnline
            ? "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200"
            : "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200"
        }`}
      >
        <span>{pillLabel}</span>
      </button>

      {open && (
        <div
          className={`absolute top-full z-50 mt-2 w-80 sm:w-96 rounded-2xl border border-slate-200 bg-white p-4 text-xs text-slate-800 shadow-2xl dark:border-white/15 dark:bg-slate-900 dark:text-slate-100 ${
            isAr ? "left-0" : "right-0"
          }`}
        >
          <div className="flex items-center justify-between gap-2 border-b border-slate-200 pb-2.5 dark:border-white/10">
            <div>
              <div className="font-extrabold">
                {isAr ? "طابور المزامنة المحلي (IndexedDB)" : "Offline Sync Outbox (IndexedDB)"}
              </div>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                {isOnline
                  ? isAr
                    ? "الاتصال بالسحابة متاح حالياً"
                    : "Cloud connectivity active"
                  : isAr
                    ? "لا يوجد اتصال — تُحفظ العمليات محلياً وتُرحّل تلقائياً"
                    : "Offline — operations queue locally and auto-replay"}
              </div>
            </div>
            <button
              type="button"
              disabled={syncing || !isOnline}
              onClick={() => void handleSyncNow()}
              className="rounded-lg bg-indigo-600 px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {syncing
                ? isAr
                  ? "جاري..."
                  : "Syncing..."
                : isAr
                  ? "🔄 مزامنة الآن"
                  : "🔄 Sync Now"}
            </button>
          </div>

          {leaseEval && !leaseEval.allowed && leaseEval.reason !== "UNAUTHENTICATED" && (
            <div className="mt-2.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-2 text-[11px] font-semibold text-rose-800 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200">
              🔒 {isAr ? leaseEval.message_ar : leaseEval.message_en}
            </div>
          )}

          {leaseEval && leaseEval.allowed && (
            <div className="mt-2 flex items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800/70 dark:text-slate-300">
              <span>{isAr ? "رخصة العمل دون اتصال (14 يوماً)" : "Offline Auth Lease (14-Day Cap)"}</span>
              <span className="font-mono font-bold text-emerald-700 dark:text-emerald-300">
                {isAr ? `متبقي ${leaseEval.remainingDays} يوم` : `${leaseEval.remainingDays}d left`}
              </span>
            </div>
          )}

          {lastSyncNote && (
            <div className="mt-2.5 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-[11px] font-semibold text-indigo-800 dark:border-indigo-500/30 dark:bg-indigo-950/40 dark:text-indigo-200">
              {lastSyncNote}
            </div>
          )}

          <div className="mt-3 max-h-56 space-y-2 overflow-y-auto">
            {items.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-4 text-center text-[11px] text-slate-500 dark:border-white/10 dark:text-slate-400">
                {isAr
                  ? "لا توجد عمليات معلّقة في طابور عدم الاتصال."
                  : "No pending mutations in your offline outbox."}
              </div>
            ) : (
              items.map((item) => (
                <div
                  key={item.id}
                  className="rounded-xl border border-slate-200 bg-slate-50 p-2.5 dark:border-white/10 dark:bg-slate-800/60"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-bold">
                        {isAr ? item.label_ar : item.label_en}
                      </div>
                      <div className="mt-0.5 truncate font-mono text-[10px] text-slate-500">
                        {item.method} {item.endpoint}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void removeOfflineMutation(item.id, effectiveSlug)}
                      title={isAr ? "حذف من الطابور" : "Remove"}
                      className="rounded px-1.5 py-0.5 text-[10px] font-bold text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/40"
                    >
                      ✕
                    </button>
                  </div>
                  <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-500">
                    <span>
                      {item.status === "FAILED"
                        ? isAr
                          ? "⚠️ فشل الترحيل"
                          : "⚠️ Failed"
                        : isAr
                          ? "⏳ بانتظار المزامنة"
                          : "⏳ Pending"}{" "}
                      · #{item.attempts}
                    </span>
                    <span className="font-mono">{item.idempotencyKey.slice(0, 8)}</span>
                  </div>
                  {item.lastError && (
                    <div className="mt-1 rounded bg-rose-50 px-2 py-1 text-[10px] text-rose-700 dark:bg-rose-950/40 dark:text-rose-300">
                      {item.lastError}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-2.5 dark:border-white/10">
            <div className="flex items-center gap-2">
              <Link
                href="/downloads"
                onClick={() => setOpen(false)}
                className="font-bold text-indigo-600 hover:underline dark:text-indigo-400"
              >
                📥 {isAr ? "مركز التحميل" : "Downloads Hub"}
              </Link>
              {!pwa.isInstalled && (
                <button
                  type="button"
                  onClick={() => {
                    setOpen(false);
                    void pwa.promptInstall();
                  }}
                  className="font-bold text-emerald-700 hover:underline dark:text-emerald-400"
                >
                  📲 {isAr ? "تثبيت PWA" : "Install PWA"}
                </button>
              )}
            </div>
            {items.length > 0 && (
              <button
                type="button"
                onClick={() => void clearOfflineMutations(effectiveSlug)}
                className="text-[11px] font-semibold text-rose-600 hover:underline"
              >
                {isAr ? "مسح الكل" : "Clear All"}
              </button>
            )}
          </div>
        </div>
      )}

      <PwaInstallDialog
        open={pwa.instructionsOpen}
        onClose={() => pwa.setInstructionsOpen(false)}
        os={pwa.os}
        canNativePrompt={pwa.canNativePrompt}
        isInstalled={pwa.isInstalled}
        onTriggerNative={() => void pwa.promptInstall()}
      />
    </div>
  );
}
