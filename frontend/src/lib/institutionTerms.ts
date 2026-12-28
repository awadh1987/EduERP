import type { Locale } from "./i18n";

export type CanonicalInstitutionType =
  | "K12_SCHOOL"
  | "COLLEGE_UNIVERSITY"
  | "MULTI_CAMPUS_GROUP"
  | "TRAINING_INSTITUTE"
  | "KINDERGARTEN_NURSERY";

export type LegacyInstitutionType = "K12" | "COLLEGE" | "MULTI_CAMPUS";

export type InstitutionTypeCode = CanonicalInstitutionType | LegacyInstitutionType;

export type CanonicalSectorType = "PRIVATE" | "PUBLIC" | "NON_PROFIT";

export type AccountingMode = "IFRS_COMMERCIAL" | "IPSAS_PUBLIC_BUDGET" | "NON_PROFIT_FUND";
export type EquityModuleMode =
  | "SHAREHOLDERS_EQUITY"
  | "GOVERNMENT_APPROPRIATIONS"
  | "ENDOWMENTS_AND_DONORS";
export type BudgetEnforcementMode =
  | "ADVISORY"
  | "STRICT_ENCUMBRANCE_BLOCK"
  | "FUND_RESTRICTED";
export type TuitionBillingMode =
  | "COMMERCIAL_INSTALLMENTS"
  | "STATUTORY_AND_SUBSIDY"
  | "CREDIT_HOUR_AND_PROGRAM"
  | "COHORT_PER_COURSE"
  | "MONTHLY_SUBSCRIPTION";
export type PortalMode =
  | "PARENT_AND_STUDENT"
  | "STUDENT_SELF_SERVICE"
  | "TRAINEE_PORTAL"
  | "PARENT_CARE_LOG";

export interface InstitutionTypeCatalogItem {
  code: CanonicalInstitutionType;
  legacy_code?: LegacyInstitutionType | null;
  label_ar: string;
  label_en: string;
  description_ar: string;
  description_en: string;
  example_name_ar: string;
  example_name_en: string;
  example_slug: string;
  icon: "school" | "university" | "campuses" | "institute" | "kindergarten";
}

export interface SectorCatalogItem {
  code: CanonicalSectorType;
  label_ar: string;
  label_en: string;
  short_ar: string;
  short_en: string;
  description_ar: string;
  description_en: string;
  accounting_mode: AccountingMode;
  equity_module_mode: EquityModuleMode;
  budget_enforcement: BudgetEnforcementMode;
}

export interface SectorInstitutionPolicy {
  institution_type: CanonicalInstitutionType;
  sector_type: CanonicalSectorType;
  accounting_mode: AccountingMode;
  equity_module_mode: EquityModuleMode;
  budget_enforcement: BudgetEnforcementMode;
  tuition_billing_mode: TuitionBillingMode;
  allow_commercial_late_fees: boolean;
  portal_mode: PortalMode;
  default_grading_scale_code: string;
  default_enabled_modules: Record<string, boolean>;
}

export interface WorkspaceModuleMeta {
  key: string;
  group: "academics" | "finance" | "operations" | "portal";
  label_ar: string;
  label_en: string;
  description_ar: string;
  description_en: string;
}

export interface InstitutionTerms {
  type: CanonicalInstitutionType;
  entityName: string;
  /** Definite Arabic noun with ال (e.g. المدرسة، الجامعة، المعهد، الروضة، المجموعة) */
  entityDefiniteAr: string;
  /** Arabic noun with لـ preposition (e.g. للمدرسة، للجامعة، للمعهد، للروضة، للمجموعة) */
  entityForAr: string;
  /** Arabic possessive noun (e.g. مدرستك، جامعتك، معهدك، روضتك، مجموعتك) */
  possessiveEntityAr: string;
  /** English possessive noun (e.g. your school, your university, your institute) */
  possessiveEntityEn: string;
  /** Institution-specific license placeholder (MOE-2026-441 / MOHE-2026-441 / TVET-2026-441) */
  licensePlaceholder: string;
  accreditationPlaceholderAr: string;
  accreditationPlaceholderEn: string;
  entityTypeLabel: string;
  academicUnits: string;
  sectionsLabel: string;
  leaderTitle: string;
  portalTitle: string;
  dashboardSubtitle: string;
  publicSiteLabel: string;
  adminEmailPlaceholder: string;
  exampleNameEn: string;
  exampleNameAr: string;
  exampleSlug: string;
  // Studio-wide academic & operational terminology
  programSingular: string;
  programPlural: string;
  allPrograms: string;
  sectionSingular: string;
  sectionPlural: string;
  allSections: string;
  subjectSingular: string;
  subjectPlural: string;
  allSubjects: string;
  instructorSingular: string;
  instructorPlural: string;
  allInstructors: string;
  termSingular: string;
  liveSessionTitle: string;
  startLiveSession: string;
  scheduleLiveSession: string;
  endLiveSession: string;
  recordLiveSession: string;
  saveRecordingTitle: string;
  curriculumStudioTitle: string;
  curriculumEmptyHint: string;
  academicStructureTitle: string;
  subjectsStudioTitle: string;
  inventoryStudioTitle: string;
  textbooksLabel: string;
  transportLabel: string;
  clinicTitle: string;
  walletCanteenTitle: string;
  walletPosTransactionsLabel: string;
  campusLifeHubTitle: string;
  substitutionsLabel: string;
  eventsLabel: string;
  behaviorLogLabel: string;
  wholeEntityLabel: string;
  defaultLevelType: "K12_GRADE" | "UNIVERSITY_PROGRAM" | "TRAINING_PROGRAM" | "EARLY_CHILDHOOD";
  defaultStageCode: string;
}

export const INSTITUTION_TYPE_CATALOG: InstitutionTypeCatalogItem[] = [
  {
    code: "K12_SCHOOL",
    legacy_code: "K12",
    label_ar: "مدرسة تعليم عام (K-12)",
    label_en: "K-12 School",
    description_ar: "مدارس التعليم الأساسي والثانوي (الابتدائية، الإعدادية، الثانوية)",
    description_en: "Primary, middle, and high schools with grades and sections",
    example_name_ar: "مدارس الأمل الدولية",
    example_name_en: "Al-Amal International School",
    example_slug: "alamal-school",
    icon: "school",
  },
  {
    code: "COLLEGE_UNIVERSITY",
    legacy_code: "COLLEGE",
    label_ar: "كلية أو جامعة",
    label_en: "College / University",
    description_ar: "جامعات وكليات أكاديمية وتخصصات جامعية وساعات معتمدة",
    description_en: "Higher education colleges, faculties, majors, and academic credits",
    example_name_ar: "جامعة المستقبل الأهلية",
    example_name_en: "Al-Mustaqbal University",
    example_slug: "mustaqbal-uni",
    icon: "university",
  },
  {
    code: "MULTI_CAMPUS_GROUP",
    legacy_code: "MULTI_CAMPUS",
    label_ar: "مجموعة تعليمية متعددة الفروع",
    label_en: "Multi-Campus Educational Group",
    description_ar: "شبكة مدارس أو فروع تعليمية متعددة بإدارة مركزية موحدة",
    description_en: "Multi-branch educational group with unified central governance",
    example_name_ar: "مجموعة الرواد التعليمية",
    example_name_en: "Al-Ruwad Educational Group",
    example_slug: "alruwad-group",
    icon: "campuses",
  },
  {
    code: "TRAINING_INSTITUTE",
    legacy_code: null,
    label_ar: "معهد تدريبي أو مهني",
    label_en: "Training Institute",
    description_ar: "معاهد اللغات، التدريب التقني والمهني، والبرامج والدبلومات",
    description_en: "Vocational, language, and professional training centers & bootcamps",
    example_name_ar: "معهد الإبداع للتدريب التقني",
    example_name_en: "Ibdaa Technical Training Institute",
    example_slug: "ibdaa-institute",
    icon: "institute",
  },
  {
    code: "KINDERGARTEN_NURSERY",
    legacy_code: null,
    label_ar: "روضة أطفال أو حضانة",
    label_en: "Kindergarten / Nursery",
    description_ar: "رياض الأطفال والتمهيدي ورعاية الطفولة المبكرة",
    description_en: "Early childhood education, preschool, kindergarten, and nursery",
    example_name_ar: "روضة براعم المستقبل",
    example_name_en: "Future Buds Kindergarten",
    example_slug: "future-buds-kg",
    icon: "kindergarten",
  },
];

