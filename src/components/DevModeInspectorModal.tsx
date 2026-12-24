import { useState } from 'react';
import {
  ArrowLeft,
  BookOpen,
  ClipboardCheck,
  Container,
  Database,
  FileCode2,
  GraduationCap,
  Landmark,
  RefreshCw,
  Route,
  Server,
  ShieldCheck,
  X,
} from 'lucide-react';
import { AcademicsOpsView } from './AcademicsOpsView';
import { AuthRbacView } from './AuthRbacView';
import { ControlPlaneTenantsView } from './ControlPlaneTenantsView';
import { DevOpsInfraView } from './DevOpsInfraView';
import { FinanceHrOpsView } from './FinanceHrOpsView';
import { MigrationFilesView } from './MigrationFilesView';
import { QaReleaseReadinessView } from './QaReleaseReadinessView';
import { RouterRegistryView } from './RouterRegistryView';
import { SchemaExplorerView } from './SchemaExplorerView';
import { SisAdmissionsView } from './SisAdmissionsView';
import { WorkersSyncView } from './WorkersSyncView';
import {
  CONTROL_SCHEMA,
  PHASE1_FILES,
  REGISTERED_ROUTERS,
  TENANT_SCHEMA,
} from '../data/phase1Artifacts';
import type {
  AdmissionApplicationRecord,
  GuardianRecord,
  StudentRecord,
  TransferRecord,
} from '../utils/authSisLogic';
import type { TenantRecord } from '../utils/schemaParser';

type DevSectionKey =
  | 'qa'
  | 'devops'
  | 'schema'
  | 'files'
  | 'routers'
  | 'tenants'
  | 'auth'
  | 'sis'
  | 'academics'
  | 'finance'
  | 'sync';

const DEV_NAV_ITEMS: Array<{
  key: DevSectionKey;
  label: string;
  icon: typeof Database;
}> = [
  { key: 'qa', label: 'Release & QA', icon: ClipboardCheck },
  { key: 'devops', label: 'DevOps & Fleet CLI', icon: Container },
  { key: 'schema', label: 'Schema Explorer', icon: Database },
  { key: 'files', label: 'Source & Migrations', icon: FileCode2 },
  { key: 'routers', label: 'Router Registry', icon: Route },
  { key: 'tenants', label: 'Control Plane', icon: Server },
  { key: 'auth', label: 'Auth & RBAC', icon: ShieldCheck },
  { key: 'sis', label: 'SIS & Admissions', icon: GraduationCap },
  { key: 'academics', label: 'Academics & LMS', icon: BookOpen },
  { key: 'finance', label: 'Finance, HR & Ops', icon: Landmark },
  { key: 'sync', label: 'Workers & Sync', icon: RefreshCw },
];

interface DevModeInspectorModalProps {
  isOpen: boolean;
  onClose: () => void;
  tenants: TenantRecord[];
  applications: AdmissionApplicationRecord[];
  students: StudentRecord[];
  guardians: GuardianRecord[];
  transfers: TransferRecord[];
  onAddTenant: (tenant: TenantRecord) => void;
  onToggleTenantStatus: (id: string) => void;
  onSubmitApplication: (app: AdmissionApplicationRecord) => void;
  onReviewApplication: (id: string, status: AdmissionApplicationRecord['status']) => void;
  onApproveApplication: (result: {
    updatedApplication: AdmissionApplicationRecord;
    newStudent: StudentRecord;
    guardian: GuardianRecord;
    guardianReused: boolean;
  }) => void;
  onIssueTransfer: (transfer: TransferRecord, updatedStudent: StudentRecord) => void;
}

