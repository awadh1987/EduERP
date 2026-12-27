import { useState } from 'react';
import {
  AlertTriangle,
  Archive,
  Bell,
  BookMarked,
  Bus,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  GitBranch,
  GraduationCap,
  HeartPulse,
  Image,
  Landmark,
  Layers,
  LayoutTemplate,
  Menu,
  Palette,
  PieChart,
  QrCode,
  Scale,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  UserCheck,
  Users,
  Video,
  Wallet,
  X,
  BarChart3,
} from 'lucide-react';
import { AdminLmsAnalytics } from './AdminLmsAnalytics';
import { ApprovalsInboxPanel } from './ApprovalsInboxPanel';
import { BulkImportExportModal } from './BulkImportExportModal';
import { CampusLifeHubPanel } from './CampusLifeHubPanel';
import { AiCopilotWorkspacePanel } from './AiCopilotWorkspacePanel';
import { CanteenWalletPosPanel } from './CanteenWalletPosPanel';
import { CommsAndWebhooksHub } from './CommsAndWebhooksHub';
import { CurriculaStudioPanel } from './CurriculaStudioPanel';
import { DocumentLifecyclePanel } from './DocumentLifecyclePanel';
import { HealthCounselingPanel } from './HealthCounselingPanel';
import { ActionButton } from './ActionButton';
import { useProcessingOverlay } from './BrandedProcessingOverlay';
import { LandingMotionStudioPanel } from './LandingMotionStudioPanel';
import { MediaPipelineManager } from './MediaPipelineManager';
import { MultiScopeLibraryPanel } from './MultiScopeLibraryPanel';
import { PersistentTopbar } from './PersistentTopbar';
import { RemoteExamsProctorConsole } from './RemoteExamsProctorConsole';
import { Staff360ProfilePanel } from './Staff360ProfilePanel';
import { Student360ProfilePanel } from './Student360ProfilePanel';
import { TeacherCourseStudio } from './TeacherCourseStudio';
import {
  TenantBillingInfraHub,
  TenantBillingStatusBanner,
} from './TenantBillingInfraHub';
import type { SubscriptionStatus } from '../../utils/phaseE10CommercialSaasLogic';
import type { LandingMotionConfig } from '../../utils/phaseE91LandingMotionLogic';
import { UniversalUploader } from './UniversalUploader';
import { WorkflowThresholdStudioPanel } from './WorkflowThresholdStudioPanel';
import {
  buildSeedApprovalInstances,
  buildSeedApprovalWorkflows,
  buildSeedDelegations,
  type ApprovalDelegationRecord,
  type ApprovalInstanceRecord,
  type ApprovalWorkflowDef,
} from '../../utils/phaseE83ApprovalsUiLogic';
import {
  buildSeedStaff360Profiles,
  buildSeedStudent360Profiles,
  calculateDossierCompleteness,
  type Staff360Profile,
  type Student360Profile,
} from '../../utils/phaseE72DossiersLogic';
import {
  DEFAULT_ENABLED_MODULES,
  INITIAL_PUBLIC_APPLICATION_STATUSES,
  isAdminModuleEnabled,
  type EnabledModulesMap,
  type OptionalFeatureModuleKey,
} from '../../utils/phaseE4CampusLifeLogic';
import type {
  BulkEntityType,
  ManagedDocumentRecord,
} from '../../utils/phaseE2WorkspaceLogic';
import {
  INITIAL_GRADE_STAGE_METRICS,
  type GradingQueueItem,
  type LiveClassroomSession,
  type LmsAssessment,
  type LmsCourse,
  type QuestionBankItem,
} from '../../utils/onlineLearningLogic';
import campusHeroImg from '../../assets/images/school_campus_hero_1798129782778.jpg';
import stemLabImg from '../../assets/images/stem_lab_program_1798129785223.jpg';
import libraryHallImg from '../../assets/images/school_library_hall_1798129786036.jpg';
import studentPortraitImg from '../../assets/images/student_portrait_avatar_1798322253479.jpg';
import teacherPortraitImg from '../../assets/images/teacher_portrait_avatar_1798322252976.jpg';
import type {
  AdminDashboardModuleKey,
  PortalAdmissionItem,
  PortalBankReceipt,
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';
import { verifyBankTransferReceipt } from '../../utils/frontendPortalsLogic';
import {
  DEMO_ROLE_LIST,
  DEMO_ROLE_PROFILES,
  buildReportCardPayload,
  formatMoney,
  isDemoLoginEnabled,
  type DemoRoleKey,
  type ReportCardPayload,
} from '../../utils/liveErpAppLogic';
import {
  PHASE8_BUDGET_LINES,
  PHASE8_LOCKED_FX_RATE,
  PHASE8_SEPARATED_GRADES,
  PHASE8_SHAREHOLDERS,
  evaluateBudgetVsActual,
  filterSeparatedGrades,
  formatPhase8Currency,
  settleCustodianClearingEntry,
  type BudgetPeriodScope,
  type CustodianClearingRow,
  type DisplayCurrency,
  type EducationStageCode,
  type SectionGenderScope,
} from '../../utils/phase8BudgetEquityLogic';

interface EnrolledStudent {
  id: string;
  admissionNo: string;
  nameAr: string;
  nameEn: string;
  grade: string;
  campus: string;
  guardianName: string;
  attendancePct: number;
  status: 'ENROLLED' | 'TRANSFERRED';
}

interface SchoolAdminWorkspaceProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  brand: SchoolBrandPreset;
  onUpdateBrand: (patch: Partial<SchoolBrandPreset>) => void;
  activeRole: DemoRoleKey;
  onSwitchRole: (role: DemoRoleKey) => void;
  activeModule: AdminDashboardModuleKey;
  onSelectModule: (mod: AdminDashboardModuleKey) => void;
  admissions: PortalAdmissionItem[];
  onAdmissionsChange: (next: PortalAdmissionItem[]) => void;
  receipts: PortalBankReceipt[];
  onReceiptsChange: (next: PortalBankReceipt[]) => void;
  custodians: CustodianClearingRow[];
  onCustodiansChange: (next: CustodianClearingRow[]) => void;
  lmsCourses: LmsCourse[];
  onLmsCoursesChange: (next: LmsCourse[]) => void;
  lmsQuestionBank: QuestionBankItem[];
  onLmsQuestionBankChange: (next: QuestionBankItem[]) => void;
  lmsAssessments: LmsAssessment[];
  onLmsAssessmentsChange: (next: LmsAssessment[]) => void;
  lmsGradingQueue: GradingQueueItem[];
  onLmsGradingQueueChange: (next: GradingQueueItem[]) => void;
  lmsLiveSessions: LiveClassroomSession[];
  onLmsLiveSessionsChange: (next: LiveClassroomSession[]) => void;
  documents: ManagedDocumentRecord[];
  onDocumentsChange: (next: ManagedDocumentRecord[]) => void;
  onOpenPublicVerify: (token: string) => void;
  onOpenApplicationStatus?: (token: string) => void;
  onOpenReportCard: (payload: ReportCardPayload) => void;
  tenantMotionConfig: LandingMotionConfig;
  onSaveTenantMotionConfig: (next: LandingMotionConfig) => void;
  localMediaPreviews?: Record<string, string>;
  onRegisterLocalMediaPreview?: (logicalUrl: string, objectUrl: string) => void;
  onOpenTenantLanding?: () => void;
  onNavigate: (route: PortalRoute) => void;
  onOpenDevMode: () => void;
}

const SIDEBAR_GROUPS: Array<{
  titleAr: string;
  titleEn: string;
  items: Array<{ key: AdminDashboardModuleKey; labelAr: string; labelEn: string; icon: typeof Users }>;
}> = [
  {
    titleAr: 'الطلاب والأكاديمية',
    titleEn: 'Students & Academics',
    items: [
      { key: 'admissions', labelAr: 'القبول والتسجيل', labelEn: 'Admissions', icon: UserCheck },
      { key: 'students', labelAr: 'دليل الطلاب', labelEn: 'Students', icon: Users },
      { key: 'attendance', labelAr: 'الحضور والغياب', labelEn: 'Attendance', icon: ClipboardCheck },
      { key: 'timetable', labelAr: 'الجدول المدرسي', labelEn: 'Timetable', icon: CalendarClock },
      { key: 'gradebook', labelAr: 'الدرجات والشهادات', labelEn: 'Gradebook & PDF', icon: GraduationCap },
      { key: 'curricula', labelAr: 'استوديو المناهج العلمية', labelEn: 'Curricula Studio', icon: BookMarked },
      { key: 'remote_exams', labelAr: 'الاختبارات عن بُعد والمراقبة', labelEn: 'Remote Exams & Proctoring', icon: ShieldCheck },
      { key: 'online_learning', labelAr: 'التعليم الإلكتروني', labelEn: 'Online Learning', icon: Video },
      { key: 'lms_insights', labelAr: 'تحليلات التعلم الإلكتروني', labelEn: 'LMS Insights', icon: BarChart3 },
      { key: 'academic_grades', labelAr: 'المراحل والشعب (35)', labelEn: 'Grades & Sections', icon: Layers },
    ],
  },
  {
    titleAr: 'المالية والحوكمة',
    titleEn: 'Finance & Governance',
    items: [
      { key: 'approvals', labelAr: 'الاعتمادات التنفيذية', labelEn: 'Approvals', icon: ShieldCheck },
      { key: 'approval_workflows', labelAr: 'مسارات الاعتماد والحدود', labelEn: 'Approval Workflows', icon: GitBranch },
      { key: 'finance', labelAr: 'الفواتير والتحقق البنكي', labelEn: 'Invoices & Receipts', icon: Wallet },
      { key: 'budget_vs_actual', labelAr: 'الميزانية والانحرافات', labelEn: 'Budget vs. Actual', icon: PieChart },
      { key: 'shareholders_equity', labelAr: 'المساهمون والعهد', labelEn: 'Equity & Clearing', icon: Scale },
      { key: 'hr_payroll', labelAr: 'الموارد البشرية والرواتب', labelEn: 'HR & Payroll', icon: Landmark },
    ],
  },
  {
    titleAr: 'العمليات والحياة المدرسية',
    titleEn: 'Campus Operations & Life',
    items: [
      { key: 'transport', labelAr: 'النقل والحافلات', labelEn: 'Transport', icon: Bus },
      { key: 'library_inventory', labelAr: 'المكتبات متعددة النطاق', labelEn: 'Multi-Scope Libraries', icon: BookMarked },
      { key: 'health_counseling', labelAr: 'العيادة والإرشاد (ABAC)', labelEn: 'Health & Counseling', icon: HeartPulse },
      { key: 'canteen_wallet', labelAr: 'المحفظة والمقصف POS', labelEn: 'Wallet & Canteen POS', icon: Wallet },
      { key: 'campus_life_hub', labelAr: 'الاحتياط، السكن، PTC والجودة', labelEn: 'Substitutions, Hostel & QA', icon: Sparkles },
      { key: 'ai_copilot', labelAr: 'المساعد الذكي (AI Copilot)', labelEn: 'AI Copilot & Assistants', icon: ShieldCheck },
      { key: 'templates', labelAr: 'قوالب الإشعارات', labelEn: 'Messaging Templates', icon: Bell },
    ],
  },
  {
    titleAr: 'الهوية والموقع والفوترة',
    titleEn: 'Billing, Infra & Branding',
    items: [
      { key: 'billing_infra', labelAr: 'الفوترة والبنية التحتية', labelEn: 'Billing & Infrastructure', icon: Landmark },
      { key: 'branding', labelAr: 'الهوية البصرية', labelEn: 'White-Label Theme', icon: Palette },
      { key: 'cms', labelAr: 'محرر الموقع العام', labelEn: 'Landing Page CMS', icon: LayoutTemplate },
      { key: 'media', labelAr: 'مكتبة الوسائط', labelEn: 'Media Gallery', icon: Image },
      { key: 'backups', labelAr: 'النسخ الاحتياطي', labelEn: 'School Backups', icon: Archive },
    ],
  },
];

