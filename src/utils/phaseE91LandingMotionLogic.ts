/**
 * Phase E9.1 + E9.2 Pure Logic — Landing Panoramic Motion, PowerPoint Slide Deck
 * Configuration, Path Confinement, RTL Transition Mirroring & Autoplay State Machine.
 *
 * Pure TypeScript (no asset imports or DOM dependencies) for deterministic node:test execution.
 */

export type PresentationMode =
  | 'PANORAMIC_SHOWCASE'
  | 'POWERPOINT_DECK'
  | 'HYBRID_SCROLL_DECK';

export type TransitionPreset =
  | 'MORPH_FADE'
  | 'SLIDE_PUSH'
  | 'CUBE_3D'
  | 'CURTAIN_WIPE'
  | 'ZOOM_PANORAMA';

export type EffectiveTransitionPreset = TransitionPreset | 'REDUCED_FADE';

export type PanoramicMotionMode =
  | 'KEN_BURNS'
  | 'HORIZONTAL_PAN'
  | 'PARALLAX_DEPTH';

export type SlideMediaType = 'PANORAMA_IMAGE' | 'VIDEO_LOOP';

export interface PanoramicMotionSettings {
  enabled: boolean;
  mode: PanoramicMotionMode;
  speed_seconds: number;
  auto_play: boolean;
  interval_ms: number;
}

export interface LandingSlideItem {
  id: string;
  order: number;
  title_en: string;
  title_ar: string;
  subtitle_en: string;
  subtitle_ar: string;
  badge_en: string;
  badge_ar: string;
  cta_label_en: string;
  cta_label_ar: string;
  cta_href: string | null;
  media_url: string | null;
  media_type: SlideMediaType;
  focal_point: string;
  overlay_opacity: number;
  transition_override: TransitionPreset | null;
}

export interface LandingMotionConfig {
  presentation_mode: PresentationMode;
  transition_preset: TransitionPreset;
  panoramic_motion: PanoramicMotionSettings;
  slides: LandingSlideItem[];
}

export const PRESENTATION_MODE_OPTIONS: ReadonlyArray<{
  value: PresentationMode;
  labelEn: string;
  labelAr: string;
  descEn: string;
  descAr: string;
}> = [
  {
    value: 'HYBRID_SCROLL_DECK',
    labelEn: 'Hybrid Scroll + Deck',
    labelAr: 'عرض هجين (شرائح + أقسام)',
    descEn: 'Cinematic PowerPoint hero deck followed by institutional content sections.',
    descAr: 'عرض شرائح بانورامي في الأعلى متبوعاً بأقسام المؤسسة والإعلانات.',
  },
  {
    value: 'POWERPOINT_DECK',
    labelEn: 'PowerPoint Full Deck',
    labelAr: 'عرض شرائح كامل (PowerPoint)',
    descEn: 'Full-viewport presentation slides with frosted glass playback dock.',
    descAr: 'شرائح تقديمية بملء الشاشة مع شريط تحكم زجاجي متكامل.',
  },
  {
    value: 'PANORAMIC_SHOWCASE',
    labelEn: 'Panoramic Showcase',
    labelAr: 'معرض بانورامي متدفق',
    descEn: 'Wide-angle continuous Ken Burns / horizontal panorama showcase.',
    descAr: 'استعراض بانورامي سينمائي واسع بحركة متواصلة هادئة.',
  },
];

export const TRANSITION_PRESET_OPTIONS: ReadonlyArray<{
  value: TransitionPreset;
  labelEn: string;
  labelAr: string;
}> = [
  { value: 'MORPH_FADE', labelEn: 'Morph Fade', labelAr: 'تلاشي ناعم (Morph)' },
  { value: 'SLIDE_PUSH', labelEn: 'Slide Push', labelAr: 'دفع انزلاقي (Push)' },
  { value: 'CUBE_3D', labelEn: '3D Cube Rotate', labelAr: 'دوران مكعب ثلاثي الأبعاد' },
  { value: 'CURTAIN_WIPE', labelEn: 'Curtain Wipe', labelAr: 'كشف ستائري هندسي' },
  { value: 'ZOOM_PANORAMA', labelEn: 'Zoom Panorama', labelAr: 'تقريب بانورامي سينمائي' },
];