export function DevModeInspectorModal({
  isOpen,
  onClose,
  tenants,
  applications,
  students,
  guardians,
  transfers,
  onAddTenant,
  onToggleTenantStatus,
  onSubmitApplication,
  onReviewApplication,
  onApproveApplication,
  onIssueTransfer,
}: DevModeInspectorModalProps) {
  const [activeSection, setActiveSection] = useState<DevSectionKey>('qa');
  const [selectedFileId, setSelectedFileId] = useState<string>('mig-tenant-0003');
  const [showProvisionModal, setShowProvisionModal] = useState(false);

  if (!isOpen) return null;

  function openMigrationFile(fileId: string) {
    setSelectedFileId(fileId);
    setActiveSection('files');
  }

  return (
    <div
      dir="ltr"
      role="dialog"
      aria-modal="true"
      aria-label="Platform Internals Developer Inspector"
      className="fixed inset-0 z-50 flex flex-col bg-slate-50 text-slate-900"
    >
      <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-slate-200 bg-white px-4 sm:px-6">
        <div className="flex items-center gap-4 min-w-0">
          <button
            type="button"
            onClick={onClose}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap shrink-0 hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back to Live ERP</span>
          </button>
          <div className="min-w-0">
            <div className="truncate font-display text-sm font-bold text-slate-900">
              Platform Internals & Architecture Inspector
            </div>
            <div className="hidden text-xs text-slate-500 sm:block tabular-nums">
              {CONTROL_SCHEMA.tables.length + TENANT_SCHEMA.tables.length} tables ·{' '}
              {PHASE1_FILES.length} source files · {REGISTERED_ROUTERS.length} FastAPI routers
            </div>
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          aria-label="Close developer inspector"
          className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
        >
          <X className="h-5 w-5" aria-hidden="true" />
        </button>
      </header>

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white overflow-y-auto md:flex">
          <nav aria-label="Architecture modules" className="space-y-1 p-3">
            {DEV_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = activeSection === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => setActiveSection(item.key)}
                  className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-xs font-medium whitespace-nowrap transition-colors ${
                    active
                      ? 'bg-[#1E3A8A]/10 text-[#1E3A8A]'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </nav>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          <div className="flex gap-1.5 overflow-x-auto border-b border-slate-200 bg-white px-4 py-2 md:hidden">
            {DEV_NAV_ITEMS.map((item) => (
              <button
                key={item.key}
                type="button"
                onClick={() => setActiveSection(item.key)}
                className={`rounded-md px-2.5 py-1.5 text-xs font-medium whitespace-nowrap shrink-0 ${
                  activeSection === item.key
                    ? 'bg-[#1E3A8A] text-white'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>

          <div className="flex-1 overflow-y-auto p-4 sm:p-8">
            <div className="mx-auto max-w-6xl">
              {activeSection === 'qa' && <QaReleaseReadinessView onOpenFile={openMigrationFile} />}
              {activeSection === 'devops' && (
                <DevOpsInfraView tenants={tenants} onOpenFile={openMigrationFile} />
              )}
              {activeSection === 'schema' && (
                <SchemaExplorerView onOpenMigrationFile={openMigrationFile} />
              )}
              {activeSection === 'files' && (
                <MigrationFilesView
                  selectedFileId={selectedFileId}
                  onSelectFile={setSelectedFileId}
                />
              )}
              {activeSection === 'routers' && (
                <RouterRegistryView onOpenFile={openMigrationFile} />
              )}
              {activeSection === 'tenants' && (
                <ControlPlaneTenantsView
                  tenants={tenants}
                  onAddTenant={onAddTenant}
                  onToggleStatus={onToggleTenantStatus}
                  showModal={showProvisionModal}
                  onCloseModal={() => setShowProvisionModal(false)}
                />
              )}
              {activeSection === 'auth' && <AuthRbacView onOpenFile={openMigrationFile} />}
              {activeSection === 'sis' && (
                <SisAdmissionsView
                  applications={applications}
                  students={students}
                  guardians={guardians}
                  transfers={transfers}
                  onSubmitApplication={onSubmitApplication}
                  onReviewApplication={onReviewApplication}
                  onApproveApplication={onApproveApplication}
                  onIssueTransfer={onIssueTransfer}
                  onOpenFile={openMigrationFile}
                />
              )}
              {activeSection === 'academics' && (
                <AcademicsOpsView onOpenFile={openMigrationFile} />
              )}
              {activeSection === 'finance' && <FinanceHrOpsView onOpenFile={openMigrationFile} />}
              {activeSection === 'sync' && <WorkersSyncView onOpenFile={openMigrationFile} />}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
