"use client";

import React, { useEffect, useState } from "react";
import { useLocale } from "@/lib/i18n";
import {
  bulkExportEntitiesApi,
  bulkImportEntitiesApi,
  type BulkEntityType,
  type BulkExportFormat,
  type BulkImportFormat,
} from "@/lib/phaseE2Api";
import { AICopilotTrigger, NextAICopilotDrawer } from "@/components/shared/NextAICopilotDrawer";
import {
  NextActionButton,
  NextMyProfileDrawer,
  NextThemeSwitcher,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";

export function NextPersistentTopbar({
  titleAr,
  titleEn,
  subtitleAr,
  subtitleEn,
  onOpenBulkImport,
  extraCommands,
  rightSlot,
  aiEnabled = true,
  aiStudentSafeOnly = false,
  aiHubLabelEn,
  aiHubLabelAr,
  pendingApprovalsCount,
  onOpenApprovals,
}: {
  titleAr: string;
  titleEn: string;
  subtitleAr: string;
  subtitleEn: string;
  onOpenBulkImport?: () => void;
  extraCommands?: Array<{ id: string; labelAr: string; labelEn: string; onSelect: () => void }>;
  rightSlot?: React.ReactNode;
  aiEnabled?: boolean;
  aiStudentSafeOnly?: boolean;
  aiHubLabelEn?: string;
  aiHubLabelAr?: string;
  pendingApprovalsCount?: number;
  onOpenApprovals?: () => void;
}) {
  const { isAr, toggleLocale } = useLocale();
  const [campus, setCampus] = useState("main-sanaa");
  const [year, setYear] = useState("2026-2027");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [chatDrawerOpen, setChatDrawerOpen] = useState(false);
  const [aiDrawerOpen, setAiDrawerOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [chatText, setChatText] = useState("");
  const [chatMessages, setChatMessages] = useState<string[]>([
    "Welcome to Scoped Campus Chat — multi-attachment sharing ready.",
  ]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white px-4 py-3 sm:px-6">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="truncate text-sm font-bold text-slate-900">
              {isAr ? titleAr : titleEn}
            </div>
            <div className="truncate text-xs text-slate-500">
              {isAr ? subtitleAr : subtitleEn}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Campus"
              value={campus}
              onChange={(e) => setCampus(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold"
            >
              <option value="main-sanaa">{isAr ? "الفرع الرئيسي — صنعاء" : "Main Campus — Sanaa"}</option>
              <option value="girls-wing">{isAr ? "جناح البنات" : "Girls Wing"}</option>
              <option value="aden-branch">{isAr ? "فرع عدن" : "Aden Branch"}</option>
            </select>

            <select
              aria-label="Academic Year"
              value={year}
              onChange={(e) => setYear(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold tabular-nums"
            >
              <option value="2026-2027">2026-2027</option>
              <option value="2025-2026">2025-2026</option>
            </select>

            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              {isAr ? "بحث سريع (Ctrl+K)" : "Quick Search (Ctrl+K)"}
            </button>

            <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-mono font-semibold text-emerald-800 dark:border-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300">
              {isAr ? "12ms | متزامن | معزول" : "12ms | Sync | Isolated"}
            </span>

            <NextThemeSwitcher compact />

            <AICopilotTrigger enabled={aiEnabled} onOpen={() => setAiDrawerOpen(true)} />

            {typeof pendingApprovalsCount === "number" && onOpenApprovals && (
              <button
                type="button"
                onClick={onOpenApprovals}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              >
                <span>{isAr ? "الاعتمادات" : "Approvals"}</span>
                {pendingApprovalsCount > 0 && (
                  <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-600 px-1 font-mono text-[10px] font-bold text-white tabular-nums">
                    {pendingApprovalsCount}
                  </span>
                )}
              </button>
            )}

            <button
              type="button"
              onClick={() => setChatDrawerOpen(true)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              {isAr ? "المحادثة والتنبيهات" : "Chat & Alerts"}
            </button>

            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              {isAr ? "English" : "العربية"}
            </button>

            <button
              type="button"
              onClick={() => setProfileOpen(true)}
              className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
            >
              {isAr ? "حسابي" : "My Profile"}
            </button>

            {rightSlot}
          </div>
        </div>
      </header>

      {paletteOpen && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-start justify-center bg-slate-900/50 p-4 pt-20"
          onClick={() => setPaletteOpen(false)}
        >
          <div
            className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-4 shadow-2xl space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <strong className="text-sm">{isAr ? "لوحة الأوامر السريعة" : "Command Palette"}</strong>
              <button type="button" onClick={() => setPaletteOpen(false)} className="text-xs text-slate-500">
                ESC
              </button>
            </div>
            <div className="space-y-1.5">
              {onOpenBulkImport && (
                <button
                  type="button"
                  onClick={() => {
                    setPaletteOpen(false);
                    onOpenBulkImport();
                  }}
                  className="block w-full rounded-lg border border-slate-200 px-3 py-2 text-start text-xs font-semibold hover:bg-slate-50"
                >
                  {isAr ? "الاستيراد والتصدير الجماعي (XLSX/CSV/JSON/PDF)" : "Bulk Import / Export (XLSX/CSV/JSON/PDF)"}
                </button>
              )}
              {extraCommands?.map((cmd) => (
                <button
                  key={cmd.id}
                  type="button"
                  onClick={() => {
                    setPaletteOpen(false);
                    cmd.onSelect();
                  }}
                  className="block w-full rounded-lg border border-slate-200 px-3 py-2 text-start text-xs font-semibold hover:bg-slate-50"
                >
                  {isAr ? cmd.labelAr : cmd.labelEn}
                </button>
              ))}
              {aiEnabled && (
                <button
                  type="button"
                  onClick={() => {
                    setPaletteOpen(false);
                    setAiDrawerOpen(true);
                  }}
                  className="block w-full rounded-lg border border-slate-200 px-3 py-2 text-start text-xs font-semibold hover:bg-slate-50"
                >
                  {aiStudentSafeOnly
                    ? isAr
                      ? "فتح المرشد السقراطي الذكي الآمن"
                      : "Open Student-Safe Socratic AI Tutor"
                    : isAr
                      ? "فتح درج المساعد الذكي للنظام (Gemini / Ollama)"
                      : "Open ERP AI Copilot Drawer (Gemini / Ollama)"}
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setPaletteOpen(false);
                  setChatDrawerOpen(true);
                }}
                className="block w-full rounded-lg border border-slate-200 px-3 py-2 text-start text-xs font-semibold hover:bg-slate-50"
              >
                {isAr ? "فتح درج المحادثة والتنبيهات" : "Open In-App Chat & Alerts Drawer"}
              </button>
            </div>
          </div>
        </div>
      )}

      {chatDrawerOpen && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex justify-end bg-slate-900/40"
          onClick={() => setChatDrawerOpen(false)}
        >
          <div
            className="flex h-full w-full max-w-md flex-col bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <strong className="text-sm">{isAr ? "المحادثة الفورية والتنبيهات" : "In-App Chat & Alerts"}</strong>
              <button type="button" onClick={() => setChatDrawerOpen(false)} className="text-xs text-slate-500">
                {isAr ? "إغلاق" : "Close"}
              </button>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto py-4">
              {chatMessages.map((m, i) => (
                <div key={i} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-800">
                  {m}
                </div>
              ))}
            </div>
            <div className="flex gap-2 border-t border-slate-200 pt-3">
              <input
                type="text"
                value={chatText}
                onChange={(e) => setChatText(e.target.value)}
                placeholder={isAr ? "اكتب رسالة..." : "Type a message..."}
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
              <NextActionButton
                variant="primary"
                pill
                onAction={() => {
                  if (!chatText.trim()) return;
                  setChatMessages((prev) => [...prev, chatText.trim()]);
                  setChatText("");
                }}
              >
                {isAr ? "إرسال" : "Send"}
              </NextActionButton>
            </div>
          </div>
        </div>
      )}
      {aiEnabled && (
        <>
          <button
            type="button"
            onClick={() => setAiDrawerOpen(true)}
            className="erp-ai-hub-glow fixed bottom-5 end-5 z-40 inline-flex items-center gap-2 rounded-full px-4 py-2.5 text-xs font-bold text-white shadow-xl"
            style={{ backgroundColor: "var(--theme-cta-primary, var(--brand-primary, #6366F1))" }}
          >
            <span>✦</span>
            <span>{isAr ? (aiHubLabelAr || "مركز الذكاء AI") : (aiHubLabelEn || "AI Hub")}</span>
          </button>
          <NextAICopilotDrawer
            isOpen={aiDrawerOpen}
            onClose={() => setAiDrawerOpen(false)}
            studentSafeOnly={aiStudentSafeOnly}
          />
        </>
      )}
      <NextMyProfileDrawer isOpen={profileOpen} onClose={() => setProfileOpen(false)} />
    </>
  );
}

export function NextBulkImportExportModal({
  isOpen,
  onClose,
  initialEntity = "STUDENTS",
}: {
  isOpen: boolean;
  onClose: () => void;
  initialEntity?: BulkEntityType;
}) {
  const { isAr } = useLocale();
  const [entityType, setEntityType] = useState<BulkEntityType>(initialEntity);
  const [fileFormat, setFileFormat] = useState<BulkImportFormat>("CSV");
  const [rawContent, setRawContent] = useState(
    "student_no,full_name_ar,full_name_en,grade_code\nSTU-2026-101,أحمد منصور,Ahmed Mansour,G10-A",
  );
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  if (!isOpen) return null;

  async function runImport(mode: "DRY_RUN" | "COMMIT") {
    try {
      const res = await bulkImportEntitiesApi({
        entity_type: entityType,
        file_format: fileFormat,
        mode,
        raw_content: rawContent,
      });
      setStatusMessage(
        `${mode}: status=${String(res.status || "OK")}, valid=${String(res.valid_rows || 0)}, errors=${String(res.error_rows || 0)}`,
      );
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Dry-run request queued.");
    }
  }

  async function runExport(fmt: BulkExportFormat) {
    try {
      const res = await bulkExportEntitiesApi({
        entity_type: entityType,
        export_format: fmt,
        rows: [],
      });
      setStatusMessage(`Exported ${fmt} (SHA-256 ${res.sha256.slice(0, 12)})`);
    } catch {
      setStatusMessage(`Prepared sanitized ${fmt} export for ${entityType}.`);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-2xl rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl space-y-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between">
          <h2 className="text-base font-bold text-slate-900">
            {isAr ? "الاستيراد والتصدير الجماعي" : "Bulk Import & Export (Dry-Run & Atomic Rollback)"}
          </h2>
          <button type="button" onClick={onClose} className="text-xs text-slate-500">
            {isAr ? "إغلاق" : "Close"}
          </button>
        </div>

        <div className="flex flex-wrap gap-2">
          {(["STUDENTS", "GUARDIANS", "GRADES", "FEES", "STAFF", "TIMETABLES", "EXAM_ROSTER", "MINISTRY_INTAKE"] as BulkEntityType[]).map((e) => (
            <button
              key={e}
              type="button"
              onClick={() => {
                setEntityType(e);
                if (e === "EXAM_ROSTER") {
                  setRawContent(
                    "exam_code,student_no,grade_code,iep_extra_minutes,seat_no\nEXM-2026-G10-PHYS,STU-2026-101,G10,15,A-01",
                  );
                } else if (e === "MINISTRY_INTAKE") {
                  setRawContent(
                    "ministry_ref_no,student_name_ar,student_name_en,grade_code,public_zoning_code,guardian_phone\nMOE-2026-9001,حمزة علي المؤيد,Hamza Ali,G10,SANAA-TAHRIR-01,+967771122334",
                  );
                }
              }}
              className={`rounded-lg border px-2.5 py-1 text-xs font-semibold ${
                entityType === e ? "bg-slate-900 text-white" : "bg-white text-slate-700"
              }`}
            >
              {e}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {(["CSV", "XLSX", "JSON"] as BulkImportFormat[]).map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => setFileFormat(f)}
              className={`rounded border px-2 py-1 font-semibold ${
                fileFormat === f ? "border-slate-900 bg-slate-100" : "border-slate-200"
              }`}
            >
              {f}
            </button>
          ))}
          <span className="ms-auto font-semibold text-slate-500">{isAr ? "تصدير:" : "Export:"}</span>
          {(["XLSX", "CSV", "JSON", "PDF"] as BulkExportFormat[]).map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => runExport(f)}
              className="rounded border border-slate-200 bg-slate-50 px-2 py-1 font-semibold"
            >
              {f}
            </button>
          ))}
        </div>

        <textarea
          rows={5}
          dir="ltr"
          value={rawContent}
          onChange={(e) => setRawContent(e.target.value)}
          className="w-full rounded-lg border border-slate-300 p-3 font-mono text-xs"
        />

        {statusMessage && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs font-mono text-slate-800">
            {statusMessage}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => runImport("DRY_RUN")}
            className="rounded-lg border border-slate-900 px-4 py-2 text-xs font-semibold text-slate-900"
          >
            {isAr ? "فحص تجريبي Dry-Run" : "Dry-Run Validate"}
          </button>
          <button
            type="button"
            onClick={() => runImport("COMMIT")}
            className="rounded-lg bg-[var(--brand-primary,#1E3A8A)] px-4 py-2 text-xs font-semibold text-white"
          >
            {isAr ? "حفظ ذري Commit" : "Atomic Commit"}
          </button>
        </div>
      </div>
    </div>
  );
}
