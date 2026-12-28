"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  clientApiFetch,
  sanitizePublicAssetUrl,
  type SchoolLandingData,
} from "@/lib/api";
import { useLocale, type SchoolBranding } from "@/lib/i18n";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import PanoramicDeckLanding from "@/components/shared/PanoramicDeckLanding";
import {
  buildDefaultNextTenantDeck,
  type NextLandingMotionConfig,
} from "@/lib/phaseE91LandingMotionApi";

type UniversitySectionTab =
  | "HOME"
  | "PROGRAMS"
  | "ADMISSION"
  | "REQUIREMENTS"
  | "TRACK"
  | "PORTAL_LOGIN";

type HsStream = "SCIENTIFIC" | "LITERARY" | "TECHNICAL";

interface PublicSpecialization {
  id: string;
  faculty_id: string;
  faculty_code: string;
  faculty_name_ar: string;
  faculty_name_en: string;
  program_grade_id: string | null;
  code: string;
  name_ar: string;
  name_en: string;
  degree_level: string;
  allowed_high_school_streams: HsStream[];
  min_high_school_gpa: number;
  total_credit_hours: number;
  credit_hour_fee: number;
  annual_tuition_fee: number;
  seat_capacity: number;
}

interface PublicFaculty {
  id: string;
  code: string;
  name_ar: string;
  name_en: string;
  dean_name_ar?: string | null;
  dean_name_en?: string | null;
  description_ar?: string | null;
  description_en?: string | null;
  specializations: PublicSpecialization[];
}

interface RequiredDocument {
  category: string;
  title_en: string;
  title_ar: string;
  is_mandatory: boolean;
}

interface UploadedDocMeta {
  url: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  document_type?: string;
}

interface TrackedApplication {
  application_no: string;
  academic_year_label: string;
  applicant_name_ar: string;
  full_name_en?: string | null;
  high_school_percentage: number;
  high_school_stream: string;
  eligibility_passed: boolean;
  status: string;
  issued_academic_no?: string | null;
  specialization_name_ar: string;
  specialization_name_en: string;
  faculty_name_ar: string;
  faculty_name_en: string;
  reviewer_notes?: string | null;
  created_at?: string | null;
}

export interface YemeniUniversityPublicPortalProps {
  brand: Pick<
    SchoolBranding,
    | "slug"
    | "brand_name_en"
    | "brand_name_ar"
    | "logo_light_url"
    | "login_banner_url"
    | "primary_color"
    | "secondary_color"
    | "accent_color"
    | "hide_platform_branding"
  >;
  page: SchoolLandingData;
  motionConfig?: NextLandingMotionConfig;
}

const STREAM_LABELS: Record<HsStream, { ar: string; en: string }> = {
  SCIENTIFIC: { ar: "علمي", en: "Scientific" },
  LITERARY: { ar: "أدبي", en: "Literary" },
  TECHNICAL: { ar: "تقني / مهني", en: "Technical" },
};

const APP_STATUS_LABELS: Record<string, { ar: string; en: string; cls: string }> = {
  SUBMITTED: {
    ar: "تم الاستلام — قيد الفرز",
    en: "Submitted",
    cls: "bg-sky-100 text-sky-800 border-sky-200 dark:bg-sky-950/60 dark:text-sky-200 dark:border-sky-800",
  },
  UNDER_REVIEW: {
    ar: "قيد المراجعة الأكاديمية",
    en: "Under Review",
    cls: "bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-200 dark:border-amber-800",
  },
  ACCEPTED: {
    ar: "مقبول مبدئياً",
    en: "Accepted",
    cls: "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-200 dark:border-emerald-800",
  },
  PROVISIONED_STUDENT: {
    ar: "مقبول نهائياً — تم إصدار الرقم الأكاديمي",
    en: "Provisioned — Academic ID Issued",
    cls: "bg-emerald-100 text-emerald-900 border-emerald-300 dark:bg-emerald-950/70 dark:text-emerald-200 dark:border-emerald-700",
  },
  REJECTED: {
    ar: "مرفوض",
    en: "Rejected",
    cls: "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-200 dark:border-rose-800",
  },
};

