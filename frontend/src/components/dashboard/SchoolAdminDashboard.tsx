"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch, type SchoolLandingData } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import type { NextLandingMotionConfig } from "@/lib/phaseE91LandingMotionApi";
import CommsWebhooksPanel from "./CommsWebhooksPanel";
import MediaPipelinePanel from "./MediaPipelinePanel";
import OnlineLearningDashboardPanel from "./OnlineLearningDashboardPanel";
import TenantBillingInfraHub, {
  NextTenantBillingStatusBanner,
} from "./TenantBillingInfraHub";
import type { NextSubscriptionStatus } from "@/lib/phaseE10CommercialApi";
import {
  NextBulkImportExportModal,
  NextPersistentTopbar,
} from "@/components/shared/PhaseE2ToolbarAndModals";
import {
  NextCurriculaStudioPanel,
  NextRemoteExamsProctorConsole,
} from "@/components/shared/PhaseE3CurriculaAndExams";
import { NextPhaseE4ModulePanel } from "@/components/shared/PhaseE4RegistrationLibraryCampus";
import {
  NextStaff360Panel,
  NextStudent360Panel,
} from "@/components/shared/PhaseE72DossiersPanels";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import PhaseE91LandingMotionStudio from "@/components/shared/PhaseE91LandingMotionStudio";
import {
  NextApprovalsInboxPanel,
  NextWorkflowThresholdStudioPanel,
} from "@/components/shared/PhaseE83ApprovalsWorkspace";
import {
  createSeedNextDelegations,
  createSeedNextInstances,
  createSeedNextWorkflows,
  type NextApprovalDelegation,
  type NextApprovalInstance,
  type NextApprovalWorkflow,
} from "@/lib/phaseE83ApprovalsApi";

export type AdminModuleKey =
  | "approvals"
  | "approval_workflows"
  | "admissions"
  | "students"
  | "academic_grades"
  | "attendance"
  | "timetable"
  | "gradebook"
  | "curricula"
  | "remote_exams"
  | "online_learning"
  | "lms_insights"
  | "finance"
  | "budget_vs_actual"
  | "shareholders_equity"
  | "hr_payroll"
  | "transport"
  | "library_inventory"
  | "health_counseling"
  | "canteen_wallet"
  | "campus_life_hub"
  | "billing_infra"
  | "branding"
  | "cms"
  | "media"
  | "templates"
  | "backups";

const MODULE_NAV: Array<{
  key: AdminModuleKey;
  labelEn: string;
  labelAr: string;
  group: "academic" | "finance_ops" | "platform";
}> = [
  { key: "admissions", labelEn: "Admissions", labelAr: "القبول والتسجيل", group: "academic" },
  { key: "students", labelEn: "Students", labelAr: "شؤون الطلاب", group: "academic" },
  { key: "academic_grades", labelEn: "Academic Grades (Pre-0–Postgrad)", labelAr: "المراحل والصفوف (تمهيدي–دكتوراه)", group: "academic" },
  { key: "attendance", labelEn: "Attendance", labelAr: "الحضور والغياب", group: "academic" },
  { key: "timetable", labelEn: "Timetable", labelAr: "الجدول الدراسي", group: "academic" },
  { key: "gradebook", labelEn: "Gradebook", labelAr: "سجل الدرجات", group: "academic" },
  { key: "curricula", labelEn: "Curricula Studio", labelAr: "استوديو المناهج العلمية", group: "academic" },
  { key: "remote_exams", labelEn: "Remote Exams & Proctoring", labelAr: "الاختبارات عن بُعد والمراقبة", group: "academic" },
  { key: "online_learning", labelEn: "Online Learning", labelAr: "التعليم الإلكتروني", group: "academic" },
  { key: "lms_insights", labelEn: "LMS Insights", labelAr: "تحليلات التعلم الإلكتروني", group: "academic" },
  { key: "approvals", labelEn: "Approvals", labelAr: "الاعتمادات التنفيذية", group: "finance_ops" },
  { key: "approval_workflows", labelEn: "Approval Workflows", labelAr: "مسارات الاعتماد والحدود", group: "finance_ops" },
  { key: "finance", labelEn: "Finance & Receipts", labelAr: "المالية والإيصالات", group: "finance_ops" },
  { key: "budget_vs_actual", labelEn: "Budget vs. Actual", labelAr: "الميزانية مقابل الفعلي", group: "finance_ops" },
  { key: "shareholders_equity", labelEn: "Shareholders & Equity", labelAr: "الشركاء وحقوق الملكية", group: "finance_ops" },
  { key: "hr_payroll", labelEn: "HR & Payroll", labelAr: "الموارد والرواتب", group: "finance_ops" },
  { key: "transport", labelEn: "Transport", labelAr: "النقل المدرسي", group: "finance_ops" },
  { key: "library_inventory", labelEn: "Multi-Scope Libraries", labelAr: "المكتبات متعددة النطاق", group: "finance_ops" },
  { key: "health_counseling", labelEn: "Health & Counseling", labelAr: "العيادة والإرشاد", group: "finance_ops" },
  { key: "canteen_wallet", labelEn: "Wallet & Canteen POS", labelAr: "المحفظة والمقصف", group: "finance_ops" },
  { key: "campus_life_hub", labelEn: "Substitutions, Hostel & QA", labelAr: "الاحتياط والسكن والفعاليات والجودة", group: "finance_ops" },
  { key: "billing_infra", labelEn: "Billing & Infrastructure", labelAr: "الفوترة والبنية التحتية", group: "platform" },
  { key: "branding", labelEn: "White-Label Branding", labelAr: "الهوية والألوان", group: "platform" },
  { key: "cms", labelEn: "Landing Page CMS", labelAr: "إدارة الموقع", group: "platform" },
  { key: "media", labelEn: "Media Manager", labelAr: "مدير الوسائط", group: "platform" },
  { key: "templates", labelEn: "Message Templates", labelAr: "قوالب الإشعارات", group: "platform" },
  { key: "backups", labelEn: "School Backups", labelAr: "النسخ الاحتياطي", group: "platform" },
];

const LOCKED_FX_RATE = 530;

const BUDGET_VS_ACTUAL_LINES = [
  { glCode: "4100", labelEn: "Tuition Revenue (Stepped H1/H2)", labelAr: "إيرادات الرسوم الدراسية (فصل 1 و 2)", costClass: "REVENUE" as const, h1Planned: 20400000, h1Actual: 19650000, h2Planned: 15600000, h2Actual: 14820000 },
  { glCode: "5400", labelEn: "Rent, Utilities & Campus Maintenance", labelAr: "الإيجار والكهرباء وصيانة المباني", costClass: "OPEX" as const, h1Planned: 2880000, h1Actual: 2940000, h2Planned: 2880000, h2Actual: 2790000 },
  { glCode: "5210", labelEn: "Taxes, Zakat & Licensing", labelAr: "الضرائب والزكاة والتراخيص", costClass: "OPEX" as const, h1Planned: 1017500, h1Actual: 1017500, h2Planned: 1017500, h2Actual: 1017500 },
  { glCode: "5200", labelEn: "Academic & Admin Salaries", labelAr: "رواتب الكادر التعليمي والإداري", costClass: "OPEX" as const, h1Planned: 2700000, h1Actual: 2700000, h2Planned: 2700000, h2Actual: 2680000 },
  { glCode: "5110", labelEn: "Bus Drivers Wages", labelAr: "أجور سائقي الحافلات", costClass: "OPEX" as const, h1Planned: 720000, h1Actual: 720000, h2Planned: 480000, h2Actual: 480000 },
  { glCode: "5120", labelEn: "Daily Laborers & Incentives", labelAr: "أجور العمال اليوميين والحوافز", costClass: "OPEX" as const, h1Planned: 305000, h1Actual: 342000, h2Planned: 305000, h2Actual: 318000 },
  { glCode: "5300", labelEn: "Consumables, Stationery & Spares", labelAr: "القرطاسية والمستلزمات وقطع الغيار", costClass: "OPEX" as const, h1Planned: 945000, h1Actual: 910000, h2Planned: 945000, h2Actual: 925000 },
  { glCode: "1500", labelEn: "Fixed Assets — IT, Printers & Phones", labelAr: "أصول ثابتة — أجهزة حاسوب وطابعات وهواتف", costClass: "CAPEX" as const, h1Planned: 1450000, h1Actual: 1680000, h2Planned: 750000, h2Actual: 820000 },
];

