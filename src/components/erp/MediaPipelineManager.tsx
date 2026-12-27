import { useState } from 'react';
import {
  CheckCircle2,
  Copy,
  FileArchive,
  FileAudio,
  FileText,
  Film,
  Image as ImageIcon,
  Link2,
  ShieldAlert,
  UploadCloud,
} from 'lucide-react';
import type { PortalLocale, SchoolBrandPreset } from '../../utils/frontendPortalsLogic';
import {
  INITIAL_MEDIA_VAULT_ASSETS,
  buildSignedDownloadUrl,
  detectSha256Duplicate,
  formatBytesCompact,
  planChunkedUpload,
  sha256Hex,
  type MediaVaultAsset,
} from '../../utils/commsMediaLogic';

interface MediaPipelineManagerProps {
  locale: PortalLocale;
  brand: SchoolBrandPreset;
  galleryImages: Array<{ src: string; titleAr: string; titleEn: string }>;
}

const UPLOAD_PRESETS = [
  {
    id: 'video',
    filename: 'physics-optics-lecture-hd.mp4',
    sizeBytes: 36 * 1024 * 1024,
    folder: 'lms',
    labelAr: 'فيديو محاضرة MP4 (36 MB — رفع مجزّأ)',
    labelEn: 'HD Lecture Video MP4 (36 MB — Chunked)',
  },
  {
    id: 'zip',
    filename: 'grade8-midterm-worksheets.zip',
    sizeBytes: 14 * 1024 * 1024,
    folder: 'packets',
    labelAr: 'حزمة أوراق عمل ZIP (14 MB — رفع مجزّأ)',
    labelEn: 'Worksheet Bundle ZIP (14 MB — Chunked)',
  },
  {
    id: 'dup',
    filename: 'copy-of-grade6-algebra-walkthrough.mp4',
    sizeBytes: 48_400_000,
    folder: 'lms',
    forcedSha256: INITIAL_MEDIA_VAULT_ASSETS[0].sha256,
    labelAr: 'اختبار منع التكرار SHA-256 (ملف مطابق)',
    labelEn: 'Test SHA-256 Deduplication (Matching Hash)',
  },
  {
    id: 'blocked',
    filename: 'malicious-script.php',
    sizeBytes: 24_000,
    folder: 'general',
    labelAr: 'اختبار حظر الملفات التنفيذية (.php)',
    labelEn: 'Test Script Extension Block (.php)',
  },
];

function AssetIcon({ category }: { category: string }) {
  if (category === 'VIDEO') return <Film className="h-4 w-4 text-slate-600" aria-hidden="true" />;
  if (category === 'AUDIO') return <FileAudio className="h-4 w-4 text-slate-600" aria-hidden="true" />;
  if (category === 'ARCHIVE') return <FileArchive className="h-4 w-4 text-slate-600" aria-hidden="true" />;
  if (category === 'IMAGE') return <ImageIcon className="h-4 w-4 text-slate-600" aria-hidden="true" />;
  return <FileText className="h-4 w-4 text-slate-600" aria-hidden="true" />;
}