export const SECTOR_CATALOG: SectorCatalogItem[] = [
  {
    code: "PRIVATE",
    label_ar: "خاص / استثماري (Private)",
    label_en: "Private / Commercial",
    short_ar: "خاص / استثماري",
    short_en: "Private",
    description_ar:
      "محاسبة تجارية (IFRS)، حقوق الشركاء والمساهمين، أقساط مرنة وتنبيهات ميزانية استشارية.",
    description_en:
      "IFRS commercial accounting, shareholders equity, flexible tuition installments & advisory budgets.",
    accounting_mode: "IFRS_COMMERCIAL",
    equity_module_mode: "SHAREHOLDERS_EQUITY",
    budget_enforcement: "ADVISORY",
  },
  {
    code: "PUBLIC",
    label_ar: "حكومي / عام (Public)",
    label_en: "Public / Government",
    short_ar: "حكومي / عام",
    short_en: "Public",
    description_ar:
      "معايير القطاع العام (IPSAS)، مخصصات ومنح حكومية، منع صارم لتجاوز الميزانية وإعفاء من غرامات التأخير.",
    description_en:
      "IPSAS public-sector budget accounting, government appropriations, strict encumbrance blocking & subsidies.",
    accounting_mode: "IPSAS_PUBLIC_BUDGET",
    equity_module_mode: "GOVERNMENT_APPROPRIATIONS",
    budget_enforcement: "STRICT_ENCUMBRANCE_BLOCK",
  },
  {
    code: "NON_PROFIT",
    label_ar: "أهلي / وقفي / خيري (Non-Profit)",
    label_en: "Non-Profit / Endowment / Charity",
    short_ar: "أهلي / وقفي / خيري",
    short_en: "Non-Profit",
    description_ar:
      "محاسبة الصناديق والمنح، الأوقاف والمانحين، رقابة الصناديق المقيدة والرسوم المدعومة.",
    description_en:
      "Non-profit fund accounting, endowments & donor grants, fund-restricted budgets & sponsored tuition.",
    accounting_mode: "NON_PROFIT_FUND",
    equity_module_mode: "ENDOWMENTS_AND_DONORS",
    budget_enforcement: "FUND_RESTRICTED",
  },
];

export const WORKSPACE_MODULE_CATALOG: WorkspaceModuleMeta[] = [
  {
    key: "lms",
    group: "academics",
    label_ar: "نظام إدارة التعلم (LMS)",
    label_en: "LMS Course Studio",
    description_ar: "المقررات الإلكترونية والواجبات والفصول الافتراضية",
    description_en: "Digital courses, assignments, and live classrooms",
  },
  {
    key: "remote_exams",
    group: "academics",
    label_ar: "الاختبارات عن بُعد والمراقبة",
    label_en: "Online Exams & Proctoring",
    description_ar: "بنك الأسئلة، التوليد الذكي، والمراقبة الإلكترونية",
    description_en: "Question bank, AI exam generator, and proctoring",
  },
  {
    key: "library",
    group: "academics",
    label_ar: "المكتبة الذكية (OPAC)",
    label_en: "Smart Library OPAC",
    description_ar: "فهرسة الكتب والإعارة والمكتبة الرقمية",
    description_en: "Cataloging, circulation desk, and digital eBooks",
  },
  {
    key: "credit_hour_registration",
    group: "academics",
    label_ar: "تسجيل الساعات المعتمدة",
    label_en: "Credit-Hour Registration",
    description_ar: "الحذف والإضافة والمرشد الأكاديمي للجامعات والكليات",
    description_en: "Add/drop credit-hour advising for colleges & universities",
  },
  {
    key: "higher_ed_admissions",
    group: "academics",
    label_ar: "القبول الجامعي وشؤون الطلاب",
    label_en: "University Admissions & Student Affairs",
    description_ar: "بوابة التنسيق والقبول الجامعي، التخصصات المعتمدة، السجل الأكاديمي، والبطاقات الجامعية",
    description_en: "Higher-ed admissions portal, MOHE specializations catalog, advising & student affairs",
  },
  {
    key: "stackable_credentials",
    group: "academics",
    label_ar: "الشهادات التراكمية والمهنية",
    label_en: "Stackable & Professional Credentials",
    description_ar: "المسارات التراكمية والشهادات المهنية الموثّقة برمز QR",
    description_en: "Stackable pathways, micro-credentials, and QR-verified professional certificates",
  },
  {
    key: "cefr_language_tests",
    group: "academics",
    label_ar: "اختبارات تحديد المستوى CEFR",
    label_en: "CEFR Language Placement Tests",
    description_ar: "اختبارات اللغات الأربعة (استماع، قراءة، كتابة، تحدث) وتحديد المستوى الدولي A1–C2",
    description_en: "4-skill language placement assessments mapped to international CEFR A1–C2 levels",
  },
  {
    key: "textbook_kits",
    group: "academics",
    label_ar: "حقائب الكتب الدراسية",
    label_en: "Grade Textbook Kits",
    description_ar: "توزيع وتسليم حزم الكتب المدرسية حسب الصف",
    description_en: "Grade-level textbook bundle fulfillment & custody",
  },
  {
    key: "shareholders_equity",
    group: "finance",
    label_ar: "الشركاء وحقوق الملكية",
    label_en: "Shareholders & Equity",
    description_ar: "رأس مال الشركاء وحصص الملكية والتوزيعات (3100)",
    description_en: "Partner capital contributions, shares & equity ledger (3100)",
  },
  {
    key: "government_appropriations",
    group: "finance",
    label_ar: "المخصصات والمنح الحكومية",
    label_en: "Government Appropriations",
    description_ar: "الاعتمادات الوزارية والمنح الحكومية والترحيل للمحاسبة (4115)",
    description_en: "Ministry appropriations & treasury disbursements (4115)",
  },
  {
    key: "donor_funds",
    group: "finance",
    label_ar: "الأوقاف وصناديق المانحين",
    label_en: "Endowments & Donor Funds",
    description_ar: "الصناديق المقيدة والمنح الخيرية والرسوم المكفولة (3115/4125)",
    description_en: "Restricted endowments, donor grants & sponsored tuition (3115/4125)",
  },
  {
    key: "corporate_team_licenses",
    group: "finance",
    label_ar: "تراخيص وتدريب المؤسسات For Teams",
    label_en: "Corporate Training & For Teams Licenses",
    description_ar: "إدارة عقود تدريب الشركات والمؤسسات ومقاعد الفرق وإيرادات 4130",
    description_en: "B2B corporate seat licensing, team onboarding, and 4130 training revenue tracking",
  },
  {
    key: "group_consolidation",
    group: "finance",
    label_ar: "توحيد الميزانيات للفروع",
    label_en: "Multi-Campus Consolidation",
    description_ar: "التقارير المالية الموحدة على مستوى المجموعة التعليمية",
    description_en: "Consolidated multi-branch executive financial reporting",
  },
  {
    key: "biometric_attendance",
    group: "operations",
    label_ar: "أجهزة البصمة والحضور والرواتب",
    label_en: "Biometric Attendance & Payroll Sync",
    description_ar: "ربط أجهزة البصمة وحضور الطلاب والكادر والربط المباشر مع مسير الرواتب",
    description_en: "Biometric devices, daily attendance tracking, and direct payroll integration",
  },
  {
    key: "transport",
    group: "operations",
    label_ar: "النقل والحافلات المدرسية",
    label_en: "Transport & Fleet",
    description_ar: "خطوط السير والحافلات وتتبع الصعود والنزول",
    description_en: "Bus routes, fleet management, and boarding attendance",
  },
  {
    key: "canteen_wallet",
    group: "operations",
    label_ar: "المحفظة والمقصف (POS)",
    label_en: "Canteen & Student Wallet",
    description_ar: "محافظ الطلاب الإلكترونية ونقاط البيع في المقصف",
    description_en: "Cashless student wallets and canteen point-of-sale",
  },
  {
    key: "hostel",
    group: "operations",
    label_ar: "السكن الطلابي والداخلي",
    label_en: "Campus Hostel & Housing",
    description_ar: "تسكين الطلاب وإدارة الغرف والمباني السكنية",
    description_en: "Dormitories, room allocations, and residential life",
  },
  {
    key: "nursery_care_log",
    group: "portal",
    label_ar: "سجل الرعاية اليومي للروضة",
    label_en: "Nursery Daily Care Log",
    description_ar: "متابعة الوجبات والقيلولة والأنشطة اليومية لولي الأمر",
    description_en: "Daily meals, nap times, and early-childhood parent updates",
  },
];