export const PANORAMIC_MOTION_OPTIONS: ReadonlyArray<{
  value: PanoramicMotionMode;
  labelEn: string;
  labelAr: string;
}> = [
  { value: 'KEN_BURNS', labelEn: 'Ken Burns Drift', labelAr: 'حركة Ken Burns الهادئة' },
  { value: 'HORIZONTAL_PAN', labelEn: 'Horizontal Panorama Pan', labelAr: 'انسياب بانورامي أفقي' },
  { value: 'PARALLAX_DEPTH', labelEn: 'Pointer & Scroll Parallax', labelAr: 'عمق بارالاكس تفاعلي' },
];

const TENANT_SLUG_RE = /^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$/;
const SAFE_FILENAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
const ALLOWED_LANDING_EXTS = new Set(['.png', '.jpg', '.jpeg', '.webp', '.mp4', '.webm']);
const FORBIDDEN_HREF_SCHEMES = ['javascript:', 'vbscript:', 'data:', 'file:', 'blob:'];

export function validateSafeCtaHref(href: string | null | undefined): {
  valid: boolean;
  normalized: string | null;
  error?: string;
} {
  if (href == null || href.trim() === '') {
    return { valid: true, normalized: null };
  }
  const raw = href.trim();
  for (let i = 0; i < raw.length; i += 1) {
    const code = raw.charCodeAt(i);
    if (code < 32 || code === 127) {
      return { valid: false, normalized: null, error: 'cta_href contains control characters.' };
    }
  }
  if (raw.includes('\\') || raw.startsWith('//')) {
    return {
      valid: false,
      normalized: null,
      error: 'Protocol-relative or backslash paths are not permitted.',
    };
  }
  const collapsed = raw.replace(/\s+/g, '').toLowerCase();
  for (const scheme of FORBIDDEN_HREF_SCHEMES) {
    if (collapsed.startsWith(scheme)) {
      return {
        valid: false,
        normalized: null,
        error: `Unsafe URL scheme rejected: ${scheme}`,
      };
    }
  }
  if (raw.startsWith('/') || raw.startsWith('#') || collapsed.startsWith('https://') || collapsed.startsWith('http://')) {
    return { valid: true, normalized: raw };
  }
  return {
    valid: false,
    normalized: null,
    error: 'cta_href must start with "/", "#", "https://", or "http://".',
  };
}

export function validateConfinedLandingMediaUrl(
  mediaUrl: string | null | undefined,
  scope: 'platform' | 'tenant',
  tenantSlug?: string,
): { valid: boolean; error?: string } {
  if (mediaUrl == null || mediaUrl.trim() === '') {
    return { valid: true };
  }
  const cleaned = mediaUrl.trim();
  if (cleaned.includes('..') || cleaned.includes('\\') || cleaned.includes('?') || cleaned.includes('#')) {
    return { valid: false, error: 'Media path contains disallowed traversal or query characters.' };
  }

  let expectedPrefix = '/media/platform/landing/';
  if (scope === 'tenant') {
    const slug = (tenantSlug || '').trim().toLowerCase();
    if (!slug || slug === 'platform' || !TENANT_SLUG_RE.test(slug)) {
      return { valid: false, error: 'Invalid tenant slug for landing media confinement.' };
    }
    expectedPrefix = `/media/${slug}/landing/`;
  }

  if (!cleaned.startsWith(expectedPrefix)) {
    return {
      valid: false,
      error: `Media URL must be confined strictly inside ${expectedPrefix}`,
    };
  }

  const filename = cleaned.slice(expectedPrefix.length);
  if (filename.includes('/') || !SAFE_FILENAME_RE.test(filename)) {
    return { valid: false, error: 'Invalid landing media filename.' };
  }
  const dotIdx = filename.lastIndexOf('.');
  const ext = dotIdx >= 0 ? filename.slice(dotIdx).toLowerCase() : '';
  if (!ALLOWED_LANDING_EXTS.has(ext)) {
    return { valid: false, error: `Unsupported media extension '${ext}'.` };
  }
  return { valid: true };
}

export function reorderLandingSlides(
  slides: LandingSlideItem[],
  fromIndex: number,
  toIndex: number,
): LandingSlideItem[] {
  if (
    fromIndex < 0 ||
    toIndex < 0 ||
    fromIndex >= slides.length ||
    toIndex >= slides.length ||
    fromIndex === toIndex
  ) {
    return slides.map((s, idx) => ({ ...s, order: idx }));
  }
  const next = [...slides];
  const [moved] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  return next.map((s, idx) => ({ ...s, order: idx }));
}

export function wrapSlideIndex(currentIndex: number, delta: number, totalSlides: number): number {
  if (totalSlides <= 0) return 0;
  if (totalSlides === 1) return 0;
  const raw = (currentIndex + delta) % totalSlides;
  return raw < 0 ? raw + totalSlides : raw;
}

