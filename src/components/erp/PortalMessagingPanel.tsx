import { useState, type FormEvent } from 'react';
import {
  CheckCheck,
  CheckCircle2,
  Clock,
  Download,
  FileArchive,
  FileAudio,
  FileText,
  Film,
  MessageSquare,
  Paperclip,
  Send,
} from 'lucide-react';
import type { PortalLocale, SchoolBrandPreset } from '../../utils/frontendPortalsLogic';
import {
  INITIAL_CHAT_THREADS,
  INITIAL_MEDIA_VAULT_ASSETS,
  buildSignedDownloadUrl,
  evaluateOfficeHoursRule,
  formatBytesCompact,
  validateAttachmentsForTenant,
  type ChatThreadItem,
  type MediaAttachmentRef,
} from '../../utils/commsMediaLogic';

interface PortalMessagingPanelProps {
  locale: PortalLocale;
  brand: SchoolBrandPreset;
}

function FileTypeIcon({ category }: { category?: string }) {
  if (category === 'VIDEO') return <Film className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
  if (category === 'AUDIO') return <FileAudio className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
  if (category === 'ARCHIVE') return <FileArchive className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
  return <FileText className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />;
}

export function PortalMessagingPanel({ locale, brand }: PortalMessagingPanelProps) {
  const isAr = locale === 'ar';
  const tenantSlug = brand.slug || 'future-academy-ye';

  const [threads, setThreads] = useState<ChatThreadItem[]>(INITIAL_CHAT_THREADS);
  const [selectedId, setSelectedId] = useState<string>(INITIAL_CHAT_THREADS[0].id);
  const [draft, setDraft] = useState('');
  const [isUrgent, setIsUrgent] = useState(false);
  const [selectedAttachmentIds, setSelectedAttachmentIds] = useState<string[]>([]);
  const [statusNote, setStatusNote] = useState<string | null>(null);
  const [signedDownloadBanner, setSignedDownloadBanner] = useState<string | null>(null);

  const activeThread = threads.find((t) => t.id === selectedId) ?? threads[0];

  const handleToggleAttach = (id: string) => {
    setSelectedAttachmentIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const handleSend = (e: FormEvent) => {
    e.preventDefault();
    if (!draft.trim() || !activeThread) return;

    const attachments: MediaAttachmentRef[] = INITIAL_MEDIA_VAULT_ASSETS.filter((a) =>
      selectedAttachmentIds.includes(a.id),
    ).map((a) => ({
      assetId: a.id,
      filename: a.filename,
      url: a.publicUrl.replace('/media/future-academy-ye/', `/media/${tenantSlug}/`),
      mimeType: a.mimeType,
      sizeBytes: a.sizeBytes,
      category: a.category,
    }));

    const check = validateAttachmentsForTenant(attachments, tenantSlug, 5, 250 * 1024 * 1024);
    if (!check.valid) {
      setStatusNote(check.error ?? 'Attachment blocked.');
      return;
    }

    const policy = evaluateOfficeHoursRule(
      activeThread.officeHours,
      new Date().toISOString(),
      'PARENT',
      isUrgent,
    );

    const nextMsg = {
      id: `pmsg-${Date.now()}`,
      senderNameAr: 'ولي الأمر — عبدالله اليافعي',
      senderNameEn: 'Guardian — Abdullah Al-Yafei',
      senderRole: 'PARENT' as const,
      body: draft.trim(),
      attachments: check.sanitized,
      isUrgent,
      queuedForOfficeHours: policy.queuedForOfficeHours,
      releaseAtIso: policy.releaseAtIso,
      sentAtLabel: new Date().toTimeString().slice(0, 5),
      readByRecipient: false,
    };

    setThreads((prev) =>
      prev.map((t) =>
        t.id === activeThread.id ? { ...t, unreadCount: 0, messages: [...t.messages, nextMsg] } : t,
      ),
    );
    setDraft('');
    setSelectedAttachmentIds([]);
    setIsUrgent(false);
    setStatusNote(
      policy.queuedForOfficeHours
        ? isAr
          ? policy.noticeAr
          : policy.noticeEn
        : isAr
          ? 'تم تسليم رسالتك للمعلم مع إشعار القراءة.'
          : 'Message delivered to your teacher with read-receipt tracking.',
    );
  };

  const handleSignedDownload = (assetId: string, filename: string, publicUrl: string) => {
    const signed = buildSignedDownloadUrl(
      tenantSlug,
      assetId,
      publicUrl.replace('/media/future-academy-ye/', `/media/${tenantSlug}/`),
      'portal_signed_download_secret_2026',
      300,
    );
    setSignedDownloadBanner(
      isAr
        ? `تم إنشاء رابط تنزيل آمن وموقّت (5 دقائق) للملف ${filename}: ${signed.url}`
        : `Generated time-limited signed download (5m) for ${filename}: ${signed.url}`,
    );
  };

  return (
    <div className="space-y-5">
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Thread Selector */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-4 space-y-2.5">
          <div className="flex items-center gap-2 text-xs font-bold text-slate-900 pb-1">
            <MessageSquare className="h-4 w-4 text-slate-600" aria-hidden="true" />
            <span>{isAr ? 'محادثات المعلمين والمدرسة' : 'Teacher & School Conversations'}</span>
          </div>
          {threads.map((thr) => {
            const active = thr.id === activeThread?.id;
            return (
              <button
                key={thr.id}
                type="button"
                onClick={() => {
                  setSelectedId(thr.id);
                  setThreads((prev) =>
                    prev.map((x) => (x.id === thr.id ? { ...x, unreadCount: 0 } : x)),
                  );
                }}
                className={`w-full rounded-lg border p-3 text-start transition-colors ${
                  active ? 'border-slate-900 bg-slate-50' : 'border-slate-200 hover:bg-slate-50'
                }`}
              >
                <div className="text-xs font-bold text-slate-900">
                  {isAr ? thr.subjectAr : thr.subjectEn}
                </div>
                <div className="mt-1 text-[11px] text-slate-500">
                  {isAr ? thr.participantSummaryAr : thr.participantSummaryEn}
                </div>
                <div className="mt-2 flex items-center gap-1 text-[11px] text-slate-400">
                  <Clock className="h-3 w-3" aria-hidden="true" />
                  <span>
                    {isAr ? 'الساعات المكتبية:' : 'Office Hours:'}{' '}
                    {String(thr.officeHours.startHour).padStart(2, '0')}:00–
                    {String(thr.officeHours.endHour).padStart(2, '0')}:00
                  </span>
                </div>
              </button>
            );
          })}
        </div>

        {/* Conversation & Multi-Attachment Composer */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-8 space-y-4">
          {activeThread && (
            <>
              <div className="border-b border-slate-100 pb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    {isAr ? activeThread.subjectAr : activeThread.subjectEn}
                  </h3>
                  <p className="text-xs text-slate-500">
                    {isAr ? activeThread.campusLabelAr : activeThread.campusLabelEn}
                  </p>
                </div>
                <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  {isAr ? 'ساعات الرد:' : 'Office Hours:'}{' '}
                  {String(activeThread.officeHours.startHour).padStart(2, '0')}:00–
                  {String(activeThread.officeHours.endHour).padStart(2, '0')}:00
                </span>
              </div>

              <div className="space-y-3 max-h-72 overflow-y-auto pe-1">
                {activeThread.messages.map((msg) => (
                  <div
                    key={msg.id}
                    className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 space-y-2"
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-bold text-slate-900">
                        {isAr ? msg.senderNameAr : msg.senderNameEn}
                      </span>
                      <span className="inline-flex items-center gap-1 text-[11px] text-slate-500 tabular-nums">
                        {msg.queuedForOfficeHours && (
                          <span className="text-amber-700 font-semibold me-1">
                            {isAr ? 'مجدول للساعات المكتبية' : 'Queued for office hours'}
                          </span>
                        )}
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
                          <button
                            key={att.url}
                            type="button"
                            onClick={() =>
                              handleSignedDownload(att.assetId || 'asset-001', att.filename, att.url)
                            }
                            className="inline-flex items-center gap-1.5 rounded border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                          >
                            <FileTypeIcon category={att.category} />
                            <span>{att.filename}</span>
                            <Download className="h-3 w-3 text-slate-500" aria-hidden="true" />
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              <form onSubmit={handleSend} className="space-y-3 border-t border-slate-100 pt-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-600">
                    <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
                    {isAr ? 'إرفاق ملفات:' : 'Attach files:'}
                  </span>
                  {INITIAL_MEDIA_VAULT_ASSETS.slice(0, 3).map((asset) => {
                    const checked = selectedAttachmentIds.includes(asset.id);
                    return (
                      <button
                        key={asset.id}
                        type="button"
                        onClick={() => handleToggleAttach(asset.id)}
                        className={`rounded border px-2 py-1 text-[11px] font-medium ${
                          checked
                            ? 'border-slate-900 bg-slate-900 text-white'
                            : 'border-slate-200 bg-slate-50 text-slate-700'
                        }`}
                      >
                        {asset.filename}
                      </button>
                    );
                  })}
                  <label className="ms-auto inline-flex items-center gap-1.5 text-[11px] font-semibold text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={isUrgent}
                      onChange={(e) => setIsUrgent(e.target.checked)}
                    />
                    <span>{isAr ? 'رسالة عاجلة (تجاوز الهدوء)' : 'Urgent (override quiet hours)'}</span>
                  </label>
                </div>

                <div className="flex gap-2">
                  <input
                    type="text"
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    placeholder={isAr ? 'اكتب رسالتك للمعلم...' : 'Write a message to the teacher...'}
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

                {statusNote && (
                  <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                    <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{statusNote}</span>
                  </div>
                )}
              </form>
            </>
          )}
        </div>
      </div>

      {/* Shared Class Files with Time-Limited Signed Downloads */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
        <h3 className="text-sm font-bold text-slate-900">
          {isAr
            ? 'الملفات والحزم المشتركة (تنزيل آمن بروابط موقّتة)'
            : 'Shared Class Files & Packets (Time-Limited Signed Downloads)'}
        </h3>
        {signedDownloadBanner && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 font-mono text-[11px] text-emerald-800 break-all">
            {signedDownloadBanner}
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {INITIAL_MEDIA_VAULT_ASSETS.map((asset) => (
            <div
              key={asset.id}
              className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 p-3"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2 text-xs font-semibold text-slate-900 truncate">
                  <FileTypeIcon category={asset.category} />
                  <span className="truncate">{asset.filename}</span>
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  {formatBytesCompact(asset.sizeBytes)} ·{' '}
                  {isAr ? asset.previewSummaryAr : asset.previewSummaryEn}
                </div>
              </div>
              <button
                type="button"
                onClick={() => handleSignedDownload(asset.id, asset.filename, asset.publicUrl)}
                className="shrink-0 inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-800 hover:bg-slate-50"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'تنزيل آمن' : 'Signed Download'}</span>
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