export const POLICY_LABELS = {
  accounting_mode: {
    IFRS_COMMERCIAL: { ar: "المعايير الدولية التجارية (IFRS)", en: "IFRS Commercial Accounting" },
    IPSAS_PUBLIC_BUDGET: { ar: "معايير القطاع العام والموازنة (IPSAS)", en: "IPSAS Public Budget Accounting" },
    NON_PROFIT_FUND: { ar: "محاسبة الصناديق غير الربحية", en: "Non-Profit Fund Accounting" },
  },
  equity_module_mode: {
    SHAREHOLDERS_EQUITY: { ar: "حقوق الملكية والشركاء", en: "Shareholders Equity" },
    GOVERNMENT_APPROPRIATIONS: { ar: "المخصصات والمنح الحكومية", en: "Government Appropriations" },
    ENDOWMENTS_AND_DONORS: { ar: "الأوقاف وصناديق المانحين", en: "Endowments & Donors" },
  },
  budget_enforcement: {
    ADVISORY: { ar: "تنبيه استشاري عند التجاوز (Advisory)", en: "Advisory Overrun Warnings" },
    STRICT_ENCUMBRANCE_BLOCK: { ar: "منع صارم لتجاوز الميزانية (422 Block)", en: "Strict Encumbrance Block (422)" },
    FUND_RESTRICTED: { ar: "رقابة الصناديق المقيدة (Fund-Restricted)", en: "Fund-Restricted Control" },
  },
  tuition_billing_mode: {
    COMMERCIAL_INSTALLMENTS: { ar: "أقساط ورسوم دراسية تجارية", en: "Commercial Tuition Installments" },
    STATUTORY_AND_SUBSIDY: { ar: "رسوم نظامية ودعم حكومي", en: "Statutory & Government Subsidy" },
    CREDIT_HOUR_AND_PROGRAM: { ar: "فوترة بالساعات المعتمدة والبرامج", en: "Credit-Hour & Program Billing" },
    COHORT_PER_COURSE: { ar: "فوترة لكل دورة / دفعة تدريبية", en: "Cohort Per-Course Billing" },
    MONTHLY_SUBSCRIPTION: { ar: "اشتراك شهري للرعاية والروضة", en: "Monthly Care Subscription" },
  },
  portal_mode: {
    PARENT_AND_STUDENT: { ar: "بوابة ولي الأمر والطالب", en: "Parent & Student Portal" },
    STUDENT_SELF_SERVICE: { ar: "بوابة الخدمة الذاتية للطالب الجامعي", en: "University Student Self-Service" },
    TRAINEE_PORTAL: { ar: "بوابة المتدرب والمدرب", en: "Trainee & Instructor Portal" },
    PARENT_CARE_LOG: { ar: "بوابة ولي الأمر وسجل الرعاية اليومي", en: "Parent Daily Care Log Portal" },
  },
} as const;

const LEGACY_MAP: Record<string, CanonicalInstitutionType> = {
  K12: "K12_SCHOOL",
  K12_SCHOOL: "K12_SCHOOL",
  COLLEGE: "COLLEGE_UNIVERSITY",
  COLLEGE_UNIVERSITY: "COLLEGE_UNIVERSITY",
  MULTI_CAMPUS: "MULTI_CAMPUS_GROUP",
  MULTI_CAMPUS_GROUP: "MULTI_CAMPUS_GROUP",
  TRAINING_INSTITUTE: "TRAINING_INSTITUTE",
  KINDERGARTEN_NURSERY: "KINDERGARTEN_NURSERY",
};

export function normalizeInstitutionType(
  rawType?: string | null,
): CanonicalInstitutionType {
  const key = (rawType || "").trim().toUpperCase();
  return LEGACY_MAP[key] || "K12_SCHOOL";
}

export function normalizeSectorType(rawSector?: string | null): CanonicalSectorType {
  const key = (rawSector || "").trim().toUpperCase();
  if (key === "PUBLIC") return "PUBLIC";
  if (key === "NON_PROFIT") return "NON_PROFIT";
  return "PRIVATE";
}

export function getSectorInstitutionPolicyClient(
  rawInstitutionType?: string | null,
  rawSectorType?: string | null,
): SectorInstitutionPolicy {
  const institution_type = normalizeInstitutionType(rawInstitutionType);
  const sector_type = normalizeSectorType(rawSectorType);

  let accounting_mode: AccountingMode = "IFRS_COMMERCIAL";
  let equity_module_mode: EquityModuleMode = "SHAREHOLDERS_EQUITY";
  let budget_enforcement: BudgetEnforcementMode = "ADVISORY";
  let allow_commercial_late_fees = true;

  if (sector_type === "PUBLIC") {
    accounting_mode = "IPSAS_PUBLIC_BUDGET";
    equity_module_mode = "GOVERNMENT_APPROPRIATIONS";
    budget_enforcement = "STRICT_ENCUMBRANCE_BLOCK";
    allow_commercial_late_fees = false;
  } else if (sector_type === "NON_PROFIT") {
    accounting_mode = "NON_PROFIT_FUND";
    equity_module_mode = "ENDOWMENTS_AND_DONORS";
    budget_enforcement = "FUND_RESTRICTED";
    allow_commercial_late_fees = false;
  }

  let portal_mode: PortalMode = "PARENT_AND_STUDENT";
  let nonPublicBilling: TuitionBillingMode = "COMMERCIAL_INSTALLMENTS";
  if (institution_type === "COLLEGE_UNIVERSITY") {
    portal_mode = "STUDENT_SELF_SERVICE";
    nonPublicBilling = "CREDIT_HOUR_AND_PROGRAM";
  } else if (institution_type === "TRAINING_INSTITUTE") {
    portal_mode = "TRAINEE_PORTAL";
    nonPublicBilling = "COHORT_PER_COURSE";
  } else if (institution_type === "KINDERGARTEN_NURSERY") {
    portal_mode = "PARENT_CARE_LOG";
    nonPublicBilling = "MONTHLY_SUBSCRIPTION";
  }

  const tuition_billing_mode: TuitionBillingMode =
    sector_type === "PUBLIC" ? "STATUTORY_AND_SUBSIDY" : nonPublicBilling;

  const isK12 = institution_type === "K12_SCHOOL";
  const isCollege = institution_type === "COLLEGE_UNIVERSITY";
  const isGroup = institution_type === "MULTI_CAMPUS_GROUP";
  const isTraining = institution_type === "TRAINING_INSTITUTE";
  const isKg = institution_type === "KINDERGARTEN_NURSERY";

  return {
    institution_type,
    sector_type,
    accounting_mode,
    equity_module_mode,
    budget_enforcement,
    tuition_billing_mode,
    allow_commercial_late_fees,
    portal_mode,
    default_grading_scale_code: "STANDARD_4_0",
    default_enabled_modules: {
      shareholders_equity: sector_type === "PRIVATE",
      government_appropriations: sector_type === "PUBLIC",
      donor_funds: sector_type === "NON_PROFIT",
      credit_hour_registration: isCollege,
      higher_ed_admissions: isCollege,
      stackable_credentials: isCollege || isTraining || isGroup,
      cefr_language_tests: !isKg,
      corporate_team_licenses: isCollege || isTraining || isGroup,
      biometric_attendance: true,
      nursery_care_log: isKg,
      transport: isK12 || isGroup || isKg,
      canteen_wallet: isK12 || isGroup || isCollege,
      hostel: isCollege || isGroup,
      textbook_kits: isK12 || isGroup || isKg,
      library: !isKg,
      lms: !isKg,
      remote_exams: !isKg,
      group_consolidation: isGroup,
    },
  };
}