export interface DirectionalTransitionVector {
  preset: EffectiveTransitionPreset;
  /** Signed direction along the visual reading axis (+1 forward in LTR, mirrored in RTL). */
  visualSign: 1 | -1;
  enterTranslateX: string;
  exitTranslateX: string;
  cubeEnterRotateY: string;
  cubeExitRotateY: string;
  curtainClipFrom: string;
  curtainClipTo: string;
}

/**
 * Compute GPU-composited directional vectors, automatically mirroring horizontal
 * push, 3D cube rotation, and curtain wipe when Arabic RTL (`isRtl = true`) is active.
 */
export function resolveDirectionalTransition(
  preset: EffectiveTransitionPreset,
  stepDirection: 1 | -1,
  isRtl: boolean,
): DirectionalTransitionVector {
  const rtlMultiplier: 1 | -1 = isRtl ? -1 : 1;
  const visualSign: 1 | -1 = (stepDirection * rtlMultiplier) >= 0 ? 1 : -1;

  if (preset === 'REDUCED_FADE') {
    return {
      preset,
      visualSign,
      enterTranslateX: '0%',
      exitTranslateX: '0%',
      cubeEnterRotateY: '0deg',
      cubeExitRotateY: '0deg',
      curtainClipFrom: 'inset(0% 0% 0% 0%)',
      curtainClipTo: 'inset(0% 0% 0% 0%)',
    };
  }

  return {
    preset,
    visualSign,
    enterTranslateX: visualSign > 0 ? '100%' : '-100%',
    exitTranslateX: visualSign > 0 ? '-28%' : '28%',
    cubeEnterRotateY: visualSign > 0 ? '68deg' : '-68deg',
    cubeExitRotateY: visualSign > 0 ? '-68deg' : '68deg',
    curtainClipFrom: visualSign > 0 ? 'inset(0% 0% 0% 100%)' : 'inset(0% 100% 0% 0%)',
    curtainClipTo: 'inset(0% 0% 0% 0%)',
  };
}

export function resolveEffectiveTransition(
  slide: Pick<LandingSlideItem, 'transition_override'>,
  config: Pick<LandingMotionConfig, 'transition_preset'>,
  reducedMotion: boolean,
): EffectiveTransitionPreset {
  if (reducedMotion) {
    return 'REDUCED_FADE';
  }
  return slide.transition_override ?? config.transition_preset;
}

export interface AutoplayEvaluationInput {
  configAutoPlay: boolean;
  userPaused: boolean;
  tabHidden: boolean;
  reducedMotion: boolean;
  slideCount: number;
}

export interface AutoplayEvaluationResult {
  isPlaying: boolean;
  reason: 'ACTIVE' | 'CONFIG_DISABLED' | 'USER_PAUSED' | 'TAB_HIDDEN' | 'REDUCED_MOTION' | 'SINGLE_SLIDE';
}

export function evaluateAutoplayState(input: AutoplayEvaluationInput): AutoplayEvaluationResult {
  if (input.slideCount <= 1) {
    return { isPlaying: false, reason: 'SINGLE_SLIDE' };
  }
  if (input.reducedMotion) {
    return { isPlaying: false, reason: 'REDUCED_MOTION' };
  }
  if (!input.configAutoPlay) {
    return { isPlaying: false, reason: 'CONFIG_DISABLED' };
  }
  if (input.userPaused) {
    return { isPlaying: false, reason: 'USER_PAUSED' };
  }
  if (input.tabHidden) {
    return { isPlaying: false, reason: 'TAB_HIDDEN' };
  }
  return { isPlaying: true, reason: 'ACTIVE' };
}

export function shouldEagerLoadSlideMedia(
  slideIndex: number,
  activeIndex: number,
  totalSlides: number,
): boolean {
  if (totalSlides <= 2) return true;
  const prev = wrapSlideIndex(activeIndex, -1, totalSlides);
  const next = wrapSlideIndex(activeIndex, 1, totalSlides);
  return slideIndex === activeIndex || slideIndex === prev || slideIndex === next;
}

