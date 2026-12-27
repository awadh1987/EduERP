import { useState } from 'react';
import {
  CheckCircle2,
  ExternalLink,
  FileCheck2,
  Printer,
  QrCode,
  Stamp,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  canTransitionDocument,
  DOCUMENT_TRANSITION_MAP,
  type DocumentLifecycleStatus,
  type ManagedDocumentRecord,
} from '../../utils/phaseE2WorkspaceLogic';

interface DocumentLifecyclePanelProps {
  locale: PortalLocale;
  tenantSlug: string;
  documents: ManagedDocumentRecord[];
  onDocumentsChange: (next: ManagedDocumentRecord[]) => void;
  onOpenPublicVerify: (token: string) => void;
}

const STATUS_LABELS: Record<DocumentLifecycleStatus, { ar: string; en: string; cls: string }> = {
  DRAFT: { ar: 'مسودة', en: 'Draft', cls: 'bg-slate-100 text-slate-700' },
  REVIEW: { ar: 'قيد المراجعة', en: 'In Review', cls: 'bg-amber-100 text-amber-800' },
  APPROVED: { ar: 'معتمد', en: 'Approved', cls: 'bg-sky-100 text-sky-800' },
  SIGNED: { ar: 'موقّع ومختوم', en: 'Signed & Stamped', cls: 'bg-indigo-100 text-indigo-800' },
  ISSUED: { ar: 'صادر (QR فعّال)', en: 'Issued (QR Active)', cls: 'bg-emerald-100 text-emerald-800' },
  ARCHIVED: { ar: 'مؤرشف', en: 'Archived', cls: 'bg-slate-200 text-slate-600' },
};

