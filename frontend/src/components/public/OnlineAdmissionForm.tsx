"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";

interface CatalogCampus {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
}

interface CatalogProgram {
  id: string;
  campus_id: string;
  level_type?: string;
  code: string;
  name_en: string;
  name_ar: string;
}

interface AdmissionsCatalog {
  tenant_slug: string;
  institution_sector: "PRIVATE" | "PUBLIC" | "NON_PROFIT";
  institution_type?: string;
  currency_code?: string;
  admissions_open: boolean;
  campuses: CatalogCampus[];
  programs: CatalogProgram[];
  academic_years: Array<{ id: string; code: string; name_en: string; name_ar: string; is_current: boolean }>;
}

type HsStream = "SCIENTIFIC" | "LITERARY" | "TECHNICAL";

interface UniversitySpecialization {
  id: string;
  faculty_id: string;
  faculty_code: string;
  faculty_name_ar: string;
  faculty_name_en: string;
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

interface UniversityFaculty {
  id: string;
  code: string;
  name_ar: string;
  name_en: string;
  dean_name_ar?: string | null;
  dean_name_en?: string | null;
  specializations: UniversitySpecialization[];
}

interface UploadedDocMeta {
  url: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  document_type?: string;
}

interface ConfirmationPayload {
  application_no: string;
  status: string;
  status_tracking_token: string;
  tracking_url?: string;
  institution_mode: "UNIVERSITY" | "SCHOOL_INSTITUTE";
  program_label: string;
  applicant_label: string;
}

const STREAM_LABELS: Record<HsStream, { ar: string; en: string }> = {
  SCIENTIFIC: { ar: "علمي", en: "Scientific" },
  LITERARY: { ar: "أدبي", en: "Literary" },
  TECHNICAL: { ar: "تقني / مهني", en: "Technical / Vocational" },
};

const DEGREE_LABELS: Record<string, { ar: string; en: string }> = {
  BACHELOR: { ar: "بكالوريوس", en: "Bachelor" },
  DIPLOMA: { ar: "دبلوم", en: "Diploma" },
  MASTER: { ar: "ماجستير", en: "Master" },
  PHD: { ar: "دكتوراه", en: "PhD" },
  PROFESSIONAL_CERT: { ar: "شهادة مهنية", en: "Professional Certificate" },
};

export default function OnlineAdmissionForm() {
  const router = useRouter();
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [catalog, setCatalog] = useState<AdmissionsCatalog | null>(null);
  const [uniFaculties, setUniFaculties] = useState<UniversityFaculty[]>([]);
  const [uniSpecs, setUniSpecs] = useState<UniversitySpecialization[]>([]);
  const [uniCurrency, setUniCurrency] = useState("USD");
  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const resolvedInstType = String(
    catalog?.institution_type || brand.institution_type || "K12_SCHOOL",
  ).toUpperCase();
  const isUniversity = resolvedInstType === "COLLEGE_UNIVERSITY" || resolvedInstType === "COLLEGE";
  const isTraining = resolvedInstType === "TRAINING_INSTITUTE";
  const isKindergarten = resolvedInstType === "KINDERGARTEN_NURSERY";

  // ----------------------------------------------------------------
  // University Multi-Step Form State (persisted draft)
  // ----------------------------------------------------------------
  const [uniStep, setUniStep] = useState<1 | 2 | 3>(1);
  const [uniStreamFilter, setUniStreamFilter] = useState<"ALL" | HsStream>("ALL");
  const [uniSearch, setUniSearch] = useState("");
  const initialUniForm = useMemo(
    () => ({
      academic_year_label: "2026-2027",
      primary_specialization_id: "",
      secondary_specialization_id: "",
      first_name_ar: "",
      last_name_ar: "",
      full_name_en: "",
      phone_whatsapp: "",
      email: "",
      national_id_no: "",
      high_school_seat_no: "",
      high_school_grad_year: "2026",
      high_school_stream: "SCIENTIFIC" as HsStream,
      high_school_percentage: "",
      high_school_name: "",
    }),
    [],
  );
  const uniDraft = usePersistedFormDraft("public_university_admission_v7", initialUniForm, {
    tenantSlug: brand.slug || undefined,
    userId: "public",
  });
  const uForm = uniDraft.values;
  const setUForm = uniDraft.setValues;

  const [uniDocs, setUniDocs] = useState<UploadedDocMeta[]>([]);
  const [uploadingDoc, setUploadingDoc] = useState(false);
  const [serverEligibility, setServerEligibility] = useState<{
    eligible: boolean;
    reasons_ar: string[];
    reasons_en: string[];
    min_high_school_gpa?: number;
  } | null>(null);

  // ----------------------------------------------------------------
  // K-12 / Kindergarten / Training Form State (persisted draft)
  // ----------------------------------------------------------------
  const initialSchoolForm = useMemo(
    () => ({
      campus_id: "",
      target_program_grade_id: "",
      student_name_ar: "",
      student_name_en: "",
      date_of_birth: "",
      gender: "MALE" as "MALE" | "FEMALE",
      guardian_name_ar: "",
      guardian_name_en: "",
      guardian_phone: "",
      guardian_email: "",
      guardian_relationship: "FATHER" as "FATHER" | "MOTHER" | "GUARDIAN" | "SPONSOR",
      previous_school: "",
      public_zoning_code: "",
    }),
    [],
  );
  const schoolDraft = usePersistedFormDraft("public_online_admission", initialSchoolForm, {
    tenantSlug: brand.slug || undefined,
    userId: "public",
  });
  const sForm = schoolDraft.values;
  const setSForm = schoolDraft.setValues;
  const [schoolDocs, setSchoolDocs] = useState<UploadedDocMeta[]>([]);

  // Shared Submit + Confirmation + Tracker state
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<ConfirmationPayload | null>(null);
  const [copiedLink, setCopiedLink] = useState(false);

  const [trackTokenInput, setTrackTokenInput] = useState("");
  const [trackRef, setTrackRef] = useState("");
  const [trackPhone, setTrackPhone] = useState("");
  const [trackResult, setTrackResult] = useState<Record<string, unknown> | null>(null);
  const [trackError, setTrackError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingCatalog(true);
    clientApiFetch<AdmissionsCatalog>("/api/v1/public/admissions/catalog", { locale })
      .then(async (cat) => {
        if (!active) return;
        setCatalog(cat);
        const firstCampus = cat.campuses[0]?.id || "";
        const matchingPrograms = cat.programs.filter((p) => p.campus_id === firstCampus);
        setSForm((prev) => ({
          ...prev,
          campus_id: prev.campus_id || firstCampus,
          target_program_grade_id:
            prev.target_program_grade_id || matchingPrograms[0]?.id || cat.programs[0]?.id || "",
        }));

        const inst = String(cat.institution_type || brand.institution_type || "").toUpperCase();
        if (inst === "COLLEGE_UNIVERSITY" || inst === "COLLEGE") {
          try {
            const uniRes = await clientApiFetch<{
              currency_code?: string;
              faculties: UniversityFaculty[];
              specializations: UniversitySpecialization[];
            }>("/api/v1/higher-ed/public/faculties-programs", { locale });
            if (!active) return;
            setUniFaculties(Array.isArray(uniRes.faculties) ? uniRes.faculties : []);
            setUniSpecs(Array.isArray(uniRes.specializations) ? uniRes.specializations : []);
            if (uniRes.currency_code) setUniCurrency(uniRes.currency_code);
          } catch {
            // gracefully continue
          }
        }
      })
      .catch((err: unknown) => {
        if (active) setCatalogError(err instanceof Error ? err.message : "Unable to load admissions catalog.");
      })
      .finally(() => {
        if (active) setLoadingCatalog(false);
      });
    return () => {
      active = false;
    };
  }, [locale, brand.institution_type]);

