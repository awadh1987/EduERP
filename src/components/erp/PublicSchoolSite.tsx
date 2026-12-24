import { useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Building2,
  Calendar,
  Globe,
  GraduationCap,
  Mail,
  MapPin,
  Menu,
  Phone,
  Terminal,
  X,
} from 'lucide-react';
import campusHeroImg from '../../assets/images/school_campus_hero_1798129782778.jpg';
import stemLabImg from '../../assets/images/stem_lab_program_1798129785223.jpg';
import libraryHallImg from '../../assets/images/school_library_hall_1798129786036.jpg';
import type {
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';

interface PublicSchoolSiteProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  brand: SchoolBrandPreset;
  allPresets: SchoolBrandPreset[];
  onSelectPreset: (id: string) => void;
  onNavigate: (route: PortalRoute) => void;
  onOpenDevMode: () => void;
}

const ANNOUNCEMENTS = [
  {
    id: 'news-1',
    dateAr: '18 أغسطس 2026',
    dateEn: 'August 18, 2026',
    categoryAr: 'القبول والتسجيل',
    categoryEn: 'Admissions',
    titleAr: 'فتح باب القبول المبكر للعام الدراسي 2026–2027 لجميع المراحل',
    titleEn: 'Early Admissions Open for 2026–2027 Across All Stages',
    summaryAr:
      'يمكن لأولياء الأمور تقديم طلبات الالتحاق إلكترونياً وحجز موعد المقابلة التشخيصية عبر بوابة القبول الموحدة.',
    summaryEn:
      'Families may submit online applications and reserve placement interviews directly through our bilingual admissions portal.',
  },
  {
    id: 'news-2',
    dateAr: '10 أغسطس 2026',
    dateEn: 'August 10, 2026',
    categoryAr: 'المختبرات والابتكار',
    categoryEn: 'STEM & Labs',
    titleAr: 'افتتاح جناح الروبوتيك والعلوم التطبيقية المحدث',
    titleEn: 'Inauguration of the Expanded Robotics & Applied Sciences Wing',
    summaryAr:
      'تم تجهيز مختبرات المرحلة الإعدادية والثانوية بمجاهر رقمية وحقائب ذكاء اصطناعي وبرمجة مدمجة.',
    summaryEn:
      'Middle and secondary wings now feature upgraded optical stations, embedded robotics kits, and collaborative project benches.',
  },
  {
    id: 'news-3',
    dateAr: '02 أغسطس 2026',
    dateEn: 'August 2, 2026',
    categoryAr: 'شؤون الأسرة',
    categoryEn: 'Family Portal',
    titleAr: 'تفعيل سداد الأقساط والتحويل البنكي الفوري عبر بوابة ولي الأمر',
    titleEn: 'Streamlined Tuition Installments & Bank Slip Upload Live in Parent Portal',
    summaryAr:
      'يتيح النظام متابعة الأقساط الدراسية ورفع إيصالات التحويل البنكي والحصول على الشهادات والدرجات لحظياً.',
    summaryEn:
      'Parents can view installment schedules, submit bank transfer confirmations, and download official report cards anytime.',
  },
];

