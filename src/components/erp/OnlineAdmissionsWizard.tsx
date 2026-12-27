import { useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Bus,
  CheckCircle2,
  FileCheck2,
  Globe,
  HeartPulse,
  QrCode,
  ShieldCheck,
  Users,
} from 'lucide-react';
import type {
  PortalAdmissionItem,
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';
import { submitPortalAdmission } from '../../utils/frontendPortalsLogic';
import {
  buildZeroPiiApplicationStatusView,
  detectMatchingSiblings,
  INITIAL_PUBLIC_APPLICATION_STATUSES,
  TRANSPORT_STOPS,
  validateDynamicRegistrationStep,
  type DynamicAdmissionDraft,
  type PublicApplicationStatusView,
} from '../../utils/phaseE4CampusLifeLogic';
import { ActionButton } from './ActionButton';
import { useProcessingOverlay } from './BrandedProcessingOverlay';
import { ThemeSwitcher } from './ThemeEngineContext';
import { UniversalUploader, type UploadedFileRecord } from './UniversalUploader';

interface OnlineAdmissionsWizardProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  brand: SchoolBrandPreset;
  admissions: PortalAdmissionItem[];
  onSubmitted: (
    updatedList: PortalAdmissionItem[],
    created: PortalAdmissionItem,
    publicStatus: PublicApplicationStatusView,
  ) => void;
  onNavigate: (route: PortalRoute) => void;
  onReviewAsRegistrar: () => void;
  onOpenApplicationStatus: (trackingToken: string) => void;
}

const GRADE_OPTIONS = [
  { code: 'PRE0', ar: 'تمهيدي مبكر / حضانة (Pre-0)', en: 'Pre-0 / Nursery' },
  { code: 'KG1', ar: 'روضة 1 (KG1)', en: 'Kindergarten 1 (KG1)' },
  { code: 'G1', ar: 'الصف الأول ابتدائي (G1)', en: 'Grade 1 Primary (G1)' },
  { code: 'G4', ar: 'الصف الرابع ابتدائي (G4)', en: 'Grade 4 Primary (G4)' },
  { code: 'G7', ar: 'الصف السابع إعدادي (G7)', en: 'Grade 7 Preparatory (G7)' },
  { code: 'G10', ar: 'الصف العاشر ثانوي (G10)', en: 'Grade 10 Secondary (G10)' },
  { code: 'COL-FOUND', ar: 'السنة التمهيدية / كلية (COL-FOUND)', en: 'College Foundation Year (COL-FOUND)' },
  { code: 'PG-MSC', ar: 'ماجستير دراسات عليا (PG-MSC)', en: 'Master of Science (PG-MSC)' },
];

const COMMON_ALLERGY_OPTIONS = [
  { code: 'PEANUTS', ar: 'الفول السوداني', en: 'Peanuts' },
  { code: 'SESAME', ar: 'السمسم', en: 'Sesame' },
  { code: 'LACTOSE', ar: 'الألبان / اللاكتوز', en: 'Dairy / Lactose' },
  { code: 'GLUTEN', ar: 'الجلوتين / القمح', en: 'Gluten / Wheat' },
  { code: 'PENICILLIN', ar: 'البنسلين (دوائي)', en: 'Penicillin (Drug)' },
];

