import { useEffect, useMemo, useState, type ReactNode } from 'react';
import {
  Bell,
  Building2,
  Calendar,
  CheckCircle2,
  Cloud,
  Command,
  Globe,
  MessageSquare,
  Paperclip,
  Search,
  Send,
  Share2,
  ShieldCheck,
  Sparkles,
  UserCircle2,
  X,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  filterCommandPaletteItems,
  type CommandPaletteItem,
} from '../../utils/phaseE2WorkspaceLogic';
import {
  INITIAL_CHAT_THREADS,
  type ChatThreadItem,
} from '../../utils/commsMediaLogic';
import type { AIRoleScope } from '../../utils/phaseE5AiCopilotLogic';
import type {
  ApprovalDelegationRecord,
  ApprovalWorkflowDef,
} from '../../utils/phaseE83ApprovalsUiLogic';
import { ActionButton } from './ActionButton';
import { AICopilotDrawer, AICopilotTrigger } from './AICopilotDrawer';
import { MyProfileDrawer } from './MyProfileDrawer';
import { ThemeSwitcher } from './ThemeEngineContext';

export interface PersistentTopbarProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  titleAr: string;
  titleEn: string;
  subtitleAr: string;
  subtitleEn: string;
  leadingIcon: ReactNode;
  leftAction?: ReactNode;
  rightActions?: ReactNode;
  campusOptions?: Array<{ id: string; labelAr: string; labelEn: string }>;
  selectedCampus?: string;
  onSelectCampus?: (campusId: string) => void;
  academicYear?: string;
  onSelectAcademicYear?: (year: string) => void;
  edgeSyncMode?: 'CLOUD_SYNCED' | 'HYBRID_EDGE';
  commandItems: Array<CommandPaletteItem & { onSelect: () => void }>;
  maxWidthClass?: string;
  aiCopilotEnabled?: boolean;
  aiRole?: AIRoleScope;
  aiTenantSlug?: string;
  aiSector?: 'PRIVATE' | 'PUBLIC';
  aiEdgeMode?: boolean;
  aiStudentSafeOnly?: boolean;
  onAiJumpToModule?: (moduleRouteHint: string) => void;
  aiDrawerOpenControlled?: boolean;
  onAiDrawerOpenChange?: (open: boolean) => void;
  pendingApprovalsCount?: number;
  onOpenApprovals?: () => void;
  delegations?: ApprovalDelegationRecord[];
  onDelegationsChange?: (next: ApprovalDelegationRecord[]) => void;
  approvalWorkflows?: ApprovalWorkflowDef[];
}

const DEFAULT_CAMPUSES = [
  { id: 'main-sanaa', labelAr: 'الفرع الرئيسي — صنعاء', labelEn: 'Main Campus — Sanaa' },
  { id: 'girls-wing', labelAr: 'جناح البنات', labelEn: 'Girls Wing' },
  { id: 'boys-wing', labelAr: 'جناح البنين', labelEn: 'Boys Wing' },
  { id: 'aden-branch', labelAr: 'فرع عدن', labelEn: 'Aden Branch' },
];

const ACADEMIC_YEARS = ['2026-2027', '2025-2026'];

