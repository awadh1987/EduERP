import { useEffect, useState, type CSSProperties } from 'react';
import { DevModeInspectorModal } from './components/DevModeInspectorModal';
import { OnlineAdmissionsWizard } from './components/erp/OnlineAdmissionsWizard';
import { ParentStudentWorkspace } from './components/erp/ParentStudentWorkspace';
import { PortalLoginScreen } from './components/erp/PortalLoginScreen';
import { PublicSchoolSite } from './components/erp/PublicSchoolSite';
import { ReportCardPreviewModal } from './components/erp/ReportCardPreviewModal';
import { SchoolAdminWorkspace } from './components/erp/SchoolAdminWorkspace';
import { SuperAdminWorkspace } from './components/erp/SuperAdminWorkspace';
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
import type { TenantRecord } from './utils/schemaParser';

export default function App() {
  // Core live ERP navigation, white-label theme, and bilingual RTL/LTR state
  const [route, setRoute] = useState<PortalRoute>('/');
  const [locale, setLocale] = useState<PortalLocale>('en');
  const [presets, setPresets] = useState<SchoolBrandPreset[]>(ALL_SCHOOL_PRESETS);
  const [activePresetSlug, setActivePresetSlug] = useState<string>(ALL_SCHOOL_PRESETS[0].slug);
  const [activeRole, setActiveRole] = useState<DemoRoleKey>('principal');
  const [activeAdminModule, setActiveAdminModule] =
    useState<AdminDashboardModuleKey>('admissions');

  // Shared live operational records across Public Site, Parent Portal, Admin, and Super Admin
  const [tenants, setTenants] = useState<TenantRecord[]>(INITIAL_TENANTS);
  const [portalAdmissions, setPortalAdmissions] = useState<PortalAdmissionItem[]>(
    INITIAL_LIVE_ADMISSIONS,
  );
  const [bankReceipts, setBankReceipts] = useState<PortalBankReceipt[]>(INITIAL_LIVE_RECEIPTS);
  const [custodians, setCustodians] = useState<CustodianClearingRow[]>(
    INITIAL_CUSTODIAN_CLEARING,
  );
  const [activeReportCard, setActiveReportCard] = useState<ReportCardPayload | null>(null);

  // Secondary hidden-by-default Platform Internals (Dev Mode) state
  const [devModeOpen, setDevModeOpen] = useState(false);
  const [devApplications, setDevApplications] =
    useState<AdmissionApplicationRecord[]>(INITIAL_APPLICATIONS);
  const [devStudents, setDevStudents] = useState<StudentRecord[]>(INITIAL_STUDENTS);
  const [devGuardians, setDevGuardians] = useState<GuardianRecord[]>(INITIAL_GUARDIANS);
  const [devTransfers, setDevTransfers] = useState<TransferRecord[]>(INITIAL_TRANSFERS);

  const activeBrand = presets.find((p) => p.slug === activePresetSlug) ?? presets[0];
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
    setActiveRole(role);
    const dest = resolveRoleDestination(role);
    if (dest.route === '/dashboard') {
      setActiveAdminModule(dest.defaultModule);
    }
    setRoute(dest.route);
  }

  function handleNavigate(nextRoute: PortalRoute) {
    setRoute(nextRoute);
    window.scrollTo({ top: 0, behavior: 'smooth' });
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

  return (
    <div dir={dir} style={themeVars} className="min-h-screen">
      {route === '/' && (
        <PublicSchoolSite
          locale={locale}
          onToggleLocale={handleToggleLocale}
          brand={activeBrand}
          allPresets={presets}
          onSelectPreset={setActivePresetSlug}
          onNavigate={handleNavigate}
          onOpenDevMode={() => setDevModeOpen(true)}
        />
      )}

      {route === '/apply' && (
        <OnlineAdmissionsWizard
          locale={locale}
          onToggleLocale={handleToggleLocale}
          brand={activeBrand}
          admissions={portalAdmissions}
          onSubmitted={(updated) => setPortalAdmissions(updated)}
          onNavigate={handleNavigate}
          onReviewAsRegistrar={() => {
            setActiveRole('registrar');
            setActiveAdminModule('admissions');
            setRoute('/dashboard');
          }}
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
          onOpenReportCard={(payload) => setActiveReportCard(payload)}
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
          onOpenReportCard={(payload) => setActiveReportCard(payload)}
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
          onToggleTenantStatus={handleToggleTenantStatus}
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