/**
 * Returns institution-filtered & terminology-adapted workspace module cards for
 * `InstitutionPolicySettingsPanel.tsx` so structurally incompatible cards
 * (e.g., Kindergarten Care Log on Universities, or non-active sector equity engines)
 * never clutter the workspace.
 */
export function getAdaptiveWorkspaceModules(
  rawInstitutionType?: string | null,
  rawSectorType?: string | null,
  campusCount: number = 1,
): WorkspaceModuleMeta[] {
  const inst = normalizeInstitutionType(rawInstitutionType);
  const sector = normalizeSectorType(rawSectorType);
  const isCollege = inst === "COLLEGE_UNIVERSITY";
  const isTraining = inst === "TRAINING_INSTITUTE";
  const isKg = inst === "KINDERGARTEN_NURSERY";
  const isGroup = inst === "MULTI_CAMPUS_GROUP";

  const activeEquityKey =
    sector === "PUBLIC"
      ? "government_appropriations"
      : sector === "NON_PROFIT"
        ? "donor_funds"
        : "shareholders_equity";

  return WORKSPACE_MODULE_CATALOG.filter((mod) => {
    // 1. Hide Kindergarten Care Log unless KINDERGARTEN_NURSERY or MULTI_CAMPUS_GROUP
    if (mod.key === "nursery_care_log") {
      return isKg || isGroup;
    }
    // 2. Show ONLY the active sector's equity/funding module
    if (
      mod.key === "shareholders_equity" ||
      mod.key === "government_appropriations" ||
      mod.key === "donor_funds"
    ) {
      return mod.key === activeEquityKey;
    }
    // 3. Hide Multi-Campus Consolidation unless MULTI_CAMPUS_GROUP or > 1 campus
    if (mod.key === "group_consolidation") {
      return isGroup || campusCount > 1;
    }
    // 4. Hide Higher-Ed-specific cards on K-12 & Kindergarten
    if (mod.key === "credit_hour_registration" || mod.key === "higher_ed_admissions") {
      return isCollege || isGroup;
    }
    // 5. Hide University Hostel on Kindergarten & Training Institutes
    if (mod.key === "hostel") {
      return isCollege || isGroup || inst === "K12_SCHOOL";
    }
    // 6. Hide stackable credentials / CEFR / corporate teams on Kindergarten
    if (
      mod.key === "stackable_credentials" ||
      mod.key === "cefr_language_tests" ||
      mod.key === "corporate_team_licenses"
    ) {
      return !isKg;
    }
    return true;
  }).map((mod) => {
    // Adapt shared operational card labels & descriptions by institution_type
    if (mod.key === "canteen_wallet") {
      if (isCollege) {
        return {
          ...mod,
          label_ar: "المحفظة والكافتيريا الجامعية",
          label_en: "University Wallet & Cafeteria POS",
          description_ar: "محافظ الطلاب الجامعيين ونقاط البيع في الكافتيريا والمطعم الجامعي",
          description_en: "Cashless student wallets and university cafeteria point-of-sale",
        };
      }
      if (isTraining) {
        return {
          ...mod,
          label_ar: "محفظة المتدرب والكافتيريا",
          label_en: "Trainee Wallet & Café POS",
          description_ar: "محافظ المتدربين ونقاط البيع والخدمات الداخلية بالمعهد",
          description_en: "Trainee digital wallets and institute café point-of-sale",
        };
      }
      if (isKg) {
        return {
          ...mod,
          label_ar: "محفظة الطفل والوجبات الصحية",
          label_en: "Child Wallet & Meals Plan",
          description_ar: "إدارة رصيد الوجبات اليومية والأنشطة الإضافية للروضة",
          description_en: "Daily healthy meal credits and nursery activity wallet",
        };
      }
      return {
        ...mod,
        label_ar: "المحفظة والمقصف (POS)",
        label_en: "Wallet & School Canteen POS",
        description_ar: "محافظ الطلاب الإلكترونية ونقاط البيع في المقصف المدرسي",
        description_en: "Cashless student wallets and school canteen point-of-sale",
      };
    }

    if (mod.key === "transport") {
      if (isCollege) {
        return {
          ...mod,
          label_ar: "النقل الجامعي",
          label_en: "University Shuttle & Transport",
          description_ar: "خطوط النقل الجامعي وحافلات الحرم وتتبع الرحلات",
          description_en: "Campus shuttle routes, university buses, and boarding logs",
        };
      }
      if (isTraining) {
        return {
          ...mod,
          label_ar: "النقل واللوجستيات",
          label_en: "Institute Transport & Shuttles",
          description_ar: "مسارات نقل المتدربين والرحلات الميدانية للمعهد",
          description_en: "Trainee shuttle routes and field-visit transport",
        };
      }
      if (isKg) {
        return {
          ...mod,
          label_ar: "نقل وحافلات الروضة الآمنة",
          label_en: "Safe Nursery Transport",
          description_ar: "خطوط توصيل الأطفال مع توثيق الصعود والتسليم لولي الأمر",
          description_en: "Child shuttle routes with verified guardian handover",
        };
      }
      return {
        ...mod,
        label_ar: "الحافلات المدرسية",
        label_en: "School Bus Fleet & Transport",
        description_ar: "خطوط السير والحافلات المدرسية وتتبع الصعود والنزول",
        description_en: "School bus routes, fleet management, and boarding attendance",
      };
    }

    if (mod.key === "textbook_kits") {
      if (isCollege) {
        return {
          ...mod,
          label_ar: "المراجع والكتب الجامعية",
          label_en: "University References & Course Packs",
          description_ar: "إدارة المراجع الأكاديمية وحقائب المختبرات والمقررات الجامعية",
          description_en: "Academic reference books, lab kits, and university course packs",
        };
      }
      if (isTraining) {
        return {
          ...mod,
          label_ar: "الحقائب التدريبية والأدلة",
          label_en: "Training Manuals & Workshop Kits",
          description_ar: "تسليم الحقائب التدريبية المطبوعة ومستلزمات الورش للمتدربين",
          description_en: "Printed training manuals, handouts, and lab kit fulfillment",
        };
      }
      if (isKg) {
        return {
          ...mod,
          label_ar: "قصص ومستلزمات الروضة",
          label_en: "Storybooks & Early Learning Kits",
          description_ar: "توزيع القصص المصورة وحقائب الأنشطة الحسية للروضة",
          description_en: "Illustrated storybooks and Montessori activity kits",
        };
      }
      return {
        ...mod,
        label_ar: "حقائب الكتب الدراسية حسب الصف",
        label_en: "Grade Textbook Kits",
        description_ar: "توزيع وتسليم حزم الكتب المدرسية حسب الصف الدراسي",
        description_en: "Grade-level textbook bundle fulfillment & custody",
      };
    }

    if (mod.key === "hostel" && isCollege) {
      return {
        ...mod,
        label_ar: "السكن الجامعي",
        label_en: "University Dormitories & Housing",
        description_ar: "إدارة مباني السكن الجامعي وتسكين الطلاب والغرف",
        description_en: "University residence halls, room allocations, and campus housing",
      };
    }

    return mod;
  });
}

interface TermDictionaryEntry {
  ar: Omit<
    InstitutionTerms,
    | "type"
    | "entityDefiniteAr"
    | "entityForAr"
    | "possessiveEntityAr"
    | "possessiveEntityEn"
    | "licensePlaceholder"
    | "accreditationPlaceholderAr"
    | "accreditationPlaceholderEn"
    | "adminEmailPlaceholder"
    | "exampleNameEn"
    | "exampleNameAr"
    | "exampleSlug"
    | "defaultLevelType"
    | "defaultStageCode"
  >;
  en: Omit<
    InstitutionTerms,
    | "type"
    | "entityDefiniteAr"
    | "entityForAr"
    | "possessiveEntityAr"
    | "possessiveEntityEn"
    | "licensePlaceholder"
    | "accreditationPlaceholderAr"
    | "accreditationPlaceholderEn"
    | "adminEmailPlaceholder"
    | "exampleNameEn"
    | "exampleNameAr"
    | "exampleSlug"
    | "defaultLevelType"
    | "defaultStageCode"
  >;
  entityDefiniteAr: string;
  entityForAr: string;
  possessiveEntityAr: string;
  possessiveEntityEn: string;
  licensePlaceholder: string;
  accreditationPlaceholderAr: string;
  accreditationPlaceholderEn: string;
  adminEmailPlaceholder: string;
  exampleNameEn: string;
  exampleNameAr: string;
  exampleSlug: string;
  defaultLevelType: "K12_GRADE" | "UNIVERSITY_PROGRAM" | "TRAINING_PROGRAM" | "EARLY_CHILDHOOD";
  defaultStageCode: string;
}

