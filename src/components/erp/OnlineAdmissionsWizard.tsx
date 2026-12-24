import { useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Globe,
  ShieldCheck,
} from 'lucide-react';
import type {
  PortalAdmissionItem,
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';
import { submitPortalAdmission } from '../../utils/frontendPortalsLogic';
import {
  validateAdmissionStep,
  type AdmissionWizardInput,
} from '../../utils/liveErpAppLogic';

interface OnlineAdmissionsWizardProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  brand: SchoolBrandPreset;
  admissions: PortalAdmissionItem[];
  onSubmitted: (updatedList: PortalAdmissionItem[], created: PortalAdmissionItem) => void;
  onNavigate: (route: PortalRoute) => void;
  onReviewAsRegistrar: () => void;
}

const GRADE_OPTIONS = [
  { ar: 'تمهيدي مبكر / حضانة (Pre-0)', en: 'Pre-0 / Nursery' },
  { ar: 'روضة 1 (KG1)', en: 'Kindergarten 1 (KG1)' },
  { ar: 'الصف الأول ابتدائي', en: 'Grade 1 Primary' },
  { ar: 'الصف الرابع ابتدائي', en: 'Grade 4 Primary' },
  { ar: 'الصف السادس ابتدائي', en: 'Grade 6 Primary' },
  { ar: 'الصف السابع إعدادي', en: 'Grade 7 Preparatory' },
  { ar: 'الصف العاشر ثانوي', en: 'Grade 10 Secondary' },
  { ar: 'السنة التمهيدية / كلية', en: 'College Foundation Year' },
];