const INITIAL_DIRECTORY: EnrolledStudent[] = [
  {
    id: 'st-1',
    admissionNo: 'ADM-2026-0041',
    nameAr: 'سلمى عبدالله اليافعي',
    nameEn: 'Salma Abdullah Al-Yafei',
    grade: 'Grade 6 - B (Girls)',
    campus: 'Girls Wing',
    guardianName: 'Abdullah Al-Yafei',
    attendancePct: 98,
    status: 'ENROLLED',
  },
  {
    id: 'st-2',
    admissionNo: 'ADM-2026-0089',
    nameAr: 'يوسف عبدالله اليافعي',
    nameEn: 'Yousef Abdullah Al-Yafei',
    grade: 'Grade 4 - A (Boys)',
    campus: 'Boys Wing',
    guardianName: 'Abdullah Al-Yafei',
    attendancePct: 96,
    status: 'ENROLLED',
  },
  {
    id: 'st-3',
    admissionNo: 'ADM-2026-0112',
    nameAr: 'عمر فيصل السقاف',
    nameEn: 'Omar Faisal Al-Saqqaf',
    grade: 'Grade 9 - A (Boys)',
    campus: 'Boys Wing',
    guardianName: 'Faisal Al-Saqqaf',
    attendancePct: 94,
    status: 'ENROLLED',
  },
  {
    id: 'st-4',
    admissionNo: 'ADM-2026-0124',
    nameAr: 'مريم خالد الزبيدي',
    nameEn: 'Maryam Khaled Al-Zubaidi',
    grade: 'Grade 10 - B (Girls)',
    campus: 'Girls Wing',
    guardianName: 'Khaled Al-Zubaidi',
    attendancePct: 99,
    status: 'ENROLLED',
  },
];

const INITIAL_TIMETABLE = [
  { id: 'tt-1', dayAr: 'الأحد', dayEn: 'Sun', period: '08:00', subjectAr: 'الرياضيات', subjectEn: 'Mathematics', teacher: 'Omar Bawazir', room: 'Lab 204' },
  { id: 'tt-2', dayAr: 'الأحد', dayEn: 'Sun', period: '09:00', subjectAr: 'العلوم التطبيقية', subjectEn: 'Applied Science', teacher: 'Huda Al-Sharif', room: 'STEM Lab 1' },
  { id: 'tt-3', dayAr: 'الإثنين', dayEn: 'Mon', period: '08:00', subjectAr: 'اللغة العربية', subjectEn: 'Arabic Literature', teacher: 'Nasser Al-Ahmadi', room: 'Room 105' },
  { id: 'tt-4', dayAr: 'الثلاثاء', dayEn: 'Tue', period: '10:00', subjectAr: 'الروبوتيك والحاسوب', subjectEn: 'Robotics & ICT', teacher: 'Omar Bawazir', room: 'STEM Lab 1' },
];

