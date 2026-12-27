"use client";

import React, { useMemo, useState } from "react";

export interface UniversitySpecializationItem {
  id: string;
  code: string;
  faculty_name_ar: string;
  faculty_name_en: string;
  name_ar: string;
  name_en: string;
  min_high_school_gpa: number;
  allowed_streams: ("SCIENTIFIC" | "LITERARY" | "TECHNICAL")[];
  credit_hours: number;
  annual_fee: number;
}

const DEFAULT_YEMENI_SPECIALIZATIONS: UniversitySpecializationItem[] = [
  { id: "sp-clin-pharm", code: "PHARM-CL", faculty_name_ar: "كلية العلوم الطبية", faculty_name_en: "Faculty of Medical Sciences", name_ar: "صيدلة سريرية", name_en: "Clinical Pharmacy", min_high_school_gpa: 80, allowed_streams: ["SCIENTIFIC"], credit_hours: 172, annual_fee: 1800 },
  { id: "sp-gen-pharm", code: "PHARM-GN", faculty_name_ar: "كلية العلوم الطبية", faculty_name_en: "Faculty of Medical Sciences", name_ar: "صيدلة عامة", name_en: "General Pharmacy", min_high_school_gpa: 78, allowed_streams: ["SCIENTIFIC"], credit_hours: 165, annual_fee: 1600 },
  { id: "sp-nursing", code: "MED-NURS", faculty_name_ar: "كلية العلوم الطبية", faculty_name_en: "Faculty of Medical Sciences", name_ar: "التمريض", name_en: "Nursing", min_high_school_gpa: 65, allowed_streams: ["SCIENTIFIC"], credit_hours: 138, annual_fee: 950 },
  { id: "sp-midwife", code: "MED-MIDW", faculty_name_ar: "كلية العلوم الطبية", faculty_name_en: "Faculty of Medical Sciences", name_ar: "القبالة", name_en: "Midwifery", min_high_school_gpa: 65, allowed_streams: ["SCIENTIFIC"], credit_hours: 136, annual_fee: 900 },
  { id: "sp-mecha", code: "ENG-MECH", faculty_name_ar: "كلية الهندسة والحوسبة الذكية", faculty_name_en: "Faculty of Engineering & Smart Computing", name_ar: "هندسة ميكاترونكس", name_en: "Mechatronics Engineering", min_high_school_gpa: 75, allowed_streams: ["SCIENTIFIC"], credit_hours: 160, annual_fee: 1500 },
  { id: "sp-biomed", code: "ENG-BMED", faculty_name_ar: "كلية الهندسة والحوسبة الذكية", faculty_name_en: "Faculty of Engineering & Smart Computing", name_ar: "هندسة معدات طبية", name_en: "Biomedical Equipment Engineering", min_high_school_gpa: 75, allowed_streams: ["SCIENTIFIC"], credit_hours: 160, annual_fee: 1500 },
  { id: "sp-interior", code: "ENG-INTD", faculty_name_ar: "كلية الهندسة والحوسبة الذكية", faculty_name_en: "Faculty of Engineering & Smart Computing", name_ar: "هندسة التصميم الداخلي", name_en: "Interior Design Engineering", min_high_school_gpa: 70, allowed_streams: ["SCIENTIFIC", "TECHNICAL"], credit_hours: 152, annual_fee: 1300 },
  { id: "sp-ai", code: "CS-AI", faculty_name_ar: "كلية الهندسة والحوسبة الذكية", faculty_name_en: "Faculty of Engineering & Smart Computing", name_ar: "الذكاء الاصطناعي", name_en: "Artificial Intelligence", min_high_school_gpa: 70, allowed_streams: ["SCIENTIFIC"], credit_hours: 136, annual_fee: 1250 },
  { id: "sp-cyber", code: "CS-CYBER", faculty_name_ar: "كلية الهندسة والحوسبة الذكية", faculty_name_en: "Faculty of Engineering & Smart Computing", name_ar: "الأمن السيبراني", name_en: "Cybersecurity", min_high_school_gpa: 70, allowed_streams: ["SCIENTIFIC"], credit_hours: 136, annual_fee: 1250 },
  { id: "sp-it", code: "CS-IT", faculty_name_ar: "كلية الهندسة والحوسبة الذكية", faculty_name_en: "Faculty of Engineering & Smart Computing", name_ar: "تقنية معلومات", name_en: "Information Technology", min_high_school_gpa: 65, allowed_streams: ["SCIENTIFIC", "TECHNICAL"], credit_hours: 132, annual_fee: 1100 },
  { id: "sp-gfx", code: "CS-GFX", faculty_name_ar: "كلية الهندسة والحوسبة الذكية", faculty_name_en: "Faculty of Engineering & Smart Computing", name_ar: "التصميم الجرافيكي والملتيميديا", name_en: "Graphic Design & Multimedia", min_high_school_gpa: 60, allowed_streams: ["SCIENTIFIC", "LITERARY", "TECHNICAL"], credit_hours: 132, annual_fee: 1050 },
  { id: "sp-acct", code: "BUS-ACCT", faculty_name_ar: "كلية العلوم الإدارية والإنسانية", faculty_name_en: "Faculty of Administrative & Human Sciences", name_ar: "محاسبة", name_en: "Accounting", min_high_school_gpa: 60, allowed_streams: ["SCIENTIFIC", "LITERARY"], credit_hours: 130, annual_fee: 850 },
  { id: "sp-ba", code: "BUS-BBA", faculty_name_ar: "كلية العلوم الإدارية والإنسانية", faculty_name_en: "Faculty of Administrative & Human Sciences", name_ar: "إدارة أعمال", name_en: "Business Administration", min_high_school_gpa: 60, allowed_streams: ["SCIENTIFIC", "LITERARY"], credit_hours: 130, annual_fee: 850 },
  { id: "sp-iba", code: "BUS-IBA", faculty_name_ar: "كلية العلوم الإدارية والإنسانية", faculty_name_en: "Faculty of Administrative & Human Sciences", name_ar: "إدارة أعمال دولية", name_en: "International Business Administration", min_high_school_gpa: 62, allowed_streams: ["SCIENTIFIC", "LITERARY"], credit_hours: 132, annual_fee: 950 },
  { id: "sp-mis", code: "BUS-MIS", faculty_name_ar: "كلية العلوم الإدارية والإنسانية", faculty_name_en: "Faculty of Administrative & Human Sciences", name_ar: "نظم معلومات إدارية", name_en: "Management Information Systems", min_high_school_gpa: 60, allowed_streams: ["SCIENTIFIC", "LITERARY"], credit_hours: 132, annual_fee: 900 },
  { id: "sp-law", code: "HUM-LAW", faculty_name_ar: "كلية العلوم الإدارية والإنسانية", faculty_name_en: "Faculty of Administrative & Human Sciences", name_ar: "شريعة وقانون", name_en: "Sharia & Law", min_high_school_gpa: 60, allowed_streams: ["SCIENTIFIC", "LITERARY"], credit_hours: 134, annual_fee: 800 },
];

