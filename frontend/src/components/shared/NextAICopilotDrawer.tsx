"use client";

import React, { useEffect, useState } from "react";
import { useLocale } from "@/lib/i18n";
import {
  askSocraticTutorApi,
  getAiPolicyApi,
  parseNlReportFiltersApi,
  queryAiCopilotApi,
  type NextAIRoutingPolicy,
} from "@/lib/phaseE5AiApi";

interface AiCitation {
  source_id: string;
  module_scope: string;
  title_ar: string;
  title_en: string;
  route_hint: string;
}

interface ChatMessage {
  role: "user" | "assistant" | "system";
  text: string;
  meta?: string;
  citations?: AiCitation[];
  makerChecker?: boolean;
  configRequired?: boolean;
}

interface NextAICopilotDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  activeModule: string;
  mode?: "staff" | "student_tutor";
  routingPolicy?: NextAIRoutingPolicy;
  hubTitleEn?: string;
  hubTitleAr?: string;
}

export function NextAICopilotDrawer({
  isOpen,
  onClose,
  activeModule,
  mode = "staff",
  routingPolicy: initialPolicy,
  hubTitleEn,
  hubTitleAr,
}: NextAICopilotDrawerProps) {
  const { locale, isAr, dir } = useLocale();
  const [routingPolicy, setRoutingPolicy] = useState<string>(initialPolicy || "LIVE");
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      role: "assistant",
      text:
        mode === "student_tutor"
          ? isAr
            ? "مرحباً بك في المرشد السقراطي الذكي! اسألني عن أي درس وسأرشدك خطوة بخطوة."
            : "Welcome to the Socratic AI Tutor! Ask any lesson question for guided step-by-step hints."
          : isAr
            ? "مرحباً بك في المساعد الذكي للنظام (ERP Copilot). يعمل بتنقيح البيانات الشخصية الإلزامي وبوابة الاعتماد متعدد المراحل."
            : "Welcome to the ERP AI Copilot with mandatory PII redaction and Maker-Checker approval governance.",
    },
  ]);

  useEffect(() => {
    if (!isOpen) return;
    let active = true;
    getAiPolicyApi()
      .then((res) => {
        if (active && res?.effective_routing_policy) {
          setRoutingPolicy(String(res.effective_routing_policy));
        }
      })
      .catch(() => {
        // Policy read optional
      });
    return () => {
      active = false;
    };
  }, [isOpen, locale]);

  if (!isOpen) return null;

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = prompt.trim();
    if (!cleaned || loading) return;

    setMessages((prev) => [...prev, { role: "user", text: cleaned }]);
    setPrompt("");
    setLoading(true);

    try {
      if (mode === "student_tutor") {
        const res = await askSocraticTutorApi({
          course_code: activeModule || "MATH",
          question: cleaned,
          locale,
        });
        setMessages((prev) => [
          ...prev,
          {
            role: "assistant",
            text: String(res.socratic_hint || res.hint || ""),
            meta: res.provider ? `${String(res.provider)} · Socratic Tutor` : "Socratic Tutor",
          },
        ]);
      } else {
        const res = await queryAiCopilotApi({
          prompt: cleaned,
          module_scope: activeModule,
          locale,
        });
        const anyRes = res as unknown as {
          configuration_required?: boolean;
          provider?: string;
          model?: string;
          routing_policy?: string;
          pii_redacted_count?: number;
        };
        setMessages((prev) => [
          ...prev,
          {
            role: anyRes.configuration_required ? "system" : "assistant",
            text: res.answer,
            citations: res.citations,
            makerChecker: res.maker_checker_required,
            configRequired: Boolean(anyRes.configuration_required),
            meta: `${anyRes.provider || "AI"} · ${anyRes.model || ""} · ${anyRes.routing_policy || routingPolicy} · PII redacted: ${anyRes.pii_redacted_count ?? 0}`,
          },
        ]);
      }
    } catch (err: unknown) {
      setMessages((prev) => [
        ...prev,
        {
          role: "system",
          text:
            err instanceof Error
              ? err.message
              : isAr
                ? "تعذر الاتصال بمحرك الذكاء الاصطناعي حالياً."
                : "Could not reach the AI Copilot backend.",
          configRequired: true,
        },
      ]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div dir={dir} className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]" onClick={onClose}>
      <aside
        className="flex h-full w-full max-w-md flex-col border-s border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <div>
            <div className="flex items-center gap-2">
              <span className="inline-block h-2.5 w-2.5 rounded-full bg-emerald-500" />
              <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                {mode === "student_tutor"
                  ? isAr
                    ? "المرشد السقراطي الذكي"
                    : "Socratic AI Tutor"
                  : isAr
                    ? hubTitleAr || "المساعد الذكي للنظام (ERP Copilot)"
                    : hubTitleEn || "ERP AI Copilot"}
              </h2>
            </div>
            <p className="mt-0.5 text-[11px] text-slate-500">
              {routingPolicy} · {isAr ? "تنقيح PII مفعّل" : "PII Gate ON"} · {activeModule}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md px-2 py-1 text-xs font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            ✕
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4 text-xs">
          {messages.map((m, idx) => (
            <div
              key={idx}
              className={`rounded-xl p-3 leading-relaxed whitespace-pre-line ${
                m.role === "user"
                  ? "ms-8 bg-indigo-600 text-white"
                  : m.configRequired
                    ? "me-4 border border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200"
                    : "me-4 border border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              }`}
            >
              <div>{m.text}</div>
              {m.makerChecker && (
                <div className="mt-2 rounded bg-amber-100 px-2 py-1 text-[10px] font-bold text-amber-900">
                  {isAr ? "يتطلب اعتماد Maker-Checker قبل التنفيذ" : "Maker-Checker Approval Required"}
                </div>
              )}
              {m.citations && m.citations.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {m.citations.map((c) => (
                    <span
                      key={c.source_id}
                      className="rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] text-indigo-700"
                    >
                      [{c.source_id}] {isAr ? c.title_ar : c.title_en}
                    </span>
                  ))}
                </div>
              )}
              {m.meta && <div className="mt-1.5 font-mono text-[10px] opacity-70">{m.meta}</div>}
            </div>
          ))}
        </div>

        <form onSubmit={handleSend} className="border-t border-slate-200 p-3 dark:border-slate-800">
          <div className="flex gap-2">
            <input
              type="text"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder={
                mode === "student_tutor"
                  ? isAr
                    ? "اسأل عن أي مفهوم دراسي..."
                    : "Ask about any lesson concept..."
                  : isAr
                    ? "اسأل المساعد الذكي حول المدرسة أو التقارير..."
                    : "Ask the ERP Copilot about your school..."
              }
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
            <button
              type="submit"
              disabled={loading || !prompt.trim()}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {loading ? "..." : isAr ? "إرسال" : "Send"}
            </button>
          </div>
        </form>
      </aside>
    </div>
  );
}