export function PersistentTopbar({
  locale,
  onToggleLocale,
  titleAr,
  titleEn,
  subtitleAr,
  subtitleEn,
  leadingIcon,
  leftAction,
  rightActions,
  campusOptions = DEFAULT_CAMPUSES,
  selectedCampus: controlledCampus,
  onSelectCampus,
  academicYear: controlledYear,
  onSelectAcademicYear,
  edgeSyncMode = 'CLOUD_SYNCED',
  commandItems,
  maxWidthClass = 'max-w-7xl',
  aiCopilotEnabled = true,
  aiRole = 'SCHOOL_PRINCIPAL',
  aiTenantSlug = 'future-academy-ye',
  aiSector = 'PRIVATE',
  aiEdgeMode = false,
  aiStudentSafeOnly = false,
  onAiJumpToModule,
  aiDrawerOpenControlled,
  onAiDrawerOpenChange,
  pendingApprovalsCount,
  onOpenApprovals,
  delegations,
  onDelegationsChange,
  approvalWorkflows,
}: PersistentTopbarProps) {
  const isAr = locale === 'ar';
  const [internalCampus, setInternalCampus] = useState(campusOptions[0]?.id ?? 'main-sanaa');
  const [internalYear, setInternalYear] = useState(ACADEMIC_YEARS[0]);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteQuery, setPaletteQuery] = useState('');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<'chat' | 'alerts'>('chat');
  const [internalAiOpen, setInternalAiOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);

  const aiDrawerOpen = aiDrawerOpenControlled ?? internalAiOpen;
  const setAiDrawerOpen = (next: boolean) => {
    setInternalAiOpen(next);
    onAiDrawerOpenChange?.(next);
  };

  // Interactive In-App Chat Drawer state
  const [threads, setThreads] = useState<ChatThreadItem[]>(INITIAL_CHAT_THREADS);
  const [activeThreadId, setActiveThreadId] = useState<string>(INITIAL_CHAT_THREADS[0]?.id ?? '');
  const [messageDraft, setMessageDraft] = useState('');
  const [shareToast, setShareToast] = useState<string | null>(null);

  const activeCampus = controlledCampus ?? internalCampus;
  const activeYear = controlledYear ?? internalYear;
  const activeThread = threads.find((t) => t.id === activeThreadId) ?? threads[0];

  const allCommands = useMemo(() => {
    const aiCmd = aiCopilotEnabled
      ? [
          {
            id: 'cmd-open-ai-copilot',
            labelEn: aiStudentSafeOnly
              ? 'Open Student-Safe Socratic AI Tutor'
              : 'Open ERP AI Copilot Drawer (Gemini / Ollama)',
            labelAr: aiStudentSafeOnly
              ? 'فتح المرشد السقراطي الذكي الآمن'
              : 'فتح درج المساعد الذكي للنظام (Gemini / Ollama)',
            categoryEn: 'AI Copilot',
            categoryAr: 'الذكاء الاصطناعي',
            shortcut: 'AI',
            onSelect: () => setAiDrawerOpen(true),
          },
        ]
      : [];
    return [...aiCmd, ...commandItems];
  }, [aiCopilotEnabled, aiStudentSafeOnly, commandItems]);

  const filteredCommands = useMemo(() => {
    const matchedIds = new Set(filterCommandPaletteItems(allCommands, paletteQuery).map((i) => i.id));
    return allCommands.filter((item) => matchedIds.has(item.id));
  }, [allCommands, paletteQuery]);

  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      } else if (e.key === 'Escape') {
        setPaletteOpen(false);
      }
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  function handleSendChatMessage() {
    const body = messageDraft.trim();
    if (!body || !activeThread) return;
    const nowLabel = new Date().toLocaleTimeString(isAr ? 'ar-YE' : 'en-US', {
      hour: '2-digit',
      minute: '2-digit',
    });
    setThreads((prev) =>
      prev.map((thread) =>
        thread.id === activeThread.id
          ? {
              ...thread,
              unreadCount: 0,
              messages: [
                ...thread.messages,
                {
                  id: `msg-${Date.now()}`,
                  senderRole: 'SCHOOL_ADMIN',
                  senderNameAr: 'الإدارة المدرسية',
                  senderNameEn: 'School Administration',
                  body,
                  sentAtLabel: nowLabel,
                  readByRecipient: true,
                  isUrgent: false,
                  queuedForOfficeHours: false,
                  releaseAtIso: null,
                  attachments: [],
                },
              ],
            }
          : thread,
      ),
    );
    setMessageDraft('');
  }

  function handleQuickShare(channel: 'WhatsApp' | 'Email' | 'Telegram' | 'SMS') {
    setShareToast(
      isAr
        ? `تم جدولة المشاركة مع المرفقات عبر ${channel} بنجاح.`
        : `Queued multi-attachment share via ${channel}.`,
    );
    setTimeout(() => setShareToast(null), 3500);
  }

  const unreadTotal = threads.reduce((sum, t) => sum + t.unreadCount, 0);

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div
          className={`mx-auto flex min-h-14 ${maxWidthClass} flex-wrap xl:flex-nowrap items-center justify-between gap-2 px-4 py-2`}
        >
          {/* Left: Brand & Context */}
          <div className="flex items-center gap-2.5 min-w-0 flex-1 overflow-hidden">
            {leftAction}
            {leadingIcon}
            <div className="min-w-0 max-w-[200px] 2xl:max-w-[260px] overflow-hidden">
              <div className="truncate font-display text-sm font-bold text-slate-900">
                {isAr ? titleAr : titleEn}
              </div>
              <div className="truncate text-[11px] text-slate-500">
                {isAr ? subtitleAr : subtitleEn}
              </div>
            </div>
          </div>

          {/* Center / Right Controls: Campus, Year, Ctrl+K, Edge Sync, Theme, Approvals, Chat Drawer, Locale, Profile */}
          <div className="flex flex-wrap xl:flex-nowrap items-center gap-1.5 shrink-0">
            {/* Campus Switcher */}
            <label className="hidden lg:inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-700">
              <Building2 className="h-3.5 w-3.5 text-slate-500 shrink-0" aria-hidden="true" />
              <select
                aria-label={isAr ? 'الفرع الدراسي' : 'Campus selector'}
                value={activeCampus}
                onChange={(e) => {
                  setInternalCampus(e.target.value);
                  onSelectCampus?.(e.target.value);
                }}
                className="max-w-[100px] 2xl:max-w-[130px] truncate bg-transparent text-xs font-semibold text-slate-800 focus:outline-none"
              >
                {campusOptions.map((c) => (
                  <option key={c.id} value={c.id}>
                    {isAr ? c.labelAr : c.labelEn}
                  </option>
                ))}
              </select>
            </label>

            {/* Academic Year Switcher */}
            <label className="hidden 2xl:inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-700">
              <Calendar className="h-3.5 w-3.5 text-slate-500 shrink-0" aria-hidden="true" />
              <select
                aria-label={isAr ? 'العام الدراسي' : 'Academic year'}
                value={activeYear}
                onChange={(e) => {
                  setInternalYear(e.target.value);
                  onSelectAcademicYear?.(e.target.value);
                }}
                className="bg-transparent text-xs font-semibold text-slate-800 tabular-nums focus:outline-none"
              >
                {ACADEMIC_YEARS.map((yr) => (
                  <option key={yr} value={yr}>
                    {yr}
                  </option>
                ))}
              </select>
            </label>

            {/* Command Palette Button (Ctrl+K) */}
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              data-testid="topbar-command-palette-btn"
              aria-label={isAr ? 'بحث سريع (Ctrl+K)' : 'Quick Search (Ctrl+K)'}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 whitespace-nowrap"
            >
              <Command className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
              <span className="hidden 2xl:inline">{isAr ? 'بحث سريع' : 'Quick Search'}</span>
              <kbd className="rounded border border-slate-300 bg-white px-1 py-0.5 font-mono text-[10px] text-slate-500">
                Ctrl+K
              </kbd>
            </button>

            {/* Compact Telemetry / Edge Sync Status Bar */}
            <span
              data-testid="topbar-telemetry-bar"
              className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800 dark:border-emerald-500/35 dark:bg-emerald-500/12 dark:text-emerald-300 whitespace-nowrap font-mono"
              title={isAr ? 'مزامنة الحافة المحلية والعزل الكامل لقاعدة البيانات' : 'Edge Latency, Sync Status & Database Isolation'}
            >
              <Cloud className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
              <span>
                {edgeSyncMode === 'HYBRID_EDGE'
                  ? isAr
                    ? '12ms | متزامن | معزول'
                    : '12ms | Sync | Isolated'
                  : isAr
                    ? '12ms | متزامن | معزول'
                    : '12ms | Sync | Isolated'}
              </span>
            </span>

            {/* Quick Multi-Theme Switcher */}
            <ThemeSwitcher locale={locale} compact />

            {/* Contextual AI Copilot Trigger (2xl+ since floating AI Hub is always present) */}
            <div className="hidden 2xl:inline-flex">
              <AICopilotTrigger
                locale={locale}
                enabled={aiCopilotEnabled}
                onOpen={() => setAiDrawerOpen(true)}
                variant="topbar"
              />
            </div>

            {/* Live Pending Approvals Queue Trigger */}
            {typeof pendingApprovalsCount === 'number' && onOpenApprovals && (
              <button
                type="button"
                onClick={onOpenApprovals}
                data-testid="topbar-approvals-btn"
                title={isAr ? 'صندوق الاعتمادات المعلقة' : 'Pending Approvals Inbox'}
                aria-label={isAr ? 'صندوق الاعتمادات المعلقة' : 'Pending Approvals Inbox'}
                className="relative inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 whitespace-nowrap"
              >
                <ShieldCheck className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
                <span className="hidden 2xl:inline">{isAr ? 'الاعتمادات' : 'Approvals'}</span>
                {pendingApprovalsCount > 0 && (
                  <span
                    data-testid="topbar-approvals-badge"
                    className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-600 px-1 text-[10px] font-bold text-white tabular-nums"
                  >
                    {pendingApprovalsCount}
                  </span>
                )}
              </button>
            )}

            {/* In-App Chat & Alerts Drawer Trigger */}
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              data-testid="topbar-chat-drawer-btn"
              title={isAr ? 'المحادثة والتنبيهات' : 'Chat & Alerts'}
              aria-label={isAr ? 'المحادثة والتنبيهات' : 'Chat & Alerts'}
              className="relative inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden 2xl:inline">{isAr ? 'المحادثة' : 'Chat'}</span>
              {unreadTotal > 0 && (
                <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white tabular-nums">
                  {unreadTotal}
                </span>
              )}
            </button>

            {/* Locale Toggle */}
            <button
              type="button"
              onClick={onToggleLocale}
              className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 whitespace-nowrap"
            >
              <Globe className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'English' : 'العربية'}</span>
            </button>

            {/* My Profile Avatar Trigger */}
            <button
              type="button"
              onClick={() => setProfileOpen(true)}
              data-testid="topbar-profile-btn"
              aria-label={isAr ? 'ملفي الشخصي وإعدادات الحساب' : 'My Profile & Account Settings'}
              className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 whitespace-nowrap"
            >
              <UserCircle2 className="h-4 w-4 text-indigo-500 dark:text-indigo-400" aria-hidden="true" />
              <span className="hidden 2xl:inline">{isAr ? 'حسابي' : 'Profile'}</span>
            </button>

            {rightActions}
          </div>
        </div>
      </header>

      {/* Command Palette Modal (Ctrl+K) */}
      {paletteOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={isAr ? 'لوحة الأوامر السريعة' : 'Command Palette'}
          className="fixed inset-0 z-50 flex items-start justify-center bg-slate-900/50 p-4 pt-20"
          onClick={() => setPaletteOpen(false)}
        >
          <div
            className="w-full max-w-xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-2 border-b border-slate-200 px-4 py-3">
              <Search className="h-4 w-4 text-slate-400" aria-hidden="true" />
              <input
                type="text"
                autoFocus
                value={paletteQuery}
                onChange={(e) => setPaletteQuery(e.target.value)}
                placeholder={
                  isAr
                    ? 'ابحث عن وحدة، استيراد بيانات، وثائق رسمية، أو دردشة...'
                    : 'Jump to module, Bulk Import/Export, Official Documents, Webhooks, Chat...'
                }
                className="w-full text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
              />
              <button
                type="button"
                aria-label="Close"
                onClick={() => setPaletteOpen(false)}
                className="rounded-lg p-1 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            <div className="max-h-80 overflow-y-auto divide-y divide-slate-100">
              {filteredCommands.length === 0 ? (
                <div className="px-4 py-8 text-center text-xs text-slate-500">
                  {isAr ? 'لا توجد نتائج مطابقة.' : 'No matching commands found.'}
                </div>
              ) : (
                filteredCommands.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      item.onSelect();
                      setPaletteOpen(false);
                      setPaletteQuery('');
                    }}
                    className="flex w-full items-center justify-between px-4 py-3 text-start hover:bg-slate-50"
                  >
                    <div>
                      <div className="text-sm font-semibold text-slate-900">
                        {isAr ? item.labelAr : item.labelEn}
                      </div>
                      <div className="text-xs text-slate-500">
                        {isAr ? item.categoryAr : item.categoryEn}
                      </div>
                    </div>
                    {item.shortcut && (
                      <kbd className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[10px] text-slate-500">
                        {item.shortcut}
                      </kbd>
                    )}
                  </button>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* Slide-Over In-App Chat & Alerts Drawer */}
      {drawerOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={isAr ? 'المحادثة الفورية والتنبيهات' : 'In-App Chat & Alerts'}
          className="fixed inset-0 z-50 flex justify-end bg-slate-900/40"
          onClick={() => setDrawerOpen(false)}
        >
          <div
            className="flex h-full w-full max-w-md flex-col border-s border-slate-200 bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
              <div>
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'المحادثة والتنبيهات الموحدة' : 'Unified Chat & Alerts'}
                </h2>
                <p className="text-xs text-slate-500">
                  {isAr
                    ? 'قنوات المدرسة الداخلية والمشاركة متعددة المرفقات'
                    : 'Scoped campus messaging & multi-attachment sharing'}
                </p>
              </div>
              <button
                type="button"
                aria-label="Close drawer"
                onClick={() => setDrawerOpen(false)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            {/* Drawer Tabs */}
            <div className="flex border-b border-slate-200 px-5">
              <button
                type="button"
                onClick={() => setDrawerTab('chat')}
                className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-semibold ${
                  drawerTab === 'chat'
                    ? 'border-slate-900 text-slate-900'
                    : 'border-transparent text-slate-500'
                }`}
              >
                <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'المحادثات الفورية' : 'In-App Chat'}</span>
              </button>
              <button
                type="button"
                onClick={() => setDrawerTab('alerts')}
                className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-semibold ${
                  drawerTab === 'alerts'
                    ? 'border-slate-900 text-slate-900'
                    : 'border-transparent text-slate-500'
                }`}
              >
                <Bell className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'تنبيهات النظام' : 'System Alerts'}</span>
              </button>
            </div>

            {drawerTab === 'chat' ? (
              <div className="flex flex-1 flex-col overflow-hidden">
                {/* Thread Selector */}
                <div className="flex gap-2 overflow-x-auto border-b border-slate-100 bg-slate-50 px-4 py-2.5">
                  {threads.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setActiveThreadId(t.id)}
                      className={`shrink-0 rounded-lg border px-2.5 py-1.5 text-xs font-semibold ${
                        activeThread?.id === t.id
                          ? 'border-slate-900 bg-white text-slate-900'
                          : 'border-slate-200 bg-white/70 text-slate-600'
                      }`}
                    >
                      {isAr ? t.subjectAr : t.subjectEn}
                    </button>
                  ))}
                </div>

                {/* Messages */}
                <div className="flex-1 space-y-3 overflow-y-auto p-4">
                  {activeThread?.messages.map((m) => (
                    <div
                      key={m.id}
                      className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-slate-900">
                          {isAr ? m.senderNameAr : m.senderNameEn}
                        </span>
                        <span className="text-[10px] text-slate-500">{m.sentAtLabel}</span>
                      </div>
                      <p className="text-slate-700 leading-relaxed">{m.body}</p>
                      {m.attachments.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 pt-1">
                          {m.attachments.map((att, idx) => (
                            <span
                              key={att.assetId || `${att.filename}-${idx}`}
                              className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700"
                            >
                              <Paperclip className="h-3 w-3 text-slate-400" aria-hidden="true" />
                              {att.filename}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>

                {/* External Multi-Channel Share Strip */}
                <div className="border-t border-slate-100 bg-slate-50 px-4 py-2.5 space-y-2">
                  <div className="flex items-center justify-between text-[11px] font-semibold text-slate-600">
                    <span className="inline-flex items-center gap-1">
                      <Share2 className="h-3 w-3" aria-hidden="true" />
                      {isAr ? 'مشاركة خارجية مع مرفقات:' : 'Share externally with attachments:'}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {(['WhatsApp', 'Email', 'Telegram', 'SMS'] as const).map((ch) => (
                      <button
                        key={ch}
                        type="button"
                        onClick={() => handleQuickShare(ch)}
                        className="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100"
                      >
                        {ch}
                      </button>
                    ))}
                  </div>
                  {shareToast && (
                    <div className="flex items-center gap-1.5 text-[11px] font-medium text-emerald-700">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>{shareToast}</span>
                    </div>
                  )}
                </div>

                {/* Composer */}
                <div className="border-t border-slate-200 p-3 flex items-center gap-2">
                  <input
                    type="text"
                    value={messageDraft}
                    onChange={(e) => setMessageDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleSendChatMessage();
                    }}
                    placeholder={isAr ? 'اكتب رسالة فورية...' : 'Write a scoped message...'}
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs focus:border-slate-900 focus:outline-none"
                  />
                  <ActionButton
                    variant="primary"
                    pill
                    method="POST"
                    onAction={handleSendChatMessage}
                    icon={<Send className="h-3.5 w-3.5" aria-hidden="true" />}
                  >
                    {isAr ? 'إرسال' : 'Send'}
                  </ActionButton>
                </div>
              </div>
            ) : (
              <div className="flex-1 space-y-3 overflow-y-auto p-4 text-xs">
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 space-y-1">
                  <div className="font-bold text-emerald-900">
                    {isAr ? 'تطابق المزامنة المحلية والسحابة' : 'Campus Edge Sync Verified'}
                  </div>
                  <p className="text-emerald-800">
                    {isAr
                      ? '0 أحداث معلقة — جميع سجلات الحضور والرسوم مطابقة.'
                      : '0 queued outbox events — attendance & receipts synchronized.'}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 space-y-1">
                  <div className="font-bold text-slate-900">
                    {isAr ? 'توقيع Webhook جاهز (HMAC-SHA256)' : 'Signed Webhooks Healthy (HMAC-SHA256)'}
                  </div>
                  <p className="text-slate-600">
                    {isAr
                      ? 'نسبة تسليم 99.6% مع إعادة محاولة تلقائية للطلبات الفاشلة.'
                      : '99.6% delivery rate with exponential retry and dead-letter replay.'}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 space-y-1">
                  <div className="font-bold text-slate-900">
                    {isAr ? 'وثائق جاهزة للإصدار والتوقيع' : 'Official Documents Pending Issuance'}
                  </div>
                  <p className="text-slate-600">
                    {isAr
                      ? 'توجد شهادتان معتمدتان بانتظار الختم والتوقيع الرسمي.'
                      : '2 approved certificates are ready for stamp & signature overlay.'}
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
      {/* Contextual Floating AI Copilot Drawer & Glowing AI Hub Trigger */}
      {aiCopilotEnabled && (
        <>
          <button
            type="button"
            onClick={() => setAiDrawerOpen(true)}
            data-testid="floating-ai-hub-trigger"
            aria-label={isAr ? 'فتح مركز الذكاء الاصطناعي' : 'Open AI Copilot Hub'}
            className="erp-ai-hub-glow fixed bottom-5 end-5 z-40 inline-flex items-center gap-2 rounded-full px-4 py-2.5 text-xs font-bold text-white shadow-xl transition-all duration-200 hover:-translate-y-0.5 hover:brightness-110"
            style={{
              backgroundColor: 'color-mix(in srgb, var(--theme-cta-primary, var(--brand-primary, #6366F1)) 84%, transparent)',
            }}
          >
            <Sparkles className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              {aiRole === 'SUPER_ADMIN'
                ? isAr
                  ? 'مركز ذكاء سحابة التعليم المدرسي'
                  : 'School Education Cloud AI Hub'
                : isAr
                  ? 'مركز الذكاء AI'
                  : 'AI Hub'}
            </span>
          </button>

          <AICopilotDrawer
            isOpen={aiDrawerOpen}
            onClose={() => setAiDrawerOpen(false)}
            locale={locale}
            role={aiRole}
            tenantSlug={aiTenantSlug}
            sector={aiSector}
            edgeMode={aiEdgeMode}
            studentSafeOnly={aiStudentSafeOnly}
            onJumpToModule={onAiJumpToModule}
          />
        </>
      )}

      {/* Bilingual My Profile Drawer (Phase E7.1 + E7.3) */}
      <MyProfileDrawer
        isOpen={profileOpen}
        onClose={() => setProfileOpen(false)}
        locale={locale}
        onToggleLocale={onToggleLocale}
        userDisplayNameAr={
          aiRole === 'SUPER_ADMIN'
            ? 'مدير المنصة العام'
            : aiRole === 'PARENT' || aiRole === 'STUDENT'
              ? 'ولي الأمر / الطالب'
              : 'أ. عبد الله المنصوري'
        }
        userDisplayNameEn={
          aiRole === 'SUPER_ADMIN'
            ? 'Platform Super Admin'
            : aiRole === 'PARENT' || aiRole === 'STUDENT'
              ? 'Parent & Student Account'
              : 'Abdullah Al-Mansouri'
        }
        userEmail={
          aiRole === 'SUPER_ADMIN'
            ? 'superadmin@edu-ye.online'
            : `account@${aiTenantSlug || 'school'}.edu-ye.online`
        }
        userRoleLabelAr={
          aiRole === 'SUPER_ADMIN'
            ? 'إدارة المنصة'
            : aiRole === 'PARENT' || aiRole === 'STUDENT'
              ? 'بوابة الأسرة'
              : 'إدارة المدرسة'
        }
        userRoleLabelEn={aiRole.replace(/_/g, ' ')}
        tenantSlug={aiRole === 'SUPER_ADMIN' ? 'platform' : aiTenantSlug}
        delegations={delegations}
        onDelegationsChange={onDelegationsChange}
        approvalWorkflows={approvalWorkflows}
      />
    </>
  );
}