  const selectedSpec = useMemo(
    () => uniSpecs.find((s) => s.id === uForm.primary_specialization_id) || null,
    [uniSpecs, uForm.primary_specialization_id],
  );
  const parsedGpa = parseFloat(uForm.high_school_percentage || "0");

  // Live server-side MOHE eligibility verification
  useEffect(() => {
    if (
      !isUniversity ||
      !uForm.primary_specialization_id ||
      !uForm.high_school_percentage ||
      Number.isNaN(parsedGpa) ||
      parsedGpa < 40 ||
      parsedGpa > 100
    ) {
      setServerEligibility(null);
      return;
    }
    const timer = setTimeout(() => {
      clientApiFetch<{
        eligible: boolean;
        reasons_ar: string[];
        reasons_en: string[];
        min_high_school_gpa?: number;
      }>("/api/v1/higher-ed/public/admissions/check-eligibility", {
        method: "POST",
        locale,
        body: JSON.stringify({
          specialization_id: uForm.primary_specialization_id,
          high_school_percentage: parsedGpa,
          high_school_stream: uForm.high_school_stream,
        }),
      })
        .then((res) => setServerEligibility(res))
        .catch(() => setServerEligibility(null));
    }, 220);
    return () => clearTimeout(timer);
  }, [isUniversity, uForm.primary_specialization_id, uForm.high_school_percentage, uForm.high_school_stream, parsedGpa, locale]);

  const filteredFaculties = useMemo(() => {
    const q = uniSearch.trim().toLowerCase();
    return uniFaculties
      .map((f) => ({
        ...f,
        specializations: (f.specializations || []).filter((sp) => {
          const streamOk =
            uniStreamFilter === "ALL" || sp.allowed_high_school_streams.includes(uniStreamFilter);
          const textOk =
            !q ||
            sp.name_ar.toLowerCase().includes(q) ||
            sp.name_en.toLowerCase().includes(q) ||
            sp.code.toLowerCase().includes(q) ||
            f.name_ar.toLowerCase().includes(q);
          return streamOk && textOk;
        }),
      }))
      .filter((f) => f.specializations.length > 0);
  }, [uniFaculties, uniStreamFilter, uniSearch]);

  const campusPrograms = (catalog?.programs || []).filter(
    (p) => !sForm.campus_id || p.campus_id === sForm.campus_id,
  );

