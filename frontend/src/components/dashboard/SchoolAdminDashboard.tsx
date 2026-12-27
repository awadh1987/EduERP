"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { clientApiFetch, type SchoolLandingData } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  getInstitutionTerms,
  getSectorInstitutionPolicyClient,
  SECTOR_CATALOG,
  type CanonicalSectorType,
  type SectorInstitutionPolicy,
} from "@/lib/institutionTerms";
import AppropriationsGrantsPanel from "@/components/dashboard/AppropriationsGrantsPanel";
import NurseryCareLogPanel from "@/components/dashboard/NurseryCareLogPanel";
import GroupExecutiveOverviewPanel from "@/components/dashboard/GroupExecutiveOverviewPanel";
import UniversityAdmissionsAndAffairsPanel from "@/components/dashboard/UniversityAdmissionsAndAffairsPanel";
import StackableCredentialsStudioPanel from "@/components/dashboard/StackableCredentialsStudioPanel";
import CefrLanguageStudioPanel from "@/components/dashboard/CefrLanguageStudioPanel";
import CorporateTeamWorkspacePanel from "@/components/dashboard/CorporateTeamWorkspacePanel";
import {
  NextBulkImportExportModal,
  NextPersistentTopbar,
} from "@/components/shared/PhaseE2ToolbarAndModals";
import PhaseE91LandingMotionStudio from "@/components/shared/PhaseE91LandingMotionStudio";
import TenantBillingInfraHub, {
  NextTenantBillingStatusBanner,
} from "@/components/dashboard/TenantBillingInfraHub";
import InstitutionPolicySettingsPanel from "@/components/dashboard/InstitutionPolicySettingsPanel";
import InstitutionSetupGuideBanner from "@/components/dashboard/InstitutionSetupGuideBanner";
import FinanceTuitionHub from "@/components/dashboard/FinanceTuitionHub";
import FinanceGeneralLedgerHub from "@/components/dashboard/FinanceGeneralLedgerHub";
import FinanceTreasuryClosingHub from "@/components/dashboard/FinanceTreasuryClosingHub";
import FinancePayablesHub from "@/components/dashboard/FinancePayablesHub";
import FinanceAssetsCostCentersHub from "@/components/dashboard/FinanceAssetsCostCentersHub";
import DocumentVaultPanel, {
  TenantTemplatePacksCard,
} from "@/components/dashboard/DocumentVaultPanel";
import SubjectsStudioPanel from "@/components/dashboard/SubjectsStudioPanel";
import LmsCourseStudioPanel from "@/components/dashboard/LmsCourseStudioPanel";
import LiveClassroomStudioPanel from "@/components/dashboard/LiveClassroomStudioPanel";
import VideoMediaStudioPanel from "@/components/dashboard/VideoMediaStudioPanel";
import ExamsProctoringStudioPanel from "@/components/dashboard/ExamsProctoringStudioPanel";
import GradebookStudioPanel from "@/components/dashboard/GradebookStudioPanel";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";
import LibraryStudioPanel from "@/components/dashboard/LibraryStudioPanel";
import InventoryTextbooksPanel from "@/components/dashboard/InventoryTextbooksPanel";
import {
  LiveAcademicGradesPanel,
  LiveApprovalsPanel,
  LiveAttendancePanel,
  LiveCampusLifeModulePanel,
  LiveCurriculaPanel,
  LiveHrPayrollPanel,
  LiveStudentsPanel,
  LiveTimetablePanel,
  LiveTransportPanel,
} from "@/components/dashboard/LiveModulePanels";
import type { NextLandingMotionConfig } from "@/lib/phaseE91LandingMotionApi";
import type { NextSubscriptionStatus } from "@/lib/phaseE10CommercialApi";

type ModuleId =
  | "group_executive"
  | "university_admissions"
  | "admissions"
  | "students"
  | "academic_grades"
  | "subjects_studio"
  | "attendance"
  | "nursery_care"
  | "timetable"
  | "gradebook"
  | "curricula"
  | "remote_exams"
  | "online_learning"
  | "live_classrooms"
  | "video_studio"
  | "lms_insights"
  | "stackable_credentials"
  | "cefr_studio"
  | "corporate_teams"
  | "approvals"
  | "approval_workflows"
  | "finance_gl"
  | "finance"
  | "finance_treasury"
  | "finance_payables"
  | "finance_assets_cc"
  | "budget_vs_actual"
  | "shareholders_equity"
  | "hr_payroll"
  | "transport"
  | "library_inventory"
  | "inventory_textbooks"
  | "health_counseling"
  | "canteen_wallet"
  | "campus_life_hub"
  | "institution_policy"
  | "billing_infra"
  | "branding"
  | "cms"
  | "media"
  | "templates"
  | "backups";

const MODULE_NAV: Array<{
  id: ModuleId;
  group: "academic" | "finance_ops" | "platform";
  label_en: string;
  label_ar: string;
  moduleKey?: string;
}> = [
  { id: "group_executive", group: "academic", label_en: "Group HQ Cross-Campus Overview", label_ar: "النظرة التنفيذية الموحدة للفروع", moduleKey: "group_consolidation" },
  { id: "university_admissions", group: "academic", label_en: "University Admissions & Affairs", label_ar: "القبول الجامعي وشؤون الطلاب", moduleKey: "higher_ed_admissions" },
  { id: "admissions", group: "academic", label_en: "Admissions & Registration", label_ar: "القبول والتسجيل" },
  { id: "students", group: "academic", label_en: "Student Affairs", label_ar: "شؤون الطلاب" },
  { id: "academic_grades", group: "academic", label_en: "Stages & Grades (K-12–PhD)", label_ar: "المراحل والصفوف" },
  { id: "subjects_studio", group: "academic", label_en: "Subjects Studio", label_ar: "استوديو المواد الدراسية" },
  { id: "attendance", group: "academic", label_en: "Attendance", label_ar: "الحضور والغياب", moduleKey: "biometric_attendance" },
  { id: "nursery_care", group: "academic", label_en: "Daily Care & Pickup Log", label_ar: "سجل الرعاية اليومي والاستلام", moduleKey: "nursery_care_log" },
  { id: "timetable", group: "academic", label_en: "Timetable", label_ar: "الجدول الدراسي" },
  { id: "gradebook", group: "academic", label_en: "Gradebook", label_ar: "سجل الدرجات" },
  { id: "curricula", group: "academic", label_en: "Curriculum Studio", label_ar: "استوديو المناهج العلمية" },
  { id: "remote_exams", group: "academic", label_en: "Online Exams & Proctoring", label_ar: "الاختبارات عن بُعد والمراقبة", moduleKey: "remote_exams" },
  { id: "online_learning", group: "academic", label_en: "LMS Course Studio", label_ar: "استوديو المقررات (LMS)", moduleKey: "lms" },
  { id: "live_classrooms", group: "academic", label_en: "Live Video Classrooms", label_ar: "الفصول الافتراضية المباشرة", moduleKey: "lms" },
  { id: "video_studio", group: "academic", label_en: "Video Media Studio", label_ar: "استوديو الفيديو والوسائط", moduleKey: "lms" },
  { id: "lms_insights", group: "academic", label_en: "LMS Analytics", label_ar: "تحليلات التعلم الإلكتروني", moduleKey: "lms" },
  { id: "stackable_credentials", group: "academic", label_en: "Stackable Programs & Credentials", label_ar: "البرامج التراكمية والشهادات الموثّقة", moduleKey: "stackable_credentials" },
  { id: "cefr_studio", group: "academic", label_en: "CEFR Language & Placement Studio", label_ar: "استوديو اختبارات اللغات (CEFR)", moduleKey: "cefr_language_tests" },
  { id: "corporate_teams", group: "finance_ops", label_en: "Corporate For Teams Licenses", label_ar: "تراخيص مقاعد المؤسسات والفرق", moduleKey: "corporate_team_licenses" },
  { id: "approvals", group: "finance_ops", label_en: "Executive Approvals", label_ar: "الاعتمادات التنفيذية" },
  { id: "approval_workflows", group: "finance_ops", label_en: "Approval Workflows", label_ar: "مسارات الاعتماد والحدود" },
  { id: "finance_gl", group: "finance_ops", label_en: "General Ledger & Reports", label_ar: "المحاسبة العامة والتقارير" },
  { id: "finance", group: "finance_ops", label_en: "Finance & Receipts", label_ar: "المالية والإيصالات" },
  { id: "finance_treasury", group: "finance_ops", label_en: "Treasury, Banks & Closing", label_ar: "الخزينة والبنوك والإقفال" },
  { id: "finance_payables", group: "finance_ops", label_en: "Accounts Payable & Vendors", label_ar: "الموردون والذمم الدائنة" },
  { id: "finance_assets_cc", group: "finance_ops", label_en: "Fixed Assets & Cost Centers", label_ar: "الأصول الثابتة ومراكز التكلفة" },
  { id: "budget_vs_actual", group: "finance_ops", label_en: "Budget vs. Actual", label_ar: "الميزانية مقابل الفعلي" },
  { id: "shareholders_equity", group: "finance_ops", label_en: "Partners & Equity", label_ar: "الشركاء وحقوق الملكية" },
  { id: "hr_payroll", group: "finance_ops", label_en: "HR & Payroll", label_ar: "الموارد والرواتب" },
  { id: "transport", group: "finance_ops", label_en: "School Transport", label_ar: "النقل المدرسي", moduleKey: "transport" },
  { id: "library_inventory", group: "finance_ops", label_en: "Smart Library Studio", label_ar: "استوديو المكتبة الذكية", moduleKey: "library" },
  { id: "inventory_textbooks", group: "finance_ops", label_en: "Inventory & Textbooks Studio", label_ar: "استوديو المخزون والكتب المدرسية", moduleKey: "textbook_kits" },
  { id: "health_counseling", group: "finance_ops", label_en: "Clinic & Counseling", label_ar: "العيادة والإرشاد" },
  { id: "canteen_wallet", group: "finance_ops", label_en: "Wallet & Canteen POS", label_ar: "المحفظة والمقصف", moduleKey: "canteen_wallet" },
  { id: "campus_life_hub", group: "finance_ops", label_en: "Substitutions, Hostel & QA", label_ar: "الاحتياط والسكن والفعاليات والجودة" },
  { id: "institution_policy", group: "platform", label_en: "Institution, Sector & Modules", label_ar: "إعدادات المنشأة والقطاع والوحدات" },
  { id: "billing_infra", group: "platform", label_en: "Billing & Infrastructure", label_ar: "الفوترة والبنية التحتية" },
  { id: "branding", group: "platform", label_en: "Branding & Colors", label_ar: "الهوية والألوان" },
  { id: "cms", group: "platform", label_en: "Website CMS & Motion Studio", label_ar: "إدارة الموقع" },
  { id: "media", group: "platform", label_en: "Media & Document Vault", label_ar: "مدير الوسائط والوثائق" },
  { id: "templates", group: "platform", label_en: "Notification Templates", label_ar: "قوالب الإشعارات" },
  { id: "backups", group: "platform", label_en: "School Backups", label_ar: "النسخ الاحتياطي" },
];

interface SchoolAdminDashboardProps {
  tenantSlug?: string;
  initialTenantSlug?: string;
  initialLanding?: SchoolLandingData | null;
  initialLandingPage?: SchoolLandingData | null;
  initialLandingMotion?: NextLandingMotionConfig | null;
}

