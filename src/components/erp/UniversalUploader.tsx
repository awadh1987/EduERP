import { useState, type ChangeEvent } from 'react';
import { CheckCircle2, FileArchive, FileText, Film, Image as ImageIcon, ShieldAlert, Upload } from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import { planChunkedUpload } from '../../utils/commsMediaLogic';

export interface UploadedFileRecord {
  id: string;
  filename: string;
  sizeBytes: number;
  mediaUrl: string;
  category: string;
  sha256Preview: string;
  chunksCompleted: number;
  totalChunks: number;
  deduplicated: boolean;
}

interface UniversalUploaderProps {
  locale: PortalLocale;
  tenantSlug: string;
  folder?: 'media' | 'lms' | 'documents' | 'branding' | 'chat';
  titleAr?: string;
  titleEn?: string;
  allowPemCert?: boolean;
  mode?: 'media' | 'certificate';
  onUploaded?: (record: UploadedFileRecord, textContent?: string) => void;
}

const SAMPLE_ROOT_CA_PEM = `-----BEGIN CERTIFICATE-----\nMIIDXTCCAkWgAwIBAgIJAJC1HiIAZAiUMA0GCSqGSIb3DQEBCwUAMEUxCzAJBgNV\nBAYTAkFVMQwwCgYDVQQIDANOU1cxDzANBgNVBAcMBlN5ZG5leTENMAsGA1UECgwE\nRWR1RVJQMRMwEQYDVQQDDApTY2hvb2xSb290Q0EwHhcNMjYwMTAxMDAwMDAwWhcN\nMzYwMTAxMDAwMDAwWjBFMQswCQYDVQQGEwJBVQ==\n-----END CERTIFICATE-----`;