  async function handleDocUpload(
    e: React.ChangeEvent<HTMLInputElement>,
    mode: "UNIVERSITY" | "SCHOOL",
    docType: string,
  ) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingDoc(true);
    setErrorMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const endpoint =
        mode === "UNIVERSITY"
          ? `/api/v1/higher-ed/public/admissions/upload-document?document_type=${encodeURIComponent(docType)}`
          : `/api/v1/public/admissions/upload-document?document_type=${encodeURIComponent(docType)}`;
      const uploaded = await clientApiFetch<UploadedDocMeta>(endpoint, {
        method: "POST",
        locale,
        body: fd,
      });
      if (mode === "UNIVERSITY") {
        setUniDocs((prev) => [...prev, uploaded]);
      } else {
        setSchoolDocs((prev) => [...prev, uploaded]);
      }
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : isAr
            ? "فشل رفع الوثيقة. يُسمح فقط بملفات PDF/PNG/JPG/WEBP."
            : "Document upload failed. Only PDF/PNG/JPG/WEBP files are allowed.",
      );
    } finally {
      setUploadingDoc(false);
      e.target.value = "";
    }
  }

  async function handleUniversitySubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    if (!uForm.primary_specialization_id) {
      setErrorMsg(isAr ? "يرجى اختيار التخصص الجامعي المطلوب أولاً." : "Please select a university specialization first.");
      setUniStep(1);
      return;
    }
    if (serverEligibility && !serverEligibility.eligible) {
      setErrorMsg(
        isAr
          ? serverEligibility.reasons_ar.join(" ")
          : serverEligibility.reasons_en.join(" "),
      );
      return;
    }
    setSubmitting(true);
    try {
      const res = await clientApiFetch<{
        application_no: string;
        status: string;
        status_tracking_token: string;
        tracking_url?: string;
      }>("/api/v1/higher-ed/public/admissions/apply", {
        method: "POST",
        locale,
        body: JSON.stringify({
          academic_year_label: uForm.academic_year_label || "2026-2027",
          first_name_ar: uForm.first_name_ar.trim(),
          last_name_ar: uForm.last_name_ar.trim(),
          full_name_en: uForm.full_name_en.trim() || undefined,
          phone_whatsapp: uForm.phone_whatsapp.trim(),
          email: uForm.email.trim() || undefined,
          national_id_no: uForm.national_id_no.trim() || undefined,
          high_school_seat_no: uForm.high_school_seat_no.trim() || undefined,
          high_school_grad_year: Number(uForm.high_school_grad_year) || 2026,
          high_school_percentage: parsedGpa,
          high_school_stream: uForm.high_school_stream,
          high_school_name: uForm.high_school_name.trim() || undefined,
          primary_specialization_id: uForm.primary_specialization_id,
          secondary_specialization_id: uForm.secondary_specialization_id || undefined,
          documents_json: uniDocs,
        }),
      });
      setConfirmation({
        application_no: res.application_no,
        status: res.status,
        status_tracking_token: res.status_tracking_token,
        tracking_url: res.tracking_url,
        institution_mode: "UNIVERSITY",
        program_label: selectedSpec ? (isAr ? selectedSpec.name_ar : selectedSpec.name_en) : "",
        applicant_label: `${uForm.first_name_ar.trim()} ${uForm.last_name_ar.trim()}`.trim(),
      });
      uniDraft.clearDraft(initialUniForm);
      setUniDocs([]);
      setUniStep(1);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : isAr ? "فشل تقديم الطلب الجامعي." : "Failed to submit application.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSchoolSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    if (!sForm.campus_id || !sForm.target_program_grade_id) {
      setErrorMsg(
        isAr
          ? "يرجى اختيار الفرع والمرحلة / البرنامج المطلوب."
          : "Please select an available campus and grade/program.",
      );
      return;
    }
    setSubmitting(true);
    try {
      const selectedProg = catalog?.programs.find((p) => p.id === sForm.target_program_grade_id);
      const res = await clientApiFetch<{
        application_no: string;
        status: string;
        status_tracking_token: string;
        tracking_url?: string;
      }>("/api/v1/public/admissions", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: sForm.campus_id,
          target_program_grade_id: sForm.target_program_grade_id,
          student_name_en: (sForm.student_name_en || sForm.student_name_ar).trim(),
          student_name_ar: sForm.student_name_ar.trim(),
          date_of_birth: sForm.date_of_birth,
          gender: sForm.gender,
          guardian_info: {
            full_name_en: (sForm.guardian_name_en || sForm.guardian_name_ar).trim(),
            full_name_ar: (sForm.guardian_name_ar || sForm.guardian_name_en).trim(),
            phone_primary: sForm.guardian_phone.trim(),
            phone_whatsapp: sForm.guardian_phone.trim(),
            email: sForm.guardian_email.trim() || null,
            relationship: sForm.guardian_relationship,
            previous_school: sForm.previous_school.trim() || null,
          },
          documents_checklist: schoolDocs.map((d, idx) => ({
            code: d.document_type || `DOC_${idx + 1}`,
            label: d.filename,
            file_url: d.url,
            verified: false,
          })),
          public_zoning_code: sForm.public_zoning_code.trim() || null,
        }),
      });
      setConfirmation({
        application_no: res.application_no,
        status: res.status,
        status_tracking_token: res.status_tracking_token,
        tracking_url: res.tracking_url,
        institution_mode: "SCHOOL_INSTITUTE",
        program_label: selectedProg ? (isAr ? selectedProg.name_ar : selectedProg.name_en) : "",
        applicant_label: isAr ? sForm.student_name_ar.trim() : sForm.student_name_en.trim(),
      });
      schoolDraft.clearDraft({
        ...initialSchoolForm,
        campus_id: sForm.campus_id,
        target_program_grade_id: sForm.target_program_grade_id,
      });
      setSchoolDocs([]);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit application.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleTrackByPhone(e: React.FormEvent) {
    e.preventDefault();
    setTrackError(null);
    setTrackResult(null);
    try {
      if (isUniversity) {
        const qs = new URLSearchParams({
          application_no: trackRef.trim(),
          phone: trackPhone.trim(),
        });
        const data = await clientApiFetch<Record<string, unknown>>(
          `/api/v1/higher-ed/public/admissions/track?${qs.toString()}`,
          { locale },
        );
        setTrackResult(data);
      } else {
        const data = await clientApiFetch<Record<string, unknown>>(
          `/api/v1/public/admissions/${encodeURIComponent(trackRef.trim())}/status?guardian_phone=${encodeURIComponent(trackPhone.trim())}`,
          { locale },
        );
        setTrackResult(data);
      }
    } catch (err: unknown) {
      setTrackError(
        err instanceof Error
          ? err.message
          : isAr
            ? "لم يتم العثور على الطلب. تأكد من الرقم والهاتف."
            : "Application not found. Check reference number and phone.",
      );
    }
  }

  const displayName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const originUrl = typeof window !== "undefined" ? window.location.origin : "";
  const fullTrackingUrl = confirmation
    ? `${originUrl}/apply/status/${encodeURIComponent(confirmation.status_tracking_token)}`
    : "";

  const headerTitle = isUniversity
    ? isAr
      ? "بوابة القبول والتنسيق الجامعي الإلكتروني"
      : "Electronic University Admissions Portal"
    : isTraining
      ? isAr
        ? "التسجيل الإلكتروني في البرامج والدورات التدريبية"
        : "Online Training Track Enrollment"
      : isKindergarten
        ? isAr
          ? "طلب التحاق إلكتروني — الروضة والطفولة المبكرة"
          : "Online Nursery & Kindergarten Enrollment"
        : isAr
          ? "بوابة القبول والتسجيل الإلكتروني للطلاب"
          : "Online Student Admission Portal";

  return (
    <div dir={dir} className="min-h-screen bg-gradient-to-b from-slate-50 via-white to-slate-100 text-slate-900 dark:from-slate-950 dark:via-slate-950 dark:to-slate-900 dark:text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/85 backdrop-blur-md dark:border-white/10 dark:bg-slate-900/85 print:hidden">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-4">
          <Link href="/" style={{ color: "var(--brand-primary)" }} className="flex items-center gap-2 text-base font-extrabold tracking-tight">
            <span>{displayName}</span>
          </Link>
          <div className="flex items-center gap-3 text-xs">
            <Link href="/verify" className="hidden font-semibold text-emerald-700 hover:underline dark:text-emerald-400 sm:inline">
              {isAr ? "التحقق من الشهادات" : "Verify"}
            </Link>
            <NextThemeSwitcher compact />
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {isAr ? "English" : "العربية"}
            </button>
            <Link
              href="/login"
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-full px-4 py-1.5 font-bold text-white shadow-sm hover:opacity-90"
            >
              {isAr ? "بوابة الدخول" : "Portal Login"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-6xl gap-8 px-6 py-10 lg:grid-cols-12">
        <div className="rounded-2xl border border-slate-200/90 bg-white/95 p-6 shadow-sm backdrop-blur dark:border-white/10 dark:bg-slate-900/90 lg:col-span-8">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4 dark:border-white/10">
            <div>
              <span className="inline-flex items-center rounded-full bg-indigo-50 px-3 py-1 text-[11px] font-bold text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300">
                {isUniversity
                  ? isAr
                    ? "تنسيق التعليم العالي — فحص أهلية فوري"
                    : "Higher Education MOHE Eligibility"
                  : isTraining
                    ? isAr
                      ? "التعليم والتدريب المهني"
                      : "Training & Professional Tracks"
                    : isAr
                      ? "القبول والتسجيل الإلكتروني"
                      : "Digital Registrar Intake"}
              </span>
              <h1 style={{ color: "var(--brand-primary)" }} className="mt-2 text-2xl font-extrabold">
                {headerTitle}
              </h1>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                {isUniversity
                  ? isAr
                    ? "اختر الكلية والتخصص، تحقق من أهليتك حسب نسبة الثانوية والقسم، وارفع وثائقك للحصول على بطاقة تأكيد برمز QR."
                    : "Choose your faculty and major, verify live MOHE stream & GPA eligibility, upload documents, and receive an instant QR confirmation card."
                  : isAr
                    ? "يتم حفظ الطلب مباشرة في سجل القبول والتسجيل وإرسال رمز التتبع تلقائياً عبر البريد والواتساب."
                    : "Your application is submitted directly to the registrar with an instant QR tracking card and Email/WhatsApp receipt."}
              </p>
            </div>
          </div>

          {loadingCatalog ? (
            <div className="mt-6 rounded-xl border border-dashed p-10 text-center text-xs text-slate-500">
              {isAr ? "جاري تحميل البرامج والتخصصات المتاحة..." : "Loading live programs and specializations..."}
            </div>
          ) : catalogError ? (
            <div className="mt-6 rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-700">
              {catalogError}
            </div>
          ) : catalog && !catalog.admissions_open ? (
            <div className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-5 text-sm font-semibold text-amber-900">
              {isAr ? "باب القبول الإلكتروني مغلق حالياً لهذه المؤسسة." : "Online admissions are currently closed for this institution."}
            </div>
          ) : confirmation ? (
            /* Printable Application Confirmation Card with QR */
            <div className="mt-6 space-y-5 rounded-2xl border-2 border-emerald-300 bg-gradient-to-br from-emerald-50 via-white to-teal-50 p-6 dark:border-emerald-700/60 dark:from-emerald-950/40 dark:via-slate-900 dark:to-slate-900">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1">
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-3 py-1 text-[11px] font-bold text-white">
                    {isAr ? "✓ تم استلام طلبك بنجاح" : "✓ Application Received"}
                  </span>
                  <h2 className="text-xl font-extrabold text-emerald-950 dark:text-emerald-200">
                    {isAr ? "بطاقة تأكيد طلب القبول الإلكتروني" : "Application Confirmation Card"}
                  </h2>
                  <p className="text-xs text-emerald-800/80 dark:text-emerald-300/80">
                    {displayName} · {confirmation.program_label}
                  </p>
                </div>

                {/* Self-hosted Scannable SVG QR Code */}
                <div className="rounded-xl border border-emerald-200 bg-white p-2 shadow-sm">
                  <img
                    src={`/api/v1/public/admissions/qr/${encodeURIComponent(confirmation.status_tracking_token)}`}
                    alt={confirmation.status_tracking_token}
                    className="h-28 w-28"
                  />
                </div>
              </div>

              <div className="grid gap-3 text-xs sm:grid-cols-3">
                <div className="rounded-xl border border-emerald-200/80 bg-white/90 p-3 dark:border-emerald-800/40 dark:bg-slate-950/70">
                  <div className="text-slate-500">{isAr ? "رقم الطلب المرجعي" : "Application Reference"}</div>
                  <div className="mt-1 font-mono text-sm font-extrabold text-slate-900 dark:text-white">
                    {confirmation.application_no}
                  </div>
                </div>
                <div className="rounded-xl border border-emerald-200/80 bg-white/90 p-3 dark:border-emerald-800/40 dark:bg-slate-950/70">
                  <div className="text-slate-500">{isAr ? "رمز التتبع المباشر" : "Tracking Token"}</div>
                  <div className="mt-1 break-all font-mono text-xs font-bold text-indigo-700 dark:text-indigo-300">
                    {confirmation.status_tracking_token}
                  </div>
                </div>
                <div className="rounded-xl border border-emerald-200/80 bg-white/90 p-3 dark:border-emerald-800/40 dark:bg-slate-950/70">
                  <div className="text-slate-500">{isAr ? "مقدم الطلب" : "Applicant"}</div>
                  <div className="mt-1 font-bold text-slate-900 dark:text-white">{confirmation.applicant_label}</div>
                </div>
              </div>

              <div className="rounded-xl border border-emerald-200 bg-white/80 p-3 text-xs text-slate-600 dark:border-emerald-800/40 dark:bg-slate-950/60 dark:text-slate-300">
                {isAr
                  ? "تمت جدولة إشعار التأكيد برابط المتابعة تلقائياً عبر البريد الإلكتروني والواتساب. احتفظ بهذه البطاقة أو امسح رمز QR لمتابعة حالة الطلب."
                  : "A confirmation notification with your live tracking link has been queued via Email/WhatsApp. Keep or print this card to monitor your admission status."}
              </div>

              <div className="flex flex-wrap items-center gap-3 print:hidden">
                <Link
                  href={`/apply/status/${encodeURIComponent(confirmation.status_tracking_token)}`}
                  style={{ backgroundColor: "var(--brand-primary)" }}
                  className="rounded-xl px-4 py-2.5 text-xs font-bold text-white shadow-sm hover:opacity-90"
                >
                  {isAr ? "فتح شاشة متابعة حالة الطلب" : "Open Live Status Timeline"}
                </Link>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(fullTrackingUrl);
                      setCopiedLink(true);
                      setTimeout(() => setCopiedLink(false), 2500);
                    } catch {
                      // ignore clipboard restrictions
                    }
                  }}
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-bold text-slate-800 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-800 dark:text-white"
                >
                  {copiedLink
                    ? isAr
                      ? "✓ تم نسخ رابط المتابعة"
                      : "✓ Tracking Link Copied"
                    : isAr
                      ? "نسخ رابط المتابعة"
                      : "Copy Tracking Link"}
                </button>
                <button
                  type="button"
                  onClick={() => window.print()}
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-bold text-slate-800 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-800 dark:text-white"
                >
                  {isAr ? "طباعة البطاقة" : "Print Card"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmation(null)}
                  className="ms-auto text-xs font-semibold text-slate-600 underline dark:text-slate-300"
                >
                  {isAr ? "تقديم طلب جديد" : "Submit another application"}
                </button>
              </div>
            </div>
          ) : isUniversity ? (
            /* ============================================================
               HIGHER EDUCATION MULTI-STEP APPLICATION (COLLEGE_UNIVERSITY)
               ============================================================ */
            <form onSubmit={handleUniversitySubmit} className="mt-6 space-y-5 text-sm">
              <DraftStatusBar
                isAr={isAr}
                hasRestoredDraft={uniDraft.hasRestoredDraft}
                isDirty={uniDraft.isDirty}
                lastSavedAt={uniDraft.lastSavedAt}
                onReset={() => {
                  uniDraft.clearDraft(initialUniForm);
                  setUniDocs([]);
                  setUniStep(1);
                }}
              />

              {/* Stepper Pills */}
              <div className="grid grid-cols-3 gap-2 text-xs">
                {(
                  [
                    [1, "1. الكلية والتخصص", "1. Faculty & Major"],
                    [2, "2. البيانات والأهلية", "2. Profile & MOHE Check"],
                    [3, "3. الوثائق والإرسال", "3. Documents & Submit"],
                  ] as const
                ).map(([stepNum, arLabel, enLabel]) => (
                  <button
                    key={stepNum}
                    type="button"
                    onClick={() => setUniStep(stepNum)}
                    className={`rounded-xl border px-3 py-2.5 text-center font-bold transition ${
                      uniStep === stepNum
                        ? "border-indigo-600 bg-indigo-600 text-white shadow-sm"
                        : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800/70 dark:text-slate-300"
                    }`}
                  >
                    {isAr ? arLabel : enLabel}
                  </button>
                ))}
              </div>

              {errorMsg && (
                <div dir="auto" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs font-semibold text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/50 dark:text-rose-200">
                  {errorMsg}
                </div>
              )}

              {uniStep === 1 && (
                <div className="space-y-4">
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="sm:col-span-2">
                      <label htmlFor="uni-spec-search" className="block text-xs font-semibold">
                        {isAr ? "بحث في الكليات والتخصصات" : "Search Faculties & Specializations"}
                      </label>
                      <input
                        id="uni-spec-search"
                        name="uni_spec_search"
                        type="text"
                        value={uniSearch}
                        onChange={(e) => setUniSearch(e.target.value)}
                        placeholder={isAr ? "مثال: الطب، الهندسة، علوم الحاسوب..." : "e.g. Medicine, Engineering, CS..."}
                        className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                      />
                    </div>
                    <div>
                      <label htmlFor="uni-stream-filter" className="block text-xs font-semibold">
                        {isAr ? "تصفية حسب قسم الثانوية" : "Filter by HS Stream"}
                      </label>
                      <select
                        id="uni-stream-filter"
                        name="uni_stream_filter"
                        value={uniStreamFilter}
                        onChange={(e) => setUniStreamFilter(e.target.value as "ALL" | HsStream)}
                        className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                      >
                        <option value="ALL">{isAr ? "جميع الأقسام" : "All Streams"}</option>
                        <option value="SCIENTIFIC">{isAr ? "علمي" : "Scientific"}</option>
                        <option value="LITERARY">{isAr ? "أدبي" : "Literary"}</option>
                        <option value="TECHNICAL">{isAr ? "تقني / مهني" : "Technical"}</option>
                      </select>
                    </div>
                  </div>

                  {filteredFaculties.length === 0 ? (
                    <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                      {isAr ? "لا توجد تخصصات مطابقة للبحث حالياً." : "No matching specializations published."}
                    </div>
                  ) : (
                    <div className="space-y-4">
                      {filteredFaculties.map((fac) => (
                        <div key={fac.id} className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-slate-950/60">
                          <div className="flex items-center justify-between gap-2">
                            <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                              {isAr ? fac.name_ar : fac.name_en}
                            </h3>
                            <span className="font-mono text-[11px] font-bold text-indigo-600 dark:text-indigo-400">
                              {fac.code}
                            </span>
                          </div>
                          <div className="grid gap-3 sm:grid-cols-2">
                            {fac.specializations.map((sp) => {
                              const isPicked = uForm.primary_specialization_id === sp.id;
                              const deg = DEGREE_LABELS[sp.degree_level] || { ar: sp.degree_level, en: sp.degree_level };
                              return (
                                <button
                                  key={sp.id}
                                  type="button"
                                  onClick={() => setUForm({ ...uForm, primary_specialization_id: sp.id })}
                                  className={`flex flex-col justify-between rounded-xl border p-3.5 text-start transition ${
                                    isPicked
                                      ? "border-indigo-600 bg-indigo-50/90 ring-2 ring-indigo-500/30 dark:bg-indigo-950/50"
                                      : "border-slate-200 bg-white hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900"
                                  }`}
                                >
                                  <div>
                                    <div className="flex items-center justify-between gap-2">
                                      <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                                        {isAr ? deg.ar : deg.en}
                                      </span>
                                      <span className="font-mono text-[11px] font-bold text-emerald-700 dark:text-emerald-400">
                                        {isAr ? `حد أدنى ${sp.min_high_school_gpa}%` : `Min ${sp.min_high_school_gpa}%`}
                                      </span>
                                    </div>
                                    <div className="mt-2 text-sm font-bold text-slate-900 dark:text-white">
                                      {isAr ? sp.name_ar : sp.name_en}
                                    </div>
                                    <div className="mt-1.5 flex flex-wrap gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                                      <span>{sp.total_credit_hours} {isAr ? "ساعة معتمدة" : "Cr. Hrs"}</span>
                                      <span>·</span>
                                      <span className="tabular-nums">
                                        {Number(sp.annual_tuition_fee).toLocaleString()} {uniCurrency}/{isAr ? "سنة" : "yr"}
                                      </span>
                                    </div>
                                  </div>
                                  <div className="mt-2.5 flex flex-wrap gap-1">
                                    {sp.allowed_high_school_streams.map((st) => (
                                      <span
                                        key={st}
                                        className="rounded-full bg-indigo-100/80 px-2 py-0.5 text-[10px] font-semibold text-indigo-800 dark:bg-indigo-900/50 dark:text-indigo-200"
                                      >
                                        {isAr ? STREAM_LABELS[st]?.ar || st : STREAM_LABELS[st]?.en || st}
                                      </span>
                                    ))}
                                  </div>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={!uForm.primary_specialization_id}
                      onClick={() => setUniStep(2)}
                      style={{ backgroundColor: "var(--brand-primary)" }}
                      className="rounded-xl px-5 py-2.5 text-xs font-bold text-white disabled:opacity-40"
                    >
                      {isAr ? "التالي: بيانات الطالب وفحص الأهلية ←" : "Next: Applicant Profile & MOHE Check →"}
                    </button>
                  </div>
                </div>
              )}

              {uniStep === 2 && (
                <div className="space-y-4">
                  {selectedSpec && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50/70 px-4 py-3 text-xs dark:border-indigo-800/60 dark:bg-indigo-950/40">
                      <div>
                        <span className="text-slate-500">{isAr ? "التخصص المختار:" : "Selected Specialization:"}</span>{" "}
                        <strong className="text-indigo-900 dark:text-indigo-200">
                          {isAr ? selectedSpec.name_ar : selectedSpec.name_en}
                        </strong>
                      </div>
                      <button type="button" onClick={() => setUniStep(1)} className="font-bold text-indigo-700 underline dark:text-indigo-300">
                        {isAr ? "تغيير التخصص" : "Change Major"}
                      </button>
                    </div>
                  )}

                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <label htmlFor="uni-first-name-ar" className="block text-xs font-semibold">
                        {isAr ? "الاسم الأول والوالد (بالعربية) *" : "First & Middle Name (Arabic) *"}
                      </label>
                      <input
                        id="uni-first-name-ar"
                        name="first_name_ar"
                        type="text"
                        required
                        value={uForm.first_name_ar}
                        onChange={(e) => setUForm({ ...uForm, first_name_ar: e.target.value })}
                        className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                      />
                    </div>
                    <div>
                      <label htmlFor="uni-last-name-ar" className="block text-xs font-semibold">
                        {isAr ? "اللقب / اسم العائلة (بالعربية) *" : "Last Name (Arabic) *"}
                      </label>
                      <input
                        id="uni-last-name-ar"
                        name="last_name_ar"
                        type="text"
                        required
                        value={uForm.last_name_ar}
                        onChange={(e) => setUForm({ ...uForm, last_name_ar: e.target.value })}
                        className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                      />
                    </div>
                    <div>
                      <label htmlFor="uni-full-name-en" className="block text-xs font-semibold">
                        {isAr ? "الاسم الكامل بالإنجليزية" : "Full Name (English)"}
                      </label>
                      <input
                        id="uni-full-name-en"
                        name="full_name_en"
                        type="text"
                        value={uForm.full_name_en}
                        onChange={(e) => setUForm({ ...uForm, full_name_en: e.target.value })}
                        className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                      />
                    </div>
                    <div>
                      <label htmlFor="uni-phone-whatsapp" className="block text-xs font-semibold">
                        {isAr ? "رقم الواتساب / الهاتف *" : "WhatsApp / Mobile Number *"}
                      </label>
                      <input
                        id="uni-phone-whatsapp"
                        name="phone_whatsapp"
                        type="tel"
                        required
                        placeholder="+96777..."
                        value={uForm.phone_whatsapp}
                        onChange={(e) => setUForm({ ...uForm, phone_whatsapp: e.target.value })}
                        className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                      />
                    </div>
                    <div>
                      <label htmlFor="uni-email" className="block text-xs font-semibold">
                        {isAr ? "البريد الإلكتروني (لاستلام إشعار القبول)" : "Email Address (for confirmation)"}
                      </label>
                      <input
                        id="uni-email"
                        name="email"
                        type="email"
                        value={uForm.email}
                        onChange={(e) => setUForm({ ...uForm, email: e.target.value })}
                        className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                      />
                    </div>
                    <div>
                      <label htmlFor="uni-national-id" className="block text-xs font-semibold">
                        {isAr ? "رقم البطاقة الشخصية / الجواز" : "National ID / Passport No."}
                      </label>
                      <input
                        id="uni-national-id"
                        name="national_id_no"
                        type="text"
                        value={uForm.national_id_no}
                        onChange={(e) => setUForm({ ...uForm, national_id_no: e.target.value })}
                        className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                      />
                    </div>
                  </div>

                  {/* High School & Live MOHE Eligibility Check */}
                  <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-slate-950/60">
                    <div className="text-xs font-extrabold text-slate-800 dark:text-slate-200">
                      {isAr ? "بيانات الثانوية العامة وفحص الأهلية المباشر (MOHE)" : "High School Transcript & Live MOHE Eligibility"}
                    </div>
                    <div className="grid gap-4 sm:grid-cols-3">
                      <div>
                        <label htmlFor="uni-hs-stream" className="block text-xs font-semibold">
                          {isAr ? "قسم الثانوية *" : "High School Stream *"}
                        </label>
                        <select
                          id="uni-hs-stream"
                          name="high_school_stream"
                          value={uForm.high_school_stream}
                          onChange={(e) => setUForm({ ...uForm, high_school_stream: e.target.value as HsStream })}
                          className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-900"
                        >
                          <option value="SCIENTIFIC">{isAr ? "علمي" : "Scientific"}</option>
                          <option value="LITERARY">{isAr ? "أدبي" : "Literary"}</option>
                          <option value="TECHNICAL">{isAr ? "تقني / مهني" : "Technical"}</option>
                        </select>
                      </div>
                      <div>
                        <label htmlFor="uni-hs-percentage" className="block text-xs font-semibold">
                          {isAr ? "معدل الثانوية العامة (%) *" : "High School GPA (%) *"}
                        </label>
                        <input
                          id="uni-hs-percentage"
                          name="high_school_percentage"
                          type="number"
                          step="0.01"
                          min="40"
                          max="100"
                          required
                          placeholder="85.50"
                          value={uForm.high_school_percentage}
                          onChange={(e) => setUForm({ ...uForm, high_school_percentage: e.target.value })}
                          className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm tabular-nums dark:border-white/15 dark:bg-slate-900"
                        />
                      </div>
                      <div>
                        <label htmlFor="uni-hs-seat" className="block text-xs font-semibold">
                          {isAr ? "رقم الجلوس" : "HS Seat Number"}
                        </label>
                        <input
                          id="uni-hs-seat"
                          name="high_school_seat_no"
                          type="text"
                          value={uForm.high_school_seat_no}
                          onChange={(e) => setUForm({ ...uForm, high_school_seat_no: e.target.value })}
                          className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-900"
                        />
                      </div>
                    </div>

                    {serverEligibility && (
                      <div
                        role="status"
                        className={`rounded-xl border p-3 text-xs font-semibold ${
                          serverEligibility.eligible
                            ? "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200"
                            : "border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-200"
                        }`}
                      >
                        {serverEligibility.eligible
                          ? isAr
                            ? "✓ مستوفٍ لشروط القبول الأكاديمي (المعدل والقسم مطابقان لمعايير التخصص)."
                            : "✓ Eligible for admission (GPA and high school stream satisfy specialization requirements)."
                          : isAr
                            ? `✕ غير مستوفٍ للشروط: ${serverEligibility.reasons_ar.join(" ")}`
                            : `✕ Eligibility requirement not met: ${serverEligibility.reasons_en.join(" ")}`}
                      </div>
                    )}
                  </div>

                  <div className="flex items-center justify-between">
                    <button
                      type="button"
                      onClick={() => setUniStep(1)}
                      className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold dark:border-white/15"
                    >
                      {isAr ? "→ السابق" : "← Previous"}
                    </button>
                    <button
                      type="button"
                      disabled={Boolean(serverEligibility && !serverEligibility.eligible)}
                      onClick={() => setUniStep(3)}
                      style={{ backgroundColor: "var(--brand-primary)" }}
                      className="rounded-xl px-5 py-2.5 text-xs font-bold text-white disabled:opacity-40"
                    >
                      {isAr ? "التالي: رفع الوثائق والإرسال ←" : "Next: Documents & Submit →"}
                    </button>
                  </div>
                </div>
              )}

              {uniStep === 3 && (
                <div className="space-y-4">
                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-slate-950/60">
                    <label htmlFor="uni-doc-upload" className="block text-xs font-extrabold">
                      {isAr
                        ? "رفع الوثائق المطلوبة (استمارة الثانوية، الهوية، صورة شخصية — PDF / PNG / JPG / WEBP)"
                        : "Upload Required Documents (High School Cert, National ID — PDF / PNG / JPG / WEBP)"}
                    </label>
                    <input
                      id="uni-doc-upload"
                      name="admission_document"
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg,.webp"
                      disabled={uploadingDoc}
                      onChange={(e) => handleDocUpload(e, "UNIVERSITY", "HIGH_SCHOOL_CERT")}
                      className="mt-2 block w-full text-xs file:me-3 file:rounded-lg file:border-0 file:bg-indigo-600 file:px-3 file:py-1.5 file:text-xs file:font-bold file:text-white"
                    />
                    {uploadingDoc && (
                      <div className="mt-2 text-xs text-indigo-600">
                        {isAr ? "جاري فحص التوقيع الرقمي للملف ورفعه..." : "Validating file magic bytes & uploading..."}
                      </div>
                    )}
                    {uniDocs.length > 0 && (
                      <ul className="mt-3 space-y-1.5 text-xs">
                        {uniDocs.map((d, idx) => (
                          <li
                            key={`${d.url}-${idx}`}
                            className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2 dark:border-white/10 dark:bg-slate-900"
                          >
                            <span className="truncate font-semibold">{d.filename}</span>
                            <button
                              type="button"
                              onClick={() => setUniDocs((prev) => prev.filter((_, i) => i !== idx))}
                              className="text-rose-600 hover:underline"
                            >
                              {isAr ? "حذف" : "Remove"}
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="flex items-center justify-between">
                    <button
                      type="button"
                      onClick={() => setUniStep(2)}
                      className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold dark:border-white/15"
                    >
                      {isAr ? "→ السابق" : "← Previous"}
                    </button>
                    <button
                      type="submit"
                      disabled={submitting || Boolean(serverEligibility && !serverEligibility.eligible)}
                      style={{ backgroundColor: "var(--brand-primary)" }}
                      className="rounded-xl px-6 py-2.5 text-xs font-extrabold text-white shadow-sm hover:opacity-90 disabled:opacity-50"
                    >
                      {submitting
                        ? isAr
                          ? "جاري إرسال طلب التنسيق..."
                          : "Submitting application..."
                        : isAr
                          ? "تأكيد وإرسال الطلب الجامعي"
                          : "Confirm & Submit University Application"}
                    </button>
                  </div>
                </div>
              )}
            </form>
          ) : (
            /* ============================================================
               K-12 / KINDERGARTEN / TRAINING INSTITUTE APPLICATION
               ============================================================ */
            <form onSubmit={handleSchoolSubmit} className="mt-6 space-y-4 text-sm">
              <DraftStatusBar
                isAr={isAr}
                hasRestoredDraft={schoolDraft.hasRestoredDraft}
                isDirty={schoolDraft.isDirty}
                lastSavedAt={schoolDraft.lastSavedAt}
                onReset={() => {
                  schoolDraft.clearDraft({
                    ...initialSchoolForm,
                    campus_id: catalog?.campuses[0]?.id || "",
                    target_program_grade_id: catalog?.programs[0]?.id || "",
                  });
                  setSchoolDocs([]);
                }}
              />
              {errorMsg && (
                <div dir="auto" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs font-semibold text-rose-700">
                  {errorMsg}
                </div>
              )}

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="apply-campus-id" className="block text-xs font-semibold">
                    {isAr ? "الفرع / المجمع *" : "Campus *"}
                  </label>
                  <select
                    id="apply-campus-id"
                    name="campus_id"
                    required
                    value={sForm.campus_id}
                    onChange={(e) => {
                      const cid = e.target.value;
                      const progs = (catalog?.programs || []).filter((p) => p.campus_id === cid);
                      setSForm({
                        ...sForm,
                        campus_id: cid,
                        target_program_grade_id: progs[0]?.id || "",
                      });
                    }}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  >
                    {(catalog?.campuses || []).map((c) => (
                      <option key={c.id} value={c.id}>
                        {isAr ? c.name_ar : c.name_en} ({c.code})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="apply-program-grade-id" className="block text-xs font-semibold">
                    {isTraining
                      ? isAr
                        ? "المسار / البرنامج التدريبي *"
                        : "Training Track / Program *"
                      : isKindergarten
                        ? isAr
                          ? "المستوى العمري / الروضة *"
                          : "Nursery / KG Stage *"
                        : isAr
                          ? "المرحلة / الصف الدراسي *"
                          : "Target Stage / Grade *"}
                  </label>
                  <select
                    id="apply-program-grade-id"
                    name="target_program_grade_id"
                    required
                    value={sForm.target_program_grade_id}
                    onChange={(e) => setSForm({ ...sForm, target_program_grade_id: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  >
                    {campusPrograms.map((p) => (
                      <option key={p.id} value={p.id}>
                        {isAr ? p.name_ar : p.name_en} ({p.code})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="apply-student-name-ar" className="block text-xs font-semibold">
                    {isTraining
                      ? isAr
                        ? "اسم المتدرب/ة (بالعربية) *"
                        : "Trainee Full Name (Arabic) *"
                      : isAr
                        ? "اسم الطالب/ة الرباعي (بالعربية) *"
                        : "Student Full Name (Arabic) *"}
                  </label>
                  <input
                    id="apply-student-name-ar"
                    name="student_name_ar"
                    type="text"
                    required
                    value={sForm.student_name_ar}
                    onChange={(e) => setSForm({ ...sForm, student_name_ar: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-student-name-en" className="block text-xs font-semibold">
                    {isAr ? "الاسم بالإنجليزية *" : "Student Full Name (English) *"}
                  </label>
                  <input
                    id="apply-student-name-en"
                    name="student_name_en"
                    type="text"
                    required
                    value={sForm.student_name_en}
                    onChange={(e) => setSForm({ ...sForm, student_name_en: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-dob" className="block text-xs font-semibold">
                    {isAr ? "تاريخ الميلاد *" : "Date of Birth *"}
                  </label>
                  <input
                    id="apply-dob"
                    name="date_of_birth"
                    type="date"
                    required
                    value={sForm.date_of_birth}
                    onChange={(e) => setSForm({ ...sForm, date_of_birth: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-gender" className="block text-xs font-semibold">
                    {isAr ? "الجنس *" : "Gender *"}
                  </label>
                  <select
                    id="apply-gender"
                    name="gender"
                    value={sForm.gender}
                    onChange={(e) => setSForm({ ...sForm, gender: e.target.value as "MALE" | "FEMALE" })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="MALE">{isAr ? "ذكر" : "Male"}</option>
                    <option value="FEMALE">{isAr ? "أنثى" : "Female"}</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="apply-guardian-name-ar" className="block text-xs font-semibold">
                    {isAr ? "اسم ولي الأمر (بالعربية) *" : "Guardian Full Name (Arabic) *"}
                  </label>
                  <input
                    id="apply-guardian-name-ar"
                    name="guardian_name_ar"
                    type="text"
                    required
                    value={sForm.guardian_name_ar}
                    onChange={(e) => setSForm({ ...sForm, guardian_name_ar: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-guardian-phone" className="block text-xs font-semibold">
                    {isAr ? "هاتف / واتساب ولي الأمر *" : "Guardian Phone / WhatsApp *"}
                  </label>
                  <input
                    id="apply-guardian-phone"
                    name="guardian_phone"
                    type="tel"
                    required
                    placeholder="+96777..."
                    value={sForm.guardian_phone}
                    onChange={(e) => setSForm({ ...sForm, guardian_phone: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-guardian-email" className="block text-xs font-semibold">
                    {isAr ? "البريد الإلكتروني لولي الأمر (اختياري)" : "Guardian Email (optional)"}
                  </label>
                  <input
                    id="apply-guardian-email"
                    name="guardian_email"
                    type="email"
                    value={sForm.guardian_email}
                    onChange={(e) => setSForm({ ...sForm, guardian_email: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-previous-school" className="block text-xs font-semibold">
                    {isAr ? "المدرسة / المؤسسة السابقة (اختياري)" : "Previous School / Institution"}
                  </label>
                  <input
                    id="apply-previous-school"
                    name="previous_school"
                    type="text"
                    value={sForm.previous_school}
                    onChange={(e) => setSForm({ ...sForm, previous_school: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                {catalog?.institution_sector === "PUBLIC" && (
                  <div className="sm:col-span-2">
                    <label htmlFor="apply-zoning-code" className="block text-xs font-semibold">
                      {isAr ? "رمز النطاق الجغرافي (للمدارس الحكومية)" : "Catchment Zoning Code (Public Schools)"}
                    </label>
                    <input
                      id="apply-zoning-code"
                      name="public_zoning_code"
                      type="text"
                      value={sForm.public_zoning_code}
                      onChange={(e) => setSForm({ ...sForm, public_zoning_code: e.target.value })}
                      className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                    />
                  </div>
                )}
              </div>

              {/* Document Upload (Magic-byte validated) */}
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-slate-950/60">
                <label htmlFor="school-doc-upload" className="block text-xs font-bold">
                  {isAr
                    ? "إرفاق الوثائق (شهادة الميلاد / آخر شهادة دراسية — PDF / PNG / JPG / WEBP)"
                    : "Attach Documents (Birth Certificate / Prior Report Card — PDF / PNG / JPG / WEBP)"}
                </label>
                <input
                  id="school-doc-upload"
                  name="school_admission_document"
                  type="file"
                  accept=".pdf,.png,.jpg,.jpeg,.webp"
                  disabled={uploadingDoc}
                  onChange={(e) => handleDocUpload(e, "SCHOOL", "BIRTH_OR_TRANSCRIPT")}
                  className="mt-2 block w-full text-xs file:me-3 file:rounded-lg file:border-0 file:bg-indigo-600 file:px-3 file:py-1.5 file:text-xs file:font-bold file:text-white"
                />
                {schoolDocs.length > 0 && (
                  <ul className="mt-2 space-y-1 text-xs">
                    {schoolDocs.map((d, idx) => (
                      <li key={`${d.url}-${idx}`} className="flex items-center justify-between rounded-lg border bg-white px-3 py-1.5 dark:border-white/10 dark:bg-slate-900">
                        <span className="truncate font-semibold">{d.filename}</span>
                        <button
                          type="button"
                          onClick={() => setSchoolDocs((prev) => prev.filter((_, i) => i !== idx))}
                          className="text-rose-600 hover:underline"
                        >
                          {isAr ? "حذف" : "Remove"}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <button
                type="submit"
                disabled={submitting}
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="w-full rounded-xl px-5 py-3 text-sm font-extrabold text-white shadow-sm hover:opacity-90 disabled:opacity-50"
              >
                {submitting
                  ? isAr
                    ? "جاري تسجيل الطلب..."
                    : "Submitting application..."
                  : isAr
                    ? "إرسال طلب الالتحاق وإصدار بطاقة التتبع"
                    : "Submit Admission Application"}
              </button>
            </form>
          )}
        </div>

        {/* Sidebar: Direct Status Tracker (by Token OR Reference + Phone) */}
        <aside className="space-y-5 lg:col-span-4 print:hidden">
          <div className="rounded-2xl border border-slate-200 bg-white/95 p-5 shadow-sm dark:border-white/10 dark:bg-slate-900/90">
            <h2 className="text-sm font-extrabold">
              {isAr ? "متابعة حالة الطلب برمز التتبع المباشر" : "Track by Direct Token / QR"}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {isAr
                ? "أدخل رمز التتبع (مثال: APPTRK-...) لفتح المسار الزمني للطلب."
                : "Enter your tracking token (e.g. APPTRK-...) to open the live status timeline."}
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (trackTokenInput.trim()) {
                  router.push(`/apply/status/${encodeURIComponent(trackTokenInput.trim())}`);
                }
              }}
              className="mt-3 space-y-2.5 text-xs"
            >
              <label htmlFor="track-token-input" className="sr-only">
                {isAr ? "رمز التتبع" : "Tracking Token"}
              </label>
              <input
                id="track-token-input"
                name="tracking_token"
                type="text"
                required
                placeholder="APPTRK-..."
                value={trackTokenInput}
                onChange={(e) => setTrackTokenInput(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
              />
              <button
                type="submit"
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="w-full rounded-xl px-4 py-2 font-bold text-white hover:opacity-90"
              >
                {isAr ? "عرض مسار الطلب" : "Open Status Timeline"}
              </button>
            </form>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white/95 p-5 shadow-sm dark:border-white/10 dark:bg-slate-900/90">
            <h2 className="text-sm font-extrabold">
              {isAr ? "الاستعلام برقم الطلب ورقم الهاتف" : "Lookup by Reference & Phone"}
            </h2>
            <form onSubmit={handleTrackByPhone} className="mt-3 space-y-3 text-xs">
              <div>
                <label htmlFor="track-ref-no" className="block font-semibold">
                  {isAr ? "رقم الطلب المرجعي" : "Application Reference No."}
                </label>
                <input
                  id="track-ref-no"
                  name="application_no"
                  type="text"
                  required
                  placeholder={isUniversity ? "ADM-2026-..." : "APP-2026-..."}
                  value={trackRef}
                  onChange={(e) => setTrackRef(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
                />
              </div>
              <div>
                <label htmlFor="track-phone" className="block font-semibold">
                  {isAr ? "رقم الهاتف / الواتساب" : "Registered Phone / WhatsApp"}
                </label>
                <input
                  id="track-phone"
                  name="track_phone"
                  type="tel"
                  required
                  placeholder="+96777..."
                  value={trackPhone}
                  onChange={(e) => setTrackPhone(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                />
              </div>
              <button
                type="submit"
                className="w-full rounded-xl border border-slate-300 bg-slate-900 px-4 py-2 font-bold text-white hover:opacity-90 dark:border-white/15 dark:bg-indigo-600"
              >
                {isAr ? "استعلام فوري" : "Check Status"}
              </button>
            </form>

            {trackError && (
              <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                {trackError}
              </div>
            )}

            {trackResult && (
              <div className="mt-3 space-y-1.5 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200">
                <div className="font-mono font-bold">{String(trackResult.application_no || "")}</div>
                <div>
                  {isAr ? "الحالة:" : "Status:"} <strong>{String(trackResult.status || "")}</strong>
                </div>
                {Boolean(trackResult.issued_academic_no) && (
                  <div>
                    {isAr ? "الرقم الأكاديمي:" : "Academic ID:"}{" "}
                    <strong className="font-mono">{String(trackResult.issued_academic_no)}</strong>
                  </div>
                )}
              </div>
            )}
          </div>
        </aside>
      </main>
    </div>
  );
}
