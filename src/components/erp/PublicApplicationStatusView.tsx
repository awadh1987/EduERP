import { useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  Globe,
  Lock,
  QrCode,
  Search,
  ShieldCheck,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import type { PublicApplicationStatusView } from '../../utils/phaseE4CampusLifeLogic';

interface PublicApplicationStatusViewProps {
  token: string;
  locale: PortalLocale;
  onToggleLocale: () => void;
  statuses: PublicApplicationStatusView[];
  onBack: () => void;
}

const STATUS_LABELS: Record<
  PublicApplicationStatusView['status'],
  { en: string; ar: string; colorClass: string }
> = {
  APPLIED: { en: 'Application Submitted — Under Review', ar: 'تم استلام الطلب — قيد المراجعة', colorClass: 'text-sky-700' },
  WAITLISTED: { en: 'Waitlisted — Seat Priority Queue', ar: 'قائمة الانتظار — حسب أولوية المقاعد', colorClass: 'text-amber-700' },
  INTERVIEW_SCHEDULED: { en: 'Entrance Interview / Assessment Scheduled', ar: 'تم تحديد موعد مقابلة واختبار القبول', colorClass: 'text-indigo-700' },
  ACCEPTED: { en: 'Accepted — Ready for Final Enrollment', ar: 'مقبول — جاهز لاستكمال القيد النهائي', colorClass: 'text-emerald-700' },
  ENROLLED: { en: 'Enrolled — Active Student Record', ar: 'مقيد رسمياً في النظام', colorClass: 'text-emerald-800' },
  REJECTED: { en: 'Application Closed', ar: 'تم إغلاق الطلب', colorClass: 'text-rose-700' },
};

export function PublicApplicationStatusView({
  token,
  locale,
  onToggleLocale,
  statuses,
  onBack,
}: PublicApplicationStatusViewProps) {
  const isAr = locale === 'ar';
  const [lookupInput, setLookupInput] = useState(token);
  const cleaned = lookupInput.trim();
  const match = statuses.find(
    (s) => s.trackingToken.toLowerCase() === cleaned.toLowerCase() || s.referenceNo.toLowerCase() === cleaned.toLowerCase(),
  );
  const BackIcon = isAr ? ArrowRight : ArrowLeft;

  return (
    <div className="min-h-screen bg-[#FAF9F6] text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-16 max-w-3xl items-center justify-between px-4 sm:px-6">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-2 text-sm font-semibold text-slate-700 hover:text-slate-900 whitespace-nowrap"
          >
            <BackIcon className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'العودة للبوابة' : 'Back to Portal'}</span>
          </button>
          <button
            type="button"
            onClick={onToggleLocale}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 whitespace-nowrap"
          >
            <Globe className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'English' : 'العربية'}</span>
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-4 py-10 sm:px-6 space-y-6">
        <section className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-8 space-y-6">
          <div className="flex items-start justify-between gap-4 border-b border-slate-200 pb-5">
            <div className="space-y-1">
              <p className="font-mono text-xs font-semibold text-slate-500">
                /apply/status/[token]
              </p>
              <h1 className="font-display text-2xl font-bold text-slate-900">
                {isAr ? 'تتبع حالة طلب الالتحاق عبر QR' : 'Public Application Status Tracker (QR)'}
              </h1>
              <p className="text-xs text-slate-600">
                {isAr
                  ? 'تعرض هذه الصفحة حالة مسار القبول فقط دون أي بيانات شخصية أو هوية أو معلومات طبية (Zero PII).'
                  : 'Displays admissions workflow status metadata only — strictly zero personal, guardian, or medical PII exposed.'}
              </p>
            </div>
            <QrCode className="h-10 w-10 shrink-0 text-slate-700" aria-hidden="true" />
          </div>

          {/* Search / Switch Token */}
          <div className="space-y-2">
            <label htmlFor="qr-status-lookup" className="block text-xs font-semibold text-slate-700">
              {isAr ? 'أدخل رمز التتبع أو الرقم المرجعي' : 'Enter QR Tracking Token or Reference Code'}
            </label>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute top-2.5 start-3 h-4 w-4 text-slate-400" aria-hidden="true" />
                <input
                  id="qr-status-lookup"
                  type="text"
                  dir="ltr"
                  value={lookupInput}
                  onChange={(e) => setLookupInput(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 py-2 ps-9 pe-3 font-mono text-xs text-slate-900 focus:border-slate-900 focus:outline-none"
                />
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
              <span>{isAr ? 'رموز جاهزة للفحص:' : 'Sample tokens:'}</span>
              {statuses.slice(0, 3).map((item) => (
                <button
                  key={item.trackingToken}
                  type="button"
                  onClick={() => setLookupInput(item.trackingToken)}
                  className="font-mono font-semibold text-slate-700 underline-offset-2 hover:underline"
                >
                  {item.referenceNo} ({item.status})
                </button>
              ))}
            </div>
          </div>

          {match ? (
            <div className="space-y-5 rounded-xl border border-slate-200 bg-slate-50 p-6">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-4">
                <div>
                  <div className="text-xs text-slate-500">
                    {isAr ? match.schoolNameAr : match.schoolNameEn}
                  </div>
                  <div className={`mt-1 text-base font-bold ${STATUS_LABELS[match.status].colorClass}`}>
                    {isAr ? STATUS_LABELS[match.status].ar : STATUS_LABELS[match.status].en}
                  </div>
                </div>
                <span className="font-mono text-xs font-bold text-slate-700">
                  {match.referenceNo}
                </span>
              </div>

              <dl className="grid gap-4 sm:grid-cols-3 text-xs">
                <div>
                  <dt className="text-slate-500">{isAr ? 'الفرع' : 'Campus'}</dt>
                  <dd className="mt-1 font-mono font-semibold text-slate-900">{match.campusCode}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">{isAr ? 'الصف / البرنامج' : 'Target Grade'}</dt>
                  <dd className="mt-1 font-mono font-semibold text-slate-900">{match.gradeCode}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">{isAr ? 'القطاع' : 'Sector'}</dt>
                  <dd className="mt-1 font-semibold text-slate-900">{match.sector}</dd>
                </div>

                {match.waitlistPosition !== null && (
                  <div>
                    <dt className="text-slate-500">{isAr ? 'الترتيب في قائمة الانتظار' : 'Waitlist Position'}</dt>
                    <dd className="mt-1 font-mono font-bold text-amber-700 tabular-nums">
                      #{match.waitlistPosition}
                    </dd>
                  </div>
                )}

                {match.interviewScheduledAt && (
                  <div className="sm:col-span-2">
                    <dt className="text-slate-500 inline-flex items-center gap-1">
                      <CalendarClock className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'موعد المقابلة والاختبار' : 'Scheduled Entrance Interview'}</span>
                    </dt>
                    <dd className="mt-1 font-mono font-semibold text-indigo-800">
                      {match.interviewScheduledAt}
                    </dd>
                  </div>
                )}

                <div>
                  <dt className="text-slate-500">
                    {match.sector === 'PUBLIC'
                      ? isAr
                        ? 'التحقق من النطاق الجغرافي'
                        : 'Catchment Zoning'
                      : isAr
                        ? 'حالة عربون حجز المقعد'
                        : 'Seat Reservation Deposit'}
                  </dt>
                  <dd className="mt-1 font-semibold text-slate-900">
                    {match.sector === 'PUBLIC'
                      ? match.publicZoningVerified
                        ? isAr
                          ? 'مطابق للنطاق الوزاري'
                          : 'Verified Catchment'
                        : isAr
                          ? 'بانتظار التحقق'
                          : 'Pending Verification'
                      : match.seatDepositStatus}
                  </dd>
                </div>

                <div>
                  <dt className="text-slate-500">{isAr ? 'آخر تحديث' : 'Last Updated'}</dt>
                  <dd className="mt-1 font-mono text-slate-700 tabular-nums">{match.updatedAt}</dd>
                </div>
              </dl>

              <div className="flex items-center gap-2 border-t border-slate-200 pt-3 text-xs text-emerald-800">
                <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>
                  {isAr
                    ? 'حماية الخصوصية مفعلة: لا تُعرض أسماء الطلاب أو أرقام هواتف أولياء الأمور أو السجلات الطبية على هذا الرابط العام.'
                    : 'Privacy Guard Active: Student names, guardian phone numbers, and medical records are strictly excluded from this public token.'}
                </span>
              </div>
            </div>
          ) : (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-5 text-sm text-amber-900">
              {isAr
                ? 'لم يتم العثور على طلب مطابق لرمز التتبع المدخل.'
                : 'No admissions record matches the entered QR tracking token.'}
            </div>
          )}

          <div className="flex items-center justify-between border-t border-slate-200 pt-4 text-xs text-slate-500">
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="h-4 w-4 text-emerald-600" aria-hidden="true" />
              <span>{isAr ? 'تحقق لحظي مشفر عبر بوابة المدرسة' : 'Real-time verified tenant status'}</span>
            </span>
            <span className="inline-flex items-center gap-1">
              <CheckCircle2 className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
              <span>Zero-PII Endpoint</span>
            </span>
          </div>
        </section>
      </main>
    </div>
  );
}
