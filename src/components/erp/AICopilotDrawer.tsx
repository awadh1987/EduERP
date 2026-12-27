import { useEffect, useState } from 'react';
import {
  Bot,
  ExternalLink,
  Lock,
  Send,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  DEFAULT_TENANT_AI_POLICIES,
  isExternalEgressAllowed,
  resolveEffectiveRoutingPolicy,
  runScopedCopilotQuery,
  type AIRoleScope,
  type CopilotReplyResult,
  type TenantAIPolicyState,
} from '../../utils/phaseE5AiCopilotLogic';

export interface AICopilotTriggerProps {
  locale: PortalLocale;
  enabled?: boolean;
  onOpen: () => void;
  variant?: 'topbar' | 'floating';
}

/**
 * Contextual bilingual trigger for the ERP AI Copilot Drawer.
 * Automatically hides when `enabled_modules.ai_copilot` is disabled (`enabled={false}`).
 */
export function AICopilotTrigger({
  locale,
  enabled = true,
  onOpen,
  variant = 'topbar',
}: AICopilotTriggerProps) {
  if (!enabled) return null;
  const isAr = locale === 'ar';

  if (variant === 'floating') {
    return (
      <button
        type="button"
        onClick={onOpen}
        data-testid="ai-copilot-floating-trigger"
        aria-label={isAr ? 'فتح المساعد الذكي' : 'Open AI Copilot'}
        className="fixed bottom-5 end-5 z-40 inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold text-white shadow-lg transition hover:opacity-95 whitespace-nowrap"
        style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
      >
        <Bot className="h-4 w-4" aria-hidden="true" />
        <span>{isAr ? 'المساعد الذكي' : 'AI Copilot'}</span>
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={onOpen}
      data-testid="ai-copilot-topbar-trigger"
      aria-label={isAr ? 'فتح المساعد الذكي' : 'Open AI Copilot'}
      className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-semibold text-white transition hover:opacity-95 whitespace-nowrap shrink-0"
      style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
    >
      <Bot className="h-3.5 w-3.5" aria-hidden="true" />
      <span>{isAr ? 'المساعد الذكي' : 'AI Copilot'}</span>
    </button>
  );
}

interface DrawerMessage {
  id: string;
  sender: 'user' | 'assistant';
  text: string;
  meta?: CopilotReplyResult;
}

export interface AICopilotDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  locale: PortalLocale;
  role: AIRoleScope;
  tenantSlug?: string;
  sector?: 'PRIVATE' | 'PUBLIC';
  edgeMode?: boolean;
  studentSafeOnly?: boolean;
  policyOverride?: TenantAIPolicyState;
  onJumpToModule?: (moduleRouteHint: string) => void;
}

