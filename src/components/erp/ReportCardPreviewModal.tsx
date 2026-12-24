import { GraduationCap, Printer, X } from 'lucide-react';
import type {
  PortalLocale,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';
import type { ReportCardPayload } from '../../utils/liveErpAppLogic';

interface ReportCardPreviewModalProps {
  isOpen: boolean;
  onClose: () => void;
  locale: PortalLocale;
  brand: SchoolBrandPreset;
  reportCard: ReportCardPayload | null;
}

export function ReportCardPreviewModal({
  isOpen,
  onClose,
  locale,
  brand,
  reportCard,
}: ReportCardPreviewModalProps) {
  if (!isOpen || !reportCard) return null;
  const isAr = locale === 'ar';

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={isAr ? 'معاينة الشهادة الدراسية' : 'Official Report Card Preview'}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 p-4 overflow-y-auto"
    >
      <div className="my-auto w-full max-w-3xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
        {/* Modal Toolbar */}
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-6 py-3.5 print:hidden">
          <div className="text-sm font-semibold text-slate-900">
            {isAr ? 'معاينة الشهادة الدراسية (PDF ثنائي اللغة)' : 'Bilingual Report Card Preview (PDF)'}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold text-white"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <Printer className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'طباعة / حفظ PDF' : 'Print / Save PDF'}</span>
            </button>
            <button
              type="button"
              aria-label={isAr ? 'إغلاق' : 'Close'}
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-200 hover:text-slate-900"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Printable Bilingual A4 Sheet */}
        <div className="p-6 sm:p-10 space-y-6 bg-white">
          {/* White-Label Institutional Header */}
          <div
            className="flex flex-col justify-between gap-4 border-b-2 pb-5 sm:flex-row sm:items-center"
            style={{ borderColor: 'var(--brand-primary)' }}
          >
            <div className="flex items-center gap-4">
              <div
                className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <GraduationCap className="h-6 w-6" aria-hidden="true" />
              </div>
              <div>
                <h2 className="font-display text-lg font-bold text-slate-900">
                  {brand.nameAr}
                </h2>
                <div className="text-xs font-medium text-slate-500">{brand.nameEn}</div>
              </div>
            </div>

            <div className="text-start sm:text-end text-xs text-slate-600 space-y-0.5">
              <div className="font-bold text-slate-900">
                {isAr ? 'كشف الدرجات والشهادة الفصلية' : 'Official Term Academic Transcript'}
              </div>
              <div className="tabular-nums">
                {reportCard.academicYear} · {isAr ? reportCard.termAr : reportCard.termEn}
              </div>
              <div className="font-mono text-[11px] text-slate-500">
                {reportCard.certificateNo}
              </div>
            </div>
          </div>

          {/* Student Summary Strip */}
          <div className="grid gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-4 text-xs">
            <div>
              <div className="text-slate-500">{isAr ? 'اسم الطالب' : 'Student Name'}</div>
              <div className="mt-1 font-bold text-slate-900">
                {isAr ? reportCard.studentNameAr : reportCard.studentNameEn}
              </div>
            </div>
            <div>
              <div className="text-slate-500">{isAr ? 'الرقم الأكاديمي' : 'Admission No.'}</div>
              <div className="mt-1 font-mono font-semibold text-slate-900">
                {reportCard.admissionNo}
              </div>
            </div>
            <div>
              <div className="text-slate-500">{isAr ? 'الصف والشعبة' : 'Grade & Section'}</div>
              <div className="mt-1 font-semibold text-slate-900">
                {isAr ? reportCard.gradeAr : reportCard.gradeEn}
              </div>
            </div>
            <div>
              <div className="text-slate-500">{isAr ? 'نسبة الحضور' : 'Attendance'}</div>
              <div className="mt-1 font-bold text-emerald-700 tabular-nums">
                {reportCard.attendancePct}%
              </div>
            </div>
          </div>

          {/* Marks Table */}
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-600">
                <tr>
                  <th className="px-4 py-3 text-start font-semibold">
                    {isAr ? 'المادة الدراسية' : 'Subject'}
                  </th>
                  <th className="px-4 py-3 text-end font-semibold">
                    {isAr ? 'الدرجة العظمى' : 'Max'}
                  </th>
                  <th className="px-4 py-3 text-end font-semibold">
                    {isAr ? 'الدرجة المحصلة' : 'Score'}
                  </th>
                  <th className="px-4 py-3 text-center font-semibold">
                    {isAr ? 'التقدير' : 'Grade'}
                  </th>
                  <th className="px-4 py-3 text-start font-semibold">
                    {isAr ? 'الملاحظة' : 'Standing'}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {reportCard.subjects.map((sub) => (
                  <tr key={sub.code}>
                    <td className="px-4 py-3 font-medium text-slate-900">
                      {isAr ? sub.subjectAr : sub.subjectEn}
                    </td>
                    <td className="px-4 py-3 text-end text-slate-500 tabular-nums">
                      {sub.maxScore}
                    </td>
                    <td className="px-4 py-3 text-end font-bold text-slate-900 tabular-nums">
                      {sub.score}
                    </td>
                    <td className="px-4 py-3 text-center font-bold text-slate-900">
                      {sub.gradeLetter}
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      {isAr ? sub.remarkAr : sub.remarkEn}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="border-t-2 border-slate-200 bg-slate-50 font-semibold text-slate-900">
                <tr>
                  <td className="px-4 py-3">{isAr ? 'المجموع والمعدل' : 'Total & Overall'}</td>
                  <td className="px-4 py-3 text-end tabular-nums">{reportCard.maxTotal}</td>
                  <td className="px-4 py-3 text-end tabular-nums">{reportCard.totalScore}</td>
                  <td className="px-4 py-3 text-center tabular-nums">
                    {reportCard.percentage}%
                  </td>
                  <td className="px-4 py-3 tabular-nums">
                    GPA {reportCard.gpa.toFixed(2)} ·{' '}
                    {isAr ? reportCard.standingAr : reportCard.standingEn}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>

          {/* Official Stamp & Signatures */}
          <div className="grid gap-6 border-t border-slate-200 pt-6 sm:grid-cols-3 items-center text-xs">
            <div className="space-y-1">
              <div className="font-semibold text-slate-900">
                {isAr ? 'مدير المدرسة' : 'School Principal'}
              </div>
              <div className="font-display italic text-base text-slate-700">
                Dr. Nadia Al-Shami
              </div>
              <div className="text-slate-500">{isAr ? 'التوقيع المعتمد' : 'Authorized Signature'}</div>
            </div>

            <div className="flex justify-center">
              <div
                className="flex h-24 w-24 flex-col items-center justify-center rounded-full border-2 border-dashed text-center text-[10px] font-bold uppercase tracking-wider"
                style={{
                  borderColor: 'var(--brand-primary)',
                  color: 'var(--brand-primary)',
                }}
              >
                <span>{isAr ? 'ختم معتمد' : 'OFFICIAL'}</span>
                <span>{isAr ? 'شؤون الطلاب' : 'REGISTRAR'}</span>
                <span className="tabular-nums">2026–2027</span>
              </div>
            </div>

            <div className="space-y-1 sm:text-end">
              <div className="font-semibold text-slate-900">
                {isAr ? 'مسجل القبول والاختبارات' : 'Academic Registrar'}
              </div>
              <div className="font-display italic text-base text-slate-700">
                Khaled Al-Raimi
              </div>
              <div className="text-slate-500">{brand.contactEmail}</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