export function buildDefaultPlatformDeck(): LandingMotionConfig {
  return {
    presentation_mode: 'HYBRID_SCROLL_DECK',
    transition_preset: 'ZOOM_PANORAMA',
    panoramic_motion: {
      enabled: true,
      mode: 'KEN_BURNS',
      speed_seconds: 18,
      auto_play: true,
      interval_ms: 6500,
    },
    slides: [
      {
        id: 'platform-isolation',
        order: 0,
        badge_en: 'Database-per-Tenant Isolation',
        badge_ar: 'عزل كامل بقواعد بيانات مستقلة',
        title_en: 'One Sovereign PostgreSQL Database for Every School',
        title_ar: 'قاعدة بيانات PostgreSQL مستقلة لكل مدرسة وكلية',
        subtitle_en:
          'PgBouncer pooling, zero cross-tenant leakage, external PostgreSQL host support, and automated encrypted GFS backups across every campus.',
        subtitle_ar:
          'توجيه فوري عبر PgBouncer مع عزل تام للبيانات ودعم خوادم قواعد البيانات الخارجية والنسخ الاحتياطي المشفّر GFS.',
        cta_label_en: 'Open Super Admin',
        cta_label_ar: 'لوحة إدارة المنصة',
        cta_href: '/super-admin',
        media_url: '/media/platform/landing/platform-multitenant-panorama.jpg',
        media_type: 'PANORAMA_IMAGE',
        focal_point: '50% 45%',
        overlay_opacity: 0.54,
        transition_override: null,
      },
      {
        id: 'platform-lms-jitsi',
        order: 1,
        badge_en: 'Online Learning & Jitsi Live',
        badge_ar: 'التعليم الإلكتروني والفصول المباشرة',
        title_en: 'Unified LMS, SCORM Labs & Live Jitsi Classrooms',
        title_ar: 'منصة تعليم إلكتروني متكاملة وفصول Jitsi تفاعلية',
        subtitle_en:
          'Stream interactive courses, run proctored remote exams with browser lock, and sync attendance directly into bilingual transcripts.',
        subtitle_ar:
          'بث الدروس المباشرة، إدارة الاختبارات عن بُعد بمراقبة ذكية، ومزامنة الحضور والدرجات تلقائياً في السجل الأكاديمي.',
        cta_label_en: 'Portal Login',
        cta_label_ar: 'دخول البوابات',
        cta_href: '/login',
        media_url: '/media/platform/landing/platform-online-learning-panorama.jpg',
        media_type: 'PANORAMA_IMAGE',
        focal_point: '50% 50%',
        overlay_opacity: 0.52,
        transition_override: 'SLIDE_PUSH',
      },
      {
        id: 'platform-ai-copilot',
        order: 2,
        badge_en: 'Gemini & Ollama AI Copilot',
        badge_ar: 'المساعد الذكي عبر Gemini و Ollama',
        title_en: 'Maker-Checker Governed AI Across Finance & Academics',
        title_ar: 'ذكاء اصطناعي محكوم بمسارات اعتماد للمالية والأكاديمية',
        subtitle_en:
          'Draft lesson plans, generate bilingual report narratives, and queue fee or grading proposals through auditable multi-stage approvals.',
        subtitle_ar:
          'إعداد الخطط الدراسية وتحليل الأداء وتقديم مقترحات ذكية تمر جميعها عبر محرك الاعتمادات والتدقيق غير القابل للتعديل.',
        cta_label_en: 'Sign In to Workspace',
        cta_label_ar: 'الدخول إلى مساحة العمل',
        cta_href: '/login',
        media_url: '/media/platform/landing/platform-ai-copilot-panorama.jpg',
        media_type: 'PANORAMA_IMAGE',
        focal_point: '50% 40%',
        overlay_opacity: 0.56,
        transition_override: 'MORPH_FADE',
      },
      {
        id: 'platform-offline-edge',
        order: 3,
        badge_en: 'Offline Campus Edge (.apk / .exe)',
        badge_ar: 'التشغيل المحلي بدون إنترنت (.apk / .exe)',
        title_en: 'Uninterrupted Campus Operations Even When Offline',
        title_ar: 'استمرارية العمل المدرسي والجامعي حتى عند انقطاع الإنترنت',
        subtitle_en:
          'Run local attendance, canteen POS, and exam grading on Android tablets or Windows campus servers with signed delta sync to the cloud.',
        subtitle_ar:
          'سجّل الحضور والرسوم والاختبارات محلياً عبر تطبيقات الأندرويد وخوادم الويندوز مع مزامنة سحابية آمنة فور عودة الاتصال.',
        cta_label_en: 'Request Demo',
        cta_label_ar: 'اطلب عرضاً تجريبياً',
        cta_href: '/apply',
        media_url: '/media/platform/landing/platform-campus-edge-panorama.jpg',
        media_type: 'PANORAMA_IMAGE',
        focal_point: '50% 55%',
        overlay_opacity: 0.5,
        transition_override: 'CURTAIN_WIPE',
      },
    ],
  };
}