export function OnlineAdmissionsWizard({
  locale,
  onToggleLocale,
  brand,
  admissions,
  onSubmitted,
  onNavigate,
  onReviewAsRegistrar,
}: OnlineAdmissionsWizardProps) {
  const isAr = locale === 'ar';
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [createdRecord, setCreatedRecord] = useState<PortalAdmissionItem | null>(null);

  const [form, setForm] = useState<AdmissionWizardInput>({
    studentNameAr: '',
    studentNameEn: '',
    dateOfBirth: '2016-04-12',
    gender: 'FEMALE',
    campusName: isAr ? 'الفرع الرئيسي' : 'Main Campus',
    applyingGrade: 'Grade 4 Primary',
    guardianName: '',
    guardianRelation: isAr ? 'الأب' : 'Father',
    guardianPhone: '+967 777 ',
    guardianEmail: '',
    previousSchool: '',
    notes: '',
  });

  function updateField<K extends keyof AdmissionWizardInput>(
    key: K,
    value: AdmissionWizardInput[K],
  ) {
    setForm((prev) => ({ ...prev, [key]: value }));
    setErrorMsg(null);
  }

  function handleNext() {
    const result = validateAdmissionStep(step, form);
    if (!result.valid) {
      setErrorMsg(isAr ? result.errorAr ?? '' : result.errorEn ?? '');
      return;
    }
    setErrorMsg(null);
    if (step === 1) setStep(2);
    else if (step === 2) setStep(3);
  }

  function handleSubmit() {
    const result = validateAdmissionStep(3, form);
    if (!result.valid) {
      setErrorMsg(isAr ? result.errorAr ?? '' : result.errorEn ?? '');
      return;
    }

    const submitted = submitPortalAdmission(admissions, {
      studentNameAr: form.studentNameAr,
      studentNameEn: form.studentNameEn,
      guardianPhone: form.guardianPhone,
      campusCode: form.gender === 'FEMALE' ? 'MAIN-GIRLS' : 'MAIN-BOYS',
      gradeLabel: form.applyingGrade,
    });
    if (!submitted.ok) {
      setErrorMsg(submitted.error);
      return;
    }
    setCreatedRecord(submitted.item);
    onSubmitted(submitted.nextList, submitted.item);
  }

  const BackIcon = isAr ? ArrowRight : ArrowLeft;
  const ForwardIcon = isAr ? ArrowLeft : ArrowRight;

  return (
    <div className="min-h-screen bg-[#FAF9F6] text-slate-900">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-16 max-w-4xl items-center justify-between gap-4 px-4 sm:px-6">
          <button
            type="button"
            onClick={() => onNavigate('/')}
            className="inline-flex items-center gap-2 text-sm font-semibold text-slate-700 hover:text-slate-900"
          >
            <BackIcon className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? brand.nameAr : brand.nameEn}</span>
          </button>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={onToggleLocale}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100"
            >
              <Globe className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'English' : 'العربية'}</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate('/login')}
              className="text-xs font-semibold text-slate-600 hover:text-slate-900"
            >
              {isAr ? 'تسجيل الدخول' : 'Sign In'}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-4 py-10 sm:px-6 sm:py-14">
        {createdRecord ? (
          <section className="rounded-2xl border border-slate-200 bg-white p-8 sm:p-10 space-y-6">
            <div className="flex items-center gap-3 text-emerald-700">
              <CheckCircle2 className="h-8 w-8 shrink-0" aria-hidden="true" />
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider">
                  {isAr ? 'تم استلام الطلب بنجاح' : 'Application Received'}
                </p>
                <h1 className="font-display text-2xl font-bold text-slate-900">
                  {isAr ? 'شكراً لتقديمكم في ' : 'Thank You for Applying to '}
                  {isAr ? brand.nameAr : brand.nameEn}
                </h1>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 grid gap-4 sm:grid-cols-3">
              <div>
                <div className="text-xs text-slate-500">
                  {isAr ? 'الرقم المرجعي للطلب' : 'Reference Code'}
                </div>
                <div className="mt-1 font-mono text-base font-bold text-slate-900">
                  {createdRecord.referenceNo}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">
                  {isAr ? 'اسم الطالب' : 'Applicant Name'}
                </div>
                <div className="mt-1 text-sm font-semibold text-slate-900">
                  {isAr ? createdRecord.studentNameAr : createdRecord.studentNameEn}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">
                  {isAr ? 'الصف المطلوب' : 'Target Grade'}
                </div>
                <div className="mt-1 text-sm font-semibold text-slate-900">
                  {createdRecord.gradeLabel}
                </div>
              </div>
            </div>

            <p className="text-sm leading-relaxed text-slate-600">
              {isAr
                ? 'تمت إضافة الطلب تلقائياً إلى قائمة مراجعة مكتب القبول والتسجيل. سيتم إشعار ولي الأمر عبر الرسائل النصية أو واتساب بموعد المقابلة.'
                : 'Your application has been queued directly for the Admissions Registrar. Our office will notify the guardian with placement interview details.'}
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="button"
                onClick={onReviewAsRegistrar}
                className="rounded-lg px-5 py-2.5 text-sm font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                {isAr
                  ? 'معاينة الطلب في مكتب القبول (دور المسجل)'
                  : 'Review in Admissions Queue (Registrar View)'}
              </button>
              <button
                type="button"
                onClick={() => onNavigate('/')}
                className="rounded-lg border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                {isAr ? 'العودة للصفحة الرئيسية' : 'Return to School Home'}
              </button>
            </div>
          </section>
        ) : (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-10">
            <div className="space-y-2 border-b border-slate-200 pb-6">
              <p
                className="text-xs font-semibold uppercase tracking-widest"
                style={{ color: 'var(--brand-accent)' }}
              >
                {isAr ? 'القبول الإلكتروني · 2026–2027' : 'Online Admissions · 2026–2027'}
              </p>
              <h1 className="font-display text-2xl font-bold text-slate-900 sm:text-3xl">
                {isAr ? 'نموذج طلب الالتحاق الإلكتروني' : 'Student Admission Application'}
              </h1>
              <p className="text-sm text-slate-600">
                {isAr
                  ? 'أكمل الخطوات الثلاث التالية لإرسال طلب تسجيل الطالب إلى مكتب القبول.'
                  : 'Complete the three steps below to submit a new student enrollment application.'}
              </p>

              {/* Step Indicator */}
              <div className="grid grid-cols-3 gap-3 pt-4">
                {[
                  { num: 1 as const, ar: '1. بيانات الطالب', en: '1. Student Info' },
                  { num: 2 as const, ar: '2. ولي الأمر والصف', en: '2. Guardian & Grade' },
                  { num: 3 as const, ar: '3. المراجعة والإرسال', en: '3. Review & Submit' },
                ].map((item) => {
                  const active = step === item.num;
                  const completed = step > item.num;
                  return (
                    <div
                      key={item.num}
                      className={`border-t-2 pt-2 text-xs font-semibold ${
                        active
                          ? 'text-slate-900'
                          : completed
                            ? 'border-emerald-600 text-emerald-700'
                            : 'border-slate-200 text-slate-400'
                      }`}
                      style={active ? { borderColor: 'var(--brand-primary)' } : undefined}
                    >
                      {isAr ? item.ar : item.en}
                    </div>
                  );
                })}
              </div>
            </div>

            {errorMsg && (
              <div
                role="alert"
                className="mt-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
              >
                {errorMsg}
              </div>
            )}

            <div className="mt-6 space-y-5">
              {step === 1 && (
                <div className="grid gap-5 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor="adm-name-ar"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'اسم الطالب الكامل (بالعربية) *' : 'Student Full Name (Arabic) *'}
                    </label>
                    <input
                      id="adm-name-ar"
                      type="text"
                      value={form.studentNameAr}
                      onChange={(e) => updateField('studentNameAr', e.target.value)}
                      placeholder="مثال: ليان عبدالله الحربي"
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="adm-name-en"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'اسم الطالب الكامل (بالإنجليزية) *' : 'Student Full Name (English) *'}
                    </label>
                    <input
                      id="adm-name-en"
                      type="text"
                      value={form.studentNameEn}
                      onChange={(e) => updateField('studentNameEn', e.target.value)}
                      placeholder="e.g. Layan Abdullah Al-Harbi"
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="adm-dob"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'تاريخ الميلاد *' : 'Date of Birth *'}
                    </label>
                    <input
                      id="adm-dob"
                      type="date"
                      value={form.dateOfBirth}
                      onChange={(e) => updateField('dateOfBirth', e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="adm-gender"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'الجنس' : 'Gender'}
                    </label>
                    <select
                      id="adm-gender"
                      value={form.gender}
                      onChange={(e) =>
                        updateField('gender', e.target.value as 'MALE' | 'FEMALE')
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    >
                      <option value="FEMALE">{isAr ? 'أنثى (قسم البنات)' : 'Female (Girls Wing)'}</option>
                      <option value="MALE">{isAr ? 'ذكر (قسم البنين)' : 'Male (Boys Wing)'}</option>
                    </select>
                  </div>
                  <div className="sm:col-span-2">
                    <label
                      htmlFor="adm-prev-school"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'المدرسة السابقة (اختياري)' : 'Previous School (Optional)'}
                    </label>
                    <input
                      id="adm-prev-school"
                      type="text"
                      value={form.previousSchool}
                      onChange={(e) => updateField('previousSchool', e.target.value)}
                      placeholder={isAr ? 'اسم المدرسة السابقة إن وجدت' : 'Current or previous school name'}
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    />
                  </div>
                </div>
              )}

              {step === 2 && (
                <div className="grid gap-5 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor="adm-guardian"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'اسم ولي الأمر الكامل *' : 'Guardian Full Name *'}
                    </label>
                    <input
                      id="adm-guardian"
                      type="text"
                      value={form.guardianName}
                      onChange={(e) => updateField('guardianName', e.target.value)}
                      placeholder={isAr ? 'مثال: عبدالله الحربي' : 'e.g. Abdullah Al-Harbi'}
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="adm-phone"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'رقم الجوال (واتساب / اتصال) *' : 'Mobile Number (WhatsApp / SMS) *'}
                    </label>
                    <input
                      id="adm-phone"
                      type="tel"
                      dir="ltr"
                      value={form.guardianPhone}
                      onChange={(e) => updateField('guardianPhone', e.target.value)}
                      placeholder="+967 777 550 120"
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="adm-grade"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'الصف / المرحلة المطلوبة *' : 'Target Grade Level *'}
                    </label>
                    <select
                      id="adm-grade"
                      value={form.applyingGrade}
                      onChange={(e) => updateField('applyingGrade', e.target.value)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    >
                      {GRADE_OPTIONS.map((g) => (
                        <option key={g.en} value={g.en}>
                          {isAr ? g.ar : g.en}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label
                      htmlFor="adm-email"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'البريد الإلكتروني لولي الأمر' : 'Guardian Email'}
                    </label>
                    <input
                      id="adm-email"
                      type="email"
                      value={form.guardianEmail}
                      onChange={(e) => updateField('guardianEmail', e.target.value)}
                      placeholder="parent@example.com"
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label
                      htmlFor="adm-notes"
                      className="block text-xs font-semibold text-slate-700 mb-1.5"
                    >
                      {isAr ? 'ملاحظات إضافية أو احتياجات نقل مدرسي' : 'Additional Notes or Bus Transport Request'}
                    </label>
                    <textarea
                      id="adm-notes"
                      rows={2}
                      value={form.notes}
                      onChange={(e) => updateField('notes', e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                    />
                  </div>
                </div>
              )}

              {step === 3 && (
                <div className="space-y-4">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 grid gap-4 sm:grid-cols-2 text-sm">
                    <div>
                      <div className="text-xs text-slate-500">
                        {isAr ? 'الطالب (عربي)' : 'Student (Arabic)'}
                      </div>
                      <div className="font-semibold text-slate-900">{form.studentNameAr}</div>
                    </div>
                    <div>
                      <div className="text-xs text-slate-500">
                        {isAr ? 'الطالب (إنجليزي)' : 'Student (English)'}
                      </div>
                      <div className="font-semibold text-slate-900">{form.studentNameEn}</div>
                    </div>
                    <div>
                      <div className="text-xs text-slate-500">
                        {isAr ? 'تاريخ الميلاد' : 'Date of Birth'}
                      </div>
                      <div className="font-semibold text-slate-900 tabular-nums">
                        {form.dateOfBirth}
                      </div>
                    </div>
                    <div>
                      <div className="text-xs text-slate-500">
                        {isAr ? 'الصف المطلوب' : 'Target Grade'}
                      </div>
                      <div className="font-semibold text-slate-900">{form.applyingGrade}</div>
                    </div>
                    <div>
                      <div className="text-xs text-slate-500">
                        {isAr ? 'ولي الأمر' : 'Guardian'}
                      </div>
                      <div className="font-semibold text-slate-900">{form.guardianName}</div>
                    </div>
                    <div>
                      <div className="text-xs text-slate-500">
                        {isAr ? 'رقم الجوال' : 'Phone'}
                      </div>
                      <div dir="ltr" className="font-semibold text-slate-900 tabular-nums">
                        {form.guardianPhone}
                      </div>
                    </div>
                  </div>
                  <div className="flex items-start gap-2.5 text-xs text-slate-600">
                    <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-600 mt-0.5" aria-hidden="true" />
                    <span>
                      {isAr
                        ? 'بإرسال هذا الطلب أقر بصحة البيانات المدخلة وأوافق على تواصل مكتب القبول لتحديد موعد التقييم.'
                        : 'By submitting this application, I confirm that all details are accurate and authorize the Admissions Office to schedule a placement review.'}
                    </span>
                  </div>
                </div>
              )}
            </div>

            <div className="mt-8 flex items-center justify-between border-t border-slate-200 pt-6">
              {step > 1 ? (
                <button
                  type="button"
                  onClick={() => setStep((prev) => (prev === 3 ? 2 : 1))}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <BackIcon className="h-4 w-4" aria-hidden="true" />
                  <span>{isAr ? 'السابق' : 'Back'}</span>
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => onNavigate('/')}
                  className="text-sm font-medium text-slate-500 hover:text-slate-900"
                >
                  {isAr ? 'إلغاء' : 'Cancel'}
                </button>
              )}

              {step < 3 ? (
                <button
                  type="button"
                  onClick={handleNext}
                  className="inline-flex items-center gap-1.5 rounded-lg px-6 py-2.5 text-sm font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  <span>{isAr ? 'الخطوة التالية' : 'Continue'}</span>
                  <ForwardIcon className="h-4 w-4" aria-hidden="true" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSubmit}
                  className="inline-flex items-center gap-1.5 rounded-lg px-6 py-2.5 text-sm font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  <span>{isAr ? 'إرسال طلب الالتحاق' : 'Submit Application'}</span>
                  <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                </button>
              )}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
