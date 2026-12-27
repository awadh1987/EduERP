import { useEffect, useState, type CSSProperties } from 'react';
import { DevModeInspectorModal } from './components/DevModeInspectorModal';
import {
  BrandedProcessingOverlayProvider,
  useProcessingOverlay,
} from './components/erp/BrandedProcessingOverlay';
import { OnlineAdmissionsWizard } from './components/erp/OnlineAdmissionsWizard';
import { ParentStudentWorkspace } from './components/erp/ParentStudentWorkspace';
import { PortalLoginScreen } from './components/erp/PortalLoginScreen';
import { PublicApplicationStatusView } from './components/erp/PublicApplicationStatusView';
import { PublicDocumentVerifyView } from './components/erp/PublicDocumentVerifyView';
import { PublicSchoolSite } from './components/erp/PublicSchoolSite';
import { ReportCardPreviewModal } from './components/erp/ReportCardPreviewModal';
import { SchoolAdminWorkspace } from './components/erp/SchoolAdminWorkspace';
import { SchoolSelfRegistrationWizard } from './components/erp/SchoolSelfRegistrationWizard';
import { SuperAdminWorkspace } from './components/erp/SuperAdminWorkspace';
import { ThemeEngineProvider } from './components/erp/ThemeEngineContext';
import {
  INITIAL_APPLICATIONS,
  INITIAL_GUARDIANS,
  INITIAL_STUDENTS,
  INITIAL_TENANTS,
  INITIAL_TRANSFERS,
} from './data/phase1Artifacts';
import type {
  AdmissionApplicationRecord,
  GuardianRecord,
  StudentRecord,
  TransferRecord,
} from './utils/authSisLogic';
import {
  buildThemeCssVars,
  getLocaleDirection,
  type AdminDashboardModuleKey,
  type PortalAdmissionItem,
  type PortalBankReceipt,
  type PortalLocale,
  type PortalRoute,
  type SchoolBrandPreset,
} from './utils/frontendPortalsLogic';
import {
  ALL_SCHOOL_PRESETS,
  INITIAL_LIVE_ADMISSIONS,
  INITIAL_LIVE_RECEIPTS,
  resolveRoleDestination,
  type DemoRoleKey,
  type ReportCardPayload,
} from './utils/liveErpAppLogic';
import {
  INITIAL_CUSTODIAN_CLEARING,
  type CustodianClearingRow,
} from './utils/phase8BudgetEquityLogic';
import {
  INITIAL_ASSESSMENTS,
  INITIAL_DISCUSSIONS,
  INITIAL_GRADING_QUEUE,
  INITIAL_LIVE_SESSIONS,
  INITIAL_LMS_COURSES,
  INITIAL_QUESTION_BANK,
  type DiscussionThread,
  type GradingQueueItem,
  type LiveClassroomSession,
  type LmsAssessment,
  type LmsCourse,
  type QuestionBankItem,
} from './utils/onlineLearningLogic';
import {
  INITIAL_MANAGED_DOCUMENTS,
  type ManagedDocumentRecord,
} from './utils/phaseE2WorkspaceLogic';
import {
  INITIAL_PUBLIC_APPLICATION_STATUSES,
  type PublicApplicationStatusView as PublicApplicationStatusRecord,
} from './utils/phaseE4CampusLifeLogic';
import {
  buildDefaultPlatformDeck,
  buildDefaultTenantDeck,
  type LandingMotionConfig,
} from './utils/phaseE91LandingMotionLogic';
import type { TenantRecord } from './utils/schemaParser';

function extractInitialVerifyToken(): string | null {
  if (typeof window === 'undefined') return null;
  const path = window.location.pathname || '';
  if (path.startsWith('/verify/')) {
    const token = decodeURIComponent(path.slice('/verify/'.length)).trim();
    return token || null;
  }
  const params = new URLSearchParams(window.location.search);
  const queryToken = params.get('verify');
  return queryToken ? queryToken.trim() : null;
}

function extractInitialAppStatusToken(): string | null {
  if (typeof window === 'undefined') return null;
  const path = window.location.pathname || '';
  if (path.startsWith('/apply/status/')) {
    const token = decodeURIComponent(path.slice('/apply/status/'.length)).trim();
    return token || null;
  }
  const params = new URLSearchParams(window.location.search);
  const queryToken = params.get('appStatus');
  return queryToken ? queryToken.trim() : null;
}