export function YemeniUniversityPortalAndAdmissions({
  universityNameAr = "الجامعة التخصصية الحديثة",
  universityNameEn = "Modern Specialized University",
  locale = "ar",
  specializations = DEFAULT_YEMENI_SPECIALIZATIONS,
  onSubmitAdmission,
  onPortalLogin,
}: {
  universityNameAr?: string;
  universityNameEn?: string;
  locale?: "ar" | "en";
  specializations?: UniversitySpecializationItem[];
  onSubmitAdmission?: (payload: Record<string, unknown>) => Promise<{ application_no: string } | void>;
  onPortalLogin?: (payload: { academicId: string; password: string; role: string }) => Promise<void>;
}) {
  const isAr = locale === "ar";
  const [activeTab, setActiveTab] = useState<"ADMISSION" | "PORTAL_LOGIN" | "PROGRAMS">("ADMISSION");

  // Electronic Admission State
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [phone, setPhone] = useState("");
  const [seatNo, setSeatNo] = useState("");
  const [gradYear, setGradYear] = useState("2026");
  const [hsPercentage, setHsPercentage] = useState("");
  const [hsStream, setHsStream] = useState<"SCIENTIFIC" | "LITERARY" | "TECHNICAL">("SCIENTIFIC");
  const [hsSchoolName, setHsSchoolName] = useState("");
  const [nationalId, setNationalId] = useState("");
  const [selectedSpecId, setSelectedSpecId] = useState("");
  const [submittedRef, setSubmittedRef] = useState<string | null>(null);

  // Academic-ID Electronic Portal Login State
  const [academicId, setAcademicId] = useState("");
  const [portalPassword, setPortalPassword] = useState("");
  const [portalRole, setPortalRole] = useState<"STUDENT" | "INSTRUCTOR" | "SUPERVISOR">("STUDENT");

  const parsedGpa = parseFloat(hsPercentage || "0");

  const selectedSpec = useMemo(
    () => specializations.find((s) => s.id === selectedSpecId) || null,
    [specializations, selectedSpecId]
  );

  const eligibility = useMemo(() => {
    if (!selectedSpec || !hsPercentage) return null;
    const gpaOk = parsedGpa >= selectedSpec.min_high_school_gpa;
    const streamOk = selectedSpec.allowed_streams.includes(hsStream);
    return {
      eligible: gpaOk && streamOk,
      gpaOk,
      streamOk,
    };
  }, [selectedSpec, hsPercentage, parsedGpa, hsStream]);

  async function handleAdmissionSubmit(e: React.FormEvent) {
    e.preventDefault();
    const payload = {
      first_name_ar: firstName,
      last_name_ar: lastName,
      phone_whatsapp: phone,
      high_school_seat_no: seatNo,
      high_school_grad_year: Number(gradYear),
      high_school_percentage: parsedGpa,
      high_school_stream: hsStream,
      high_school_name: hsSchoolName,
      national_id_no: nationalId,
      primary_specialization_id: selectedSpecId,
    };
    const res = await onSubmitAdmission?.(payload);
    setSubmittedRef((res && "application_no" in res && res.application_no) || `ADM-2026-${Math.floor(10000 + Math.random() * 89999)}`);
  }

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="min-h-screen bg-slate-950 text-slate-100">
      {/* University Public Mega-Navigation Bar */}
      <header className="border-b border-slate-800 bg-slate-900/90 backdrop-blur sticky top-0 z-30">
        <div className="max-w-6xl mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold text-amber-400">{isAr ? universityNameAr : universityNameEn}</h1>
            <p className="text-xs text-slate-400">
              {isAr ? "البوابة الإلكترونية الموحدة للقبول والتسجيل وشؤون الطلاب والتعلم الذكي" : "Unified Electronic Admissions, Student Portal & Smart Learning"}
            </p>
          </div>
          <nav className="flex flex-wrap items-center gap-2 text-sm">
            <button
              type="button"
              onClick={() => setActiveTab("ADMISSION")}
              className={`px-3.5 py-1.5 rounded-lg font-medium transition ${activeTab === "ADMISSION" ? "bg-amber-500 text-slate-950" : "bg-slate-800 text-slate-200 hover:bg-slate-700"}`}
            >
              {isAr ? "التسجيل الإلكتروني (القبول)" : "Online Admission"}
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("PROGRAMS")}
              className={`px-3.5 py-1.5 rounded-lg font-medium transition ${activeTab === "PROGRAMS" ? "bg-amber-500 text-slate-950" : "bg-slate-800 text-slate-200 hover:bg-slate-700"}`}
            >
              {isAr ? "الكليات والتخصصات ومعدلات القبول" : "Faculties & Majors"}
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("PORTAL_LOGIN")}
              className={`px-3.5 py-1.5 rounded-lg font-medium transition ${activeTab === "PORTAL_LOGIN" ? "bg-sky-500 text-slate-950" : "bg-slate-800 text-slate-200 hover:bg-slate-700"}`}
            >
              {isAr ? "بوابة الطالب الإلكترونية" : "Electronic Student Portal"}
            </button>
          </nav>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-4 py-8">
        {activeTab === "ADMISSION" && (
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 shadow-xl">
            <div className="mb-6 border-b border-slate-800 pb-4">
              <h2 className="text-xl font-bold text-sky-400">
                {isAr ? `نموذج التسجيل الإلكتروني — ${universityNameAr}` : `Electronic Admission Form — ${universityNameEn}`}
              </h2>
              <p className="text-sm text-slate-400 mt-1">
                {isAr
                  ? "أبناءنا الطلاب والطالبات الراغبين في التسجيل في أحد تخصصات الجامعة، يرجى تعبئة الاستمارة للتحقق الفوري من شروط ومعدل القبول."
                  : "Complete your application below for instant MOHE specialization eligibility verification."}
              </p>
            </div>

            {submittedRef && (
              <div className="mb-6 rounded-xl border border-emerald-500/40 bg-emerald-950/40 p-4 text-emerald-200">
                <p className="font-bold">
                  {isAr ? `تم استلام طلب التسجيل بنجاح! رقم الاستمارة: ${submittedRef}` : `Application received! Reference: ${submittedRef}`}
                </p>
                <p className="text-xs mt-1 text-emerald-300/80">
                  {isAr
                    ? "سيتم مراجعة الوثائق وإصدار الرقم الأكاديمي الموحد لبوابة الطالب الإلكترونية فور استكمال القبول."
                    : "Your unified University Academic ID will be issued upon registrar verification."}
                </p>
              </div>
            )}

            <form onSubmit={handleAdmissionSubmit} className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "الاسم *" : "First & Middle Name *"}</label>
                  <input
                    required
                    value={firstName}
                    onChange={(e) => setFirstName(e.target.value)}
                    placeholder={isAr ? "ادخل الاسم" : "Enter first name"}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "اللقب *" : "Surname / Family Name *"}</label>
                  <input
                    required
                    value={lastName}
                    onChange={(e) => setLastName(e.target.value)}
                    placeholder={isAr ? "ادخل اللقب" : "Enter family name"}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "رقم التلفون / واتساب *" : "Phone / WhatsApp *"}</label>
                  <input
                    required
                    dir="ltr"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="+967 77XXXXXXX"
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "رقم البطاقة الشخصية / الهوية" : "National ID Number"}</label>
                  <input
                    dir="ltr"
                    value={nationalId}
                    onChange={(e) => setNationalId(e.target.value)}
                    placeholder={isAr ? "رقم البطاقة الشخصية" : "National ID"}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "رقم الجلوس (الثانوية العامة)" : "High-School Seat No."}</label>
                  <input
                    dir="ltr"
                    value={seatNo}
                    onChange={(e) => setSeatNo(e.target.value)}
                    placeholder={isAr ? "ادخل رقم الجلوس" : "Seat Number"}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "عام الحصول على الثانوية العامة" : "Graduation Year"}</label>
                  <input
                    type="number"
                    dir="ltr"
                    value={gradYear}
                    onChange={(e) => setGradYear(e.target.value)}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "قسم الثانوية العامة *" : "High-School Stream *"}</label>
                  <select
                    value={hsStream}
                    onChange={(e) => setHsStream(e.target.value as "SCIENTIFIC" | "LITERARY" | "TECHNICAL")}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  >
                    <option value="SCIENTIFIC">{isAr ? "علمي (Scientific)" : "Scientific"}</option>
                    <option value="LITERARY">{isAr ? "أدبي (Literary)" : "Literary"}</option>
                    <option value="TECHNICAL">{isAr ? "تقني / مهني (Technical)" : "Technical / Vocational"}</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "معدل الثانوية العامة (%) *" : "High-School Percentage (%) *"}</label>
                  <input
                    required
                    type="number"
                    step="0.01"
                    min="40"
                    max="100"
                    dir="ltr"
                    value={hsPercentage}
                    onChange={(e) => setHsPercentage(e.target.value)}
                    placeholder="e.g. 84.50"
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">{isAr ? "اسم المدرسة الحاصل منها على الثانوية" : "High School Name"}</label>
                  <input
                    value={hsSchoolName}
                    onChange={(e) => setHsSchoolName(e.target.value)}
                    placeholder={isAr ? "ادخل اسم المدرسة" : "High school name"}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs text-slate-300 mb-1">{isAr ? "اختر التخصص المطلوب التسجيل فيه *" : "Select Desired Specialization *"}</label>
                <select
                  required
                  value={selectedSpecId}
                  onChange={(e) => setSelectedSpecId(e.target.value)}
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                >
                  <option value="">{isAr ? "— اختر التخصص الأكاديمي —" : "— Select Specialization —"}</option>
                  {specializations.map((sp) => {
                    const disabledByGpa = hsPercentage !== "" && parsedGpa < sp.min_high_school_gpa;
                    return (
                      <option key={sp.id} value={sp.id}>
                        {isAr
                          ? `${sp.name_ar} (${sp.faculty_name_ar}) — الحد الأدنى ${sp.min_high_school_gpa}%${disabledByGpa ? " [معدلك أقل]" : ""}`
                          : `${sp.name_en} (${sp.faculty_name_en}) — Min ${sp.min_high_school_gpa}%`}
                      </option>
                    );
                  })}
                </select>
              </div>

              {eligibility && selectedSpec && (
                <div
                  className={`rounded-xl p-3.5 text-xs border ${
                    eligibility.eligible
                      ? "border-emerald-500/40 bg-emerald-950/30 text-emerald-200"
                      : "border-rose-500/40 bg-rose-950/30 text-rose-200"
                  }`}
                >
                  {eligibility.eligible
                    ? isAr
                      ? `مستوفٍ لشروط القبول المبدئي في تخصص (${selectedSpec.name_ar}) — الساعات المعتمدة: ${selectedSpec.credit_hours}.`
                      : `Eligible for ${selectedSpec.name_en} (${selectedSpec.credit_hours} credit hours).`
                    : isAr
                    ? `تنبيه: المعدل أو القسم المدخل لا يستوفي الحد الأدنى لتخصص (${selectedSpec.name_ar} — ${selectedSpec.min_high_school_gpa}%). اختر تخصصاً متوافقاً.`
                    : `GPA or stream does not meet minimum requirement (${selectedSpec.min_high_school_gpa}%) for ${selectedSpec.name_en}.`}
                </div>
              )}

              <div className="pt-2 flex justify-end">
                <button
                  type="submit"
                  disabled={Boolean(eligibility && !eligibility.eligible)}
                  className="rounded-xl bg-sky-500 hover:bg-sky-400 disabled:opacity-40 text-slate-950 font-bold px-6 py-2.5 text-sm transition"
                >
                  {isAr ? "إرسال طلب التسجيل الإلكتروني" : "Submit Admission Application"}
                </button>
              </div>
            </form>
          </section>
        )}

        {activeTab === "PORTAL_LOGIN" && (
          <section className="max-w-lg mx-auto rounded-2xl border border-slate-800 bg-slate-900/80 p-6 shadow-xl">
            <h2 className="text-xl font-bold text-center text-sky-400">
              {isAr ? "بوابة الطالب الإلكترونية" : "Electronic Student Portal"}
            </h2>
            <p className="text-xs text-slate-400 text-center mt-2 leading-relaxed">
              {isAr
                ? "ادخل الرقم الأكاديمي (رقم القيد الجامعي) لمتابعة النتائج الأكاديمية، الجداول الدراسية، تسجيل الساعات، الفصول المباشرة، والمقررات الذاتية."
                : "Sign in with your University Academic ID to access grades, schedules, live lectures, self-paced chapters, and certificates."}
            </p>

            <div className="mt-4 rounded-xl bg-slate-950/70 border border-slate-800 p-3 text-xs text-slate-300 space-y-1">
              <p className="font-semibold text-amber-400">{isAr ? "إرشادات الدخول الأول:" : "First-Time Login Guide:"}</p>
              <p>{isAr ? "• اسم المستخدم: الرقم الأكاديمي (رقم القيد الجامعي) أو البريد الجامعي." : "• Username: University Academic ID or email."}</p>
              <p>
                {isAr
                  ? "• للطلاب المستجدين عند الدخول لأول مرة: استخدم رمز التفعيل المبدئي (رقم الهاتف أو البطاقة الشخصية المسجل في الاستمارة) وسيُطلب منك تعيين كلمة مرور خاصة فوراً."
                  : "• New admits: use your initial admission credential on first login; you will be prompted to set a personal password immediately."}
              </p>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                onPortalLogin?.({ academicId, password: portalPassword, role: portalRole });
              }}
              className="mt-5 space-y-3.5"
            >
              <div>
                <label className="block text-xs text-slate-300 mb-1">{isAr ? "الرقم الأكاديمي / رقم القيد الجامعي" : "University Academic ID"}</label>
                <input
                  required
                  dir="ltr"
                  value={academicId}
                  onChange={(e) => setAcademicId(e.target.value)}
                  placeholder="202610452"
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">{isAr ? "كلمة المرور" : "Password"}</label>
                <input
                  required
                  type="password"
                  dir="ltr"
                  value={portalPassword}
                  onChange={(e) => setPortalPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">{isAr ? "نوع الحساب" : "Account Role"}</label>
                <select
                  value={portalRole}
                  onChange={(e) => setPortalRole(e.target.value as "STUDENT" | "INSTRUCTOR" | "SUPERVISOR")}
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm"
                >
                  <option value="STUDENT">{isAr ? "طالب جامعي (Student)" : "Student"}</option>
                  <option value="INSTRUCTOR">{isAr ? "عضو هيئة تدريس (Faculty)" : "Faculty / Instructor"}</option>
                  <option value="SUPERVISOR">{isAr ? "مشرف أكاديمي / شؤون طلاب (Admin)" : "Registrar / Supervisor"}</option>
                </select>
              </div>
              <button
                type="submit"
                className="w-full rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold py-2.5 text-sm transition"
              >
                {isAr ? "دخول إلى البوابة" : "Sign In to Portal"}
              </button>
            </form>
          </section>
        )}

        {activeTab === "PROGRAMS" && (
          <section className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {specializations.map((sp) => (
              <div key={sp.id} className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 flex flex-col justify-between">
                <div>
                  <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-slate-800 text-amber-300">
                    {isAr ? sp.faculty_name_ar : sp.faculty_name_en}
                  </span>
                  <h3 className="text-base font-bold mt-2">{isAr ? sp.name_ar : sp.name_en}</h3>
                  <p className="text-xs text-slate-400 mt-1">
                    {isAr
                      ? `الحد الأدنى للقبول: ${sp.min_high_school_gpa}% • الساعات المعتمدة: ${sp.credit_hours} ساعة`
                      : `Min GPA: ${sp.min_high_school_gpa}% • Credit Hours: ${sp.credit_hours}`}
                  </p>
                </div>
                <div className="mt-4 flex justify-end">
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedSpecId(sp.id);
                      setActiveTab("ADMISSION");
                    }}
                    className="text-xs font-semibold px-3 py-1.5 rounded-lg bg-sky-500/20 text-sky-300 hover:bg-sky-500/30"
                  >
                    {isAr ? "التسجيل في التخصص ←" : "Apply Now →"}
                  </button>
                </div>
              </div>
            ))}
          </section>
        )}
      </main>
    </div>
  );
}
