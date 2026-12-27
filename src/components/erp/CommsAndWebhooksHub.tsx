import { useState, type FormEvent } from 'react';
import {
  Bell,
  CheckCheck,
  CheckCircle2,
  Clock,
  FileArchive,
  FileAudio,
  FileText,
  Film,
  Image as ImageIcon,
  MessageSquare,
  Paperclip,
  RefreshCw,
  Send,
  Share2,
  ShieldAlert,
  Webhook,
} from 'lucide-react';
import type { PortalLocale, SchoolBrandPreset } from '../../utils/frontendPortalsLogic';
import {
  INITIAL_CHAT_THREADS,
  INITIAL_MEDIA_VAULT_ASSETS,
  INITIAL_WEBHOOK_DELIVERIES,
  INITIAL_WEBHOOK_SUBSCRIPTIONS,
  evaluateOfficeHoursRule,
  formatBytesCompact,
  replayDeadLetterDelivery,
  signWebhookPayload,
  validateAttachmentsForTenant,
  validateWebhookUrl,
  type ChatThreadItem,
  type MediaAttachmentRef,
  type MediaVaultAsset,
  type ShareChannel,
  type WebhookDeliveryItem,
  type WebhookSubscriptionItem,
} from '../../utils/commsMediaLogic';

interface CommsAndWebhooksHubProps {
  locale: PortalLocale;
  brand: SchoolBrandPreset;
  actorRole: string;
  templateBody: string;
  onTemplateBodyChange: (next: string) => void;
  templateSaved: boolean;
  onSaveTemplate: () => void;
  vaultAssets?: MediaVaultAsset[];
}

type HubTab = 'chat' | 'share' | 'webhooks' | 'templates';

const CHANNEL_META: Array<{ id: ShareChannel; labelAr: string; labelEn: string }> = [
  { id: 'WHATSAPP', labelAr: 'واتساب أعمال', labelEn: 'WhatsApp' },
  { id: 'TELEGRAM', labelAr: 'بوت تيليجرام', labelEn: 'Telegram Bot' },
  { id: 'EMAIL', labelAr: 'سلسلة بريد إلكتروني', labelEn: 'Email Thread' },
  { id: 'SMS', labelAr: 'رسائل SMS', labelEn: 'SMS Gateway' },
  { id: 'PUSH', labelAr: 'إشعار التطبيق (FCM)', labelEn: 'App Push (FCM)' },
];

function CategoryIcon({ category }: { category?: string }) {
  if (category === 'VIDEO') return <Film className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
  if (category === 'AUDIO') return <FileAudio className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
  if (category === 'ARCHIVE') return <FileArchive className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
  if (category === 'IMAGE') return <ImageIcon className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
  return <FileText className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
}