export default function App() {
  const [route, setRoute] = useState<PortalRoute>(() => {
    if (typeof window !== 'undefined' && window.location.pathname === '/register-school') {
      return '/register-school';
    }
    return '/';
  });
  const [locale, setLocale] = useState<PortalLocale>('en');
  const [landingScope, setLandingScope] = useState<'platform' | 'tenant'>(() => {
    if (typeof window === 'undefined') return 'platform';
    const params = new URLSearchParams(window.location.search);
    return params.get('view') === 'tenant' ? 'tenant' : 'platform';
  });
  const [presets, setPresets] = useState<SchoolBrandPreset[]>(ALL_SCHOOL_PRESETS);
  const [activePresetSlug, setActivePresetSlug] = useState<string>(ALL_SCHOOL_PRESETS[0].slug);
  const [verifyToken, setVerifyToken] = useState<string | null>(() => extractInitialVerifyToken());
  const [appStatusToken, setAppStatusToken] = useState<string | null>(() =>
    extractInitialAppStatusToken(),
  );

  const activeBrand = presets.find((p) => p.slug === activePresetSlug) ?? presets[0];
  const currentRoutePath = verifyToken
    ? `/verify/${verifyToken}`
    : appStatusToken
      ? `/apply/status/${appStatusToken}`
      : route;

  return (
    <ThemeEngineProvider
      routePath={currentRoutePath}
      locale={locale}
      scopeOverride={
        currentRoutePath === '/super-admin' ||
        currentRoutePath === '/register-school' ||
        (currentRoutePath === '/' && landingScope === 'platform')
          ? 'platform'
          : 'tenant'
      }
      tenantBranding={{
        slug: activeBrand.slug,
        nameEn: activeBrand.nameEn,
        nameAr: activeBrand.nameAr,
        primaryColor: activeBrand.primaryColor,
        accentColor: activeBrand.accentColor,
      }}
    >
      <BrandedProcessingOverlayProvider locale={locale}>
        <AppContent
          route={route}
          setRoute={setRoute}
          locale={locale}
          setLocale={setLocale}
          landingScope={landingScope}
          setLandingScope={setLandingScope}
          presets={presets}
          setPresets={setPresets}
          activeBrand={activeBrand}
          setActivePresetSlug={setActivePresetSlug}
          verifyToken={verifyToken}
          setVerifyToken={setVerifyToken}
          appStatusToken={appStatusToken}
          setAppStatusToken={setAppStatusToken}
        />
      </BrandedProcessingOverlayProvider>
    </ThemeEngineProvider>
  );
}

interface AppContentProps {
  route: PortalRoute;
  setRoute: (r: PortalRoute) => void;
  locale: PortalLocale;
  setLocale: (updater: (prev: PortalLocale) => PortalLocale) => void;
  landingScope: 'platform' | 'tenant';
  setLandingScope: (scope: 'platform' | 'tenant') => void;
  presets: SchoolBrandPreset[];
  setPresets: (updater: (prev: SchoolBrandPreset[]) => SchoolBrandPreset[]) => void;
  activeBrand: SchoolBrandPreset;
  setActivePresetSlug: (slug: string) => void;
  verifyToken: string | null;
  setVerifyToken: (token: string | null) => void;
  appStatusToken: string | null;
  setAppStatusToken: (token: string | null) => void;
}