export function buildDefaultTenantDeck(
  tenantSlug: string,
  sector: 'PRIVATE' | 'PUBLIC',
  schoolNameEn: string,
  schoolNameAr: string,
): LandingMotionConfig {
  const safeSlug = TENANT_SLUG_RE.test(tenantSlug.toLowerCase())
    ? tenantSlug.toLowerCase()
    : 'future-academy-ye';
  const prefix = `/media/${safeSlug}/landing`;

  if (sector === 'PUBLIC' || safeSlug === 'sanaa-public-01') {
    return {
      presentation_mode: 'HYBRID_SCROLL_DECK',
      transition_preset: 'MORPH_FADE',
      panoramic_motion: {
        enabled: true,
        mode: 'HORIZONTAL_PAN',
        speed_seconds: 22,
        auto_play: true,
        interval_ms: 7000,
      },
      slides: [
        {
          id: 'public-campus-panorama',
          order: 0,
          badge_en: 'Ministry-Aligned Public Education · 2026–2027',
          badge_ar: 'التعليم الحكومي المعتمد · 2026–2027',
          title_en: `${schoolNameEn} — National Secondary Excellence`,
          title_ar: `${schoolNameAr} — التميز التعليمي لخدمة المجتمع`,
          subtitle_en:
            'Free government textbook circulation, structured boys & girls sections, and continuous campus-edge attendance resilience.',
          subtitle_ar:
            'توزيع الكتب المدرسية المجانية، شعب دراسية منظمة للبنين والبنات، ومتابعة يومية دقيقة للحضور والانضباط.',
          cta_label_en: 'Online Registration',
          cta_label_ar: 'تسجيل الطلاب الجدد',
          cta_href: '/apply',
          media_url: `${prefix}/campus-panorama.jpg`,
          media_type: 'PANORAMA_IMAGE',
          focal_point: '50% 45%',
          overlay_opacity: 0.54,
          transition_override: null,
        },
        {
          id: 'public-academic-excellence',
          order: 1,
          badge_en: 'National Curriculum & Science Labs',
          badge_ar: 'المنهج الوطني والمختبرات العلمية',
          title_en: 'Verified Digital Transcripts & Ministerial Exam Readiness',
          title_ar: 'كشوف درجات رقمية موثّقة وتأهيل لاختبارات الشهادة العامة',
          subtitle_en:
            'QR-signed official transcripts, structured remedial coaching, and continuous laboratory practical assessments.',
          subtitle_ar:
            'شهادات وكشوف درجات موثقة برمز QR وتدريب منهجي مستمر لاختبارات الشهادة الثانوية العامة.',
          cta_label_en: 'Staff & Parent Portal',
          cta_label_ar: 'بوابة ولي الأمر والكادر',
          cta_href: '/login',
          media_url: `${prefix}/stem-lab.jpg`,
          media_type: 'PANORAMA_IMAGE',
          focal_point: '50% 50%',
          overlay_opacity: 0.52,
          transition_override: 'SLIDE_PUSH',
        },
        {
          id: 'public-student-life',
          order: 2,
          badge_en: 'Central Library & Guidance',
          badge_ar: 'المكتبة المركزية والإرشاد الطلابي',
          title_en: 'Empowering Every Student with Guidance & Library Access',
          title_ar: 'بيئة تربوية شاملة تجمع المعرفة والإرشاد الأكاديمي',
          subtitle_en:
            'Digital textbook lending, academic advising, and direct WhatsApp & SMS family alerts without extra fees.',
          subtitle_ar:
            'إعارة رقمية للكتب الدراسية وإرشاد تربوي وتواصل مباشر مع الأسرة عبر الإشعارات الفورية.',
          cta_label_en: 'Portal Sign-In',
          cta_label_ar: 'دخول البوابة المدرسية',
          cta_href: '/login',
          media_url: `${prefix}/library-hall.jpg`,
          media_type: 'PANORAMA_IMAGE',
          focal_point: '50% 50%',
          overlay_opacity: 0.5,
          transition_override: 'CURTAIN_WIPE',
        },
      ],
    };
  }

  return {
    presentation_mode: 'HYBRID_SCROLL_DECK',
    transition_preset: 'ZOOM_PANORAMA',
    panoramic_motion: {
      enabled: true,
      mode: 'KEN_BURNS',
      speed_seconds: 18,
      auto_play: true,
      interval_ms: 6500,
    },
    slides: [
      {
        id: 'campus-panorama',
        order: 0,
        badge_en: 'Bilingual Accredited Campus · 2026–2027',
        badge_ar: 'حرم تعليمي معتمد ثنائي اللغة · 2026–2027',
        title_en: `${schoolNameEn} — Shaping Confident Bilingual Leaders`,
        title_ar: `${schoolNameAr} — نصنع قادة المستقبل بتعليم ثنائي اللغة`,
        subtitle_en:
          'Sunlit modern campuses from KG-1 through Grade 12 with separated boys & girls wings, live parent updates, and digital safety.',
        subtitle_ar:
          'حرم مدرسي حديث من التمهيدي حتى الثانوية بشعب منفصلة للبنين والبنات ومتابعة لحظية لأولياء الأمور.',
        cta_label_en: 'Start Online Admission',
        cta_label_ar: 'ابدأ طلب القبول الإلكتروني',
        cta_href: '/apply',
        media_url: `${prefix}/campus-panorama.jpg`,
        media_type: 'PANORAMA_IMAGE',
        focal_point: '50% 45%',
        overlay_opacity: 0.52,
        transition_override: null,
      },
      {
        id: 'academic-excellence',
        order: 1,
        badge_en: 'STEM, Robotics & Applied Sciences',
        badge_ar: 'العلوم والتقنية والروبوتيك (STEM)',
        title_en: 'Hands-On Discovery Labs & International Curricula',
        title_ar: 'مختبرات تطبيقية حديثة ومناهج علمية معتمدة دولياً',
        subtitle_en:
          'Specialist STEM educators, interactive robotics stations, and instant bilingual QR-verified term report cards.',
        subtitle_ar:
          'معلمون متخصصون ومختبرات روبوتيك وعلوم تطبيقية مع إصدار فوري لكشوف الدرجات المعتمدة ثنائية اللغة.',
        cta_label_en: 'Apply Now',
        cta_label_ar: 'قدّم طلب الالتحاق',
        cta_href: '/apply',
        media_url: `${prefix}/stem-lab.jpg`,
        media_type: 'PANORAMA_IMAGE',
        focal_point: '50% 50%',
        overlay_opacity: 0.5,
        transition_override: 'SLIDE_PUSH',
      },
      {
        id: 'admissions-cta',
        order: 2,
        badge_en: 'Online Admissions Open',
        badge_ar: 'القبول الإلكتروني مفتوح الآن',
        title_en: 'Apply Online in 3 Steps & Track Your Seat Live',
        title_ar: 'قدّم طلب الالتحاق في 3 خطوات وتابع حالة القبول مباشرة',
        subtitle_en:
          'Submit family details, upload records securely, and receive an instant reference code tracked by our registrar team.',
        subtitle_ar:
          'أدخل بيانات الطالب وارفع المستندات بأمان واحصل على رقم مرجعي فوري للمتابعة مع مكتب التسجيل.',
        cta_label_en: 'Apply Online',
        cta_label_ar: 'التقديم الإلكتروني',
        cta_href: '/apply',
        media_url: `${prefix}/campus-panorama.jpg`,
        media_type: 'PANORAMA_IMAGE',
        focal_point: '50% 35%',
        overlay_opacity: 0.54,
        transition_override: 'CUBE_3D',
      },
      {
        id: 'student-life',
        order: 3,
        badge_en: 'Library, Humanities & Family Portal',
        badge_ar: 'المكتبة والحياة الطلابية وبوابة الأسرة',
        title_en: 'Vibrant Research Library & Seamless Parent Connection',
        title_ar: 'مكتبة بحثية ثرية وتواصل متكامل مع أولياء الأمور',
        subtitle_en:
          'Thousands of Arabic and English volumes, transparent installment schedules, and real-time attendance & classroom progress.',
        subtitle_ar:
          'آلاف العناوين العربية والإنجليزية وجدولة شفافة للأقساط الدراسية ومتابعة يومية للحضور والواجبات.',
        cta_label_en: 'Staff & Parent Portal',
        cta_label_ar: 'دخول بوابة الأسرة والكادر',
        cta_href: '/login',
        media_url: `${prefix}/library-hall.jpg`,
        media_type: 'PANORAMA_IMAGE',
        focal_point: '50% 50%',
        overlay_opacity: 0.5,
        transition_override: 'CURTAIN_WIPE',
      },
    ],
  };
}
