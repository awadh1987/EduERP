import { useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Building2,
  Calendar,
  Cpu,
  Database,
  Globe,
  GraduationCap,
  Layers,
  Mail,
  MapPin,
  Menu,
  Phone,
  Radio,
  WifiOff,
  X,
} from 'lucide-react';
import stemLabImg from '../../assets/images/stem_lab_program_1798129785223.jpg';
import libraryHallImg from '../../assets/images/school_library_hall_1798129786036.jpg';
import type {
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';
import type { LandingMotionConfig } from '../../utils/phaseE91LandingMotionLogic';
import { ActionButton } from './ActionButton';
import { PanoramicDeckLanding } from './PanoramicDeckLanding';
import { ThemeSwitcher } from './ThemeEngineContext';

interface PublicSchoolSiteProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  landingScope: 'platform' | 'tenant';
  onSelectLandingScope: (scope: 'platform' | 'tenant') => void;
  brand: SchoolBrandPreset;
  allPresets: SchoolBrandPreset[];
  onSelectPreset: (id: string) => void;
  platformMotionConfig: LandingMotionConfig;
  tenantMotionConfig: LandingMotionConfig;
  localMediaPreviews?: Record<string, string>;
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

const PLATFORM_PILLARS = [
  {
    id: 'pillar-isolation',
    num: '01.',
    icon: Database,
    titleEn: 'Database-per-Tenant Sovereignty',
    titleAr: 'سيادة البيانات بقاعدة مستقلة لكل مدرسة',
    bodyEn:
      'Every school runs on its own isolated PostgreSQL schema routed via PgBouncer, with optional external dedicated hosts and automated AES-256 GFS backups.',
    bodyAr:
      'تعمل كل مدرسة على قاعدة بيانات PostgreSQL معزولة تماماً عبر PgBouncer مع دعم الخوادم الخارجية والنسخ الاحتياطي المشفّر.',
  },
  {
    id: 'pillar-lms',
    num: '02.',
    icon: Radio,
    titleEn: 'Online Learning, SCORM & Live Jitsi',
    titleAr: 'التعليم الإلكتروني والفصول المباشرة عبر Jitsi',
    bodyEn:
      'Deliver live video classrooms, SCORM interactive modules, and proctored remote exams wired directly to bilingual gradebooks and attendance.',
    bodyAr:
      'فصول مرئية مباشرة ووحدات تعليمية تفاعلية واختبارات عن بُعد بمراقبة ذكية متصلة مباشرة بسجل الدرجات والحضور.',
  },
  {
    id: 'pillar-ai',
    num: '03.',
    icon: Cpu,
    titleEn: 'Maker-Checker Governed AI Copilot',
    titleAr: 'مساعد ذكي محكوم بمسارات الاعتماد والتدقيق',
    bodyEn:
      'Gemini and local Ollama assistants draft curricula, summarize financial variances, and route every proposed mutation through multi-stage approvals.',
    bodyAr:
      'مساعدون عبر Gemini و Ollama لصياغة المناهج وتحليل الفروقات المالية مع إخضاع كل تعديل لمحرك الاعتمادات.',
  },
  {
    id: 'pillar-edge',
    num: '04.',
    icon: WifiOff,
    titleEn: 'Offline Campus Edge (.apk / .exe)',
    titleAr: 'تشغيل محلي بدون إنترنت (.apk / .exe)',
    bodyEn:
      'Keep attendance, canteen POS, and exam grading running during connectivity drops on Android tablets or Windows edge nodes with signed delta sync.',
    bodyAr:
      'استمرارية تسجيل الحضور والمقصف والاختبارات عند انقطاع الاتصال عبر الأندرويد وويندوز مع مزامنة آمنة فور عودة الشبكة.',
  },
];

export function PublicSchoolSite({
  locale,
  onToggleLocale,
  landingScope,
  onSelectLandingScope,
  brand,
  allPresets,
  onSelectPreset,
  platformMotionConfig,
  tenantMotionConfig,
  localMediaPreviews,
  onNavigate,
}: PublicSchoolSiteProps) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const isAr = locale === 'ar';
  const isPlatform = landingScope === 'platform';
  const ArrowIcon = isAr ? ArrowLeft : ArrowRight;

  const activeConfig = isPlatform ? platformMotionConfig : tenantMotionConfig;
  const brandTitle = isPlatform
    ? isAr
      ? 'سحابة التعليم المدرسي'
      : 'School Education Cloud'
    : isAr
      ? brand.nameAr
      : brand.nameEn;

  return (
    <div
      data-landing-scope={landingScope}
      className="min-h-screen bg-[#FAF9F6] text-slate-900"
    >
      {/* 3-Zone Top Bar Contract */}
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-6 px-4 sm:px-6 lg:px-8">
          {/* Zone 1: Single-line Brand Wordmark (Platform vs. Tenant Isolated) */}
          <button
            type="button"
            onClick={() => onNavigate('/')}
            className="flex items-center gap-3 text-start shrink-0"
          >
            <span
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-white"
              style={{
                backgroundColor: isPlatform
                  ? 'var(--theme-cta-primary, #6366f1)'
                  : 'var(--brand-primary)',
              }}
            >
              {isPlatform ? (
                <Layers className="h-5 w-5" aria-hidden="true" />
              ) : (
                <GraduationCap className="h-5 w-5" aria-hidden="true" />
              )}
            </span>
            <span className="font-display text-base font-bold tracking-tight text-slate-900 whitespace-nowrap">
              {brandTitle}
            </span>
          </button>

          {/* Zone 2: Primary Navigation (4 concise single-line links) */}
          <nav
            aria-label={isAr ? 'التنقل الرئيسي' : 'Primary navigation'}
            className="hidden items-center gap-8 md:flex"
          >
            {isPlatform ? (
              <>
                <a
                  href="#architecture"
                  className="text-sm font-medium text-slate-600 transition-colors hover:text-slate-900 whitespace-nowrap"
                >
                  {isAr ? 'القدرات الأساسية' : 'Capabilities'}
                </a>
                <a
                  href="#metrics"
                  className="text-sm font-medium text-slate-600 transition-colors hover:text-slate-900 whitespace-nowrap"
                >
                  {isAr ? 'الموثوقية والأداء' : 'Reliability'}
                </a>
                <button
                  type="button"
                  onClick={() => onNavigate('/register-school')}
                  className="text-sm font-medium text-indigo-600 transition-colors hover:text-indigo-800 whitespace-nowrap"
                >
                  {isAr ? 'سجّل مدرستك' : 'Register School'}
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('/super-admin')}
                  className="text-sm font-medium text-slate-600 transition-colors hover:text-slate-900 whitespace-nowrap"
                >
                  {isAr ? 'لوحة Super Admin' : 'Super Admin'}
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('/login')}
                  className="text-sm font-medium text-slate-600 transition-colors hover:text-slate-900 whitespace-nowrap"
                >
                  {isAr ? 'تسجيل الدخول' : 'Portal Login'}
                </button>
              </>
            ) : (
              <>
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
              </>
            )}
          </nav>

          {/* Zone 3: Theme Switcher + Language Switch + Primary CTA */}
          <div className="flex items-center gap-2.5 shrink-0">
            <ThemeSwitcher locale={locale} compact />
            <button
              type="button"
              onClick={onToggleLocale}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 whitespace-nowrap"
            >
              <Globe className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'English' : 'العربية'}</span>
            </button>
            <ActionButton
              variant="primary"
              pill
              onAction={() => onNavigate(isPlatform ? '/register-school' : '/apply')}
              className="hidden sm:inline-flex px-4 py-2"
            >
              {isPlatform
                ? isAr
                  ? 'سجّل مدرستك الآن'
                  : 'Register Your School'
                : isAr
                  ? 'سجل الآن'
                  : 'Apply Now'}
            </ActionButton>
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
              {isPlatform ? (
                <>
                  <a
                    href="#architecture"
                    onClick={() => setMobileNavOpen(false)}
                    className="py-1 text-sm font-medium text-slate-700"
                  >
                    {isAr ? 'القدرات الأساسية' : 'Capabilities'}
                  </a>
                  <button
                    type="button"
                    onClick={() => {
                      setMobileNavOpen(false);
                      onNavigate('/super-admin');
                    }}
                    className="py-1 text-start text-sm font-medium text-slate-700"
                  >
                    {isAr ? 'لوحة Super Admin' : 'Super Admin Console'}
                  </button>
                </>
              ) : (
                <>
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
                </>
              )}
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
                    onNavigate(isPlatform ? '/register-school' : '/apply');
                  }}
                  className="flex-1 rounded-lg px-4 py-2.5 text-xs font-semibold text-white"
                  style={{
                    backgroundColor: isPlatform
                      ? 'var(--theme-cta-primary, #6366f1)'
                      : 'var(--brand-primary)',
                  }}
                >
                  {isPlatform
                    ? isAr
                      ? 'سجّل مدرستك'
                      : 'Register School'
                    : isAr
                      ? 'التقديم الإلكتروني'
                      : 'Apply Now'}
                </button>
              </div>
            </div>
          </div>
        )}
      </header>

      {/* Phase E9.2 Cinematic PowerPoint-Style & Panoramic Motion Hero Deck */}
      <PanoramicDeckLanding
        config={activeConfig}
        locale={locale}
        scope={landingScope}
        localMediaPreviews={localMediaPreviews}
        onNavigate={onNavigate}
        secondaryCta={
          isPlatform
            ? {
                labelEn: 'Register Your School',
                labelAr: 'سجّل مدرستك الآن',
                href: '/register-school',
              }
            : {
                labelEn: 'Staff, Parent & Student Portal',
                labelAr: 'بوابة الإدارة وأولياء الأمور والطلاب',
                href: '/login',
              }
        }
      />

      {/* Platform-Specific Content Sections (School Education Cloud Root: edu-ye.online) */}
      {isPlatform ? (
        <>
          {/* Live Stats Strip */}
          <section
            id="metrics"
            className="border-b border-slate-200/80 bg-white py-10 sm:py-12"
          >
            <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
              <div className="grid grid-cols-2 gap-6 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
                  <div className="font-display text-2xl font-extrabold text-slate-900 tabular-nums sm:text-3xl">
                    100%
                  </div>
                  <div className="mt-1 text-xs font-semibold text-slate-600">
                    {isAr ? 'قاعدة بيانات مستقلة لكل مدرسة' : 'Database-per-Tenant Isolation'}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
                  <div className="font-display text-2xl font-extrabold text-slate-900 tabular-nums sm:text-3xl">
                    27+
                  </div>
                  <div className="mt-1 text-xs font-semibold text-slate-600">
                    {isAr ? 'وحدة ERP وتعليم إلكتروني متكاملة' : 'Integrated ERP & LMS Modules'}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
                  <div className="font-display text-2xl font-extrabold text-slate-900 tabular-nums sm:text-3xl">
                    .apk / .exe
                  </div>
                  <div className="mt-1 text-xs font-semibold text-slate-600">
                    {isAr ? 'مزامنة محلية بدون إنترنت' : 'Offline Campus Edge Sync'}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
                  <div className="font-display text-2xl font-extrabold text-slate-900 tabular-nums sm:text-3xl">
                    RTL / LTR
                  </div>
                  <div className="mt-1 text-xs font-semibold text-slate-600">
                    {isAr ? 'دعم كامل للعربية والإنجليزية' : 'Native Arabic & English Parity'}
                  </div>
                </div>
              </div>
            </div>
          </section>

          {/* School Education Cloud Capabilities Grid */}
          <section id="architecture" className="py-16 sm:py-20">
            <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
              <div className="max-w-2xl space-y-2.5">
                <p className="text-xs font-semibold tracking-widest uppercase text-indigo-500">
                  {isAr ? 'منصة سحابية موحدة للمدارس والجامعات' : 'Multi-Tenant Education Architecture'}
                </p>
                <h2 className="font-display text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl [text-wrap:balance]">
                  {isAr
                    ? 'بنية مؤسسية متكاملة تجمع الإدارة المالية والأكاديمية والذكاء الاصطناعي'
                    : 'Built for K-12 Networks, Colleges, and National School Districts'}
                </h2>
              </div>

              <div className="mt-10 grid gap-6 md:grid-cols-2">
                {PLATFORM_PILLARS.map((pillar) => {
                  const Icon = pillar.icon;
                  return (
                    <article
                      key={pillar.id}
                      className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-7 space-y-3"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-mono text-xs font-bold text-indigo-500">
                          {pillar.num}
                        </span>
                        <Icon className="h-5 w-5 text-slate-500" aria-hidden="true" />
                      </div>
                      <h3 className="font-display text-lg font-bold text-slate-900">
                        {isAr ? pillar.titleAr : pillar.titleEn}
                      </h3>
                      <p className="text-sm leading-relaxed text-slate-600">
                        {isAr ? pillar.bodyAr : pillar.bodyEn}
                      </p>
                    </article>
                  );
                })}
              </div>
            </div>
          </section>

          {/* School Education Cloud Platform Conversion Band */}
          <section className="pb-16">
            <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
              <div
                className="flex flex-col items-start justify-between gap-8 rounded-2xl p-8 text-white sm:p-12 lg:flex-row lg:items-center"
                style={{
                  background:
                    'linear-gradient(135deg, #312e81 0%, #1e1b4b 55%, #0f172a 100%)',
                }}
              >
                <div className="max-w-2xl space-y-2">
                  <h2 className="font-display text-2xl font-bold sm:text-3xl">
                    {isAr
                      ? 'جهّز مدرستك أو جامعتك على سحابة التعليم المدرسي بقاعدة بيانات معزولة خلال دقائق'
                      : 'Launch an Isolated School Tenant on School Education Cloud in Minutes'}
                  </h2>
                  <p className="text-sm text-white/85 sm:text-base">
                    {isAr
                      ? 'إدارة كاملة للقبول والمالية والرواتب والتعليم الإلكتروني والاعتمادات بهوية مدرستك الخاصة.'
                      : 'White-label domains, isolated logos & favicons, double-entry finance, and real-time parent portals out of the box.'}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-3 shrink-0">
                  <button
                    type="button"
                    onClick={() => onNavigate('/super-admin')}
                    className="rounded-full bg-white px-6 py-3 text-sm font-semibold text-slate-900 transition-colors hover:bg-slate-100 whitespace-nowrap"
                  >
                    {isAr ? 'لوحة Super Admin' : 'Super Admin Console'}
                  </button>
                  <button
                    type="button"
                    onClick={() => onNavigate('/login')}
                    className="rounded-full border border-white/35 px-6 py-3 text-sm font-semibold text-white transition-colors hover:bg-white/10 whitespace-nowrap"
                  >
                    {isAr ? 'دخول البوابات' : 'Portal Login'}
                  </button>
                  <button
                    type="button"
                    onClick={() => onNavigate('/apply')}
                    className="rounded-full border border-amber-400/50 bg-amber-500/20 px-6 py-3 text-sm font-semibold text-amber-200 transition-colors hover:bg-amber-500/30 whitespace-nowrap"
                  >
                    {isAr ? 'اطلب عرضاً' : 'Request Demo'}
                  </button>
                </div>
              </div>
            </div>
          </section>
        </>
      ) : (
        <>
          {/* Tenant Quick Stats Strip */}
          <section className="border-b border-slate-200/80 bg-white py-8">
            <div className="mx-auto grid max-w-7xl grid-cols-3 gap-6 px-4 sm:px-6 lg:px-8">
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
          </section>

          {/* Academic Programs Showcase */}
          <section id="programs" className="border-b border-slate-200/80 bg-white py-16 sm:py-20">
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
                      loading="lazy"
                      className="h-full w-full object-cover"
                    />
                  </div>
                  <div className="space-y-3 p-6 sm:p-8">
                    <div className="text-xs font-semibold text-slate-500">
                      {isAr
                        ? 'الصفوف 1–12 · شعب منفصلة للبنين والبنات'
                        : 'Grades 1–12 · Separated Boys & Girls Sections'}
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
                      loading="lazy"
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
          <section id="news" className="bg-[#FAF9F6] py-16 sm:py-20">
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
                    className="rounded-full bg-white px-6 py-3 text-sm font-semibold text-slate-900 transition-colors hover:bg-slate-100 whitespace-nowrap"
                  >
                    {isAr ? 'التقديم الإلكتروني' : 'Apply Online'}
                  </button>
                  <button
                    type="button"
                    onClick={() => onNavigate('/login')}
                    className="rounded-full border border-white/35 px-6 py-3 text-sm font-semibold text-white transition-colors hover:bg-white/10 whitespace-nowrap"
                  >
                    {isAr ? 'دخول البوابات' : 'Sign In to Portals'}
                  </button>
                </div>
              </div>
            </div>
          </section>
        </>
      )}

      {/* Institutional / Platform Footer */}
      <footer className="border-t border-slate-200 bg-white">
        <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
          <div className="grid gap-8 md:grid-cols-3">
            <div className="space-y-3">
              <div className="font-display text-base font-bold text-slate-900">
                {brandTitle}
              </div>
              <p className="text-sm text-slate-600">
                {isPlatform
                  ? isAr
                    ? 'منصة سحابية متعددة المدارس مع عزل تام لقواعد البيانات، التعليم الإلكتروني، المساعد الذكي، والتشغيل المحلي.'
                    : 'Multi-tenant school & university cloud ERP with dedicated PostgreSQL isolation, LMS, AI Copilot, and Offline Edge.'
                  : isAr
                    ? brand.heroSubtitleAr
                    : brand.heroSubtitleEn}
              </p>
            </div>

            <div className="space-y-2 text-sm text-slate-600">
              <div className="font-semibold text-slate-900">
                {isPlatform
                  ? isAr
                    ? 'التواصل والدعم الفني'
                    : 'Platform Operations'
                  : isAr
                    ? 'التواصل والعنوان'
                    : 'Campus Contact'}
              </div>
              <div className="flex items-center gap-2">
                <MapPin className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                <span>
                  {isPlatform
                    ? 'edu-ye.online'
                    : isAr
                      ? brand.addressAr
                      : brand.addressEn}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <Phone className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                <span dir="ltr">{isPlatform ? '+967 1 500 900' : brand.contactPhone}</span>
              </div>
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                <span>{isPlatform ? 'platform@edu-ye.online' : brand.contactEmail}</span>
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
                  {isAr ? 'تسجيل الدخول إلى البوابات' : 'Portal Sign-In'}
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
                <button
                  type="button"
                  onClick={() => onNavigate('/register-school')}
                  className="text-sm font-medium text-indigo-600 transition-colors hover:text-indigo-800 whitespace-nowrap"
                >
                  {isAr ? 'سجّل مدرستك' : 'Register School'}
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('/super-admin')}
                  className="hover:text-slate-900 hover:underline"
                >
                  {isAr ? 'لوحة إدارة المنصة (Super Admin)' : 'School Education Cloud Super Admin'}
                </button>
              </div>
            </div>
          </div>

          {/* Quiet Attribution & Dual-Context (School Education Cloud vs. School Tenant) Switcher */}
          <div className="mt-10 flex flex-col items-start justify-between gap-4 border-t border-slate-200 pt-6 text-xs text-slate-500 sm:flex-row sm:items-center">
            <div>
              {isPlatform
                ? isAr
                  ? '© 2026 سحابة التعليم المدرسي (edu-ye.online)'
                  : '© 2026 School Education Cloud (edu-ye.online)'
                : brand.hidePlatformBranding
                  ? `© 2026 ${isAr ? brand.nameAr : brand.nameEn}`
                  : isAr
                    ? `© 2026 ${brand.nameAr} · مدعوم من سحابة التعليم المدرسي`
                    : `© 2026 ${brand.nameEn} · Powered by School Education Cloud`}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div
                role="group"
                aria-label={isAr ? 'تبديل واجهة العرض' : 'Switch landing context'}
                className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50 p-0.5"
              >
                <button
                  type="button"
                  onClick={() => onSelectLandingScope('platform')}
                  className={`rounded-md px-2.5 py-1 text-xs font-semibold transition-colors whitespace-nowrap ${
                    isPlatform
                      ? 'bg-indigo-600 text-white'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {isAr ? 'سحابة التعليم المدرسي' : 'Education Cloud'}
                </button>
                <button
                  type="button"
                  onClick={() => onSelectLandingScope('tenant')}
                  className={`rounded-md px-2.5 py-1 text-xs font-semibold transition-colors whitespace-nowrap ${
                    !isPlatform
                      ? 'bg-indigo-600 text-white'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {isAr ? 'موقع المدرسة' : 'School Site'}
                </button>
              </div>

              {!isPlatform && (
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
              )}
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