export function SchoolAdminWorkspace({
  locale,
  onToggleLocale,
  brand,
  onUpdateBrand,
  activeRole,
  onSwitchRole,
  activeModule,
  onSelectModule,
  admissions,
  onAdmissionsChange,
  receipts,
  onReceiptsChange,
  custodians,
  onCustodiansChange,
  lmsCourses,
  onLmsCoursesChange,
  lmsQuestionBank,
  onLmsQuestionBankChange,
  lmsAssessments,
  onLmsAssessmentsChange,
  lmsGradingQueue,
  onLmsGradingQueueChange,
  lmsLiveSessions,
  onLmsLiveSessionsChange,
  documents,
  onDocumentsChange,
  onOpenPublicVerify,
  onOpenApplicationStatus,
  onOpenReportCard,
  tenantMotionConfig,
  onSaveTenantMotionConfig,
  localMediaPreviews,
  onRegisterLocalMediaPreview,
  onOpenTenantLanding,
  onNavigate,
}: SchoolAdminWorkspaceProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [bulkModalEntity, setBulkModalEntity] = useState<BulkEntityType | null>(null);
  const [bulkCommitNotice, setBulkCommitNotice] = useState<string | null>(null);
  const [billingStatus, setBillingStatus] = useState<SubscriptionStatus>(
    brand.slug === 'alnoor-academy' ? 'PAST_DUE' : 'ACTIVE',
  );
  const [enabledModules, setEnabledModules] = useState<EnabledModulesMap>(DEFAULT_ENABLED_MODULES);
  const [aiDrawerOpen, setAiDrawerOpen] = useState(false);
  const [admissionsActionNotice, setAdmissionsActionNotice] = useState<string | null>(null);

  // Phase E8.3: Executive Approvals, Workflow Studio & Out-of-Office Delegations
  const [approvalWorkflows, setApprovalWorkflows] = useState<ApprovalWorkflowDef[]>(() =>
    buildSeedApprovalWorkflows(brand.sector),
  );
  const [approvalInstances, setApprovalInstances] = useState<ApprovalInstanceRecord[]>(() =>
    buildSeedApprovalInstances(brand.slug),
  );
  const [approvalDelegations, setApprovalDelegations] = useState<ApprovalDelegationRecord[]>(() =>
    buildSeedDelegations(),
  );
  const pendingApprovalsCount = approvalInstances.filter(
    (inst) => !inst.isMine && (inst.status === 'IN_PROGRESS' || inst.status === 'CHANGES_REQUESTED'),
  ).length;

  // Interactive operational states
  const [directory, setDirectory] = useState<EnrolledStudent[]>(INITIAL_DIRECTORY);
  const [studentQuery, setStudentQuery] = useState('');
  const [student360Profiles, setStudent360Profiles] = useState<Student360Profile[]>(() =>
    buildSeedStudent360Profiles(brand.slug, studentPortraitImg),
  );
  const [selectedStudent360Id, setSelectedStudent360Id] = useState<string | null>(null);
  const [staff360Profiles, setStaff360Profiles] = useState<Staff360Profile[]>(() =>
    buildSeedStaff360Profiles(brand.slug, teacherPortraitImg),
  );
  const [selectedStaff360Id, setSelectedStaff360Id] = useState<string | null>(null);
  const [attendanceMap, setAttendanceMap] = useState<Record<string, 'PRESENT' | 'ABSENT' | 'LATE'>>({
    'st-1': 'PRESENT',
    'st-2': 'PRESENT',
    'st-3': 'ABSENT',
    'st-4': 'PRESENT',
  });
  const [absenceAlertSent, setAbsenceAlertSent] = useState<string | null>(null);

  // Timetable clash detector state
  const [timetable, setTimetable] = useState(INITIAL_TIMETABLE);
  const [clashWarning, setClashWarning] = useState<string | null>(null);

  // Gradebook scores state
  const [gradebookScores, setGradebookScores] = useState<Record<string, number>>({
    MATH: 96,
    SCI: 94,
    ARB: 98,
    ENG: 92,
    ICT: 95,
  });

  // Budget & 35-grade filters
  const [budgetCurrency, setBudgetCurrency] = useState<DisplayCurrency>('YER');
  const [budgetPeriod, setBudgetPeriod] = useState<BudgetPeriodScope>('ANNUAL');
  const [gradeStage, setGradeStage] = useState<'ALL' | EducationStageCode>('ALL');
  const [gradeGender, setGradeGender] = useState<'ALL' | SectionGenderScope>('ALL');

  // HR, Templates, Backups feedback
  const [payrollPosted, setPayrollPosted] = useState(false);
  const [templateBody, setTemplateBody] = useState(
    'Dear Parent, {{student_name}} was marked absent today ({{date}}). Reply for assistance.',
  );
  const [templateSaved, setTemplateSaved] = useState(false);
  const [backupNotice, setBackupNotice] = useState<string | null>(null);

  function handleToggleEnabledModule(key: OptionalFeatureModuleKey) {
    setEnabledModules((prev) => {
      const next = { ...prev, [key]: !prev[key] };
      if (!next[key] && activeModule === key) {
        onSelectModule('admissions');
      }
      return next;
    });
  }

  const roleProfile = DEMO_ROLE_PROFILES[activeRole];
  const allNavItems = SIDEBAR_GROUPS.flatMap((g) => g.items);
  const currentNav = allNavItems.find((i) => i.key === activeModule) ?? allNavItems[0];

  const budgetEval = evaluateBudgetVsActual(
    PHASE8_BUDGET_LINES,
    budgetPeriod,
    PHASE8_LOCKED_FX_RATE,
  );
  const filteredGrades = filterSeparatedGrades(
    PHASE8_SEPARATED_GRADES,
    gradeStage,
    gradeGender,
  );

  function handleApproveAdmission(item: PortalAdmissionItem) {
    onAdmissionsChange(
      admissions.map((a) => (a.id === item.id ? { ...a, status: 'ENROLLED' } : a)),
    );
    const nextNum = String(directory.length + 130).padStart(4, '0');
    const newStudent: EnrolledStudent = {
      id: `st-${Date.now()}`,
      admissionNo: `ADM-2026-${nextNum}`,
      nameAr: item.studentNameAr,
      nameEn: item.studentNameEn,
      grade: item.gradeLabel,
      campus: item.campusCode,
      guardianName: item.guardianPhone,
      attendancePct: 100,
      status: 'ENROLLED',
    };
    setDirectory((prev) => [newStudent, ...prev]);
  }

  function handleRejectAdmission(id: string) {
    onAdmissionsChange(
      admissions.map((a) => (a.id === id ? { ...a, status: 'ACCEPTED' } : a)),
    );
  }

  function handleDispatchAbsenceAlerts() {
    const absentNames = directory
      .filter((s) => attendanceMap[s.id] === 'ABSENT')
      .map((s) => (isAr ? s.nameAr : s.nameEn));
    setAbsenceAlertSent(
      absentNames.length > 0
        ? isAr
          ? `تم إرسال تنبيه غياب عبر واتساب/SMS لأولياء أمور: ${absentNames.join('، ')}`
          : `Dispatched WhatsApp/SMS absence alerts for: ${absentNames.join(', ')}`
        : isAr
          ? 'لا يوجد طلاب غائبون اليوم.'
          : 'No absent students to notify today.',
    );
  }

  function handleTestTimetableClash() {
    const conflict = timetable.find(
      (slot) => slot.dayEn === 'Sun' && slot.period === '08:00' && slot.teacher === 'Omar Bawazir',
    );
    if (conflict) {
      setClashWarning(
        isAr
          ? 'تعارض مكتشف: المعلم Omar Bawazir لديه حصة رياضيات يوم الأحد 08:00 في Lab 204.'
          : 'Clash detected: Teacher Omar Bawazir is already booked Sunday 08:00 in Lab 204.',
      );
      return;
    }
    setTimetable((prev) => [
      ...prev,
      {
        id: `tt-${Date.now()}`,
        dayAr: 'الأربعاء',
        dayEn: 'Wed',
        period: '11:00',
        subjectAr: 'الفيزياء',
        subjectEn: 'Physics',
        teacher: 'Omar Bawazir',
        room: 'Lab 204',
      },
    ]);
  }

  function handlePreviewStudentReportCard(student: EnrolledStudent) {
    const payload = buildReportCardPayload({
      studentNameAr: student.nameAr,
      studentNameEn: student.nameEn,
      admissionNo: student.admissionNo,
      gradeAr: student.grade,
      gradeEn: student.grade,
      attendancePct: student.attendancePct,
      scores: [
        { code: 'MATH', subjectAr: 'الرياضيات', subjectEn: 'Mathematics', score: gradebookScores.MATH },
        { code: 'SCI', subjectAr: 'العلوم', subjectEn: 'Science', score: gradebookScores.SCI },
        { code: 'ARB', subjectAr: 'اللغة العربية', subjectEn: 'Arabic Language', score: gradebookScores.ARB },
        { code: 'ENG', subjectAr: 'اللغة الإنجليزية', subjectEn: 'English Language', score: gradebookScores.ENG },
        { code: 'ICT', subjectAr: 'الحاسوب والروبوتيك', subjectEn: 'Computing & Robotics', score: gradebookScores.ICT },
      ],
    });
    onOpenReportCard(payload);
  }

  const filteredDirectory = directory.filter((s) => {
    const q = studentQuery.trim().toLowerCase();
    if (!q) return true;
    return (
      s.nameEn.toLowerCase().includes(q) ||
      s.nameAr.includes(q) ||
      s.admissionNo.toLowerCase().includes(q) ||
      s.grade.toLowerCase().includes(q)
    );
  });

  const renderSidebarNav = (closeOnSelect?: boolean) => (
    <nav aria-label={isAr ? 'أقسام لوحة الإدارة' : 'Admin navigation'} className="flex-1 space-y-3.5 overflow-y-auto p-3">
      {SIDEBAR_GROUPS.map((group) => {
        const visibleItems = group.items.filter(
          (item) =>
            isAdminModuleEnabled(item.key, enabledModules) &&
            (roleProfile.allowedModules.length === 0 ||
              roleProfile.allowedModules.includes(item.key)),
        );
        if (visibleItems.length === 0) return null;
        return (
          <div key={group.titleEn} className="space-y-0.5">
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              {isAr ? group.titleAr : group.titleEn}
            </div>
            {visibleItems.map((item) => {
              const Icon = item.icon;
              const active = activeModule === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => {
                    onSelectModule(item.key);
                    if (closeOnSelect) setMobileMenuOpen(false);
                  }}
                  className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-1.5 text-xs font-semibold whitespace-nowrap transition-colors ${
                    active
                      ? 'text-white'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                  style={active ? { backgroundColor: 'var(--brand-primary)' } : undefined}
                >
                  <span className="flex items-center gap-2.5 min-w-0 truncate">
                    <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span className="truncate">{isAr ? item.labelAr : item.labelEn}</span>
                  </span>
                  {item.key === 'approvals' && pendingApprovalsCount > 0 && (
                    <span
                      data-testid="sidebar-approvals-badge"
                      className={`inline-flex h-4 min-w-4 items-center justify-center rounded-full px-1 font-mono text-[10px] font-bold tabular-nums ${
                        active
                          ? 'bg-white/25 text-white'
                          : 'bg-amber-600 text-white'
                      }`}
                    >
                      {pendingApprovalsCount}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        );
      })}
    </nav>
  );

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      {/* Desktop Sidebar */}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-e border-slate-200 bg-white lg:flex">
        <div className="flex h-16 shrink-0 items-center gap-3 border-b border-slate-200 px-5">
          <span
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-white"
            style={{ backgroundColor: 'var(--brand-primary)' }}
          >
            <GraduationCap className="h-4 w-4" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <div className="truncate font-display text-sm font-bold text-slate-900">
              {isAr ? brand.nameAr : brand.nameEn}
            </div>
            <div className="truncate text-[11px] text-slate-500">
              {isAr ? roleProfile.titleAr : roleProfile.titleEn}
            </div>
          </div>
        </div>

        {renderSidebarNav(false)}

        <div className="border-t border-slate-200 p-4 text-xs">
          <button
            type="button"
            onClick={() => onNavigate('/')}
            className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
          >
            <span>{isAr ? 'معاينة موقع المدرسة' : 'View Public Site'}</span>
            <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/40"
            onClick={() => setMobileMenuOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-50 flex w-64 flex-col bg-white shadow-xl">
            <div className="flex h-14 items-center justify-between border-b border-slate-200 px-4">
              <span className="truncate font-display text-sm font-bold text-slate-900">
                {isAr ? brand.nameAr : brand.nameEn}
              </span>
              <button
                type="button"
                aria-label="Close menu"
                onClick={() => setMobileMenuOpen(false)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            {renderSidebarNav(true)}
          </aside>
        </div>
      )}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <PersistentTopbar
          locale={locale}
          onToggleLocale={onToggleLocale}
          titleAr={currentNav.labelAr}
          titleEn={currentNav.labelEn}
          subtitleAr={`${brand.nameAr} · الإدارة المدرسية`}
          subtitleEn={`${brand.nameEn} · School Workspace`}
          maxWidthClass="max-w-full"
          aiCopilotEnabled={enabledModules.ai_copilot}
          aiRole={
            activeRole === 'accountant'
              ? 'ACCOUNTANT'
              : activeRole === 'teacher'
                ? 'TEACHER'
                : 'SCHOOL_PRINCIPAL'
          }
          aiTenantSlug={brand.slug}
          aiSector={brand.sector}
          aiEdgeMode={brand.sector === 'PUBLIC'}
          aiDrawerOpenControlled={aiDrawerOpen}
          onAiDrawerOpenChange={setAiDrawerOpen}
          onAiJumpToModule={(hint) => {
            onSelectModule(hint as AdminDashboardModuleKey);
          }}
          pendingApprovalsCount={pendingApprovalsCount}
          onOpenApprovals={() => onSelectModule('approvals')}
          delegations={approvalDelegations}
          onDelegationsChange={setApprovalDelegations}
          approvalWorkflows={approvalWorkflows}
          leftAction={
            <button
              type="button"
              aria-label="Open menu"
              onClick={() => setMobileMenuOpen(true)}
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
            >
              <Menu className="h-5 w-5" aria-hidden="true" />
            </button>
          }
          leadingIcon={
            <span
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-white lg:hidden"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <GraduationCap className="h-4 w-4" aria-hidden="true" />
            </span>
          }
          rightActions={
            isDemoLoginEnabled() ? (
              <select
                aria-label={isAr ? 'تبديل الدور الوظيفي' : 'Switch role'}
                value={activeRole}
                onChange={(e) => onSwitchRole(e.target.value as DemoRoleKey)}
                className="max-w-[144px] truncate rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-semibold text-slate-700"
              >
                {DEMO_ROLE_LIST.map((r) => (
                  <option key={r.role} value={r.role}>
                    {isAr ? r.titleAr : r.titleEn}
                  </option>
                ))}
              </select>
            ) : (
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700">
                {isAr ? roleProfile.titleAr : roleProfile.titleEn}
              </span>
            )
          }
          commandItems={[
            ...SIDEBAR_GROUPS.flatMap((g) =>
              g.items
                .filter((item) => isAdminModuleEnabled(item.key, enabledModules))
                .map((item) => ({
                  id: `mod-${item.key}`,
                  labelEn: item.labelEn,
                  labelAr: item.labelAr,
                  categoryEn: g.titleEn,
                  categoryAr: g.titleAr,
                  onSelect: () => onSelectModule(item.key),
                })),
            ),
            { id: 'cmd-imp-ministry', labelEn: 'Batch Ministry Intake (MINISTRY_INTAKE Bulk Import)', labelAr: 'استيراد دفعة القبول الوزاري (MINISTRY_INTAKE)', categoryEn: 'Admissions', categoryAr: 'القبول', onSelect: () => setBulkModalEntity('MINISTRY_INTAKE') },
            { id: 'cmd-imp-stu', labelEn: 'Bulk Import / Export: Students (XLSX/CSV/JSON/PDF)', labelAr: 'استيراد وتصدير جماعي: الطلاب', categoryEn: 'Data Tools', categoryAr: 'أدوات البيانات', onSelect: () => setBulkModalEntity('STUDENTS') },
            { id: 'cmd-imp-grd', labelEn: 'Bulk Import / Export: Grades (Dry-Run & Rollback)', labelAr: 'استيراد وتصدير جماعي: الدرجات', categoryEn: 'Data Tools', categoryAr: 'أدوات البيانات', onSelect: () => setBulkModalEntity('GRADES') },
            { id: 'cmd-imp-exam', labelEn: 'Bulk Import / Export: Remote Exam Roster (EXAM_ROSTER)', labelAr: 'استيراد وتصدير كشف الاختبارات عن بُعد', categoryEn: 'Data Tools', categoryAr: 'أدوات البيانات', onSelect: () => setBulkModalEntity('EXAM_ROSTER') },
            { id: 'cmd-imp-fee', labelEn: 'Bulk Import / Export: Fees & Invoices', labelAr: 'استيراد وتصدير جماعي: الرسوم المالية', categoryEn: 'Data Tools', categoryAr: 'أدوات البيانات', onSelect: () => setBulkModalEntity('FEES') },
            { id: 'cmd-app-qr', labelEn: 'Open Zero-PII Application Status Tracker (/apply/status/...)', labelAr: 'فتح متابعة حالة طلب الالتحاق QR (/apply/status/...)', categoryEn: 'Admissions', categoryAr: 'القبول', onSelect: () => onOpenApplicationStatus?.(INITIAL_PUBLIC_APPLICATION_STATUSES[0].trackingToken) },
            { id: 'cmd-docs-qr', labelEn: 'Official Document Lifecycle & QR Verification', labelAr: 'دورة حياة الوثائق الرسمية والتحقق QR', categoryEn: 'Documents', categoryAr: 'الوثائق', onSelect: () => onSelectModule('gradebook') },
            { id: 'cmd-approvals-inbox', labelEn: 'Executive Approvals Inbox (Pending Queue & Diffs)', labelAr: 'صندوق الاعتمادات التنفيذية الموحد', categoryEn: 'Governance', categoryAr: 'الحوكمة والاعتمادات', shortcut: 'APR', onSelect: () => onSelectModule('approvals') },
            { id: 'cmd-approvals-studio', labelEn: 'Governance -> Approval Workflows & Threshold Studio', labelAr: 'الحوكمة ← استوديو مسارات الاعتماد والحدود', categoryEn: 'Governance', categoryAr: 'الحوكمة والاعتمادات', shortcut: 'WFS', onSelect: () => onSelectModule('approval_workflows') },
            { id: 'cmd-verify-qr', labelEn: 'Open Sample Public QR Verify Page (/verify/...)', labelAr: 'فتح صفحة التحقق العام QR (/verify/...)', categoryEn: 'Documents', categoryAr: 'الوثائق', onSelect: () => documents[0] && onOpenPublicVerify(documents[0].verificationToken) },
          ]}
        />

        <main className="mx-auto w-full max-w-6xl flex-1 space-y-6 p-4 sm:p-8">
          <TenantBillingStatusBanner
            locale={locale}
            status={billingStatus}
            graceEndsAt="2027-01-03"
            onOpenBilling={() => onSelectModule('billing_infra')}
          />
          {bulkCommitNotice && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-900">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" aria-hidden="true" />
                <span>{bulkCommitNotice}</span>
              </div>
              <button
                type="button"
                onClick={() => setBulkCommitNotice(null)}
                className="text-emerald-700 hover:underline"
              >
                {isAr ? 'إغلاق' : 'Dismiss'}
              </button>
            </div>
          )}
          {/* ADMISSIONS MODULE */}
          {activeModule === 'admissions' && (
            <div className="space-y-6">
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">
                    {isAr ? 'إجمالي طلبات القبول' : 'Total Applications'}
                  </div>
                  <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
                    {admissions.length}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">
                    {isAr ? 'بانتظار الاعتماد' : 'Pending Review'}
                  </div>
                  <div className="mt-2 font-display text-2xl font-bold text-amber-700 tabular-nums">
                    {admissions.filter((a) => a.status !== 'ENROLLED').length}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">
                    {isAr ? 'تم تسجيلهم كطلاب' : 'Enrolled Students'}
                  </div>
                  <div className="mt-2 font-display text-2xl font-bold text-emerald-700 tabular-nums">
                    {admissions.filter((a) => a.status === 'ENROLLED').length}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-6 py-4">
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr ? 'قائمة طلبات الالتحاق الواردة' : 'Incoming Admissions Queue'}
                  </h2>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setBulkModalEntity('MINISTRY_INTAKE')}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'دفعة القبول الوزاري (Batch)' : 'Batch Ministry Intake'}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        onOpenApplicationStatus?.(INITIAL_PUBLIC_APPLICATION_STATUSES[0].trackingToken)
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                    >
                      <QrCode className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'تتبع QR العام' : 'Public QR Tracker'}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => onNavigate('/apply')}
                      className="rounded-lg px-3.5 py-2 text-xs font-semibold text-white whitespace-nowrap"
                      style={{ backgroundColor: 'var(--brand-primary)' }}
                    >
                      {isAr ? '+ نموذج التقديم الديناميكي' : '+ Dynamic Registration Wizard'}
                    </button>
                  </div>
                </div>
                {admissionsActionNotice && (
                  <div className="border-b border-emerald-200 bg-emerald-50 px-6 py-2.5 text-xs font-semibold text-emerald-900">
                    {admissionsActionNotice}
                  </div>
                )}
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                      <tr>
                        <th className="px-6 py-3 text-start font-semibold">
                          {isAr ? 'المرجع' : 'Ref Code'}
                        </th>
                        <th className="px-6 py-3 text-start font-semibold">
                          {isAr ? 'الطالب' : 'Applicant'}
                        </th>
                        <th className="px-6 py-3 text-start font-semibold">
                          {isAr ? 'ولي الأمر' : 'Guardian'}
                        </th>
                        <th className="px-6 py-3 text-start font-semibold">
                          {isAr ? 'الصف' : 'Grade'}
                        </th>
                        <th className="px-6 py-3 text-start font-semibold">
                          {isAr ? 'الحالة' : 'Status'}
                        </th>
                        <th className="px-6 py-3 text-end font-semibold">
                          {isAr ? 'قرار القبول' : 'Action'}
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {admissions.map((item) => (
                        <tr key={item.id}>
                          <td className="px-6 py-4 font-mono text-xs text-slate-600">
                            {item.referenceNo}
                          </td>
                          <td className="px-6 py-4 font-semibold text-slate-900">
                            {isAr ? item.studentNameAr : item.studentNameEn}
                          </td>
                          <td className="px-6 py-4 text-xs text-slate-600">
                            <div>{item.campusCode}</div>
                            <div dir="ltr" className="text-slate-400">
                              {item.guardianPhone}
                            </div>
                          </td>
                          <td className="px-6 py-4 text-slate-700">{item.gradeLabel}</td>
                          <td className="px-6 py-4 text-xs font-semibold">
                            <span
                              className={
                                item.status === 'ENROLLED'
                                  ? 'text-emerald-700'
                                  : item.status === 'ACCEPTED'
                                    ? 'text-blue-700'
                                    : 'text-amber-700'
                              }
                            >
                              {item.status === 'ENROLLED'
                                ? isAr
                                  ? 'مسجل'
                                  : 'Enrolled'
                                : item.status === 'ACCEPTED'
                                  ? isAr
                                    ? 'مقبول مبدئياً'
                                    : 'Accepted'
                                  : isAr
                                    ? 'طلب جديد'
                                    : 'Applied'}
                            </span>
                          </td>
                          <td className="px-6 py-4 text-end">
                            {item.status !== 'ENROLLED' ? (
                              <div className="inline-flex items-center gap-2">
                                <ActionButton
                                  variant="primary"
                                  pill
                                  method="POST"
                                  onAction={() => handleApproveAdmission(item)}
                                  className="px-3 py-1.5"
                                >
                                  {isAr ? 'اعتماد وتسجيل' : 'Approve & Enroll'}
                                </ActionButton>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setAdmissionsActionNotice(
                                      isAr
                                        ? `تمت جدولة مقابلة القبول للطلب ${item.referenceNo} وإرسال تنبيه SMS لولي الأمر.`
                                        : `Entrance interview scheduled for ${item.referenceNo} (2026-12-29 09:30 AM) & outbox queued.`,
                                    )
                                  }
                                  className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 whitespace-nowrap"
                                >
                                  {isAr ? 'جدولة مقابلة' : 'Schedule Interview'}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => {
                                    handleRejectAdmission(item.id);
                                    setAdmissionsActionNotice(
                                      isAr
                                        ? `تم إدراج الطلب ${item.referenceNo} في قائمة الانتظار (Waitlist) وتحديث رمز QR العام.`
                                        : `Moved ${item.referenceNo} to prioritized Waitlist & updated public QR tracker.`,
                                    );
                                  }}
                                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50 whitespace-nowrap"
                                >
                                  {isAr ? 'قائمة انتظار' : 'Waitlist'}
                                </button>
                              </div>
                            ) : (
                              <span className="text-xs text-slate-400">
                                {isAr ? 'أُضيف لدليل الطلاب' : 'Added to Directory'}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* STUDENTS DIRECTORY & 360° DOSSIER */}
          {activeModule === 'students' && (() => {
            const selectedStudent360 = selectedStudent360Id
              ? student360Profiles.find((p) => p.id === selectedStudent360Id) ?? student360Profiles[0]
              : null;

            if (selectedStudent360) {
              return (
                <Student360ProfilePanel
                  locale={locale}
                  brand={brand}
                  student={selectedStudent360}
                  onUpdateStudent={(updated) =>
                    setStudent360Profiles((prev) =>
                      prev.map((item) => (item.id === updated.id ? updated : item)),
                    )
                  }
                  onClose={() => setSelectedStudent360Id(null)}
                />
              );
            }

            return (
              <div className="rounded-xl border border-slate-200 bg-white">
                <div className="flex flex-col justify-between gap-3 border-b border-slate-200 px-6 py-4 sm:flex-row sm:items-center">
                  <div>
                    <h2 className="font-display text-base font-bold text-slate-900">
                      {isAr ? 'دليل الطلاب والملفات التراكمية 360°' : 'Multi-Campus Student Directory & 360° Dossiers'}
                    </h2>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {isAr
                        ? 'افتح الملف الشامل لأي طالب لإدارة الصورة الشخصية والوثائق الرسمية وطباعة البطاقة المدرسية.'
                        : 'Open any student 360° profile to manage personal photo, verified official records, and printable Student ID.'}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setBulkModalEntity('STUDENTS')}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'استيراد / تصدير الطلاب' : 'Bulk Import / Export'}</span>
                    </button>
                    <div className="relative w-full sm:w-64">
                      <Search
                        className="pointer-events-none absolute top-2.5 start-3 h-4 w-4 text-slate-400"
                        aria-hidden="true"
                      />
                      <input
                        type="search"
                        value={studentQuery}
                        onChange={(e) => setStudentQuery(e.target.value)}
                        placeholder={isAr ? 'بحث بالاسم أو الرقم الأكاديمي...' : 'Search name, ID, or grade...'}
                        className="w-full rounded-lg border border-slate-300 ps-9 pe-3 py-2 text-xs focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                  </div>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                      <tr>
                        <th className="px-6 py-3 text-start font-semibold">
                          {isAr ? 'الرقم الأكاديمي' : 'Admission No.'}
                        </th>
                        <th className="px-6 py-3 text-start font-semibold">
                          {isAr ? 'اسم الطالب' : 'Student Name'}
                        </th>
                        <th className="px-6 py-3 text-start font-semibold">
                          {isAr ? 'الصف والفرع' : 'Grade & Wing'}
                        </th>
                        <th className="px-6 py-3 text-end font-semibold">
                          {isAr ? 'الحضور' : 'Attendance'}
                        </th>
                        <th className="px-6 py-3 text-end font-semibold">
                          {isAr ? 'اكتمال الملف' : 'Dossier'}
                        </th>
                        <th className="px-6 py-3 text-end font-semibold">
                          {isAr ? 'الإجراءات' : 'Actions'}
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {filteredDirectory.map((st) => {
                        const profileMatch =
                          student360Profiles.find((p) => p.id === st.id) ?? student360Profiles[0];
                        const summary = calculateDossierCompleteness('students', profileMatch.documents, {
                          hasPhoto: Boolean(profileMatch.photoUrl),
                        });
                        return (
                          <tr key={st.id} className="hover:bg-slate-50/70">
                            <td className="px-6 py-4 font-mono text-xs text-slate-600">
                              {st.admissionNo}
                            </td>
                            <td className="px-6 py-4 font-semibold text-slate-900">
                              {isAr ? st.nameAr : st.nameEn}
                            </td>
                            <td className="px-6 py-4 text-slate-600">
                              {st.grade} · {st.campus}
                            </td>
                            <td className="px-6 py-4 text-end font-semibold text-emerald-700 tabular-nums">
                              {st.attendancePct}%
                            </td>
                            <td className="px-6 py-4 text-end text-xs font-semibold tabular-nums text-slate-700">
                              {summary.completenessPct}%
                            </td>
                            <td className="px-6 py-4 text-end">
                              <div className="inline-flex items-center justify-end gap-3">
                                <button
                                  type="button"
                                  onClick={() => setSelectedStudent360Id(profileMatch.id)}
                                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-900 hover:bg-slate-50 whitespace-nowrap"
                                >
                                  <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
                                  <span>{isAr ? 'الملف الشامل 360°' : '360° Profile'}</span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => handlePreviewStudentReportCard(st)}
                                  className="inline-flex items-center gap-1.5 text-xs font-semibold hover:underline whitespace-nowrap"
                                  style={{ color: 'var(--brand-primary)' }}
                                >
                                  <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                                  <span>{isAr ? 'الشهادة PDF' : 'Report Card'}</span>
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })()}

          {/* ATTENDANCE & ABSENCE ALERTS */}
          {activeModule === 'attendance' && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr ? 'كشف الحضور اليومي وتنبيهات الغياب' : 'Daily Attendance & Absence Alerts'}
                  </h2>
                  <p className="text-xs text-slate-500">
                    {isAr
                      ? 'سجّل الحضور والغياب وأرسل إشعارات فورية لأولياء الأمور عبر واتساب والرسائل القصيرة.'
                      : 'Mark daily status and dispatch immediate WhatsApp/SMS alerts to guardians of absent students.'}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleDispatchAbsenceAlerts}
                  className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  <Send className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isAr ? 'إرسال تنبيهات الغياب' : 'Send Absence Alerts'}</span>
                </button>
              </div>

              {absenceAlertSent && (
                <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800">
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{absenceAlertSent}</span>
                </div>
              )}

              <div className="divide-y divide-slate-100">
                {directory.map((st) => {
                  const status = attendanceMap[st.id] ?? 'PRESENT';
                  return (
                    <div
                      key={st.id}
                      className="flex flex-wrap items-center justify-between gap-3 py-3.5"
                    >
                      <div>
                        <div className="text-sm font-semibold text-slate-900">
                          {isAr ? st.nameAr : st.nameEn}
                        </div>
                        <div className="text-xs text-slate-500">
                          {st.admissionNo} · {st.grade}
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        {(['PRESENT', 'LATE', 'ABSENT'] as const).map((opt) => (
                          <button
                            key={opt}
                            type="button"
                            onClick={() =>
                              setAttendanceMap((prev) => ({ ...prev, [st.id]: opt }))
                            }
                            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                              status === opt
                                ? opt === 'PRESENT'
                                  ? 'bg-emerald-700 text-white'
                                  : opt === 'LATE'
                                    ? 'bg-amber-600 text-white'
                                    : 'bg-rose-700 text-white'
                                : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                            }`}
                          >
                            {opt === 'PRESENT'
                              ? isAr
                                ? 'حاضر'
                                : 'Present'
                              : opt === 'LATE'
                                ? isAr
                                  ? 'متأخر'
                                  : 'Late'
                                : isAr
                                  ? 'غائب'
                                  : 'Absent'}
                          </button>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* TIMETABLE */}
          {activeModule === 'timetable' && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr ? 'الجدول الأسبوعي وكشف التعارضات' : 'Weekly Timetable & Clash Detection'}
                  </h2>
                  <p className="text-xs text-slate-500">
                    {isAr
                      ? 'يتحقق النظام تلقائياً من عدم تعارض المعلمين والقاعات عند إضافة حصص جديدة.'
                      : 'Automatically guards against double-booked teachers or classrooms.'}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setBulkModalEntity('TIMETABLES')}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                  >
                    <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{isAr ? 'استيراد / تصدير الجدول' : 'Import / Export Timetable'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleTestTimetableClash}
                    className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                  >
                    {isAr ? 'فحص تعارض حصة (الأحد 08:00)' : 'Test Clash Check (Sun 08:00)'}
                  </button>
                </div>
              </div>

              {clashWarning && (
                <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
                  <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{clashWarning}</span>
                </div>
              )}

              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                    <tr>
                      <th className="px-4 py-3 text-start font-semibold">{isAr ? 'اليوم' : 'Day'}</th>
                      <th className="px-4 py-3 text-start font-semibold">{isAr ? 'الوقت' : 'Time'}</th>
                      <th className="px-4 py-3 text-start font-semibold">{isAr ? 'المادة' : 'Subject'}</th>
                      <th className="px-4 py-3 text-start font-semibold">{isAr ? 'المعلم' : 'Teacher'}</th>
                      <th className="px-4 py-3 text-start font-semibold">{isAr ? 'القاعة' : 'Room'}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {timetable.map((slot) => (
                      <tr key={slot.id}>
                        <td className="px-4 py-3 font-semibold text-slate-900">
                          {isAr ? slot.dayAr : slot.dayEn}
                        </td>
                        <td className="px-4 py-3 font-mono text-xs text-slate-600">{slot.period}</td>
                        <td className="px-4 py-3 text-slate-800">
                          {isAr ? slot.subjectAr : slot.subjectEn}
                        </td>
                        <td className="px-4 py-3 text-slate-600">{slot.teacher}</td>
                        <td className="px-4 py-3 text-slate-600">{slot.room}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* GRADEBOOK, OFFICIAL DOCUMENTS & PDF REPORT CARD */}
          {activeModule === 'gradebook' && (
            <div className="space-y-6">
              <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <h2 className="font-display text-base font-bold text-slate-900">
                      {isAr ? 'رصد الدرجات وإصدار الشهادات (PDF)' : 'Gradebook & Bilingual Report Card PDF'}
                    </h2>
                    <p className="text-xs text-slate-500">
                      {isAr
                        ? 'عدّل درجات الطالبة سلمى اليافعي واضغط معاينة لتوليد الشهادة الرسمية بالهوية والختم.'
                        : 'Adjust scores for Salma Al-Yafei and preview the white-label bilingual transcript with school seal.'}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setBulkModalEntity('GRADES')}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'استيراد / تصدير الدرجات' : 'Import / Export Grades'}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handlePreviewStudentReportCard(directory[0])}
                      className="inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold text-white"
                      style={{ backgroundColor: 'var(--brand-primary)' }}
                    >
                      <FileText className="h-4 w-4" aria-hidden="true" />
                      <span>{isAr ? 'معاينة الشهادة الرسمية PDF' : 'Preview PDF Report Card'}</span>
                    </button>
                  </div>
                </div>

                <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
                  {[
                    { key: 'MATH', ar: 'الرياضيات', en: 'Mathematics' },
                    { key: 'SCI', ar: 'العلوم', en: 'Science' },
                    { key: 'ARB', ar: 'اللغة العربية', en: 'Arabic' },
                    { key: 'ENG', ar: 'الإنجليزية', en: 'English' },
                    { key: 'ICT', ar: 'الحاسوب', en: 'Computing' },
                  ].map((sub) => (
                    <div key={sub.key} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <label className="block text-xs font-semibold text-slate-700 mb-2">
                        {isAr ? sub.ar : sub.en}
                      </label>
                      <input
                        type="number"
                        min={0}
                        max={100}
                        value={gradebookScores[sub.key]}
                        onChange={(e) =>
                          setGradebookScores((prev) => ({
                            ...prev,
                            [sub.key]: Math.max(0, Math.min(100, Number(e.target.value) || 0)),
                          }))
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base font-bold text-slate-900 tabular-nums"
                      />
                    </div>
                  ))}
                </div>
              </div>

              <DocumentLifecyclePanel
                locale={locale}
                tenantSlug={brand.slug}
                documents={documents}
                onDocumentsChange={onDocumentsChange}
                onOpenPublicVerify={onOpenPublicVerify}
              />
            </div>
          )}

          {/* SCIENTIFIC CURRICULA STUDIO */}
          {activeModule === 'curricula' && (
            <CurriculaStudioPanel
              locale={locale}
              sector={brand.sector}
              onOpenOnlineLearning={() => onSelectModule('online_learning')}
            />
          )}

          {/* REMOTE EXAMS & LIVE PROCTOR CONSOLE */}
          {activeModule === 'remote_exams' && (
            <RemoteExamsProctorConsole
              locale={locale}
              tenantSlug={brand.slug}
              schoolNameAr={brand.nameAr}
              schoolNameEn={brand.nameEn}
              sector={brand.sector}
              documents={documents}
              onDocumentsChange={onDocumentsChange}
              onOpenPublicVerify={onOpenPublicVerify}
              onOpenBulkExamRoster={() => setBulkModalEntity('EXAM_ROSTER')}
            />
          )}

          {/* FINANCE & BANK-SLIP VERIFICATION */}
          {activeModule === 'finance' && (
            <div className="space-y-6">
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">
                    {isAr ? 'إيرادات الرسوم المحصّلة' : 'Collected Tuition Revenue'}
                  </div>
                  <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
                    {formatMoney(34470000, 'YER', locale)}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">
                    {isAr ? 'إيصالات بانتظار التحقق البنكي' : 'Pending Bank Slip Reviews'}
                  </div>
                  <div className="mt-2 font-display text-2xl font-bold text-amber-700 tabular-nums">
                    {receipts.filter((r) => r.status === 'PENDING_VERIFICATION').length}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">
                    {isAr ? 'حالة توازن الأستاذ العام' : 'General Ledger Balance'}
                  </div>
                  <div className="mt-2 font-display text-2xl font-bold text-emerald-700">
                    {isAr ? 'متوازن 100%' : 'Balanced'}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-6 py-4">
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr ? 'طابور التحقق من إيصالات التحويل البنكي' : 'Bank Transfer Receipt Verification Queue'}
                  </h2>
                  <button
                    type="button"
                    onClick={() => setBulkModalEntity('FEES')}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                  >
                    <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{isAr ? 'استيراد / تصدير الرسوم' : 'Import / Export Fees'}</span>
                  </button>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                      <tr>
                        <th className="px-6 py-3 text-start font-semibold">{isAr ? 'الطالب' : 'Student'}</th>
                        <th className="px-6 py-3 text-start font-semibold">{isAr ? 'المرجع البنكي' : 'Reference'}</th>
                        <th className="px-6 py-3 text-end font-semibold">{isAr ? 'المبلغ' : 'Amount'}</th>
                        <th className="px-6 py-3 text-start font-semibold">{isAr ? 'الحالة' : 'Status'}</th>
                        <th className="px-6 py-3 text-end font-semibold">{isAr ? 'اعتماد' : 'Decision'}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {receipts.map((rec) => (
                        <tr key={rec.id}>
                          <td className="px-6 py-4 font-semibold text-slate-900">
                            {isAr ? rec.studentNameAr : rec.studentNameEn}
                          </td>
                          <td className="px-6 py-4 font-mono text-xs text-slate-600">{rec.referenceNo}</td>
                          <td className="px-6 py-4 text-end font-bold text-slate-900 tabular-nums">
                            {formatMoney(rec.amount, 'YER', locale)}
                          </td>
                          <td className="px-6 py-4 text-xs font-semibold">
                            <span
                              className={
                                rec.status === 'VERIFIED'
                                  ? 'text-emerald-700'
                                  : rec.status === 'REJECTED'
                                    ? 'text-rose-700'
                                    : 'text-amber-700'
                              }
                            >
                              {rec.status === 'VERIFIED'
                                ? isAr
                                  ? 'معتمد ومُرحّل'
                                  : 'Verified & Posted'
                                : rec.status === 'REJECTED'
                                  ? isAr
                                    ? 'مرفوض'
                                    : 'Rejected'
                                  : isAr
                                    ? 'بانتظار المراجعة'
                                    : 'Pending Review'}
                            </span>
                          </td>
                          <td className="px-6 py-4 text-end">
                            {rec.status === 'PENDING_VERIFICATION' ? (
                              <div className="inline-flex gap-2">
                                <ActionButton
                                  variant="primary"
                                  pill
                                  method="POST"
                                  onAction={() =>
                                    onReceiptsChange(
                                      verifyBankTransferReceipt(receipts, rec.id, 'VERIFIED'),
                                    )
                                  }
                                  className="px-3 py-1.5"
                                >
                                  {isAr ? 'اعتماد' : 'Approve'}
                                </ActionButton>
                                <ActionButton
                                  variant="danger"
                                  pill
                                  method="POST"
                                  onAction={() =>
                                    onReceiptsChange(
                                      verifyBankTransferReceipt(receipts, rec.id, 'REJECTED'),
                                    )
                                  }
                                  className="px-3 py-1.5"
                                >
                                  {isAr ? 'رفض' : 'Reject'}
                                </ActionButton>
                              </div>
                            ) : (
                              <span className="text-xs text-slate-400">—</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* BUDGET VS ACTUAL */}
          {activeModule === 'budget_vs_actual' && (
            <div className="space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-5">
                <div>
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr
                      ? 'الميزانية التقديرية مقابل الفعلي — العام 2026–2027'
                      : 'Budget vs. Actual Performance — 2026–2027'}
                  </h2>
                  <p className="text-xs text-slate-500 tabular-nums">
                    {isAr
                      ? `سعر الصرف المرجعي المعتمد: ${PHASE8_LOCKED_FX_RATE}.00 ريال/دولار`
                      : `Locked FX Rate: ${PHASE8_LOCKED_FX_RATE}.00 YER / USD`}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1">
                    {(['ANNUAL', 'H1', 'H2'] as const).map((p) => (
                      <button
                        key={p}
                        type="button"
                        onClick={() => setBudgetPeriod(p)}
                        className={`rounded-md px-3 py-1 text-xs font-semibold ${
                          budgetPeriod === p
                            ? 'bg-white text-slate-900 shadow-sm'
                            : 'text-slate-600'
                        }`}
                      >
                        {p === 'ANNUAL' ? (isAr ? 'سنوي' : 'Annual') : p}
                      </button>
                    ))}
                  </div>

                  <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1">
                    {(['YER', 'USD'] as const).map((cur) => (
                      <button
                        key={cur}
                        type="button"
                        onClick={() => setBudgetCurrency(cur)}
                        className={`rounded-md px-3 py-1 text-xs font-semibold ${
                          budgetCurrency === cur
                            ? 'bg-white text-slate-900 shadow-sm'
                            : 'text-slate-600'
                        }`}
                      >
                        {cur}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">{isAr ? 'الإيراد الفعلي' : 'Actual Revenue'}</div>
                  <div className="mt-1.5 font-display text-xl font-bold text-slate-900 tabular-nums">
                    {formatPhase8Currency(budgetEval.revenueActualYer, budgetCurrency)}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">{isAr ? 'المصروفات التشغيلية (OPEX)' : 'Actual OPEX'}</div>
                  <div className="mt-1.5 font-display text-xl font-bold text-slate-900 tabular-nums">
                    {formatPhase8Currency(budgetEval.opexActualYer, budgetCurrency)}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">{isAr ? 'النفقات الرأسمالية (CAPEX)' : 'Actual CAPEX'}</div>
                  <div className="mt-1.5 font-display text-xl font-bold text-slate-900 tabular-nums">
                    {formatPhase8Currency(budgetEval.capexActualYer, budgetCurrency)}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <div className="text-xs text-slate-500">{isAr ? 'صافي الفائض الفعلي' : 'Net Actual Surplus'}</div>
                  <div className="mt-1.5 font-display text-xl font-bold text-emerald-700 tabular-nums">
                    {formatPhase8Currency(budgetEval.netSurplusActualYer, budgetCurrency)}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                    <tr>
                      <th className="px-5 py-3 text-start font-semibold">{isAr ? 'الحساب' : 'GL'}</th>
                      <th className="px-5 py-3 text-start font-semibold">{isAr ? 'البند المالي' : 'Budget Line'}</th>
                      <th className="px-5 py-3 text-start font-semibold">{isAr ? 'التصنيف' : 'Class'}</th>
                      <th className="px-5 py-3 text-end font-semibold">{isAr ? 'المخطط' : 'Planned'}</th>
                      <th className="px-5 py-3 text-end font-semibold">{isAr ? 'الفعلي' : 'Actual'}</th>
                      <th className="px-5 py-3 text-end font-semibold">{isAr ? 'الانحراف' : 'Variance'}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {budgetEval.rows.map((row) => (
                      <tr key={row.glCode}>
                        <td className="px-5 py-3.5 font-mono text-xs text-slate-500">{row.glCode}</td>
                        <td className="px-5 py-3.5 font-medium text-slate-900">
                          {isAr ? row.labelAr : row.labelEn}
                        </td>
                        <td className="px-5 py-3.5 text-xs font-semibold text-slate-600">{row.costClass}</td>
                        <td className="px-5 py-3.5 text-end tabular-nums text-slate-600">
                          {formatPhase8Currency(row.plannedYer, budgetCurrency)}
                        </td>
                        <td className="px-5 py-3.5 text-end font-semibold tabular-nums text-slate-900">
                          {formatPhase8Currency(row.actualYer, budgetCurrency)}
                        </td>
                        <td
                          className={`px-5 py-3.5 text-end text-xs font-bold tabular-nums ${
                            row.costClass !== 'REVENUE' && row.varianceYer > 0
                              ? 'text-rose-700'
                              : 'text-emerald-700'
                          }`}
                        >
                          {row.variancePct > 0 ? `+${row.variancePct}%` : `${row.variancePct}%`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* SHAREHOLDERS & CUSTODIAN CLEARING */}
          {activeModule === 'shareholders_equity' && (
            <div className="space-y-6">
              <div className="rounded-xl border border-slate-200 bg-white">
                <div className="border-b border-slate-200 px-6 py-4">
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr
                      ? 'سجل المساهمين ورأس المال (GL 3100)'
                      : 'Shareholders Equity Ledger (GL 3100)'}
                  </h2>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                      <tr>
                        <th className="px-6 py-3 text-start font-semibold">{isAr ? 'الشريك' : 'Partner'}</th>
                        <th className="px-6 py-3 text-end font-semibold">{isAr ? 'الأسهم' : 'Shares'}</th>
                        <th className="px-6 py-3 text-end font-semibold">{isAr ? 'نسبة الملكية' : 'Ownership'}</th>
                        <th className="px-6 py-3 text-end font-semibold">{isAr ? 'رأس المال' : 'Paid-In Capital'}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {PHASE8_SHAREHOLDERS.map((sh) => (
                        <tr key={sh.partnerCode}>
                          <td className="px-6 py-3.5 font-semibold text-slate-900">
                            {isAr ? sh.nameAr : sh.nameEn}
                          </td>
                          <td className="px-6 py-3.5 text-end tabular-nums text-slate-600">{sh.shares}</td>
                          <td className="px-6 py-3.5 text-end tabular-nums font-semibold text-slate-900">
                            {sh.ownershipPct.toFixed(1)}%
                          </td>
                          <td className="px-6 py-3.5 text-end tabular-nums font-bold text-slate-900">
                            {formatPhase8Currency(sh.capitalYer, 'YER')}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white">
                <div className="border-b border-slate-200 px-6 py-4">
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr
                      ? 'تسوية عُهد الشركاء وتحصيلات الفروع (GL 1150)'
                      : 'Custodian Clearing & Campus Collections (GL 1150)'}
                  </h2>
                </div>
                <div className="divide-y divide-slate-100 p-6 space-y-3">
                  {custodians.map((entry) => (
                    <div
                      key={entry.id}
                      className="flex flex-wrap items-center justify-between gap-4 pt-3 first:pt-0"
                    >
                      <div>
                        <div className="text-sm font-semibold text-slate-900">
                          {isAr ? entry.nameAr : entry.nameEn}
                        </div>
                        <div className="text-xs text-slate-500 tabular-nums">
                          {entry.entryCode} · {formatPhase8Currency(entry.holdingYer, 'YER')}
                        </div>
                      </div>
                      {entry.status === 'SETTLED' ? (
                        <span className="text-xs font-bold text-emerald-700">
                          {isAr ? 'تمت التسوية والترحيل' : 'Settled & Cleared'}
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() =>
                            onCustodiansChange(settleCustodianClearingEntry(custodians, entry.id))
                          }
                          className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                          style={{ backgroundColor: 'var(--brand-primary)' }}
                        >
                          {isAr ? 'تسوية العهدة للبنك' : 'Settle to Bank'}
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* 35-ROW SEPARATED GRADES */}
          {activeModule === 'academic_grades' && (
            <div className="rounded-xl border border-slate-200 bg-white">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-6 py-4">
                <div>
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr
                      ? 'هيكل الصفوف والشعب المنفصلة (35 شعبة)'
                      : '35-Row Separated Grades & Sections (Pre-0 to Postgrad)'}
                  </h2>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Filter stage"
                    value={gradeStage}
                    onChange={(e) => setGradeStage(e.target.value as 'ALL' | EducationStageCode)}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold"
                  >
                    <option value="ALL">{isAr ? 'جميع المراحل' : 'All Stages'}</option>
                    <option value="PRE_K">Pre-K</option>
                    <option value="PRIMARY">Primary</option>
                    <option value="PREP">Preparatory</option>
                    <option value="SECONDARY">Secondary</option>
                    <option value="COLLEGE">College</option>
                    <option value="POSTGRAD">Postgraduate</option>
                  </select>
                  <select
                    aria-label="Filter gender"
                    value={gradeGender}
                    onChange={(e) => setGradeGender(e.target.value as 'ALL' | SectionGenderScope)}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold"
                  >
                    <option value="ALL">{isAr ? 'الكل' : 'All Wings'}</option>
                    <option value="MALE">{isAr ? 'بنين' : 'Boys'}</option>
                    <option value="FEMALE">{isAr ? 'بنات' : 'Girls'}</option>
                    <option value="MIXED">{isAr ? 'مختلط' : 'Mixed'}</option>
                  </select>
                </div>
              </div>
              <div className="overflow-x-auto max-h-[540px]">
                <table className="w-full text-sm">
                  <thead className="sticky top-0 border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                    <tr>
                      <th className="px-6 py-3 text-start font-semibold">#</th>
                      <th className="px-6 py-3 text-start font-semibold">{isAr ? 'المرحلة' : 'Stage'}</th>
                      <th className="px-6 py-3 text-start font-semibold">{isAr ? 'الصف / البرنامج' : 'Grade / Program'}</th>
                      <th className="px-6 py-3 text-start font-semibold">{isAr ? 'الشعبة' : 'Section'}</th>
                      <th className="px-6 py-3 text-start font-semibold">{isAr ? 'القسم' : 'Wing'}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredGrades.map((g) => (
                      <tr key={g.sectionCode}>
                        <td className="px-6 py-3 text-xs text-slate-400 tabular-nums">{g.seq}</td>
                        <td className="px-6 py-3 text-xs font-semibold text-slate-600">{g.stageCode}</td>
                        <td className="px-6 py-3 font-medium text-slate-900">
                          {isAr ? g.nameAr : g.nameEn}
                        </td>
                        <td className="px-6 py-3 font-mono text-xs text-slate-700">{g.sectionName}</td>
                        <td className="px-6 py-3 text-xs text-slate-600">{g.genderScope}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* HR, STAFF 360° DOSSIERS & PAYROLL */}
          {activeModule === 'hr_payroll' && (() => {
            const selectedStaff360 = selectedStaff360Id
              ? staff360Profiles.find((s) => s.id === selectedStaff360Id) ?? staff360Profiles[0]
              : null;

            if (selectedStaff360) {
              return (
                <Staff360ProfilePanel
                  locale={locale}
                  brand={brand}
                  staff={selectedStaff360}
                  onUpdateStaff={(updated) =>
                    setStaff360Profiles((prev) =>
                      prev.map((item) => (item.id === updated.id ? updated : item)),
                    )
                  }
                  onClose={() => setSelectedStaff360Id(null)}
                />
              );
            }

            return (
              <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <h2 className="font-display text-base font-bold text-slate-900">
                      {isAr ? 'شؤون الموظفين والملفات الوظيفية 360° والرواتب' : 'HR, Teacher 360° Personnel Dossiers & Payroll'}
                    </h2>
                    <p className="text-xs text-slate-500">
                      {isAr
                        ? 'إدارة ملفات الكادر التعليمي (الصورة الشخصية، النصاب التدريسي، الوثائق الرسمية وتنبيهات الانتهاء) وترحيل مسير الرواتب.'
                        : 'Manage staff 360° dossiers (photo, teaching load, official HR files with expiry alerts) and post monthly payroll to GL 5200.'}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setBulkModalEntity('STAFF')}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'استيراد / تصدير الكادر' : 'Import / Export Staff'}</span>
                    </button>
                    <ActionButton
                      variant="primary"
                      pill
                      method="POST"
                      onAction={() =>
                        runWithOverlay(() => setPayrollPosted(true), {
                          messageEn: 'Posting monthly payroll to GL 5200...',
                          messageAr: 'جاري ترحيل مسير الرواتب إلى دفتر الأستاذ...',
                          minDisplayMs: 380,
                        })
                      }
                      loadingLabel={isAr ? 'جاري الترحيل...' : 'Posting...'}
                      className="px-4 py-2"
                    >
                      {payrollPosted
                        ? isAr
                          ? 'تم ترحيل مسير سبتمبر'
                          : 'September Payroll Posted'
                        : isAr
                          ? 'اعتماد وترحيل مسير الرواتب'
                          : 'Post Monthly Payroll'}
                    </ActionButton>
                  </div>
                </div>

                {/* Staff 360° Personnel Dossiers Table */}
                <div className="overflow-x-auto border-t border-slate-200 pt-2">
                  <table className="w-full text-sm">
                    <thead className="border-b border-slate-200 text-xs text-slate-500">
                      <tr>
                        <th className="py-2.5 pe-4 text-start font-semibold">
                          {isAr ? 'الرقم الوظيفي' : 'Emp. Code'}
                        </th>
                        <th className="py-2.5 px-3 text-start font-semibold">
                          {isAr ? 'الاسم والمسمى' : 'Staff Member & Role'}
                        </th>
                        <th className="py-2.5 px-3 text-start font-semibold">
                          {isAr ? 'نوع العقد / النصاب' : 'Contract & Load'}
                        </th>
                        <th className="py-2.5 px-3 text-end font-semibold">
                          {isAr ? 'اكتمال الملف' : 'Dossier'}
                        </th>
                        <th className="py-2.5 px-3 text-end font-semibold">
                          {isAr ? 'إجمالي الراتب' : 'Gross Pay'}
                        </th>
                        <th className="py-2.5 ps-3 text-end font-semibold">
                          {isAr ? 'الملف الوظيفي' : '360° Dossier'}
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {staff360Profiles.map((member) => {
                        const summary = calculateDossierCompleteness('staff', member.documents, {
                          hasPhoto: Boolean(member.photoUrl),
                        });
                        const gross = member.basicSalaryYer + member.allowancesYer;
                        return (
                          <tr key={member.id} className="hover:bg-slate-50/70">
                            <td className="py-3.5 pe-4 font-mono text-xs text-slate-600">
                              {member.employeeCode}
                            </td>
                            <td className="py-3.5 px-3">
                              <div className="font-semibold text-slate-900">
                                {isAr ? member.nameAr : member.nameEn}
                              </div>
                              <div className="text-xs text-slate-500">
                                {isAr ? member.designationAr : member.designationEn}
                              </div>
                            </td>
                            <td className="py-3.5 px-3 text-xs text-slate-600">
                              <div className="font-mono font-semibold text-slate-800">{member.contractType}</div>
                              <div className="tabular-nums text-slate-500">
                                {member.assignedWeeklyPeriods} / {member.maxWeeklyPeriods}{' '}
                                {isAr ? 'حصة أسبوعياً' : 'periods/wk'}
                              </div>
                            </td>
                            <td className="py-3.5 px-3 text-end text-xs">
                              <div className="font-semibold text-slate-800 tabular-nums">
                                {summary.completenessPct}%
                              </div>
                              {(summary.expiringSoonCount > 0 || summary.expiredCount > 0) && (
                                <div className="text-[11px] font-semibold text-amber-700">
                                  {isAr ? 'تنبيه صلاحية وثيقة' : 'Expiry alert'}
                                </div>
                              )}
                            </td>
                            <td className="py-3.5 px-3 text-end font-bold text-slate-900 tabular-nums">
                              {formatMoney(gross, 'YER', locale)}
                            </td>
                            <td className="py-3.5 ps-3 text-end">
                              <button
                                type="button"
                                onClick={() => setSelectedStaff360Id(member.id)}
                                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-900 hover:bg-slate-50 whitespace-nowrap"
                              >
                                <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>{isAr ? 'الملف الوظيفي 360°' : '360° Dossier'}</span>
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })()}

          {/* TRANSPORT */}
          {activeModule === 'transport' && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
              <h2 className="font-display text-base font-bold text-slate-900">
                {isAr ? 'خطوط الحافلات المدرسية والتوزيع' : 'School Bus Routes & Student Transport'}
              </h2>
              <div className="grid gap-4 md:grid-cols-3">
                {[
                  { route: 'BUS-01', areaAr: 'حي حدة والستين الجنوبي', areaEn: 'Hadda & South Ring', driver: 'Saeed Al-Ansi', riders: '28 / 32' },
                  { route: 'BUS-02', areaAr: 'شارع الزبيري والحي السياسي', areaEn: 'Al-Zubairi & Diplomatic Qtr', driver: 'Maged Al-Qadhi', riders: '30 / 32' },
                  { route: 'BUS-03', areaAr: 'الأصبحي وبيت بوس', areaEn: 'Al-Asbahi & Bait Baws', driver: 'Yasser Al-Harazi', riders: '24 / 30' },
                ].map((b) => (
                  <div key={b.route} className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-1.5">
                    <div className="font-mono text-xs font-bold text-slate-500">{b.route}</div>
                    <div className="font-semibold text-slate-900">{isAr ? b.areaAr : b.areaEn}</div>
                    <div className="text-xs text-slate-600">
                      {isAr ? 'السائق:' : 'Driver:'} {b.driver} · {b.riders}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* MULTI-SCOPE LIBRARIES & DIGITAL E-LIBRARY */}
          {activeModule === 'library_inventory' && (
            <MultiScopeLibraryPanel
              locale={locale}
              tenantSlug={brand.slug}
              onJumpToCurricula={() => onSelectModule('curricula')}
              onJumpToRemoteExams={() => onSelectModule('remote_exams')}
            />
          )}

          {/* HEALTH/CLINIC & STRICTLY ABAC-ISOLATED COUNSELING */}
          {activeModule === 'health_counseling' && (
            <HealthCounselingPanel
              locale={locale}
              activeRole={activeRole}
              onJumpToRemoteExams={() => onSelectModule('remote_exams')}
            />
          )}

          {/* STUDENT DIGITAL WALLET & CANTEEN POS */}
          {activeModule === 'canteen_wallet' && <CanteenWalletPosPanel locale={locale} />}

          {/* CAMPUS-LIFE HUB: SUBSTITUTIONS, HOSTEL, PTC (JITSI), ALUMNI QR, QA & MODULE GATING */}
          {activeModule === 'campus_life_hub' && (
            <CampusLifeHubPanel
              locale={locale}
              tenantSlug={brand.slug}
              enabledModules={enabledModules}
              onToggleEnabledModule={handleToggleEnabledModule}
              onOpenPublicVerify={onOpenPublicVerify}
            />
          )}

          {/* PHASE E5: DUAL-ENGINE AI COPILOT & ASSISTANTS (GEMINI + OLLAMA) */}
          {activeModule === 'ai_copilot' && (
            <AiCopilotWorkspacePanel
              locale={locale}
              tenantSlug={brand.slug}
              sector={brand.sector}
              onOpenDrawer={() => setAiDrawerOpen(true)}
            />
          )}

          {/* WHITE-LABEL BRANDING */}
          {activeModule === 'billing_infra' && (
            <TenantBillingInfraHub
              locale={locale}
              tenantSlug={brand.slug}
              subscriptionStatus={billingStatus}
              onSubscriptionStatusChange={setBillingStatus}
            />
          )}

          {activeModule === 'branding' && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr ? 'تخصيص الهوية البصرية للمدرسة' : 'White-Label School Branding'}
                  </h2>
                  <p className="text-xs text-slate-500">
                    {isAr
                      ? 'أي تعديل هنا يُطبّق فوراً على الموقع العام، الشهادات، وبوابة أولياء الأمور.'
                      : 'Changes apply immediately across the Public Site, Report Cards, and Family Portal.'}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => onNavigate('/')}
                  className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  {isAr ? 'معاينة التغييرات في الموقع' : 'Preview on Public Site'}
                </button>
              </div>

              <div className="grid gap-5 sm:grid-cols-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                    {isAr ? 'اللون الأساسي' : 'Primary Brand Color'}
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="color"
                      value={brand.primaryColor}
                      onChange={(e) => onUpdateBrand({ primaryColor: e.target.value })}
                      className="h-9 w-12 cursor-pointer rounded border border-slate-300"
                    />
                    <span className="font-mono text-xs text-slate-600">{brand.primaryColor}</span>
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                    {isAr ? 'اللون الثانوي' : 'Secondary Color'}
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="color"
                      value={brand.secondaryColor}
                      onChange={(e) => onUpdateBrand({ secondaryColor: e.target.value })}
                      className="h-9 w-12 cursor-pointer rounded border border-slate-300"
                    />
                    <span className="font-mono text-xs text-slate-600">{brand.secondaryColor}</span>
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                    {isAr ? 'لون التمييز' : 'Accent Color'}
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="color"
                      value={brand.accentColor}
                      onChange={(e) => onUpdateBrand({ accentColor: e.target.value })}
                      className="h-9 w-12 cursor-pointer rounded border border-slate-300"
                    />
                    <span className="font-mono text-xs text-slate-600">{brand.accentColor}</span>
                  </div>
                </div>
              </div>

              <label className="flex items-center gap-2.5 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={brand.hidePlatformBranding}
                  onChange={(e) => onUpdateBrand({ hidePlatformBranding: e.target.checked })}
                />
                <span>
                  {isAr
                    ? 'إخفاء عبارة "مدعوم بنظام إدارة المدارس" في تذييل الموقع (White-Label كامل)'
                    : 'Hide platform footer attribution (Full White-Label mode)'}
                </span>
              </label>
            </div>
          )}

          {/* LANDING PAGE CMS & PHASE E9.1 SLIDE/MOTION STUDIO */}
          {activeModule === 'cms' && (
            <div className="space-y-6">
              <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr ? 'محرر محتوى الصفحة الرئيسية للمدرسة' : 'Public School Landing Page CMS'}
                  </h2>
                  <button
                    type="button"
                    onClick={() => (onOpenTenantLanding ? onOpenTenantLanding() : onNavigate('/'))}
                    className="text-xs font-semibold hover:underline"
                    style={{ color: 'var(--brand-primary)' }}
                  >
                    {isAr ? 'فتح الصفحة العامة' : 'Open Public Site'}
                  </button>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                      {isAr ? 'العنوان الرئيسي (عربي)' : 'Hero Headline (Arabic)'}
                    </label>
                    <input
                      type="text"
                      value={brand.heroTitleAr}
                      onChange={(e) => onUpdateBrand({ heroTitleAr: e.target.value })}
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                      {isAr ? 'العنوان الرئيسي (إنجليزي)' : 'Hero Headline (English)'}
                    </label>
                    <input
                      type="text"
                      value={brand.heroTitleEn}
                      onChange={(e) => onUpdateBrand({ heroTitleEn: e.target.value })}
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                      {isAr ? 'نبذة عن المدرسة' : 'About School Copy'}
                    </label>
                    <textarea
                      rows={3}
                      value={isAr ? brand.aboutAr : brand.aboutEn}
                      onChange={(e) =>
                        onUpdateBrand(isAr ? { aboutAr: e.target.value } : { aboutEn: e.target.value })
                      }
                      className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm"
                    />
                  </div>
                </div>
              </div>

              <LandingMotionStudioPanel
                key={brand.slug}
                scope="tenant"
                tenantSlug={brand.slug}
                locale={locale}
                config={tenantMotionConfig}
                onSaveConfig={onSaveTenantMotionConfig}
                localMediaPreviews={localMediaPreviews}
                onRegisterLocalMediaPreview={onRegisterLocalMediaPreview}
                onOpenLandingPreview={() =>
                  onOpenTenantLanding ? onOpenTenantLanding() : onNavigate('/')
                }
              />
            </div>
          )}

          {/* MEDIA PIPELINE & CAMPUS GALLERY */}
          {activeModule === 'media' && (
            <div className="space-y-6">
              <UniversalUploader locale={locale} tenantSlug={brand.slug} folder="media" />
              <MediaPipelineManager
                locale={locale}
                brand={brand}
                galleryImages={[
                  { src: campusHeroImg, titleAr: 'الساحة الرئيسية للحرم', titleEn: 'Main Campus Courtyard' },
                  { src: stemLabImg, titleAr: 'مختبر العلوم والروبوتيك', titleEn: 'STEM & Robotics Lab' },
                  { src: libraryHallImg, titleAr: 'المكتبة المركزية', titleEn: 'Central Study Library' },
                ]}
              />
            </div>
          )}

          {/* OMNICHANNEL COMMS, CHAT, WEBHOOKS & TEMPLATES */}
          {activeModule === 'templates' && (
            <CommsAndWebhooksHub
              locale={locale}
              brand={brand}
              actorRole={activeRole}
              templateBody={templateBody}
              onTemplateBodyChange={(next) => {
                setTemplateBody(next);
                setTemplateSaved(false);
              }}
              templateSaved={templateSaved}
              onSaveTemplate={() => setTemplateSaved(true)}
            />
          )}

          {/* PER-SCHOOL BACKUPS */}
          {activeModule === 'backups' && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-display text-base font-bold text-slate-900">
                    {isAr ? 'النسخ الاحتياطي والاستعادة للمدرسة' : 'School Encrypted Backups & Restore'}
                  </h2>
                  <p className="text-xs text-slate-500">
                    {isAr
                      ? 'نسخ احتياطي مشفّر لبيانات المدرسة مع حفظ نسخة خارجية آمنة.'
                      : 'Encrypted per-school database snapshot mirrored to off-site cloud storage.'}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setBackupNotice(
                      isAr
                        ? 'تم إنشاء نسخة احتياطية مشفّرة ومطابقتها سحابياً بنجاح.'
                        : 'Created encrypted snapshot and mirrored to off-site cloud bucket.',
                    )
                  }
                  className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  {isAr ? 'أخذ نسخة احتياطية الآن' : 'Create Encrypted Snapshot'}
                </button>
              </div>
              {backupNotice && (
                <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800">
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{backupNotice}</span>
                </div>
              )}
              <div className="divide-y divide-slate-100 text-xs">
                <div className="flex items-center justify-between py-3">
                  <span className="font-mono text-slate-700">snapshot-2026-09-01-daily.enc</span>
                  <span className="font-semibold text-emerald-700">
                    {isAr ? 'مكتمل · متطابق سحابياً' : 'Verified · Cloud Mirrored'}
                  </span>
                </div>
                <div className="flex items-center justify-between py-3">
                  <span className="font-mono text-slate-700">snapshot-2026-08-25-weekly.enc</span>
                  <span className="font-semibold text-emerald-700">
                    {isAr ? 'مكتمل · متطابق سحابياً' : 'Verified · Cloud Mirrored'}
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* TEACHER COURSE STUDIO (ONLINE LEARNING) */}
          {activeModule === 'online_learning' && (
            <TeacherCourseStudio
              locale={locale}
              brand={brand}
              actorRole={activeRole}
              courses={lmsCourses}
              onCoursesChange={onLmsCoursesChange}
              questionBank={lmsQuestionBank}
              onQuestionBankChange={onLmsQuestionBankChange}
              assessments={lmsAssessments}
              onAssessmentsChange={onLmsAssessmentsChange}
              gradingQueue={lmsGradingQueue}
              onGradingQueueChange={onLmsGradingQueueChange}
              liveSessions={lmsLiveSessions}
              onLiveSessionsChange={onLmsLiveSessionsChange}
            />
          )}

          {/* PHASE E8.3: EXECUTIVE APPROVALS INBOX */}
          {activeModule === 'approvals' && (
            <ApprovalsInboxPanel
              locale={locale}
              tenantSlug={brand.slug}
              currentUserNameEn={roleProfile.nameEn}
              currentUserNameAr={roleProfile.nameAr}
              currentUserRole={activeRole.toUpperCase()}
              instances={approvalInstances}
              onInstancesChange={setApprovalInstances}
              workflows={approvalWorkflows}
              delegations={approvalDelegations}
              onDelegationsChange={setApprovalDelegations}
              onOpenWorkflowStudio={() => onSelectModule('approval_workflows')}
            />
          )}

          {/* PHASE E8.3: GOVERNANCE -> APPROVAL WORKFLOWS & THRESHOLD STUDIO */}
          {activeModule === 'approval_workflows' && (
            <WorkflowThresholdStudioPanel
              locale={locale}
              sector={brand.sector}
              workflows={approvalWorkflows}
              onWorkflowsChange={setApprovalWorkflows}
              onBackToInbox={() => onSelectModule('approvals')}
            />
          )}

          {/* ADMIN LMS ANALYTICS (LMS INSIGHTS) */}
          {activeModule === 'lms_insights' && (
            <AdminLmsAnalytics
              locale={locale}
              courses={lmsCourses}
              liveSessions={lmsLiveSessions}
              stageMetrics={INITIAL_GRADE_STAGE_METRICS}
            />
          )}
        </main>
      </div>

      {/* Multi-Entity Bulk Import / Export Modal */}
      <BulkImportExportModal
        isOpen={Boolean(bulkModalEntity)}
        onClose={() => setBulkModalEntity(null)}
        locale={locale}
        entityType={bulkModalEntity ?? 'STUDENTS'}
        onChangeEntity={(next) => setBulkModalEntity(next)}
        onCommitted={(entity, count) => {
          setBulkCommitNotice(
            isAr
              ? `تم اعتماد استيراد ${count} سجل لجدول ${entity} بنجاح داخل معاملة ذرية واحدة.`
              : `Committed ${count} verified ${entity} records in a single atomic transaction.`,
          );
          setBulkModalEntity(null);
        }}
      />
    </div>
  );
}