const TERMS_BY_TYPE: Record<CanonicalInstitutionType, TermDictionaryEntry> = {
  K12_SCHOOL: {
    ar: {
      entityName: "المدرسة",
      entityTypeLabel: "مدرسة تعليم عام (K-12)",
      academicUnits: "المراحل والصفوف",
      sectionsLabel: "الشعب والفصول",
      leaderTitle: "مدير المدرسة",
      portalTitle: "بوابة الأسرة والطالب",
      dashboardSubtitle: "لوحة إدارة المدرسة",
      publicSiteLabel: "موقع المدرسة",
      programSingular: "الصف",
      programPlural: "الصفوف",
      allPrograms: "كل الصفوف",
      sectionSingular: "الشعبة",
      sectionPlural: "الشعب",
      allSections: "كل الشعب",
      subjectSingular: "المادة",
      subjectPlural: "المواد الدراسية",
      allSubjects: "كل المواد",
      instructorSingular: "المعلم",
      instructorPlural: "المعلمون",
      allInstructors: "كل المعلمين",
      termSingular: "الفصل الدراسي",
      liveSessionTitle: "الفصول الافتراضية المباشرة",
      startLiveSession: "بدء حصة مباشرة",
      scheduleLiveSession: "+ جدولة حصة مباشرة",
      endLiveSession: "إنهاء الحصة",
      recordLiveSession: "تسجيل الحصة",
      saveRecordingTitle: "حفظ تسجيل الحصة في استوديو الفيديو والمقرر",
      curriculumStudioTitle: "استوديو المناهج والكتب المدرسية",
      curriculumEmptyHint: "اختر منهجاً دراسياً من القائمة أو أضف منهجاً جديداً لإدارة وحداته وكتبه المدرسية.",
      academicStructureTitle: "إدارة المراحل والصفوف",
      subjectsStudioTitle: "استوديو المواد الدراسية",
      inventoryStudioTitle: "استوديو المخزون والكتب المدرسية",
      textbooksLabel: "الكتب المدرسية",
      transportLabel: "النقل المدرسي",
      clinicTitle: "العيادة المدرسية والإرشاد الطلابي",
      walletCanteenTitle: "المحفظة الرقمية والمقصف المدرسي",
      walletPosTransactionsLabel: "عمليات المقصف",
      campusLifeHubTitle: "الاحتياط والسكن والفعاليات والجودة",
      substitutionsLabel: "حصص الاحتياط وتبديل المعلمين",
      eventsLabel: "الفعاليات المدرسية",
      behaviorLogLabel: "ملاحظة سلوكية",
      wholeEntityLabel: "كامل المدرسة",
    },
    en: {
      entityName: "School",
      entityTypeLabel: "K-12 School",
      academicUnits: "Stages & Grades",
      sectionsLabel: "Classes & Sections",
      leaderTitle: "School Principal",
      portalTitle: "Family & Student Portal",
      dashboardSubtitle: "School Admin Dashboard",
      publicSiteLabel: "School Website",
      programSingular: "Grade",
      programPlural: "Grades",
      allPrograms: "All Grades",
      sectionSingular: "Section",
      sectionPlural: "Sections",
      allSections: "All Sections",
      subjectSingular: "Subject",
      subjectPlural: "Subjects",
      allSubjects: "All Subjects",
      instructorSingular: "Teacher",
      instructorPlural: "Teachers",
      allInstructors: "All Teachers",
      termSingular: "Term",
      liveSessionTitle: "Live Video Classrooms",
      startLiveSession: "Start Live Class",
      scheduleLiveSession: "+ Schedule Live Class",
      endLiveSession: "End Class",
      recordLiveSession: "Record Class",
      saveRecordingTitle: "Save Class Recording to Media Studio & Course",
      curriculumStudioTitle: "Curriculum & Textbooks Studio",
      curriculumEmptyHint: "Select a curriculum or add a new one to manage its units and textbooks.",
      academicStructureTitle: "Stages & Grades Management",
      subjectsStudioTitle: "Subjects Studio",
      inventoryStudioTitle: "Inventory & Textbooks Studio",
      textbooksLabel: "Textbooks",
      transportLabel: "School Transport",
      clinicTitle: "School Clinic & Counseling",
      walletCanteenTitle: "Student Wallets & Canteen POS",
      walletPosTransactionsLabel: "Canteen POS Transactions",
      campusLifeHubTitle: "Substitutions, Hostel, Events & QA",
      substitutionsLabel: "Teacher Substitutions",
      eventsLabel: "School Events",
      behaviorLogLabel: "Behavior Log",
      wholeEntityLabel: "Whole School",
    },
    entityDefiniteAr: "المدرسة",
    entityForAr: "للمدرسة",
    possessiveEntityAr: "مدرستك",
    possessiveEntityEn: "your school",
    licensePlaceholder: "MOE-2026-441",
    accreditationPlaceholderAr: "وزارة التربية والتعليم / هيئة الاعتماد",
    accreditationPlaceholderEn: "Ministry of Education / Cognia",
    adminEmailPlaceholder: "principal@alamal.edu.ye",
    exampleNameEn: "Al-Amal International School",
    exampleNameAr: "مدارس الأمل الدولية",
    exampleSlug: "alamal-school",
    defaultLevelType: "K12_GRADE",
    defaultStageCode: "PRIMARY",
  },
  COLLEGE_UNIVERSITY: {
    ar: {
      entityName: "الجامعة",
      entityTypeLabel: "كلية أو جامعة",
      academicUnits: "الكليات والتخصصات",
      sectionsLabel: "القاعات والمجموعات",
      leaderTitle: "رئيس الجامعة / العميد",
      portalTitle: "بوابة الطالب والأكاديمي",
      dashboardSubtitle: "لوحة إدارة الجامعة والكلية",
      publicSiteLabel: "موقع الجامعة",
      programSingular: "البرنامج / التخصص",
      programPlural: "البرامج والتخصصات",
      allPrograms: "كل التخصصات",
      sectionSingular: "المجموعة / القاعة",
      sectionPlural: "المجموعات والقاعات",
      allSections: "كل المجموعات",
      subjectSingular: "المقرر",
      subjectPlural: "المقررات الدراسية",
      allSubjects: "كل المقررات",
      instructorSingular: "عضو هيئة التدريس",
      instructorPlural: "أعضاء هيئة التدريس",
      allInstructors: "كل أعضاء هيئة التدريس",
      termSingular: "الفصل الدراسي",
      liveSessionTitle: "القاعات والمحاضرات المباشرة",
      startLiveSession: "بدء محاضرة مباشرة",
      scheduleLiveSession: "+ جدولة محاضرة مباشرة",
      endLiveSession: "إنهاء المحاضرة",
      recordLiveSession: "تسجيل المحاضرة",
      saveRecordingTitle: "حفظ تسجيل المحاضرة في استوديو الفيديو والمقرر",
      curriculumStudioTitle: "استوديو الخطط الدراسية والمراجع الجامعية",
      curriculumEmptyHint: "اختر خطة دراسية من القائمة أو أضف خطة جديدة لإدارة مقرراتها ومراجعها الجامعية.",
      academicStructureTitle: "إدارة الكليات والبرامج الأكاديمية",
      subjectsStudioTitle: "استوديو المقررات الأكاديمية",
      inventoryStudioTitle: "استوديو المختبرات والمراجع والمخزون",
      textbooksLabel: "المراجع الجامعية",
      transportLabel: "النقل الجامعي",
      clinicTitle: "العيادة الجامعية والإرشاد الأكاديمي",
      walletCanteenTitle: "المحفظة الإلكترونية والكافتيريا الجامعية",
      walletPosTransactionsLabel: "عمليات الكافتيريا الجامعية",
      campusLifeHubTitle: "السكن الجامعي والفعاليات والجودة الأكاديمية",
      substitutionsLabel: "تغطية المحاضرات البديلة",
      eventsLabel: "الفعاليات الجامعية والأنشطة الطلابية",
      behaviorLogLabel: "ملاحظة أكاديمية / انضباطية",
      wholeEntityLabel: "كامل الجامعة",
    },
    en: {
      entityName: "University",
      entityTypeLabel: "College / University",
      academicUnits: "Faculties & Majors",
      sectionsLabel: "Lecture Halls & Cohorts",
      leaderTitle: "University President / Dean",
      portalTitle: "Student & Academic Portal",
      dashboardSubtitle: "University & College Console",
      publicSiteLabel: "University Site",
      programSingular: "Program / Major",
      programPlural: "Programs & Majors",
      allPrograms: "All Programs",
      sectionSingular: "Cohort / Group",
      sectionPlural: "Cohorts & Halls",
      allSections: "All Cohorts",
      subjectSingular: "Course",
      subjectPlural: "Courses",
      allSubjects: "All Courses",
      instructorSingular: "Instructor",
      instructorPlural: "Faculty Members",
      allInstructors: "All Instructors",
      termSingular: "Semester",
      liveSessionTitle: "Live Lecture Halls",
      startLiveSession: "Start Live Lecture",
      scheduleLiveSession: "+ Schedule Live Lecture",
      endLiveSession: "End Lecture",
      recordLiveSession: "Record Lecture",
      saveRecordingTitle: "Save Lecture Recording to Media Studio & Course",
      curriculumStudioTitle: "Academic Plans & University References Studio",
      curriculumEmptyHint: "Select an academic plan or create a new one to manage course units and university references.",
      academicStructureTitle: "Faculties & Academic Programs",
      subjectsStudioTitle: "Courses Studio",
      inventoryStudioTitle: "University Labs & Inventory Studio",
      textbooksLabel: "University References",
      transportLabel: "University Transport",
      clinicTitle: "University Clinic & Academic Advising",
      walletCanteenTitle: "University Wallet & Cafeteria POS",
      walletPosTransactionsLabel: "Cafeteria POS Transactions",
      campusLifeHubTitle: "University Housing, Events & Academic QA",
      substitutionsLabel: "Substitute Lecture Coverage",
      eventsLabel: "University Events & Student Activities",
      behaviorLogLabel: "Academic Advising / Conduct Note",
      wholeEntityLabel: "Whole University",
    },
    entityDefiniteAr: "الجامعة",
    entityForAr: "للجامعة",
    possessiveEntityAr: "جامعتك",
    possessiveEntityEn: "your university",
    licensePlaceholder: "MOHE-2026-441",
    accreditationPlaceholderAr: "وزارة التعليم العالي / مجلس الاعتماد الأكاديمي",
    accreditationPlaceholderEn: "Ministry of Higher Education (MOHE) / Academic Accreditation Council",
    adminEmailPlaceholder: "dean@mustaqbal.edu.ye",
    exampleNameEn: "Al-Mustaqbal University",
    exampleNameAr: "جامعة المستقبل الأهلية",
    exampleSlug: "mustaqbal-uni",
    defaultLevelType: "UNIVERSITY_PROGRAM",
    defaultStageCode: "COLLEGE",
  },
  MULTI_CAMPUS_GROUP: {
    ar: {
      entityName: "المجموعة",
      entityTypeLabel: "مجموعة تعليمية متعددة الفروع",
      academicUnits: "المراحل والفروع والبرامج",
      sectionsLabel: "الشعب والفصول",
      leaderTitle: "المدير العام للمجموعة",
      portalTitle: "بوابة الأسرة والطالب",
      dashboardSubtitle: "لوحة إدارة المجموعة التعليمية",
      publicSiteLabel: "موقع المجموعة",
      programSingular: "الصف / البرنامج",
      programPlural: "الصفوف والبرامج",
      allPrograms: "كل الصفوف",
      sectionSingular: "الشعبة",
      sectionPlural: "الشعب",
      allSections: "كل الشعب",
      subjectSingular: "المادة",
      subjectPlural: "المواد الدراسية",
      allSubjects: "كل المواد",
      instructorSingular: "المعلم",
      instructorPlural: "المعلمون",
      allInstructors: "كل المعلمين",
      termSingular: "الفصل الدراسي",
      liveSessionTitle: "الفصول الافتراضية المباشرة",
      startLiveSession: "بدء حصة مباشرة",
      scheduleLiveSession: "+ جدولة حصة مباشرة",
      endLiveSession: "إنهاء الحصة",
      recordLiveSession: "تسجيل الحصة",
      saveRecordingTitle: "حفظ تسجيل الحصة في استوديو الفيديو والمقرر",
      curriculumStudioTitle: "استوديو المناهج والكتب الدراسية",
      curriculumEmptyHint: "اختر منهجاً دراسياً من القائمة أو أضف منهجاً جديداً لإدارة وحداته ومصادره.",
      academicStructureTitle: "إدارة المراحل والصفوف والفروع",
      subjectsStudioTitle: "استوديو المواد الدراسية",
      inventoryStudioTitle: "استوديو المخزون والكتب الدراسية",
      textbooksLabel: "الكتب الدراسية",
      transportLabel: "النقل المدرسي",
      clinicTitle: "العيادة والإرشاد الطلابي",
      walletCanteenTitle: "المحفظة الرقمية ونقاط البيع",
      walletPosTransactionsLabel: "عمليات نقاط البيع",
      campusLifeHubTitle: "الاحتياط والسكن والفعاليات والجودة",
      substitutionsLabel: "تغطية الحصص والبدائل",
      eventsLabel: "فعاليات المجموعة التعليمية",
      behaviorLogLabel: "ملاحظة سلوكية",
      wholeEntityLabel: "كامل المجموعة",
    },
    en: {
      entityName: "Educational Group",
      entityTypeLabel: "Multi-Campus Educational Group",
      academicUnits: "Campuses, Stages & Programs",
      sectionsLabel: "Classes & Sections",
      leaderTitle: "Group Executive Director",
      portalTitle: "Family & Student Portal",
      dashboardSubtitle: "Multi-Campus Group Console",
      publicSiteLabel: "Group Website",
      programSingular: "Grade / Program",
      programPlural: "Grades & Programs",
      allPrograms: "All Grades",
      sectionSingular: "Section",
      sectionPlural: "Sections",
      allSections: "All Sections",
      subjectSingular: "Subject",
      subjectPlural: "Subjects",
      allSubjects: "All Subjects",
      instructorSingular: "Teacher",
      instructorPlural: "Teachers",
      allInstructors: "All Teachers",
      termSingular: "Term",
      liveSessionTitle: "Live Video Classrooms",
      startLiveSession: "Start Live Class",
      scheduleLiveSession: "+ Schedule Live Class",
      endLiveSession: "End Class",
      recordLiveSession: "Record Class",
      saveRecordingTitle: "Save Class Recording to Media Studio & Course",
      curriculumStudioTitle: "Curriculum & Study Resources Studio",
      curriculumEmptyHint: "Select a curriculum or add a new one to manage units and study resources.",
      academicStructureTitle: "Stages, Grades & Campuses",
      subjectsStudioTitle: "Subjects Studio",
      inventoryStudioTitle: "Inventory & Textbooks Studio",
      textbooksLabel: "Textbooks",
      transportLabel: "Campus Transport",
      clinicTitle: "Campus Clinic & Counseling",
      walletCanteenTitle: "Student Wallets & Campus POS",
      walletPosTransactionsLabel: "Campus POS Transactions",
      campusLifeHubTitle: "Substitutions, Housing, Events & QA",
      substitutionsLabel: "Substitute Coverage",
      eventsLabel: "Group Events",
      behaviorLogLabel: "Behavior Log",
      wholeEntityLabel: "Whole Group",
    },
    entityDefiniteAr: "المجموعة",
    entityForAr: "للمجموعة",
    possessiveEntityAr: "مجموعتك التعليمية",
    possessiveEntityEn: "your educational group",
    licensePlaceholder: "MOE-2026-441",
    accreditationPlaceholderAr: "وزارة التربية والتعليم / هيئة الاعتماد",
    accreditationPlaceholderEn: "Ministry of Education / Cognia",
    adminEmailPlaceholder: "director@alruwad.edu.ye",
    exampleNameEn: "Al-Ruwad Educational Group",
    exampleNameAr: "مجموعة الرواد التعليمية",
    exampleSlug: "alruwad-group",
    defaultLevelType: "K12_GRADE",
    defaultStageCode: "PRIMARY",
  },
  TRAINING_INSTITUTE: {
    ar: {
      entityName: "المعهد",
      entityTypeLabel: "معهد تدريبي أو مهني",
      academicUnits: "البرامج والدورات",
      sectionsLabel: "القاعات والمجموعات",
      leaderTitle: "مدير المعهد",
      portalTitle: "بوابة المتدرب والمدرب",
      dashboardSubtitle: "لوحة إدارة المعهد التدريبي",
      publicSiteLabel: "موقع المعهد",
      programSingular: "الدورة",
      programPlural: "الدورات",
      allPrograms: "كل الدورات",
      sectionSingular: "المجموعة / القاعة",
      sectionPlural: "المجموعات والقاعات",
      allSections: "كل المجموعات",
      subjectSingular: "المقرر التدريبي",
      subjectPlural: "المقررات والوحدات",
      allSubjects: "كل المقررات",
      instructorSingular: "المدرب",
      instructorPlural: "المدربون",
      allInstructors: "كل المدربين",
      termSingular: "الفترة التدريبية",
      liveSessionTitle: "قاعات التدريب المباشر",
      startLiveSession: "بدء جلسة مباشرة",
      scheduleLiveSession: "+ جدولة جلسة مباشرة",
      endLiveSession: "إنهاء الجلسة",
      recordLiveSession: "تسجيل الجلسة",
      saveRecordingTitle: "حفظ تسجيل الجلسة في استوديو الفيديو والدورة",
      curriculumStudioTitle: "استوديو الحقائب التدريبية",
      curriculumEmptyHint: "اختر حقيبة تدريبية من القائمة أو أضف حقيبة جديدة لإدارة وحداتها وموادها التدريبية.",
      academicStructureTitle: "إدارة البرامج التدريبية",
      subjectsStudioTitle: "استوديو الوحدات والمقررات التدريبية",
      inventoryStudioTitle: "استوديو المستودع والحقائب التدريبية",
      textbooksLabel: "الحقائب التدريبية",
      transportLabel: "النقل واللوجستيات",
      clinicTitle: "الإسعافات الأولية والإرشاد التدريبي",
      walletCanteenTitle: "محفظة المتدرب والكافتيريا",
      walletPosTransactionsLabel: "عمليات الكافتيريا",
      campusLifeHubTitle: "المدربون البدلاء والفعاليات وضمان الجودة",
      substitutionsLabel: "تغطية الجلسات التدريبية البديلة",
      eventsLabel: "الورش والفعاليات التدريبية",
      behaviorLogLabel: "ملاحظة التزام تدريبي",
      wholeEntityLabel: "كامل المعهد",
    },
    en: {
      entityName: "Training Institute",
      entityTypeLabel: "Training Institute",
      academicUnits: "Programs & Courses",
      sectionsLabel: "Training Rooms & Cohorts",
      leaderTitle: "Institute Director",
      portalTitle: "Trainee & Instructor Portal",
      dashboardSubtitle: "Training Institute Console",
      publicSiteLabel: "Institute Website",
      programSingular: "Program / Course",
      programPlural: "Programs & Courses",
      allPrograms: "All Courses",
      sectionSingular: "Cohort / Room",
      sectionPlural: "Cohorts & Rooms",
      allSections: "All Cohorts",
      subjectSingular: "Module",
      subjectPlural: "Modules",
      allSubjects: "All Modules",
      instructorSingular: "Trainer",
      instructorPlural: "Trainers",
      allInstructors: "All Trainers",
      termSingular: "Training Cycle",
      liveSessionTitle: "Live Training Sessions",
      startLiveSession: "Start Live Session",
      scheduleLiveSession: "+ Schedule Live Session",
      endLiveSession: "End Session",
      recordLiveSession: "Record Session",
      saveRecordingTitle: "Save Session Recording to Media Studio & Course",
      curriculumStudioTitle: "Training Packages Studio",
      curriculumEmptyHint: "Select a training package or add a new one to manage modules and guides.",
      academicStructureTitle: "Training Programs Management",
      subjectsStudioTitle: "Training Modules Studio",
      inventoryStudioTitle: "Inventory & Training Kits Studio",
      textbooksLabel: "Training Manuals",
      transportLabel: "Institute Transport",
      clinicTitle: "First Aid & Trainee Advising",
      walletCanteenTitle: "Trainee Wallet & Café POS",
      walletPosTransactionsLabel: "Café POS Transactions",
      campusLifeHubTitle: "Substitute Trainers, Events & QA",
      substitutionsLabel: "Substitute Session Coverage",
      eventsLabel: "Workshops & Institute Events",
      behaviorLogLabel: "Trainee Conduct / Progress Note",
      wholeEntityLabel: "Whole Institute",
    },
    entityDefiniteAr: "المعهد",
    entityForAr: "للمعهد",
    possessiveEntityAr: "معهدك",
    possessiveEntityEn: "your institute",
    licensePlaceholder: "TVET-2026-441",
    accreditationPlaceholderAr: "وزارة التعليم الفني والتدريب المهني (TVET)",
    accreditationPlaceholderEn: "Technical & Vocational Education Authority (TVET)",
    adminEmailPlaceholder: "director@ibdaa-training.ye",
    exampleNameEn: "Ibdaa Technical Training Institute",
    exampleNameAr: "معهد الإبداع للتدريب التقني",
    exampleSlug: "ibdaa-institute",
    defaultLevelType: "TRAINING_PROGRAM",
    defaultStageCode: "TRAINING",
  },
  KINDERGARTEN_NURSERY: {
    ar: {
      entityName: "الروضة",
      entityTypeLabel: "روضة أطفال أو حضانة",
      academicUnits: "فئات الروضة والتمهيدي",
      sectionsLabel: "الشعب والفصول",
      leaderTitle: "مديرة الروضة",
      portalTitle: "بوابة الأسرة والرعاية",
      dashboardSubtitle: "لوحة إدارة الروضة والحضانة",
      publicSiteLabel: "موقع الروضة",
      programSingular: "الفئة العمرية",
      programPlural: "فئات الروضة",
      allPrograms: "كل الفئات",
      sectionSingular: "القاعة / المجموعة",
      sectionPlural: "القاعات والمجموعات",
      allSections: "كل القاعات",
      subjectSingular: "النشاط",
      subjectPlural: "الأنشطة التعليمية",
      allSubjects: "كل الأنشطة",
      instructorSingular: "المعلمة / المربية",
      instructorPlural: "المعلمات والمربيات",
      allInstructors: "كل المعلمات",
      termSingular: "الفصل الدراسي",
      liveSessionTitle: "اللقاءات المباشرة",
      startLiveSession: "بدء لقاء مباشر",
      scheduleLiveSession: "+ جدولة لقاء مباشر",
      endLiveSession: "إنهاء اللقاء",
      recordLiveSession: "تسجيل اللقاء",
      saveRecordingTitle: "حفظ تسجيل اللقاء في استوديو الفيديو",
      curriculumStudioTitle: "استوديو الأنشطة وبرامج الطفولة المبكرة",
      curriculumEmptyHint: "اختر برنامجاً من القائمة أو أضف خطة أنشطة جديدة للروضة والتمهيدي.",
      academicStructureTitle: "إدارة فئات الروضة والقاعات",
      subjectsStudioTitle: "استوديو الأنشطة التعليمية",
      inventoryStudioTitle: "استوديو مستلزمات وقصص الروضة",
      textbooksLabel: "القصص والوسائل التعليمية",
      transportLabel: "نقل الروضة",
      clinicTitle: "عيادة الطفولة والرعاية الصحية",
      walletCanteenTitle: "محفظة الطفل والوجبات الصحية",
      walletPosTransactionsLabel: "عمليات الوجبات والأنشطة",
      campusLifeHubTitle: "المربيات البديلات والفعاليات والجودة",
      substitutionsLabel: "تغطية المربيات البديلات",
      eventsLabel: "فعاليات وأنشطة الروضة",
      behaviorLogLabel: "ملاحظة رعاية وسلوك",
      wholeEntityLabel: "كامل الروضة",
    },
    en: {
      entityName: "Kindergarten",
      entityTypeLabel: "Kindergarten / Nursery",
      academicUnits: "Early Years & KG Levels",
      sectionsLabel: "Classrooms & Groups",
      leaderTitle: "Kindergarten Principal",
      portalTitle: "Family & Child Portal",
      dashboardSubtitle: "Kindergarten Admin Console",
      publicSiteLabel: "Kindergarten Site",
      programSingular: "Age Group",
      programPlural: "Age Groups",
      allPrograms: "All Age Groups",
      sectionSingular: "Classroom / Group",
      sectionPlural: "Classrooms & Groups",
      allSections: "All Classrooms",
      subjectSingular: "Activity",
      subjectPlural: "Activities",
      allSubjects: "All Activities",
      instructorSingular: "Educator",
      instructorPlural: "Educators",
      allInstructors: "All Educators",
      termSingular: "Term",
      liveSessionTitle: "Live Parent & Activity Sessions",
      startLiveSession: "Start Live Session",
      scheduleLiveSession: "+ Schedule Session",
      endLiveSession: "End Session",
      recordLiveSession: "Record Session",
      saveRecordingTitle: "Save Session Recording to Media Studio",
      curriculumStudioTitle: "Early Childhood Activities Studio",
      curriculumEmptyHint: "Select an early years program or add a new activity plan.",
      academicStructureTitle: "Early Childhood Rooms Management",
      subjectsStudioTitle: "Activities Studio",
      inventoryStudioTitle: "Kindergarten Supplies & Kits Studio",
      textbooksLabel: "Storybooks & Kits",
      transportLabel: "Kindergarten Transport",
      clinicTitle: "Child Health & Nursery Clinic",
      walletCanteenTitle: "Child Wallet & Meals Plan",
      walletPosTransactionsLabel: "Meal & Activity Transactions",
      campusLifeHubTitle: "Educator Coverage, Events & QA",
      substitutionsLabel: "Substitute Educator Coverage",
      eventsLabel: "Kindergarten Events",
      behaviorLogLabel: "Care & Behavior Note",
      wholeEntityLabel: "Whole Kindergarten",
    },
    entityDefiniteAr: "الروضة",
    entityForAr: "للروضة",
    possessiveEntityAr: "روضتك",
    possessiveEntityEn: "your kindergarten",
    licensePlaceholder: "MOE-KG-2026-441",
    accreditationPlaceholderAr: "وزارة التربية والتعليم — إدارة رياض الأطفال",
    accreditationPlaceholderEn: "Early Childhood Education Directorate",
    adminEmailPlaceholder: "director@futurebuds.ye",
    exampleNameEn: "Future Buds Kindergarten",
    exampleNameAr: "روضة براعم المستقبل",
    exampleSlug: "future-buds-kg",
    defaultLevelType: "EARLY_CHILDHOOD",
    defaultStageCode: "PRE_K",
  },
};

