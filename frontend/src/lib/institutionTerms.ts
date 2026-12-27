import type { Locale } from "./i18n";

export type CanonicalInstitutionType =
  | "K12_SCHOOL"
  | "COLLEGE_UNIVERSITY"
  | "MULTI_CAMPUS_GROUP"
  | "TRAINING_INSTITUTE"
  | "KINDERGARTEN_NURSERY";

export type LegacyInstitutionType = "K12" | "COLLEGE" | "MULTI_CAMPUS";

export type InstitutionTypeCode = CanonicalInstitutionType | LegacyInstitutionType;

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

export interface InstitutionTerms {
  type: CanonicalInstitutionType;
  entityName: string;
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

interface TermDictionaryEntry {
  ar: Omit<InstitutionTerms, "type" | "adminEmailPlaceholder" | "exampleNameEn" | "exampleNameAr" | "exampleSlug">;
  en: Omit<InstitutionTerms, "type" | "adminEmailPlaceholder" | "exampleNameEn" | "exampleNameAr" | "exampleSlug">;
  adminEmailPlaceholder: string;
  exampleNameEn: string;
  exampleNameAr: string;
  exampleSlug: string;
}

const TERMS_BY_TYPE: Record<CanonicalInstitutionType, TermDictionaryEntry> = {
  K12_SCHOOL: {
    ar: {
      entityName: "مدرسة",
      entityTypeLabel: "مدرسة تعليم عام (K-12)",
      academicUnits: "المراحل والصفوف",
      sectionsLabel: "الشعب والفصول",
      leaderTitle: "مدير المدرسة",
      portalTitle: "بوابة الأسرة والطالب",
      dashboardSubtitle: "لوحة إدارة المدرسة",
      publicSiteLabel: "موقع المدرسة",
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
    },
    adminEmailPlaceholder: "principal@alamal.edu.ye",
    exampleNameEn: "Al-Amal International School",
    exampleNameAr: "مدارس الأمل الدولية",
    exampleSlug: "alamal-school",
  },
  COLLEGE_UNIVERSITY: {
    ar: {
      entityName: "كلية أو جامعة",
      entityTypeLabel: "كلية أو جامعة",
      academicUnits: "الكليات والتخصصات",
      sectionsLabel: "القاعات والمجموعات",
      leaderTitle: "رئيس الجامعة / العميد",
      portalTitle: "بوابة الطالب والأكاديمي",
      dashboardSubtitle: "لوحة إدارة الجامعة والكلية",
      publicSiteLabel: "موقع الجامعة",
    },
    en: {
      entityName: "College / University",
      entityTypeLabel: "College / University",
      academicUnits: "Faculties & Majors",
      sectionsLabel: "Lecture Halls & Cohorts",
      leaderTitle: "University President / Dean",
      portalTitle: "Student & Academic Portal",
      dashboardSubtitle: "University & College Console",
      publicSiteLabel: "University Site",
    },
    adminEmailPlaceholder: "dean@mustaqbal.edu.ye",
    exampleNameEn: "Al-Mustaqbal University",
    exampleNameAr: "جامعة المستقبل الأهلية",
    exampleSlug: "mustaqbal-uni",
  },
  MULTI_CAMPUS_GROUP: {
    ar: {
      entityName: "مجموعة تعليمية",
      entityTypeLabel: "مجموعة تعليمية متعددة الفروع",
      academicUnits: "المراحل والفروع والبرامج",
      sectionsLabel: "الشعب والفصول",
      leaderTitle: "المدير العام للمجموعة",
      portalTitle: "بوابة الأسرة والطالب",
      dashboardSubtitle: "لوحة إدارة المجموعة التعليمية",
      publicSiteLabel: "موقع المجموعة",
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
    },
    adminEmailPlaceholder: "director@alruwad.edu.ye",
    exampleNameEn: "Al-Ruwad Educational Group",
    exampleNameAr: "مجموعة الرواد التعليمية",
    exampleSlug: "alruwad-group",
  },
  TRAINING_INSTITUTE: {
    ar: {
      entityName: "معهد تدريبي",
      entityTypeLabel: "معهد تدريبي أو مهني",
      academicUnits: "البرامج والدورات",
      sectionsLabel: "القاعات والمجموعات",
      leaderTitle: "مدير المعهد",
      portalTitle: "بوابة المتدرب والمدرب",
      dashboardSubtitle: "لوحة إدارة المعهد التدريبي",
      publicSiteLabel: "موقع المعهد",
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
    },
    adminEmailPlaceholder: "director@ibdaa-training.ye",
    exampleNameEn: "Ibdaa Technical Training Institute",
    exampleNameAr: "معهد الإبداع للتدريب التقني",
    exampleSlug: "ibdaa-institute",
  },
  KINDERGARTEN_NURSERY: {
    ar: {
      entityName: "روضة",
      entityTypeLabel: "روضة أطفال أو حضانة",
      academicUnits: "المستويات والتمهيدي",
      sectionsLabel: "الشعب والفصول",
      leaderTitle: "مديرة الروضة",
      portalTitle: "بوابة الأسرة والطالب",
      dashboardSubtitle: "لوحة إدارة الروضة",
      publicSiteLabel: "موقع الروضة",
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
    },
    adminEmailPlaceholder: "director@futurebuds.ye",
    exampleNameEn: "Future Buds Kindergarten",
    exampleNameAr: "روضة براعم المستقبل",
    exampleSlug: "future-buds-kg",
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
    adminEmailPlaceholder: entry.adminEmailPlaceholder,
    exampleNameEn: entry.exampleNameEn,
    exampleNameAr: entry.exampleNameAr,
    exampleSlug: entry.exampleSlug,
  };
}