export function PublicSchoolSite({
  locale,
  onToggleLocale,
  brand,
  allPresets,
  onSelectPreset,
  onNavigate,
  onOpenDevMode,
}: PublicSchoolSiteProps) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const isAr = locale === 'ar';
  const ArrowIcon = isAr ? ArrowLeft : ArrowRight;

  return (
    <div className="min-h-screen bg-[#FAF9F6] text-slate-900">
      {/* 3-Zone Top Bar Contract */}
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-6 px-4 sm:px-6 lg:px-8">
          {/* Zone 1: Brand Wordmark */}
          <button
            type="button"
            onClick={() => onNavigate('/')}
            className="flex items-center gap-3 text-start shrink-0"
          >
            <span
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-white"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <GraduationCap className="h-5 w-5" aria-hidden="true" />
            </span>
            <span className="font-display text-base font-bold tracking-tight text-slate-900 whitespace-nowrap">
              {isAr ? brand.nameAr : brand.nameEn}
            </span>
          </button>

          {/* Zone 2: Primary Navigation (4 concise links) */}
          <nav
            aria-label={isAr ? 'التنقل الرئيسي' : 'Primary navigation'}
            className="hidden items-center gap-8 md:flex"
          >
            <a
              href="#programs"
              className="text-sm font-medium text-slate-600 transition-colors hover:text-slate-900 whitespace-nowrap"
            >
              {isAr ? 'البرامج الأكاديمية' : 'Programs'}
            </a>
            <a
              href="#campus"
              className="text-sm font-medium text-slate-600 transition-colors hover:text-slate-900 whitespace-nowrap"
            >
              {isAr ? 'الحرم المدرسي' : 'Campus Life'}
            </a>
            <a
              href="#news"
              className="text-sm font-medium text-slate-600 transition-colors hover:text-slate-900 whitespace-nowrap"
            >
              {isAr ? 'الأخبار والإعلانات' : 'Announcements'}
            </a>
            <button
              type="button"
              onClick={() => onNavigate('/login')}
              className="text-sm font-medium text-slate-600 transition-colors hover:text-slate-900 whitespace-nowrap"
            >
              {isAr ? 'بوابة الدخول' : 'Portal Login'}
            </button>
          </nav>

          {/* Zone 3: Language Switch + Primary CTA */}
          <div className="flex items-center gap-3 shrink-0">
            <button
              type="button"
              onClick={onToggleLocale}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 whitespace-nowrap"
            >
              <Globe className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'English' : 'العربية'}</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate('/apply')}
              className="hidden rounded-lg px-4 py-2 text-xs font-semibold text-white transition-opacity hover:opacity-95 whitespace-nowrap sm:inline-flex items-center gap-1.5"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <span>{isAr ? 'سجل الآن' : 'Apply Now'}</span>
            </button>
            <button
              type="button"
              aria-label={isAr ? 'فتح القائمة' : 'Toggle menu'}
              onClick={() => setMobileNavOpen((prev) => !prev)}
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 md:hidden"
            >
              {mobileNavOpen ? (
                <X className="h-5 w-5" aria-hidden="true" />
              ) : (
                <Menu className="h-5 w-5" aria-hidden="true" />
              )}
            </button>
          </div>
        </div>

        {mobileNavOpen && (
          <div className="border-t border-slate-200 bg-white px-4 py-4 md:hidden">
            <div className="flex flex-col gap-3">
              <a
                href="#programs"
                onClick={() => setMobileNavOpen(false)}
                className="py-1 text-sm font-medium text-slate-700"
              >
                {isAr ? 'البرامج الأكاديمية' : 'Programs'}
              </a>
              <a
                href="#campus"
                onClick={() => setMobileNavOpen(false)}
                className="py-1 text-sm font-medium text-slate-700"
              >
                {isAr ? 'الحرم المدرسي' : 'Campus Life'}
              </a>
              <a
                href="#news"
                onClick={() => setMobileNavOpen(false)}
                className="py-1 text-sm font-medium text-slate-700"
              >
                {isAr ? 'الأخبار والإعلانات' : 'Announcements'}
              </a>
              <div className="flex items-center gap-3 pt-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => {
                    setMobileNavOpen(false);
                    onNavigate('/login');
                  }}
                  className="flex-1 rounded-lg border border-slate-300 px-4 py-2.5 text-xs font-semibold text-slate-800"
                >
                  {isAr ? 'تسجيل الدخول' : 'Portal Login'}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setMobileNavOpen(false);
                    onNavigate('/apply');
                  }}
                  className="flex-1 rounded-lg px-4 py-2.5 text-xs font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  {isAr ? 'التقديم الإلكتروني' : 'Apply Now'}
                </button>
              </div>
            </div>
          </div>
        )}
      </header>

      {/* Editorial Asymmetric Hero */}
      <section className="mx-auto max-w-7xl px-4 pt-10 pb-16 sm:px-6 lg:px-8 lg:pt-14 lg:pb-20">
        <div className="grid items-center gap-10 lg:grid-cols-12">
          <div className="space-y-6 lg:col-span-6">
            <p
              className="text-xs font-semibold tracking-widest uppercase"
              style={{ color: 'var(--brand-accent)' }}
            >
              {isAr
                ? `${brand.sector === 'PUBLIC' ? 'مؤسسة تعليمية حكومية' : 'أكاديمية ثنائية اللغة'} · العام الدراسي 2026–2027`
                : `${brand.sector === 'PUBLIC' ? 'Public Education District' : 'Bilingual Accredited Campus'} · Academic Year 2026–2027`}
            </p>
            <h1 className="font-display text-3xl font-extrabold leading-[1.15] tracking-tight text-slate-900 sm:text-5xl">
              {isAr ? brand.heroTitleAr : brand.heroTitleEn}
            </h1>
            <p className="max-w-xl text-base leading-relaxed text-slate-600 sm:text-lg">
              {isAr ? brand.heroSubtitleAr : brand.heroSubtitleEn}
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="button"
                onClick={() => onNavigate('/apply')}
                className="inline-flex items-center gap-2 rounded-lg px-6 py-3 text-sm font-semibold text-white shadow-sm transition-opacity hover:opacity-95"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <span>{isAr ? 'ابدأ طلب القبول الإلكتروني' : 'Start Online Admission'}</span>
                <ArrowIcon className="h-4 w-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => onNavigate('/login')}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-6 py-3 text-sm font-semibold text-slate-800 transition-colors hover:bg-slate-50"
              >
                <span>{isAr ? 'دخول الإدارة وأولياء الأمور' : 'Staff & Parent Portal'}</span>
              </button>
            </div>

            <div className="grid grid-cols-3 gap-6 border-t border-slate-200 pt-6">
              <div>
                <div className="font-display text-2xl font-bold text-slate-900 tabular-nums">
                  1,240+
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {isAr ? 'طالب وطالبة' : 'Enrolled Students'}
                </div>
              </div>
              <div>
                <div className="font-display text-2xl font-bold text-slate-900 tabular-nums">
                  35
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {isAr ? 'شعبة ومسار دراسي' : 'Grade Sections'}
                </div>
              </div>
              <div>
                <div className="font-display text-2xl font-bold text-slate-900 tabular-nums">
                  98.4%
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {isAr ? 'معدل الانضباط والحضور' : 'Attendance Rate'}
                </div>
              </div>
            </div>
          </div>

          <div className="lg:col-span-6">
            <div className="overflow-hidden rounded-2xl border border-slate-200/80 bg-slate-200 shadow-sm">
              <img
                src={campusHeroImg}
                alt={
                  isAr
                    ? 'الساحة الرئيسية لحرم أكاديمية المستقبل النموذجية'
                    : 'Main sunlit courtyard of the academy campus'
                }
                referrerPolicy="no-referrer"
                className="aspect-[16/10] w-full object-cover"
              />
            </div>
          </div>
        </div>
      </section>

      {/* Academic Programs Showcase */}
      <section id="programs" className="border-t border-slate-200/80 bg-white py-16 sm:py-20">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="max-w-2xl space-y-3">
            <p
              className="text-xs font-semibold tracking-widest uppercase"
              style={{ color: 'var(--brand-accent)' }}
            >
              {isAr ? 'المسارات والمراحل الدراسية' : 'Academic Pathways'}
            </p>
            <h2 className="font-display text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
              {isAr
                ? 'منهجية متدرجة من التمهيدي حتى التعليم الجامعي'
                : 'Structured Progression from Early Years to Higher Studies'}
            </h2>
            <p className="text-sm leading-relaxed text-slate-600 sm:text-base">
              {isAr ? brand.aboutAr : brand.aboutEn}
            </p>
          </div>

          <div className="mt-10 grid gap-8 lg:grid-cols-2">
            <article className="overflow-hidden rounded-xl border border-slate-200 bg-[#FAF9F6]">
              <div className="aspect-[4/3] w-full overflow-hidden bg-slate-200">
                <img
                  src={stemLabImg}
                  alt={
                    isAr
                      ? 'مختبر العلوم والروبوتيك في المدرسة'
                      : 'Students working in the modern STEM and robotics laboratory'
                  }
                  referrerPolicy="no-referrer"
                  className="h-full w-full object-cover"
                />
              </div>
              <div className="space-y-3 p-6 sm:p-8">
                <div className="text-xs font-semibold text-slate-500">
                  {isAr ? 'الصفوف 1–12 · شعب منفصلة للبنين والبنات' : 'Grades 1–12 · Separated Boys & Girls Sections'}
                </div>
                <h3 className="font-display text-xl font-bold text-slate-900">
                  {isAr
                    ? 'مسار العلوم والرياضيات والروبوتيك (STEM)'
                    : 'Bilingual STEM, Robotics & Applied Sciences'}
                </h3>
                <p className="text-sm leading-relaxed text-slate-600">
                  {isAr
                    ? 'تعلم تطبيقي داخل المختبرات بإشراف معلمين متخصصين، مع تقارير أداء أكاديمي فصلية وشهادات معتمدة ثنائية اللغة.'
                    : 'Hands-on laboratory discovery led by specialist faculty, paired with structured assessments and instant bilingual report cards.'}
                </p>
              </div>
            </article>

            <article
              id="campus"
              className="overflow-hidden rounded-xl border border-slate-200 bg-[#FAF9F6]"
            >
              <div className="aspect-[4/3] w-full overflow-hidden bg-slate-200">
                <img
                  src={libraryHallImg}
                  alt={
                    isAr
                      ? 'المكتبة المركزية وقاعة المطالعة'
                      : 'Sunlit school library and research hall'
                  }
                  referrerPolicy="no-referrer"
                  className="h-full w-full object-cover"
                />
              </div>
              <div className="space-y-3 p-6 sm:p-8">
                <div className="text-xs font-semibold text-slate-500">
                  {isAr ? 'المكتبة المركزية والإرشاد الأكاديمي' : 'Research Library & Academic Advising'}
                </div>
                <h3 className="font-display text-xl font-bold text-slate-900">
                  {isAr
                    ? 'اللغات والعلوم الإنسانية والمهارات القيادية'
                    : 'Bilingual Humanities, Debate & University Readiness'}
                </h3>
                <p className="text-sm leading-relaxed text-slate-600">
                  {isAr
                    ? 'مكتبة حديثة تضم آلاف العناوين العربية والإنجليزية مع نظام إعارة رقمي وبرنامج إرشاد فردي لكل طالب.'
                    : 'A dedicated research hall with thousands of Arabic and English volumes, digital ISBN catalog tracking, and individualized mentoring.'}
                </p>
              </div>
            </article>
          </div>
        </div>
      </section>

      {/* School Announcements */}
      <section id="news" className="border-t border-slate-200/80 bg-[#FAF9F6] py-16 sm:py-20">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <div>
              <p
                className="text-xs font-semibold tracking-widest uppercase"
                style={{ color: 'var(--brand-accent)' }}
              >
                {isAr ? 'آخر المستجدات' : 'Campus Bulletin'}
              </p>
              <h2 className="mt-2 font-display text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
                {isAr ? 'أخبار وإعلانات المدرسة' : 'School News & Announcements'}
              </h2>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('/apply')}
              className="inline-flex items-center gap-1.5 text-sm font-semibold hover:underline"
              style={{ color: 'var(--brand-primary)' }}
            >
              <span>{isAr ? 'تقديم طلب التحاق جديد' : 'Submit an admission application'}</span>
              <ArrowIcon className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <div className="mt-10 grid gap-6 md:grid-cols-3">
            {ANNOUNCEMENTS.map((item) => (
              <article
                key={item.id}
                className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-6"
              >
                <div className="space-y-3">
                  <div className="flex items-center gap-2 text-xs text-slate-500">
                    <Calendar className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{isAr ? item.dateAr : item.dateEn}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-medium text-slate-700">
                      {isAr ? item.categoryAr : item.categoryEn}
                    </span>
                  </div>
                  <h3 className="font-display text-base font-bold leading-snug text-slate-900">
                    {isAr ? item.titleAr : item.titleEn}
                  </h3>
                  <p className="text-sm leading-relaxed text-slate-600">
                    {isAr ? item.summaryAr : item.summaryEn}
                  </p>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* Admissions Callout Band */}
      <section className="py-12 sm:py-16">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div
            className="flex flex-col items-start justify-between gap-8 rounded-2xl p-8 text-white sm:p-12 lg:flex-row lg:items-center"
            style={{ backgroundColor: 'var(--brand-primary)' }}
          >
            <div className="max-w-2xl space-y-2">
              <h2 className="font-display text-2xl font-bold sm:text-3xl">
                {isAr
                  ? 'هل تخطط لتسجيل أبنائك للعام الدراسي 2026–2027؟'
                  : 'Planning Enrollment for the 2026–2027 Academic Year?'}
              </h2>
              <p className="text-sm text-white/85 sm:text-base">
                {isAr
                  ? 'أكمل طلب الالتحاق الإلكتروني في ثلاث خطوات بسيطة واحصل على رقم مرجعي فوري للمتابعة مع مكتب القبول.'
                  : 'Complete our three-step online application in minutes and receive an instant reference code tracked by our registrar team.'}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3 shrink-0">
              <button
                type="button"
                onClick={() => onNavigate('/apply')}
                className="rounded-lg bg-white px-6 py-3 text-sm font-semibold text-slate-900 transition-colors hover:bg-slate-100 whitespace-nowrap"
              >
                {isAr ? 'التقديم الإلكتروني' : 'Apply Online'}
              </button>
              <button
                type="button"
                onClick={() => onNavigate('/login')}
                className="rounded-lg border border-white/35 px-6 py-3 text-sm font-semibold text-white transition-colors hover:bg-white/10 whitespace-nowrap"
              >
                {isAr ? 'دخول البوابات' : 'Sign In to Portals'}
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Institutional Footer */}
      <footer className="border-t border-slate-200 bg-white">
        <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
          <div className="grid gap-8 md:grid-cols-3">
            <div className="space-y-3">
              <div className="font-display text-base font-bold text-slate-900">
                {isAr ? brand.nameAr : brand.nameEn}
              </div>
              <p className="text-sm text-slate-600">
                {isAr ? brand.heroSubtitleAr : brand.heroSubtitleEn}
              </p>
            </div>

            <div className="space-y-2 text-sm text-slate-600">
              <div className="font-semibold text-slate-900">
                {isAr ? 'التواصل والعنوان' : 'Campus Contact'}
              </div>
              <div className="flex items-center gap-2">
                <MapPin className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                <span>{isAr ? brand.addressAr : brand.addressEn}</span>
              </div>
              <div className="flex items-center gap-2">
                <Phone className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                <span dir="ltr">{brand.contactPhone}</span>
              </div>
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                <span>{brand.contactEmail}</span>
              </div>
            </div>

            <div className="space-y-2 text-sm">
              <div className="font-semibold text-slate-900">
                {isAr ? 'البوابات الإلكترونية' : 'Quick Access'}
              </div>
              <div className="flex flex-col items-start gap-1.5 text-slate-600">
                <button
                  type="button"
                  onClick={() => onNavigate('/apply')}
                  className="hover:text-slate-900 hover:underline"
                >
                  {isAr ? 'تقديم طلب قبول جديد' : 'Online Admissions'}
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('/login')}
                  className="hover:text-slate-900 hover:underline"
                >
                  {isAr ? 'تسجيل الدخول وتبديل الأدوار' : 'Portal Sign-In & Role Switcher'}
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('/portal')}
                  className="hover:text-slate-900 hover:underline"
                >
                  {isAr ? 'بوابة ولي الأمر والطالب' : 'Parent & Student Portal'}
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('/dashboard')}
                  className="hover:text-slate-900 hover:underline"
                >
                  {isAr ? 'لوحة إدارة المدرسة والكادر' : 'School Administration Workspace'}
                </button>
              </div>
            </div>
          </div>

          {/* Quiet Demo Controls & Optional Platform Attribution */}
          <div className="mt-10 flex flex-col items-start justify-between gap-4 border-t border-slate-200 pt-6 text-xs text-slate-500 sm:flex-row sm:items-center">
            <div>
              {brand.hidePlatformBranding
                ? `© 2026 ${isAr ? brand.nameAr : brand.nameEn}`
                : isAr
                  ? `© 2026 ${brand.nameAr} · مدعوم بنظام إدارة المدارس السحابي`
                  : `© 2026 ${brand.nameEn} · Powered by School ERP Cloud`}
            </div>

            <div className="flex flex-wrap items-center gap-4">
              <label className="inline-flex items-center gap-1.5 text-slate-600">
                <Building2 className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                <span className="sr-only">{isAr ? 'اختر المدرسة' : 'Switch school'}</span>
                <select
                  aria-label={isAr ? 'تبديل المدرسة' : 'Switch school tenant'}
                  value={brand.slug}
                  onChange={(e) => onSelectPreset(e.target.value)}
                  className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-medium text-slate-700"
                >
                  {allPresets.map((preset) => (
                    <option key={preset.slug} value={preset.slug}>
                      {isAr ? preset.nameAr : preset.nameEn}
                    </option>
                  ))}
                </select>
              </label>

              <button
                type="button"
                onClick={onOpenDevMode}
                className="inline-flex items-center gap-1.5 text-slate-500 transition-colors hover:text-slate-900"
              >
                <Terminal className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'وضع المطور (البنية التحتية)' : 'Platform Internals (Dev Mode)'}</span>
              </button>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