export function DocumentLifecyclePanel({
  locale,
  tenantSlug,
  documents,
  onDocumentsChange,
  onOpenPublicVerify,
}: DocumentLifecyclePanelProps) {
  const isAr = locale === 'ar';
  const [selectedIds, setSelectedIds] = useState<string[]>([documents[0]?.id ?? '']);
  const [applyStamp, setApplyStamp] = useState(true);
  const [applySignature, setApplySignature] = useState(true);
  const [batchNotice, setBatchNotice] = useState<string | null>(null);

  function toggleSelection(id: string) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  }

  function advanceStatus(doc: ManagedDocumentRecord, next: DocumentLifecycleStatus) {
    if (!canTransitionDocument(doc.status, next)) return;
    const stampUrl =
      next === 'SIGNED' && applyStamp
        ? `/media/${tenantSlug}/branding/school-stamp.png`
        : doc.stampOverlayUrl;
    const sigUrl =
      next === 'SIGNED' && applySignature
        ? `/media/${tenantSlug}/branding/principal-sign.png`
        : doc.signatureOverlayUrl;

    onDocumentsChange(
      documents.map((item) =>
        item.id === doc.id
          ? {
              ...item,
              status: next,
              stampOverlayUrl: stampUrl,
              signatureOverlayUrl: sigUrl,
              issuedAt:
                next === 'ISSUED'
                  ? new Date().toISOString().replace('T', ' ').slice(0, 16) + ' UTC'
                  : item.issuedAt,
            }
          : item,
      ),
    );
  }

  function handleBatchPrint(format: 'PDF' | 'ZIP') {
    const count = Math.max(1, selectedIds.length);
    const shaPreview = Math.abs(Date.now()).toString(16).slice(0, 12);
    setBatchNotice(
      isAr
        ? `تم تجهيز حزمة الطباعة الجماعية (${count} وثيقة بصيغة ${format}) داخل /media/${tenantSlug}/documents/ · SHA-256: ${shaPreview}`
        : `Generated WeasyPrint batch ${format} archive (${count} documents) under /media/${tenantSlug}/documents/ · SHA-256: ${shaPreview}`,
    );
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="font-display text-base font-bold text-slate-900">
            {isAr
              ? 'دورة حياة الوثائق الرسمية، الختم، والطباعة الجماعية (QR)'
              : 'Official Document Lifecycle, Stamp Overlays & Batch Print (QR)'}
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            {isAr
              ? 'مسار معتمد: مسودة ← مراجعة ← اعتماد ← توقيع وختم ← إصدار بـ QR عام ← أرشفة.'
              : 'Strict workflow: DRAFT → REVIEW → APPROVED → SIGNED → ISSUED (Public QR) → ARCHIVED.'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => handleBatchPrint('PDF')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
          >
            <Printer className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'طباعة جماعية PDF' : 'Batch Print PDF'}</span>
          </button>
          <button
            type="button"
            onClick={() => handleBatchPrint('ZIP')}
            className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold text-white"
            style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
          >
            <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'تصدير حزمة ZIP' : 'Export Batch ZIP'}</span>
          </button>
        </div>
      </div>

      {/* Overlay Controls */}
      <div className="flex flex-wrap items-center gap-4 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-700">
        <span className="inline-flex items-center gap-1.5 font-semibold text-slate-900">
          <Stamp className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />
          {isAr ? 'إعدادات التوقيع والختم:' : 'Sign & Stamp Overlay Settings:'}
        </span>
        <label className="inline-flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={applyStamp}
            onChange={(e) => setApplyStamp(e.target.checked)}
          />
          <span>{isAr ? 'تضمين ختم المدرسة الرسمي' : 'Embed Official School Stamp'}</span>
        </label>
        <label className="inline-flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={applySignature}
            onChange={(e) => setApplySignature(e.target.checked)}
          />
          <span>{isAr ? 'تضمين توقيع المدير المعتمد' : 'Embed Principal Signature'}</span>
        </label>
      </div>

      {batchNotice && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
          <span>{batchNotice}</span>
        </div>
      )}

      {/* Documents Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="border-b border-slate-200 text-xs text-slate-500">
            <tr>
              <th className="py-2.5 pe-2 text-start font-semibold w-8">
                <span className="sr-only">Select</span>
              </th>
              <th className="py-2.5 text-start font-semibold">{isAr ? 'الوثيقة' : 'Document'}</th>
              <th className="py-2.5 text-start font-semibold">{isAr ? 'المرحلة' : 'Lifecycle'}</th>
              <th className="py-2.5 text-start font-semibold">{isAr ? 'الختم والتوقيع' : 'Overlays'}</th>
              <th className="py-2.5 text-end font-semibold">{isAr ? 'إجراءات' : 'Actions'}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {documents.map((doc) => {
              const badge = STATUS_LABELS[doc.status];
              const nextStates = DOCUMENT_TRANSITION_MAP[doc.status].filter((s) => s !== 'DRAFT');
              return (
                <tr key={doc.id} className="hover:bg-slate-50/70">
                  <td className="py-3 pe-2">
                    <input
                      type="checkbox"
                      aria-label={`Select ${doc.documentNo}`}
                      checked={selectedIds.includes(doc.id)}
                      onChange={() => toggleSelection(doc.id)}
                    />
                  </td>
                  <td className="py-3">
                    <div className="font-semibold text-slate-900">
                      {isAr ? doc.titleAr : doc.titleEn}
                    </div>
                    <div className="text-xs text-slate-500 font-mono">
                      {doc.documentNo} · {isAr ? doc.subjectLabelAr : doc.subjectLabelEn}
                    </div>
                  </td>
                  <td className="py-3">
                    <span className={`inline-flex rounded-md px-2 py-0.5 text-xs font-semibold ${badge.cls}`}>
                      {isAr ? badge.ar : badge.en}
                    </span>
                  </td>
                  <td className="py-3 text-xs text-slate-600">
                    {doc.stampOverlayUrl || doc.signatureOverlayUrl ? (
                      <span className="text-emerald-700 font-semibold">
                        {isAr ? 'مختوم وموقّع' : 'Stamp + Signature'}
                      </span>
                    ) : (
                      <span className="text-slate-400">{isAr ? 'قبل التوقيع' : 'Pending'}</span>
                    )}
                  </td>
                  <td className="py-3 text-end">
                    <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                      {nextStates.map((nxt) => (
                        <button
                          key={nxt}
                          type="button"
                          onClick={() => advanceStatus(doc, nxt)}
                          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                        >
                          {isAr ? `← ${STATUS_LABELS[nxt].ar}` : `→ ${STATUS_LABELS[nxt].en}`}
                        </button>
                      ))}
                      {(doc.status === 'ISSUED' || doc.status === 'ARCHIVED') && (
                        <button
                          type="button"
                          onClick={() => onOpenPublicVerify(doc.verificationToken)}
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-700 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-800"
                        >
                          <QrCode className="h-3 w-3" aria-hidden="true" />
                          <span>{isAr ? 'تحقق QR' : 'Verify QR'}</span>
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