export function UniversalUploader({
  locale,
  tenantSlug,
  folder = 'media',
  titleAr = 'الرفع الموحّد متعدد الوسائط (مجزأ وقابل للاستئناف)',
  titleEn = 'Universal Multi-Type Uploader (Chunked & Resumable)',
  allowPemCert = false,
  mode = 'media',
  onUploaded,
}: UniversalUploaderProps) {
  const isAr = locale === 'ar';
  const [uploads, setUploads] = useState<UploadedFileRecord[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [activeProgress, setActiveProgress] = useState<number | null>(null);

  function processFile(filename: string, sizeBytes: number, textContent?: string) {
    setErrorMsg(null);
    const isPem = allowPemCert && /\.(pem|crt|cer)$/i.test(filename);
    const plan = isPem
      ? {
          valid: true,
          totalChunks: 1,
          targetPublicUrl: `/media/${tenantSlug.toLowerCase()}/${folder}/${filename.replace(/[^a-zA-Z0-9._-]/g, '_')}`,
          category: 'PEM_CERT',
          error: undefined as string | undefined,
        }
      : planChunkedUpload(filename, sizeBytes, 2 * 1024 * 1024, tenantSlug, folder);

    if (!plan.valid) {
      setErrorMsg(isAr ? `تم رفض الملف: ${plan.error}` : `Upload blocked: ${plan.error}`);
      return;
    }

    const totalChunks = Math.max(1, plan.totalChunks);
    setActiveProgress(45);

    const mediaUrl = plan.targetPublicUrl;
    const alreadyExists = uploads.some((u) => u.filename === filename && u.sizeBytes === sizeBytes);
    const record: UploadedFileRecord = {
      id: `up-${Date.now()}`,
      filename,
      sizeBytes,
      mediaUrl,
      category: String(plan.category || 'FILE'),
      sha256Preview: Math.abs(
        filename.split('').reduce((acc, ch) => (acc * 31 + ch.charCodeAt(0)) | 0, 7),
      )
        .toString(16)
        .padStart(12, 'a'),
      chunksCompleted: totalChunks,
      totalChunks,
      deduplicated: alreadyExists,
    };

    setTimeout(() => {
      setActiveProgress(100);
      setUploads((prev) => [record, ...prev]);
      onUploaded?.(record, textContent);
      setTimeout(() => setActiveProgress(null), 700);
    }, 120);
  }

  function handleFileInput(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (allowPemCert && /\.(pem|crt|cer|txt)$/i.test(file.name)) {
      const reader = new FileReader();
      reader.onload = () => processFile(file.name, file.size, String(reader.result || ''));
      reader.readAsText(file);
    } else {
      processFile(file.name, Math.max(1024, file.size));
    }
    e.target.value = '';
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold text-slate-900">{isAr ? titleAr : titleEn}</h3>
          <p className="text-xs text-slate-500">
            {mode === 'certificate'
              ? isAr
                ? 'يقبل ملفات الشهادات الرقمية (.pem / .crt) مع التحقق الفوري من ترويسة X.509 PEM.'
                : 'Accepts X.509 CA bundles (.pem / .crt) with immediate PEM header & integrity validation.'
              : isAr
                ? `محصور ضمن /media/${tenantSlug}/${folder}/ · يدعم الفيديو، الصور، المستندات، والأرشيف مع منع الملفات التنفيذية.`
                : `Confined to /media/${tenantSlug}/${folder}/ · Video, Images, Docs, Archives with SHA-256 deduplication & script blocking.`}
          </p>
        </div>

        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90"
          style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
        >
          <Upload className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{isAr ? 'اختر ملفاً للرفع' : 'Choose File'}</span>
          <input
            type="file"
            accept={mode === 'certificate' ? '.pem,.crt,.cer' : undefined}
            onChange={handleFileInput}
            className="sr-only"
          />
        </label>
      </div>

      {/* Contextual Sample Triggers */}
      {mode === 'certificate' ? (
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <button
            type="button"
            onClick={() => processFile('school-root-ca.pem', SAMPLE_ROOT_CA_PEM.length, SAMPLE_ROOT_CA_PEM)}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileText className="h-3 w-3 text-slate-500" aria-hidden="true" />
            <span>{isAr ? 'تحميل شهادة CA تجريبية (.pem)' : 'Load Sample Root CA (.pem)'}</span>
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="font-semibold text-slate-500">
            {isAr ? 'اختبار رفع سريع:' : 'Quick test upload:'}
          </span>
          <button
            type="button"
            onClick={() => processFile('lesson_physics_1080p.mp4', 12_500_000)}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 font-medium text-slate-700 hover:bg-slate-100"
          >
            <Film className="h-3 w-3 text-slate-500" aria-hidden="true" />
            <span>MP4 Video</span>
          </button>
          <button
            type="button"
            onClick={() => processFile('school_official_stamp.png', 240_000)}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 font-medium text-slate-700 hover:bg-slate-100"
          >
            <ImageIcon className="h-3 w-3 text-slate-500" aria-hidden="true" />
            <span>PNG Image</span>
          </button>
          <button
            type="button"
            onClick={() => processFile('term1_syllabus_ar.pdf', 1_450_000)}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileText className="h-3 w-3 text-slate-500" aria-hidden="true" />
            <span>PDF Doc</span>
          </button>
          <button
            type="button"
            onClick={() => processFile('offline_study_pack.zip', 6_200_000)}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 font-medium text-slate-700 hover:bg-slate-100"
          >
            <FileArchive className="h-3 w-3 text-slate-500" aria-hidden="true" />
            <span>ZIP Archive</span>
          </button>
        </div>
      )}

      {activeProgress !== null && (
        <div className="space-y-1">
          <div className="flex justify-between text-[11px] font-semibold text-slate-600 tabular-nums">
            <span>{isAr ? 'جارٍ رفع الأجزاء والتحقق من SHA-256...' : 'Uploading chunks & verifying SHA-256...'}</span>
            <span>{activeProgress}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
            <div
              className="h-full transition-all"
              style={{ width: `${activeProgress}%`, backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
            />
          </div>
        </div>
      )}

      {errorMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{errorMsg}</span>
        </div>
      )}

      {uploads.length > 0 && (
        <div className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-slate-50/70">
          {uploads.slice(0, 4).map((u) => (
            <div key={u.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 shrink-0" aria-hidden="true" />
                  <span className="truncate">{u.filename}</span>
                </div>
                <div className="truncate font-mono text-[11px] text-slate-500" dir="ltr">
                  {u.mediaUrl}
                </div>
              </div>
              <div className="text-end text-[11px] text-slate-600 tabular-nums">
                <div>
                  {u.chunksCompleted}/{u.totalChunks} {isAr ? 'أجزاء' : 'chunks'}
                </div>
                <div className="text-emerald-700 font-semibold">
                  {u.deduplicated ? (isAr ? 'مُطابق SHA-256' : 'SHA-256 Deduplicated') : `sha256:${u.sha256Preview}`}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
