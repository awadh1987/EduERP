import { useState, type FormEvent } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Globe,
  GraduationCap,
  KeyRound,
  UserCheck,
} from 'lucide-react';
import campusHeroImg from '../../assets/images/school_campus_hero_1798129782778.jpg';
import type {
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';
import {
  DEMO_ROLE_LIST,
  DEMO_ROLE_PROFILES,
  isDemoLoginEnabled,
  type DemoRoleKey,
} from '../../utils/liveErpAppLogic';
import { buildIdempotentMutationHeaders } from '../../utils/phaseE73ThemeAndPrimitivesLogic';
import { ActionButton } from './ActionButton';
import { ThemeSwitcher } from './ThemeEngineContext';

interface PortalLoginScreenProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  brand: SchoolBrandPreset;
  activeRole: DemoRoleKey;
  onSignInAsRole: (role: DemoRoleKey) => void;
  onNavigate: (route: PortalRoute) => void;
}

export function PortalLoginScreen({
  locale,
  onToggleLocale,
  brand,
  activeRole,
  onSignInAsRole,
  onNavigate,
}: PortalLoginScreenProps) {
  const isAr = locale === 'ar';
  const demoEnabled = isDemoLoginEnabled();
  const [selectedRole, setSelectedRole] = useState<DemoRoleKey>(activeRole);
  const [email, setEmail] = useState<string>(
    demoEnabled ? DEMO_ROLE_PROFILES[activeRole].email : '',
  );
  const [password, setPassword] = useState<string>('');
  const [authError, setAuthError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [showForgotPanel, setShowForgotPanel] = useState<boolean>(false);
  const [forgotEmail, setForgotEmail] = useState<string>('');
  const [forgotNotice, setForgotNotice] = useState<string | null>(null);

  const BackIcon = isAr ? ArrowRight : ArrowLeft;

  function handleRolePick(role: DemoRoleKey) {
    if (!demoEnabled) return;
    setSelectedRole(role);
    setEmail(DEMO_ROLE_PROFILES[role].email);
    setAuthError(null);
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setAuthError(null);

    if (demoEnabled) {
      onSignInAsRole(selectedRole);
      return;
    }

    if (!email.trim() || !password) {
      setAuthError(
        isAr
          ? 'يرجى إدخال البريد المؤسسي وكلمة المرور.'
          : 'Please enter your institutional email and password.',
      );
      return;
    }

    setSubmitting(true);
    try {
      const res = await fetch('/api/v1/auth/login', {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          'Accept-Language': locale,
          'X-Requested-With': 'school-erp-web',
        },
        body: JSON.stringify({ identifier: email.trim(), password }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(
          typeof body?.detail === 'string'
            ? body.detail
            : isAr
              ? 'بيانات الدخول غير صحيحة.'
              : 'Invalid credentials.',
        );
      }
      const data = await res.json();
      const roles: string[] = Array.isArray(data?.user?.roles) ? data.user.roles : [];
      if (roles.includes('PARENT') || roles.includes('STUDENT')) {
        onSignInAsRole('parent_student');
      } else if (roles.includes('ACCOUNTANT')) {
        onSignInAsRole('accountant');
      } else if (roles.includes('TEACHER')) {
        onSignInAsRole('teacher');
      } else if (roles.includes('REGISTRAR')) {
        onSignInAsRole('registrar');
      } else {
        onSignInAsRole('principal');
      }
    } catch (err) {
      setAuthError(
        err instanceof Error
          ? err.message
          : isAr
            ? 'تعذر تسجيل الدخول.'
            : 'Unable to sign in.',
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#FAF9F6] text-slate-900 flex flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-4 sm:px-6">
          <button
            type="button"
            onClick={() => onNavigate('/')}
            className="inline-flex items-center gap-2 text-sm font-semibold text-slate-700 hover:text-slate-900"
          >
            <BackIcon className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? brand.nameAr : brand.nameEn}</span>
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

      <main className="mx-auto flex w-full max-w-6xl flex-1 items-center px-4 py-10 sm:px-6">
        <div className="grid w-full gap-8 lg:grid-cols-12">
          {/* Left Institutional Panel */}
          <div className="hidden overflow-hidden rounded-2xl border border-slate-200 bg-white lg:col-span-5 lg:flex lg:flex-col">
            <div className="aspect-[16/10] w-full overflow-hidden bg-slate-200">
              <img
                src={campusHeroImg}
                alt={isAr ? brand.nameAr : brand.nameEn}
                referrerPolicy="no-referrer"
                className="h-full w-full object-cover"
              />
            </div>
            <div className="flex flex-1 flex-col justify-between p-8">
              <div className="space-y-3">
                <div
                  className="inline-flex h-10 w-10 items-center justify-center rounded-lg text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  <GraduationCap className="h-5 w-5" aria-hidden="true" />
                </div>
                <h2 className="font-display text-xl font-bold text-slate-900">
                  {isAr ? brand.nameAr : brand.nameEn}
                </h2>
                <p className="text-sm leading-relaxed text-slate-600">
                  {isAr
                    ? 'بوابة موحدة للإدارة المدرسية، شؤون الطلاب، المحاسبة والميزانية، المعلمين، وأولياء الأمور.'
                    : 'Unified bilingual workspace for school administration, registrar operations, finance & budgeting, faculty, and families.'}
                </p>
              </div>
              <div className="border-t border-slate-100 pt-4 text-xs text-slate-500">
                {isAr ? brand.addressAr : brand.addressEn} · {brand.contactPhone}
              </div>
            </div>
          </div>

          {/* Right Sign-In Panel */}
          <div className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-10 lg:col-span-7">
            <div className="space-y-1.5">
              <h1 className="font-display text-2xl font-bold text-slate-900">
                {isAr ? 'تسجيل الدخول إلى البوابات' : 'Sign In to School Portals'}
              </h1>
              <p className="text-sm text-slate-600">
                {demoEnabled
                  ? isAr
                    ? 'اختر دوراً تجريبياً جاهزاً للدخول المباشر أو أدخل بيانات الحساب.'
                    : 'Select a preview role below or sign in with institutional credentials.'
                  : isAr
                    ? 'أدخل البريد المؤسسي وكلمة المرور للوصول إلى بوابة المدرسة.'
                    : 'Enter your institutional email and password to access your school portal.'}
              </p>
            </div>

            {/* Interactive Role Switcher Grid (Strictly gated to non-production preview mode) */}
            {demoEnabled && (
              <div className="mt-6">
                <div className="mb-2.5 flex items-center gap-2 text-xs font-semibold text-slate-600">
                  <UserCheck className="h-4 w-4" aria-hidden="true" />
                  <span>
                    {isAr ? 'دخول سريع حسب الدور الوظيفي (وضع المعاينة)' : 'Quick Role Access (Non-Production Preview)'}
                  </span>
                </div>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {DEMO_ROLE_LIST.map((profile) => {
                    const isSelected = selectedRole === profile.role;
                    return (
                      <button
                        key={profile.role}
                        type="button"
                        onClick={() => handleRolePick(profile.role)}
                        onDoubleClick={() => onSignInAsRole(profile.role)}
                        className={`flex flex-col items-start rounded-xl border p-3.5 text-start transition-colors ${
                          isSelected
                            ? 'border-slate-900 bg-slate-50'
                            : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/60'
                        }`}
                      >
                        <span className="text-sm font-bold text-slate-900">
                          {isAr ? profile.titleAr : profile.titleEn}
                        </span>
                        <span className="mt-0.5 text-xs text-slate-500">
                          {isAr ? profile.nameAr : profile.nameEn} ·{' '}
                          {isAr ? profile.campusScopeAr : profile.campusScopeEn}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <form
              onSubmit={handleSubmit}
              className={`mt-6 space-y-4 ${demoEnabled ? 'border-t border-slate-200 pt-6' : ''}`}
            >
              {authError && (
                <div className="rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                  {authError}
                </div>
              )}

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="login-email"
                    className="block text-xs font-semibold text-slate-700 mb-1.5"
                  >
                    {isAr ? 'البريد المؤسسي' : 'Institutional Email'}
                  </label>
                  <input
                    id="login-email"
                    type="email"
                    dir="ltr"
                    required={!demoEnabled}
                    autoComplete="username"
                    placeholder="name@school.edu"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="login-password"
                    className="block text-xs font-semibold text-slate-700 mb-1.5"
                  >
                    {isAr ? 'كلمة المرور' : 'Password'}
                  </label>
                  <input
                    id="login-password"
                    type="password"
                    required={!demoEnabled}
                    autoComplete="current-password"
                    placeholder={demoEnabled ? '••••••••' : ''}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                <ActionButton
                  type="submit"
                  variant="primary"
                  pill
                  disabled={submitting}
                  icon={<KeyRound className="h-4 w-4" aria-hidden="true" />}
                  className="px-6 py-2.5 text-sm"
                >
                  {demoEnabled
                    ? isAr
                      ? `دخول كـ ${DEMO_ROLE_PROFILES[selectedRole].titleAr}`
                      : `Enter as ${DEMO_ROLE_PROFILES[selectedRole].titleEn}`
                    : submitting
                      ? isAr
                        ? 'جارٍ التحقق...'
                        : 'Signing in...'
                      : isAr
                        ? 'تسجيل الدخول'
                        : 'Sign In'}
                </ActionButton>

                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    onClick={() => {
                      setShowForgotPanel((v) => !v);
                      setForgotEmail(email);
                      setForgotNotice(null);
                    }}
                    className="text-xs font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
                  >
                    {isAr ? 'نسيت كلمة المرور؟' : 'Forgot Password?'}
                  </button>
                  <button
                    type="button"
                    onClick={() => onNavigate('/apply')}
                    className="text-xs font-semibold text-slate-600 hover:text-slate-900 hover:underline"
                  >
                    {isAr ? 'ولي أمر جديد؟ قدّم طلب قبول' : 'New family? Submit admission application'}
                  </button>
                </div>
              </div>

              {showForgotPanel && (
                <div className="mt-4 space-y-2.5 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-900/60">
                  <div className="text-xs font-bold text-slate-900 dark:text-slate-100">
                    {isAr ? 'استعادة كلمة المرور الذاتية' : 'Self-Service Password Reset'}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="email"
                      dir="ltr"
                      value={forgotEmail}
                      onChange={(e) => setForgotEmail(e.target.value)}
                      placeholder="name@school.edu"
                      className="flex-1 min-w-[200px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                    />
                    <ActionButton
                      variant="accent"
                      pill
                      method="POST"
                      onAction={async () => {
                        try {
                          await fetch('/api/v1/auth/forgot-password', {
                            method: 'POST',
                            headers: buildIdempotentMutationHeaders('POST', {
                              'Content-Type': 'application/json',
                              'X-Requested-With': 'school-erp-web',
                            }),
                            body: JSON.stringify({ email: forgotEmail.trim() }),
                          });
                        } catch {
                          // Graceful preview fallback
                        }
                        setForgotNotice(
                          isAr
                            ? 'تم إرسال رابط استعادة مشفّر صالح لمدة 30 دقيقة إلى بريدك المسجل.'
                            : 'A single-use 30-minute reset link has been sent if the account exists.',
                        );
                      }}
                      loadingLabel={isAr ? 'جاري الإرسال...' : 'Sending...'}
                    >
                      {isAr ? 'إرسال رابط الاستعادة' : 'Send Reset Link'}
                    </ActionButton>
                  </div>
                  {forgotNotice && (
                    <div className="text-xs font-medium text-emerald-700 dark:text-emerald-300">
                      {forgotNotice}
                    </div>
                  )}
                </div>
              )}
            </form>
          </div>
        </div>
      </main>
    </div>
  );
}