export default function YemeniUniversityPublicPortal({
  brand: propBrand,
  page,
  motionConfig,
}: YemeniUniversityPublicPortalProps) {
  const router = useRouter();
  const ctx = useLocale();
  const locale = ctx.locale;
  const brand = propBrand ?? ctx.brand;
  const isAr = locale === "ar";
  const dir = isAr ? "rtl" : "ltr";

  const universityName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const rawLogo =
    brand.logo_light_url &&
    !brand.logo_light_url.endsWith("/default-school-logo.svg") &&
    !brand.logo_light_url.endsWith("/logo-light.svg")
      ? brand.logo_light_url
      : "/brand/eduerp-logo.png";
  const safeLogoUrl = sanitizePublicAssetUrl(rawLogo) || "/brand/eduerp-logo.png";
  const resolvedMotionConfig =
    motionConfig ??
    buildDefaultNextTenantDeck(
      brand.slug || "university",
      brand.brand_name_en,
      brand.brand_name_ar,
    );

  const [activeTab, setActiveTab] = useState<UniversitySectionTab>("HOME");

  // Live catalog state
  const [faculties, setFaculties] = useState<PublicFaculty[]>([]);
  const [specializations, setSpecializations] = useState<PublicSpecialization[]>([]);
  const [requiredDocs, setRequiredDocs] = useState<RequiredDocument[]>([]);
  const [currencyCode, setCurrencyCode] = useState("USD");
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogFilterStream, setCatalogFilterStream] = useState<"ALL" | HsStream>("ALL");
  const [catalogSearch, setCatalogSearch] = useState("");

  // Admission form state
  const [firstNameAr, setFirstNameAr] = useState("");
  const [lastNameAr, setLastNameAr] = useState("");
  const [fullNameEn, setFullNameEn] = useState("");
  const [phoneWhatsapp, setPhoneWhatsapp] = useState("");
  const [email, setEmail] = useState("");
  const [nationalIdNo, setNationalIdNo] = useState("");
  const [hsSeatNo, setHsSeatNo] = useState("");
  const [hsGradYear, setHsGradYear] = useState("2026");
  const [hsStream, setHsStream] = useState<HsStream>("SCIENTIFIC");
  const [hsPercentage, setHsPercentage] = useState("");
  const [hsSchoolName, setHsSchoolName] = useState("");
  const [selectedSpecId, setSelectedSpecId] = useState("");
  const [secondarySpecId, setSecondarySpecId] = useState("");
  const [uploadedDocs, setUploadedDocs] = useState<UploadedDocMeta[]>([]);
  const [uploadingDoc, setUploadingDoc] = useState(false);
  const [admissionSubmitting, setAdmissionSubmitting] = useState(false);
  const [admissionError, setAdmissionError] = useState<string | null>(null);
  const [submittedAppNo, setSubmittedAppNo] = useState<string | null>(null);
  const [serverEligibility, setServerEligibility] = useState<{
    eligible: boolean;
    reasons_ar: string[];
    reasons_en: string[];
  } | null>(null);

  // Track application state
  const [trackAppNo, setTrackAppNo] = useState("");
  const [trackPhone, setTrackPhone] = useState("");
  const [trackLoading, setTrackLoading] = useState(false);
  const [trackError, setTrackError] = useState<string | null>(null);
  const [trackedResult, setTrackedResult] = useState<TrackedApplication | null>(null);

  // Electronic Student Portal Login + First-Login Forced Password Modal
  const [academicId, setAcademicId] = useState("");
  const [portalPassword, setPortalPassword] = useState("");
  const [portalRole, setPortalRole] = useState<"STUDENT" | "TEACHER" | "ADMIN">("STUDENT");
  const [loginBusy, setLoginBusy] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);
  const [forcePasswordModal, setForcePasswordModal] = useState<{
    open: boolean;
    roles: string[];
    displayName: string;
  }>({ open: false, roles: [], displayName: "" });
  const [newPersonalPassword, setNewPersonalPassword] = useState("");
  const [confirmPersonalPassword, setConfirmPersonalPassword] = useState("");
  const [activateBusy, setActivateBusy] = useState(false);
  const [activateError, setActivateError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setCatalogLoading(true);
    clientApiFetch<{
      currency_code?: string;
      faculties: PublicFaculty[];
      specializations: PublicSpecialization[];
      required_documents: RequiredDocument[];
    }>("/api/v1/higher-ed/public/faculties-programs", { locale })
      .then((res) => {
        if (cancelled) return;
        setFaculties(Array.isArray(res.faculties) ? res.faculties : []);
        setSpecializations(Array.isArray(res.specializations) ? res.specializations : []);
        setRequiredDocs(Array.isArray(res.required_documents) ? res.required_documents : []);
        if (res.currency_code) setCurrencyCode(res.currency_code);
      })
      .catch(() => {
        // Keep empty state gracefully
      })
      .finally(() => {
        if (!cancelled) setCatalogLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [locale]);

  const parsedGpa = parseFloat(hsPercentage || "0");
  const selectedSpec = useMemo(
    () => specializations.find((s) => s.id === selectedSpecId) || null,
    [specializations, selectedSpecId],
  );

  // Instant client-side MOHE eligibility feedback
  const instantEligibility = useMemo(() => {
    if (!selectedSpec || !hsPercentage || Number.isNaN(parsedGpa)) return null;
    const gpaOk = parsedGpa >= selectedSpec.min_high_school_gpa;
    const streamOk = selectedSpec.allowed_high_school_streams.includes(hsStream);
    return {
      eligible: gpaOk && streamOk,
      gpaOk,
      streamOk,
    };
  }, [selectedSpec, hsPercentage, parsedGpa, hsStream]);

  // Live backend MOHE eligibility verification when user selects spec + GPA
  useEffect(() => {
    if (!selectedSpecId || !hsPercentage || Number.isNaN(parsedGpa) || parsedGpa < 40 || parsedGpa > 100) {
      setServerEligibility(null);
      return;
    }
    const timer = setTimeout(() => {
      clientApiFetch<{ eligible: boolean; reasons_ar: string[]; reasons_en: string[] }>(
        "/api/v1/higher-ed/public/admissions/check-eligibility",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            specialization_id: selectedSpecId,
            high_school_percentage: parsedGpa,
            high_school_stream: hsStream,
          }),
        },
      )
        .then((res) => setServerEligibility(res))
        .catch(() => setServerEligibility(null));
    }, 250);
    return () => clearTimeout(timer);
  }, [selectedSpecId, hsPercentage, parsedGpa, hsStream, locale]);

  async function handleDocumentUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingDoc(true);
    setAdmissionError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const uploaded = await clientApiFetch<UploadedDocMeta>(
        "/api/v1/higher-ed/public/admissions/upload-document?document_type=HIGH_SCHOOL_CERT",
        {
          method: "POST",
          locale,
          body: fd,
        },
      );
      setUploadedDocs((prev) => [...prev, uploaded]);
    } catch (err: unknown) {
      setAdmissionError(err instanceof Error ? err.message : isAr ? "فشل رفع الوثيقة." : "Document upload failed.");
    } finally {
      setUploadingDoc(false);
      e.target.value = "";
    }
  }

  async function handleAdmissionSubmit(e: React.FormEvent) {
    e.preventDefault();
    setAdmissionError(null);
    setSubmittedAppNo(null);
    if (!selectedSpecId) {
      setAdmissionError(isAr ? "يرجى اختيار التخصص المطلوب." : "Please select a specialization.");
      return;
    }
    setAdmissionSubmitting(true);
    try {
      const res = await clientApiFetch<{ application_no: string }>(
        "/api/v1/higher-ed/public/admissions/apply",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            academic_year_label: "2026-2027",
            first_name_ar: firstNameAr.trim(),
            last_name_ar: lastNameAr.trim(),
            full_name_en: fullNameEn.trim() || undefined,
            phone_whatsapp: phoneWhatsapp.trim(),
            email: email.trim() || undefined,
            national_id_no: nationalIdNo.trim() || undefined,
            high_school_seat_no: hsSeatNo.trim() || undefined,
            high_school_grad_year: Number(hsGradYear) || 2026,
            high_school_percentage: parsedGpa,
            high_school_stream: hsStream,
            high_school_name: hsSchoolName.trim() || undefined,
            primary_specialization_id: selectedSpecId,
            secondary_specialization_id: secondarySpecId || undefined,
            documents_json: uploadedDocs,
          }),
        },
      );
      setSubmittedAppNo(res.application_no);
      setTrackAppNo(res.application_no);
      setTrackPhone(phoneWhatsapp.trim());
    } catch (err: unknown) {
      setAdmissionError(err instanceof Error ? err.message : isAr ? "تعذر تقديم الطلب." : "Submission failed.");
    } finally {
      setAdmissionSubmitting(false);
    }
  }

  async function handleTrackLookup(e: React.FormEvent) {
    e.preventDefault();
    setTrackError(null);
    setTrackedResult(null);
    setTrackLoading(true);
    try {
      const qs = new URLSearchParams({
        application_no: trackAppNo.trim(),
        phone: trackPhone.trim(),
      });
      const res = await clientApiFetch<TrackedApplication>(
        `/api/v1/higher-ed/public/admissions/track?${qs.toString()}`,
        { locale },
      );
      setTrackedResult(res);
    } catch (err: unknown) {
      setTrackError(
        err instanceof Error
          ? err.message
          : isAr
            ? "لم يتم العثور على طلب مطابق لرقم الاستمارة والهاتف."
            : "No matching admission application was found.",
      );
    } finally {
      setTrackLoading(false);
    }
  }

  async function handlePortalLogin(e: React.FormEvent) {
    e.preventDefault();
    setLoginError(null);
    setLoginBusy(true);
    try {
      const res = await clientApiFetch<{
        must_change_password?: boolean;
        user: { roles: string[]; full_name_ar?: string; full_name_en?: string; must_change_password?: boolean };
      }>("/api/v1/auth/login", {
        method: "POST",
        locale,
        body: JSON.stringify({
          identifier: academicId.trim(),
          password: portalPassword,
          role: portalRole,
        }),
      });

      const mustChange = Boolean(res.must_change_password || res.user?.must_change_password);
      const roles = res.user?.roles || [];
      if (mustChange) {
        setForcePasswordModal({
          open: true,
          roles,
          displayName: (isAr ? res.user?.full_name_ar : res.user?.full_name_en) || academicId,
        });
        return;
      }

      const isStudentOnly = roles.length > 0 && roles.every((r) => r === "STUDENT" || r === "PARENT");
      router.push(isStudentOnly ? "/portal" : "/dashboard");
    } catch (err: unknown) {
      setLoginError(err instanceof Error ? err.message : isAr ? "بيانات الدخول غير صحيحة." : "Invalid credentials.");
    } finally {
      setLoginBusy(false);
    }
  }

  async function handleCompleteFirstLoginPassword(e: React.FormEvent) {
    e.preventDefault();
    setActivateError(null);
    if (newPersonalPassword !== confirmPersonalPassword) {
      setActivateError(isAr ? "كلمتا المرور غير متطابقتين." : "Passwords do not match.");
      return;
    }
    setActivateBusy(true);
    try {
      await clientApiFetch("/api/v1/auth/complete-first-login-password", {
        method: "POST",
        locale,
        body: JSON.stringify({ new_password: newPersonalPassword }),
      });
      const roles = forcePasswordModal.roles;
      setForcePasswordModal({ open: false, roles: [], displayName: "" });
      const isStudentOnly = roles.length > 0 && roles.every((r) => r === "STUDENT" || r === "PARENT");
      router.push(isStudentOnly ? "/portal" : "/dashboard");
    } catch (err: unknown) {
      setActivateError(err instanceof Error ? err.message : isAr ? "تعذر تفعيل كلمة المرور." : "Password activation failed.");
    } finally {
      setActivateBusy(false);
    }
  }

  const filteredFaculties = useMemo(() => {
    const q = catalogSearch.trim().toLowerCase();
    return faculties
      .map((fac) => ({
        ...fac,
        specializations: fac.specializations.filter((sp) => {
          if (catalogFilterStream !== "ALL" && !sp.allowed_high_school_streams.includes(catalogFilterStream)) {
            return false;
          }
          if (!q) return true;
          return (
            sp.name_ar.toLowerCase().includes(q) ||
            sp.name_en.toLowerCase().includes(q) ||
            sp.code.toLowerCase().includes(q) ||
            fac.name_ar.toLowerCase().includes(q) ||
            fac.name_en.toLowerCase().includes(q)
          );
        }),
      }))
      .filter((f) => f.specializations.length > 0);
  }, [faculties, catalogFilterStream, catalogSearch]);

  const navItems: Array<{ id: UniversitySectionTab; ar: string; en: string }> = [
    { id: "HOME", ar: "الرئيسية", en: "Home" },
    { id: "PROGRAMS", ar: "الكليات والتخصصات ومعدلات القبول", en: "Faculties & Majors" },
    { id: "ADMISSION", ar: "التسجيل الإلكتروني (القبول)", en: "Online Admission" },
    { id: "REQUIREMENTS", ar: "شروط القبول والوثائق", en: "Admission Rules" },
    { id: "TRACK", ar: "تتبع طلب القبول", en: "Track Application" },
    { id: "PORTAL_LOGIN", ar: "بوابة الطالب الإلكترونية", en: "Student Portal" },
  ];

  const effectiveEligible =
    serverEligibility !== null ? serverEligibility.eligible : instantEligibility?.eligible ?? true;

  return (
    <div dir={dir} data-landing-scope="tenant" data-institution-portal="university" className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* University Mega-Header */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95">
        <div className="mx-auto max-w-7xl px-4 py-3">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <button
              type="button"
              onClick={() => setActiveTab("HOME")}
              style={{ color: "var(--brand-primary)" }}
              className="flex items-center gap-3 text-start"
            >
              {safeLogoUrl && (
                <img
                  src={safeLogoUrl}
                  alt={universityName}
                  referrerPolicy="no-referrer"
                  onError={(e) => {
                    const img = e.currentTarget;
                    if (!img.dataset.fallback) {
                      img.dataset.fallback = "1";
                      img.src = "/brand/eduerp-logo-128.png";
                    }
                  }}
                  className="h-10 w-auto rounded-lg object-contain"
                />
              )}
              <div>
                <div className="text-base font-extrabold leading-tight md:text-lg">{universityName}</div>
                <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "البوابة الجامعية الموحدة للقبول والتسجيل وشؤون الطلاب"
                    : "Unified University Portal, MOHE Admissions & Student Services"}
                </div>
              </div>
            </button>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={ctx.toggleLocale}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                {isAr ? "English" : "العربية"}
              </button>
              <NextThemeSwitcher compact />
              <Link
                href="/apply"
                className="hidden rounded-full border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-bold text-indigo-700 transition hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300 sm:inline-flex"
              >
                {isAr ? "التقديم الإلكتروني (/apply)" : "Apply Online"}
              </Link>
              <Link
                href="/login"
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-full px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:opacity-90"
              >
                {isAr ? "دخول الإدارة والهيئة" : "Staff Login"}
              </Link>
            </div>
          </div>

          <nav
            aria-label={isAr ? "قائمة الجامعة الرئيسية" : "University Navigation"}
            className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2.5 dark:border-slate-800"
          >
            {navItems.map((item) => {
              const active = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setActiveTab(item.id)}
                  style={active ? { backgroundColor: "var(--brand-primary)" } : undefined}
                  className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                    active
                      ? "text-white shadow-xs"
                      : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
                  }`}
                >
                  {isAr ? item.ar : item.en}
                </button>
              );
            })}
            <Link
              href="/apply"
              className="rounded-lg border border-sky-300 bg-sky-50 px-3 py-1.5 text-xs font-extrabold text-sky-800 transition hover:bg-sky-100 dark:border-sky-700 dark:bg-sky-950/40 dark:text-sky-300"
            >
              🎓 {isAr ? "استمارة القبول المباشر" : "Direct Application"}
            </Link>
            <Link
              href="/verify"
              className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-extrabold text-emerald-800 transition hover:bg-emerald-100 dark:border-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300"
            >
              ✓ {isAr ? "التحقق من الشهادات" : "Verify Certificate"}
            </Link>
            <Link
              href="/portal"
              className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-1.5 text-xs font-bold text-slate-700 transition hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
            >
              {isAr ? "بوابة الطالب" : "Student Portal"}
            </Link>
            <Link
              href="/for-teams"
              className="rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-xs font-extrabold text-indigo-800 transition hover:bg-indigo-100 dark:border-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300"
            >
              🏢 {isAr ? "تدريب المؤسسات والفرق" : "For Teams"}
            </Link>
          </nav>
        </div>
      </header>

      {/* HOME TAB */}
      {activeTab === "HOME" && (
        <div>
          <PanoramicDeckLanding
            config={resolvedMotionConfig}
            locale={locale}
            scope="tenant"
            brandLogoUrl={safeLogoUrl}
            brandName={universityName}
            secondaryCta={{
              labelEn: "Electronic Student Portal",
              labelAr: "بوابة الطالب الإلكترونية",
              href: "/login",
            }}
          />

          {/* Quick University Action Strip */}
          <section className="mx-auto -mt-8 relative z-10 max-w-6xl px-4">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <button
                type="button"
                onClick={() => setActiveTab("ADMISSION")}
                style={{ borderTopColor: "var(--brand-primary)" }}
                className="rounded-2xl border border-slate-200 border-t-4 bg-white p-5 text-start shadow-md transition hover:-translate-y-0.5 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="text-xs font-bold uppercase tracking-wider text-sky-600 dark:text-sky-400">
                  {isAr ? "القبول والتنسيق" : "MOHE Admissions"}
                </div>
                <div className="mt-1 text-base font-extrabold">
                  {isAr ? "التسجيل الإلكتروني الفوري" : "Apply Online Now"}
                </div>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "تحقق فوري من معدل الثانوية والقسم واحصل على رقم استمارة."
                    : "Instant GPA & stream check with trackable application ID."}
                </p>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("PROGRAMS")}
                style={{ borderTopColor: "var(--brand-secondary)" }}
                className="rounded-2xl border border-slate-200 border-t-4 bg-white p-5 text-start shadow-md transition hover:-translate-y-0.5 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="text-xs font-bold uppercase tracking-wider text-teal-600 dark:text-teal-400">
                  {isAr ? `${faculties.length} كليات • ${specializations.length} تخصصاً` : `${faculties.length} Faculties • ${specializations.length} Majors`}
                </div>
                <div className="mt-1 text-base font-extrabold">
                  {isAr ? "الكليات ومعدلات القبول" : "Faculties & Min GPAs"}
                </div>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "استعرض التخصصات الطبية والهندسية والإدارية والساعات المعتمدة."
                    : "Explore Medical, Engineering, AI, Cybersecurity & Business programs."}
                </p>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("TRACK")}
                style={{ borderTopColor: "var(--brand-accent)" }}
                className="rounded-2xl border border-slate-200 border-t-4 bg-white p-5 text-start shadow-md transition hover:-translate-y-0.5 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="text-xs font-bold uppercase tracking-wider text-amber-600 dark:text-amber-400">
                  {isAr ? "متابعة الاستمارة" : "Application Status"}
                </div>
                <div className="mt-1 text-base font-extrabold">
                  {isAr ? "تتبع طلب القبول" : "Track Your Application"}
                </div>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "استعلم عن حالة القبول واستلم الرقم الأكاديمي الموحد فور الاعتماد."
                    : "Check review progress and receive your issued Academic ID."}
                </p>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("PORTAL_LOGIN")}
                style={{ borderTopColor: "var(--brand-primary)" }}
                className="rounded-2xl border border-slate-200 border-t-4 bg-white p-5 text-start shadow-md transition hover:-translate-y-0.5 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="text-xs font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                  {isAr ? "الدخول بالرقم الأكاديمي" : "Academic-ID Portal"}
                </div>
                <div className="mt-1 text-base font-extrabold">
                  {isAr ? "بوابة الطالب الإلكترونية" : "Student Self-Service"}
                </div>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "الجداول، السجل الأكاديمي، شؤون الطلاب، وبطاقة دخول الامتحان."
                    : "Schedules, transcripts, student affairs & exam entry permits."}
                </p>
              </button>
            </div>
          </section>

          {/* About + Live Faculties Preview */}
          <section className="mx-auto max-w-6xl px-4 py-12 space-y-10">
            {(page.about_ar || page.about_en) && (
              <div className="mx-auto max-w-3xl text-center">
                <h2 style={{ color: "var(--brand-primary)" }} className="text-2xl font-extrabold">
                  {isAr ? `عن ${universityName}` : `About ${universityName}`}
                </h2>
                <p className="mt-3 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                  {isAr ? page.about_ar : page.about_en}
                </p>
              </div>
            )}

            {faculties.length > 0 && (
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2 mb-5">
                  <h3 className="text-xl font-extrabold">
                    {isAr ? "الكليات المعتمدة والتخصصات المفتوحة للتنسيق" : "Accredited Faculties Open for Admission"}
                  </h3>
                  <button
                    type="button"
                    onClick={() => setActiveTab("PROGRAMS")}
                    className="text-xs font-bold text-indigo-600 hover:underline dark:text-indigo-400"
                  >
                    {isAr ? "عرض جميع التخصصات ومعدلات القبول ←" : "View All Specializations & Min GPAs →"}
                  </button>
                </div>
                <div className="grid gap-5 md:grid-cols-3">
                  {faculties.map((fac) => (
                    <div
                      key={fac.id}
                      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
                    >
                      <span className="inline-block rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-bold text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
                        {fac.code} • {fac.specializations.length} {isAr ? "تخصصات" : "Majors"}
                      </span>
                      <h4 className="mt-2 text-base font-extrabold">
                        {isAr ? fac.name_ar : fac.name_en}
                      </h4>
                      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                        {isAr ? fac.description_ar : fac.description_en}
                      </p>
                      <ul className="mt-3 space-y-1.5 border-t border-slate-100 pt-3 text-xs dark:border-slate-800">
                        {fac.specializations.slice(0, 4).map((sp) => (
                          <li key={sp.id} className="flex items-center justify-between gap-2">
                            <span className="font-medium">{isAr ? sp.name_ar : sp.name_en}</span>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-bold text-slate-700 tabular-nums dark:bg-slate-800 dark:text-slate-300">
                              {sp.min_high_school_gpa}%
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        </div>
      )}

      {/* MAIN CONTAINER FOR INTERACTIVE TABS */}
      {activeTab !== "HOME" && (
        <main className="mx-auto max-w-6xl px-4 py-8">
          {/* PROGRAMS TAB */}
          {activeTab === "PROGRAMS" && (
            <section className="space-y-6">
              <div className="flex flex-wrap items-end justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <div>
                  <h2 style={{ color: "var(--brand-primary)" }} className="text-xl font-extrabold">
                    {isAr ? "الكليات والتخصصات ومعدلات القبول المعتمدة" : "Faculties, Specializations & MOHE Min GPAs"}
                  </h2>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    {isAr
                      ? "معدلات القبول والأقسام المسموحة والساعات المعتمدة محدّثة مباشرة من نظام القبول والتسجيل."
                      : "Live catalog synchronized directly with the University Registrar & MOHE eligibility rules."}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={catalogSearch}
                    onChange={(e) => setCatalogSearch(e.target.value)}
                    placeholder={isAr ? "ابحث عن تخصص..." : "Search major..."}
                    className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                  />
                  <select
                    value={catalogFilterStream}
                    onChange={(e) => setCatalogFilterStream(e.target.value as "ALL" | HsStream)}
                    className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="ALL">{isAr ? "جميع أقسام الثانوية" : "All HS Streams"}</option>
                    <option value="SCIENTIFIC">{isAr ? "القسم العلمي" : "Scientific"}</option>
                    <option value="LITERARY">{isAr ? "القسم الأدبي" : "Literary"}</option>
                    <option value="TECHNICAL">{isAr ? "القسم التقني / المهني" : "Technical"}</option>
                  </select>
                </div>
              </div>

              {catalogLoading ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900">
                  {isAr ? "جارٍ تحميل الكليات والتخصصات..." : "Loading faculties and specializations..."}
                </div>
              ) : (
                filteredFaculties.map((fac) => (
                  <div key={fac.id} className="space-y-3">
                    <div className="flex items-center justify-between border-b border-slate-200 pb-2 dark:border-slate-800">
                      <h3 className="text-lg font-extrabold">{isAr ? fac.name_ar : fac.name_en}</h3>
                      <span className="text-xs font-semibold text-slate-500">{fac.code}</span>
                    </div>
                    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                      {fac.specializations.map((sp) => (
                        <article
                          key={sp.id}
                          className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs dark:border-slate-800 dark:bg-slate-900"
                        >
                          <div>
                            <div className="flex items-center justify-between gap-2">
                              <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                {sp.code}
                              </span>
                              <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-extrabold text-emerald-700 tabular-nums dark:bg-emerald-950/60 dark:text-emerald-300">
                                {isAr ? `الحد الأدنى ${sp.min_high_school_gpa}%` : `Min ${sp.min_high_school_gpa}%`}
                              </span>
                            </div>
                            <h4 className="mt-2.5 text-base font-extrabold">
                              {isAr ? sp.name_ar : sp.name_en}
                            </h4>
                            <div className="mt-2 flex flex-wrap gap-1">
                              {sp.allowed_high_school_streams.map((st) => (
                                <span
                                  key={st}
                                  className="rounded-full border border-slate-200 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:border-slate-700 dark:text-slate-300"
                                >
                                  {isAr ? STREAM_LABELS[st]?.ar || st : STREAM_LABELS[st]?.en || st}
                                </span>
                              ))}
                            </div>
                            <div className="mt-3 grid grid-cols-2 gap-2 rounded-xl bg-slate-50 p-2.5 text-[11px] dark:bg-slate-950">
                              <div>
                                <span className="text-slate-500">{isAr ? "الساعات المعتمدة:" : "Credits:"}</span>{" "}
                                <strong className="tabular-nums">{sp.total_credit_hours}</strong>
                              </div>
                              <div>
                                <span className="text-slate-500">{isAr ? "الرسوم السنوية:" : "Annual Fee:"}</span>{" "}
                                <strong className="tabular-nums">
                                  {sp.annual_tuition_fee.toLocaleString()} {currencyCode}
                                </strong>
                              </div>
                            </div>
                          </div>
                          <div className="mt-4 flex justify-end">
                            <button
                              type="button"
                              onClick={() => {
                                setSelectedSpecId(sp.id);
                                setActiveTab("ADMISSION");
                              }}
                              style={{ backgroundColor: "var(--brand-primary)" }}
                              className="rounded-xl px-4 py-2 text-xs font-bold text-white transition hover:opacity-90"
                            >
                              {isAr ? "التسجيل في التخصص ←" : "Apply Now →"}
                            </button>
                          </div>
                        </article>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </section>
          )}

          {/* ADMISSION TAB */}
          {activeTab === "ADMISSION" && (
            <section className="mx-auto max-w-4xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="border-b border-slate-200 pb-4 dark:border-slate-800">
                <h2 style={{ color: "var(--brand-primary)" }} className="text-xl font-extrabold">
                  {isAr ? `نموذج التسجيل الإلكتروني — ${universityName}` : `MOHE Electronic Admission Form — ${universityName}`}
                </h2>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "أدخل بيانات شهادة الثانوية العامة والتخصص المطلوب للتحقق الفوري من الأهلية والحصول على رقم استمارة."
                    : "Complete your Yemeni high-school details below for instant MOHE GPA & stream eligibility validation."}
                </p>
              </div>

              {submittedAppNo && (
                <div className="mt-5 rounded-xl border border-emerald-300 bg-emerald-50 p-4 text-emerald-900 dark:border-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-200">
                  <div className="text-sm font-extrabold">
                    {isAr
                      ? `تم تقديم طلب القبول الإلكتروني بنجاح! رقم الاستمارة: ${submittedAppNo}`
                      : `Application submitted successfully! Reference: ${submittedAppNo}`}
                  </div>
                  <p className="mt-1 text-xs opacity-90">
                    {isAr
                      ? "احتفظ برقم الاستمارة لمتابعة حالة القبول واستلام الرقم الأكاديمي فور اعتماد عمادة القبول والتسجيل."
                      : "Save this reference number to track your admission status and retrieve your Academic ID once approved."}
                  </p>
                  <button
                    type="button"
                    onClick={() => setActiveTab("TRACK")}
                    className="mt-3 rounded-lg bg-emerald-700 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-emerald-800"
                  >
                    {isAr ? "تتبع حالة الطلب الآن" : "Track Application Status"}
                  </button>
                </div>
              )}

              {admissionError && (
                <div className="mt-5 rounded-xl border border-rose-300 bg-rose-50 p-3.5 text-xs font-semibold text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
                  {admissionError}
                </div>
              )}

              <form onSubmit={handleAdmissionSubmit} className="mt-6 space-y-4 text-sm">
                <div className="grid gap-4 md:grid-cols-3">
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "الاسم *" : "First & Middle Name (Arabic) *"}</label>
                    <input
                      required
                      value={firstNameAr}
                      onChange={(e) => setFirstNameAr(e.target.value)}
                      placeholder={isAr ? "مثال: محمد علي" : "First name"}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "اللقب *" : "Surname / Family Name *"}</label>
                    <input
                      required
                      value={lastNameAr}
                      onChange={(e) => setLastNameAr(e.target.value)}
                      placeholder={isAr ? "مثال: الحميري" : "Last name"}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "الاسم بالإنجليزية (اختياري)" : "Full Name (English)"}</label>
                    <input
                      dir="ltr"
                      value={fullNameEn}
                      onChange={(e) => setFullNameEn(e.target.value)}
                      placeholder="Mohammed Ali Al-Hemyari"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                </div>

                <div className="grid gap-4 md:grid-cols-3">
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "رقم التلفون / واتساب *" : "Phone / WhatsApp *"}</label>
                    <input
                      required
                      dir="ltr"
                      value={phoneWhatsapp}
                      onChange={(e) => setPhoneWhatsapp(e.target.value)}
                      placeholder="+967 77XXXXXXX"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "البريد الإلكتروني" : "Email Address"}</label>
                    <input
                      type="email"
                      dir="ltr"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="student@example.com"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "رقم البطاقة الشخصية" : "National ID Number"}</label>
                    <input
                      dir="ltr"
                      value={nationalIdNo}
                      onChange={(e) => setNationalIdNo(e.target.value)}
                      placeholder="01010012345"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                </div>

                <div className="grid gap-4 md:grid-cols-3">
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "رقم الجلوس (الثانوية العامة)" : "High-School Seat No."}</label>
                    <input
                      dir="ltr"
                      value={hsSeatNo}
                      onChange={(e) => setHsSeatNo(e.target.value)}
                      placeholder="202612345"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "عام التخرج" : "Graduation Year"}</label>
                    <input
                      type="number"
                      min={1990}
                      max={2035}
                      dir="ltr"
                      value={hsGradYear}
                      onChange={(e) => setHsGradYear(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "قسم الثانوية *" : "High-School Stream *"}</label>
                    <select
                      value={hsStream}
                      onChange={(e) => setHsStream(e.target.value as HsStream)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    >
                      <option value="SCIENTIFIC">{isAr ? "علمي (Scientific)" : "Scientific"}</option>
                      <option value="LITERARY">{isAr ? "أدبي (Literary)" : "Literary"}</option>
                      <option value="TECHNICAL">{isAr ? "تقني / مهني (Technical)" : "Technical"}</option>
                    </select>
                  </div>
                </div>

                <div className="grid gap-4 md:grid-cols-2">
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "معدل الثانوية العامة (%) *" : "High-School Percentage (%) *"}</label>
                    <input
                      required
                      type="number"
                      step="0.01"
                      min={40}
                      max={100}
                      dir="ltr"
                      value={hsPercentage}
                      onChange={(e) => setHsPercentage(e.target.value)}
                      placeholder="82.50"
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "اسم المدرسة الحاصل منها على الثانوية" : "High School Name"}</label>
                    <input
                      value={hsSchoolName}
                      onChange={(e) => setHsSchoolName(e.target.value)}
                      placeholder={isAr ? "مثال: ثانوية جمال عبدالناصر" : "High school name"}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                  </div>
                </div>

                <div className="grid gap-4 md:grid-cols-2">
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "التخصص المطلوب (الرغبة الأولى) *" : "Desired Specialization (1st Choice) *"}</label>
                    <select
                      required
                      value={selectedSpecId}
                      onChange={(e) => setSelectedSpecId(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    >
                      <option value="">{isAr ? "— اختر التخصص الجامعي —" : "— Select Specialization —"}</option>
                      {specializations.map((sp) => (
                        <option key={sp.id} value={sp.id}>
                          {isAr
                            ? `${sp.name_ar} (${sp.faculty_name_ar}) — الحد الأدنى ${sp.min_high_school_gpa}%`
                            : `${sp.name_en} (${sp.faculty_name_en}) — Min ${sp.min_high_school_gpa}%`}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-bold mb-1">{isAr ? "التخصص البديل (الرغبة الثانية — اختياري)" : "Alternative Specialization (Optional)"}</label>
                    <select
                      value={secondarySpecId}
                      onChange={(e) => setSecondarySpecId(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    >
                      <option value="">{isAr ? "— بدون رغبة ثانية —" : "— None —"}</option>
                      {specializations
                        .filter((sp) => sp.id !== selectedSpecId)
                        .map((sp) => (
                          <option key={sp.id} value={sp.id}>
                            {isAr ? `${sp.name_ar} (${sp.min_high_school_gpa}%)` : `${sp.name_en} (${sp.min_high_school_gpa}%)`}
                          </option>
                        ))}
                    </select>
                  </div>
                </div>

                {/* Instant MOHE GPA & Stream Eligibility Banner */}
                {instantEligibility && selectedSpec && (
                  <div
                    className={`rounded-xl border p-3.5 text-xs font-semibold ${
                      effectiveEligible
                        ? "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-200"
                        : "border-rose-300 bg-rose-50 text-rose-900 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-200"
                    }`}
                  >
                    {effectiveEligible ? (
                      <div>
                        ✓{" "}
                        {isAr
                          ? `مستوفٍ لشروط وزارة التعليم العالي للقبول في تخصص (${selectedSpec.name_ar}) — الساعات المعتمدة: ${selectedSpec.total_credit_hours} ساعة.`
                          : `Eligible under MOHE rules for ${selectedSpec.name_en} (${selectedSpec.total_credit_hours} credit hours).`}
                      </div>
                    ) : (
                      <div className="space-y-1">
                        <div>
                          ✕{" "}
                          {isAr
                            ? `غير مؤهل لتخصص (${selectedSpec.name_ar} — الحد الأدنى ${selectedSpec.min_high_school_gpa}%):`
                            : `Not eligible for ${selectedSpec.name_en} (Min GPA ${selectedSpec.min_high_school_gpa}%):`}
                        </div>
                        {(isAr ? serverEligibility?.reasons_ar : serverEligibility?.reasons_en)?.map((r, i) => (
                          <div key={i}>• {r}</div>
                        ))}
                        {!serverEligibility && (
                          <div>
                            •{" "}
                            {!instantEligibility.gpaOk
                              ? isAr
                                ? `معدلك (${parsedGpa}%) أقل من الحد الأدنى المطلوب (${selectedSpec.min_high_school_gpa}%).`
                                : `Your GPA (${parsedGpa}%) is below the minimum (${selectedSpec.min_high_school_gpa}%).`
                              : isAr
                                ? `قسم الثانوية المختار غير مسموح لهذا التخصص.`
                                : `Selected high-school stream is not allowed for this major.`}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* Optional Document Upload */}
                <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950">
                  <label className="block text-xs font-bold mb-1">
                    {isAr
                      ? "إرفاق الوثائق (استمارة الثانوية / البطاقة الشخصية — PDF أو صورة، اختياري)"
                      : "Attach Supporting Documents (High School Cert / ID — PDF, PNG, JPG, WebP, optional)"}
                  </label>
                  <input
                    type="file"
                    accept=".pdf,.png,.jpg,.jpeg,.webp"
                    disabled={uploadingDoc}
                    onChange={handleDocumentUpload}
                    className="mt-1 block w-full text-xs text-slate-600 dark:text-slate-300"
                  />
                  {uploadingDoc && (
                    <p className="mt-1 text-xs text-indigo-600">{isAr ? "جارٍ فحص ورفع الملف..." : "Validating and uploading..."}</p>
                  )}
                  {uploadedDocs.length > 0 && (
                    <ul className="mt-2 space-y-1 text-xs">
                      {uploadedDocs.map((d, idx) => (
                        <li key={idx} className="flex items-center justify-between rounded-lg bg-white px-2.5 py-1.5 dark:bg-slate-900">
                          <span className="truncate font-medium">✓ {d.filename}</span>
                          <button
                            type="button"
                            onClick={() => setUploadedDocs((prev) => prev.filter((_, i) => i !== idx))}
                            className="text-rose-600 hover:underline"
                          >
                            {isAr ? "إزالة" : "Remove"}
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="flex justify-end pt-2">
                  <button
                    type="submit"
                    disabled={admissionSubmitting || Boolean(instantEligibility && !effectiveEligible)}
                    style={{ backgroundColor: "var(--brand-primary)" }}
                    className="rounded-xl px-6 py-2.5 text-sm font-bold text-white shadow-sm transition hover:opacity-90 disabled:opacity-40"
                  >
                    {admissionSubmitting
                      ? isAr
                        ? "جارٍ تسجيل الطلب..."
                        : "Submitting..."
                      : isAr
                        ? "إرسال طلب التسجيل الإلكتروني"
                        : "Submit Electronic Admission"}
                  </button>
                </div>
              </form>
            </section>
          )}

          {/* REQUIREMENTS TAB */}
          {activeTab === "REQUIREMENTS" && (
            <section className="mx-auto max-w-4xl space-y-6">
              <div className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
                <h2 style={{ color: "var(--brand-primary)" }} className="text-xl font-extrabold">
                  {isAr ? "شروط القبول والتسجيل والوثائق المطلوبة" : "MOHE Admission Requirements & Documents"}
                </h2>
                <ul className="mt-4 space-y-2.5 text-sm text-slate-700 dark:text-slate-300">
                  <li>
                    •{" "}
                    {isAr
                      ? "الحصول على شهادة الثانوية العامة (القسم العلمي أو الأدبي أو التقني) وفق الحد الأدنى المعتمد لكل تخصص من وزارة التعليم العالي."
                      : "Accredited High School Certificate matching the required stream and minimum GPA set by MOHE."}
                  </li>
                  <li>
                    •{" "}
                    {isAr
                      ? "التخصصات الطبية والهندسية والذكاء الاصطناعي والأمن السيبراني مخصصة للقسم العلمي فقط (مع إتاحة التقني لتقنية المعلومات والتصميم الداخلي)."
                      : "Medical, Engineering, AI & Cybersecurity require Scientific stream (Technical accepted for IT & Interior Design)."}
                  </li>
                  <li>
                    •{" "}
                    {isAr
                      ? "فور اعتماد الطلب من عمادة القبول والتسجيل يصدر للطالب رقم أكاديمي موحد لتفعيل حسابه في بوابة الطالب الإلكترونية."
                      : "Upon Registrar approval, a sequential University Academic ID is issued immediately for Student Portal activation."}
                  </li>
                </ul>

                <h3 className="mt-6 text-base font-extrabold">
                  {isAr ? "الوثائق المطلوبة للملف الجامعي" : "Required Admission Documents"}
                </h3>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  {requiredDocs.map((doc, idx) => (
                    <div
                      key={idx}
                      className="flex items-start justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs dark:border-slate-800 dark:bg-slate-950"
                    >
                      <span className="font-bold">{isAr ? doc.title_ar : doc.title_en}</span>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          doc.is_mandatory
                            ? "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                            : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                        }`}
                      >
                        {doc.is_mandatory ? (isAr ? "إلزامي" : "Mandatory") : isAr ? "اختياري" : "Optional"}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </section>
          )}

          {/* TRACK APPLICATION TAB */}
          {activeTab === "TRACK" && (
            <section className="mx-auto max-w-2xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <h2 style={{ color: "var(--brand-primary)" }} className="text-xl font-extrabold">
                {isAr ? "تتبع حالة طلب القبول واستلام الرقم الأكاديمي" : "Track Admission Application & Academic ID"}
              </h2>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                {isAr
                  ? "أدخل رقم الاستمارة ورقم الهاتف المسجل في الطلب للاستعلام الفوري."
                  : "Enter your ADM application reference and registered phone number."}
              </p>

              <form onSubmit={handleTrackLookup} className="mt-5 grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="uni-portal-track-app-no" className="block text-xs font-bold mb-1">{isAr ? "رقم الاستمارة *" : "Application No. *"}</label>
                  <input
                    id="uni-portal-track-app-no"
                    name="track_application_no"
                    required
                    dir="ltr"
                    value={trackAppNo}
                    onChange={(e) => setTrackAppNo(e.target.value)}
                    placeholder="ADM-2026-12345"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label htmlFor="uni-portal-track-phone" className="block text-xs font-bold mb-1">{isAr ? "رقم الهاتف المسجل *" : "Registered Phone *"}</label>
                  <input
                    id="uni-portal-track-phone"
                    name="track_phone"
                    required
                    dir="ltr"
                    value={trackPhone}
                    onChange={(e) => setTrackPhone(e.target.value)}
                    placeholder="+967 77XXXXXXX"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div className="sm:col-span-2 flex justify-end">
                  <button
                    type="submit"
                    disabled={trackLoading}
                    style={{ backgroundColor: "var(--brand-primary)" }}
                    className="rounded-xl px-5 py-2.5 text-xs font-bold text-white transition hover:opacity-90"
                  >
                    {trackLoading ? (isAr ? "جارٍ البحث..." : "Checking...") : isAr ? "استعلام عن الطلب" : "Check Status"}
                  </button>
                </div>
              </form>

              {trackError && (
                <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs font-semibold text-rose-700 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
                  {trackError}
                </div>
              )}

              {trackedResult && (
                <div className="mt-5 rounded-2xl border border-slate-200 bg-slate-50 p-5 space-y-3 dark:border-slate-800 dark:bg-slate-950">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-base font-extrabold">{trackedResult.applicant_name_ar}</div>
                    <span
                      className={`rounded-full border px-3 py-0.5 text-xs font-bold ${
                        APP_STATUS_LABELS[trackedResult.status]?.cls || "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {isAr
                        ? APP_STATUS_LABELS[trackedResult.status]?.ar || trackedResult.status
                        : APP_STATUS_LABELS[trackedResult.status]?.en || trackedResult.status}
                    </span>
                  </div>
                  <div className="grid gap-2 text-xs sm:grid-cols-2">
                    <div>
                      <span className="text-slate-500">{isAr ? "رقم الاستمارة:" : "Reference:"}</span>{" "}
                      <strong dir="ltr">{trackedResult.application_no}</strong>
                    </div>
                    <div>
                      <span className="text-slate-500">{isAr ? "الكلية:" : "Faculty:"}</span>{" "}
                      <strong>{isAr ? trackedResult.faculty_name_ar : trackedResult.faculty_name_en}</strong>
                    </div>
                    <div>
                      <span className="text-slate-500">{isAr ? "التخصص:" : "Specialization:"}</span>{" "}
                      <strong>{isAr ? trackedResult.specialization_name_ar : trackedResult.specialization_name_en}</strong>
                    </div>
                    <div>
                      <span className="text-slate-500">{isAr ? "معدل الثانوية:" : "HS GPA:"}</span>{" "}
                      <strong className="tabular-nums">{trackedResult.high_school_percentage}%</strong>
                    </div>
                  </div>
                  {trackedResult.reviewer_notes && (
                    <div className="rounded-lg bg-white p-2.5 text-xs text-slate-600 dark:bg-slate-900 dark:text-slate-300">
                      <strong>{isAr ? "ملاحظات القبول:" : "Registrar Notes:"}</strong> {trackedResult.reviewer_notes}
                    </div>
                  )}
                  {trackedResult.issued_academic_no && (
                    <div className="rounded-xl border border-emerald-300 bg-emerald-50 p-4 dark:border-emerald-700 dark:bg-emerald-950/50">
                      <div className="text-xs font-bold text-emerald-800 dark:text-emerald-200">
                        {isAr ? "تم إصدار رقمك الأكاديمي الجامعي:" : "Issued University Academic ID:"}
                      </div>
                      <div dir="ltr" className="mt-1 text-2xl font-black tracking-wider text-emerald-900 dark:text-emerald-100 tabular-nums">
                        {trackedResult.issued_academic_no}
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          setAcademicId(trackedResult.issued_academic_no || "");
                          setPortalRole("STUDENT");
                          setActiveTab("PORTAL_LOGIN");
                        }}
                        className="mt-3 rounded-lg bg-emerald-700 px-4 py-1.5 text-xs font-bold text-white hover:bg-emerald-800"
                      >
                        {isAr ? "الدخول إلى بوابة الطالب الإلكترونية ←" : "Sign In to Student Portal →"}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </section>
          )}

          {/* PORTAL LOGIN TAB */}
          {activeTab === "PORTAL_LOGIN" && (
            <section className="mx-auto max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <h2 style={{ color: "var(--brand-primary)" }} className="text-center text-xl font-extrabold">
                {isAr ? "بوابة الطالب الإلكترونية" : "Electronic Student Portal"}
              </h2>
              <p className="mt-1.5 text-center text-xs text-slate-500 dark:text-slate-400">
                {isAr
                  ? "سجّل الدخول باستخدام الرقم الأكاديمي (رقم القيد الجامعي) للوصول إلى الجداول، المقررات، السجل الأكاديمي، وشؤون الطلاب."
                  : "Sign in with your University Academic ID to access courses, schedules, GPA transcript, and Student Affairs."}
              </p>

              <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600 space-y-1 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300">
                <div className="font-bold text-amber-600 dark:text-amber-400">
                  {isAr ? "إرشادات التفعيل لأول مرة:" : "First-Time Activation Guide:"}
                </div>
                <p>
                  {isAr
                    ? "• اسم المستخدم: الرقم الأكاديمي (مثل 202610001) أو البريد الجامعي."
                    : "• Username: University Academic ID (e.g. 202610001) or university email."}
                </p>
                <p>
                  {isAr
                    ? "• كلمة المرور المبدئية للطلاب المستجدين: رقم البطاقة الشخصية أو رقم الجلوس أو رقم الهاتف المسجل في الاستمارة، وسيُطلب منك تعيين كلمة مرور خاصة فوراً."
                    : "• Initial password for new admits: your National ID, Seat Number, or Phone from your application; you will set a personal password immediately."}
                </p>
              </div>

              {loginError && (
                <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs font-semibold text-rose-700 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
                  {loginError}
                </div>
              )}

              <form onSubmit={handlePortalLogin} className="mt-5 space-y-4 text-sm">
                <div>
                  <label htmlFor="uni-portal-academic-id" className="block text-xs font-bold mb-1">
                    {isAr ? "الرقم الأكاديمي / اسم المستخدم" : "University Academic ID / Username"}
                  </label>
                  <input
                    id="uni-portal-academic-id"
                    name="academic_id"
                    autoComplete="username"
                    required
                    dir="ltr"
                    value={academicId}
                    onChange={(e) => setAcademicId(e.target.value)}
                    placeholder="202610001"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label htmlFor="uni-portal-password" className="block text-xs font-bold mb-1">{isAr ? "كلمة المرور" : "Password"}</label>
                  <input
                    id="uni-portal-password"
                    name="password"
                    autoComplete="current-password"
                    required
                    type="password"
                    dir="ltr"
                    value={portalPassword}
                    onChange={(e) => setPortalPassword(e.target.value)}
                    placeholder="••••••••"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label htmlFor="uni-portal-role" className="block text-xs font-bold mb-1">{isAr ? "نوع الحساب" : "Account Role"}</label>
                  <select
                    id="uni-portal-role"
                    name="role"
                    value={portalRole}
                    onChange={(e) => setPortalRole(e.target.value as "STUDENT" | "TEACHER" | "ADMIN")}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="STUDENT">{isAr ? "طالب جامعي (Student)" : "Student"}</option>
                    <option value="TEACHER">{isAr ? "عضو هيئة تدريس (Faculty)" : "Faculty / Instructor"}</option>
                    <option value="ADMIN">{isAr ? "مشرف / شؤون طلاب وإدارة (Admin)" : "Registrar / Admin"}</option>
                  </select>
                </div>
                <button
                  type="submit"
                  disabled={loginBusy}
                  style={{ backgroundColor: "var(--brand-primary)" }}
                  className="w-full rounded-xl py-2.5 text-sm font-bold text-white shadow-sm transition hover:opacity-90 disabled:opacity-50"
                >
                  {loginBusy ? (isAr ? "جارٍ التحقق..." : "Signing in...") : isAr ? "دخول إلى البوابة الإلكترونية" : "Sign In to Portal"}
                </button>
              </form>
            </section>
          )}
        </main>
      )}

      {/* Forced First-Login Personal Password Setup Modal */}
      {forcePasswordModal.open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900">
            <h3 style={{ color: "var(--brand-primary)" }} className="text-lg font-extrabold">
              {isAr ? "تعيين كلمة المرور الشخصية (الدخول الأول)" : "Set Your Personal Password (First Login)"}
            </h3>
            <p className="mt-1.5 text-xs text-slate-600 dark:text-slate-300">
              {isAr
                ? `مرحباً ${forcePasswordModal.displayName}، لحماية حسابك الجامعي يرجى تعيين كلمة مرور شخصية قوية الآن قبل الدخول إلى البوابة.`
                : `Welcome ${forcePasswordModal.displayName}. Please set a strong personal password before entering your student portal.`}
            </p>
            {activateError && (
              <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-2.5 text-xs font-semibold text-rose-700 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200">
                {activateError}
              </div>
            )}
            <form onSubmit={handleCompleteFirstLoginPassword} className="mt-4 space-y-3 text-sm">
              <div>
                <label htmlFor="uni-first-new-pwd" className="block text-xs font-bold mb-1">
                  {isAr ? "كلمة المرور الشخصية الجديدة *" : "New Personal Password *"}
                </label>
                <input
                  id="uni-first-new-pwd"
                  name="new_personal_password"
                  autoComplete="new-password"
                  required
                  type="password"
                  minLength={8}
                  dir="ltr"
                  value={newPersonalPassword}
                  onChange={(e) => setNewPersonalPassword(e.target.value)}
                  placeholder="Min 8 chars, upper, lower, digit, symbol"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
              <div>
                <label htmlFor="uni-first-confirm-pwd" className="block text-xs font-bold mb-1">
                  {isAr ? "تأكيد كلمة المرور *" : "Confirm Password *"}
                </label>
                <input
                  id="uni-first-confirm-pwd"
                  name="confirm_personal_password"
                  autoComplete="new-password"
                  required
                  type="password"
                  minLength={8}
                  dir="ltr"
                  value={confirmPersonalPassword}
                  onChange={(e) => setConfirmPersonalPassword(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
              <button
                type="submit"
                disabled={activateBusy}
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="w-full rounded-xl py-2.5 text-sm font-bold text-white transition hover:opacity-90 disabled:opacity-50"
              >
                {activateBusy
                  ? isAr
                    ? "جارٍ الحفظ والتفعيل..."
                    : "Activating..."
                  : isAr
                    ? "تفعيل كلمة المرور والدخول للبوابة"
                    : "Activate Password & Enter Portal"}
              </button>
            </form>
          </div>
        </div>
      )}

      {/* Footer */}
      <footer style={{ backgroundColor: "var(--brand-primary)" }} className="mt-16 px-6 py-10 text-white">
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div className="flex items-start gap-3.5">
            {safeLogoUrl && (
              <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-white/95 p-1.5 shadow-sm">
                <img
                  src={safeLogoUrl}
                  alt={universityName}
                  referrerPolicy="no-referrer"
                  onError={(e) => {
                    const img = e.currentTarget;
                    if (!img.dataset.fallback) {
                      img.dataset.fallback = "1";
                      img.src = "/brand/eduerp-logo-128.png";
                    }
                  }}
                  className="h-full w-full object-contain"
                />
              </div>
            )}
            <div>
              <h3 className="text-base font-extrabold">{universityName}</h3>
              <p className="mt-1 text-xs text-white/80">
                {isAr ? page.contact_json?.address_ar : page.contact_json?.address_en}
              </p>
              <div className="mt-2 flex flex-wrap gap-4 text-xs text-white/90 tabular-nums">
                {page.contact_json?.phone && <span>{page.contact_json.phone}</span>}
                {page.contact_json?.email && <span>{page.contact_json.email}</span>}
              </div>
            </div>
          </div>
          <div className="text-xs text-white/80">
            © {new Date().getFullYear()} {universityName}. {isAr ? "جميع الحقوق محفوظة." : "All rights reserved."}
          </div>
        </div>
      </footer>
    </div>
  );
}