export function NextSuperAdminAiGovernanceCard() {
  const { locale, isAr } = useLocale();
  const [nlQuery, setNlQuery] = useState("");
  const [parsedResult, setParsedResult] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function handleParse(e: React.FormEvent) {
    e.preventDefault();
    if (!nlQuery.trim()) return;
    setErrorMsg(null);
    try {
      const res = await parseNlReportFiltersApi(nlQuery.trim());
      setParsedResult(JSON.stringify(res, null, 2));
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to parse NL report filters.");
    }
  }

  return (
    <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <h3 className="text-sm font-bold">{isAr ? "مرشح التقارير باللغة الطبيعية (AI)" : "AI Natural-Language Report Filter"}</h3>
      <form onSubmit={handleParse} className="flex gap-2">
        <input
          value={nlQuery}
          onChange={(e) => setNlQuery(e.target.value)}
          placeholder={isAr ? "مثال: الطلاب المتغيبون هذا الأسبوع..." : "e.g. overdue tuition invoices this month..."}
          className="flex-1 rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
        />
        <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white">
          {isAr ? "تحليل" : "Parse"}
        </button>
      </form>
      {errorMsg && <div className="text-xs text-rose-600">{errorMsg}</div>}
      {parsedResult && (
        <pre dir="ltr" className="overflow-x-auto rounded-lg bg-slate-950 p-3 font-mono text-[11px] text-emerald-300">
          {parsedResult}
        </pre>
      )}
    </div>
  );
}