export function getInstitutionTerms(
  institutionType?: string | null,
  locale: Locale = "ar",
): InstitutionTerms {
  const canonical = normalizeInstitutionType(institutionType);
  const entry = TERMS_BY_TYPE[canonical];
  const localized = locale === "en" ? entry.en : entry.ar;
  return {
    type: canonical,
    ...localized,
    entityDefiniteAr: entry.entityDefiniteAr,
    entityForAr: entry.entityForAr,
    possessiveEntityAr: entry.possessiveEntityAr,
    possessiveEntityEn: entry.possessiveEntityEn,
    licensePlaceholder: entry.licensePlaceholder,
    accreditationPlaceholderAr: entry.accreditationPlaceholderAr,
    accreditationPlaceholderEn: entry.accreditationPlaceholderEn,
    adminEmailPlaceholder: entry.adminEmailPlaceholder,
    exampleNameEn: entry.exampleNameEn,
    exampleNameAr: entry.exampleNameAr,
    exampleSlug: entry.exampleSlug,
    defaultLevelType: entry.defaultLevelType,
    defaultStageCode: entry.defaultStageCode,
  };
}

export interface SectorPortalMeta {
  type: CanonicalInstitutionType;
  icon: string;
  portalButtonAr: string;
  portalButtonEn: string;
  badgeAr: string;
  badgeEn: string;
  badgeClass: string;
}