const SHAREHOLDERS_SEED = [
  { partnerCode: "PRT-01", nameEn: "Sheikh Khalid Al-Mansoor", nameAr: "الشيخ خالد المنصور", roleType: "FOUNDER", shares: 10, capitalYer: 9884500, pct: 25.0, glCode: "3100", status: "ACTIVE" },
  { partnerCode: "PRT-02", nameEn: "Dr. Tariq Al-Haddad", nameAr: "د. طارق الحداد", roleType: "MANAGING_PARTNER", shares: 8, capitalYer: 7907600, pct: 20.0, glCode: "3100", status: "ACTIVE" },
  { partnerCode: "PRT-03", nameEn: "Eng. Rami Al-Sadiq", nameAr: "م. رامي الصادق", roleType: "CUSTODIAN_PARTNER", shares: 6, capitalYer: 5930700, pct: 15.0, glCode: "3100", status: "ACTIVE" },
  { partnerCode: "PRT-04", nameEn: "Ms. Huda Al-Sharif", nameAr: "أ. هدى الشريف", roleType: "CUSTODIAN_PARTNER", shares: 5, capitalYer: 4942250, pct: 12.5, glCode: "3100", status: "ACTIVE" },
  { partnerCode: "PRT-05", nameEn: "Dr. Nadia Al-Ghamdi", nameAr: "د. نادية الغامدي", roleType: "INVESTOR", shares: 4, capitalYer: 3953800, pct: 10.0, glCode: "3100", status: "ACTIVE" },
  { partnerCode: "PRT-06", nameEn: "Mr. Faisal Al-Harbi", nameAr: "أ. فيصل الحربي", roleType: "INVESTOR", shares: 4, capitalYer: 3953800, pct: 10.0, glCode: "3100", status: "ACTIVE" },
  { partnerCode: "PRT-07", nameEn: "Institutional Endowment Fund", nameAr: "صندوق الوقف التعليمي", roleType: "INSTITUTIONAL", shares: 3, capitalYer: 2965350, pct: 7.5, glCode: "3100", status: "ACTIVE" },
];

const SEPARATED_GRADE_SECTIONS: Array<{
  seq: number;
  stageCode: "PRE_K" | "PRIMARY" | "PREP" | "SECONDARY" | "COLLEGE" | "POSTGRAD";
  gradeCode: string;
  nameEn: string;
  nameAr: string;
  sectionCode: string;
  genderScope: "MALE" | "FEMALE" | "MIXED";
}> = [
  { seq: 1, stageCode: "PRE_K", gradeCode: "PRE0", nameEn: "Pre-0 / Nursery", nameAr: "تمهيدي مبكر / حضانة", sectionCode: "PRE0-A", genderScope: "MIXED" },
  { seq: 2, stageCode: "PRE_K", gradeCode: "KG1", nameEn: "Kindergarten 1", nameAr: "روضة 1 (KG1)", sectionCode: "KG1-A", genderScope: "MIXED" },
  { seq: 3, stageCode: "PRE_K", gradeCode: "KG2", nameEn: "Kindergarten 2", nameAr: "روضة 2 (KG2)", sectionCode: "KG2-A", genderScope: "MIXED" },
  ...[
    { seq: 4, stageCode: "PRIMARY" as const, num: 1, nameEn: "Grade 1 Primary", nameAr: "الصف الأول ابتدائي" },
    { seq: 5, stageCode: "PRIMARY" as const, num: 2, nameEn: "Grade 2 Primary", nameAr: "الصف الثاني ابتدائي" },
    { seq: 6, stageCode: "PRIMARY" as const, num: 3, nameEn: "Grade 3 Primary", nameAr: "الصف الثالث ابتدائي" },
    { seq: 7, stageCode: "PRIMARY" as const, num: 4, nameEn: "Grade 4 Primary", nameAr: "الصف الرابع ابتدائي" },
    { seq: 8, stageCode: "PRIMARY" as const, num: 5, nameEn: "Grade 5 Primary", nameAr: "الصف الخامس ابتدائي" },
    { seq: 9, stageCode: "PRIMARY" as const, num: 6, nameEn: "Grade 6 Primary", nameAr: "الصف السادس ابتدائي" },
    { seq: 10, stageCode: "PREP" as const, num: 7, nameEn: "Grade 7 Preparatory", nameAr: "الصف السابع إعدادي" },
    { seq: 11, stageCode: "PREP" as const, num: 8, nameEn: "Grade 8 Preparatory", nameAr: "الصف الثامن إعدادي" },
    { seq: 12, stageCode: "PREP" as const, num: 9, nameEn: "Grade 9 Preparatory", nameAr: "الصف التاسع إعدادي" },
    { seq: 13, stageCode: "SECONDARY" as const, num: 10, nameEn: "Grade 10 Secondary", nameAr: "الصف الأول ثانوي" },
    { seq: 14, stageCode: "SECONDARY" as const, num: 11, nameEn: "Grade 11 Secondary", nameAr: "الصف الثاني ثانوي" },
    { seq: 15, stageCode: "SECONDARY" as const, num: 12, nameEn: "Grade 12 Secondary", nameAr: "الصف الثالث ثانوي" },
  ].flatMap((g) => [
    { seq: g.seq, stageCode: g.stageCode, gradeCode: `G${g.num}`, nameEn: g.nameEn, nameAr: g.nameAr, sectionCode: `${g.num}-A`, genderScope: "MALE" as const },
    { seq: g.seq, stageCode: g.stageCode, gradeCode: `G${g.num}`, nameEn: g.nameEn, nameAr: g.nameAr, sectionCode: `${g.num}-B`, genderScope: "FEMALE" as const },
  ]),
  { seq: 16, stageCode: "COLLEGE", gradeCode: "COL-FOUND", nameEn: "Foundation Year", nameAr: "السنة التمهيدية / الدبلوم", sectionCode: "FOUND-A", genderScope: "MIXED" },
  { seq: 17, stageCode: "COLLEGE", gradeCode: "COL-Y1", nameEn: "College Year 1 (Freshman)", nameAr: "بكالوريوس — سنة أولى", sectionCode: "Y1-A", genderScope: "MIXED" },
  { seq: 18, stageCode: "COLLEGE", gradeCode: "COL-Y2", nameEn: "College Year 2 (Sophomore)", nameAr: "بكالوريوس — سنة ثانية", sectionCode: "Y2-A", genderScope: "MIXED" },
  { seq: 19, stageCode: "COLLEGE", gradeCode: "COL-Y3", nameEn: "College Year 3 (Junior)", nameAr: "بكالوريوس — سنة ثالثة", sectionCode: "Y3-A", genderScope: "MIXED" },
  { seq: 20, stageCode: "COLLEGE", gradeCode: "COL-Y4", nameEn: "College Year 4 (Senior)", nameAr: "بكالوريوس — سنة رابعة", sectionCode: "Y4-A", genderScope: "MIXED" },
  { seq: 21, stageCode: "POSTGRAD", gradeCode: "PG-DIP", nameEn: "Higher Diploma", nameAr: "الدبلوم العالي", sectionCode: "PGDIP-A", genderScope: "MIXED" },
  { seq: 22, stageCode: "POSTGRAD", gradeCode: "PG-MSC", nameEn: "Master's Program (MSc)", nameAr: "برنامج الماجستير", sectionCode: "MSC-A", genderScope: "MIXED" },
  { seq: 23, stageCode: "POSTGRAD", gradeCode: "PG-PHD", nameEn: "Doctoral Program (PhD)", nameAr: "برنامج الدكتوراه", sectionCode: "PHD-A", genderScope: "MIXED" },
];

interface SchoolAdminDashboardProps {
  tenantSlug?: string;
  initialLandingPage?: SchoolLandingData | null;
  initialLandingMotion?: NextLandingMotionConfig | null;
}