function AppContent({
  route,
  setRoute,
  locale,
  setLocale,
  landingScope,
  setLandingScope,
  presets,
  setPresets,
  activeBrand,
  setActivePresetSlug,
  verifyToken,
  setVerifyToken,
  appStatusToken,
  setAppStatusToken,
}: AppContentProps) {
  const { flashTransitionOverlay, runWithOverlay } = useProcessingOverlay();
  const [activeRole, setActiveRole] = useState<DemoRoleKey>('principal');
  const [activeAdminModule, setActiveAdminModule] =
    useState<AdminDashboardModuleKey>('admissions');

  // Phase E9.1 + E9.2: Isolated Platform vs. Per-Tenant Landing Motion & Slide Decks
  const [platformMotionConfig, setPlatformMotionConfig] = useState<LandingMotionConfig>(() =>
    buildDefaultPlatformDeck(),
  );
  const [tenantMotionBySlug, setTenantMotionBySlug] = useState<Record<string, LandingMotionConfig>>(
    () => {
      const initial: Record<string, LandingMotionConfig> = {};
      for (const p of ALL_SCHOOL_PRESETS) {
        initial[p.slug] = buildDefaultTenantDeck(p.slug, p.sector, p.nameEn, p.nameAr);
      }
      return initial;
    },
  );
  const [localMediaPreviews, setLocalMediaPreviews] = useState<Record<string, string>>({});

  const activeTenantMotionConfig =
    tenantMotionBySlug[activeBrand.slug] ??
    buildDefaultTenantDeck(activeBrand.slug, activeBrand.sector, activeBrand.nameEn, activeBrand.nameAr);

  function handleRegisterLocalMediaPreview(logicalUrl: string, objectUrl: string) {
    setLocalMediaPreviews((prev) => ({ ...prev, [logicalUrl]: objectUrl }));
  }

  // Shared live operational records across Public Site, Parent Portal, Admin, and Super Admin
  const [tenants, setTenants] = useState<TenantRecord[]>(INITIAL_TENANTS);
  const [portalAdmissions, setPortalAdmissions] = useState<PortalAdmissionItem[]>(
    INITIAL_LIVE_ADMISSIONS,
  );
  const [bankReceipts, setBankReceipts] = useState<PortalBankReceipt[]>(INITIAL_LIVE_RECEIPTS);
  const [custodians, setCustodians] = useState<CustodianClearingRow[]>(
    INITIAL_CUSTODIAN_CLEARING,
  );
  const [lmsCourses, setLmsCourses] = useState<LmsCourse[]>(INITIAL_LMS_COURSES);
  const [lmsQuestionBank, setLmsQuestionBank] = useState<QuestionBankItem[]>(INITIAL_QUESTION_BANK);
  const [lmsAssessments, setLmsAssessments] = useState<LmsAssessment[]>(INITIAL_ASSESSMENTS);
  const [lmsGradingQueue, setLmsGradingQueue] = useState<GradingQueueItem[]>(INITIAL_GRADING_QUEUE);
  const [lmsLiveSessions, setLmsLiveSessions] = useState<LiveClassroomSession[]>(INITIAL_LIVE_SESSIONS);
  const [lmsDiscussions, setLmsDiscussions] = useState<DiscussionThread[]>(INITIAL_DISCUSSIONS);
  const [managedDocuments, setManagedDocuments] = useState<ManagedDocumentRecord[]>(
    INITIAL_MANAGED_DOCUMENTS,
  );
  const [publicAppStatuses, setPublicAppStatuses] = useState<PublicApplicationStatusRecord[]>(
    INITIAL_PUBLIC_APPLICATION_STATUSES,
  );
  const [activeReportCard, setActiveReportCard] = useState<ReportCardPayload | null>(null);

  // Secondary hidden-by-default Platform Internals (Dev Mode) state
  const [devModeOpen, setDevModeOpen] = useState(false);
  const [devApplications, setDevApplications] =
    useState<AdmissionApplicationRecord[]>(INITIAL_APPLICATIONS);
  const [devStudents, setDevStudents] = useState<StudentRecord[]>(INITIAL_STUDENTS);
  const [devGuardians, setDevGuardians] = useState<GuardianRecord[]>(INITIAL_GUARDIANS);
  const [devTransfers, setDevTransfers] = useState<TransferRecord[]>(INITIAL_TRANSFERS);

  const dir = getLocaleDirection(locale);
  const themeVars = buildThemeCssVars(activeBrand) as CSSProperties;

  useEffect(() => {
    document.documentElement.dir = dir;
    document.documentElement.lang = locale;
  }, [dir, locale]);

  function handleToggleLocale() {
    setLocale((prev) => (prev === 'ar' ? 'en' : 'ar'));
  }

  function handleUpdateBrand(patch: Partial<SchoolBrandPreset>) {
    setPresets((prev) =>
      prev.map((item) => (item.slug === activeBrand.slug ? { ...item, ...patch } : item)),
    );
  }

  function handleSignInAsRole(role: DemoRoleKey) {
    flashTransitionOverlay({
      messageEn: 'Loading workspace...',
      messageAr: 'جاري تحميل مساحة العمل...',
      durationMs: 260,
    });
    setActiveRole(role);
    const dest = resolveRoleDestination(role);
    if (dest.route === '/dashboard') {
      setActiveAdminModule(dest.defaultModule);
    }
    setRoute(dest.route);
  }

  function handleNavigate(nextRoute: PortalRoute) {
    if (nextRoute !== route) {
      flashTransitionOverlay({
        messageEn: 'Switching portal...',
        messageAr: 'جاري الانتقال...',
        durationMs: 220,
      });
    }
    setRoute(nextRoute);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function handleOpenReportCard(payload: ReportCardPayload) {
    void runWithOverlay(
      () => {
        setActiveReportCard(payload);
      },
      {
        messageEn: 'Generating bilingual PDF report card...',
        messageAr: 'جاري تجهيز كشف الدرجات ثنائي اللغة...',
        minDisplayMs: 360,
      },
    );
  }

  function handleAddTenant(newTenant: TenantRecord) {
    setTenants((prev) => [newTenant, ...prev]);
  }

  function handleToggleTenantStatus(id: string) {
    setTenants((prev) =>
      prev.map((t) =>
        t.id === id
          ? { ...t, status: t.status === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE' }
          : t,
      ),
    );
  }

  function handleUpdateTenant(id: string, patch: Partial<TenantRecord>) {
    setTenants((prev) => prev.map((t) => (t.id === id ? { ...t, ...patch } : t)));
  }

  function handleOpenPublicVerify(token: string) {
    flashTransitionOverlay({
      messageEn: 'Verifying cryptographic signature...',
      messageAr: 'جاري التحقق من التوقيع الرقمي...',
      durationMs: 240,
    });
    setVerifyToken(token);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function handleClosePublicVerify() {
    setVerifyToken(null);
    if (typeof window !== 'undefined' && window.location.pathname.startsWith('/verify/')) {
      window.history.replaceState({}, '', '/');
    }
  }

  function handleOpenApplicationStatus(token: string) {
    setAppStatusToken(token);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function handleCloseApplicationStatus() {
    setAppStatusToken(null);
    if (typeof window !== 'undefined' && window.location.pathname.startsWith('/apply/status/')) {
      window.history.replaceState({}, '', '/');
    }
  }

  if (verifyToken) {
    return (
      <div dir={dir} style={themeVars} className="min-h-screen">
        <PublicDocumentVerifyView
          token={verifyToken}
          locale={locale}
          onToggleLocale={handleToggleLocale}
          documents={managedDocuments}
          onBack={handleClosePublicVerify}
        />
      </div>
    );
  }

  if (appStatusToken) {
    return (
      <div dir={dir} style={themeVars} className="min-h-screen">
        <PublicApplicationStatusView
          token={appStatusToken}
          locale={locale}
          onToggleLocale={handleToggleLocale}
          statuses={publicAppStatuses}
          onBack={handleCloseApplicationStatus}
        />
      </div>
    );
  }

  return (
    <div dir={dir} style={themeVars} className="min-h-screen">
      {route === '/' && (
        <PublicSchoolSite
          locale={locale}
          onToggleLocale={handleToggleLocale}
          landingScope={landingScope}
          onSelectLandingScope={setLandingScope}
          brand={activeBrand}
          allPresets={presets}
          onSelectPreset={setActivePresetSlug}
          platformMotionConfig={platformMotionConfig}
          tenantMotionConfig={activeTenantMotionConfig}
          localMediaPreviews={localMediaPreviews}
          onNavigate={handleNavigate}
          onOpenDevMode={() => setDevModeOpen(true)}
        />
      )}

      {route === '/register-school' && (
        <SchoolSelfRegistrationWizard
          locale={locale}
          onToggleLocale={handleToggleLocale}
          existingSlugs={tenants.map((t) => t.slug)}
          onTenantProvisioned={handleAddTenant}
          onNavigate={handleNavigate}
        />
      )}

      {route === '/apply' && (
        <OnlineAdmissionsWizard
          locale={locale}
          onToggleLocale={handleToggleLocale}
          brand={activeBrand}
          admissions={portalAdmissions}
          onSubmitted={(updated, _created, publicStatus) => {
            setPortalAdmissions(updated);
            setPublicAppStatuses((prev) => [publicStatus, ...prev]);
          }}
          onNavigate={handleNavigate}
          onReviewAsRegistrar={() => {
            setActiveRole('registrar');
            setActiveAdminModule('admissions');
            setRoute('/dashboard');
          }}
          onOpenApplicationStatus={handleOpenApplicationStatus}
        />
      )}

      {route === '/login' && (
        <PortalLoginScreen
          locale={locale}
          onToggleLocale={handleToggleLocale}
          brand={activeBrand}
          activeRole={activeRole}
          onSignInAsRole={handleSignInAsRole}
          onNavigate={handleNavigate}
        />
      )}

      {route === '/dashboard' && (
        <SchoolAdminWorkspace
          locale={locale}
          onToggleLocale={handleToggleLocale}
          brand={activeBrand}
          onUpdateBrand={handleUpdateBrand}
          activeRole={activeRole}
          onSwitchRole={handleSignInAsRole}
          activeModule={activeAdminModule}
          onSelectModule={setActiveAdminModule}
          admissions={portalAdmissions}
          onAdmissionsChange={setPortalAdmissions}
          receipts={bankReceipts}
          onReceiptsChange={setBankReceipts}
          custodians={custodians}
          onCustodiansChange={setCustodians}
          lmsCourses={lmsCourses}
          onLmsCoursesChange={setLmsCourses}
          lmsQuestionBank={lmsQuestionBank}
          onLmsQuestionBankChange={setLmsQuestionBank}
          lmsAssessments={lmsAssessments}
          onLmsAssessmentsChange={setLmsAssessments}
          lmsGradingQueue={lmsGradingQueue}
          onLmsGradingQueueChange={setLmsGradingQueue}
          lmsLiveSessions={lmsLiveSessions}
          onLmsLiveSessionsChange={setLmsLiveSessions}
          documents={managedDocuments}
          onDocumentsChange={setManagedDocuments}
          onOpenPublicVerify={handleOpenPublicVerify}
          onOpenApplicationStatus={handleOpenApplicationStatus}
          onOpenReportCard={handleOpenReportCard}
          tenantMotionConfig={activeTenantMotionConfig}
          onSaveTenantMotionConfig={(nextCfg) =>
            setTenantMotionBySlug((prev) => ({ ...prev, [activeBrand.slug]: nextCfg }))
          }
          localMediaPreviews={localMediaPreviews}
          onRegisterLocalMediaPreview={handleRegisterLocalMediaPreview}
          onOpenTenantLanding={() => {
            setLandingScope('tenant');
            handleNavigate('/');
          }}
          onNavigate={handleNavigate}
          onOpenDevMode={() => setDevModeOpen(true)}
        />
      )}

      {route === '/portal' && (
        <ParentStudentWorkspace
          locale={locale}
          onToggleLocale={handleToggleLocale}
          brand={activeBrand}
          receipts={bankReceipts}
          onReceiptsChange={setBankReceipts}
          lmsCourses={lmsCourses}
          lmsQuestionBank={lmsQuestionBank}
          lmsAssessments={lmsAssessments}
          lmsDiscussions={lmsDiscussions}
          onLmsDiscussionsChange={setLmsDiscussions}
          onOpenReportCard={handleOpenReportCard}
          onOpenApplicationStatus={handleOpenApplicationStatus}
          onNavigate={handleNavigate}
          onOpenDevMode={() => setDevModeOpen(true)}
        />
      )}

      {route === '/super-admin' && (
        <SuperAdminWorkspace
          locale={locale}
          onToggleLocale={handleToggleLocale}
          tenants={tenants}
          onAddTenant={handleAddTenant}
          onUpdateTenant={handleUpdateTenant}
          onToggleTenantStatus={handleToggleTenantStatus}
          platformMotionConfig={platformMotionConfig}
          onSavePlatformMotionConfig={setPlatformMotionConfig}
          localMediaPreviews={localMediaPreviews}
          onRegisterLocalMediaPreview={handleRegisterLocalMediaPreview}
          onOpenPlatformLanding={() => {
            setLandingScope('platform');
            handleNavigate('/');
          }}
          onNavigate={handleNavigate}
          onOpenDevMode={() => setDevModeOpen(true)}
        />
      )}

      {/* Bilingual Printable Report Card Preview Modal */}
      <ReportCardPreviewModal
        isOpen={Boolean(activeReportCard)}
        onClose={() => setActiveReportCard(null)}
        locale={locale}
        brand={activeBrand}
        reportCard={activeReportCard}
      />

      {/* Hidden-by-Default Developer / Architecture Inspector */}
      <DevModeInspectorModal
        isOpen={devModeOpen}
        onClose={() => setDevModeOpen(false)}
        tenants={tenants}
        applications={devApplications}
        students={devStudents}
        guardians={devGuardians}
        transfers={devTransfers}
        onAddTenant={handleAddTenant}
        onToggleTenantStatus={handleToggleTenantStatus}
        onSubmitApplication={(app) => setDevApplications((prev) => [app, ...prev])}
        onReviewApplication={(id, status) =>
          setDevApplications((prev) => prev.map((a) => (a.id === id ? { ...a, status } : a)))
        }
        onApproveApplication={(result) => {
          setDevApplications((prev) =>
            prev.map((a) =>
              a.id === result.updatedApplication.id ? result.updatedApplication : a,
            ),
          );
          setDevStudents((prev) => [result.newStudent, ...prev]);
          if (!result.guardianReused) {
            setDevGuardians((prev) => [result.guardian, ...prev]);
          }
        }}
        onIssueTransfer={(transfer, updatedStudent) => {
          setDevTransfers((prev) => [transfer, ...prev]);
          setDevStudents((prev) =>
            prev.map((s) => (s.id === updatedStudent.id ? updatedStudent : s)),
          );
        }}
      />
    </div>
  );
}