export function getSectorPortalMeta(institutionType?: string | null): SectorPortalMeta {
  const canonical = normalizeInstitutionType(institutionType);
  switch (canonical) {
    case "COLLEGE_UNIVERSITY":
      return {
        type: canonical,
        icon: "🏛️",
        portalButtonAr: "🏛️ فتح لوحة الجامعة",
        portalButtonEn: "Open University Portal",
        badgeAr: "جامعة / كلية أكاديمية",
        badgeEn: "University / College",
        badgeClass:
          "bg-purple-100 text-purple-800 dark:bg-purple-500/20 dark:text-purple-200",
      };
    case "TRAINING_INSTITUTE":
      return {
        type: canonical,
        icon: "🏢",
        portalButtonAr: "🏢 فتح لوحة المعهد",
        portalButtonEn: "Open Institute Portal",
        badgeAr: "معهد تدريب وتأهيل",
        badgeEn: "Training Institute",
        badgeClass:
          "bg-sky-100 text-sky-800 dark:bg-sky-500/20 dark:text-sky-200",
      };
    case "KINDERGARTEN_NURSERY":
      return {
        type: canonical,
        icon: "🧸",
        portalButtonAr: "🧸 فتح لوحة الروضة",
        portalButtonEn: "Open Nursery Portal",
        badgeAr: "روضة وحضانة أطفال",
        badgeEn: "Kindergarten & Nursery",
        badgeClass:
          "bg-pink-100 text-pink-800 dark:bg-pink-500/20 dark:text-pink-200",
      };
    case "MULTI_CAMPUS_GROUP":
      return {
        type: canonical,
        icon: "🏫",
        portalButtonAr: "🏫 فتح لوحة المجموعة",
        portalButtonEn: "Open Group Portal",
        badgeAr: "مجموعة تعليمية متعددة الفروع",
        badgeEn: "Multi-Campus Group",
        badgeClass:
          "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200",
      };
    case "K12_SCHOOL":
    default:
      return {
        type: "K12_SCHOOL",
        icon: "🏫",
        portalButtonAr: "🏫 فتح لوحة المدرسة",
        portalButtonEn: "Open School Portal",
        badgeAr: "مدرسة تعليم عام (K-12)",
        badgeEn: "K-12 School",
        badgeClass:
          "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200",
      };
  }
}

export const SUPER_ADMIN_SECTOR_FILTER_OPTIONS: Array<{
  value: "" | CanonicalInstitutionType;
  labelAr: string;
  labelEn: string;
}> = [
  { value: "", labelAr: "جميع القطاعات التعليمية", labelEn: "All Educational Sectors" },
  { value: "COLLEGE_UNIVERSITY", labelAr: "🏛️ الجامعات والكليات", labelEn: "🏛️ Universities & Colleges" },
  { value: "K12_SCHOOL", labelAr: "🏫 مدارس التعليم العام (K-12)", labelEn: "🏫 K-12 Schools" },
  { value: "TRAINING_INSTITUTE", labelAr: "🏢 معاهد التدريب والتأهيل", labelEn: "🏢 Training Institutes" },
  { value: "KINDERGARTEN_NURSERY", labelAr: "🧸 الروضات والحضانات", labelEn: "🧸 Kindergartens & Nurseries" },
  { value: "MULTI_CAMPUS_GROUP", labelAr: "🌐 المجموعات التعليمية متعددة الفروع", labelEn: "🌐 Multi-Campus Groups" },
];