export function OnlineAdmissionsWizard({
  locale,
  onToggleLocale,
  brand,
  admissions,
  onSubmitted,
  onNavigate,
  onReviewAsRegistrar,
  onOpenApplicationStatus,
}: OnlineAdmissionsWizardProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();
  const isPublicSector = brand.sector === 'PUBLIC';
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [createdRecord, setCreatedRecord] = useState<PortalAdmissionItem | null>(null);
  const [createdPublicStatus, setCreatedPublicStatus] = useState<PublicApplicationStatusView | null>(null);

  const [draft, setDraft] = useState<DynamicAdmissionDraft>({
    studentNameAr: '',
    studentNameEn: '',
    dateOfBirth: '2016-04-12',
    gender: 'FEMALE',
    campusCode: 'MAIN-GIRLS',
    applyingGradeCode: 'G4',
    guardianName: '',
    guardianRelation: isAr ? 'الأب' : 'Father',
    guardianPhone: '+967 773 891 210',
    guardianEmail: '',
    linkedSiblingStudentId: null,
    allergies: [],
    chronicConditions: '',
    immunizationComplete: true,
    transportStopCode: 'STOP-HADDA-01',
    uploadedDocs: [
      {
        docKey: 'birth_cert',
        labelEn: 'Student Birth Certificate',
        labelAr: 'شهادة ميلاد الطالب',
        mediaUrl: `/media/${brand.slug}/documents/birth-certificate-sample.pdf`,
      },
    ],
    seatDepositAmountYer: isPublicSector ? 0 : 25000,
    seatDepositMethod: isPublicSector ? 'WAIVED_PUBLIC' : 'BANK_TRANSFER',
    publicZoningCode: isPublicSector ? 'SANAA-TAHRIR-01' : '',
    previousSchool: '',
  });

  const matchedSiblings = detectMatchingSiblings(draft.guardianPhone);

  function updateField<K extends keyof DynamicAdmissionDraft>(
    key: K,
    value: DynamicAdmissionDraft[K],
  ) {
    setDraft((prev) => ({ ...prev, [key]: value }));
    setErrorMsg(null);
  }

  function toggleAllergy(code: string) {
    setDraft((prev) => ({
      ...prev,
      allergies: prev.allergies.includes(code)
        ? prev.allergies.filter((a) => a !== code)
        : [...prev.allergies, code],
    }));
  }

  function handleDocUploaded(rec: UploadedFileRecord) {
    setDraft((prev) => ({
      ...prev,
      uploadedDocs: [
        ...prev.uploadedDocs,
        {
          docKey: `doc-${rec.id}`,
          labelEn: rec.filename,
          labelAr: rec.filename,
          mediaUrl: rec.mediaUrl,
        },
      ],
    }));
  }

  function handleNext() {
    const res = validateDynamicRegistrationStep(step, draft, brand.sector, brand.slug);
    if (!res.valid) {
      setErrorMsg(isAr ? res.errorAr ?? '' : res.errorEn ?? '');
      return;
    }
    setErrorMsg(null);
    if (step === 1) setStep(2);
    else if (step === 2) setStep(3);
  }

  function handleSubmit() {
    for (const s of [1, 2, 3] as const) {
      const check = validateDynamicRegistrationStep(s, draft, brand.sector, brand.slug);
      if (!check.valid) {
        setErrorMsg(isAr ? check.errorAr ?? '' : check.errorEn ?? '');
        setStep(s);
        return;
      }
    }

    const gradeObj = GRADE_OPTIONS.find((g) => g.code === draft.applyingGradeCode) ?? GRADE_OPTIONS[3];
    const campusCode = draft.gender === 'FEMALE' ? 'MAIN-GIRLS' : 'MAIN-BOYS';
    const submitted = submitPortalAdmission(admissions, {
      studentNameAr: draft.studentNameAr,
      studentNameEn: draft.studentNameEn,
      guardianPhone: draft.guardianPhone,
      campusCode,
      gradeLabel: gradeObj.en,
    });
    if (!submitted.ok) {
      setErrorMsg(submitted.error);
      return;
    }

    const publicStatus = buildZeroPiiApplicationStatusView({
      referenceNo: submitted.item.referenceNo,
      tenantSlug: brand.slug,
      status: 'APPLIED',
      campusCode,
      gradeCode: draft.applyingGradeCode,
      sector: brand.sector,
      seatDepositStatus: isPublicSector ? 'NOT_REQUIRED' : 'PENDING',
      publicZoningVerified: isPublicSector && draft.publicZoningCode.trim().length >= 4,
      schoolNameAr: brand.nameAr,
      schoolNameEn: brand.nameEn,
    });

    setCreatedRecord(submitted.item);
    setCreatedPublicStatus(publicStatus);
    onSubmitted(submitted.nextList, submitted.item, publicStatus);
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
            className="inline-flex items-center gap-2 text-sm font-semibold text-slate-700 hover:text-slate-900 whitespace-nowrap"
          >
            <BackIcon className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? brand.nameAr : brand.nameEn}</span>
          </button>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => onOpenApplicationStatus(INITIAL_PUBLIC_APPLICATION_STATUSES[0].trackingToken)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              <QrCode className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'تتبع طلب سابق (QR)' : 'Track Status (QR)'}</span>
            </button>
            <ThemeSwitcher locale={locale} compact />
            <button
              type="button"
              onClick={onToggleLocale}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 whitespace-nowrap"
            >
              <Globe className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'English' : 'العربية'}</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate('/login')}
              className="text-xs font-semibold text-slate-600 hover:text-slate-900 whitespace-nowrap"
            >
              {isAr ? 'تسجيل الدخول' : 'Sign In'}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-4 py-10 sm:px-6 sm:py-12">
        {createdRecord && createdPublicStatus ? (
          <section className="rounded-2xl border border-slate-200 bg-white p-8 sm:p-10 space-y-6">
            <div className="flex items-center gap-3 text-emerald-700">
              <CheckCircle2 className="h-8 w-8 shrink-0" aria-hidden="true" />
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider">
                  {isAr ? 'تم استلام طلب الالتحاق بنجاح' : 'Application Received'}
                </p>
                <h1 className="font-display text-2xl font-bold text-slate-900">
                  {isAr ? 'شكراً لتقديمكم في ' : 'Thank You for Applying to '}
                  {isAr ? brand.nameAr : brand.nameEn}
                </h1>
              </div>
            </div>

            <div className="grid gap-4 rounded-xl border border-slate-200 bg-slate-50 p-5 sm:grid-cols-3">
              <div>
                <div className="text-xs text-slate-500">
                  {isAr ? 'الرقم المرجعي' : 'Reference Code'}
                </div>
                <div className="mt-1 font-mono text-base font-bold text-slate-900">
                  {createdRecord.referenceNo}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">
                  {isAr ? 'رمز تتبع الحالة العام (QR)' : 'Public QR Status Token'}
                </div>
                <div className="mt-1 font-mono text-xs font-bold text-slate-800 break-all">
                  {createdPublicStatus.trackingToken}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">
                  {isAr ? 'المرفقات / الحساسية المسجلة' : 'Docs & Medical Sync'}
                </div>
                <div className="mt-1 text-xs font-semibold text-slate-800">
                  {draft.uploadedDocs.length} {isAr ? 'مستندات' : 'files'} ·{' '}
                  {draft.allergies.length > 0
                    ? draft.allergies.join(', ')
                    : isAr
                      ? 'لا توجد حساسية'
                      : 'No allergies'}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="button"
                onClick={() => onOpenApplicationStatus(createdPublicStatus.trackingToken)}
                className="inline-flex items-center gap-2 rounded-lg px-5 py-2.5 text-sm font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <QrCode className="h-4 w-4" aria-hidden="true" />
                <span>
                  {isAr ? 'فتح صفحة تتبع الحالة (بدون بيانات شخصية)' : 'Open Public QR Status Page (Zero PII)'}
                </span>
              </button>
              <button
                type="button"
                onClick={onReviewAsRegistrar}
                className="rounded-lg border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                {isAr ? 'مراجعة الطلب في مكتب القبول' : 'Review in Admissions Queue'}
              </button>
              <button
                type="button"
                onClick={() => onNavigate('/')}
                className="text-sm font-semibold text-slate-500 hover:text-slate-900 px-3 py-2"
              >
                {isAr ? 'العودة للرئيسية' : 'Return Home'}
              </button>
            </div>
          </section>
        ) : (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-10">
            <div className="space-y-2 border-b border-slate-200 pb-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p
                  className="text-xs font-semibold uppercase tracking-widest"
                  style={{ color: 'var(--brand-accent)' }}
                >
                  {isAr
                    ? `بوابة القبول الديناميكية · ${isPublicSector ? 'قطاع حكومي (نطاق جغرافي)' : 'قطاع أهلي (حجز مقعد)'}`
                    : `Dynamic Registration · ${isPublicSector ? 'PUBLIC Sector (Catchment Zoning)' : 'PRIVATE Sector (Seat Reservation)'}`}
                </p>
                <span className="font-mono text-xs text-slate-500">
                  2026–2027 · /apply
                </span>
              </div>
              <h1 className="font-display text-2xl font-bold text-slate-900 sm:text-3xl">
                {isAr ? 'معالج القبول والتسجيل متعدد الخطوات' : 'Multi-Step Student Registration Wizard'}
              </h1>

              {/* 3-Step Bar */}
              <div className="grid grid-cols-3 gap-3 pt-4">
                {[
                  { num: 1 as const, ar: '1. ملف الطالب والحساسية الطبية', en: '1. Student & Medical Intake' },
                  { num: 2 as const, ar: '2. ولي الأمر والإخوة والنقل', en: '2. Guardian, Siblings & Bus' },
                  {
                    num: 3 as const,
                    ar: isPublicSector ? '3. المستندات والنطاق الجغرافي' : '3. Documents & Seat Deposit',
                    en: isPublicSector ? '3. Documents & Zoning Code' : '3. Documents & Seat Deposit',
                  },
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

            <div className="mt-6 space-y-6">
              {step === 1 && (
                <div className="space-y-6">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <label htmlFor="adm-name-ar" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'اسم الطالب الكامل (بالعربية) *' : 'Student Full Name (Arabic) *'}
                      </label>
                      <input
                        id="adm-name-ar"
                        type="text"
                        value={draft.studentNameAr}
                        onChange={(e) => updateField('studentNameAr', e.target.value)}
                        placeholder="مثال: طارق عبدالله اليافعي"
                        className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="adm-name-en" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'اسم الطالب الكامل (بالإنجليزية) *' : 'Student Full Name (English) *'}
                      </label>
                      <input
                        id="adm-name-en"
                        type="text"
                        value={draft.studentNameEn}
                        onChange={(e) => updateField('studentNameEn', e.target.value)}
                        placeholder="e.g. Tariq Abdullah Al-Yafei"
                        className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="adm-dob" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'تاريخ الميلاد *' : 'Date of Birth *'}
                      </label>
                      <input
                        id="adm-dob"
                        type="date"
                        value={draft.dateOfBirth}
                        onChange={(e) => updateField('dateOfBirth', e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="adm-grade" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'الصف / البرنامج المطلوب (Pre-0 إلى الدراسات العليا) *' : 'Target Grade / Program (Pre-0 to Postgrad) *'}
                      </label>
                      <select
                        id="adm-grade"
                        value={draft.applyingGradeCode}
                        onChange={(e) => updateField('applyingGradeCode', e.target.value)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      >
                        {GRADE_OPTIONS.map((g) => (
                          <option key={g.code} value={g.code}>
                            {isAr ? g.ar : g.en}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label htmlFor="adm-gender" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'الجنس / القسم' : 'Gender / Wing'}
                      </label>
                      <select
                        id="adm-gender"
                        value={draft.gender}
                        onChange={(e) => updateField('gender', e.target.value as 'MALE' | 'FEMALE')}
                        className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      >
                        <option value="FEMALE">{isAr ? 'أنثى (قسم البنات)' : 'Female (Girls Wing)'}</option>
                        <option value="MALE">{isAr ? 'ذكر (قسم البنين)' : 'Male (Boys Wing)'}</option>
                      </select>
                    </div>
                    <div>
                      <label htmlFor="adm-prev" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'المدرسة السابقة (اختياري)' : 'Previous School (Optional)'}
                      </label>
                      <input
                        id="adm-prev"
                        type="text"
                        value={draft.previousSchool}
                        onChange={(e) => updateField('previousSchool', e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                  </div>

                  {/* Medical & Allergy Intake wired to Health/Clinic & Canteen POS */}
                  <div className="border-t border-slate-200 pt-5 space-y-3">
                    <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                      <HeartPulse className="h-4 w-4 text-rose-600" aria-hidden="true" />
                      <span>
                        {isAr
                          ? 'البيانات الطبية والحساسية الغذائية (تُربط تلقائياً بالعيادة والمقصف)'
                          : 'Medical & Food Allergy Intake (Auto-synced to Clinic & Canteen POS)'}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {COMMON_ALLERGY_OPTIONS.map((alg) => {
                        const selected = draft.allergies.includes(alg.code);
                        return (
                          <button
                            key={alg.code}
                            type="button"
                            onClick={() => toggleAllergy(alg.code)}
                            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                              selected
                                ? 'border-rose-600 bg-rose-50 text-rose-800'
                                : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                            }`}
                          >
                            {isAr ? alg.ar : alg.en}
                          </button>
                        );
                      })}
                    </div>
                    <label className="flex items-center gap-2 text-xs text-slate-700">
                      <input
                        type="checkbox"
                        checked={draft.immunizationComplete}
                        onChange={(e) => updateField('immunizationComplete', e.target.checked)}
                        className="rounded border-slate-300"
                      />
                      <span>
                        {isAr
                          ? 'تم استكمال التطعيمات الأساسية المعتمدة لوزارة الصحة'
                          : 'Core Ministry of Health immunizations are up to date'}
                      </span>
                    </label>
                  </div>
                </div>
              )}

              {step === 2 && (
                <div className="space-y-6">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <label htmlFor="adm-guardian" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'اسم ولي الأمر الكامل *' : 'Guardian Full Name *'}
                      </label>
                      <input
                        id="adm-guardian"
                        type="text"
                        value={draft.guardianName}
                        onChange={(e) => updateField('guardianName', e.target.value)}
                        placeholder={isAr ? 'مثال: عبدالله اليافعي' : 'e.g. Abdullah Al-Yafei'}
                        className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="adm-phone" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'رقم الجوال (للربط التلقائي بالإخوة وواتساب) *' : 'Guardian Phone (Auto-Sibling Linking & WhatsApp) *'}
                      </label>
                      <input
                        id="adm-phone"
                        type="tel"
                        dir="ltr"
                        value={draft.guardianPhone}
                        onChange={(e) => updateField('guardianPhone', e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="adm-email" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        {isAr ? 'البريد الإلكتروني' : 'Guardian Email'}
                      </label>
                      <input
                        id="adm-email"
                        type="email"
                        value={draft.guardianEmail}
                        onChange={(e) => updateField('guardianEmail', e.target.value)}
                        placeholder="guardian@example.com"
                        className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label htmlFor="adm-transport" className="mb-1.5 block text-xs font-semibold text-slate-700">
                        <span className="inline-flex items-center gap-1.5">
                          <Bus className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
                          <span>{isAr ? 'اختيار محطة النقل المدرسي' : 'Transport Bus Stop Selection'}</span>
                        </span>
                      </label>
                      <select
                        id="adm-transport"
                        value={draft.transportStopCode}
                        onChange={(e) => updateField('transportStopCode', e.target.value)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                      >
                        {TRANSPORT_STOPS.map((stop) => (
                          <option key={stop.code} value={stop.code}>
                            {isAr ? stop.labelAr : stop.labelEn}
                            {stop.feeYer > 0 && !isPublicSector ? ` (+${stop.feeYer.toLocaleString()} YER)` : ''}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* Automatic Sibling Linking Panel */}
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2.5">
                    <div className="flex items-center gap-2 text-xs font-bold text-slate-900">
                      <Users className="h-4 w-4 text-emerald-700" aria-hidden="true" />
                      <span>
                        {isAr ? 'الكشف التلقائي عن الإخوة المسجلين في المدرسة' : 'Automatic Enrolled Sibling Detection'}
                      </span>
                    </div>
                    {matchedSiblings.length > 0 ? (
                      <div className="space-y-2">
                        <p className="text-xs text-slate-600">
                          {isAr
                            ? `تم العثور على ${matchedSiblings.length} طلاب مرتبطين بهذا الرقم — اختر أحدهم للربط الأسري وتفعيل خصم الإخوة:`
                            : `Found ${matchedSiblings.length} enrolled siblings matching this guardian phone. Select to link family records & sibling discount:`}
                        </p>
                        <div className="flex flex-wrap gap-2">
                          {matchedSiblings.map((sib) => {
                            const active = draft.linkedSiblingStudentId === sib.studentId;
                            return (
                              <button
                                key={sib.studentId}
                                type="button"
                                onClick={() => {
                                  updateField('linkedSiblingStudentId', active ? null : sib.studentId);
                                  if (!draft.guardianName.trim()) {
                                    updateField('guardianName', isAr ? sib.guardianNameAr : sib.guardianNameEn);
                                  }
                                }}
                                className={`rounded-lg border px-3 py-2 text-xs font-semibold ${
                                  active
                                    ? 'border-emerald-600 bg-emerald-50 text-emerald-900'
                                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-100'
                                }`}
                              >
                                {isAr ? sib.nameAr : sib.nameEn} · {sib.gradeCode} ({sib.studentNo})
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ) : (
                      <p className="text-xs text-slate-500">
                        {isAr
                          ? 'لم يتم العثور على إخوة مسجلين بنفس رقم الهاتف — سيتم إنشاء حساب عائلي جديد.'
                          : 'No existing enrolled siblings match this phone number — a new guardian account will be created.'}
                      </p>
                    )}
                  </div>
                </div>
              )}

              {step === 3 && (
                <div className="space-y-6">
                  {/* Document Checklist + UniversalUploader confined to /media/<slug>/ */}
                  <div className="space-y-3">
                    <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                      <FileCheck2 className="h-4 w-4 text-slate-700" aria-hidden="true" />
                      <span>
                        {isAr
                          ? `قائمة المستندات المطلوبة (مقيدة داخل /media/${brand.slug}/)`
                          : `Registration Document Checklist (Confined to /media/${brand.slug}/)`}
                      </span>
                    </div>
                    <div className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-slate-50">
                      {draft.uploadedDocs.map((d) => (
                        <div key={d.docKey} className="flex items-center justify-between gap-3 px-4 py-2.5 text-xs">
                          <span className="font-semibold text-slate-800">
                            {isAr ? d.labelAr : d.labelEn}
                          </span>
                          <span dir="ltr" className="font-mono text-emerald-700 truncate max-w-xs">
                            {d.mediaUrl}
                          </span>
                        </div>
                      ))}
                    </div>
                    <UniversalUploader
                      locale={locale}
                      tenantSlug={brand.slug}
                      folder="documents"
                      titleAr="رفع مستندات القبول (شهادة الميلاد، كشف الدرجات، صورة شخصية)"
                      titleEn="Upload Admission Documents (Birth Certificate, Previous Transcript, ID)"
                      onUploaded={handleDocUploaded}
                    />
                  </div>

                  {/* Sector-Aware Step: PRIVATE Seat Deposit vs PUBLIC Mandatory Catchment Zoning */}
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 space-y-3">
                    {isPublicSector ? (
                      <>
                        <div className="text-sm font-bold text-slate-900">
                          {isAr
                            ? 'القبول الحكومي — رمز النطاق الجغرافي الإلزامي (بدون رسوم مقعد)'
                            : 'Public Sector Intake — Mandatory Catchment Zoning Code (No Tuition Deposit)'}
                        </div>
                        <div className="max-w-md">
                          <label htmlFor="adm-zoning" className="mb-1.5 block text-xs font-semibold text-slate-700">
                            {isAr ? 'رمز النطاق الجغرافي الوزاري (public_zoning_code) *' : 'Ministry Catchment Zoning Code (public_zoning_code) *'}
                          </label>
                          <input
                            id="adm-zoning"
                            type="text"
                            dir="ltr"
                            value={draft.publicZoningCode}
                            onChange={(e) => updateField('publicZoningCode', e.target.value)}
                            placeholder="SANAA-TAHRIR-01"
                            className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 font-mono text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                          />
                        </div>
                      </>
                    ) : (
                      <>
                        <div className="text-sm font-bold text-slate-900">
                          {isAr
                            ? 'حجز المقعد — المدرسة الأهلية (530.00 YER/USD)'
                            : 'Private Sector Seat Reservation Deposit (530.00 YER/USD)'}
                        </div>
                        <div className="grid gap-4 sm:grid-cols-2">
                          <div>
                            <label htmlFor="adm-deposit-amt" className="mb-1.5 block text-xs font-semibold text-slate-700">
                              {isAr ? 'مبلغ عربون حجز المقعد (ريال يمني)' : 'Seat Reservation Deposit (YER)'}
                            </label>
                            <input
                              id="adm-deposit-amt"
                              type="number"
                              min={0}
                              value={draft.seatDepositAmountYer}
                              onChange={(e) => updateField('seatDepositAmountYer', Number(e.target.value) || 0)}
                              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 font-mono text-sm text-slate-900 tabular-nums"
                            />
                          </div>
                          <div>
                            <label htmlFor="adm-deposit-method" className="mb-1.5 block text-xs font-semibold text-slate-700">
                              {isAr ? 'طريقة السداد' : 'Payment Channel'}
                            </label>
                            <select
                              id="adm-deposit-method"
                              value={draft.seatDepositMethod}
                              onChange={(e) =>
                                updateField(
                                  'seatDepositMethod',
                                  e.target.value as DynamicAdmissionDraft['seatDepositMethod'],
                                )
                              }
                              className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900"
                            >
                              <option value="BANK_TRANSFER">
                                {isAr ? 'حوالة بنكية / الكريمي (إيصال مؤجل التحقق)' : 'Bank Transfer / Al-Kuraimi (Pending Verification)'}
                              </option>
                              <option value="CASH_AT_CAMPUS">
                                {isAr ? 'سداد نقدي في مكتب المحاسبة عند المقابلة' : 'Cash at Campus Finance Desk on Interview'}
                              </option>
                            </select>
                          </div>
                        </div>
                      </>
                    )}
                  </div>

                  <div className="flex items-start gap-2.5 text-xs text-slate-600">
                    <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-600 mt-0.5" aria-hidden="true" />
                    <span>
                      {isAr
                        ? 'عند الإرسال سيتم إصدار رمز QR عام لتتبع الحالة دون كشف أي بيانات شخصية أو طبية.'
                        : 'Upon submission, a public QR status tracking token is issued exposing workflow status only (zero PII leak).'}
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
                <ActionButton
                  variant="primary"
                  pill
                  method="POST"
                  onAction={() =>
                    runWithOverlay(() => handleSubmit(), {
                      messageEn: 'Submitting admission & issuing QR tracker...',
                      messageAr: 'جاري تسجيل الطلب وإصدار رمز التتبع...',
                      minDisplayMs: 360,
                    })
                  }
                  loadingLabel={isAr ? 'جاري التسجيل...' : 'Submitting...'}
                  icon={<CheckCircle2 className="h-4 w-4" aria-hidden="true" />}
                  className="px-6 py-2.5 text-sm"
                >
                  {isAr ? 'إرسال طلب الالتحاق وإصدار QR' : 'Submit & Issue QR Tracker'}
                </ActionButton>
              )}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