export function CommsAndWebhooksHub({
  locale,
  brand,
  actorRole,
  templateBody,
  onTemplateBodyChange,
  templateSaved,
  onSaveTemplate,
  vaultAssets = INITIAL_MEDIA_VAULT_ASSETS,
}: CommsAndWebhooksHubProps) {
  const isAr = locale === 'ar';
  const tenantSlug = brand.slug || 'future-academy-ye';

  const [activeTab, setActiveTab] = useState<HubTab>('chat');

  // --- In-App Chat State ---
  const [threads, setThreads] = useState<ChatThreadItem[]>(INITIAL_CHAT_THREADS);
  const [selectedThreadId, setSelectedThreadId] = useState<string>(INITIAL_CHAT_THREADS[0].id);
  const [chatDraft, setChatDraft] = useState('');
  const [chatUrgent, setChatUrgent] = useState(false);
  const [chatSelectedAssetIds, setChatSelectedAssetIds] = useState<string[]>([]);
  const [chatFeedback, setChatFeedback] = useState<string | null>(null);

  // --- External Multi-Attachment Share State ---
  const [shareChannel, setShareChannel] = useState<ShareChannel>('WHATSAPP');
  const [shareRecipient, setShareRecipient] = useState('+967771234567');
  const [shareSubject, setShareSubject] = useState(
    isAr ? 'جدول اختبارات الفصل الأول وحزمة المراجعة' : 'Term 1 Exam Schedule & Study Pack',
  );
  const [shareThreadRef, setShareThreadRef] = useState('<term1-grade6@future-academy.edu.ye>');
  const [shareBody, setShareBody] = useState(
    isAr
      ? 'السلام عليكم، مرفق لكم جدول الاختبارات وفيديو المراجعة وحزمة أوراق العمل للصف السادس.'
      : 'Hello, attached are the Term 1 exam schedule PDF, algebra review video, and offline study pack.',
  );
  const [shareAssetIds, setShareAssetIds] = useState<string[]>(['asset-003', 'asset-002']);
  const [shareReceipt, setShareReceipt] = useState<string | null>(null);

  // --- Signed Webhooks & DLQ State ---
  const [subscriptions, setSubscriptions] = useState<WebhookSubscriptionItem[]>(
    INITIAL_WEBHOOK_SUBSCRIPTIONS,
  );
  const [deliveries, setDeliveries] = useState<WebhookDeliveryItem[]>(INITIAL_WEBHOOK_DELIVERIES);
  const [whName, setWhName] = useState('');
  const [whUrl, setWhUrl] = useState('https://hooks.partner-school.org/v1/erp');
  const [whEvent, setWhEvent] = useState('invoice.paid');
  const [whError, setWhError] = useState<string | null>(null);
  const [whNotice, setWhNotice] = useState<string | null>(null);

  const activeThread = threads.find((t) => t.id === selectedThreadId) ?? threads[0];

  const toggleAssetInList = (id: string, list: string[], setter: (next: string[]) => void) => {
    if (list.includes(id)) {
      setter(list.filter((x) => x !== id));
    } else {
      setter([...list, id]);
    }
  };

  const handleMarkThreadRead = (threadId: string) => {
    setThreads((prev) =>
      prev.map((t) =>
        t.id === threadId
          ? {
              ...t,
              unreadCount: 0,
              lastReadLabel: new Date().toTimeString().slice(0, 5),
              messages: t.messages.map((m) => ({ ...m, readByRecipient: true })),
            }
          : t,
      ),
    );
  };

  const handleSendChatMessage = (e: FormEvent) => {
    e.preventDefault();
    if (!chatDraft.trim() || !activeThread) return;

    const chosenAssets: MediaAttachmentRef[] = vaultAssets
      .filter((a) => chatSelectedAssetIds.includes(a.id))
      .map((a) => ({
        assetId: a.id,
        filename: a.filename,
        url: a.publicUrl.replace('/media/future-academy-ye/', `/media/${tenantSlug}/`),
        mimeType: a.mimeType,
        sizeBytes: a.sizeBytes,
        category: a.category,
      }));

    const validation = validateAttachmentsForTenant(chosenAssets, tenantSlug, 5, 250 * 1024 * 1024);
    if (!validation.valid) {
      setChatFeedback(validation.error ?? 'Invalid attachment.');
      return;
    }

    const policy = evaluateOfficeHoursRule(
      activeThread.officeHours,
      new Date().toISOString(),
      actorRole || 'SCHOOL_ADMIN',
      chatUrgent,
    );

    const newMsg = {
      id: `msg-${Date.now()}`,
      senderNameAr: 'الإدارة الأكاديمية',
      senderNameEn: 'Academic Administration',
      senderRole: 'SCHOOL_ADMIN' as const,
      body: chatDraft.trim(),
      attachments: validation.sanitized,
      isUrgent: chatUrgent,
      queuedForOfficeHours: policy.queuedForOfficeHours,
      releaseAtIso: policy.releaseAtIso,
      sentAtLabel: new Date().toTimeString().slice(0, 5),
      readByRecipient: false,
    };

    setThreads((prev) =>
      prev.map((t) =>
        t.id === activeThread.id ? { ...t, unreadCount: 0, messages: [...t.messages, newMsg] } : t,
      ),
    );
    setChatDraft('');
    setChatSelectedAssetIds([]);
    setChatUrgent(false);
    setChatFeedback(
      isAr
        ? `تم إرسال الرسالة${validation.sanitized.length ? ` مع ${validation.sanitized.length} مرفقات` : ''}.`
        : `Message sent${validation.sanitized.length ? ` with ${validation.sanitized.length} attachment(s)` : ''}.`,
    );
  };

  const handleEnqueueShare = (e: FormEvent) => {
    e.preventDefault();
    const chosenAssets: MediaAttachmentRef[] = vaultAssets
      .filter((a) => shareAssetIds.includes(a.id))
      .map((a) => ({
        assetId: a.id,
        filename: a.filename,
        url: a.publicUrl.replace('/media/future-academy-ye/', `/media/${tenantSlug}/`),
        mimeType: a.mimeType,
        sizeBytes: a.sizeBytes,
        category: a.category,
      }));

    const validation = validateAttachmentsForTenant(chosenAssets, tenantSlug, 10, 250 * 1024 * 1024);
    if (!validation.valid) {
      setShareReceipt(validation.error ?? 'Attachment validation failed.');
      return;
    }

    const channelLabel = CHANNEL_META.find((c) => c.id === shareChannel);
    setShareReceipt(
      isAr
        ? `تمت جدولة الإرسال عبر ${channelLabel?.labelAr} إلى ${shareRecipient} مع ${validation.sanitized.length} مرفقات آمنة داخل مسار المدرسة.`
        : `Queued via ${channelLabel?.labelEn} to ${shareRecipient} with ${validation.sanitized.length} tenant-confined attachment(s).`,
    );
  };

  const handleCreateWebhook = (e: FormEvent) => {
    e.preventDefault();
    setWhError(null);
    setWhNotice(null);
    const check = validateWebhookUrl(whUrl);
    if (!check.valid) {
      setWhError(
        isAr
          ? `تم رفض الرابط لأسباب أمنية: ${check.reason}`
          : `Target URL blocked: ${check.reason}`,
      );
      return;
    }
    const cleanName = whName.trim() || (isAr ? 'رابط تكامل خارجي' : 'External ERP Webhook');
    const newId = `wh-sub-${Date.now()}`;
    const newSub: WebhookSubscriptionItem = {
      id: newId,
      name: cleanName,
      targetUrl: whUrl.trim(),
      events: [whEvent],
      isActive: true,
      maxRetries: 5,
      signingSecretPreview: `whsec_••••••••${String(Date.now()).slice(-4)}`,
    };
    const ts = Math.floor(Date.now() / 1000);
    const sig = signWebhookPayload(
      'whsec_demo_preview_signing_key_2026',
      ts,
      JSON.stringify({ event: whEvent, tenant: tenantSlug }),
    );
    const newDelivery: WebhookDeliveryItem = {
      id: `del-${String(Date.now()).slice(-4)}`,
      subscriptionId: newId,
      subscriptionName: cleanName,
      eventType: whEvent,
      status: 'DELIVERED',
      attemptCount: 1,
      httpStatus: 200,
      signatureHeader: sig,
      timestampHeader: String(ts),
      errorMessage: null,
      createdAt: new Date().toISOString().slice(0, 16).replace('T', ' '),
    };
    setSubscriptions((prev) => [newSub, ...prev]);
    setDeliveries((prev) => [newDelivery, ...prev]);
    setWhName('');
    setWhNotice(
      isAr
        ? `تم تسجيل الاشتراك وتوقيع اختبار الإرسال بتوقيع HMAC-SHA256.`
        : `Webhook registered and test event signed with HMAC-SHA256.`,
    );
  };

  const handleReplayDeadLetter = (deliveryId: string) => {
    setDeliveries((prev) =>
      replayDeadLetterDelivery(prev, deliveryId, 'whsec_demo_preview_signing_key_2026'),
    );
    setWhNotice(
      isAr
        ? `تمت إعادة جدولة الحدث ${deliveryId} من قائمة الرسائل المتعثرة بتوقيع HMAC جديد.`
        : `Requeued dead-letter delivery ${deliveryId} with a fresh HMAC-SHA256 signature.`,
    );
  };

  return (
    <div className="space-y-5">
      {/* Header & Clean Sub-Navigation */}
      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
          <div>
            <h2 className="font-display text-lg font-bold text-slate-900">
              {isAr
                ? 'مركز الاتصالات الموحد، المحادثات والويب هوك الموقّع'
                : 'Omnichannel Communications, In-App Chat & Signed Webhooks'}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {isAr
                ? 'محادثات معزولة لكل حرم مع قواعد ساعات الدوام، مشاركة متعددة المرفقات، وويب هوك موقّع بـ HMAC-SHA256 مع إعادة تشغيل DLQ.'
                : 'Campus-scoped messaging with teacher office-hour rules, multi-attachment external sharing, and HMAC-SHA256 signed webhooks with dead-letter replay.'}
            </p>
          </div>
          <div className="flex items-center gap-4 text-xs text-slate-600 tabular-nums">
            <span>
              {isAr ? 'الاشتراكات النشطة:' : 'Active Webhooks:'}{' '}
              <strong className="text-slate-900">{subscriptions.length}</strong>
            </span>
            <span>
              {isAr ? 'معلّق في DLQ:' : 'DLQ Pending:'}{' '}
              <strong className="text-amber-700">
                {deliveries.filter((d) => d.status === 'DEAD_LETTER').length}
              </strong>
            </span>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          {(
            [
              { id: 'chat', icon: MessageSquare, ar: 'المحادثات الداخلية', en: 'In-App Chat' },
              { id: 'share', icon: Share2, ar: 'مشاركة متعددة المرفقات', en: 'External Share' },
              { id: 'webhooks', icon: Webhook, ar: 'الويب هوك الموقّع وDLQ', en: 'Signed Webhooks & DLQ' },
              { id: 'templates', icon: Bell, ar: 'قوالب الإشعارات', en: 'Templates' },
            ] as const
          ).map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
                  active
                    ? 'text-white'
                    : 'border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                }`}
                style={active ? { backgroundColor: 'var(--brand-primary)' } : undefined}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? tab.ar : tab.en}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* TAB 1: IN-APP MESSAGING */}
      {activeTab === 'chat' && (
        <div className="grid gap-5 lg:grid-cols-12">
          <div className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-4 space-y-2">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-500 px-1 pb-1">
              {isAr ? 'المحادثات المصرح بها للحرم' : 'Campus-Scoped Threads'}
            </div>
            {threads.map((thr) => {
              const selected = thr.id === activeThread?.id;
              return (
                <button
                  key={thr.id}
                  type="button"
                  onClick={() => {
                    setSelectedThreadId(thr.id);
                    handleMarkThreadRead(thr.id);
                  }}
                  className={`w-full rounded-lg border p-3 text-start transition-colors ${
                    selected
                      ? 'border-slate-900 bg-slate-50'
                      : 'border-slate-200 bg-white hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-bold text-slate-900">
                      {isAr ? thr.subjectAr : thr.subjectEn}
                    </span>
                    {thr.unreadCount > 0 && (
                      <span
                        className="rounded px-1.5 py-0.5 text-[10px] font-bold text-white tabular-nums"
                        style={{ backgroundColor: 'var(--brand-primary)' }}
                      >
                        {thr.unreadCount}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500">
                    {isAr ? thr.participantSummaryAr : thr.participantSummaryEn}
                  </p>
                  <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
                    <span>{isAr ? thr.campusLabelAr : thr.campusLabelEn}</span>
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" aria-hidden="true" />
                      {String(thr.officeHours.startHour).padStart(2, '0')}:00–
                      {String(thr.officeHours.endHour).padStart(2, '0')}:00
                    </span>
                  </div>
                </button>
              );
            })}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-8 flex flex-col justify-between space-y-4">
            {activeThread && (
              <>
                <div className="border-b border-slate-100 pb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">
                      {isAr ? activeThread.subjectAr : activeThread.subjectEn}
                    </h3>
                    <p className="text-xs text-slate-500">
                      {isAr ? activeThread.participantSummaryAr : activeThread.participantSummaryEn}
                    </p>
                  </div>
                  <div className="text-[11px] text-slate-500 flex items-center gap-1.5">
                    <Clock className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                    <span>
                      {isAr ? 'ساعات المعلم المكتبية:' : 'Teacher Office Hours:'}{' '}
                      {String(activeThread.officeHours.startHour).padStart(2, '0')}:00–
                      {String(activeThread.officeHours.endHour).padStart(2, '0')}:00
                    </span>
                  </div>
                </div>

                <div className="space-y-3 max-h-80 overflow-y-auto pe-1">
                  {activeThread.messages.map((msg) => (
                    <div
                      key={msg.id}
                      className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 space-y-2"
                    >
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-bold text-slate-900">
                          {isAr ? msg.senderNameAr : msg.senderNameEn}
                        </span>
                        <span className="inline-flex items-center gap-1.5 text-[11px] text-slate-500 tabular-nums">
                          {msg.sentAtLabel}
                          <CheckCheck
                            className={`h-3.5 w-3.5 ${
                              msg.readByRecipient ? 'text-emerald-600' : 'text-slate-400'
                            }`}
                            aria-hidden="true"
                          />
                        </span>
                      </div>
                      <p className="text-xs leading-relaxed text-slate-700">{msg.body}</p>
                      {msg.attachments.length > 0 && (
                        <div className="flex flex-wrap gap-2 pt-1">
                          {msg.attachments.map((att) => (
                            <span
                              key={att.url}
                              className="inline-flex items-center gap-1.5 rounded border border-slate-200 bg-white px-2.5 py-1 text-[11px] text-slate-700"
                            >
                              <CategoryIcon category={att.category} />
                              <span className="font-medium">{att.filename}</span>
                              <span className="text-slate-400 tabular-nums">
                                ({formatBytesCompact(att.sizeBytes)})
                              </span>
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>

                <form onSubmit={handleSendChatMessage} className="space-y-3 border-t border-slate-100 pt-3">
                  <div>
                    <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold text-slate-600">
                      <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>
                        {isAr
                          ? 'إرفاق ملفات من خزنة المدرسة الآمنة (/media/):'
                          : 'Attach tenant-confined files (/media/):'}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {vaultAssets.slice(0, 4).map((asset) => {
                        const checked = chatSelectedAssetIds.includes(asset.id);
                        return (
                          <button
                            key={asset.id}
                            type="button"
                            onClick={() =>
                              toggleAssetInList(asset.id, chatSelectedAssetIds, setChatSelectedAssetIds)
                            }
                            className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-[11px] font-medium ${
                              checked
                                ? 'border-slate-900 bg-slate-900 text-white'
                                : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                            }`}
                          >
                            <span>{asset.filename}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={chatDraft}
                      onChange={(e) => setChatDraft(e.target.value)}
                      placeholder={
                        isAr ? 'اكتب رسالة لأعضاء المحادثة...' : 'Write a message to thread participants...'
                      }
                      className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
                    />
                    <button
                      type="submit"
                      className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white"
                      style={{ backgroundColor: 'var(--brand-primary)' }}
                    >
                      <Send className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'إرسال' : 'Send'}</span>
                    </button>
                  </div>

                  {chatFeedback && (
                    <div className="flex items-center gap-1.5 text-xs font-medium text-emerald-700">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>{chatFeedback}</span>
                    </div>
                  )}
                </form>
              </>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: EXTERNAL MULTI-ATTACHMENT SHARING */}
      {activeTab === 'share' && (
        <form
          onSubmit={handleEnqueueShare}
          className="rounded-xl border border-slate-200 bg-white p-6 space-y-5"
        >
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                {isAr ? 'قناة الإرسال الخارجية' : 'Outbound Sharing Channel'}
              </label>
              <div className="flex flex-wrap gap-2">
                {CHANNEL_META.map((ch) => (
                  <button
                    key={ch.id}
                    type="button"
                    onClick={() => setShareChannel(ch.id)}
                    className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                      shareChannel === ch.id
                        ? 'border-slate-900 bg-slate-900 text-white'
                        : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    {isAr ? ch.labelAr : ch.labelEn}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                {isAr ? 'المستلم (رقم واتساب / تيليجرام / بريد)' : 'Recipient (Phone / Chat ID / Email)'}
              </label>
              <input
                type="text"
                value={shareRecipient}
                onChange={(e) => setShareRecipient(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
              />
            </div>
          </div>

          {shareChannel === 'EMAIL' && (
            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  {isAr ? 'عنوان البريد الإلكتروني' : 'Email Subject'}
                </label>
                <input
                  type="text"
                  value={shareSubject}
                  onChange={(e) => setShareSubject(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  {isAr ? 'معرّف السلسلة (Thread Reference)' : 'Email Thread Reference (In-Reply-To)'}
                </label>
                <input
                  type="text"
                  value={shareThreadRef}
                  onChange={(e) => setShareThreadRef(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs text-slate-900"
                />
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1.5">
              {isAr ? 'نص الرسالة' : 'Message Body'}
            </label>
            <textarea
              rows={3}
              value={shareBody}
              onChange={(e) => setShareBody(e.target.value)}
              className="w-full rounded-lg border border-slate-300 p-3 text-xs text-slate-900"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-2">
              {isAr
                ? 'المرفقات المتعددة (PDF، صور، صوت، فيديو، حزم ZIP)'
                : 'Multiple Attachments (PDF, Images, Audio, Video, ZIP Archives)'}
            </label>
            <div className="grid gap-2 sm:grid-cols-2">
              {vaultAssets.map((asset) => {
                const selected = shareAssetIds.includes(asset.id);
                return (
                  <button
                    key={asset.id}
                    type="button"
                    onClick={() => toggleAssetInList(asset.id, shareAssetIds, setShareAssetIds)}
                    className={`flex items-center justify-between rounded-lg border px-3 py-2.5 text-start text-xs ${
                      selected
                        ? 'border-slate-900 bg-slate-50 text-slate-900'
                        : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    <span className="inline-flex items-center gap-2 font-medium truncate">
                      <CategoryIcon category={asset.category} />
                      <span className="truncate">{asset.filename}</span>
                    </span>
                    <span className="shrink-0 text-[11px] text-slate-500 tabular-nums">
                      {asset.category} · {formatBytesCompact(asset.sizeBytes)}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
            <span className="text-xs text-slate-500 tabular-nums">
              {isAr
                ? `المرفقات المحددة: ${shareAssetIds.length}`
                : `Selected attachments: ${shareAssetIds.length}`}
            </span>
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold text-white"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <Share2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'جدولة الإرسال متعدد المرفقات' : 'Queue Multi-Attachment Share'}</span>
            </button>
          </div>

          {shareReceipt && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{shareReceipt}</span>
            </div>
          )}
        </form>
      )}

      {/* TAB 3: SIGNED WEBHOOKS & DLQ REPLAY */}
      {activeTab === 'webhooks' && (
        <div className="space-y-5">
          <form
            onSubmit={handleCreateWebhook}
            className="rounded-xl border border-slate-200 bg-white p-5 space-y-4"
          >
            <h3 className="text-sm font-bold text-slate-900">
              {isAr ? 'إضافة اشتراك ويب هوك موقّع (HMAC-SHA256)' : 'Register Signed Outbound Webhook'}
            </h3>
            <div className="grid gap-3 md:grid-cols-3">
              <input
                type="text"
                value={whName}
                onChange={(e) => setWhName(e.target.value)}
                placeholder={isAr ? 'اسم التكامل (مثال: بوابة المحاسبة)' : 'Integration Name'}
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
              />
              <input
                type="url"
                value={whUrl}
                onChange={(e) => setWhUrl(e.target.value)}
                placeholder="https://hooks.partner-school.org/events"
                className="rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs text-slate-900"
              />
              <select
                value={whEvent}
                onChange={(e) => setWhEvent(e.target.value)}
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 bg-white"
              >
                <option value="invoice.paid">invoice.paid</option>
                <option value="receipt.verified">receipt.verified</option>
                <option value="attendance.absent">attendance.absent</option>
                <option value="lms.certificate.issued">lms.certificate.issued</option>
              </select>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-[11px] text-slate-500">
                {isAr
                  ? 'يُسمح بروابط HTTPS العامة فقط مع ترويسة X-SchoolERP-Signature (HMAC-SHA256).'
                  : 'Public HTTPS endpoints only; every delivery is signed via X-SchoolERP-Signature (HMAC-SHA256).'}
              </span>
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <Webhook className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'تسجيل واختبار التوقيع' : 'Register & Test Signature'}</span>
              </button>
            </div>
            {whError && (
              <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
                <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{whError}</span>
              </div>
            )}
            {whNotice && (
              <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{whNotice}</span>
              </div>
            )}
          </form>

          <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
            <div className="border-b border-slate-100 px-5 py-3.5 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? 'سجل تسليم الويب هوك وقائمة DLQ' : 'Webhook Delivery Log & Dead-Letter Replay'}
              </h3>
              <span className="text-xs text-slate-500 tabular-nums">
                {deliveries.length} {isAr ? 'سجل' : 'deliveries'}
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                  <tr>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الحدث' : 'Event'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الاشتراك' : 'Subscription'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'توقيع HMAC' : 'HMAC Signature'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الحالة' : 'Status'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'إجراء' : 'Action'}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {deliveries.map((del) => (
                    <tr key={del.id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3 font-mono font-semibold text-slate-900">{del.eventType}</td>
                      <td className="px-4 py-3 text-slate-700">{del.subscriptionName}</td>
                      <td className="px-4 py-3 font-mono text-[11px] text-slate-500">
                        {del.signatureHeader.slice(0, 24)}…
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-block rounded px-2 py-0.5 text-[11px] font-semibold ${
                            del.status === 'DELIVERED'
                              ? 'bg-emerald-50 text-emerald-700'
                              : del.status === 'DEAD_LETTER'
                                ? 'bg-rose-50 text-rose-700'
                                : 'bg-amber-50 text-amber-700'
                          }`}
                        >
                          {del.status} {del.httpStatus ? `(${del.httpStatus})` : ''}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-end">
                        {del.status === 'DEAD_LETTER' ? (
                          <button
                            type="button"
                            onClick={() => handleReplayDeadLetter(del.id)}
                            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-800 hover:bg-slate-50"
                          >
                            <RefreshCw className="h-3 w-3" aria-hidden="true" />
                            <span>{isAr ? 'إعادة الإرسال' : 'Replay DLQ'}</span>
                          </button>
                        ) : (
                          <span className="text-[11px] text-slate-400 tabular-nums">
                            {del.attemptCount}x
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: BILINGUAL NOTIFICATION TEMPLATES */}
      {activeTab === 'templates' && (
        <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h3 className="font-display text-base font-bold text-slate-900">
            {isAr ? 'قوالب رسائل واتساب وتيليجرام وSMS والبريد' : 'Omnichannel Notification Templates'}
          </h3>
          <textarea
            rows={4}
            value={templateBody}
            onChange={(e) => onTemplateBodyChange(e.target.value)}
            className="w-full rounded-lg border border-slate-300 p-3.5 text-sm"
          />
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={onSaveTemplate}
              className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              {isAr ? 'حفظ القالب' : 'Save Template'}
            </button>
            {templateSaved && (
              <span className="text-xs font-semibold text-emerald-700">
                {isAr ? 'تم حفظ القالب بنجاح' : 'Template saved'}
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