export default function SchoolAdminDashboard({
  tenantSlug,
  initialTenantSlug,
  initialLanding,
  initialLandingPage,
  initialLandingMotion,
}: SchoolAdminDashboardProps) {
  const effectiveLanding = initialLandingPage || initialLanding || undefined;
  const effectiveSlug = tenantSlug || initialTenantSlug;
  const { locale, dir, isAr, brand, updateBrandMeta } = useLocale();
  const [activeModule, setActiveModule] = useState<ModuleId>("admissions");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [activeCampusId, setActiveCampusId] = useState("");
  const [activeYearId, setActiveYearId] = useState("");
  const [institutionType, setInstitutionType] = useState<string>(brand.institution_type || "K12_SCHOOL");
  const [sectorType, setSectorType] = useState<CanonicalSectorType>("PRIVATE");
  const [tenantCurrency, setTenantCurrency] = useState<string>("USD");
  const [tenantPolicy, setTenantPolicy] = useState<SectorInstitutionPolicy>(() =>
    getSectorInstitutionPolicyClient(brand.institution_type || "K12_SCHOOL", "PRIVATE"),
  );
  const [enabledModules, setEnabledModules] = useState<Record<string, boolean>>(() =>
    getSectorInstitutionPolicyClient(brand.institution_type || "K12_SCHOOL", "PRIVATE").default_enabled_modules,
  );
  const [billingStatus, setBillingStatus] = useState<NextSubscriptionStatus>("ACTIVE");
  const [pendingApprovalsCount, setPendingApprovalsCount] = useState(0);
  const [setupGuideOpen, setSetupGuideOpen] = useState(true);
  const [readinessSummary, setReadinessSummary] = useState<{ pct: number; completed: number; total: number } | null>(null);
  const [readinessRefresh, setReadinessRefresh] = useState(0);

  const termsAr = useMemo(() => getInstitutionTerms(institutionType, "ar"), [institutionType]);
  const termsEn = useMemo(() => getInstitutionTerms(institutionType, "en"), [institutionType]);
  const terms = isAr ? termsAr : termsEn;
  const sectorMeta = useMemo(
    () => SECTOR_CATALOG.find((s) => s.code === sectorType) || SECTOR_CATALOG[0],
    [sectorType],
  );

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [modalBusy, setModalBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deletingItem, setDeletingItem] = useState<{ url: string; label: string } | null>(null);

  // 1. Admissions CRUD state
  const [applications, setApplications] = useState<Array<Record<string, unknown>>>([]);
  const [loadingApps, setLoadingApps] = useState(false);
  const [appSearch, setAppSearch] = useState("");
  const [appStatusFilter, setAppStatusFilter] = useState("");
  const [appModalOpen, setAppModalOpen] = useState(false);
  const [editingApp, setEditingApp] = useState<Record<string, unknown> | null>(null);
  const [appForm, setAppForm] = useState({
    student_name_en: "",
    student_name_ar: "",
    date_of_birth: "2015-01-15",
    gender: "MALE" as "MALE" | "FEMALE",
    guardian_name_en: "",
    guardian_name_ar: "",
    guardian_phone: "",
    guardian_email: "",
  });

  // 2. Finance module state is encapsulated in FinanceTuitionHub

  // 3. Budget vs Actual CRUD state
  const [budgetLines, setBudgetLines] = useState<Array<Record<string, unknown>>>([]);
  const [budgetSearch, setBudgetSearch] = useState("");
  const [budgetModalOpen, setBudgetModalOpen] = useState(false);
  const [editingBudget, setEditingBudget] = useState<Record<string, unknown> | null>(null);
  const [budgetForm, setBudgetForm] = useState({
    gl_code: "5100",
    cost_class: "OPEX" as "OPEX" | "CAPEX",
    period_half: "H1" as "H1" | "H2" | "ANNUAL",
    planned_amount: 5000,
    line_description_en: "",
    line_description_ar: "",
  });

  // 4. Shareholders & Equity CRUD state
  const [shareholders, setShareholders] = useState<Array<Record<string, unknown>>>([]);
  const [custodians, setCustodians] = useState<Array<Record<string, unknown>>>([]);
  const [shSearch, setShSearch] = useState("");
  const [shModalOpen, setShModalOpen] = useState(false);
  const [editingSh, setEditingSh] = useState<Record<string, unknown> | null>(null);
  const [shForm, setShForm] = useState({
    partner_code: "",
    partner_name_en: "",
    partner_name_ar: "",
    ownership_pct: 25,
    capital_amount: 10000,
    currency_code: "USD",
    notes: "",
  });

  // 5. Branding & Document Print Branding forms
  const [brandForm, setBrandForm] = useState({
    brand_name_en: brand.brand_name_en,
    brand_name_ar: brand.brand_name_ar,
    primary_color: brand.primary_color,
    secondary_color: brand.secondary_color,
    accent_color: brand.accent_color,
    hide_platform_branding: brand.hide_platform_branding,
  });
  const [docBrandForm, setDocBrandForm] = useState({
    official_stamp_url: brand.official_stamp_url || "",
    principal_signature_url: brand.principal_signature_url || "",
    principal_title_en: termsEn.leaderTitle,
    principal_title_ar: termsAr.leaderTitle,
    accountant_signature_url: "",
    accountant_title_en: "Chief Accountant",
    accountant_title_ar: "المحاسب المالي",
    footer_note_en: "",
    footer_note_ar: "",
    license_ministry_no: "",
    watermark_enabled: false,
    watermark_text_en: "",
    watermark_text_ar: "",
    paper_size: "A4" as "A4" | "LETTER",
  });
  const [previewingSamplePdf, setPreviewingSamplePdf] = useState(false);

  // 6. CMS form
  const [cmsData, setCmsData] = useState<SchoolLandingData | null>(effectiveLanding || null);
  const [cmsForm, setCmsForm] = useState({
    hero_title_en: effectiveLanding?.hero_title_en || "",
    hero_title_ar: effectiveLanding?.hero_title_ar || "",
    hero_subtitle_en: effectiveLanding?.hero_subtitle_en || "",
    hero_subtitle_ar: effectiveLanding?.hero_subtitle_ar || "",
    about_en: effectiveLanding?.about_en || "",
    about_ar: effectiveLanding?.about_ar || "",
    admissions_open: effectiveLanding?.admissions_open ?? true,
    contact_phone: effectiveLanding?.contact_json?.phone || "",
    contact_email: effectiveLanding?.contact_json?.email || "",
  });

  // 7. Media & Document Vault state is encapsulated in DocumentVaultPanel

  // 8. Notification Templates & Outbox CRUD state
  const [templates, setTemplates] = useState<Array<Record<string, unknown>>>([]);
  const [outboxRows, setOutboxRows] = useState<Array<Record<string, unknown>>>([]);
  const [tplSearch, setTplSearch] = useState("");
  const [tplModalOpen, setTplModalOpen] = useState(false);
  const [editingTpl, setEditingTpl] = useState<Record<string, unknown> | null>(null);
  const [tplForm, setTplForm] = useState({
    event_code: "ATTENDANCE_ABSENCE",
    channel: "WHATSAPP",
    subject_en: "",
    subject_ar: "",
    body_en: "Your child {{student_name}} was marked absent on {{date}}.",
    body_ar: "نود إشعاركم بتغيب الطالب {{student_name}} اليوم {{date}}.",
    is_active: true,
  });

  // 9. Backups state
  const [backups, setBackups] = useState<Array<{ bundle_name: string; size_mb: number; created_at_utc?: string; tier?: string }>>([]);

  const refreshApprovalsCount = useCallback(async () => {
    try {
      const res = await clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>(
        "/api/v1/approvals/instances?status=PENDING",
        { locale },
      );
      const list = Array.isArray(res) ? res : res.items || [];
      setPendingApprovalsCount(list.filter((x) => String(x.status) === "PENDING").length);
    } catch {
      setPendingApprovalsCount(0);
    }
  }, [locale]);

  const loadBootstrapPolicy = useCallback(async () => {
    try {
      const res = await clientApiFetch<{
        institution_type?: string;
        sector_type?: CanonicalSectorType;
        institution_sector?: CanonicalSectorType;
        currency_code?: string;
        policy?: SectorInstitutionPolicy;
        enabled_modules?: Record<string, boolean>;
      }>("/api/v1/tenant/bootstrap", { locale });
      const inst = res?.institution_type || brand.institution_type || "K12_SCHOOL";
      const sec = (res?.sector_type || res?.institution_sector || "PRIVATE") as CanonicalSectorType;
      setInstitutionType(inst);
      setSectorType(sec);
      updateBrandMeta({ institution_type: inst });
      if (res?.currency_code) setTenantCurrency(res.currency_code);
      const fallbackPolicy = getSectorInstitutionPolicyClient(inst, sec);
      setTenantPolicy(res?.policy ? { ...fallbackPolicy, ...res.policy } : fallbackPolicy);
      if (res?.enabled_modules && typeof res.enabled_modules === "object") {
        setEnabledModules(res.enabled_modules);
      } else if (res?.policy?.default_enabled_modules) {
        setEnabledModules(res.policy.default_enabled_modules);
      }
    } catch {
      // keep defaults
    }
  }, [locale, brand.institution_type, updateBrandMeta]);

  useEffect(() => {
    refreshApprovalsCount();
    clientApiFetch<{ entitlements?: { status?: NextSubscriptionStatus } }>("/api/v1/billing/subscription", { locale })
      .then((res) => {
        if (res?.entitlements?.status) setBillingStatus(res.entitlements.status);
      })
      .catch(() => {});
    void loadBootstrapPolicy();
  }, [locale, refreshApprovalsCount, loadBootstrapPolicy]);

  const loadActiveModuleData = useCallback(async () => {
    setErrorMsg(null);
    if (activeModule === "admissions") {
      setLoadingApps(true);
      try {
        const qs = activeCampusId ? `?campus_id=${encodeURIComponent(activeCampusId)}` : "";
        const rows = await clientApiFetch<Array<Record<string, unknown>>>(`/api/v1/sis/admissions${qs}`, { locale });
        setApplications(Array.isArray(rows) ? rows : []);
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load admissions.");
      } finally {
        setLoadingApps(false);
      }
    } else if (activeModule === "budget_vs_actual") {
      try {
        const res = await clientApiFetch<{ lines?: Array<Record<string, unknown>> }>("/api/v1/finance/reports/budget-vs-actual", { locale });
        setBudgetLines(Array.isArray(res.lines) ? res.lines : []);
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load budget vs. actual report.");
      }
    } else if (activeModule === "shareholders_equity") {
      if (tenantPolicy.equity_module_mode === "SHAREHOLDERS_EQUITY") {
        try {
          const res = await clientApiFetch<{
            shareholders?: Array<Record<string, unknown>>;
            custodian_clearing?: Array<Record<string, unknown>>;
          }>("/api/v1/finance/equity", { locale });
          setShareholders(Array.isArray(res.shareholders) ? res.shareholders : []);
          setCustodians(Array.isArray(res.custodian_clearing) ? res.custodian_clearing : []);
        } catch (err: unknown) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to load equity ledger.");
        }
      }
    } else if (activeModule === "branding") {
      clientApiFetch<Record<string, unknown>>("/api/v1/branding/document-settings", { locale })
        .then((d) => {
          setDocBrandForm({
            official_stamp_url: String(d.official_stamp_url || ""),
            principal_signature_url: String(d.principal_signature_url || ""),
            principal_title_en: String(d.principal_title_en || termsEn.leaderTitle),
            principal_title_ar: String(d.principal_title_ar || termsAr.leaderTitle),
            accountant_signature_url: String(d.accountant_signature_url || ""),
            accountant_title_en: String(d.accountant_title_en || "Chief Accountant"),
            accountant_title_ar: String(d.accountant_title_ar || "المحاسب المالي"),
            footer_note_en: String(d.footer_note_en || ""),
            footer_note_ar: String(d.footer_note_ar || ""),
            license_ministry_no: String(d.license_ministry_no || ""),
            watermark_enabled: Boolean(d.watermark_enabled),
            watermark_text_en: String(d.watermark_text_en || ""),
            watermark_text_ar: String(d.watermark_text_ar || ""),
            paper_size: String(d.paper_size || "A4") === "LETTER" ? "LETTER" : "A4",
          });
        })
        .catch(() => {});
    } else if (activeModule === "cms") {
      clientApiFetch<SchoolLandingData>("/api/v1/cms/landing-page", { locale })
        .then((lp) => {
          setCmsData(lp);
          setCmsForm({
            hero_title_en: lp.hero_title_en || "",
            hero_title_ar: lp.hero_title_ar || "",
            hero_subtitle_en: lp.hero_subtitle_en || "",
            hero_subtitle_ar: lp.hero_subtitle_ar || "",
            about_en: lp.about_en || "",
            about_ar: lp.about_ar || "",
            admissions_open: lp.admissions_open ?? true,
            contact_phone: lp.contact_json?.phone || "",
            contact_email: lp.contact_json?.email || "",
          });
        })
        .catch(() => {});
    } else if (activeModule === "templates") {
      Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/communications/templates", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/communications/outbox", { locale }).catch(() => []),
      ]).then(([tRows, oRows]) => {
        setTemplates(Array.isArray(tRows) ? tRows : []);
        setOutboxRows(Array.isArray(oRows) ? oRows : []);
      });
    } else if (activeModule === "backups") {
      clientApiFetch<{ snapshots?: Array<{ bundle_name: string; size_mb: number; created_at_utc?: string; tier?: string }> }>(
        "/api/v1/system/backups",
        { locale },
      )
        .then((res) => setBackups(Array.isArray(res.snapshots) ? res.snapshots : []))
        .catch((err: unknown) => setErrorMsg(err instanceof Error ? err.message : "Failed to load school backups."));
    }
  }, [activeModule, activeCampusId, locale]);

  useEffect(() => {
    loadActiveModuleData();
  }, [loadActiveModuleData]);

  // Shared Delete Confirm Handler
  async function handleConfirmDelete() {
    if (!deletingItem) return;
    setModalBusy(true);
    try {
      await clientApiFetch(deletingItem.url, { method: "DELETE", locale });
      setDeletingItem(null);
      setNotice(isAr ? "تم حذف السجل بنجاح." : "Record deleted successfully.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
      setDeletingItem(null);
    } finally {
      setModalBusy(false);
    }
  }

  // Admissions CRUD
  const filteredApps = useMemo(() => {
    const q = appSearch.trim().toLowerCase();
    return applications.filter((a) => {
      if (appStatusFilter && String(a.status || "") !== appStatusFilter) return false;
      if (!q) return true;
      return (
        String(a.application_no || "").toLowerCase().includes(q) ||
        String(a.student_name_en || "").toLowerCase().includes(q) ||
        String(a.student_name_ar || "").toLowerCase().includes(q)
      );
    });
  }, [applications, appSearch, appStatusFilter]);

  const appsSel = useBulkSelection(filteredApps, (a) => String(a.id || ""));
  const [bulkAppBusy, setBulkAppBusy] = useState(false);

  async function handleBulkAdmissionsDecision(decision: "APPROVE_ENROLL" | "REJECT") {
    if (appsSel.selectedCount === 0) return;
    setBulkAppBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ succeeded_count: number; failed_count: number }>(
        "/api/v1/sis/admissions/bulk-decision",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            application_ids: appsSel.selectedIds,
            decision,
          }),
        },
      );
      setNotice(
        isAr
          ? `تم تنفيذ القرار الجماعي (${decision}): نجح ${res.succeeded_count}، تعذر ${res.failed_count}.`
          : `Bulk admissions decision (${decision}): ${res.succeeded_count} succeeded, ${res.failed_count} failed.`,
      );
      appsSel.clearSelection();
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Bulk admissions decision failed.");
    } finally {
      setBulkAppBusy(false);
    }
  }

  async function handleExportAdmissions(format: "XLSX" | "CSV" | "PDF") {
    setBulkAppBusy(true);
    setErrorMsg(null);
    try {
      const { filename } = await downloadBulkBinary("/api/v1/documents/bulk/export/admissions", {
        locale,
        body: { format, campus_id: activeCampusId || undefined },
        fallbackFilename: `admissions.${format.toLowerCase()}`,
      });
      setNotice(isAr ? `تم التصدير بنجاح: ${filename}` : `Exported: ${filename}`);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Export failed.");
    } finally {
      setBulkAppBusy(false);
    }
  }

  async function handleBulkDeleteAdmissions() {
    for (const id of appsSel.selectedIds) {
      await clientApiFetch(`/api/v1/sis/admissions/${id}`, { method: "DELETE", locale }).catch(() => {});
    }
    appsSel.clearSelection();
    setNotice(isAr ? "تم حذف طلبات القبول المحددة." : "Selected admission applications deleted.");
    await loadActiveModuleData();
  }

  async function handleSaveApplicant() {
    setModalBusy(true);
    setModalErr(null);
    try {
      if (editingApp) {
        await clientApiFetch(`/api/v1/sis/admissions/${String(editingApp.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            student_name_en: appForm.student_name_en.trim(),
            student_name_ar: appForm.student_name_ar.trim(),
            guardian_name_en: appForm.guardian_name_en.trim() || undefined,
            guardian_phone: appForm.guardian_phone.trim() || undefined,
          }),
        });
        setNotice(isAr ? "تم تحديث طلب القبول." : "Admission application updated.");
      } else {
        await clientApiFetch("/api/v1/public/admissions", {
          method: "POST",
          locale,
          body: JSON.stringify({
            student_name_en: appForm.student_name_en.trim(),
            student_name_ar: appForm.student_name_ar.trim(),
            date_of_birth: appForm.date_of_birth,
            gender: appForm.gender,
            guardian_name_en: appForm.guardian_name_en.trim() || appForm.student_name_en.trim(),
            guardian_name_ar: appForm.guardian_name_ar.trim() || appForm.student_name_ar.trim(),
            guardian_phone: appForm.guardian_phone.trim() || "+967770000000",
            guardian_email: appForm.guardian_email.trim() || undefined,
          }),
        });
        setNotice(isAr ? "تم تسجيل طلب القبول الجديد." : "New admission application submitted.");
      }
      setAppModalOpen(false);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save admission application.");
    } finally {
      setModalBusy(false);
    }
  }

  async function handleReviewApplication(appId: string, nextStatus: "UNDER_REVIEW" | "REJECTED") {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/sis/admissions/${appId}/review`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ status: nextStatus, notes: `Updated to ${nextStatus}` }),
      });
      setNotice(isAr ? "تم تحديث حالة طلب القبول." : `Application updated to ${nextStatus}.`);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update application.");
    }
  }

  async function handleApproveApplication(appId: string) {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/sis/admissions/${appId}/approve`, { method: "POST", locale, body: JSON.stringify({}) });
      setNotice(isAr ? "تم اعتماد الطلب وتسجيل الطالب رسمياً." : "Application approved and student enrolled.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to approve application.");
    }
  }

  // Budgets CRUD
  async function handleSaveBudgetLine() {
    setModalBusy(true);
    setModalErr(null);
    try {
      if (editingBudget?.id) {
        await clientApiFetch(`/api/v1/finance/budgets/${String(editingBudget.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            planned_amount: Number(budgetForm.planned_amount),
            line_description_en: budgetForm.line_description_en.trim(),
            line_description_ar: budgetForm.line_description_ar.trim(),
            cost_class: budgetForm.cost_class,
          }),
        });
        setNotice(isAr ? "تم تعديل بند الميزانية." : "Budget line updated.");
      } else {
        await clientApiFetch("/api/v1/finance/budgets", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: activeCampusId || undefined,
            ...budgetForm,
            planned_amount: Number(budgetForm.planned_amount),
          }),
        });
        setNotice(isAr ? "تمت إضافة بند الميزانية وحفظه." : "Budget line persisted to PostgreSQL.");
      }
      setBudgetModalOpen(false);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save budget line.");
    } finally {
      setModalBusy(false);
    }
  }

  // Shareholders CRUD
  async function handleSaveShareholder() {
    setModalBusy(true);
    setModalErr(null);
    try {
      if (editingSh) {
        await clientApiFetch(`/api/v1/finance/equity/shareholders/${String(editingSh.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            partner_name_en: shForm.partner_name_en.trim(),
            partner_name_ar: shForm.partner_name_ar.trim(),
            ownership_pct: Number(shForm.ownership_pct),
            capital_amount: Number(shForm.capital_amount),
            notes: shForm.notes.trim() || null,
          }),
        });
        setNotice(isAr ? "تم تحديث بيانات الشريك." : "Shareholder updated.");
      } else {
        await clientApiFetch("/api/v1/finance/equity/shareholders", {
          method: "POST",
          locale,
          body: JSON.stringify({
            partner_code: shForm.partner_code.trim().toUpperCase(),
            partner_name_en: shForm.partner_name_en.trim(),
            partner_name_ar: shForm.partner_name_ar.trim(),
            ownership_pct: Number(shForm.ownership_pct),
            capital_amount: Number(shForm.capital_amount),
            currency_code: shForm.currency_code,
            notes: shForm.notes.trim() || undefined,
          }),
        });
        setNotice(isAr ? "تم إضافة الشريك إلى سجل الملكية." : "Shareholder added.");
      }
      setShModalOpen(false);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save shareholder.");
    } finally {
      setModalBusy(false);
    }
  }

  async function handleSettleCustodian(entryId: string) {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/finance/custodian-clearing/${entryId}/settle`, {
        method: "POST",
        locale,
        body: JSON.stringify({ settlement_gl_code: "1101" }),
      });
      setNotice(isAr ? "تمت تسوية عهدة الشريك بنجاح." : "Custodian clearing entry settled.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Custodian settlement failed.");
    }
  }

  // Branding, CMS, Media, Templates, Backups
  async function handleSaveBranding(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/branding", { method: "PUT", locale, body: JSON.stringify(brandForm) });
      setNotice(isAr ? "تم حفظ الهوية البصرية والألوان في قاعدة البيانات." : "Branding & colors saved to PostgreSQL.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save branding.");
    }
  }

  async function handleUploadBrandAsset(
    assetType: "logo-light" | "logo-dark" | "favicon" | "touch-icon" | "stamp" | "signature" | "accountant-signature",
    file: File | null,
  ) {
    if (!file) return;
    setNotice(null);
    setErrorMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await clientApiFetch<{ url?: string; public_url?: string }>(`/api/v1/branding/assets/${assetType}`, { method: "POST", locale, body: fd });
      const uploadedUrl = res.url || res.public_url || "";
      if (assetType === "stamp" && uploadedUrl) {
        setDocBrandForm((prev) => ({ ...prev, official_stamp_url: uploadedUrl }));
      } else if (assetType === "signature" && uploadedUrl) {
        setDocBrandForm((prev) => ({ ...prev, principal_signature_url: uploadedUrl }));
      } else if (assetType === "accountant-signature" && uploadedUrl) {
        setDocBrandForm((prev) => ({ ...prev, accountant_signature_url: uploadedUrl }));
      }
      setNotice(isAr ? `تم رفع الملف وحفظه: ${uploadedUrl || assetType}` : `Asset uploaded: ${uploadedUrl || assetType}`);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Brand asset upload failed.");
    }
  }

  async function handleSaveDocumentBranding(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/branding/document-settings", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          principal_title_en: docBrandForm.principal_title_en.trim() || termsEn.leaderTitle,
          principal_title_ar: docBrandForm.principal_title_ar.trim() || termsAr.leaderTitle,
          accountant_title_en: docBrandForm.accountant_title_en.trim() || "Chief Accountant",
          accountant_title_ar: docBrandForm.accountant_title_ar.trim() || "المحاسب المالي",
          footer_note_en: docBrandForm.footer_note_en.trim() || null,
          footer_note_ar: docBrandForm.footer_note_ar.trim() || null,
          license_ministry_no: docBrandForm.license_ministry_no.trim() || null,
          watermark_enabled: docBrandForm.watermark_enabled,
          watermark_text_en: docBrandForm.watermark_text_en.trim() || null,
          watermark_text_ar: docBrandForm.watermark_text_ar.trim() || null,
          paper_size: docBrandForm.paper_size,
        }),
      });
      setNotice(isAr ? "تم حفظ إعدادات هوية الطباعة والوثائق الرسمية بنجاح." : "Document & print branding settings saved.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save document branding settings.");
    }
  }

  async function handlePreviewSamplePdf() {
    setPreviewingSamplePdf(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams({ locale });
      if (activeCampusId) qs.set("campus_id", activeCampusId);
      const res = await fetch(`/api/v1/branding/document-settings/sample-pdf?${qs.toString()}`, {
        credentials: "include",
        headers: {
          "Accept-Language": locale,
          "X-Requested-With": "school-erp-web",
        },
      });
      if (!res.ok) {
        throw new Error(`Sample PDF generation failed (${res.status})`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener,noreferrer");
      const token = res.headers.get("X-Document-Verification-Token");
      setNotice(
        isAr
          ? `تم توليد نموذج PDF رسمي موثّق${token ? ` (رمز التحقق: ${token})` : ""}.`
          : `Sample branded PDF opened${token ? ` (QR Token: ${token})` : ""}.`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to preview sample branded PDF.");
    } finally {
      setPreviewingSamplePdf(false);
    }
  }

  async function handleSaveCms(e: React.FormEvent) {
    e.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/cms/landing-page", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          hero_title_en: cmsForm.hero_title_en.trim() || brand.brand_name_en,
          hero_title_ar: cmsForm.hero_title_ar.trim() || brand.brand_name_ar,
          hero_subtitle_en: cmsForm.hero_subtitle_en.trim() || null,
          hero_subtitle_ar: cmsForm.hero_subtitle_ar.trim() || null,
          about_en: cmsForm.about_en.trim() || null,
          about_ar: cmsForm.about_ar.trim() || null,
          admissions_open: cmsForm.admissions_open,
          sections_json: cmsData?.sections_json || [],
          contact_json: {
            ...(cmsData?.contact_json || {}),
            phone: cmsForm.contact_phone.trim(),
            email: cmsForm.contact_email.trim(),
          },
          is_published: true,
        }),
      });
      setNotice(isAr ? `تم نشر تحديثات ${terms.publicSiteLabel} بنجاح.` : `${terms.publicSiteLabel} CMS saved & published.`);
      await loadActiveModuleData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save CMS landing page.");
    }
  }

  async function handleSaveTemplate() {
    setModalBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/communications/templates", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          event_code: tplForm.event_code.trim().toUpperCase(),
          channel: tplForm.channel,
          subject_en: tplForm.subject_en.trim() || null,
          subject_ar: tplForm.subject_ar.trim() || null,
          body_en: tplForm.body_en.trim(),
          body_ar: tplForm.body_ar.trim(),
          is_active: tplForm.is_active,
        }),
      });
      setTplModalOpen(false);
      setNotice(isAr ? "تم حفظ قالب الإشعار في قاعدة البيانات." : "Notification template persisted.");
      await loadActiveModuleData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save template.");
    } finally {
      setModalBusy(false);
    }
  }

  async function handleTriggerBackup() {
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{ message?: string }>("/api/v1/system/backups/trigger", { method: "POST", locale });
      setNotice(res.message || (isAr ? `تم جدولة نسخة احتياطية مشفرة ${terms.entityForAr}.` : "Encrypted tenant backup scheduled."));
      window.setTimeout(() => void loadActiveModuleData(), 2500);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Backup trigger failed.");
    }
  }

  const filteredBudgets = useMemo(() => {
    const q = budgetSearch.trim().toLowerCase();
    return budgetLines.filter((b) => !q || JSON.stringify(b).toLowerCase().includes(q));
  }, [budgetLines, budgetSearch]);

  const filteredShareholders = useMemo(() => {
    const q = shSearch.trim().toLowerCase();
    return shareholders.filter((s) => !q || JSON.stringify(s).toLowerCase().includes(q));
  }, [shareholders, shSearch]);

  const filteredTemplates = useMemo(() => {
    const q = tplSearch.trim().toLowerCase();
    return templates.filter((t) => !q || JSON.stringify(t).toLowerCase().includes(q));
  }, [templates, tplSearch]);

  const visibleModuleNav = useMemo(() => {
    return MODULE_NAV.filter((m) => {
      // Always keep Institution, Sector & Modules settings accessible so Tenant Admins can re-enable modules
      if (m.id === "institution_policy") return true;
      if (m.id === "university_admissions") {
        const instNorm = (institutionType || "").toUpperCase();
        const isAllowedInst =
          instNorm === "COLLEGE_UNIVERSITY" ||
          instNorm === "COLLEGE" ||
          instNorm === "MULTI_CAMPUS_GROUP" ||
          instNorm === "MULTI_CAMPUS";
        if (!isAllowedInst) return false;
        if (enabledModules.higher_ed_admissions === false) return false;
        if (instNorm === "MULTI_CAMPUS_GROUP" || instNorm === "MULTI_CAMPUS") {
          return Boolean(enabledModules.higher_ed_admissions || enabledModules.credit_hour_registration);
        }
        return true;
      }
      if (m.id === "shareholders_equity") {
        const eqMode = tenantPolicy.equity_module_mode;
        if (eqMode === "GOVERNMENT_APPROPRIATIONS") {
          return enabledModules.government_appropriations !== false;
        }
        if (eqMode === "ENDOWMENTS_AND_DONORS") {
          return enabledModules.donor_funds !== false;
        }
        return enabledModules.shareholders_equity !== false;
      }
      if (m.moduleKey) {
        // Specialized opt-in modules default false unless explicitly enabled
        if (m.moduleKey === "nursery_care_log" || m.moduleKey === "group_consolidation") {
          return enabledModules[m.moduleKey] === true;
        }
        return enabledModules[m.moduleKey] !== false;
      }
      return true;
    });
  }, [enabledModules, institutionType, tenantPolicy.equity_module_mode]);

  const navLabelFor = useCallback(
    (m: (typeof MODULE_NAV)[number], lang: "ar" | "en") => {
      const tLang = lang === "ar" ? termsAr : termsEn;
      if (m.id === "academic_grades") {
        return tLang.academicUnits;
      }
      if (m.id === "subjects_studio") {
        return tLang.subjectsStudioTitle;
      }
      if (m.id === "curricula") {
        return tLang.curriculumStudioTitle;
      }
      if (m.id === "live_classrooms") {
        return tLang.liveSessionTitle;
      }
      if (m.id === "inventory_textbooks") {
        return tLang.inventoryStudioTitle;
      }
      if (m.id === "transport") {
        return tLang.transportLabel;
      }
      if (m.id === "health_counseling") {
        return tLang.clinicTitle;
      }
      if (m.id === "canteen_wallet") {
        return tLang.walletCanteenTitle;
      }
      if (m.id === "campus_life_hub") {
        return tLang.campusLifeHubTitle;
      }
      if (m.id === "backups") {
        return lang === "ar" ? "النسخ الاحتياطي" : "Tenant Backups";
      }
      if (m.id === "shareholders_equity") {
        if (tenantPolicy.equity_module_mode === "GOVERNMENT_APPROPRIATIONS") {
          return lang === "ar" ? "الاعتمادات والمخصصات الحكومية" : "Government Appropriations";
        }
        if (tenantPolicy.equity_module_mode === "ENDOWMENTS_AND_DONORS") {
          return lang === "ar" ? "الأوقاف والمنح وكفالة الطلاب" : "Endowments & Donor Grants";
        }
      }
      if (m.id === "finance") {
        if (tenantPolicy.tuition_billing_mode === "STATUTORY_AND_SUBSIDY") {
          return lang === "ar" ? "الرسوم النظامية والمنح" : "Statutory Fees & Subsidies";
        }
        if (tenantPolicy.tuition_billing_mode === "COHORT_PER_COURSE") {
          return lang === "ar" ? "رسوم الدورات والبرامج" : "Course & Cohort Fees";
        }
        if (tenantPolicy.tuition_billing_mode === "MONTHLY_SUBSCRIPTION") {
          return lang === "ar" ? "الاشتراكات الشهرية والإيصالات" : "Monthly Subscriptions & Receipts";
        }
        if (tenantPolicy.tuition_billing_mode === "CREDIT_HOUR_AND_PROGRAM") {
          return lang === "ar" ? "الرسوم الجامعية والساعات" : "Tuition & Credit-Hour Fees";
        }
      }
      if (m.id === "gradebook" && (enabledModules.credit_hour_registration || institutionType === "COLLEGE_UNIVERSITY")) {
        return lang === "ar" ? "سجل الدرجات والساعات المعتمدة" : "Gradebook & Credit Transcripts";
      }
      return lang === "ar" ? m.label_ar : m.label_en;
    },
    [
      termsAr,
      termsEn,
      tenantPolicy.equity_module_mode,
      tenantPolicy.tuition_billing_mode,
      enabledModules.credit_hour_registration,
      institutionType,
    ],
  );

  const currentNav = visibleModuleNav.find((m) => m.id === activeModule) || visibleModuleNav[0] || MODULE_NAV[0];
  const sidebarContent = (
    <div className="flex h-full flex-col overflow-y-auto bg-white p-4 dark:bg-slate-900">
      <div className="mb-4 border-b pb-3 dark:border-white/10">
        <div className="text-sm font-bold" style={{ color: "var(--brand-primary)" }}>
          {isAr ? brand.brand_name_ar : brand.brand_name_en}
        </div>
        <div className="mt-1.5 inline-flex flex-wrap items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[10px] font-bold text-indigo-800 dark:border-indigo-500/30 dark:bg-indigo-950/60 dark:text-indigo-200">
          <span>{terms.entityTypeLabel}</span>
          <span>•</span>
          <span>{isAr ? sectorMeta.short_ar : sectorMeta.short_en}</span>
        </div>
        <div className="mt-1.5 flex items-center gap-2 text-[11px] text-slate-500">
          <Link href="/" target="_blank" className="hover:underline">
            {terms.publicSiteLabel} ↗
          </Link>
          <span>·</span>
          <Link href="/portal" className="hover:underline">
            {terms.portalTitle}
          </Link>
        </div>
      </div>

      {(["academic", "finance_ops", "platform"] as const).map((grp) => {
        const grpItems = visibleModuleNav.filter((m) => m.group === grp);
        if (grpItems.length === 0) return null;
        return (
          <div key={grp} className="mb-4">
            <div className="px-2 pb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
              {grp === "academic"
                ? isAr
                  ? `الشؤون الأكاديمية — ${terms.academicUnits}`
                  : `Academic · ${terms.academicUnits}`
                : grp === "finance_ops"
                  ? isAr
                    ? "المالية والعمليات"
                    : "Finance & Operations"
                  : isAr
                    ? "المنصة والإعدادات"
                    : "Platform & Site"}
            </div>
            <div className="space-y-0.5">
              {grpItems.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => {
                    setActiveModule(m.id);
                    setNotice(null);
                    setErrorMsg(null);
                    setMobileMenuOpen(false);
                  }}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-start text-xs font-semibold transition ${
                    activeModule === m.id
                      ? "bg-indigo-600 text-white"
                      : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                  }`}
                >
                  <span>{navLabelFor(m, locale)}</span>
                  {m.id === "approvals" && pendingApprovalsCount > 0 && (
                    <span className="rounded-full bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                      {pendingApprovalsCount}
                    </span>
                  )}
                </button>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );

  return (
    <div dir={dir} className="flex min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <aside className="hidden w-64 shrink-0 border-e border-slate-200 dark:border-white/10 lg:block">
        {sidebarContent}
      </aside>

      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex bg-slate-900/50 lg:hidden" onClick={() => setMobileMenuOpen(false)}>
          <div className="h-full w-72 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            {sidebarContent}
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <NextPersistentTopbar
          titleAr={brand.brand_name_ar}
          titleEn={brand.brand_name_en}
          subtitleAr={`${termsAr.dashboardSubtitle} · ${navLabelFor(currentNav, "ar")}`}
          subtitleEn={`${termsEn.dashboardSubtitle} · ${navLabelFor(currentNav, "en")}`}
          aiModuleScope={activeModule}
          pendingApprovalsCount={pendingApprovalsCount}
          onOpenApprovals={() => setActiveModule("approvals")}
          activeCampusId={activeCampusId}
          onCampusChange={setActiveCampusId}
          activeYearId={activeYearId}
          onYearChange={setActiveYearId}
          onToggleMobileMenu={() => setMobileMenuOpen((v) => !v)}
          onNavigateModule={(mod) => {
            if (visibleModuleNav.some((m) => m.id === mod)) setActiveModule(mod as ModuleId);
          }}
          extraCommands={visibleModuleNav.map((m) => ({
            id: m.id,
            labelEn: navLabelFor(m, "en"),
            labelAr: navLabelFor(m, "ar"),
            onRun: () => setActiveModule(m.id),
          }))}
          rightSlot={
            <button
              type="button"
              onClick={() => setImportModalOpen(true)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
            >
              {isAr ? "استيراد / تصدير جماعي" : "Bulk Import / Export"}
            </button>
          }
        />

        <main className="relative z-0 flex-1 space-y-5 px-4 pb-8 pt-6 sm:px-6 sm:pt-7">
          <NextTenantBillingStatusBanner
            status={billingStatus}
            onOpenBilling={() => setActiveModule("billing_infra")}
          />

          <div className="relative z-10 mt-1 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/80 pb-3.5 dark:border-white/10">
            <h1 className="text-lg font-extrabold tracking-tight">{navLabelFor(currentNav, locale)}</h1>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setSetupGuideOpen((v) => !v)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1 text-[11px] font-extrabold transition ${
                  setupGuideOpen
                    ? "border-indigo-300 bg-indigo-50 text-indigo-800 dark:border-indigo-500/40 dark:bg-indigo-950/60 dark:text-indigo-200"
                    : "border-slate-200 bg-white text-slate-700 hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900 dark:text-slate-200"
                }`}
              >
                <span>✦</span>
                <span>{isAr ? "دليل التهيئة الذكي" : "Smart Setup Guide"}</span>
                {readinessSummary && (
                  <span className="rounded-full bg-indigo-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                    {readinessSummary.pct}%
                  </span>
                )}
              </button>
              <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-bold text-slate-700 shadow-2xs dark:border-white/10 dark:bg-slate-900 dark:text-slate-200">
                <span className="h-2 w-2 rounded-full bg-indigo-500" />
                <span>{terms.entityTypeLabel}</span>
                <span className="text-slate-400">•</span>
                <span className="text-indigo-700 dark:text-indigo-300">
                  {isAr ? sectorMeta.short_ar : sectorMeta.short_en}
                </span>
              </span>
            </div>
          </div>

          <InstitutionSetupGuideBanner
            open={setupGuideOpen}
            onToggleOpen={() => setSetupGuideOpen((v) => !v)}
            onNavigateModule={(mod) => {
              if (visibleModuleNav.some((m) => m.id === mod)) {
                setActiveModule(mod as ModuleId);
                setNotice(null);
                setErrorMsg(null);
              }
            }}
            onReadinessLoaded={(pct, completed, total) =>
              setReadinessSummary({ pct, completed, total })
            }
            refreshTrigger={readinessRefresh}
          />

          {notice && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
              {notice}
            </div>
          )}
          {errorMsg && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
              {errorMsg}
            </div>
          )}

          {/* 1. Admissions CRUD */}
          {activeModule === "admissions" && (
            <div className="space-y-4">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "طلبات القبول والتسجيل" : "Admissions Queue"}
                totalCount={filteredApps.length}
                search={appSearch}
                onSearchChange={setAppSearch}
                filterValue={appStatusFilter}
                onFilterChange={setAppStatusFilter}
                filterOptions={[
                  { value: "", labelAr: "جميع الحالات", labelEn: "All Statuses" },
                  { value: "APPLIED", labelAr: "طلب جديد", labelEn: "Applied" },
                  { value: "UNDER_REVIEW", labelAr: "قيد المراجعة", labelEn: "Under Review" },
                  { value: "ENROLLED", labelAr: "تم القبول والتسجيل", labelEn: "Enrolled" },
                  { value: "REJECTED", labelAr: "مرفوض", labelEn: "Rejected" },
                ]}
                addLabelAr="إضافة طلب قبول"
                addLabelEn="Add Applicant"
                onAdd={() => {
                  setEditingApp(null);
                  setModalErr(null);
                  setAppForm({ student_name_en: "", student_name_ar: "", date_of_birth: "2015-01-15", gender: "MALE", guardian_name_en: "", guardian_name_ar: "", guardian_phone: "", guardian_email: "" });
                  setAppModalOpen(true);
                }}
                onRefresh={loadActiveModuleData}
                refreshing={loadingApps}
                bulkModuleKey="admissions"
                bulkCampusId={activeCampusId}
                bulkYearId={activeYearId}
                onBulkComplete={loadActiveModuleData}
              />
              <BulkActionBar
                isAr={isAr}
                selectedCount={appsSel.selectedCount}
                totalMatchingCount={filteredApps.length}
                onSelectAllMatching={() => appsSel.selectAllMatching(filteredApps.map((x) => String(x.id || "")))}
                onClear={appsSel.clearSelection}
                busy={bulkAppBusy}
                onExportXlsx={() => void handleExportAdmissions("XLSX")}
                onExportCsv={() => void handleExportAdmissions("CSV")}
                onPrintPdfPack={() => void handleExportAdmissions("PDF")}
                workflowActions={[
                  {
                    id: "bulk-approve",
                    labelAr: "قبول وتسجيل جماعي",
                    labelEn: "Bulk Approve & Enroll",
                    icon: "✓",
                    tone: "emerald",
                    onClick: () => void handleBulkAdmissionsDecision("APPROVE_ENROLL"),
                  },
                  {
                    id: "bulk-reject",
                    labelAr: "رفض جماعي",
                    labelEn: "Bulk Reject",
                    icon: "✕",
                    tone: "amber",
                    onClick: () => void handleBulkAdmissionsDecision("REJECT"),
                  },
                ]}
                onBulkDelete={handleBulkDeleteAdmissions}
              />
              {loadingApps ? (
                <div className="text-xs text-slate-500">{isAr ? "جاري تحميل طلبات القبول..." : "Loading admissions queue..."}</div>
              ) : filteredApps.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد طلبات قبول حالياً"
                  titleEn="No admission applications yet"
                  workflowSteps={[
                    { ar: "1. أضف أول طلب أو استورد قائمة Excel", en: "1. Add applicant or import Excel" },
                    { ar: "2. راجع الوثائق والمؤهلات", en: "2. Review documents" },
                    { ar: "3. اعتمد القبول والتسجيل تلقائياً", en: "3. Approve & auto-enroll" },
                  ]}
                  ctaLabelAr="إضافة أول طلب قبول"
                  ctaLabelEn="Add First Applicant"
                  onAdd={() => {
                    setEditingApp(null);
                    setAppModalOpen(true);
                  }}
                  onBulkImport={() => setImportModalOpen(true)}
                />
              ) : (
                <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
                  <table className="w-full text-start text-xs">
                    <thead className="border-b bg-slate-50 dark:bg-slate-800">
                      <tr>
                        <th className="w-10 px-3 py-3">
                          <input
                            type="checkbox"
                            aria-label="Select all admissions"
                            checked={appsSel.allVisibleSelected}
                            onChange={appsSel.selectAllVisible}
                          />
                        </th>
                        <th className="px-4 py-3">{isAr ? "رقم الطلب" : "Ref No"}</th>
                        <th className="px-4 py-3">{isAr ? "الطالب" : "Applicant"}</th>
                        <th className="px-4 py-3">{isAr ? "الحالة" : "Status"}</th>
                        <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y dark:divide-white/5">
                      {filteredApps.map((a) => (
                        <tr key={String(a.id)} className={appsSel.isSelected(String(a.id)) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}>
                          <td className="px-3 py-2.5">
                            <input
                              type="checkbox"
                              checked={appsSel.isSelected(String(a.id))}
                              onChange={() => appsSel.toggleOne(String(a.id))}
                            />
                          </td>
                          <td className="px-4 py-2.5 font-mono font-bold">{String(a.application_no)}</td>
                          <td className="px-4 py-2.5 font-semibold">{String(isAr ? a.student_name_ar : a.student_name_en)}</td>
                          <td className="px-4 py-2.5 font-bold">{String(a.status)}</td>
                          <td className="px-4 py-2.5">
                            <div className="flex flex-wrap gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setEditingApp(a);
                                  setModalErr(null);
                                  setAppForm({
                                    student_name_en: String(a.student_name_en || ""),
                                    student_name_ar: String(a.student_name_ar || ""),
                                    date_of_birth: String(a.date_of_birth || "2015-01-15").slice(0, 10),
                                    gender: String(a.gender || "MALE") === "FEMALE" ? "FEMALE" : "MALE",
                                    guardian_name_en: String(a.guardian_name_en || ""),
                                    guardian_name_ar: String(a.guardian_name_ar || ""),
                                    guardian_phone: String(a.guardian_phone || ""),
                                    guardian_email: String(a.guardian_email || ""),
                                  });
                                  setAppModalOpen(true);
                                }}
                                className="rounded border px-2 py-1 font-semibold hover:bg-slate-50"
                              >
                                {isAr ? "تعديل" : "Edit"}
                              </button>
                              {String(a.status) === "APPLIED" && (
                                <button type="button" onClick={() => handleReviewApplication(String(a.id), "UNDER_REVIEW")} className="rounded bg-amber-500 px-2.5 py-1 font-bold text-white">
                                  {isAr ? "مراجعة" : "Review"}
                                </button>
                              )}
                              {String(a.status) !== "ENROLLED" && String(a.status) !== "REJECTED" && (
                                <button type="button" onClick={() => handleApproveApplication(String(a.id))} className="rounded bg-emerald-600 px-2.5 py-1 font-bold text-white">
                                  {isAr ? "قبول وتسجيل" : "Approve & Enroll"}
                                </button>
                              )}
                              {String(a.status) !== "ENROLLED" && (
                                <button
                                  type="button"
                                  onClick={() => setDeletingItem({ url: `/api/v1/sis/admissions/${String(a.id)}`, label: String(a.application_no) })}
                                  className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                                >
                                  {isAr ? "حذف" : "Delete"}
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* 0. Multi-Campus Group HQ Cross-Campus Executive Overview */}
          {activeModule === "group_executive" && (
            <GroupExecutiveOverviewPanel academicYearId={activeYearId} />
          )}

          {/* 0.5 Higher-Ed University Admissions, MOHE Catalog & Student Affairs */}
          {activeModule === "university_admissions" && (
            <UniversityAdmissionsAndAffairsPanel campusId={activeCampusId} />
          )}

          {/* 2–12 & 16–21 Delegated Full-CRUD Panels */}
          {activeModule === "students" && <LiveStudentsPanel campusId={activeCampusId} yearId={activeYearId} />}
          {activeModule === "academic_grades" && <LiveAcademicGradesPanel campusId={activeCampusId} yearId={activeYearId} />}
          {activeModule === "subjects_studio" && <SubjectsStudioPanel />}
          {activeModule === "attendance" && <LiveAttendancePanel />}
          {activeModule === "nursery_care" && <NurseryCareLogPanel campusId={activeCampusId} />}
          {activeModule === "timetable" && <LiveTimetablePanel campusId={activeCampusId} yearId={activeYearId} />}
          {activeModule === "gradebook" && (
            <GradebookStudioPanel
              campusId={activeCampusId}
              yearId={activeYearId}
              showCreditHourTab={Boolean(
                enabledModules.credit_hour_registration || institutionType === "COLLEGE_UNIVERSITY",
              )}
            />
          )}
          {activeModule === "curricula" && <LiveCurriculaPanel />}
          {activeModule === "remote_exams" && <ExamsProctoringStudioPanel campusId={activeCampusId} />}
          {activeModule === "online_learning" && <LmsCourseStudioPanel campusId={activeCampusId} initialTab="catalog" />}
          {activeModule === "live_classrooms" && <LiveClassroomStudioPanel campusId={activeCampusId} />}
          {activeModule === "video_studio" && <VideoMediaStudioPanel campusId={activeCampusId} />}
          {activeModule === "lms_insights" && <LmsCourseStudioPanel campusId={activeCampusId} initialTab="analytics" />}
          {activeModule === "stackable_credentials" && <StackableCredentialsStudioPanel />}
          {activeModule === "cefr_studio" && <CefrLanguageStudioPanel />}
          {activeModule === "corporate_teams" && <CorporateTeamWorkspacePanel mode="admin" />}
          {activeModule === "approvals" && <LiveApprovalsPanel mode="inbox" onApprovalsChanged={refreshApprovalsCount} />}
          {activeModule === "approval_workflows" && <LiveApprovalsPanel mode="workflows" />}

          {/* 13. Enterprise Core Accounting, Tuition, Treasury, Payables & Fixed Assets Hubs */}
          {activeModule === "finance_gl" && (
            <FinanceGeneralLedgerHub activeCampusId={activeCampusId} />
          )}
          {activeModule === "finance" && (
            <FinanceTuitionHub
              activeCampusId={activeCampusId}
              activeYearId={activeYearId}
              policy={tenantPolicy}
            />
          )}
          {activeModule === "finance_treasury" && (
            <FinanceTreasuryClosingHub activeCampusId={activeCampusId} activeYearId={activeYearId} />
          )}
          {activeModule === "finance_payables" && (
            <FinancePayablesHub activeCampusId={activeCampusId} />
          )}
          {activeModule === "finance_assets_cc" && (
            <FinanceAssetsCostCentersHub activeCampusId={activeCampusId} />
          )}

          {/* 14. Budget vs Actual CRUD */}
          {activeModule === "budget_vs_actual" && (
            <div className="space-y-4 text-xs">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "بنود الميزانية التقديرية مقابل الفعلي" : "Budget vs. Actual Lines"}
                totalCount={filteredBudgets.length}
                search={budgetSearch}
                onSearchChange={setBudgetSearch}
                addLabelAr="إضافة بند ميزانية"
                addLabelEn="Add Budget Line"
                onAdd={() => {
                  setEditingBudget(null);
                  setModalErr(null);
                  setBudgetForm({ gl_code: "5100", cost_class: "OPEX", period_half: "H1", planned_amount: 5000, line_description_en: "", line_description_ar: "" });
                  setBudgetModalOpen(true);
                }}
                onRefresh={loadActiveModuleData}
              />
              {filteredBudgets.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد بنود ميزانية بعد"
                  titleEn="No budget lines defined yet"
                  workflowSteps={[
                    { ar: "1. طبّق الدليل المحاسبي (CoA)", en: "1. Apply CoA Starter Pack" },
                    { ar: "2. أدخل بنود OPEX / CAPEX", en: "2. Add OPEX / CAPEX lines" },
                    { ar: "3. تابع الفعلي مقابل المخطط لحظياً", en: "3. Track budget vs. actual live" },
                  ]}
                  onAdd={() => { setEditingBudget(null); setBudgetModalOpen(true); }}
                  onBulkImport={() => setImportModalOpen(true)}
                  onApplyStarterPack={() => setActiveModule("branding")}
                  starterPackLabelAr="فتح مكتبة حزم الدليل المحاسبي"
                  starterPackLabelEn="Open CoA Starter Packs"
                />
              ) : (
                <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
                  <table className="w-full text-start">
                    <thead className="border-b bg-slate-50 dark:bg-slate-800">
                      <tr>
                        <th className="px-4 py-2.5">GL</th>
                        <th className="px-4 py-2.5">{isAr ? "البند" : "Line"}</th>
                        <th className="px-4 py-2.5">{isAr ? "المخطط" : "Budget"}</th>
                        <th className="px-4 py-2.5">{isAr ? "الفعلي" : "Actual"}</th>
                        <th className="px-4 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y dark:divide-white/5">
                      {filteredBudgets.map((b, i) => (
                        <tr key={String(b.id || i)}>
                          <td className="px-4 py-2 font-mono font-bold">{String(b.gl_code)}</td>
                          <td className="px-4 py-2">{String(isAr ? b.line_description_ar || b.gl_name_ar : b.line_description_en || b.gl_name_en)}</td>
                          <td className="px-4 py-2 font-mono">{String(b.budget_yer ?? b.planned_amount ?? 0)}</td>
                          <td className="px-4 py-2 font-mono">{String(b.actual_yer ?? b.actual_amount ?? 0)}</td>
                          <td className="px-4 py-2 flex gap-2">
                            {Boolean(b.id) && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditingBudget(b);
                                    setBudgetForm({
                                      gl_code: String(b.gl_code || "5100"),
                                      cost_class: String(b.cost_class || "OPEX") === "CAPEX" ? "CAPEX" : "OPEX",
                                      period_half: "H1",
                                      planned_amount: Number(b.planned_amount ?? b.budget_yer ?? 0),
                                      line_description_en: String(b.line_description_en || ""),
                                      line_description_ar: String(b.line_description_ar || ""),
                                    });
                                    setBudgetModalOpen(true);
                                  }}
                                  className="rounded border px-2 py-0.5 font-semibold"
                                >
                                  {isAr ? "تعديل" : "Edit"}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDeletingItem({ url: `/api/v1/finance/budgets/${String(b.id)}`, label: String(b.gl_code) })}
                                  className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                                >
                                  {isAr ? "حذف" : "Delete"}
                                </button>
                              </>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* 15. Adaptive Equity / Government Appropriations / Endowments & Donors */}
          {activeModule === "shareholders_equity" &&
            (tenantPolicy.equity_module_mode === "GOVERNMENT_APPROPRIATIONS" ||
            tenantPolicy.equity_module_mode === "ENDOWMENTS_AND_DONORS" ? (
              <AppropriationsGrantsPanel
                mode={tenantPolicy.equity_module_mode}
                budgetEnforcement={tenantPolicy.budget_enforcement}
                activeCampusId={activeCampusId}
                currencyCode={tenantCurrency}
              />
            ) : (
            <div className="space-y-4 text-xs">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "سجل الشركاء وحقوق الملكية" : "Shareholders & Equity Ledger"}
                totalCount={filteredShareholders.length}
                search={shSearch}
                onSearchChange={setShSearch}
                addLabelAr="إضافة شريك"
                addLabelEn="Add Shareholder"
                onAdd={() => {
                  setEditingSh(null);
                  setModalErr(null);
                  setShForm({ partner_code: "", partner_name_en: "", partner_name_ar: "", ownership_pct: 25, capital_amount: 10000, currency_code: "USD", notes: "" });
                  setShModalOpen(true);
                }}
                onRefresh={loadActiveModuleData}
              />
              <div className="grid gap-4 md:grid-cols-2">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `الشركاء وحصص الملكية (${filteredShareholders.length})` : `Shareholders (${filteredShareholders.length})`}</div>
                  {filteredShareholders.length === 0 ? (
                    <div className="mt-3">
                      <CrudEmptyState isAr={isAr} titleAr="لا يوجد شركاء مسجلون" titleEn="No shareholders recorded" onAdd={() => { setEditingSh(null); setShModalOpen(true); }} />
                    </div>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {filteredShareholders.map((sh) => (
                        <li key={String(sh.id)} className="flex flex-wrap items-center justify-between gap-2 rounded border p-2.5 dark:border-white/10">
                          <div>
                            <div className="font-bold">{String(isAr ? sh.partner_name_ar : sh.partner_name_en)}</div>
                            <div className="font-mono text-slate-500">{String(sh.partner_code || "")} · {String(sh.ownership_percentage ?? sh.ownership_pct)}% · {String(sh.capital_amount || 0)} {String(sh.currency_code || "")}</div>
                          </div>
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingSh(sh);
                                setShForm({
                                  partner_code: String(sh.partner_code || ""),
                                  partner_name_en: String(sh.partner_name_en || ""),
                                  partner_name_ar: String(sh.partner_name_ar || ""),
                                  ownership_pct: Number(sh.ownership_percentage ?? sh.ownership_pct ?? 0),
                                  capital_amount: Number(sh.capital_amount || 0),
                                  currency_code: String(sh.currency_code || "USD"),
                                  notes: String(sh.notes || ""),
                                });
                                setShModalOpen(true);
                              }}
                              className="rounded border px-2 py-0.5 font-semibold"
                            >
                              {isAr ? "تعديل" : "Edit"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeletingItem({ url: `/api/v1/finance/equity/shareholders/${String(sh.id)}`, label: String(isAr ? sh.partner_name_ar : sh.partner_name_en) })}
                              className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                            >
                              {isAr ? "حذف" : "Delete"}
                            </button>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `تصفية عهد الشركاء (${custodians.length})` : `Custodian Clearing (${custodians.length})`}</div>
                  {custodians.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد عهد مفتوحة." : "No custodian clearing entries."}</p> : (
                    <ul className="mt-2 space-y-1.5">
                      {custodians.map((c) => (
                        <li key={String(c.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                          <span>{String(isAr ? c.custodian_name_ar : c.custodian_name_en)} · {String(c.open_balance_yer)}</span>
                          {String(c.status) !== "SETTLED" && (
                            <button type="button" onClick={() => handleSettleCustodian(String(c.id))} className="rounded bg-indigo-600 px-2.5 py-1 font-bold text-white">
                              {isAr ? "تسوية GL 1101" : "Settle GL 1101"}
                            </button>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </div>
            ))}

          {activeModule === "hr_payroll" && <LiveHrPayrollPanel campusId={activeCampusId} />}
          {activeModule === "transport" && <LiveTransportPanel campusId={activeCampusId} />}
          {activeModule === "library_inventory" && <LibraryStudioPanel campusId={activeCampusId} />}
          {activeModule === "inventory_textbooks" && <InventoryTextbooksPanel campusId={activeCampusId} />}
          {activeModule === "health_counseling" && <LiveCampusLifeModulePanel mode="health_counseling" campusId={activeCampusId} />}
          {activeModule === "canteen_wallet" && <LiveCampusLifeModulePanel mode="canteen_wallet" campusId={activeCampusId} />}
          {activeModule === "campus_life_hub" && <LiveCampusLifeModulePanel mode="campus_life_hub" campusId={activeCampusId} />}

          {/* 22. Billing & Infrastructure */}
          {activeModule === "billing_infra" && (
            <TenantBillingInfraHub subscriptionStatus={billingStatus} onSubscriptionStatusChange={setBillingStatus} />
          )}

          {/* 23. Branding & Colors + Document & Print Branding */}
          {activeModule === "branding" && (
            <div className="space-y-6">
              <form onSubmit={handleSaveBranding} className="space-y-4 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
                <div className="text-sm font-extrabold">{isAr ? "الهوية البصرية والألوان والشعارات" : "Visual Identity, Colors & Logos"}</div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <input value={brandForm.brand_name_en} onChange={(e) => setBrandForm({ ...brandForm, brand_name_en: e.target.value })} placeholder={`${termsEn.entityName} Name (EN)`} className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <input dir="rtl" value={brandForm.brand_name_ar} onChange={(e) => setBrandForm({ ...brandForm, brand_name_ar: e.target.value })} placeholder={`اسم ${termsAr.entityDefiniteAr} (عربي)`} className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                </div>
                <div className="grid gap-3 sm:grid-cols-3">
                  <label className="flex items-center justify-between rounded-lg border px-3 py-2">
                    <span>Primary</span>
                    <input type="color" value={brandForm.primary_color} onChange={(e) => setBrandForm({ ...brandForm, primary_color: e.target.value })} />
                  </label>
                  <label className="flex items-center justify-between rounded-lg border px-3 py-2">
                    <span>Secondary</span>
                    <input type="color" value={brandForm.secondary_color} onChange={(e) => setBrandForm({ ...brandForm, secondary_color: e.target.value })} />
                  </label>
                  <label className="flex items-center justify-between rounded-lg border px-3 py-2">
                    <span>Accent</span>
                    <input type="color" value={brandForm.accent_color} onChange={(e) => setBrandForm({ ...brandForm, accent_color: e.target.value })} />
                  </label>
                </div>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={brandForm.hide_platform_branding} onChange={(e) => setBrandForm({ ...brandForm, hide_platform_branding: e.target.checked })} />
                  <span>{isAr ? "إخفاء علامة المنصة (الهوية البيضاء)" : "Hide platform branding (White-Label)"}</span>
                </label>
                <div className="grid gap-3 sm:grid-cols-4">
                  {(["logo-light", "logo-dark", "favicon", "touch-icon"] as const).map((slot) => (
                    <label key={slot} className="cursor-pointer rounded-lg border border-dashed p-3 text-center hover:border-indigo-500">
                      <div className="font-bold">{slot}</div>
                      <input type="file" accept="image/*" onChange={(e) => void handleUploadBrandAsset(slot, e.target.files?.[0] || null)} className="hidden" />
                    </label>
                  ))}
                </div>
                <button type="submit" className="rounded-lg bg-indigo-600 px-5 py-2 font-bold text-white hover:bg-indigo-700">
                  {isAr ? "حفظ الهوية والألوان" : "Save Branding & Colors"}
                </button>
              </form>

              {/* Document & Print Branding Studio (Phase A) */}
              <form onSubmit={handleSaveDocumentBranding} className="space-y-4 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3 dark:border-white/10">
                  <div>
                    <div className="text-sm font-extrabold">{isAr ? "هوية الوثائق والطباعة الرسمية (PDF & QR)" : "Document & Print Branding (PDF & QR)"}</div>
                    <div className="text-[11px] text-slate-500">
                      {isAr
                        ? "تُطبق تلقائياً على جميع الشهادات والفواتير وكشوف الدرجات وتقارير التصدير الرسمية."
                        : "Automatically applied to all official certificates, receipts, report cards, and branded PDF exports."}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={previewingSamplePdf}
                    onClick={() => void handlePreviewSamplePdf()}
                    className="rounded-lg border border-indigo-600 bg-indigo-50 px-4 py-2 font-bold text-indigo-800 hover:bg-indigo-100 disabled:opacity-50 dark:bg-indigo-950/40 dark:text-indigo-200"
                  >
                    {previewingSamplePdf
                      ? isAr ? "جاري التوليد..." : "Rendering PDF..."
                      : isAr ? "معاينة نموذج PDF رسمي ↗" : "Preview Sample Branded PDF ↗"}
                  </button>
                </div>

                {/* Official Stamp & Signatures Upload */}
                <div className="grid gap-3 sm:grid-cols-3">
                  {[
                    {
                      slot: "stamp" as const,
                      labelAr: `رفع الختم الرسمي ${termsAr.entityForAr}`,
                      labelEn: `Upload Official ${termsEn.entityName} Stamp`,
                      url: docBrandForm.official_stamp_url,
                    },
                    {
                      slot: "signature" as const,
                      labelAr: `رفع توقيع ${termsAr.leaderTitle}`,
                      labelEn: `Upload ${termsEn.leaderTitle} Signature`,
                      url: docBrandForm.principal_signature_url,
                    },
                    {
                      slot: "accountant-signature" as const,
                      labelAr: "رفع توقيع المحاسب المالي",
                      labelEn: "Upload Accountant Signature",
                      url: docBrandForm.accountant_signature_url,
                    },
                  ].map((item) => (
                    <label
                      key={item.slot}
                      className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-slate-300 p-4 text-center hover:border-indigo-500 dark:border-slate-700"
                    >
                      {item.url ? (
                        <img
                          src={item.url}
                          alt={item.slot}
                          className="h-14 max-w-full object-contain"
                        />
                      ) : (
                        <div className="text-[11px] text-slate-400">{isAr ? "PNG / SVG شفاف" : "Transparent PNG / SVG"}</div>
                      )}
                      <div className="font-bold text-slate-800 dark:text-slate-100">
                        {isAr ? item.labelAr : item.labelEn}
                      </div>
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp,image/svg+xml"
                        onChange={(e) => void handleUploadBrandAsset(item.slot, e.target.files?.[0] || null)}
                        className="hidden"
                      />
                    </label>
                  ))}
                </div>

                {/* Signatory Titles & License */}
                <div className="grid gap-3 sm:grid-cols-2">
                  <input
                    value={docBrandForm.principal_title_en}
                    onChange={(e) => setDocBrandForm({ ...docBrandForm, principal_title_en: e.target.value })}
                    placeholder="Principal Signatory Title (EN)"
                    className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                  />
                  <input
                    dir="rtl"
                    value={docBrandForm.principal_title_ar}
                    onChange={(e) => setDocBrandForm({ ...docBrandForm, principal_title_ar: e.target.value })}
                    placeholder="المسمى الوظيفي للمدير (عربي)"
                    className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                  />
                  <input
                    value={docBrandForm.accountant_title_en}
                    onChange={(e) => setDocBrandForm({ ...docBrandForm, accountant_title_en: e.target.value })}
                    placeholder="Accountant Signatory Title (EN)"
                    className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                  />
                  <input
                    dir="rtl"
                    value={docBrandForm.accountant_title_ar}
                    onChange={(e) => setDocBrandForm({ ...docBrandForm, accountant_title_ar: e.target.value })}
                    placeholder="المسمى الوظيفي للمحاسب (عربي)"
                    className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                  />
                  <input
                    value={docBrandForm.license_ministry_no}
                    onChange={(e) => setDocBrandForm({ ...docBrandForm, license_ministry_no: e.target.value })}
                    placeholder={
                      isAr
                        ? `رقم الترخيص / الوزارة (مثال: ${terms.licensePlaceholder})`
                        : `Ministry / License Number (e.g. ${terms.licensePlaceholder})`
                    }
                    className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
                  />
                  <select
                    value={docBrandForm.paper_size}
                    onChange={(e) => setDocBrandForm({ ...docBrandForm, paper_size: e.target.value as "A4" | "LETTER" })}
                    className="rounded-lg border px-3 py-2 font-semibold dark:bg-slate-950"
                  >
                    <option value="A4">{isAr ? "مقاس الورق: A4 (قياسي)" : "Paper Size: A4 (ISO Standard)"}</option>
                    <option value="LETTER">{isAr ? "مقاس الورق: US Letter" : "Paper Size: US Letter"}</option>
                  </select>
                </div>

                {/* Official Footer Notes */}
                <div className="grid gap-3 sm:grid-cols-2">
                  <textarea
                    rows={2}
                    value={docBrandForm.footer_note_en}
                    onChange={(e) => setDocBrandForm({ ...docBrandForm, footer_note_en: e.target.value })}
                    placeholder="Official Document Footer Note (EN)"
                    className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                  />
                  <textarea
                    rows={2}
                    dir="rtl"
                    value={docBrandForm.footer_note_ar}
                    onChange={(e) => setDocBrandForm({ ...docBrandForm, footer_note_ar: e.target.value })}
                    placeholder="نص التذييل الرسمي للوثائق المطبوعة (عربي)"
                    className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                  />
                </div>

                {/* Watermark Toggle & Optional Text */}
                <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950">
                  <label className="flex items-center gap-2 font-bold">
                    <input
                      type="checkbox"
                      checked={docBrandForm.watermark_enabled}
                      onChange={(e) => setDocBrandForm({ ...docBrandForm, watermark_enabled: e.target.checked })}
                    />
                    <span>{isAr ? "تفعيل العلامة المائية الخلفية في الوثائق المطبوعة (Watermark)" : "Enable diagonal institutional watermark on printed PDFs"}</span>
                  </label>
                  {docBrandForm.watermark_enabled && (
                    <div className="grid gap-3 pt-1 sm:grid-cols-2">
                      <input
                        value={docBrandForm.watermark_text_en}
                        onChange={(e) => setDocBrandForm({ ...docBrandForm, watermark_text_en: e.target.value })}
                        placeholder="Watermark Text (EN, optional)"
                        className="rounded-lg border bg-white px-3 py-1.5 dark:bg-slate-900"
                      />
                      <input
                        dir="rtl"
                        value={docBrandForm.watermark_text_ar}
                        onChange={(e) => setDocBrandForm({ ...docBrandForm, watermark_text_ar: e.target.value })}
                        placeholder="نص العلامة المائية (عربي - اختياري)"
                        className="rounded-lg border bg-white px-3 py-1.5 dark:bg-slate-900"
                      />
                    </div>
                  )}
                </div>

                <button type="submit" className="rounded-lg bg-emerald-600 px-5 py-2 font-bold text-white hover:bg-emerald-700">
                  {isAr ? "حفظ إعدادات الطباعة والوثائق" : "Save Document & Print Branding"}
                </button>
              </form>

              {/* Global Platform Template Packs — One-Click Apply inside Tenant Settings */}
              <TenantTemplatePacksCard onApplied={() => setReadinessRefresh((n) => n + 1)} />
            </div>
          )}

          {/* 24. Institution, Sector & Workspace Module Policy Control Panel (Phase S1/S2) */}
          {activeModule === "institution_policy" && (
            <InstitutionPolicySettingsPanel
              onPolicySaved={(nextMods) => {
                setEnabledModules(nextMods);
                void loadBootstrapPolicy();
              }}
            />
          )}

          {/* 24. Website CMS & Landing Motion Studio */}
          {activeModule === "cms" && (
            <div className="space-y-6">
              <form onSubmit={handleSaveCms} className="space-y-3 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
                <div className="text-sm font-bold">{isAr ? `إعدادات الصفحة الرئيسية ${termsAr.entityForAr}` : `${termsEn.entityName} Landing Page Content`}</div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <input value={cmsForm.hero_title_en} onChange={(e) => setCmsForm({ ...cmsForm, hero_title_en: e.target.value })} placeholder="Hero Title (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <input dir="rtl" value={cmsForm.hero_title_ar} onChange={(e) => setCmsForm({ ...cmsForm, hero_title_ar: e.target.value })} placeholder="العنوان الرئيسي (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <textarea value={cmsForm.about_en} onChange={(e) => setCmsForm({ ...cmsForm, about_en: e.target.value })} placeholder="About (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <textarea dir="rtl" value={cmsForm.about_ar} onChange={(e) => setCmsForm({ ...cmsForm, about_ar: e.target.value })} placeholder={`عن ${termsAr.entityDefiniteAr} (عربي)`} className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <input value={cmsForm.contact_phone} onChange={(e) => setCmsForm({ ...cmsForm, contact_phone: e.target.value })} placeholder="Contact Phone" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                  <input value={cmsForm.contact_email} onChange={(e) => setCmsForm({ ...cmsForm, contact_email: e.target.value })} placeholder="Contact Email" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                </div>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={cmsForm.admissions_open} onChange={(e) => setCmsForm({ ...cmsForm, admissions_open: e.target.checked })} />
                  <span>{isAr ? "فتح باب القبول والتسجيل الإلكتروني (/apply)" : "Enable Online Admissions (/apply)"}</span>
                </label>
                <button type="submit" className="rounded-lg bg-indigo-600 px-5 py-2 font-bold text-white">
                  {isAr ? "حفظ ونشر الموقع" : "Save & Publish Landing Page"}
                </button>
              </form>
              <PhaseE91LandingMotionStudio scope="tenant" initialConfig={initialLandingMotion || undefined} tenantSlug={effectiveSlug} />
            </div>
          )}

          {/* 25. Media & Document Vault (Phase C DMS) */}
          {activeModule === "media" && (
            <DocumentVaultPanel activeCampusId={activeCampusId} activeYearId={activeYearId} />
          )}

          {/* 26. Notification Templates & Outbox CRUD */}
          {activeModule === "templates" && (
            <div className="space-y-4 text-xs">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "قوالب الإشعارات وصندوق الصادر" : "Notification Templates & Outbox"}
                totalCount={filteredTemplates.length}
                search={tplSearch}
                onSearchChange={setTplSearch}
                addLabelAr="إضافة قالب إشعار"
                addLabelEn="Add Template"
                onAdd={() => {
                  setEditingTpl(null);
                  setModalErr(null);
                  setTplForm({ event_code: "ATTENDANCE_ABSENCE", channel: "WHATSAPP", subject_en: "", subject_ar: "", body_en: "", body_ar: "", is_active: true });
                  setTplModalOpen(true);
                }}
                onRefresh={loadActiveModuleData}
              />
              <div className="grid gap-4 md:grid-cols-2">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `القوالب المحفوظة (${filteredTemplates.length})` : `Saved Templates (${filteredTemplates.length})`}</div>
                  {filteredTemplates.length === 0 ? (
                    <div className="mt-3"><CrudEmptyState isAr={isAr} titleAr="لا توجد قوالب محفوظة" titleEn="No templates saved yet" onAdd={() => { setEditingTpl(null); setTplModalOpen(true); }} /></div>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {filteredTemplates.map((t, i) => (
                        <li key={String(t.id || i)} className="flex items-center justify-between rounded border p-2.5 dark:border-white/10">
                          <div>
                            <div className="font-mono font-bold">{String(t.event_code)} · {String(t.channel)}</div>
                            <div className="text-slate-500 line-clamp-1">{String(isAr ? t.body_ar || t.body_en : t.body_en || t.body_ar)}</div>
                          </div>
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingTpl(t);
                                setTplForm({
                                  event_code: String(t.event_code || ""),
                                  channel: String(t.channel || "WHATSAPP"),
                                  subject_en: String(t.subject_en || ""),
                                  subject_ar: String(t.subject_ar || ""),
                                  body_en: String(t.body_en || ""),
                                  body_ar: String(t.body_ar || ""),
                                  is_active: t.is_active !== false,
                                });
                                setTplModalOpen(true);
                              }}
                              className="rounded border px-2 py-0.5 font-semibold"
                            >
                              {isAr ? "تعديل" : "Edit"}
                            </button>
                            {Boolean(t.id) && (
                              <button
                                type="button"
                                onClick={() => setDeletingItem({ url: `/api/v1/communications/templates/${String(t.id)}`, label: String(t.event_code) })}
                                className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                              >
                                {isAr ? "حذف" : "Delete"}
                              </button>
                            )}
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="font-bold">{isAr ? `صندوق الصادر Outbox (${outboxRows.length})` : `Notification Outbox (${outboxRows.length})`}</div>
                  {outboxRows.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "صندوق الصادر فارغ." : "Outbox is empty."}</p> : (
                    <ul className="mt-2 space-y-1.5">{outboxRows.slice(0, 15).map((o) => <li key={String(o.id)} className="rounded border p-2 dark:border-white/10"><span className="font-mono">{String(o.channel)} → {String(o.recipient)}</span> · <strong>{String(o.status)}</strong></li>)}</ul>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* 27. School Backups */}
          {activeModule === "backups" && (
            <div className="space-y-4 text-xs">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? `النسخ الاحتياطي المشفّر لقاعدة ${termsAr.entityDefiniteAr}` : "Encrypted Tenant Backups"}
                totalCount={backups.length}
                addLabelAr="إنشاء نسخة احتياطية الآن"
                addLabelEn="Trigger Encrypted Backup"
                onAdd={handleTriggerBackup}
                onRefresh={loadActiveModuleData}
              />
              {backups.length === 0 ? (
                <CrudEmptyState isAr={isAr} titleAr="لا توجد نسخ احتياطية بعد" titleEn="No school backups found yet" ctaLabelAr="إنشاء أول نسخة احتياطية" ctaLabelEn="Trigger First Backup" onAdd={handleTriggerBackup} />
              ) : (
                <div className="space-y-2">
                  {backups.map((b) => (
                    <div key={b.bundle_name} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div>
                        <div className="font-mono font-bold">{b.bundle_name}</div>
                        <div className="text-slate-500">{b.size_mb} MB · {b.created_at_utc || "—"}</div>
                      </div>
                      <a href={`/api/v1/system/backups/${encodeURIComponent(b.bundle_name)}/download`} className="rounded-lg border px-3 py-1.5 font-semibold text-indigo-600 hover:bg-indigo-50">
                        {isAr ? "تحميل (.tar.gz)" : "Download (.tar.gz)"}
                      </a>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </main>
      </div>

      {/* Shared Modals */}
      <CrudModal open={appModalOpen} isAr={isAr} title={editingApp ? (isAr ? "تعديل طلب القبول" : "Edit Applicant") : isAr ? "إضافة طلب قبول جديد" : "Add Admission Applicant"} onClose={() => setAppModalOpen(false)} onSubmit={handleSaveApplicant} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={appForm.student_name_en} onChange={(e) => setAppForm({ ...appForm, student_name_en: e.target.value })} placeholder="Student Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={appForm.student_name_ar} onChange={(e) => setAppForm({ ...appForm, student_name_ar: e.target.value })} placeholder="اسم الطالب (عربي)" className="rounded-lg border px-3 py-2" />
          {!editingApp && (
            <>
              <input required type="date" value={appForm.date_of_birth} onChange={(e) => setAppForm({ ...appForm, date_of_birth: e.target.value })} className="rounded-lg border px-3 py-2" />
              <select value={appForm.gender} onChange={(e) => setAppForm({ ...appForm, gender: e.target.value as "MALE" | "FEMALE" })} className="rounded-lg border px-3 py-2">
                <option value="MALE">{isAr ? "ذكر" : "Male"}</option>
                <option value="FEMALE">{isAr ? "أنثى" : "Female"}</option>
              </select>
            </>
          )}
          <input value={appForm.guardian_name_en} onChange={(e) => setAppForm({ ...appForm, guardian_name_en: e.target.value })} placeholder="Guardian Name (EN)" className="rounded-lg border px-3 py-2" />
          <input value={appForm.guardian_phone} onChange={(e) => setAppForm({ ...appForm, guardian_phone: e.target.value })} placeholder="Guardian Phone" className="rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <CrudModal open={budgetModalOpen} isAr={isAr} title={editingBudget ? (isAr ? "تعديل بند الميزانية" : "Edit Budget Line") : isAr ? "إضافة بند ميزانية" : "Add Budget Line"} onClose={() => setBudgetModalOpen(false)} onSubmit={handleSaveBudgetLine} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editingBudget)} value={budgetForm.gl_code} onChange={(e) => setBudgetForm({ ...budgetForm, gl_code: e.target.value })} placeholder="GL Code (5100)" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <select value={budgetForm.cost_class} onChange={(e) => setBudgetForm({ ...budgetForm, cost_class: e.target.value as "OPEX" | "CAPEX" })} className="rounded-lg border px-3 py-2">
            <option value="OPEX">OPEX</option>
            <option value="CAPEX">CAPEX</option>
          </select>
          <input required type="number" min={0} value={budgetForm.planned_amount} onChange={(e) => setBudgetForm({ ...budgetForm, planned_amount: Number(e.target.value) })} placeholder="Planned Amount" className="rounded-lg border px-3 py-2 font-mono sm:col-span-2" />
          <input required value={budgetForm.line_description_en} onChange={(e) => setBudgetForm({ ...budgetForm, line_description_en: e.target.value })} placeholder="Description (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={budgetForm.line_description_ar} onChange={(e) => setBudgetForm({ ...budgetForm, line_description_ar: e.target.value })} placeholder="الوصف (عربي)" className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <CrudModal open={shModalOpen} isAr={isAr} title={editingSh ? (isAr ? "تعديل بيانات الشريك" : "Edit Shareholder") : isAr ? "إضافة شريك جديد" : "Add Shareholder"} onClose={() => setShModalOpen(false)} onSubmit={handleSaveShareholder} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editingSh)} value={shForm.partner_code} onChange={(e) => setShForm({ ...shForm, partner_code: e.target.value.toUpperCase() })} placeholder="SH-01" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <input value={shForm.currency_code} onChange={(e) => setShForm({ ...shForm, currency_code: e.target.value.toUpperCase() })} placeholder="USD" maxLength={3} className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={shForm.partner_name_en} onChange={(e) => setShForm({ ...shForm, partner_name_en: e.target.value })} placeholder="Partner Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={shForm.partner_name_ar} onChange={(e) => setShForm({ ...shForm, partner_name_ar: e.target.value })} placeholder="اسم الشريك (عربي)" className="rounded-lg border px-3 py-2" />
          <input required type="number" min={0} max={100} step="0.01" value={shForm.ownership_pct} onChange={(e) => setShForm({ ...shForm, ownership_pct: Number(e.target.value) })} placeholder="Ownership %" className="rounded-lg border px-3 py-2 font-mono" />
          <input required type="number" min={0} step="0.01" value={shForm.capital_amount} onChange={(e) => setShForm({ ...shForm, capital_amount: Number(e.target.value) })} placeholder="Capital Amount" className="rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <CrudModal open={tplModalOpen} isAr={isAr} title={editingTpl ? (isAr ? "تعديل قالب الإشعار" : "Edit Notification Template") : isAr ? "إضافة قالب إشعار" : "Add Notification Template"} onClose={() => setTplModalOpen(false)} onSubmit={handleSaveTemplate} busy={modalBusy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={tplForm.event_code} onChange={(e) => setTplForm({ ...tplForm, event_code: e.target.value.toUpperCase() })} placeholder="ATTENDANCE_ABSENCE" className="rounded-lg border px-3 py-2 font-mono" />
          <select value={tplForm.channel} onChange={(e) => setTplForm({ ...tplForm, channel: e.target.value })} className="rounded-lg border px-3 py-2">
            <option value="WHATSAPP">WHATSAPP</option>
            <option value="SMS">SMS</option>
            <option value="EMAIL">EMAIL</option>
          </select>
          <input value={tplForm.subject_en} onChange={(e) => setTplForm({ ...tplForm, subject_en: e.target.value })} placeholder="Subject (EN)" className="rounded-lg border px-3 py-2" />
          <input dir="rtl" value={tplForm.subject_ar} onChange={(e) => setTplForm({ ...tplForm, subject_ar: e.target.value })} placeholder="الموضوع (عربي)" className="rounded-lg border px-3 py-2" />
          <textarea required rows={3} value={tplForm.body_en} onChange={(e) => setTplForm({ ...tplForm, body_en: e.target.value })} placeholder="Template Body (EN)" className="rounded-lg border px-3 py-2 sm:col-span-2" />
          <textarea required rows={3} dir="rtl" value={tplForm.body_ar} onChange={(e) => setTplForm({ ...tplForm, body_ar: e.target.value })} placeholder="نص القالب (عربي)" className="rounded-lg border px-3 py-2 sm:col-span-2" />
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deletingItem)} isAr={isAr} itemLabel={deletingItem?.label || ""} busy={modalBusy} onCancel={() => setDeletingItem(null)} onConfirm={handleConfirmDelete} />
      <NextBulkImportExportModal
        isOpen={importModalOpen}
        onClose={() => setImportModalOpen(false)}
        activeCampusId={activeCampusId}
        activeYearId={activeYearId}
      />
    </div>
  );
}