export function MediaPipelineManager({
  locale,
  brand,
  galleryImages,
}: MediaPipelineManagerProps) {
  const isAr = locale === 'ar';
  const tenantSlug = brand.slug || 'future-academy-ye';

  const [assets, setAssets] = useState<MediaVaultAsset[]>(INITIAL_MEDIA_VAULT_ASSETS);
  const [selectedPresetId, setSelectedPresetId] = useState<string>('video');
  const [uploadProgressPct, setUploadProgressPct] = useState<number>(0);
  const [uploadChunksLabel, setUploadChunksLabel] = useState<string | null>(null);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [signedUrlByAsset, setSignedUrlByAsset] = useState<Record<string, { url: string; expires: number }>>({});

  const runChunkedUpload = () => {
    setUploadError(null);
    setUploadNotice(null);
    const preset = UPLOAD_PRESETS.find((p) => p.id === selectedPresetId) ?? UPLOAD_PRESETS[0];
    const plan = planChunkedUpload(preset.filename, preset.sizeBytes, 4 * 1024 * 1024, tenantSlug, preset.folder);
    if (!plan.valid) {
      setUploadProgressPct(0);
      setUploadChunksLabel(null);
      setUploadError(
        isAr
          ? `تم رفض الملف بواسطة مرشح الأمان: ${plan.error}`
          : `Upload rejected by media security allowlist: ${plan.error}`,
      );
      return;
    }

    const digest = preset.forcedSha256 ?? sha256Hex(`${tenantSlug}:${preset.filename}:${Date.now()}`);
    const existing = detectSha256Duplicate(assets, digest);

    if (existing) {
      setUploadProgressPct(100);
      setUploadChunksLabel(isAr ? 'تطابق فوري SHA-256 (0 بايت إضافي)' : 'Instant SHA-256 Dedup Hit (0 extra bytes)');
      setAssets((prev) =>
        prev.map((a) => (a.id === existing.id ? { ...a, dedupHitCount: a.dedupHitCount + 1 } : a)),
      );
      setUploadNotice(
        isAr
          ? `تمت مطابقة البصمة الرقمية SHA-256 مع الملف الموجود (${existing.filename}) وتوفير ${formatBytesCompact(existing.sizeBytes)} من مساحة المدرسة.`
          : `SHA-256 deduplication hit matched existing asset (${existing.filename}), saving ${formatBytesCompact(existing.sizeBytes)} of tenant storage.`,
      );
      return;
    }

    setUploadProgressPct(100);
    setUploadChunksLabel(
      isAr
        ? `اكتمل تجميع ${plan.totalChunks} أجزاء (${formatBytesCompact(plan.chunkSizeBytes)}/جزء)`
        : `Assembled ${plan.totalChunks} chunks (${formatBytesCompact(plan.chunkSizeBytes)}/chunk)`,
    );

    const newAsset: MediaVaultAsset = {
      id: `asset-${String(Date.now()).slice(-4)}`,
      folder: preset.folder,
      filename: plan.filename,
      publicUrl: plan.targetPublicUrl,
      mimeType: plan.mimeType ?? 'application/octet-stream',
      category: plan.category ?? 'DOCUMENT',
      sizeBytes: preset.sizeBytes,
      sha256: digest,
      dedupHitCount: 0,
      previewSummaryAr:
        plan.category === 'VIDEO'
          ? 'فيديو MP4 · جاهز للبث والتنزيل الموقّع'
          : 'أرشيف ZIP · تم التحقق من السلامة والبصمة',
      previewSummaryEn:
        plan.category === 'VIDEO'
          ? 'MP4 Video · Verified & ready for signed delivery'
          : 'ZIP Archive · Integrity verified via SHA-256',
      uploadedAt: new Date().toISOString().slice(0, 10),
    };
    setAssets((prev) => [newAsset, ...prev]);
    setUploadNotice(
      isAr
        ? `تم رفع الملف بنجاح داخل مسار المدرسة المعزول ${plan.targetPublicUrl}`
        : `Chunked upload finalized inside tenant-confined path ${plan.targetPublicUrl}`,
    );
  };

  const handleGenerateSignedLink = (asset: MediaVaultAsset) => {
    const signed = buildSignedDownloadUrl(
      tenantSlug,
      asset.id,
      asset.publicUrl.replace('/media/future-academy-ye/', `/media/${tenantSlug}/`),
      'preview_media_signing_key_2026',
      300,
    );
    setSignedUrlByAsset((prev) => ({ ...prev, [asset.id]: { url: signed.url, expires: signed.expires } }));
  };

  return (
    <div className="space-y-6">
      {/* Chunked Upload & SHA-256 Dedup Pipeline */}
      <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="font-display text-base font-bold text-slate-900">
              {isAr
                ? 'محرك الوسائط متعدد الأنواع والرفع المجزّأ'
                : 'Multi-Type Media Pipeline & Resumable Chunked Upload'}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {isAr
                ? 'رفع مجزّأ للفيديوهات وحزم ZIP مع منع تكرار SHA-256، حظر الملفات النصية التنفيذية، وروابط تنزيل موقّتة داخل /media/ للمدرسة.'
                : 'Chunked uploads for large videos & ZIP archives, SHA-256 deduplication, strict script-extension blocking, and time-limited signed downloads confined to /media/.'}
            </p>
          </div>
          <span className="text-[11px] font-mono text-slate-500">
            /media/{tenantSlug}/
          </span>
        </div>

        <div className="grid gap-3 md:grid-cols-3">
          <div className="md:col-span-2">
            <label className="block text-xs font-semibold text-slate-700 mb-1.5">
              {isAr ? 'اختر ملفاً أو اختبار أمان للرفع المجزّأ' : 'Select Upload Payload or Security Check'}
            </label>
            <select
              value={selectedPresetId}
              onChange={(e) => setSelectedPresetId(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
            >
              {UPLOAD_PRESETS.map((p) => (
                <option key={p.id} value={p.id}>
                  {isAr ? p.labelAr : p.labelEn}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-end">
            <button
              type="button"
              onClick={runChunkedUpload}
              className="w-full inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold text-white"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <UploadCloud className="h-4 w-4" aria-hidden="true" />
              <span>{isAr ? 'بدء الرفع المجزّأ والتحقق' : 'Start Chunked Upload'}</span>
            </button>
          </div>
        </div>

        {uploadProgressPct > 0 && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[11px] text-slate-600">
              <span>{uploadChunksLabel}</span>
              <span className="font-semibold tabular-nums">{uploadProgressPct}%</span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
              <div
                className="h-full rounded-full transition-all"
                style={{ width: `${uploadProgressPct}%`, backgroundColor: 'var(--brand-primary)' }}
              />
            </div>
          </div>
        )}

        {uploadError && (
          <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
            <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{uploadError}</span>
          </div>
        )}
        {uploadNotice && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{uploadNotice}</span>
          </div>
        )}

        {/* Vault Assets Table */}
        <div className="overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
              <tr>
                <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الملف' : 'Asset'}</th>
                <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'المعاينة والنوع' : 'Preview & Type'}</th>
                <th className="px-4 py-2.5 text-start font-semibold">SHA-256 / Dedup</th>
                <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'تنزيل موقّع' : 'Signed Download'}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {assets.map((asset) => {
                const signed = signedUrlByAsset[asset.id];
                return (
                  <tr key={asset.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <AssetIcon category={asset.category} />
                        <div>
                          <div className="font-semibold text-slate-900">{asset.filename}</div>
                          <div className="font-mono text-[11px] text-slate-400">
                            {formatBytesCompact(asset.sizeBytes)} · /{asset.folder}/
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      <div className="font-semibold text-slate-800">{asset.category}</div>
                      <div className="text-[11px] text-slate-500">
                        {isAr ? asset.previewSummaryAr : asset.previewSummaryEn}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-mono text-[11px] text-slate-600">
                        {asset.sha256.slice(0, 14)}…
                      </div>
                      <div className="text-[11px] text-emerald-700 tabular-nums">
                        {isAr
                          ? `منع تكرار: ${asset.dedupHitCount}x`
                          : `Dedup hits: ${asset.dedupHitCount}x`}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-end">
                      <button
                        type="button"
                        onClick={() => handleGenerateSignedLink(asset)}
                        className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-800 hover:bg-slate-50"
                      >
                        <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{isAr ? 'رابط موقّت (5 د)' : 'Signed Link (5m)'}</span>
                      </button>
                      {signed && (
                        <div className="mt-1.5 flex items-center justify-end gap-1 font-mono text-[10px] text-emerald-700">
                          <Copy className="h-3 w-3 shrink-0" aria-hidden="true" />
                          <span className="truncate max-w-[200px]">{signed.url}</span>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Preserved Campus Gallery */}
      <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <h3 className="font-display text-base font-bold text-slate-900">
          {isAr ? 'مكتبة الصور والوسائط المدرسية' : 'School Media & Campus Gallery'}
        </h3>
        <div className="grid gap-4 sm:grid-cols-3">
          {galleryImages.map((media) => (
            <div key={media.titleEn} className="overflow-hidden rounded-xl border border-slate-200">
              <img
                src={media.src}
                alt={isAr ? media.titleAr : media.titleEn}
                referrerPolicy="no-referrer"
                className="aspect-[4/3] w-full object-cover"
              />
              <div className="p-3 text-xs font-semibold text-slate-800">
                {isAr ? media.titleAr : media.titleEn}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
