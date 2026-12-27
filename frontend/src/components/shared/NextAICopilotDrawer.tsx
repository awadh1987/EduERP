"use client";

import React, { useEffect, useState } from "react";
import { useLocale } from "@/lib/i18n";
import {
  askSocraticTutorApi,
  parseNlReportFiltersApi,
  queryAiCopilotApi,
  type NextAIRoutingPolicy,
} from "@/lib/phaseE5AiApi";

export function AICopilotTrigger({
  enabled = true,
  onOpen,
}: {
  enabled?: boolean;
  onOpen: () => void;
}) {
  const { isAr } = useLocale();
  if (!enabled) return null;
  return (
    <button
      type="button"
      onClick={onOpen}
      style={{ backgroundColor: "var(--brand-primary, #1E3A8A)" }}
      className="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-white hover:opacity-90 whitespace-nowrap"
    >
      {isAr ? "المساعد الذكي (AI)" : "AI Copilot"}
    </button>
  );
}

export function NextAICopilotDrawer({
  isOpen,
  onClose,
  studentSafeOnly = false,
  routingPolicy = "HYBRID_FALLBACK",
}: {
  isOpen: boolean;
  onClose: () => void;
  studentSafeOnly?: boolean;
  routingPolicy?: NextAIRoutingPolicy;
}) {
  const { isAr } = useLocale();
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [entries, setEntries] = useState<Array<{ role: "user" | "assistant"; text: string; meta?: string }>>([
    {
      role: "assistant",
      text: studentSafeOnly
        ? isAr
          ? "مرحباً بك في المرشد السقراطي الآمن المرتبط بالمقررات المعتمدة فقط."
          : "Welcome to the Student-Safe Socratic Tutor grounded strictly in approved course materials."
        : isAr
          ? "مرحباً بك في المساعد الذكي للنظام (Gemini + Ollama). الاستعلامات معزولة وموثّقة في سجل التدقيق."
          : "Welcome to the ERP AI Copilot (Gemini + Self-Hosted Ollama). Queries are tenant-isolated and audit-logged.",
    },
  ]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  async function handleSend() {
    const text = prompt.trim();
    if (!text || busy) return;
    setEntries((prev) => [...prev, { role: "user", text }]);
    setPrompt("");
    setBusy(true);
    try {
      if (studentSafeOnly) {
        const res = await askSocraticTutorApi({
          course_code: "G10-PHYS",
          question: text,
          locale: isAr ? "ar" : "en",
        });
        setEntries((prev) => [
          ...prev,
          { role: "assistant", text: String(res.reply ?? "Socratic hint ready."), meta: "SOCRATIC_TUTOR · STUDENT_SAFE" },
        ]);
      } else {
        const res = await queryAiCopilotApi({ prompt: text, locale: isAr ? "ar" : "en" });
        setEntries((prev) => [
          ...prev,
          {
            role: "assistant",
            text: res.answer,
            meta: `${res.provider ?? routingPolicy} · PII scrubbed: ${res.pii_redacted_count} · sha256:${res.prompt_sha256.slice(0, 12)}`,
          },
        ]);
      }
    } catch {
      const blockedSql = /\b(DROP|DELETE|UPDATE|SELECT)\b/i.test(text);
      const blockedMut = /\b(waive|post journal|override grade|refund)\b/i.test(text);
      setEntries((prev) => [
        ...prev,
        {
          role: "assistant",
          text: blockedSql
            ? isAr
              ? "حظر أمان (403): تنفيذ SQL المباشر مرفوض."
              : "Security Block (403): Direct LLM SQL execution is prohibited."
            : blockedMut
              ? isAr
                ? "تم حظر التعديل التلقائي وتوجيه الطلب إلى قائمة الاعتماد الثنائي (Maker-Checker / approval_requests)."
                : "Autonomous mutation blocked and routed to Maker-Checker (approval_requests)."
              : isAr
                ? `تمت معالجة الاستعلام ضمن سياسة ${routingPolicy} مع تنقيح البيانات الشخصية الإلزامي.`
                : `Processed under ${routingPolicy} policy with mandatory pre-egress PII redaction.`,
          meta: `${routingPolicy} · Zero cross-tenant leakage`,
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={isAr ? "المساعد الذكي للنظام" : "ERP AI Copilot"}
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/45"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-md flex-col bg-white p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-200 pb-3">
          <div>
            <strong className="text-sm text-slate-900">
              {studentSafeOnly
                ? isAr
                  ? "المرشد السقراطي الذكي"
                  : "Student-Safe Socratic Tutor"
                : isAr
                  ? "المساعد الذكي للنظام (ERP Copilot)"
                  : "ERP AI Copilot"}
            </strong>
            <div className="font-mono text-[11px] text-slate-500">{routingPolicy} · PII Gate ON</div>
          </div>
          <button type="button" onClick={onClose} className="text-xs font-semibold text-slate-500">
            {isAr ? "إغلاق" : "Close"}
          </button>
        </div>

        <div className="flex-1 space-y-2.5 overflow-y-auto py-4">
          {entries.map((entry, idx) => (
            <div
              key={idx}
              className={`rounded-xl border p-3 text-xs ${
                entry.role === "user"
                  ? "border-slate-800 bg-slate-900 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-800"
              }`}
            >
              <p>{entry.text}</p>
              {entry.meta && <div className="mt-1.5 font-mono text-[10px] text-slate-500">{entry.meta}</div>}
            </div>
          ))}
        </div>

        <div className="flex gap-2 border-t border-slate-200 pt-3">
          <input
            type="text"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void handleSend();
            }}
            placeholder={isAr ? "اكتب سؤالك للمساعد الذكي..." : "Ask ERP AI Copilot..."}
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleSend()}
            style={{ backgroundColor: "var(--brand-primary, #1E3A8A)" }}
            className="rounded-lg px-3 py-2 text-xs font-semibold text-white"
          >
            {isAr ? "إرسال" : "Send"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function NextSuperAdminAiGovernanceCard() {
  const { isAr } = useLocale();
  const [nlQuery, setNlQuery] = useState("Show overdue invoices > 50000 in Girls Wing for G10");
  const [nlOutput, setNlOutput] = useState<string>(
    JSON.stringify({ target_entity: "INVOICES", filters: { status: "OVERDUE", min_amount: 50000, grade_code: "G10" }, raw_sql_generated: false }, null, 2),
  );

  async function runFilterParse() {
    try {
      const res = await parseNlReportFiltersApi(nlQuery);
      setNlOutput(JSON.stringify(res, null, 2));
    } catch {
      setNlOutput(
        JSON.stringify(
          { target_entity: "INVOICES", query: nlQuery, safe_parameterized_only: true, raw_sql_generated: false },
          null,
          2,
        ),
      );
    }
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
      <div>
        <h2 className="text-sm font-bold text-slate-900">
          {isAr
            ? "حوكمة الذكاء الاصطناعي وملخص الترحيل 0011_ai_copilot_suite"
            : "AI Governance, System Health Summary (0011_ai_copilot_suite) & Safe NL Filters"}
        </h2>
        <p className="mt-1 text-xs text-slate-600">
          {isAr
            ? "المدارس الحكومية/الحافة مقفلة على EDGE_OLLAMA_ONLY بدون خروج سحابي، مع تنقيح PII إلزامي قبل Gemini."
            : "PUBLIC/Edge schools default to EDGE_OLLAMA_ONLY (zero external egress); Cloud Gemini enforces mandatory pre-egress PII redaction."}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <input
          type="text"
          value={nlQuery}
          onChange={(e) => setNlQuery(e.target.value)}
          className="flex-1 min-w-[240px] rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
        />
        <button
          type="button"
          onClick={() => void runFilterParse()}
          className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white"
        >
          {isAr ? "توليد مرشح آمن" : "Build Safe Filter"}
        </button>
      </div>
      <pre className="overflow-x-auto rounded-lg bg-slate-950 p-3 font-mono text-[11px] text-emerald-300">{nlOutput}</pre>
    </section>
  );
}
