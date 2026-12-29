"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { sanitizeSafeRedirectUrl } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  AiTtsFallbackError,
  askSocraticTutorApi,
  confirmAiProposalApi,
  deleteAiCopilotSessionApi,
  getAiPolicyApi,
  parseNlReportFiltersApi,
  queryAiCopilotApi,
  querySuperAdminAiCopilotApi,
  sendAiMultimodalAssistApi,
  sendAiVoiceIntentApi,
  synthesizeAiCopilotTtsApi,
  type NextAIRoutingPolicy,
  type NextAiTtsDialect,
  type NextCopilotKpiCard,
  type NextCopilotMultimodalResponse,
  type NextCopilotPendingAction,
  type NextCopilotStarterPrompt,
  type NextCopilotSuggestedAction,
  type NextCopilotTable,
} from "@/lib/phaseE5AiApi";

interface AiCitation {
  source_id: string;
  module_scope: string;
  title_ar: string;
  title_en: string;
  route_hint: string;
}

interface ProposalUiState {
  status: "PENDING_CONFIRMATION" | "SUBMITTED_TO_MAKER_CHECKER" | "REJECTED";
  approvalRequestId?: string | null;
  busy?: boolean;
  error?: string | null;
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  meta?: string;
  inputMode?: "text" | "voice" | "attachment";
  citations?: AiCitation[];
  makerChecker?: boolean;
  rbacBlocked?: boolean;
  configRequired?: boolean;
  kpiCards?: NextCopilotKpiCard[];
  tables?: NextCopilotTable[];
  suggestedActions?: NextCopilotSuggestedAction[];
  pendingAction?: NextCopilotPendingAction | null;
  reasoningSteps?: string[];
  followUpSuggestions?: string[];
  multimodal?: NextCopilotMultimodalResponse["multimodal_extraction"] | null;
}

const THINKING_PHRASES_AR = [
  "يحلل سياق السؤال والشاشة الحالية...",
  "يفحص البيانات المباشرة ويستنتج الإجابة...",
  "يربط النتائج ويصيغ التوصيات...",
];

const THINKING_PHRASES_EN = [
  "Analyzing your question & active screen...",
  "Inspecting authorized live records...",
  "Synthesizing cross-module insights...",
];

const ACTIVE_MODULE_LABELS: Record<string, { ar: string; en: string }> = {
  admissions: { ar: "القبول والتسجيل", en: "Admissions" },
  university_admissions: { ar: "القبول الجامعي", en: "University Admissions" },
  students: { ar: "شؤون الطلاب", en: "Students" },
  finance: { ar: "المالية والرسوم", en: "Finance & Tuition" },
  budget_vs_actual: { ar: "الموازنة مقابل الفعلي", en: "Budget vs Actual" },
  timetable: { ar: "الجداول والاختبارات (P11)", en: "Timetable & Exams (P11)" },
  timetabling_p11: { ar: "الجداول والاختبارات (P11)", en: "Timetable & Exams (P11)" },
  clearance_release: { ar: "إخلاء الطرف (P12)", en: "Clearance (P12)" },
  student_affairs: { ar: "شؤون الطلاب والإخلاء", en: "Student Affairs" },
  assets_maintenance: { ar: "الأصول والصيانة (P15)", en: "Assets & Maintenance (P15)" },
  assets_p15: { ar: "الأصول والصيانة (P15)", en: "Assets & Maintenance (P15)" },
  hr: { ar: "الموارد البشرية والرواتب (P14)", en: "HR & Payroll (P14)" },
  hr_payroll: { ar: "الموارد البشرية والرواتب (P14)", en: "HR & Payroll (P14)" },
  online_learning: { ar: "التعلم الإلكتروني", en: "LMS" },
  academics: { ar: "الأكاديمي والدرجات", en: "Academics" },
  overview: { ar: "نظرة عامة", en: "Overview" },
  fleet: { ar: "أسطول المنشآت", en: "Institutions Fleet" },
  general: { ar: "لوحة التحكم", en: "Dashboard" },
};

function getModuleDisplayLabel(mod: string, isAr: boolean): string {
  const key = (mod || "general").toLowerCase();
  const hit = ACTIVE_MODULE_LABELS[key];
  if (hit) return isAr ? hit.ar : hit.en;
  return key.replace(/[_-]+/g, " ");
}

function renderCopilotInline(text: string): React.ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={i} className="font-bold text-slate-950 dark:text-white">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={i}
          className="rounded bg-black/10 px-1 py-0.5 font-mono text-[0.9em] dark:bg-white/15"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2 && !part.startsWith("**")) {
      return (
        <em key={i} className="italic">
          {part.slice(1, -1)}
        </em>
      );
    }
    return <React.Fragment key={i}>{part}</React.Fragment>;
  });
}

function renderCopilotMarkdown(text: string): React.ReactNode {
  const lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];
  let paras: string[] = [];
  let ulItems: string[] = [];
  let olItems: string[] = [];

  const flushP = (k: string) => {
    if (!paras.length) return;
    const joined = paras.join("\n").trim();
    paras = [];
    if (joined) {
      blocks.push(
        <p key={k} dir="auto" style={{ unicodeBidi: "plaintext" }} className="whitespace-pre-wrap break-words leading-relaxed">
          {renderCopilotInline(joined)}
        </p>,
      );
    }
  };
  const flushUl = (k: string) => {
    if (!ulItems.length) return;
    const items = [...ulItems];
    ulItems = [];
    blocks.push(
      <ul key={k} className="list-disc space-y-1 ps-4 marker:text-indigo-500 dark:marker:text-indigo-400">
        {items.map((it, idx) => (
          <li key={idx} dir="auto" style={{ unicodeBidi: "plaintext" }} className="break-words leading-relaxed">
            {renderCopilotInline(it)}
          </li>
        ))}
      </ul>,
    );
  };
  const flushOl = (k: string) => {
    if (!olItems.length) return;
    const items = [...olItems];
    olItems = [];
    blocks.push(
      <ol key={k} className="list-decimal space-y-1 ps-5 marker:font-semibold marker:text-indigo-600 dark:marker:text-indigo-400">
        {items.map((it, idx) => (
          <li key={idx} dir="auto" style={{ unicodeBidi: "plaintext" }} className="break-words leading-relaxed">
            {renderCopilotInline(it)}
          </li>
        ))}
      </ol>,
    );
  };

  lines.forEach((line, idx) => {
    const t = line.trim();
    if (!t) {
      flushP(`p_${idx}`);
      flushUl(`ul_${idx}`);
      flushOl(`ol_${idx}`);
      return;
    }
    const hMatch = t.match(/^#{1,3}\s+(.+)$/);
    if (hMatch) {
      flushP(`p_${idx}`);
      flushUl(`ul_${idx}`);
      flushOl(`ol_${idx}`);
      blocks.push(
        <h4 key={`h_${idx}`} dir="auto" style={{ unicodeBidi: "plaintext" }} className="pt-1 text-[12px] font-bold text-slate-900 dark:text-slate-100">
          {renderCopilotInline(hMatch[1])}
        </h4>,
      );
      return;
    }
    const ulMatch = t.match(/^[-*•]\s+(.+)$/);
    if (ulMatch) {
      flushP(`p_${idx}`);
      flushOl(`ol_${idx}`);
      ulItems.push(ulMatch[1]);
      return;
    }
    const olMatch = t.match(/^\d+[.)]\s+(.+)$/);
    if (olMatch) {
      flushP(`p_${idx}`);
      flushUl(`ul_${idx}`);
      olItems.push(olMatch[1]);
      return;
    }
    flushUl(`ul_${idx}`);
    flushOl(`ol_${idx}`);
    paras.push(line);
  });

  flushP("p_end");
  flushUl("ul_end");
  flushOl("ol_end");
  return <div className="space-y-1.5">{blocks}</div>;
}

interface SpeechRecognitionInstanceLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((ev: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

interface NextAICopilotDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  activeModule: string;
  mode?: "staff" | "student_tutor";
  surface?: "admin" | "portal" | "super_admin";
  institutionType?: string;
  userRoleHint?: string;
  onNavigateModule?: (moduleId: string) => void;
  routingPolicy?: NextAIRoutingPolicy;
  hubTitleEn?: string;
  hubTitleAr?: string;
}

function buildFallbackStarters(
  surface: "admin" | "portal" | "super_admin",
  institutionType: string | undefined,
  isAr: boolean,
): NextCopilotStarterPrompt[] {
  if (surface === "super_admin") {
    return [
      {
        id: "sa-1",
        label: isAr ? "ملخص الأسطول" : "Fleet Overview",
        prompt: isAr ? "اعرض ملخص أسطول المنشآت التعليمية النشطة والمعلّقة" : "Summarize active and suspended educational institutions",
      },
      {
        id: "sa-2",
        label: isAr ? "توزيع القطاعات" : "Sector Breakdown",
        prompt: isAr ? "كم عدد الجامعات مقابل المدارس النشطة؟" : "How many universities vs K-12 schools are active?",
      },
    ];
  }
  if (surface === "portal") {
    return [
      {
        id: "p-1",
        label: isAr ? "مقعد الاختبار" : "My Exam Seat",
        prompt: isAr ? "أين قاعة ومقعد الاختبار الخاص بي؟" : "Show my exam hall and seat assignment",
      },
      {
        id: "p-2",
        label: isAr ? "إخلاء الطرف" : "My Clearance",
        prompt: isAr ? "اعرض حالة إخلاء الطرف الخاص بي" : "Check my digital clearance status and holds",
      },
      {
        id: "p-3",
        label: isAr ? "رصيدي ومعدلي" : "Balance & Grades",
        prompt: isAr ? "ما هو رصيدي المالي ومعدلي الدراسي؟" : "What is my fee balance and GPA?",
      },
    ];
  }
  const it = (institutionType || "K12_SCHOOL").toUpperCase();
  if (it === "COLLEGE_UNIVERSITY") {
    return [
      {
        id: "u-1",
        label: isAr ? "الطلاب والتحصيل" : "Enrollment & Fees",
        prompt: isAr ? "اعرض ملخص تسجيل الطلاب ونسبة تحصيل الرسوم والذمم المتأخرة" : "Show student enrollment, fee collection rate, and overdue receivables",
      },
      {
        id: "u-2",
        label: isAr ? "تشغيل الحرم (P10–P15)" : "Campus Ops P10–P15",
        prompt: isAr ? "ما حالة تصاريح البوابة وتعارضات القاعات وبلاغات الصيانة؟" : "Show gate passes, timetable clashes, and open maintenance tickets",
      },
      {
        id: "u-3",
        label: isAr ? "بلاغ صيانة قاعة" : "Maintenance Draft",
        prompt: isAr ? "افتح بلاغ صيانة تكييف لقاعة 101" : "Open an AC maintenance ticket for room 101",
      },
    ];
  }
  return [
    {
      id: "k-1",
      label: isAr ? "مؤشرات المدرسة" : "School KPIs",
      prompt: isAr ? "اعرض ملخص الطلاب ونسبة تحصيل الرسوم والذمم المتأخرة" : "Show active students, tuition collection rate, and overdue receivables",
    },
    {
      id: "k-2",
      label: isAr ? "الحافلات والصيانة" : "Bus & Maintenance",
      prompt: isAr ? "ما حالة الحافلات والإعارات المتأخرة وبلاغات الصيانة؟" : "Check active bus routes, overdue library loans, and open maintenance tickets",
    },
    {
      id: "k-3",
      label: isAr ? "تذكير رسوم" : "Fee Reminder",
      prompt: isAr ? "أرسل تذكير رسوم للطلاب المتأخرين" : "Send a fee reminder to overdue students",
    },
  ];
}

function formatProviderBadge(provider: string | undefined, routingPolicy: string, liveGemini: boolean, isAr: boolean): string {
  const p = (provider || "").toUpperCase();
  if (p === "GEMINI") return isAr ? "Gemini السحابي" : "Gemini Cloud";
  if (p === "OLLAMA") return isAr ? "Ollama المحلي" : "Local Ollama";
  if (p === "MAKER_CHECKER_GATE") return isAr ? "بوابة الاعتماد" : "Approval Gate";
  if (p === "RBAC_FIREWALL") return isAr ? "حماية الصلاحيات" : "RBAC Firewall";
  if (routingPolicy === "EDGE_OLLAMA_ONLY" || routingPolicy === "SELF_HOSTED_OLLAMA") {
    return isAr ? "Ollama محلي" : "Local Ollama";
  }
  if (liveGemini) return isAr ? "Gemini السحابي" : "Gemini Cloud";
  return isAr ? "هجين" : "Hybrid";
}

// Minimal 46-byte silent WAV data URI used to prime/unlock HTMLAudioElement inside user gestures
const SILENT_WAV_DATA_URI =
  "data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA";

function resolvePlaybackDialect(text: string, selected: NextAiTtsDialect): NextAiTtsDialect {
  if (/[\u0600-\u06FF]/.test(text)) {
    return selected === "ar-SA" ? "ar-SA" : "ar-YE";
  }
  if (/[A-Za-z]/.test(text)) {
    return "en-US";
  }
  return selected;
}

function renderToneClasses(tone?: string): string {
  if (tone === "danger") return "border-rose-200 bg-rose-50 text-rose-900 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200";
  if (tone === "warn") return "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/40 dark:text-amber-200";
  if (tone === "ok") return "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200";
  return "border-indigo-200 bg-indigo-50/70 text-indigo-950 dark:border-indigo-500/30 dark:bg-indigo-950/35 dark:text-indigo-100";
}

export function NextAICopilotDrawer({
  isOpen,
  onClose,
  activeModule,
  mode = "staff",
  surface = "admin",
  institutionType,
  userRoleHint,
  onNavigateModule,
  routingPolicy: initialPolicy,
  hubTitleEn,
  hubTitleAr,
}: NextAICopilotDrawerProps) {
  const { locale, isAr, dir } = useLocale();
  const [routingPolicy, setRoutingPolicy] = useState<string>(initialPolicy || "HYBRID_FALLBACK");
  const [liveGemini, setLiveGemini] = useState<boolean>(true);
  const [roleScope, setRoleScope] = useState<string>(userRoleHint || (surface === "super_admin" ? "PLATFORM_SUPER_ADMIN" : ""));
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [starters, setStarters] = useState<NextCopilotStarterPrompt[]>(() =>
    buildFallbackStarters(surface, institutionType, isAr),
  );
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [thinkingIdx, setThinkingIdx] = useState(0);
  const [expandedReasoning, setExpandedReasoning] = useState<Record<string, boolean>>({});
  const [toast, setToast] = useState<string | null>(null);
  const [proposalStates, setProposalStates] = useState<Record<string, ProposalUiState>>({});

  // Voice & Server-Side Neural TTS State
  const [voiceLocale, setVoiceLocale] = useState<NextAiTtsDialect>(isAr ? "ar-YE" : "en-US");
  const [recording, setRecording] = useState(false);
  const [interimText, setInterimText] = useState("");
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [ttsLoadingMsgId, setTtsLoadingMsgId] = useState<string | null>(null);
  const [ttsPlayingMsgId, setTtsPlayingMsgId] = useState<string | null>(null);
  const ttsEnabledRef = useRef(false);
  const voiceLocaleRef = useRef<NextAiTtsDialect>(isAr ? "ar-YE" : "en-US");
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUnlockedRef = useRef(false);
  const ttsUrlCacheRef = useRef<Map<string, string>>(new Map());
  const ttsAbortRef = useRef<AbortController | null>(null);
  const ttsPlaySeqRef = useRef(0);
  const activeTtsMsgIdRef = useRef<string | null>(null);
  const loadingTtsMsgIdRef = useRef<string | null>(null);
  const recognitionRef = useRef<SpeechRecognitionInstanceLike | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const makeWelcome = useCallback((): ChatMessage => {
    if (surface === "super_admin") {
      return {
        id: "welcome-sa",
        role: "assistant",
        text: isAr
          ? "مرحباً بك في مساعد لوحة التحكم المركزية (Super-Admin Copilot). يعمل على مستوى Control Plane فقط دون عبور قواعد بيانات المنشآت."
          : "Welcome to the Platform Super-Admin Copilot. Scoped strictly to the Control Plane with zero cross-tenant DB access.",
      };
    }
    if (mode === "student_tutor") {
      return {
        id: "welcome-tutor",
        role: "assistant",
        text: isAr
          ? "مرحباً بك في المرشد السقراطي الذكي! اسألني عن أي درس وسأرشدك خطوة بخطوة."
          : "Welcome to the Socratic AI Tutor! Ask any lesson question for guided step-by-step hints.",
      };
    }
    if (surface === "portal") {
      return {
        id: "welcome-portal",
        role: "assistant",
        text: isAr
          ? "مرحباً بك في مساعد البوابة الذكي! يمكنك سؤالي عن مقعد اختبارك، حالة إخلاء الطرف، رصيدك الشخصي، أو التحدث بالصوت."
          : "Welcome to your Portal AI Assistant! Ask about your exam seat, clearance holds, personal balance, or use voice commands.",
      };
    }
    return {
      id: "welcome-staff",
      role: "assistant",
      text: isAr
        ? "مرحباً بك في المساعد الذكي للنظام (EDU Copilot). يدعم الأوامر الصوتية، قراءة المرفقات، المؤشرات المباشرة (P1–P16)، وبوابة الاعتماد Maker-Checker."
        : "Welcome to the Educational ERP AI Copilot. Supports bilingual voice commands, document OCR drafts, live P1–P16 KPIs, and Maker-Checker approval gates.",
    };
  }, [isAr, mode, surface]);

  const [messages, setMessages] = useState<ChatMessage[]>(() => [makeWelcome()]);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 4000);
  }, []);

  useEffect(() => {
    setVoiceLocale(isAr ? "ar-YE" : "en-US");
  }, [isAr]);

  useEffect(() => {
    ttsEnabledRef.current = ttsEnabled;
  }, [ttsEnabled]);

  useEffect(() => {
    voiceLocaleRef.current = voiceLocale;
  }, [voiceLocale]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  // Cycle contextual live thinking cues while awaiting agent response
  useEffect(() => {
    if (!loading) {
      setThinkingIdx(0);
      return;
    }
    const phrases = isAr ? THINKING_PHRASES_AR : THINKING_PHRASES_EN;
    const timer = window.setInterval(() => {
      setThinkingIdx((prev) => (prev + 1) % phrases.length);
    }, 1600);
    return () => window.clearInterval(timer);
  }, [loading, isAr]);

  const stopAudioPlayback = useCallback(() => {
    ttsPlaySeqRef.current += 1;
    try {
      ttsAbortRef.current?.abort();
    } catch {
      // ignore
    }
    ttsAbortRef.current = null;
    const el = audioRef.current;
    if (el) {
      el.onended = null;
      el.onerror = null;
      try {
        el.pause();
        el.currentTime = 0;
      } catch {
        // ignore
      }
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // ignore
      }
    }
    activeTtsMsgIdRef.current = null;
    loadingTtsMsgIdRef.current = null;
    setTtsLoadingMsgId(null);
    setTtsPlayingMsgId(null);
  }, []);

  const clearTtsBlobCache = useCallback(() => {
    ttsUrlCacheRef.current.forEach((url) => {
      try {
        URL.revokeObjectURL(url);
      } catch {
        // ignore
      }
    });
    ttsUrlCacheRef.current.clear();
  }, []);

  const ensureAudioElement = useCallback((): HTMLAudioElement | null => {
    if (typeof window === "undefined" || typeof Audio === "undefined") return null;
    if (!audioRef.current) {
      const el = new Audio();
      el.preload = "auto";
      audioRef.current = el;
    }
    return audioRef.current;
  }, []);

  const primeAudioForAutoplay = useCallback(() => {
    if (audioUnlockedRef.current) return;
    const el = ensureAudioElement();
    if (!el) return;
    try {
      el.muted = true;
      el.src = SILENT_WAV_DATA_URI;
      const playPromise = el.play();
      if (playPromise && typeof playPromise.then === "function") {
        playPromise
          .then(() => {
            el.pause();
            el.currentTime = 0;
            el.muted = false;
            audioUnlockedRef.current = true;
          })
          .catch(() => {
            el.muted = false;
          });
      } else {
        el.muted = false;
        audioUnlockedRef.current = true;
      }
    } catch {
      el.muted = false;
    }
  }, [ensureAudioElement]);

  const fallbackLocalSpeech = useCallback(
    (messageId: string, textToSpeak: string, dialect: NextAiTtsDialect, seq: number) => {
      if (typeof window === "undefined" || !("speechSynthesis" in window)) {
        if (ttsPlaySeqRef.current === seq) {
          setTtsLoadingMsgId(null);
          setTtsPlayingMsgId(null);
          loadingTtsMsgIdRef.current = null;
          activeTtsMsgIdRef.current = null;
        }
        return;
      }
      try {
        window.speechSynthesis.cancel();
        const cleaned = textToSpeak.replace(/[*#`_|]/g, " ").replace(/\s+/g, " ").trim().slice(0, 1200);
        const utter = new SpeechSynthesisUtterance(cleaned);
        utter.lang = dialect;
        utter.rate = 1.02;
        utter.onend = () => {
          if (ttsPlaySeqRef.current === seq) {
            activeTtsMsgIdRef.current = null;
            setTtsPlayingMsgId(null);
          }
        };
        utter.onerror = () => {
          if (ttsPlaySeqRef.current === seq) {
            activeTtsMsgIdRef.current = null;
            setTtsPlayingMsgId(null);
          }
        };
        loadingTtsMsgIdRef.current = null;
        setTtsLoadingMsgId(null);
        activeTtsMsgIdRef.current = messageId;
        setTtsPlayingMsgId(messageId);
        window.speechSynthesis.speak(utter);
      } catch {
        if (ttsPlaySeqRef.current === seq) {
          loadingTtsMsgIdRef.current = null;
          activeTtsMsgIdRef.current = null;
          setTtsLoadingMsgId(null);
          setTtsPlayingMsgId(null);
        }
      }
    },
    [],
  );

  const playMessageAudio = useCallback(
    async (messageId: string, textToSpeak: string, opts?: { auto?: boolean }) => {
      const cleaned = (textToSpeak || "").trim();
      if (!cleaned) return;
      if (opts?.auto && !ttsEnabledRef.current) return;

      // Manual click on currently playing or loading bubble toggles STOP
      if (
        !opts?.auto &&
        (activeTtsMsgIdRef.current === messageId || loadingTtsMsgIdRef.current === messageId)
      ) {
        stopAudioPlayback();
        return;
      }

      if (!opts?.auto) {
        primeAudioForAutoplay();
      }

      stopAudioPlayback();
      const seq = ttsPlaySeqRef.current;
      const effectiveDialect = resolvePlaybackDialect(cleaned, voiceLocaleRef.current);
      const cacheKey = `${messageId}::${effectiveDialect}`;

      let objectUrl = ttsUrlCacheRef.current.get(cacheKey);
      if (!objectUrl) {
        const controller = new AbortController();
        ttsAbortRef.current = controller;
        loadingTtsMsgIdRef.current = messageId;
        setTtsLoadingMsgId(messageId);

        try {
          const res = await synthesizeAiCopilotTtsApi({
            text: cleaned,
            dialect: effectiveDialect,
            voice_gender: "FEMALE",
            surface,
            locale,
            signal: controller.signal,
          });
          if (ttsPlaySeqRef.current !== seq) return;
          objectUrl = URL.createObjectURL(res.blob);
          ttsUrlCacheRef.current.set(cacheKey, objectUrl);
        } catch (err: unknown) {
          if (ttsPlaySeqRef.current !== seq) return;
          if (err instanceof DOMException && err.name === "AbortError") return;
          if (err instanceof AiTtsFallbackError) {
            fallbackLocalSpeech(messageId, cleaned, effectiveDialect, seq);
            return;
          }
          loadingTtsMsgIdRef.current = null;
          setTtsLoadingMsgId(null);
          if (!opts?.auto) {
            showToast(
              err instanceof Error
                ? err.message
                : isAr
                  ? "تعذر تشغيل الصوت حالياً."
                  : "Could not synthesize voice audio.",
            );
          }
          return;
        } finally {
          if (ttsAbortRef.current === controller) {
            ttsAbortRef.current = null;
          }
        }
      }

      if (ttsPlaySeqRef.current !== seq) return;
      const el = ensureAudioElement();
      if (!el) {
        fallbackLocalSpeech(messageId, cleaned, effectiveDialect, seq);
        return;
      }

      el.muted = false;
      el.src = objectUrl;
      el.currentTime = 0;
      el.onended = () => {
        if (ttsPlaySeqRef.current === seq) {
          activeTtsMsgIdRef.current = null;
          setTtsPlayingMsgId(null);
        }
      };
      el.onerror = () => {
        if (ttsPlaySeqRef.current === seq) {
          activeTtsMsgIdRef.current = null;
          setTtsPlayingMsgId(null);
          if (!opts?.auto) {
            showToast(isAr ? "تعذر تشغيل ملف الصوت." : "Audio playback failed.");
          }
        }
      };

      loadingTtsMsgIdRef.current = null;
      setTtsLoadingMsgId(null);
      activeTtsMsgIdRef.current = messageId;
      setTtsPlayingMsgId(messageId);

      try {
        await el.play();
        audioUnlockedRef.current = true;
      } catch {
        if (ttsPlaySeqRef.current === seq) {
          activeTtsMsgIdRef.current = null;
          setTtsPlayingMsgId(null);
          if (!opts?.auto) {
            showToast(isAr ? "المتصفح منع التشغيل التلقائي — اضغط استماع." : "Browser blocked autoplay — tap Listen.");
          }
        }
      }
    },
    [ensureAudioElement, fallbackLocalSpeech, isAr, locale, primeAudioForAutoplay, showToast, stopAudioPlayback, surface],
  );

  // Stop playback when drawer closes
  useEffect(() => {
    if (!isOpen) {
      stopAudioPlayback();
    }
  }, [isOpen, stopAudioPlayback]);

  // Revoke object URLs & clean up audio on unmount
  useEffect(() => {
    return () => {
      stopAudioPlayback();
      clearTtsBlobCache();
    };
  }, [stopAudioPlayback, clearTtsBlobCache]);

  const handleDrawerClose = useCallback(() => {
    stopAudioPlayback();
    onClose();
  }, [onClose, stopAudioPlayback]);

  useEffect(() => {
    if (!isOpen) return;
    if (surface === "super_admin") {
      setStarters(buildFallbackStarters("super_admin", institutionType, isAr));
      return;
    }
    let active = true;
    getAiPolicyApi(locale)
      .then((res) => {
        if (!active) return;
        if (res?.effective_routing_policy) setRoutingPolicy(String(res.effective_routing_policy));
        if (typeof res?.live_gemini_configured === "boolean") setLiveGemini(res.live_gemini_configured);
        if (res?.role_scope) setRoleScope(res.role_scope);
        if (res?.starter_prompts && res.starter_prompts.length > 0) {
          setStarters(res.starter_prompts);
        } else {
          setStarters(buildFallbackStarters(surface, res?.institution_type || institutionType, isAr));
        }
      })
      .catch(() => {
        if (active) setStarters(buildFallbackStarters(surface, institutionType, isAr));
      });
    return () => {
      active = false;
    };
  }, [isOpen, locale, surface, institutionType, isAr]);

  const stopRecording = useCallback(() => {
    try {
      recognitionRef.current?.stop();
    } catch {
      // ignore
    }
    recognitionRef.current = null;
    try {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
        mediaRecorderRef.current.stop();
      }
    } catch {
      // ignore
    }
    setRecording(false);
    setInterimText("");
  }, []);

  if (!isOpen) return null;

  async function submitPrompt(rawText: string, inputMode: "text" | "voice" = "text") {
    const cleaned = rawText.trim();
    if (!cleaned || loading) return;

    primeAudioForAutoplay();
    stopAudioPlayback();

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      text: cleaned,
      inputMode,
    };
    setMessages((prev) => [...prev, userMsg]);
    setPrompt("");
    setInterimText("");
    setLoading(true);

    try {
      if (surface === "super_admin") {
        const hist = messages.slice(-6).map((m) => ({ role: m.role, text: m.text }));
        const res = await querySuperAdminAiCopilotApi({
          prompt: cleaned,
          locale,
          conversation_history: hist,
        });
        if (res.starter_prompts?.length) setStarters(res.starter_prompts);
        const replyId = `a-${Date.now()}`;
        setMessages((prev) => [
          ...prev,
          {
            id: replyId,
            role: "assistant",
            text: res.answer,
            kpiCards: res.kpi_cards || res.kpis,
            tables: res.structured_tables,
            suggestedActions: res.suggested_actions,
            reasoningSteps: res.reasoning_steps,
            followUpSuggestions: res.follow_up_suggestions,
            meta: `${formatProviderBadge(res.provider, routingPolicy, liveGemini, isAr)} · ${res.model || "control-plane"} · Control Plane`,
          },
        ]);
        if (ttsEnabledRef.current) {
          void playMessageAudio(replyId, res.answer, { auto: true });
        }
      } else if (mode === "student_tutor") {
        const res = await askSocraticTutorApi({
          course_code: activeModule || "MATH",
          question: cleaned,
          locale,
        });
        const reply = String(res.reply || res.socratic_hint || res.hint || "");
        const replyId = `a-${Date.now()}`;
        setMessages((prev) => [
          ...prev,
          {
            id: replyId,
            role: "assistant",
            text: reply,
            meta: isAr ? "المرشد السقراطي" : "Socratic Tutor",
          },
        ]);
        if (ttsEnabledRef.current) {
          void playMessageAudio(replyId, reply, { auto: true });
        }
      } else {
        const res =
          inputMode === "voice"
            ? await sendAiVoiceIntentApi({
                transcript: cleaned,
                locale,
                module_scope: activeModule,
                active_module: activeModule,
                session_id: sessionId,
              })
            : await queryAiCopilotApi({
                prompt: cleaned,
                module_scope: activeModule,
                active_module: activeModule,
                locale,
                session_id: sessionId,
                input_mode: "text",
              });

        if (res.session_id) setSessionId(res.session_id);
        if (res.role_scope) setRoleScope(res.role_scope);
        if (res.starter_prompts?.length) setStarters(res.starter_prompts);
        if (res.pending_action?.proposal_id) {
          setProposalStates((prev) => ({
            ...prev,
            [res.pending_action!.proposal_id]: { status: "PENDING_CONFIRMATION" },
          }));
        }

        const replyId = `a-${Date.now()}`;
        setMessages((prev) => [
          ...prev,
          {
            id: replyId,
            role: res.configuration_required ? "system" : "assistant",
            text: res.answer,
            citations: res.citations,
            makerChecker: res.maker_checker_required,
            rbacBlocked: Boolean(res.rbac_blocked),
            configRequired: Boolean(res.configuration_required),
            kpiCards: res.kpi_cards || res.kpis,
            tables: res.structured_tables,
            suggestedActions: res.suggested_actions,
            pendingAction: res.pending_action || null,
            reasoningSteps: res.reasoning_steps,
            followUpSuggestions: res.follow_up_suggestions,
            meta: `${formatProviderBadge(res.provider, res.routing_policy || routingPolicy, liveGemini, isAr)} · ${res.model || ""} · PII: ${res.pii_redacted_count ?? 0}`,
          },
        ]);
        if (!res.configuration_required && ttsEnabledRef.current) {
          void playMessageAudio(replyId, res.answer, { auto: true });
        }
      }
    } catch (err: unknown) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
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

  async function handleFormSubmit(e: React.FormEvent) {
    e.preventDefault();
    await submitPrompt(prompt, "text");
  }

  function handleStartVoice() {
    // Prevent mic from recording AI audio output
    stopAudioPlayback();
    primeAudioForAutoplay();
    if (recording) {
      stopRecording();
      return;
    }
    if (typeof window === "undefined") return;

    const w = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionInstanceLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionInstanceLike;
    };
    const SpeechCtor = w.SpeechRecognition || w.webkitSpeechRecognition;

    if (SpeechCtor) {
      try {
        const rec = new SpeechCtor();
        rec.lang = voiceLocale;
        rec.continuous = false;
        rec.interimResults = true;
        rec.onresult = (ev) => {
          let combined = "";
          for (let i = 0; i < ev.results.length; i += 1) {
            combined += ev.results[i][0]?.transcript || "";
          }
          setInterimText(combined.trim());
          setPrompt(combined.trim());
        };
        rec.onerror = () => {
          setRecording(false);
          showToast(isAr ? "تعذر التقاط الصوت عبر المتصفح — يمكنك الكتابة أو المحاولة مجدداً." : "Browser speech capture unavailable — try again or type.");
        };
        rec.onend = () => {
          setRecording(false);
          setInterimText("");
        };
        recognitionRef.current = rec;
        setRecording(true);
        rec.start();
        return;
      } catch {
        // Fall through to MediaRecorder backend audio STT
      }
    }

    if (surface !== "super_admin" && navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined") {
      navigator.mediaDevices
        .getUserMedia({ audio: true })
        .then((stream) => {
          audioChunksRef.current = [];
          const mr = new MediaRecorder(stream);
          mediaRecorderRef.current = mr;
          mr.ondataavailable = (ev) => {
            if (ev.data.size > 0) audioChunksRef.current.push(ev.data);
          };
          mr.onstop = async () => {
            stream.getTracks().forEach((t) => t.stop());
            const blob = new Blob(audioChunksRef.current, { type: mr.mimeType || "audio/webm" });
            if (blob.size < 256) return;
            const fd = new FormData();
            fd.append("audio", blob, "voice-command.webm");
            fd.append("locale", locale);
            fd.append("module_scope", activeModule);
            fd.append("active_module", activeModule);
            if (sessionId) fd.append("session_id", sessionId);
            setLoading(true);
            try {
              const res = await sendAiVoiceIntentApi(fd);
              if (res.session_id) setSessionId(res.session_id);
              const replyId = `av-${Date.now()}`;
              setMessages((prev) => [
                ...prev,
                { id: `uv-${Date.now()}`, role: "user", text: res.transcript || (isAr ? "أمر صوتي" : "Voice command"), inputMode: "voice" },
                {
                  id: replyId,
                  role: "assistant",
                  text: res.answer,
                  kpiCards: res.kpi_cards || res.kpis,
                  tables: res.structured_tables,
                  suggestedActions: res.suggested_actions,
                  pendingAction: res.pending_action || null,
                  reasoningSteps: res.reasoning_steps,
                  followUpSuggestions: res.follow_up_suggestions,
                  meta: `${formatProviderBadge(res.provider, routingPolicy, liveGemini, isAr)} · STT`,
                },
              ]);
              if (res.pending_action?.proposal_id) {
                setProposalStates((p) => ({ ...p, [res.pending_action!.proposal_id]: { status: "PENDING_CONFIRMATION" } }));
              }
              if (ttsEnabledRef.current) {
                void playMessageAudio(replyId, res.answer, { auto: true });
              }
            } catch (err: unknown) {
              showToast(err instanceof Error ? err.message : isAr ? "فشل تحليل الصوت" : "Voice transcription failed");
            } finally {
              setLoading(false);
            }
          };
          setRecording(true);
          mr.start();
        })
        .catch(() => {
          showToast(isAr ? "يرجى السماح بالوصول إلى الميكروفون." : "Please allow microphone access.");
        });
    } else {
      showToast(isAr ? "التعرف الصوتي غير مدعوم في هذا المتصفح." : "Voice recognition is not supported in this browser.");
    }
  }

  async function handleAttachmentUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || surface === "super_admin") return;

    const fd = new FormData();
    fd.append("file", file);
    fd.append("locale", locale);
    fd.append("document_hint", "auto");
    if (prompt.trim()) fd.append("prompt", prompt.trim());
    if (sessionId) fd.append("session_id", sessionId);

    setMessages((prev) => [
      ...prev,
      { id: `ua-${Date.now()}`, role: "user", text: `📎 ${file.name}`, inputMode: "attachment" },
    ]);
    setPrompt("");
    setLoading(true);
    try {
      const res = await sendAiMultimodalAssistApi(fd);
      if (res.session_id) setSessionId(res.session_id);
      if (res.pending_action?.proposal_id) {
        setProposalStates((prev) => ({
          ...prev,
          [res.pending_action!.proposal_id]: { status: "PENDING_CONFIRMATION" },
        }));
      }
      const replyId = `aa-${Date.now()}`;
      setMessages((prev) => [
        ...prev,
        {
          id: replyId,
          role: "assistant",
          text: res.answer,
          multimodal: res.multimodal_extraction || null,
          pendingAction: res.pending_action || null,
          makerChecker: true,
          meta: `${formatProviderBadge(res.provider, res.routing_policy || routingPolicy, liveGemini, isAr)} · OCR Draft`,
        },
      ]);
      if (ttsEnabledRef.current) {
        void playMessageAudio(replyId, res.answer, { auto: true });
      }
      showToast(isAr ? "تم تجهيز مسودة المرفق للمراجعة (لم تُرحّل محاسبياً)." : "Attachment draft ready for review (not posted to GL).");
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : isAr ? "تعذر قراءة المرفق" : "Could not analyze attachment");
    } finally {
      setLoading(false);
    }
  }

  async function handleProposalDecision(proposalId: string, decision: "CONFIRM" | "REJECT") {
    setProposalStates((prev) => ({
      ...prev,
      [proposalId]: { ...(prev[proposalId] || { status: "PENDING_CONFIRMATION" }), busy: true, error: null },
    }));
    try {
      const res = await confirmAiProposalApi({ proposal_id: proposalId, decision });
      setProposalStates((prev) => ({
        ...prev,
        [proposalId]: {
          status: decision === "CONFIRM" ? "SUBMITTED_TO_MAKER_CHECKER" : "REJECTED",
          approvalRequestId: res.approval_request_id,
          busy: false,
        },
      }));
      showToast(
        decision === "CONFIRM"
          ? isAr
            ? "تم إرسال الاقتراح إلى بوابة الاعتماد (Maker-Checker) وتوثيقه في سجل التدقيق."
            : "Submitted to Maker-Checker approval queue & logged in audit trail."
          : isAr
            ? "تم رفض الاقتراح وإلغاؤه بدون أي تعديل."
            : "Proposal rejected & cancelled with zero DB changes.",
      );
    } catch (err: unknown) {
      setProposalStates((prev) => ({
        ...prev,
        [proposalId]: {
          status: "PENDING_CONFIRMATION",
          busy: false,
          error: err instanceof Error ? err.message : "Action failed",
        },
      }));
    }
  }

  async function handleNewChat() {
    stopAudioPlayback();
    clearTtsBlobCache();
    if (sessionId && surface !== "super_admin") {
      deleteAiCopilotSessionApi(sessionId).catch(() => {});
    }
    setSessionId(null);
    setProposalStates({});
    setExpandedReasoning({});
    setMessages([makeWelcome()]);
    showToast(isAr ? "تم بدء محادثة جديدة." : "Started a fresh conversation.");
  }

  function handleActionClick(action: NextCopilotSuggestedAction) {
    if (action.kind === "pdf") {
      const safeTarget = sanitizeSafeRedirectUrl(action.target, { allowSameDomainHttps: true });
      if (!safeTarget) {
        showToast(isAr ? "تم حظر رابط غير آمن." : "Blocked unsafe target URL.");
        return;
      }
      window.open(safeTarget, "_blank", "noopener,noreferrer");
      showToast(isAr ? "جاري فتح الوثيقة الرسمية (PDF)..." : "Opening official PDF...");
      return;
    }
    if (onNavigateModule) {
      onNavigateModule(action.target);
      showToast(isAr ? `الانتقال إلى: ${action.label}` : `Navigated to: ${action.label}`);
      handleDrawerClose();
    }
  }

  const providerLabel = formatProviderBadge(undefined, routingPolicy, liveGemini, isAr);

  return (
    <div
      dir={dir}
      role="dialog"
      aria-modal="true"
      aria-label={isAr ? "المساعد الذكي" : "AI Copilot"}
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === "Escape") handleDrawerClose();
      }}
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/45 backdrop-blur-[1px]"
      onClick={handleDrawerClose}
    >
      <aside
        className="flex h-full w-full max-w-lg flex-col border-s border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-2 border-b border-slate-200 px-4 py-3.5 dark:border-slate-800">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-block h-2.5 w-2.5 rounded-full bg-emerald-500" />
              <h2 className="truncate text-sm font-bold text-slate-900 dark:text-slate-100">
                {surface === "super_admin"
                  ? isAr
                    ? "مساعد منصة الإدارة (Super-Admin AI)"
                    : "Platform Super-Admin AI"
                  : mode === "student_tutor"
                    ? isAr
                      ? "المرشد السقراطي الذكي"
                      : "Socratic AI Tutor"
                    : isAr
                      ? hubTitleAr || "المساعد الذكي للنظام (EDU Copilot)"
                      : hubTitleEn || "Educational ERP AI Copilot"}
              </h2>
              <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-bold text-indigo-700 dark:border-indigo-500/40 dark:bg-indigo-500/20 dark:text-indigo-200">
                {providerLabel}
              </span>
            </div>
            <p className="mt-0.5 text-[10px] text-slate-500">
              {routingPolicy} · {isAr ? "تنقيح PII مفعّل" : "PII Gate ON"}
              {roleScope ? ` · ${roleScope}` : ""} · {getModuleDisplayLabel(activeModule, isAr)}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              onClick={() => {
                setTtsEnabled((v) => {
                  const next = !v;
                  ttsEnabledRef.current = next;
                  if (next) {
                    primeAudioForAutoplay();
                  } else {
                    stopAudioPlayback();
                  }
                  return next;
                });
              }}
              title={isAr ? "تفعيل/إيقاف قراءة الرد صوتياً" : "Toggle voice readback (TTS)"}
              className={`rounded-md border px-2 py-1 text-[11px] font-bold ${
                ttsEnabled
                  ? "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-500/20 dark:text-emerald-200"
                  : "border-slate-200 text-slate-500 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
              }`}
            >
              {ttsEnabled ? "🔊" : "🔇"}
            </button>
            <button
              type="button"
              onClick={handleNewChat}
              title={isAr ? "محادثة جديدة / مسح السياق" : "New chat / Clear context"}
              className="rounded-md border border-slate-200 px-2 py-1 text-[11px] font-bold text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              {isAr ? "جديد" : "New"}
            </button>
            <button
              type="button"
              onClick={handleDrawerClose}
              className="rounded-md px-2 py-1 text-xs font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              ✕
            </button>
          </div>
        </div>

        {/* Inline Toast */}
        {toast && (
          <div className="border-b border-indigo-200 bg-indigo-50 px-4 py-1.5 text-[11px] font-semibold text-indigo-800 dark:border-indigo-500/30 dark:bg-indigo-950/60 dark:text-indigo-200">
            {toast}
          </div>
        )}

        {/* Role & Sector Smart Starter Chips */}
        {starters.length > 0 && messages.length <= 2 && (
          <div className="border-b border-slate-100 bg-slate-50/70 px-4 py-2.5 dark:border-slate-800 dark:bg-slate-900/60">
            <div className="mb-1.5 text-[10px] font-bold text-slate-500">
              {isAr ? "اقتراحات ذكية حسب دورك ونوع المؤسسة:" : "Smart starters for your role & sector:"}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {starters.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  disabled={loading}
                  onClick={() => submitPrompt(s.prompt, "text")}
                  className="rounded-full border border-indigo-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-indigo-700 transition hover:bg-indigo-50 disabled:opacity-50 dark:border-indigo-500/40 dark:bg-slate-800 dark:text-indigo-200 dark:hover:bg-indigo-950"
                >
                  {s.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Messages */}
        <div className="flex-1 space-y-3 overflow-y-auto p-4 text-xs">
          {messages.map((m, msgIdx) => {
            const propState = m.pendingAction ? proposalStates[m.pendingAction.proposal_id] : undefined;
            const isLatestAssistant = m.role === "assistant" && msgIdx === messages.length - 1;
            const showReasoningOpen = Boolean(expandedReasoning[m.id]);
            return (
              <div
                key={m.id}
                className={`rounded-xl p-3 text-[12.5px] leading-relaxed ${
                  m.role === "user"
                    ? "ms-10 whitespace-pre-line bg-indigo-600 text-white"
                    : m.rbacBlocked
                      ? "me-3 border border-rose-300 bg-rose-50 text-rose-950 dark:border-rose-500/40 dark:bg-rose-950/40 dark:text-rose-100"
                      : m.configRequired
                        ? "me-3 border border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200"
                        : "me-3 border border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                }`}
              >
                {/* Collapsible Reasoning Steps Chip */}
                {m.role === "assistant" && m.reasoningSteps && m.reasoningSteps.length > 0 && (
                  <div className="mb-2">
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedReasoning((prev) => ({
                          ...prev,
                          [m.id]: !prev[m.id],
                        }))
                      }
                      className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-white px-2.5 py-0.5 text-[10px] font-bold text-indigo-700 transition hover:bg-indigo-50 dark:border-indigo-500/40 dark:bg-slate-900 dark:text-indigo-200 dark:hover:bg-indigo-950/50"
                    >
                      <span>🧠</span>
                      <span>
                        {isAr
                          ? `خطوات التحليل والاستنتاج (${m.reasoningSteps.length})`
                          : `Reasoning Steps (${m.reasoningSteps.length})`}
                      </span>
                      <span className="opacity-70">{showReasoningOpen ? "▲" : "▼"}</span>
                    </button>
                    {showReasoningOpen && (
                      <ol className="mt-1.5 list-decimal space-y-1 rounded-lg border border-indigo-100 bg-white/90 py-2 pe-3 ps-7 text-[11px] text-slate-700 dark:border-indigo-500/30 dark:bg-slate-900/70 dark:text-slate-200">
                        {m.reasoningSteps.map((stepText, si) => (
                          <li key={si} className="leading-snug">
                            {stepText}
                          </li>
                        ))}
                      </ol>
                    )}
                  </div>
                )}

                <div className="flex items-start gap-1.5">
                  {m.inputMode === "voice" && <span className="shrink-0">🎤</span>}
                  <div className="min-w-0 flex-1">
                    {m.role === "assistant" ? renderCopilotMarkdown(m.text) : m.text}
                  </div>
                </div>

                {/* KPI Mini-Cards */}
                {m.kpiCards && m.kpiCards.length > 0 && (
                  <div className="mt-2.5 grid grid-cols-2 gap-1.5">
                    {m.kpiCards.map((c, idx) => (
                      <div key={idx} className={`rounded-lg border px-2.5 py-2 ${renderToneClasses(c.tone)}`}>
                        <div className="text-[10px] opacity-80">{c.label}</div>
                        <div className="mt-0.5 text-xs font-extrabold">{c.value}</div>
                      </div>
                    ))}
                  </div>
                )}

                {/* Compact Structured Tables */}
                {m.tables && m.tables.length > 0 && (
                  <div className="mt-2.5 space-y-2">
                    {m.tables.map((tb, tIdx) => (
                      <div key={tIdx} className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
                        <div className="border-b border-slate-100 px-2.5 py-1.5 text-[10px] font-bold text-slate-600 dark:border-slate-800 dark:text-slate-300">
                          {tb.title}
                        </div>
                        <table className="w-full text-[10px]">
                          <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/70 dark:text-slate-400">
                            <tr>
                              {tb.columns.map((col, ci) => (
                                <th key={ci} className="px-2 py-1 text-start font-bold">
                                  {col}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {tb.rows.map((row, ri) => (
                              <tr key={ri} className="border-t border-slate-100 dark:border-slate-800">
                                {row.map((cell, ci) => (
                                  <td key={ci} className="px-2 py-1">
                                    {cell}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ))}
                  </div>
                )}

                {/* Multimodal Extraction Summary */}
                {m.multimodal && (
                  <div className="mt-2.5 rounded-lg border border-sky-200 bg-sky-50/80 p-2.5 text-[11px] text-sky-950 dark:border-sky-500/40 dark:bg-sky-950/40 dark:text-sky-100">
                    <div className="flex flex-wrap items-center justify-between gap-1 font-bold">
                      <span>📄 {m.multimodal.document_type}</span>
                      <span className="font-mono text-[10px]">{Math.round(m.multimodal.confidence_pct)}%</span>
                    </div>
                    <div className="mt-1 text-[10px] font-semibold text-amber-800 dark:text-amber-200">
                      {isAr ? "مسودة للمراجعة البشرية — لم يتم الترحيل تلقائياً إلى الأستاذ العام" : "Review Draft Only — NOT auto-posted to GL"}
                    </div>
                  </div>
                )}

                {/* Interactive Mutation Proposal Confirmation Card */}
                {m.pendingAction && (
                  <div className="mt-2.5 rounded-xl border-2 border-amber-300 bg-amber-50/90 p-3 text-amber-950 dark:border-amber-500/50 dark:bg-amber-950/40 dark:text-amber-100">
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="text-[11px] font-extrabold">{m.pendingAction.title}</span>
                      <span className="rounded bg-amber-200 px-1.5 py-0.5 font-mono text-[9px] font-bold text-amber-950 dark:bg-amber-500/30 dark:text-amber-100">
                        {m.pendingAction.risk_level} · {m.pendingAction.target_module}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] opacity-90">{m.pendingAction.summary}</p>
                    <div className="mt-2 space-y-0.5 rounded-lg bg-white/80 p-2 font-mono text-[10px] text-slate-800 dark:bg-slate-900/70 dark:text-slate-200">
                      {Object.entries(m.pendingAction.preview_payload || {}).map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2">
                          <span className="opacity-70">{k}:</span>
                          <span className="truncate font-bold">{typeof v === "object" ? JSON.stringify(v) : String(v)}</span>
                        </div>
                      ))}
                    </div>
                    {propState?.status === "SUBMITTED_TO_MAKER_CHECKER" ? (
                      <div className="mt-2.5 rounded-lg bg-emerald-100 px-2.5 py-1.5 text-[11px] font-bold text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-200">
                        ✅{" "}
                        {isAr
                          ? `تم الإرسال لبوابة الاعتماد (ID: ${String(propState.approvalRequestId || "").slice(0, 8)})`
                          : `Submitted to Maker-Checker (ID: ${String(propState.approvalRequestId || "").slice(0, 8)})`}
                      </div>
                    ) : propState?.status === "REJECTED" ? (
                      <div className="mt-2.5 rounded-lg bg-slate-200 px-2.5 py-1.5 text-[11px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        ✕ {isAr ? "تم الرفض والإلغاء بدون تعديل." : "Rejected & cancelled with zero changes."}
                      </div>
                    ) : (
                      <div className="mt-2.5 flex flex-wrap gap-2">
                        <button
                          type="button"
                          disabled={propState?.busy}
                          onClick={() => handleProposalDecision(m.pendingAction!.proposal_id, "CONFIRM")}
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                        >
                          {propState?.busy
                            ? "..."
                            : isAr
                              ? "✓ تأكيد وإرسال للاعتماد"
                              : "✓ Confirm & Submit"}
                        </button>
                        <button
                          type="button"
                          disabled={propState?.busy}
                          onClick={() => handleProposalDecision(m.pendingAction!.proposal_id, "REJECT")}
                          className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-[11px] font-bold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-500/40 dark:bg-slate-900 dark:text-rose-200"
                        >
                          {isAr ? "رفض" : "Reject"}
                        </button>
                      </div>
                    )}
                    {propState?.error && <div className="mt-1.5 text-[10px] font-bold text-rose-700">{propState.error}</div>}
                  </div>
                )}

                {/* Deep-Link Navigation & Official PDF Chips */}
                {m.suggestedActions && m.suggestedActions.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {m.suggestedActions.map((act) => (
                      <button
                        key={act.id}
                        type="button"
                        onClick={() => handleActionClick(act)}
                        className={`rounded-lg border px-2.5 py-1 text-[10px] font-bold transition ${
                          act.kind === "pdf"
                            ? "border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-emerald-950/40 dark:text-emerald-200"
                            : "border-indigo-200 bg-white text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/40 dark:bg-slate-900 dark:text-indigo-200"
                        }`}
                      >
                        {act.kind === "pdf" ? "📄 " : "↗ "}
                        {act.label}
                      </button>
                    ))}
                  </div>
                )}

                {/* Citations */}
                {m.citations && m.citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {m.citations.map((c) => (
                      <span
                        key={c.source_id}
                        className="rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] text-indigo-700 dark:border-indigo-500/30 dark:bg-indigo-950/50 dark:text-indigo-200"
                      >
                        [{c.source_id}] {isAr ? c.title_ar : c.title_en}
                      </span>
                    ))}
                  </div>
                )}

                {m.role === "assistant" && (
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-1.5 dark:border-slate-700/70">
                    <button
                      type="button"
                      onClick={() => void playMessageAudio(m.id, m.text)}
                      aria-label={
                        ttsPlayingMsgId === m.id
                          ? isAr
                            ? "إيقاف الصوت"
                            : "Stop"
                          : isAr
                            ? "استماع"
                            : "Listen"
                      }
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[10px] font-bold transition ${
                        ttsPlayingMsgId === m.id
                          ? "animate-pulse border-rose-300 bg-rose-50 text-rose-700 hover:bg-rose-100 dark:border-rose-500/40 dark:bg-rose-950/50 dark:text-rose-200"
                          : ttsLoadingMsgId === m.id
                            ? "border-indigo-300 bg-indigo-50 text-indigo-700 dark:border-indigo-500/40 dark:bg-indigo-950/50 dark:text-indigo-200"
                            : "border-emerald-200 bg-white text-emerald-700 hover:bg-emerald-50 dark:border-emerald-500/40 dark:bg-slate-900 dark:text-emerald-200 dark:hover:bg-emerald-950/40"
                      }`}
                    >
                      {ttsLoadingMsgId === m.id ? (
                        <>
                          <span className="inline-block h-2.5 w-2.5 animate-spin rounded-full border-2 border-indigo-500 border-t-transparent" />
                          <span>{isAr ? "جاري التحضير..." : "Loading audio..."}</span>
                        </>
                      ) : ttsPlayingMsgId === m.id ? (
                        <>
                          <span>⏹</span>
                          <span>{isAr ? "إيقاف الصوت" : "Stop"}</span>
                        </>
                      ) : (
                        <>
                          <span>🔊</span>
                          <span>{isAr ? "استماع" : "Listen"}</span>
                        </>
                      )}
                    </button>
                    {m.meta && <span className="font-mono text-[10px] opacity-65">{m.meta}</span>}
                  </div>
                )}

                {m.role !== "assistant" && m.meta && <div className="mt-1.5 font-mono text-[10px] opacity-65">{m.meta}</div>}

                {/* Interactive Conversational Follow-Up Reply Pills */}
                {isLatestAssistant && !loading && m.followUpSuggestions && m.followUpSuggestions.length > 0 && (
                  <div className="mt-2.5 border-t border-slate-200/60 pt-2 dark:border-slate-700/60">
                    <div className="mb-1 text-[10px] font-bold text-slate-500 dark:text-slate-400">
                      {isAr ? "متابعة الحوار:" : "Continue conversation:"}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {m.followUpSuggestions.map((sugg, sIdx) => (
                        <button
                          key={sIdx}
                          type="button"
                          onClick={() => void submitPrompt(sugg, "text")}
                          className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50/80 px-2.5 py-1 text-[11px] font-semibold text-violet-800 transition hover:bg-violet-100 dark:border-violet-500/40 dark:bg-violet-950/40 dark:text-violet-200 dark:hover:bg-violet-900/50"
                        >
                          <span className="text-[10px]">💬</span>
                          <span>{sugg}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
          {loading && (
            <div className="me-8 flex items-center gap-2.5 rounded-xl border border-indigo-200/80 bg-indigo-50/70 px-3.5 py-2.5 text-xs font-semibold text-indigo-800 dark:border-indigo-500/30 dark:bg-indigo-950/40 dark:text-indigo-200">
              <span className="flex items-center gap-1">
                <span className="inline-block h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-500 [animation-delay:0ms]" />
                <span className="inline-block h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-500 [animation-delay:150ms]" />
                <span className="inline-block h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-500 [animation-delay:300ms]" />
              </span>
              <span>{(isAr ? THINKING_PHRASES_AR : THINKING_PHRASES_EN)[thinkingIdx]}</span>
            </div>
          )}
          <div ref={chatEndRef} />
        </div>

        {/* Voice + Attachment + Input Composer */}
        <form onSubmit={handleFormSubmit} className="space-y-2 border-t border-slate-200 p-3 dark:border-slate-800">
          {recording && (
            <div className="flex items-center justify-between rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] font-semibold text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/40 dark:text-rose-200">
              <span className="flex items-center gap-2">
                <span className="inline-block h-2 w-2 animate-ping rounded-full bg-rose-600" />
                {interimText || (isAr ? "جاري الاستماع..." : "Listening...")}
              </span>
              <button type="button" onClick={stopRecording} className="font-bold underline">
                {isAr ? "إيقاف" : "Stop"}
              </button>
            </div>
          )}
          <div className="flex items-center gap-1.5">
            {surface !== "super_admin" && (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*,application/pdf"
                  className="hidden"
                  onChange={handleAttachmentUpload}
                />
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => fileInputRef.current?.click()}
                  title={isAr ? "إرفاق إيصال / هوية / منهج للتحليل كمسودة" : "Attach receipt, ID, or syllabus for draft OCR"}
                  className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-bold text-slate-600 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                >
                  📎
                </button>
              </>
            )}
            <select
              aria-label={isAr ? "لغة الصوت" : "Voice locale"}
              value={voiceLocale}
              onChange={(e) => setVoiceLocale(e.target.value as NextAiTtsDialect)}
              className="rounded-lg border border-slate-300 bg-white px-1.5 py-2 text-[10px] font-bold text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
            >
              <option value="ar-YE">YE</option>
              <option value="ar-SA">SA</option>
              <option value="en-US">EN</option>
            </select>
            <button
              type="button"
              onClick={handleStartVoice}
              title={isAr ? "أمر صوتي" : "Push-to-talk voice command"}
              className={`rounded-lg border px-2.5 py-2 text-xs font-bold transition ${
                recording
                  ? "animate-pulse border-rose-500 bg-rose-600 text-white"
                  : "border-slate-300 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              }`}
            >
              🎤
            </button>
            <input
              type="text"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder={
                surface === "super_admin"
                  ? isAr
                    ? "اسأل عن أسطول المنشآت والاشتراكات..."
                    : "Ask about tenant fleet & subscriptions..."
                  : mode === "student_tutor"
                    ? isAr
                      ? "اسأل عن أي مفهوم دراسي..."
                      : "Ask about any lesson concept..."
                    : isAr
                      ? "اكتب سؤالك أو تحدّث بالصوت..."
                      : "Type or speak your question..."
              }
              className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
            <button
              type="submit"
              disabled={loading || !prompt.trim()}
              className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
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
  const { isAr } = useLocale();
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