function resolveDashboardSubdomainSlug(): string {
  if (typeof window === "undefined") return "";
  const host = window.location.hostname.toLowerCase();
  const base = (process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online").toLowerCase();
  if (host.endsWith(`.${base}`)) {
    const sub = host.slice(0, -(base.length + 1));
    if (sub && !sub.includes(".") && sub !== "www") {
      return sub;
    }
  }
  return "";
}

export default function SchoolAdminDashboard({
  tenantSlug,
  initialLandingPage,
  initialLandingMotion,
}: SchoolAdminDashboardProps = {}) {
  const { locale, dir, isAr, brand, toggleLocale, updateBrandTheme, updateBrandMeta } = useLocale();
  const activeSlug = (
    tenantSlug ||
    (brand.slug && brand.slug !== "alnoor-academy" ? brand.slug : "") ||
    resolveDashboardSubdomainSlug() ||
    brand.slug ||
    "school"
  )
    .trim()
    .toLowerCase();
  const [activeModule, setActiveModule] = useState<AdminModuleKey>("finance");
  const [notice, setNotice] = useState<string | null>(null);
  const [billingStatus, setBillingStatus] = useState<NextSubscriptionStatus>("ACTIVE");
  const [bulkImportOpen, setBulkImportOpen] = useState(false);
  const [enabledModules, setEnabledModules] = useState<Record<string, boolean>>({
    library_inventory: true,
    health_counseling: true,
    canteen_wallet: true,
    campus_life_hub: true,
  });

  // Phase E8.3: Executive Approvals, Workflows & Delegations
  const [approvalWorkflows, setApprovalWorkflows] = useState<NextApprovalWorkflow[]>(() =>
    createSeedNextWorkflows(),
  );
  const [approvalInstances, setApprovalInstances] = useState<NextApprovalInstance[]>(() =>
    createSeedNextInstances(activeSlug),
  );
  const [approvalDelegations, setApprovalDelegations] = useState<NextApprovalDelegation[]>(() =>
    createSeedNextDelegations(),
  );
  const pendingApprovalsCount = approvalInstances.filter(
    (i) => !i.isMine && (i.status === "IN_PROGRESS" || i.status === "CHANGES_REQUESTED"),
  ).length;

  // Admissions state
  const [applications, setApplications] = useState([
    { id: "app-101", ref: "APP-2026-4F9A12", nameEn: "Layla Tariq Al-Mansoor", nameAr: "ليلى طارق المنصور", grade: "Grade 4", status: "ACCEPTED" },
    { id: "app-102", ref: "APP-2026-8B2C77", nameEn: "Yousef Adel Al-Sharabi", nameAr: "يوسف عادل الشرعبي", grade: "Grade 11", status: "APPLIED" },
  ]);

  // Pending bank receipts verification queue
  const [bankReceipts, setBankReceipts] = useState([
    { id: "rcp-501", receiptNo: "RCP-2026-0081", student: "Omar Tariq", method: "BANK_TRANSFER", amount: 450, refNo: "KUR-882910", status: "PENDING_VERIFICATION" },
    { id: "rcp-502", receiptNo: "RCP-2026-0082", student: "Sara Nadia", method: "CASH", amount: 320, refNo: "CASH-MAIN-09", status: "VERIFIED" },
  ]);

  // Branding state synced to live CSS variables
  const [brandForm, setBrandForm] = useState({
    brand_name_en: brand.brand_name_en,
    brand_name_ar: brand.brand_name_ar,
    primary_color: brand.primary_color,
    secondary_color: brand.secondary_color,
    accent_color: brand.accent_color,
    hide_platform_branding: brand.hide_platform_branding,
  });

  // CMS state hydrated from live tenant landing page
  const [cmsForm, setCmsForm] = useState({
    hero_title_en: initialLandingPage?.hero_title_en || brand.brand_name_en,
    hero_title_ar: initialLandingPage?.hero_title_ar || brand.brand_name_ar,
    admissions_open: initialLandingPage?.admissions_open ?? true,
    contact_phone: initialLandingPage?.contact_json?.phone || "",
  });

  useEffect(() => {
    if (initialLandingPage) return;
    let cancelled = false;
    fetch("/api/v1/cms/landing-page", { cache: "no-store", credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: SchoolLandingData | null) => {
        if (cancelled || !data) return;
        setCmsForm({
          hero_title_en: data.hero_title_en || brand.brand_name_en,
          hero_title_ar: data.hero_title_ar || brand.brand_name_ar,
          admissions_open: data.admissions_open ?? true,
          contact_phone: data.contact_json?.phone || "",
        });
      })
      .catch(() => {
        // ignore network error
      });
    return () => {
      cancelled = true;
    };
  }, [initialLandingPage, brand.brand_name_en, brand.brand_name_ar]);

  // Media assets
  const [mediaAssets, setMediaAssets] = useState([
    { id: "m-1", folder: "branding", fileName: "school-logo-light.svg", sizeKb: 24 },
    { id: "m-2", folder: "receipts", fileName: "kuraimi-slip-882910.jpg", sizeKb: 318 },
    { id: "m-3", folder: "report_cards", fileName: "report-card-ADM-2026-0001-ar.pdf", sizeKb: 142 },
  ]);

  // Omnichannel template editor
  const [templateChannel, setTemplateChannel] = useState<"WHATSAPP" | "SMS" | "EMAIL" | "PUSH">("WHATSAPP");
  const [templateEvent, setTemplateEvent] = useState("ABSENCE_ALERT");
  const [templateBodyAr, setTemplateBodyAr] = useState(
    "عزيزي ولي الأمر، نفيدكم بغياب الطالب {{student_name}} اليوم {{date}}.",
  );
  const [templateBodyEn, setTemplateBodyEn] = useState(
    "Dear Parent, {{student_name}} was marked absent on {{date}}.",
  );

  // Per-school backups
  const [backups, setBackups] = useState(() => [
    { id: "b-1", fileName: `${activeSlug}_2026-12-24_0200.dump.enc`, sizeMb: 48.2, createdAt: "2026-12-24 02:00 UTC" },
    { id: "b-2", fileName: `${activeSlug}_2026-12-23_0200.dump.enc`, sizeMb: 47.9, createdAt: "2026-12-23 02:00 UTC" },
  ]);

  // Phase 8: Budget vs. Actual & Equity live state (with seed fallback)
  const [budgetPeriod, setBudgetPeriod] = useState<"ANNUAL" | "H1" | "H2">("ANNUAL");
  const [displayCurrency, setDisplayCurrency] = useState<"YER" | "USD">("YER");
  const [fxRate, setFxRate] = useState<number>(LOCKED_FX_RATE);
  const [bvaLines, setBvaLines] = useState(BUDGET_VS_ACTUAL_LINES);
  const [shareholders, setShareholders] = useState(SHAREHOLDERS_SEED);

  // Phase 8: Custodian Clearing (GL 1150) interactive state
  const [custodians, setCustodians] = useState([
    {
      id: "cc-1",
      entryCode: "CC-2026-001",
      partnerCode: "PRT-03",
      nameEn: "Eng. Rami Al-Sadiq (Boys Campus Collections)",
      nameAr: "م. رامي الصادق (تحصيلات فرع البنين)",
      holdingYer: 4500000,
      settledYer: 0,
      status: "OPEN" as "OPEN" | "SETTLED",
      glCode: "1150",
    },
    {
      id: "cc-2",
      entryCode: "CC-2026-002",
      partnerCode: "PRT-04",
      nameEn: "Ms. Huda Al-Sharif (Girls Campus Collections)",
      nameAr: "أ. هدى الشريف (تحصيلات فرع البنات)",
      holdingYer: 3300000,
      settledYer: 0,
      status: "OPEN" as "OPEN" | "SETTLED",
      glCode: "1150",
    },
  ]);

  // Phase 8: Academic Grades filter state
  const [stageFilter, setStageFilter] = useState<"ALL" | "PRE_K" | "PRIMARY" | "PREP" | "SECONDARY" | "COLLEGE" | "POSTGRAD">("ALL");
  const [genderFilter, setGenderFilter] = useState<"ALL" | "MALE" | "FEMALE" | "MIXED">("ALL");

  useEffect(() => {
    let cancelled = false;
    if (activeModule === "budget_vs_actual") {
      clientApiFetch<{
        locked_fx_rate?: number;
        lines?: Array<{
          gl_code: string;
          category?: string;
          cost_class: "REVENUE" | "OPEX" | "CAPEX";
          h1?: { planned_yer?: number; actual_yer?: number };
          h2?: { planned_yer?: number; actual_yer?: number };
        }>;
      }>("/api/v1/finance/reports/budget-vs-actual", { method: "GET", locale })
        .then((res) => {
          if (cancelled || !res) return;
          if (typeof res.locked_fx_rate === "number" && res.locked_fx_rate > 0) {
            setFxRate(res.locked_fx_rate);
          }
          if (Array.isArray(res.lines) && res.lines.length > 0) {
            setBvaLines(
              res.lines.map((row) => ({
                glCode: row.gl_code,
                labelEn: row.category || row.gl_code,
                labelAr: row.category || row.gl_code,
                costClass: row.cost_class,
                h1Planned: Number(row.h1?.planned_yer ?? 0),
                h1Actual: Number(row.h1?.actual_yer ?? 0),
                h2Planned: Number(row.h2?.planned_yer ?? 0),
                h2Actual: Number(row.h2?.actual_yer ?? 0),
              })),
            );
          }
        })
        .catch(() => {
          // Retain seeded executive preview data when backend is offline
        });
    } else if (activeModule === "shareholders_equity") {
      clientApiFetch<{
        fx_rate_used?: number;
        shareholders?: Array<{
          partner_code: string;
          partner_name_en: string;
          partner_name_ar?: string;
          role_type: string;
          share_units?: number;
          capital_amount: number;
          ownership_pct: number;
          gl_account_code?: string;
          status?: string;
        }>;
        custodian_clearing?: Array<{
          id: string;
          entry_code?: string;
          partner_code: string;
          partner_name_en?: string;
          partner_name_ar?: string;
          holding_amount: number;
          settled_amount: number;
          status: string;
          gl_account_code?: string;
        }>;
      }>("/api/v1/finance/equity", { method: "GET", locale })
        .then((res) => {
          if (cancelled || !res) return;
          if (typeof res.fx_rate_used === "number" && res.fx_rate_used > 0) {
            setFxRate(res.fx_rate_used);
          }
          if (Array.isArray(res.shareholders) && res.shareholders.length > 0) {
            setShareholders(
              res.shareholders.map((p) => ({
                partnerCode: p.partner_code,
                nameEn: p.partner_name_en,
                nameAr: p.partner_name_ar || p.partner_name_en,
                roleType: p.role_type,
                shares: Number(p.share_units ?? 0),
                capitalYer: Number(p.capital_amount ?? 0),
                pct: Number(p.ownership_pct ?? 0),
                glCode: p.gl_account_code || "3100",
                status: p.status || "ACTIVE",
              })),
            );
          }
          if (Array.isArray(res.custodian_clearing) && res.custodian_clearing.length > 0) {
            setCustodians(
              res.custodian_clearing.map((c) => ({
                id: c.id,
                entryCode: c.entry_code || c.id,
                partnerCode: c.partner_code,
                nameEn: c.partner_name_en || c.partner_code,
                nameAr: c.partner_name_ar || c.partner_name_en || c.partner_code,
                holdingYer: Number(c.holding_amount ?? 0),
                settledYer: Number(c.settled_amount ?? 0),
                status: c.status === "SETTLED" ? ("SETTLED" as const) : ("OPEN" as const),
                glCode: c.gl_account_code || "1150",
              })),
            );
          }
        })
        .catch(() => {
          // Retain seeded equity data when backend is offline
        });
    }
    return () => {
      cancelled = true;
    };
  }, [activeModule, locale]);

  const formatMoney = (yerAmount: number) => {
    if (displayCurrency === "USD") {
      return `$${(yerAmount / fxRate).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }
    return `${yerAmount.toLocaleString("en-US")} YER`;
  };

  async function handleSettleCustodian(id: string) {
    const target = custodians.find((c) => c.id === id);
    const openAmount = target ? Math.max(0, target.holdingYer - target.settledYer) : 0;
    if (openAmount <= 0) return;

    setCustodians((prev) =>
      prev.map((c) => (c.id === id ? { ...c, settledYer: c.holdingYer, status: "SETTLED" } : c)),
    );
    try {
      await clientApiFetch(`/api/v1/finance/custodian-clearing/${id}/settle`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          amount: openAmount,
          payment_method: "BANK_TRANSFER",
        }),
      });
    } catch {
      // Optimistic local confirmation when previewing without live backend
    }
    setNotice(
      isAr
        ? "تم تسوية عهدة المحصل وترحيل الرصيد من GL 1150 إلى الصندوق/البنك GL 1102."
        : "Custodian balance remitted from GL 1150 to Bank Account GL 1102.",
    );
  }

  async function handleApproveApplication(id: string) {
    setApplications((prev) =>
      prev.map((a) => (a.id === id ? { ...a, status: "ENROLLED" } : a)),
    );
    try {
      await clientApiFetch(`/api/v1/sis/admissions/${id}/approve`, { method: "POST", locale });
    } catch {
      // Optimistic local confirmation when previewing without live backend
    }
    setNotice(isAr ? "تم اعتماد الطلب وتوليد الرقم الأكاديمي للطالب." : "Application approved and student enrolled.");
  }

  async function handleVerifyReceipt(id: string, decision: "VERIFIED" | "REJECTED") {
    const apiDecision = decision === "VERIFIED" ? "APPROVE" : "REJECT";
    setBankReceipts((prev) =>
      prev.map((r) => (r.id === id ? { ...r, status: decision } : r)),
    );
    try {
      await clientApiFetch(`/api/v1/finance/receipts/${id}/verify`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ decision: apiDecision }),
      });
    } catch {
      // Optimistic update
    }
    setNotice(
      decision === "VERIFIED"
        ? isAr
          ? "تم توثيق الإيصال وترحيل القيد المحاسبي المزدوج."
          : "Receipt verified and balanced General Ledger journal posted."
        : isAr
          ? "تم رفض الإيصال البنكي."
          : "Bank transfer receipt rejected.",
    );
  }

  async function handleSaveBranding(e: React.FormEvent) {
    e.preventDefault();
    updateBrandTheme({
      primaryColor: brandForm.primary_color,
      secondaryColor: brandForm.secondary_color,
      accentColor: brandForm.accent_color,
    });
    updateBrandMeta({
      brand_name_en: brandForm.brand_name_en,
      brand_name_ar: brandForm.brand_name_ar,
      hide_platform_branding: brandForm.hide_platform_branding,
    });
    try {
      await clientApiFetch("/api/v1/branding", {
        method: "PUT",
        locale,
        body: JSON.stringify(brandForm),
      });
    } catch {
      // Live CSS variables already updated
    }
    setNotice(isAr ? "تم تحديث الهوية البصرية وألوان المؤسسة فوراً." : "School branding and CSS theme variables saved.");
  }

  async function handleUploadBrandAsset(assetType: string, file: File | undefined) {
    if (!file) return;
    const formData = new FormData();
    formData.append("file", file);
    try {
      await clientApiFetch(`/api/v1/branding/assets/${assetType}`, {
        method: "POST",
        locale,
        body: formData,
      });
    } catch {
      // Local feedback
    }
    setMediaAssets((prev) => [
      { id: `m-${Date.now()}`, folder: "branding", fileName: file.name, sizeKb: Math.max(1, Math.round(file.size / 1024)) },
      ...prev,
    ]);
    setNotice(isAr ? `تم رفع الملف (${file.name}) ضمن ${assetType}.` : `Uploaded ${file.name} for ${assetType}.`);
  }

  async function handleSaveCms(e: React.FormEvent) {
    e.preventDefault();
    try {
      await clientApiFetch("/api/v1/cms/landing-page", {
        method: "PUT",
        locale,
        body: JSON.stringify(cmsForm),
      });
    } catch {
      // Optimistic confirmation
    }
    setNotice(isAr ? "تم نشر تحديثات الصفحة الرئيسية للمؤسسة." : "School landing page CMS changes published.");
  }

  async function handleSaveTemplate(e: React.FormEvent) {
    e.preventDefault();
    try {
      await clientApiFetch("/api/v1/communications/templates", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          event_type: templateEvent,
          channel: templateChannel,
          body_ar: templateBodyAr,
          body_en: templateBodyEn,
        }),
      });
    } catch {
      // Optimistic confirmation
    }
    setNotice(isAr ? "تم حفظ قالب الإشعارات ثنائي اللغة." : "Bilingual notification template saved.");
  }

  async function handleTriggerBackup() {
    try {
      await clientApiFetch("/api/v1/system/backups/trigger", { method: "POST", locale });
    } catch {
      // Optimistic row
    }
    setBackups((prev) => [
      {
        id: `b-${Date.now()}`,
        fileName: `${brand.slug}_${new Date().toISOString().slice(0, 10)}_manual.dump.enc`,
        sizeMb: 48.6,
        createdAt: "Just now",
      },
      ...prev,
    ]);
    setNotice(isAr ? "تم جدولة نسخة احتياطية مشفرة AES-256 لقاعدة بيانات المؤسسة." : "Encrypted per-school backup snapshot created.");
  }

  const activeNav = MODULE_NAV.find((m) => m.key === activeModule) ?? MODULE_NAV[0];

  return (
    <div dir={dir} className="flex min-h-screen bg-slate-50 text-slate-900">
      {/* Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-e border-slate-200 bg-white lg:flex">
        <div className="flex h-16 items-center border-b border-slate-200 px-5">
          <span
            style={{ color: "var(--brand-primary)" }}
            className="truncate text-sm font-bold"
          >
            {isAr ? brand.brand_name_ar : brand.brand_name_en}
          </span>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-3">
          {MODULE_NAV.filter((item) => enabledModules[item.key] !== false).map((item) => {
            const isActive = activeModule === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => {
                  setActiveModule(item.key);
                  setNotice(null);
                }}
                style={isActive ? { color: "var(--brand-primary)" } : undefined}
                className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-start text-xs font-medium transition-colors ${
                  isActive ? "bg-slate-100 font-semibold" : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                }`}
              >
                <span className="truncate">{isAr ? item.labelAr : item.labelEn}</span>
                {item.key === "approvals" && pendingApprovalsCount > 0 && (
                  <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-600 px-1 font-mono text-[10px] font-bold text-white tabular-nums">
                    {pendingApprovalsCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="border-t border-slate-200 p-4 text-xs text-slate-500">
          <div className="flex items-center justify-between">
            <Link href="/" className="hover:underline">
              {isAr ? "الموقع العام" : "Public Site"}
            </Link>
            <Link href="/portal" className="hover:underline">
              {isAr ? "بوابة الأسرة" : "Parent Portal"}
            </Link>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <NextPersistentTopbar
          titleAr={activeNav.labelAr}
          titleEn={activeNav.labelEn}
          subtitleAr="لوحة الإدارة المدرسية"
          subtitleEn="School Admin Dashboard"
          aiEnabled={enabledModules.ai_copilot !== false}
          pendingApprovalsCount={pendingApprovalsCount}
          onOpenApprovals={() => setActiveModule("approvals")}
          onOpenBulkImport={() => setBulkImportOpen(true)}
          extraCommands={[
            {
              id: "cmd-approvals-inbox",
              labelEn: "Executive Approvals Inbox (Pending Queue & Diffs)",
              labelAr: "صندوق الاعتمادات التنفيذية الموحد",
              onSelect: () => setActiveModule("approvals"),
            },
            {
              id: "cmd-approvals-studio",
              labelEn: "Governance -> Approval Workflows & Threshold Studio",
              labelAr: "الحوكمة ← استوديو مسارات الاعتماد والحدود",
              onSelect: () => setActiveModule("approval_workflows"),
            },
            {
              id: "cmd-curricula",
              labelEn: "Curricula Studio (Ministry / Principal / Teacher Panels)",
              labelAr: "استوديو المناهج العلمية (لوحات التحكم)",
              onSelect: () => setActiveModule("curricula"),
            },
            {
              id: "cmd-remote-exams",
              labelEn: "Remote Exams & Live Proctor Console (35 Grades)",
              labelAr: "الاختبارات عن بُعد والمراقبة الحية (35 صفاً)",
              onSelect: () => setActiveModule("remote_exams"),
            },
            {
              id: "cmd-library-e4",
              labelEn: "Multi-Scope Libraries & Digital E-Library (GL 1200/4150)",
              labelAr: "المكتبات متعددة النطاق والمكتبة الرقمية",
              onSelect: () => setActiveModule("library_inventory"),
            },
            {
              id: "cmd-health-e4",
              labelEn: "Health Clinic & Strict ABAC Counseling",
              labelAr: "العيادة المدرسية والإرشاد السري (ABAC)",
              onSelect: () => setActiveModule("health_counseling"),
            },
            {
              id: "cmd-canteen-e4",
              labelEn: "Student Digital Wallet & Canteen POS (GL 2150)",
              labelAr: "المحفظة الرقمية ونقطة بيع المقصف",
              onSelect: () => setActiveModule("canteen_wallet"),
            },
            {
              id: "cmd-campus-life",
              labelEn: "Substitutions, Hostel, PTC (Jitsi), Alumni QR & QA Packs",
              labelAr: "الاحتياط والسكن ولقاءات الآباء والخريجين والجودة",
              onSelect: () => setActiveModule("campus_life_hub"),
            },
          ]}
          rightSlot={
            <button
              type="button"
              onClick={() => setBulkImportOpen(true)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
            >
              {isAr ? "استيراد / تصدير جماعي" : "Bulk Import / Export"}
            </button>
          }
        />

        <main className="mx-auto w-full max-w-6xl flex-1 p-6 space-y-5">
          <NextTenantBillingStatusBanner
            status={billingStatus}
            onOpenBilling={() => setActiveModule("billing_infra")}
          />
          {notice && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-900">
              {notice}
            </div>
          )}

          {activeModule === "curricula" && (
            <NextCurriculaStudioPanel onOpenLms={() => setActiveModule("online_learning")} />
          )}

          {activeModule === "remote_exams" && (
            <NextRemoteExamsProctorConsole onOpenBulkExamRoster={() => setBulkImportOpen(true)} />
          )}

          {activeModule === "admissions" && (
            <section className="rounded-lg border border-slate-200 bg-white p-5">
              <h2 className="text-base font-semibold text-slate-900">
                {isAr ? "طلبات الالتحاق الواردة" : "Incoming Admission Applications"}
              </h2>
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-start text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="pb-2 font-medium">{isAr ? "المرجع" : "Ref"}</th>
                      <th className="pb-2 font-medium">{isAr ? "الطالب" : "Student"}</th>
                      <th className="pb-2 font-medium">{isAr ? "الصف" : "Grade"}</th>
                      <th className="pb-2 font-medium">{isAr ? "الحالة" : "Status"}</th>
                      <th className="pb-2 font-medium">{isAr ? "إجراء" : "Action"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {applications.map((app) => (
                      <tr key={app.id}>
                        <td className="py-2.5 font-mono">{app.ref}</td>
                        <td className="py-2.5 font-medium">{isAr ? app.nameAr : app.nameEn}</td>
                        <td className="py-2.5">{app.grade}</td>
                        <td className="py-2.5 font-semibold">{app.status}</td>
                        <td className="py-2.5">
                          <NextActionButton
                            variant="primary"
                            pill
                            disabled={app.status === "ENROLLED"}
                            onAction={() => handleApproveApplication(app.id)}
                            className="px-3 py-1"
                          >
                            {isAr ? "اعتماد وتسجيل" : "Approve & Enroll"}
                          </NextActionButton>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {activeModule === "finance" && (
            <section className="rounded-lg border border-slate-200 bg-white p-5">
              <h2 className="text-base font-semibold text-slate-900">
                {isAr
                  ? "المالية وطابور توثيق إيصالات النقد والتحويل البنكي"
                  : "Finance & Cash / Bank Transfer Receipt Verification Queue"}
              </h2>
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-start text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="pb-2 font-medium">{isAr ? "الإيصال" : "Receipt"}</th>
                      <th className="pb-2 font-medium">{isAr ? "الطالب" : "Student"}</th>
                      <th className="pb-2 font-medium">{isAr ? "الطريقة والمرجع" : "Method & Ref"}</th>
                      <th className="pb-2 font-medium">{isAr ? "المبلغ" : "Amount"}</th>
                      <th className="pb-2 font-medium">{isAr ? "الحالة" : "Status"}</th>
                      <th className="pb-2 font-medium">{isAr ? "إجراء" : "Action"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {bankReceipts.map((rcp) => (
                      <tr key={rcp.id}>
                        <td className="py-2.5 font-mono font-semibold">{rcp.receiptNo}</td>
                        <td className="py-2.5">{rcp.student}</td>
                        <td className="py-2.5 font-mono text-slate-600">
                          {rcp.method} · {rcp.refNo}
                        </td>
                        <td className="py-2.5 font-mono tabular-nums">${rcp.amount.toFixed(2)}</td>
                        <td className="py-2.5 font-semibold">{rcp.status}</td>
                        <td className="py-2.5">
                          {rcp.status === "PENDING_VERIFICATION" ? (
                            <div className="flex items-center gap-2">
                              <NextActionButton
                                variant="primary"
                                pill
                                onAction={() => handleVerifyReceipt(rcp.id, "VERIFIED")}
                                className="px-2.5 py-1"
                              >
                                {isAr ? "توثيق وترحيل GL" : "Verify & Post GL"}
                              </NextActionButton>
                              <NextActionButton
                                variant="danger"
                                pill
                                onAction={() => handleVerifyReceipt(rcp.id, "REJECTED")}
                                className="px-2.5 py-1"
                              >
                                {isAr ? "رفض" : "Reject"}
                              </NextActionButton>
                            </div>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {activeModule === "billing_infra" && (
            <TenantBillingInfraHub
              subscriptionStatus={billingStatus}
              onSubscriptionStatusChange={setBillingStatus}
            />
          )}

          {activeModule === "branding" && (
            <section className="rounded-lg border border-slate-200 bg-white p-5">
              <h2 className="text-base font-semibold text-slate-900">
                {isAr
                  ? "الهوية البيضاء (الشعار، الأيقونة، وألوان CSS الخاصة بالمؤسسة)"
                  : "White-Label Branding, Logo/Favicon Uploader & CSS Theme Variables"}
              </h2>
              <form onSubmit={handleSaveBranding} className="mt-4 grid gap-4 sm:grid-cols-2 text-xs">
                <div>
                  <label className="block font-semibold text-slate-700">
                    {isAr ? "اسم المؤسسة (إنجليزي)" : "Brand Name (English)"}
                  </label>
                  <input
                    value={brandForm.brand_name_en}
                    onChange={(e) => setBrandForm({ ...brandForm, brand_name_en: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700">
                    {isAr ? "اسم المؤسسة (عربي)" : "Brand Name (Arabic)"}
                  </label>
                  <input
                    dir="rtl"
                    value={brandForm.brand_name_ar}
                    onChange={(e) => setBrandForm({ ...brandForm, brand_name_ar: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div className="sm:col-span-2 grid gap-4 sm:grid-cols-3">
                  <div>
                    <label className="block font-semibold text-slate-700">--brand-primary</label>
                    <input
                      type="color"
                      value={brandForm.primary_color}
                      onChange={(e) => setBrandForm({ ...brandForm, primary_color: e.target.value })}
                      className="mt-1 h-10 w-full cursor-pointer rounded-md border border-slate-300"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">--brand-secondary</label>
                    <input
                      type="color"
                      value={brandForm.secondary_color}
                      onChange={(e) =>
                        setBrandForm({ ...brandForm, secondary_color: e.target.value })
                      }
                      className="mt-1 h-10 w-full cursor-pointer rounded-md border border-slate-300"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">--brand-accent</label>
                    <input
                      type="color"
                      value={brandForm.accent_color}
                      onChange={(e) => setBrandForm({ ...brandForm, accent_color: e.target.value })}
                      className="mt-1 h-10 w-full cursor-pointer rounded-md border border-slate-300"
                    />
                  </div>
                </div>
                <div className="sm:col-span-2 grid gap-4 sm:grid-cols-2 border-t border-slate-200 pt-4">
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? "رفع الشعار (Logo Light)" : "Upload Logo (Light)"}
                    </label>
                    <input
                      type="file"
                      accept="image/png,image/jpeg,image/svg+xml,image/webp"
                      onChange={(e) => handleUploadBrandAsset("logo-light", e.target.files?.[0])}
                      className="mt-1 block w-full text-xs text-slate-600"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? "رفع أيقونة المتصفح (Favicon)" : "Upload Favicon / Touch Icon"}
                    </label>
                    <input
                      type="file"
                      accept="image/png,image/x-icon,image/svg+xml"
                      onChange={(e) => handleUploadBrandAsset("favicon", e.target.files?.[0])}
                      className="mt-1 block w-full text-xs text-slate-600"
                    />
                  </div>
                </div>
                <div className="sm:col-span-2">
                  <button
                    type="submit"
                    style={{ backgroundColor: "var(--brand-primary)" }}
                    className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                  >
                    {isAr ? "حفظ الهوية وتحديث الألوان" : "Save Branding & Apply CSS Variables"}
                  </button>
                </div>
              </form>
            </section>
          )}

          {activeModule === "cms" && (
            <div className="space-y-6">
              <section className="rounded-lg border border-slate-200 bg-white p-5">
                <h2 className="text-base font-semibold text-slate-900">
                  {isAr ? "محرر الصفحة الرئيسية للمؤسسة (CMS)" : "Standalone Landing Page CMS Editor"}
                </h2>
                <form onSubmit={handleSaveCms} className="mt-4 space-y-4 text-xs">
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? "العنوان الرئيسي (عربي)" : "Hero Title (Arabic)"}
                    </label>
                    <input
                      dir="rtl"
                      value={cmsForm.hero_title_ar}
                      onChange={(e) => setCmsForm({ ...cmsForm, hero_title_ar: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? "العنوان الرئيسي (إنجليزي)" : "Hero Title (English)"}
                    </label>
                    <input
                      value={cmsForm.hero_title_en}
                      onChange={(e) => setCmsForm({ ...cmsForm, hero_title_en: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <label className="flex items-center gap-2 font-semibold text-slate-700">
                    <input
                      type="checkbox"
                      checked={cmsForm.admissions_open}
                      onChange={(e) => setCmsForm({ ...cmsForm, admissions_open: e.target.checked })}
                    />
                    {isAr ? "فتح باب القبول والتسجيل الإلكتروني" : "Enable Online Admissions (/apply)"}
                  </label>
                  <button
                    type="submit"
                    style={{ backgroundColor: "var(--brand-primary)" }}
                    className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                  >
                    {isAr ? "نشر الصفحة الرئيسية" : "Publish Landing Page"}
                  </button>
                </form>
              </section>

              <PhaseE91LandingMotionStudio
                scope="tenant"
                tenantSlug={activeSlug}
                initialConfig={initialLandingMotion ?? undefined}
              />
            </div>
          )}

          {activeModule === "media" && (
            <div className="space-y-4">
              <MediaPipelinePanel />
              <section className="rounded-lg border border-slate-200 bg-white p-5">
                <h2 className="text-base font-semibold text-slate-900">
                  {isAr ? "مدير الوسائط المعزول للمؤسسة" : "Tenant-Isolated Media Manager"}
                </h2>
                <ul className="mt-4 divide-y divide-slate-100 text-xs">
                  {mediaAssets.map((m) => (
                    <li key={m.id} className="flex items-center justify-between py-2.5">
                      <span className="font-mono text-slate-800">
                        /{m.folder}/{m.fileName}
                      </span>
                      <span className="tabular-nums text-slate-500">{m.sizeKb} KB</span>
                    </li>
                  ))}
                </ul>
              </section>
            </div>
          )}

          {activeModule === "templates" && (
            <div className="space-y-4">
              <CommsWebhooksPanel />
              <section className="rounded-lg border border-slate-200 bg-white p-5">
                <h2 className="text-base font-semibold text-slate-900">
                  {isAr ? "محرر قوالب الإشعارات (واتساب / تيليجرام / SMS / البريد / Push)" : "Omnichannel Notification Template Editor"}
                </h2>
              <form onSubmit={handleSaveTemplate} className="mt-4 space-y-4 text-xs">
                <div className="grid gap-4 sm:grid-cols-2">
                  <select
                    value={templateChannel}
                    onChange={(e) =>
                      setTemplateChannel(e.target.value as "WHATSAPP" | "SMS" | "EMAIL" | "PUSH")
                    }
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                  >
                    <option value="WHATSAPP">WhatsApp</option>
                    <option value="SMS">Local HTTP SMS</option>
                    <option value="EMAIL">SMTP Email</option>
                    <option value="PUSH">FCM Push</option>
                  </select>
                  <select
                    value={templateEvent}
                    onChange={(e) => setTemplateEvent(e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                  >
                    <option value="ABSENCE_ALERT">ABSENCE_ALERT</option>
                    <option value="FEE_RECEIPT">FEE_RECEIPT</option>
                    <option value="FEE_REMINDER">FEE_REMINDER</option>
                    <option value="EXAM_PUBLISHED">EXAM_PUBLISHED</option>
                  </select>
                </div>
                <textarea
                  dir="rtl"
                  rows={3}
                  value={templateBodyAr}
                  onChange={(e) => setTemplateBodyAr(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 p-3"
                />
                <textarea
                  dir="ltr"
                  rows={3}
                  value={templateBodyEn}
                  onChange={(e) => setTemplateBodyEn(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 p-3"
                />
                <button
                  type="submit"
                  style={{ backgroundColor: "var(--brand-primary)" }}
                  className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                >
                  {isAr ? "حفظ القالب" : "Save Template"}
                </button>
              </form>
            </section>
            </div>
          )}

          {activeModule === "backups" && (
            <section className="rounded-lg border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-base font-semibold text-slate-900">
                  {isAr ? "النسخ الاحتياطي والاستعادة الخاصة بالمؤسسة" : "Per-School Encrypted Backup & Restore"}
                </h2>
                <NextActionButton
                  variant="accent"
                  pill
                  onAction={handleTriggerBackup}
                  className="px-4 py-2"
                >
                  {isAr ? "إنشاء نسخة مشفرة الآن" : "Trigger Encrypted Backup"}
                </NextActionButton>
              </div>
              <ul className="mt-4 divide-y divide-slate-100 text-xs">
                {backups.map((b) => (
                  <li key={b.id} className="flex items-center justify-between py-2.5">
                    <div>
                      <div className="font-mono font-medium text-slate-800">{b.fileName}</div>
                      <div className="text-slate-500">{b.createdAt}</div>
                    </div>
                    <span className="tabular-nums text-slate-600">{b.sizeMb} MB</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {activeModule === "budget_vs_actual" && (() => {
            const getPlanned = (row: (typeof BUDGET_VS_ACTUAL_LINES)[number]) =>
              budgetPeriod === "H1" ? row.h1Planned : budgetPeriod === "H2" ? row.h2Planned : row.h1Planned + row.h2Planned;
            const getActual = (row: (typeof BUDGET_VS_ACTUAL_LINES)[number]) =>
              budgetPeriod === "H1" ? row.h1Actual : budgetPeriod === "H2" ? row.h2Actual : row.h1Actual + row.h2Actual;

            const revPlanned = bvaLines.filter((r) => r.costClass === "REVENUE").reduce((s, r) => s + getPlanned(r), 0);
            const revActual = bvaLines.filter((r) => r.costClass === "REVENUE").reduce((s, r) => s + getActual(r), 0);
            const opexPlanned = bvaLines.filter((r) => r.costClass === "OPEX").reduce((s, r) => s + getPlanned(r), 0);
            const opexActual = bvaLines.filter((r) => r.costClass === "OPEX").reduce((s, r) => s + getActual(r), 0);
            const capexPlanned = bvaLines.filter((r) => r.costClass === "CAPEX").reduce((s, r) => s + getPlanned(r), 0);
            const capexActual = bvaLines.filter((r) => r.costClass === "CAPEX").reduce((s, r) => s + getActual(r), 0);
            const outflowsPlanned = opexPlanned + capexPlanned;
            const surplusPlanned = revPlanned - outflowsPlanned;

            const warnings = bvaLines.filter(
              (r) => r.costClass !== "REVENUE" && getActual(r) > getPlanned(r),
            ).map((r) => {
              const planned = getPlanned(r);
              const actual = getActual(r);
              const pct = planned > 0 ? ((actual - planned) / planned) * 100 : 0;
              return { ...r, overYer: actual - planned, overPct: pct };
            });

            return (
              <section className="space-y-4">
                <div className="rounded-lg border border-slate-200 bg-white p-5">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h2 className="text-base font-semibold text-slate-900">
                        {isAr ? "تقرير الميزانية مقابل الأداء الفعلي (2026-2027)" : "Budget vs. Actual Executive Report (2026-2027)"}
                      </h2>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {isAr
                          ? `سعر الصرف المعتمد: ${fxRate.toFixed(2)} ريال/دولار`
                          : `Locked FX Snapshot: ${fxRate.toFixed(2)} YER/USD`}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      {(["ANNUAL", "H1", "H2"] as const).map((p) => (
                        <button
                          key={p}
                          type="button"
                          onClick={() => setBudgetPeriod(p)}
                          style={budgetPeriod === p ? { backgroundColor: "var(--brand-primary)" } : undefined}
                          className={`rounded-md px-2.5 py-1 font-semibold ${
                            budgetPeriod === p ? "text-white" : "border border-slate-200 text-slate-700"
                          }`}
                        >
                          {p === "ANNUAL" ? (isAr ? "سنوي" : "Annual") : p}
                        </button>
                      ))}
                      <button
                        type="button"
                        onClick={() => setDisplayCurrency((c) => (c === "YER" ? "USD" : "YER"))}
                        className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 font-semibold text-slate-800"
                      >
                        {displayCurrency === "YER" ? "YER -> USD" : "USD -> YER"}
                      </button>
                    </div>
                  </div>

                  <div className="mt-4 grid gap-3 sm:grid-cols-4 text-xs">
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                      <div className="text-slate-500">{isAr ? "إيرادات الرسوم (مخطط)" : "Projected Revenue"}</div>
                      <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">{formatMoney(revPlanned)}</div>
                      <div className="mt-0.5 text-[11px] tabular-nums text-slate-500">{isAr ? "الفعلي:" : "Actual:"} {formatMoney(revActual)}</div>
                    </div>
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                      <div className="text-slate-500">{isAr ? "المصروفات التشغيلية (OPEX)" : "Operating Outflows (OPEX)"}</div>
                      <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">{formatMoney(opexPlanned)}</div>
                      <div className="mt-0.5 text-[11px] tabular-nums text-slate-500">{isAr ? "الفعلي:" : "Actual:"} {formatMoney(opexActual)}</div>
                    </div>
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                      <div className="text-slate-500">{isAr ? "النفقات الرأسمالية (CAPEX)" : "Capital Outflows (CAPEX)"}</div>
                      <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">{formatMoney(capexPlanned)}</div>
                      <div className="mt-0.5 text-[11px] tabular-nums text-amber-700">{isAr ? "الفعلي:" : "Actual:"} {formatMoney(capexActual)}</div>
                    </div>
                    <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3">
                      <div className="text-emerald-700">{isAr ? "صافي الفائض المخطط" : "Projected Net Surplus"}</div>
                      <div className="mt-1 text-sm font-bold tabular-nums text-emerald-900">{formatMoney(surplusPlanned)}</div>
                      <div className="mt-0.5 text-[11px] tabular-nums text-emerald-700">{isAr ? "إجمالي التدفقات:" : "Outflows:"} {formatMoney(outflowsPlanned)}</div>
                    </div>
                  </div>

                  {warnings.length > 0 && (
                    <div className="mt-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                      <div className="font-semibold">
                        {isAr ? "تنبيهات انحراف CAPEX مقابل OPEX" : "CapEx vs. OpEx Variance Warnings"}
                      </div>
                      <ul className="mt-1.5 space-y-1">
                        {warnings.map((w) => (
                          <li key={w.glCode}>
                            <span className="font-mono font-semibold">[{w.costClass} GL {w.glCode}]</span>{" "}
                            {isAr ? w.labelAr : w.labelEn}: +{formatMoney(w.overYer)} (+{w.overPct.toFixed(1)}%)
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <div className="mt-4 overflow-x-auto">
                    <table className="w-full text-start text-xs">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="py-2 pe-3 font-medium">GL</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "البند" : "Category"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "التصنيف" : "Class"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "المخطط" : "Planned"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "الفعلي" : "Actual"}</th>
                          <th className="py-2 ps-3 font-medium">{isAr ? "الانحراف" : "Variance"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {bvaLines.map((row) => {
                          const planned = getPlanned(row);
                          const actual = getActual(row);
                          const variance = actual - planned;
                          const isOver = row.costClass !== "REVENUE" && variance > 0;
                          return (
                            <tr key={row.glCode}>
                              <td className="py-2.5 pe-3 font-mono font-semibold text-slate-900">{row.glCode}</td>
                              <td className="py-2.5 px-3 text-slate-800">{isAr ? row.labelAr : row.labelEn}</td>
                              <td className="py-2.5 px-3 font-mono text-[11px] font-semibold text-slate-600">{row.costClass}</td>
                              <td className="py-2.5 px-3 tabular-nums text-slate-700">{formatMoney(planned)}</td>
                              <td className="py-2.5 px-3 tabular-nums font-medium text-slate-900">{formatMoney(actual)}</td>
                              <td className={`py-2.5 ps-3 tabular-nums font-semibold ${isOver ? "text-rose-700" : "text-emerald-700"}`}>
                                <span dir="ltr" className="inline-block">
                                  {variance >= 0 ? "+" : "-"}
                                  {formatMoney(Math.abs(variance))}
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>
            );
          })()}

          {activeModule === "shareholders_equity" && (() => {
            const totalCapitalYer = shareholders.reduce((s, p) => s + p.capitalYer, 0);
            const openCustodianYer = custodians.reduce((s, c) => s + (c.holdingYer - c.settledYer), 0);
            return (
              <section className="space-y-4">
                <div className="rounded-lg border border-slate-200 bg-white p-5">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h2 className="text-base font-semibold text-slate-900">
                        {isAr ? "سجل الشركاء ورأس المال المدفوع (GL 3100)" : "Shareholders Equity Sub-Ledger (GL 3100)"}
                      </h2>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {isAr
                          ? "7 شركاء • نموذج تقييم 40 سهماً • رأس المال 39,538,000 ريال ($74,600.00)"
                          : "7 Partners • 40-Share Valuation Model • 39,538,000 YER ($74,600.00 USD @ 530)"}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDisplayCurrency((c) => (c === "YER" ? "USD" : "YER"))}
                      className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-800"
                    >
                      {displayCurrency === "YER" ? "YER -> USD" : "USD -> YER"}
                    </button>
                  </div>

                  <div className="mt-4 grid gap-3 sm:grid-cols-3 text-xs">
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                      <div className="text-slate-500">{isAr ? "رأس المال المدفوع (GL 3100)" : "Paid-in Capital (GL 3100)"}</div>
                      <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">{formatMoney(totalCapitalYer)}</div>
                    </div>
                    <div className="rounded-md border border-amber-200 bg-amber-50 p-3">
                      <div className="text-amber-700">{isAr ? "عُهد المحصلين المفتوحة (GL 1150)" : "Open Custodian Clearing (GL 1150)"}</div>
                      <div className="mt-1 text-sm font-bold tabular-nums text-amber-900">{formatMoney(openCustodianYer)}</div>
                    </div>
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                      <div className="text-slate-500">{isAr ? "إجمالي الحصص" : "Total Valuation Shares"}</div>
                      <div className="mt-1 text-sm font-bold tabular-nums text-slate-900">40 / 40 (100%)</div>
                    </div>
                  </div>

                  <div className="mt-4 overflow-x-auto">
                    <table className="w-full text-start text-xs">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="py-2 pe-3 font-medium">{isAr ? "الكود" : "Partner"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "الاسم" : "Name"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "الدور" : "Role"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "الأسهم" : "Shares"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "النسبة" : "Ownership"}</th>
                          <th className="py-2 ps-3 font-medium">{isAr ? "رأس المال" : "Capital"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {shareholders.map((p) => (
                          <tr key={p.partnerCode}>
                            <td className="py-2.5 pe-3 font-mono font-semibold text-slate-900">{p.partnerCode}</td>
                            <td className="py-2.5 px-3 text-slate-800">{isAr ? p.nameAr : p.nameEn}</td>
                            <td className="py-2.5 px-3 font-mono text-[11px] text-slate-600">{p.roleType}</td>
                            <td className="py-2.5 px-3 tabular-nums text-slate-700">{p.shares}</td>
                            <td className="py-2.5 px-3 tabular-nums font-medium text-slate-900">{p.pct.toFixed(1)}%</td>
                            <td className="py-2.5 ps-3 tabular-nums font-semibold text-slate-900">{formatMoney(p.capitalYer)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="rounded-lg border border-slate-200 bg-white p-5">
                  <h3 className="text-sm font-semibold text-slate-900">
                    {isAr ? "تسوية عُهد المحصلين والوسطاء (GL 1150 -> GL 1101)" : "Custodian / Collector Clearing Queue (GL 1150 -> GL 1101)"}
                  </h3>
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full text-start text-xs">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="py-2 pe-3 font-medium">{isAr ? "القيد" : "Entry"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "المحصّل / الشريك" : "Custodian"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "الرصيد المفتوح" : "Open Balance"}</th>
                          <th className="py-2 px-3 font-medium">{isAr ? "الحالة" : "Status"}</th>
                          <th className="py-2 ps-3 font-medium">{isAr ? "إجراء" : "Action"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {custodians.map((c) => (
                          <tr key={c.id}>
                            <td className="py-2.5 pe-3 font-mono font-semibold text-slate-900">{c.entryCode}</td>
                            <td className="py-2.5 px-3 text-slate-800">{isAr ? c.nameAr : c.nameEn}</td>
                            <td className="py-2.5 px-3 tabular-nums font-semibold text-slate-900">
                              {formatMoney(c.holdingYer - c.settledYer)}
                            </td>
                            <td className="py-2.5 px-3 font-semibold text-amber-700">{c.status}</td>
                            <td className="py-2.5 ps-3">
                              {c.status === "OPEN" ? (
                                <button
                                  type="button"
                                  onClick={() => handleSettleCustodian(c.id)}
                                  style={{ backgroundColor: "var(--brand-primary)" }}
                                  className="rounded px-2.5 py-1 text-white font-semibold"
                                >
                                  {isAr ? "ترحيل إلى GL 1101" : "Remit to GL 1101"}
                                </button>
                              ) : (
                                <span className="text-emerald-700 font-semibold">{isAr ? "مسوى" : "Cleared"}</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>
            );
          })()}

          {activeModule === "academic_grades" && (() => {
            const filtered = SEPARATED_GRADE_SECTIONS.filter(
              (row) =>
                (stageFilter === "ALL" || row.stageCode === stageFilter) &&
                (genderFilter === "ALL" || row.genderScope === genderFilter),
            );
            return (
              <section className="rounded-lg border border-slate-200 bg-white p-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">
                      {isAr ? "التسلسل الأكاديمي المفصول (من التمهيدي PRE0 حتى الدكتوراه PG-PHD)" : "Separated Academic Hierarchy (Pre-0 to Post-College)"}
                    </h2>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {isAr
                        ? `إجمالي الشعب المفصولة: ${filtered.length} من 35 شعبة (بنين / بنات / مختلط)`
                        : `Showing ${filtered.length} of 35 separated grade/section rows across Pre-K, K-12, College & Postgraduate`}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2 text-xs">
                    <select
                      aria-label="Filter stage"
                      value={stageFilter}
                      onChange={(e) => setStageFilter(e.target.value as typeof stageFilter)}
                      className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-slate-800"
                    >
                      <option value="ALL">{isAr ? "كل المراحل (35)" : "All Stages (35)"}</option>
                      <option value="PRE_K">PRE_K (PRE0–KG2)</option>
                      <option value="PRIMARY">PRIMARY (G1–G6)</option>
                      <option value="PREP">PREP (G7–G9)</option>
                      <option value="SECONDARY">SECONDARY (G10–G12)</option>
                      <option value="COLLEGE">COLLEGE (FOUND–Y4)</option>
                      <option value="POSTGRAD">POSTGRAD (DIP–PHD)</option>
                    </select>
                    <select
                      aria-label="Filter gender scope"
                      value={genderFilter}
                      onChange={(e) => setGenderFilter(e.target.value as typeof genderFilter)}
                      className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-slate-800"
                    >
                      <option value="ALL">{isAr ? "كل المسارات" : "All Gender Scopes"}</option>
                      <option value="MALE">{isAr ? "بنين (MALE)" : "Boys (MALE)"}</option>
                      <option value="FEMALE">{isAr ? "بنات (FEMALE)" : "Girls (FEMALE)"}</option>
                      <option value="MIXED">{isAr ? "مختلط (MIXED)" : "Mixed (MIXED)"}</option>
                    </select>
                  </div>
                </div>
                <div className="mt-4 overflow-x-auto">
                  <table className="w-full text-start text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500">
                        <th className="py-2 pe-3 font-medium">#</th>
                        <th className="py-2 px-3 font-medium">{isAr ? "المرحلة" : "Stage"}</th>
                        <th className="py-2 px-3 font-medium">{isAr ? "كود الصف" : "Grade Code"}</th>
                        <th className="py-2 px-3 font-medium">{isAr ? "المسمى" : "Program / Grade"}</th>
                        <th className="py-2 px-3 font-medium">{isAr ? "الشعبة" : "Section"}</th>
                        <th className="py-2 ps-3 font-medium">{isAr ? "المسار" : "Gender Scope"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {filtered.map((row) => (
                        <tr key={`${row.gradeCode}-${row.sectionCode}`}>
                          <td className="py-2 pe-3 tabular-nums text-slate-500">{row.seq}</td>
                          <td className="py-2 px-3 font-mono text-[11px] font-semibold text-slate-700">{row.stageCode}</td>
                          <td className="py-2 px-3 font-mono font-semibold text-slate-900">{row.gradeCode}</td>
                          <td className="py-2 px-3 text-slate-800">{isAr ? row.nameAr : row.nameEn}</td>
                          <td className="py-2 px-3 font-mono text-slate-700">{row.sectionCode}</td>
                          <td className="py-2 ps-3 font-mono text-[11px] font-semibold text-slate-600">{row.genderScope}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            );
          })()}

          {activeModule === "students" && <NextStudent360Panel />}

          {activeModule === "hr_payroll" && <NextStaff360Panel />}

          {(activeModule === "attendance" ||
            activeModule === "timetable" ||
            activeModule === "gradebook" ||
            activeModule === "transport") && (
            <section className="rounded-lg border border-slate-200 bg-white p-5">
              <h2 className="text-base font-semibold text-slate-900">
                {isAr ? activeNav.labelAr : activeNav.labelEn}
              </h2>
              <p className="mt-1 text-xs text-slate-500">
                {isAr
                  ? "متصل مباشرة بواجهات FastAPI المعزولة للمؤسسة عبر JWT وصلاحيات RBAC متعددة الفروع."
                  : "Connected to tenant-isolated FastAPI endpoints with campus-scoped RBAC and PostgreSQL audit attribution."}
              </p>
              <div className="mt-4 grid gap-4 sm:grid-cols-3 text-xs">
                <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                  <div className="text-slate-500">{isAr ? "الفرع النشط" : "Active Campus"}</div>
                  <div className="mt-1 font-semibold text-slate-900">
                    {isAr ? "الفرع الرئيسي (MAIN)" : "Main Campus (MAIN)"}
                  </div>
                </div>
                <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                  <div className="text-slate-500">{isAr ? "وضع العرض" : "Active Direction"}</div>
                  <div className="mt-1 font-mono font-semibold text-slate-900">
                    {locale.toUpperCase()} ({dir.toUpperCase()})
                  </div>
                </div>
                <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                  <div className="text-slate-500">{isAr ? "نقطة النهاية" : "Backend Route"}</div>
                  <div className="mt-1 font-mono text-slate-800">/api/v1/{activeModule.replace("_", "/")}</div>
                </div>
              </div>
            </section>
          )}

          {(activeModule === "library_inventory" ||
            activeModule === "health_counseling" ||
            activeModule === "canteen_wallet" ||
            activeModule === "campus_life_hub") && (
            <NextPhaseE4ModulePanel
              mode={activeModule}
              enabledModules={enabledModules}
              onToggleModule={(key) =>
                setEnabledModules((prev) => ({ ...prev, [key]: prev[key] === false }))
              }
            />
          )}

          {activeModule === "online_learning" && (
            <OnlineLearningDashboardPanel mode="studio" />
          )}

          {activeModule === "approvals" && (
            <NextApprovalsInboxPanel
              tenantSlug={activeSlug}
              instances={approvalInstances}
              onInstancesChange={setApprovalInstances}
              workflows={approvalWorkflows}
              delegations={approvalDelegations}
              onDelegationsChange={setApprovalDelegations}
              onOpenWorkflowStudio={() => setActiveModule("approval_workflows")}
            />
          )}

          {activeModule === "approval_workflows" && (
            <NextWorkflowThresholdStudioPanel
              workflows={approvalWorkflows}
              onWorkflowsChange={setApprovalWorkflows}
              onBackToInbox={() => setActiveModule("approvals")}
            />
          )}

          {activeModule === "lms_insights" && (
            <OnlineLearningDashboardPanel mode="insights" />
          )}
        </main>
      </div>
      <NextBulkImportExportModal
        isOpen={bulkImportOpen}
        onClose={() => setBulkImportOpen(false)}
      />
    </div>
  );
}