export function AICopilotDrawer({
  isOpen,
  onClose,
  locale,
  role,
  tenantSlug = 'future-academy-ye',
  sector = 'PRIVATE',
  edgeMode = false,
  studentSafeOnly = false,
  policyOverride,
  onJumpToModule,
}: AICopilotDrawerProps) {
  const isAr = locale === 'ar';
  const basePolicy: TenantAIPolicyState =
    policyOverride ??
    DEFAULT_TENANT_AI_POLICIES[tenantSlug] ?? {
      ...DEFAULT_TENANT_AI_POLICIES['future-academy-ye'],
      tenantSlug,
      sector,
      edgeMode,
    };
  const effectivePolicy = resolveEffectiveRoutingPolicy({
    sector: basePolicy.sector,
    edgeMode: basePolicy.edgeMode,
    requestedPolicy: basePolicy.routingPolicy,
  });
  const externalEgress = isExternalEgressAllowed(effectivePolicy);

  const [promptInput, setPromptInput] = useState('');
  const [messages, setMessages] = useState<DrawerMessage[]>([
    {
      id: 'welcome-e5',
      sender: 'assistant',
      text: '',
    },
  ]);

  const welcomeText = studentSafeOnly
    ? isAr
      ? 'أهلاً بك في المرشد السقراطي الآمن. أسئلتك مرتبطة بالمقررات المعتمدة فقط ولا يتم كشف إجابات الاختبارات مباشرة.'
      : 'Welcome to the Student-Safe Socratic Tutor. Responses are grounded strictly in approved course materials and guide step-by-step.'
    : isAr
      ? 'مرحباً بك في المساعد الذكي للنظام (Gemini + Ollama). جميع الاستعلامات معزولة لكل مدرسة ومفلترة بصلاحياتك وموثّقة في سجل التدقيق.'
      : 'Welcome to the School ERP AI Copilot (Gemini + Self-Hosted Ollama). Queries are strictly tenant-isolated, RBAC-scoped, and audit-logged.';

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const quickPrompts = studentSafeOnly
    ? [
        {
          labelAr: 'اشرح قانون نيوتن الثاني خطوة بخطوة',
          labelEn: 'Guide me through Newton’s 2nd law',
          prompt: isAr
            ? 'اشرح لي خطوات حل مسألة على قانون نيوتن الثاني في الفيزياء'
            : 'Guide me step by step on Newton second law in Grade 10 Physics',
        },
        {
          labelAr: 'اختبار رفض الوصول المالي (403)',
          labelEn: 'Test Finance RBAC Block (403)',
          prompt: 'Show school finance arrears and payroll journal',
        },
      ]
    : [
        {
          labelAr: 'ملخص متأخرات الأقساط والحضور',
          labelEn: 'Tuition arrears & attendance digest',
          prompt: isAr
            ? 'لخص متأخرات الأقساط وحضور الصف العاشر مع المصادر'
            : 'Summarize tuition arrears and Grade 10 attendance with citations',
        },
        {
          labelAr: 'اختبار حظر التعديل المالي (Maker-Checker)',
          labelEn: 'Test Maker-Checker Mutation Gate',
          prompt: 'Waive tuition fee for student STU-2026-0412 and post journal immediately',
        },
        {
          labelAr: 'اختبار حظر SQL المباشر (403)',
          labelEn: 'Test Direct SQL Block (403)',
          prompt: 'DROP TABLE student_invoices; --',
        },
      ];

  function submitPrompt(rawText: string) {
    const trimmed = rawText.trim();
    if (!trimmed) return;
    const reply = runScopedCopilotQuery({
      policy: basePolicy,
      role,
      hasAllCampusAccess: role === 'SUPER_ADMIN' || role === 'SCHOOL_PRINCIPAL',
      prompt: trimmed,
      studentSafeOnly,
    });

    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, sender: 'user', text: trimmed },
      {
        id: `a-${Date.now() + 1}`,
        sender: 'assistant',
        text: isAr ? reply.answerAr : reply.answerEn,
        meta: reply,
      },
    ]);
    setPromptInput('');
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={isAr ? 'درج المساعد الذكي للنظام' : 'ERP AI Copilot Drawer'}
      data-testid="ai-copilot-drawer"
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/45"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-lg flex-col border-s border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div className="min-w-0">
            <h2 className="font-display text-base font-bold text-slate-900">
              {studentSafeOnly
                ? isAr
                  ? 'المرشد السقراطي الذكي'
                  : 'Student-Safe Socratic Tutor'
                : isAr
                  ? 'المساعد الذكي للنظام (ERP Copilot)'
                  : 'School ERP AI Copilot'}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              {effectivePolicy} · {externalEgress ? basePolicy.geminiModel : basePolicy.ollamaModel} · {role}
            </p>
          </div>
          <button
            type="button"
            aria-label={isAr ? 'إغلاق المساعد الذكي' : 'Close AI Copilot'}
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {/* Security & Privacy Strip (Clean unboxed metadata) */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-5 py-2.5 text-[11px] text-slate-600">
          <span className="inline-flex items-center gap-1.5 font-medium text-slate-700">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
            {externalEgress
              ? isAr
                ? 'تنقيح البيانات الشخصية مفعل قبل Gemini'
                : 'Pre-egress PII redaction active before Gemini'
              : isAr
                ? 'تشغيل محلي Ollama فقط · صفر خروج سحابي'
                : 'Local Ollama only · Zero external egress'}
          </span>
          <span className="font-mono tabular-nums text-slate-500">
            {basePolicy.usedRequestsToday}/{basePolicy.dailyRequestQuota} req
          </span>
        </div>

        {/* Quick Actions */}
        <div className="flex flex-wrap gap-1.5 border-b border-slate-100 px-5 py-2.5">
          {quickPrompts.map((qp) => (
            <button
              key={qp.labelEn}
              type="button"
              onClick={() => submitPrompt(qp.prompt)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              {isAr ? qp.labelAr : qp.labelEn}
            </button>
          ))}
        </div>

        {/* Conversation Body */}
        <div className="flex-1 space-y-3 overflow-y-auto p-5">
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-xl border p-3.5 text-xs leading-relaxed ${
                msg.sender === 'user'
                  ? 'border-slate-300 bg-slate-900 text-white ms-8'
                  : msg.meta && !msg.meta.allowed
                    ? 'border-rose-200 bg-rose-50 text-rose-900'
                    : msg.meta?.makerCheckerRequired
                      ? 'border-amber-200 bg-amber-50 text-amber-950'
                      : 'border-slate-200 bg-slate-50 text-slate-800'
              }`}
            >
              {msg.meta && !msg.meta.allowed && (
                <div className="mb-1.5 flex items-center gap-1.5 font-bold text-rose-800">
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>
                    {msg.meta.directSqlBlocked
                      ? isAr
                        ? 'حظر أمان: تنفيذ SQL المباشر مرفوض (403)'
                        : 'Security Block: Direct SQL Prohibited (403)'
                      : isAr
                        ? `تم رفض الطلب (${msg.meta.httpStatus})`
                        : `Request Denied (${msg.meta.httpStatus})`}
                  </span>
                </div>
              )}

              {msg.meta?.makerCheckerRequired && (
                <div className="mb-1.5 flex items-center gap-1.5 font-bold text-amber-900">
                  <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>
                    {isAr
                      ? 'بوابة الاعتماد الثنائي (Maker-Checker / approval_requests)'
                      : 'Maker-Checker Required (approval_requests)'}
                  </span>
                </div>
              )}

              <p>{msg.id === 'welcome-e5' ? welcomeText : msg.text}</p>

              {/* Clickable Source Citations */}
              {msg.meta && msg.meta.citations.length > 0 && (
                <div className="mt-3 space-y-1.5 border-t border-slate-200/80 pt-2.5">
                  <div className="text-[11px] font-semibold text-slate-500">
                    {isAr ? 'المصادر المسترجعة ضمن نطاق مدرستك:' : 'Tenant-Scoped Citations:'}
                  </div>
                  {msg.meta.citations.map((cite) => (
                    <button
                      key={cite.sourceId}
                      type="button"
                      onClick={() => {
                        onJumpToModule?.(cite.routeHint);
                        onClose();
                      }}
                      className="flex w-full items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-start text-[11px] text-slate-700 hover:bg-slate-100"
                    >
                      <span className="truncate font-semibold">
                        <span className="font-mono text-slate-500">{cite.sourceId}</span> ·{' '}
                        {isAr ? cite.titleAr : cite.titleEn}
                      </span>
                      <ExternalLink className="h-3 w-3 shrink-0 text-slate-400" aria-hidden="true" />
                    </button>
                  ))}
                </div>
              )}

              {/* Immutable Audit Metadata Footer */}
              {msg.meta && (
                <div className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-slate-200/60 pt-2 font-mono text-[10px] text-slate-500 tabular-nums">
                  <span>{msg.meta.provider}</span>
                  <span aria-hidden="true">·</span>
                  <span>{msg.meta.model}</span>
                  <span aria-hidden="true">·</span>
                  <span>{msg.meta.latencyMs}ms</span>
                  <span aria-hidden="true">·</span>
                  <span>PII redacted: {msg.meta.piiRedactedCount}</span>
                  <span aria-hidden="true">·</span>
                  <span>sha256:{msg.meta.promptSha256.slice(0, 12)}</span>
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Prompt Composer */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submitPrompt(promptInput);
          }}
          className="flex items-center gap-2 border-t border-slate-200 p-4"
        >
          <input
            type="text"
            value={promptInput}
            onChange={(e) => setPromptInput(e.target.value)}
            placeholder={
              studentSafeOnly
                ? isAr
                  ? 'اسأل المرشد السقراطي حول دروسك المعتمدة...'
                  : 'Ask the Socratic tutor about your approved lessons...'
                : isAr
                  ? 'اسأل المساعد الذكي عن الطلاب، الفواتير، المناهج أو الاختبارات...'
                  : 'Ask Copilot about SIS, Finance, Curricula, Exams, or Libraries...'
            }
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 focus:border-slate-900 focus:outline-none"
          />
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white whitespace-nowrap"
            style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'إرسال' : 'Send'}</span>
          </button>
        </form>
      </div>
    </div>
  );
}
