import { ArrowLeft, CheckCircle2, Globe, ShieldAlert, ShieldCheck } from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  resolvePublicVerificationToken,
  type ManagedDocumentRecord,
} from '../../utils/phaseE2WorkspaceLogic';
import { ThemeSwitcher } from './ThemeEngineContext';

interface PublicDocumentVerifyViewProps {
  token: string;
  locale: PortalLocale;
  onToggleLocale: () => void;
  documents: ManagedDocumentRecord[];
  onBack: () => void;
}

export function PublicDocumentVerifyView({
  token,
  locale,
  onToggleLocale,
  documents,
  onBack,
}: PublicDocumentVerifyViewProps) {
  const isAr = locale === 'ar';
  const result = resolvePublicVerificationToken(token, documents);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-16 max-w-3xl items-center justify-between px-4 sm:px-6">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 hover:text-slate-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'العودة إلى المنصة' : 'Back to Platform'}</span>
          </button>
          <div className="flex items-center gap-2">
            <ThemeSwitcher locale={locale} compact />
            <button
              type="button"
              onClick={onToggleLocale}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100"
            >
              <Globe className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'English' : 'العربية'}</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-2xl px-4 py-12 sm:px-6">
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm space-y-6">
          {result.valid && result.record ? (
            <>
              <div className="flex items-start gap-4">
                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-emerald-100 text-emerald-700">
                  <ShieldCheck className="h-6 w-6" aria-hidden="true" />
                </div>
                <div>
                  <div className="inline-flex items-center gap-1.5 rounded-md bg-emerald-50 px-2.5 py-0.5 text-xs font-bold text-emerald-800">
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{isAr ? 'وثيقة رسمية موثّقة وسارية' : 'Verified Official Document'}</span>
                  </div>
                  <h1 className="mt-2 font-display text-xl font-bold text-slate-900">
                    {isAr ? result.record.titleAr : result.record.titleEn}
                  </h1>
                  <p className="mt-1 text-sm text-slate-600">
                    {isAr ? result.record.schoolNameAr : result.record.schoolNameEn}
                  </p>
                </div>
              </div>

              <dl className="grid gap-4 border-t border-slate-100 pt-5 sm:grid-cols-2 text-sm">
                <div>
                  <dt className="text-xs font-semibold text-slate-500">
                    {isAr ? 'رقم الوثيقة' : 'Document Number'}
                  </dt>
                  <dd className="mt-1 font-mono font-bold text-slate-900">
                    {result.record.documentNo}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold text-slate-500">
                    {isAr ? 'نوع الوثيقة' : 'Document Type'}
                  </dt>
                  <dd className="mt-1 font-semibold text-slate-900">{result.record.docType}</dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold text-slate-500">
                    {isAr ? 'تاريخ الإصدار' : 'Issued Timestamp'}
                  </dt>
                  <dd className="mt-1 font-mono text-slate-800">
                    {result.record.issuedAt || '—'}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold text-slate-500">
                    {isAr ? 'بصمة التوقيع الرقمي (SHA-256)' : 'Cryptographic Digest (SHA-256)'}
                  </dt>
                  <dd className="mt-1 font-mono text-slate-800">
                    {result.record.pdfSha256Prefix}…
                  </dd>
                </div>
                <div className="sm:col-span-2">
                  <dt className="text-xs font-semibold text-slate-500">
                    {isAr ? 'رمز التحقق العام (QR Token)' : 'Public QR Verification Token'}
                  </dt>
                  <dd className="mt-1 break-all rounded-lg bg-slate-50 px-3 py-2 font-mono text-xs text-slate-700">
                    {result.record.verificationToken}
                  </dd>
                </div>
              </dl>

              <p className="border-t border-slate-100 pt-4 text-xs text-slate-500">
                {isAr
                  ? 'حماية الخصوصية: تعرض صفحة التحقق العامة بيانات الأصالة الرسمية فقط دون كشف البيانات الشخصية الحساسة.'
                  : 'Privacy safeguard: Public QR verification exposes minimal authenticity metadata only—no sensitive student or financial PII.'}
              </p>
            </>
          ) : (
            <div className="flex items-start gap-4">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-rose-100 text-rose-700">
                <ShieldAlert className="h-6 w-6" aria-hidden="true" />
              </div>
              <div className="space-y-2">
                <h1 className="font-display text-xl font-bold text-slate-900">
                  {isAr ? 'تعذّر التحقق من صحة الوثيقة' : 'Document Verification Failed'}
                </h1>
                <p className="text-sm text-slate-600">
                  {result.reason === 'NOT_ISSUED_YET'
                    ? isAr
                      ? 'هذه الوثيقة لا تزال قيد المراجعة ولم تصل بعد إلى مرحلة الإصدار الرسمي.'
                      : 'This document is still in workflow review and has not been officially issued yet.'
                    : isAr
                      ? 'رمز التحقق (QR) غير معروف أو تم العبث به.'
                      : 'The supplied QR verification token was not found or may have been altered.'}
                </p>
                <div className="rounded-lg bg-slate-50 px-3 py-2 font-mono text-xs text-slate-600">
                  {token}
                </div>
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
