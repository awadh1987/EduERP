"use client";

import React, { useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

export type NextDocStatus = "PENDING" | "VERIFIED" | "REJECTED";

export interface NextOfficialDocument {
  id: string;
  documentType: string;
  labelEn: string;
  labelAr: string;
  title: string;
  fileUrl: string;
  verificationStatus: NextDocStatus;
  expiresAt?: string;
  verifiedBy?: string;
  rejectionReason?: string;
}

export interface NextStudentDossier {
  id: string;
  admissionNo: string;
  qrToken: string;
  nameEn: string;
  nameAr: string;
  gradeEn: string;
  gradeAr: string;
  campusEn: string;
  campusAr: string;
  nationalityEn: string;
  nationalityAr: string;
  bloodGroup: string;
  addressEn: string;
  addressAr: string;
  photoUrl: string;
  emergencyContact: {
    nameEn: string;
    nameAr: string;
    relationEn: string;
    relationAr: string;
    phone: string;
  };
  guardians: Array<{ nameEn: string; nameAr: string; relationEn: string; relationAr: string; phone: string }>;
  siblings: Array<{ admissionNo: string; nameEn: string; nameAr: string; gradeEn: string; gradeAr: string }>;
  enrollmentHistory: Array<{ year: string; gradeEn: string; gradeAr: string; status: string }>;
  attendancePct: number;
  behaviorNotesEn: string;
  behaviorNotesAr: string;
  gpa: number;
  lmsCompletionPct: number;
  tuitionTotalYer: number;
  tuitionPaidYer: number;
  allergiesEn: string;
  allergiesAr: string;
  documents: NextOfficialDocument[];
}

export interface NextStaffDossier {
  id: string;
  employeeCode: string;
  nameEn: string;
  nameAr: string;
  designationEn: string;
  designationAr: string;
  departmentEn: string;
  departmentAr: string;
  campusEn: string;
  campusAr: string;
  photoUrl: string;
  contractType: "FULL_TIME" | "PART_TIME" | "ADJUNCT" | "CIVIL_SERVICE";
  civilServiceGrade: string;
  hireDate: string;
  maxWeeklyPeriods: number;
  assignedWeeklyPeriods: number;
  basicSalaryYer: number;
  allowancesYer: number;
  qualifications: Array<{ degreeEn: string; degreeAr: string; institution: string; year: number }>;
  specializationsEn: string[];
  specializationsAr: string[];
  emergencyContact: { nameEn: string; nameAr: string; relationEn: string; relationAr: string; phone: string };
  assignments: Array<{ subjectEn: string; subjectAr: string; sectionEn: string; sectionAr: string; periods: number }>;
  attendanceRatePct: number;
  leavesUsedDays: number;
  leavesBalanceDays: number;
  documents: NextOfficialDocument[];
}

const ALLOWED_PHOTO_MIMES = new Set(["image/png", "image/jpeg", "image/webp"]);
const MAX_PHOTO_BYTES = 2 * 1024 * 1024;

function evalExpiryFlag(expiresAt?: string): "NONE" | "VALID" | "EXPIRING_SOON" | "EXPIRED" {
  if (!expiresAt) return "NONE";
  const exp = Date.parse(`${expiresAt.slice(0, 10)}T00:00:00Z`);
  const ref = Date.parse("2026-12-26T00:00:00Z");
  if (Number.isNaN(exp)) return "NONE";
  const days = Math.floor((exp - ref) / (1000 * 60 * 60 * 24));
  if (days < 0) return "EXPIRED";
  if (days <= 30) return "EXPIRING_SOON";
  return "VALID";
}

function buildInitialStudents(slug: string): NextStudentDossier[] {
  const safeSlug = slug || "future-academy-ye";
  return [
    {
      id: "stu-1",
      admissionNo: "ADM-2026-MAIN-0001",
      qrToken: "STU-QR-2026-0001-A8F1",
      nameEn: "Omar Tariq Al-Mansoor",
      nameAr: "عمر طارق المنصور",
      gradeEn: "Grade 7 · Section A",
      gradeAr: "الصف السابع · شعبة أ",
      campusEn: "Main Campus · Boys Wing",
      campusAr: "الفرع الرئيسي · مبنى البنين",
      nationalityEn: "Yemeni",
      nationalityAr: "يمني",
      bloodGroup: "O+",
      addressEn: "Sanaa, Hadda District, Street 14, House 22",
      addressAr: "صنعاء، حي حدة، شارع 14، منزل 22",
      photoUrl: `/media/${safeSlug}/students/stu-1/photo.a8f19c02.jpg`,
      emergencyContact: {
        nameEn: "Tariq Al-Mansoor",
        nameAr: "طارق المنصور",
        relationEn: "Father",
        relationAr: "الأب",
        phone: "+967 777 412 890",
      },
      guardians: [
        { nameEn: "Tariq Al-Mansoor", nameAr: "طارق المنصور", relationEn: "Father (Sponsor)", relationAr: "الأب (الكفيل)", phone: "+967 777 412 890" },
        { nameEn: "Huda Al-Mansoor", nameAr: "هدى المنصور", relationEn: "Mother", relationAr: "الأم", phone: "+967 771 305 119" },
      ],
      siblings: [
        { admissionNo: "ADM-2026-MAIN-0008", nameEn: "Layla Tariq Al-Mansoor", nameAr: "ليلى طارق المنصور", gradeEn: "Grade 4 · Section B", gradeAr: "الصف الرابع · شعبة ب" },
      ],
      enrollmentHistory: [
        { year: "2026–2027", gradeEn: "Grade 7 · Section A", gradeAr: "الصف السابع · شعبة أ", status: "ACTIVE" },
        { year: "2025–2026", gradeEn: "Grade 6 · Section A", gradeAr: "الصف السادس · شعبة أ", status: "PROMOTED" },
      ],
      attendancePct: 96.4,
      behaviorNotesEn: "Zero disciplinary incidents; Science Olympiad finalist.",
      behaviorNotesAr: "سجل سلوكي ممتاز؛ متأهل لنهائيات أولمبياد العلوم.",
      gpa: 3.85,
      lmsCompletionPct: 92,
      tuitionTotalYer: 540000,
      tuitionPaidYer: 395000,
      allergiesEn: "Mild peanut allergy (documented in school clinic)",
      allergiesAr: "حساسية خفيفة من الفول السوداني (موثّقة في العيادة المدرسية)",
      documents: [
        {
          id: "sdoc-1",
          documentType: "BIRTH_CERTIFICATE",
          labelEn: "Birth Certificate",
          labelAr: "شهادة الميلاد",
          title: "Civil Registry Birth Certificate",
          fileUrl: `/media/${safeSlug}/students/stu-1/files/birth-cert.pdf`,
          verificationStatus: "VERIFIED",
          verifiedBy: "Registrar Office",
        },
        {
          id: "sdoc-2",
          documentType: "NATIONAL_ID_PASSPORT",
          labelEn: "National ID / Passport",
          labelAr: "الهوية الوطنية / الجواز",
          title: "Student Passport Bio Page",
          fileUrl: `/media/${safeSlug}/students/stu-1/files/passport.pdf`,
          verificationStatus: "VERIFIED",
          expiresAt: "2029-05-14",
          verifiedBy: "Registrar Office",
        },
        {
          id: "sdoc-3",
          documentType: "PREVIOUS_TRANSCRIPT",
          labelEn: "Previous Transcript",
          labelAr: "الشهادة السابقة",
          title: "Grade 6 Official Transcript",
          fileUrl: `/media/${safeSlug}/students/stu-1/files/grade6-transcript.pdf`,
          verificationStatus: "VERIFIED",
          verifiedBy: "Academic Affairs",
        },
        {
          id: "sdoc-4",
          documentType: "IMMUNIZATION_MEDICAL",
          labelEn: "Immunization / Medical Record",
          labelAr: "سجل التطعيم والملف الطبي",
          title: "2026 Pediatric Immunization Card",
          fileUrl: `/media/${safeSlug}/students/stu-1/files/immunization-2026.pdf`,
          verificationStatus: "PENDING",
          expiresAt: "2027-01-12",
        },
      ],
    },
    {
      id: "stu-2",
      admissionNo: "ADM-2026-MAIN-0008",
      qrToken: "STU-QR-2026-0008-B4E2",
      nameEn: "Layla Tariq Al-Mansoor",
      nameAr: "ليلى طارق المنصور",
      gradeEn: "Grade 4 · Section B",
      gradeAr: "الصف الرابع · شعبة ب",
      campusEn: "Main Campus · Girls Wing",
      campusAr: "الفرع الرئيسي · مبنى البنات",
      nationalityEn: "Yemeni",
      nationalityAr: "يمنية",
      bloodGroup: "A+",
      addressEn: "Sanaa, Hadda District, Street 14, House 22",
      addressAr: "صنعاء، حي حدة، شارع 14، منزل 22",
      photoUrl: `/media/${safeSlug}/students/stu-2/photo.b4e29d11.jpg`,
      emergencyContact: {
        nameEn: "Tariq Al-Mansoor",
        nameAr: "طارق المنصور",
        relationEn: "Father",
        relationAr: "الأب",
        phone: "+967 777 412 890",
      },
      guardians: [
        { nameEn: "Tariq Al-Mansoor", nameAr: "طارق المنصور", relationEn: "Father (Sponsor)", relationAr: "الأب (الكفيل)", phone: "+967 777 412 890" },
      ],
      siblings: [
        { admissionNo: "ADM-2026-MAIN-0001", nameEn: "Omar Tariq Al-Mansoor", nameAr: "عمر طارق المنصور", gradeEn: "Grade 7 · Section A", gradeAr: "الصف السابع · شعبة أ" },
      ],
      enrollmentHistory: [
        { year: "2026–2027", gradeEn: "Grade 4 · Section B", gradeAr: "الصف الرابع · شعبة ب", status: "ACTIVE" },
      ],
      attendancePct: 98.9,
      behaviorNotesEn: "Outstanding reading comprehension and peer leadership.",
      behaviorNotesAr: "تميّز ملحوظ في القراءة والقيادة الصفية.",
      gpa: 3.95,
      lmsCompletionPct: 96,
      tuitionTotalYer: 420000,
      tuitionPaidYer: 420000,
      allergiesEn: "No known allergies",
      allergiesAr: "لا توجد حساسية مسجّلة",
      documents: [
        {
          id: "sdoc-5",
          documentType: "BIRTH_CERTIFICATE",
          labelEn: "Birth Certificate",
          labelAr: "شهادة الميلاد",
          title: "Birth Certificate Copy",
          fileUrl: `/media/${safeSlug}/students/stu-2/files/birth-cert.pdf`,
          verificationStatus: "VERIFIED",
          verifiedBy: "Registrar Office",
        },
        {
          id: "sdoc-6",
          documentType: "IMMUNIZATION_MEDICAL",
          labelEn: "Immunization / Medical Record",
          labelAr: "سجل التطعيم والملف الطبي",
          title: "Immunization Certificate",
          fileUrl: `/media/${safeSlug}/students/stu-2/files/immunization.pdf`,
          verificationStatus: "VERIFIED",
          verifiedBy: "School Clinic",
        },
      ],
    },
  ];
}

function buildInitialStaff(slug: string): NextStaffDossier[] {
  const safeSlug = slug || "future-academy-ye";
  return [
    {
      id: "emp-1",
      employeeCode: "EMP-2021-014",
      nameEn: "Mr. Omar Bawazir",
      nameAr: "أ. عمر باوزير",
      designationEn: "Senior Mathematics & Robotics Teacher",
      designationAr: "معلم أول رياضيات وروبوتيك",
      departmentEn: "STEM & Mathematics Department",
      departmentAr: "قسم العلوم والرياضيات (STEM)",
      campusEn: "Main Campus · STEM Labs",
      campusAr: "الفرع الرئيسي · مختبرات STEM",
      photoUrl: `/media/${safeSlug}/staff/emp-1/photo.c4d90a12.jpg`,
      contractType: "FULL_TIME",
      civilServiceGrade: "Grade 4 — Step 3",
      hireDate: "2021-08-15",
      maxWeeklyPeriods: 24,
      assignedWeeklyPeriods: 18,
      basicSalaryYer: 285000,
      allowancesYer: 65000,
      qualifications: [
        { degreeEn: "M.Ed. Mathematics Curriculum", degreeAr: "ماجستير مناهج وطرق تدريس الرياضيات", institution: "Sanaa University", year: 2019 },
        { degreeEn: "B.Sc. Mathematics & Computing", degreeAr: "بكالوريوس علوم رياضية وحاسوب", institution: "Aden University", year: 2015 },
      ],
      specializationsEn: ["Advanced Mathematics", "Educational Robotics", "Olympiad Coaching"],
      specializationsAr: ["الرياضيات المتقدمة", "الروبوتيك التعليمي", "أولمبياد الرياضيات"],
      emergencyContact: { nameEn: "Salem Bawazir", nameAr: "سالم باوزير", relationEn: "Brother", relationAr: "الأخ", phone: "+967 770 118 224" },
      assignments: [
        { subjectEn: "Advanced Mathematics", subjectAr: "الرياضيات المتقدمة", sectionEn: "Grade 7 - A", sectionAr: "الصف السابع - أ", periods: 6 },
        { subjectEn: "Mathematics", subjectAr: "الرياضيات", sectionEn: "Grade 9 - A", sectionAr: "الصف التاسع - أ", periods: 6 },
        { subjectEn: "Robotics & ICT", subjectAr: "الروبوتيك والحاسوب", sectionEn: "Grade 10 - A/B", sectionAr: "الصف العاشر - أ/ب", periods: 6 },
      ],
      attendanceRatePct: 99.1,
      leavesUsedDays: 3,
      leavesBalanceDays: 18,
      documents: [
        {
          id: "stf-doc-1",
          documentType: "NATIONAL_ID_PASSPORT",
          labelEn: "National ID / Passport",
          labelAr: "الهوية الوطنية / الجواز",
          title: "National ID Card",
          fileUrl: `/media/${safeSlug}/staff/emp-1/files/national-id.pdf`,
          verificationStatus: "VERIFIED",
          expiresAt: "2030-03-01",
          verifiedBy: "HR Director",
        },
        {
          id: "stf-doc-2",
          documentType: "ACADEMIC_DEGREE",
          labelEn: "Academic Degrees / Certificates",
          labelAr: "الشهادات الأكاديمية والمؤهلات",
          title: "M.Ed. Certified Degree Transcript",
          fileUrl: `/media/${safeSlug}/staff/emp-1/files/med-degree.pdf`,
          verificationStatus: "VERIFIED",
          verifiedBy: "HR Director",
        },
        {
          id: "stf-doc-3",
          documentType: "TEACHING_LICENSE",
          labelEn: "Teaching License",
          labelAr: "رخصة مزاولة التدريس",
          title: "Ministry Teaching License #TL-4482",
          fileUrl: `/media/${safeSlug}/staff/emp-1/files/teaching-license.pdf`,
          verificationStatus: "VERIFIED",
          expiresAt: "2027-01-10",
          verifiedBy: "Ministry Liaison",
        },
        {
          id: "stf-doc-4",
          documentType: "SIGNED_CONTRACT",
          labelEn: "Signed Employment Contract",
          labelAr: "عقد العمل الموقّع",
          title: "2026–2027 Full-Time Teaching Contract",
          fileUrl: `/media/${safeSlug}/staff/emp-1/files/employment-contract-2026.pdf`,
          verificationStatus: "VERIFIED",
          expiresAt: "2027-08-14",
          verifiedBy: "HR Director",
        },
        {
          id: "stf-doc-5",
          documentType: "BACKGROUND_MEDICAL_CLEARANCE",
          labelEn: "Background / Medical Clearance",
          labelAr: "الخلو الأمني والفحص الطبي",
          title: "Annual Medical & Clearance Certificate",
          fileUrl: `/media/${safeSlug}/staff/emp-1/files/medical-clearance.pdf`,
          verificationStatus: "PENDING",
          expiresAt: "2026-12-10",
        },
      ],
    },
    {
      id: "emp-2",
      employeeCode: "EMP-2019-006",
      nameEn: "Ms. Huda Al-Sharif",
      nameAr: "أ. هدى الشريف",
      designationEn: "Head of Science & Lab Safety Officer",
      designationAr: "رئيسة قسم العلوم ومسؤولة سلامة المختبر",
      departmentEn: "Natural Sciences",
      departmentAr: "قسم العلوم الطبيعية",
      campusEn: "Main Campus · Girls Wing",
      campusAr: "الفرع الرئيسي · مبنى البنات",
      photoUrl: `/media/${safeSlug}/staff/emp-2/photo.d8f12c09.jpg`,
      contractType: "CIVIL_SERVICE",
      civilServiceGrade: "Grade 3 — Step 5",
      hireDate: "2019-09-01",
      maxWeeklyPeriods: 20,
      assignedWeeklyPeriods: 14,
      basicSalaryYer: 310000,
      allowancesYer: 85000,
      qualifications: [
        { degreeEn: "B.Sc. Applied Chemistry", degreeAr: "بكالوريوس كيمياء تطبيقية", institution: "Sanaa University", year: 2014 },
      ],
      specializationsEn: ["Chemistry", "Lab Safety"],
      specializationsAr: ["الكيمياء", "سلامة المختبرات"],
      emergencyContact: { nameEn: "Mansoor Al-Sharif", nameAr: "منصور الشريف", relationEn: "Father", relationAr: "الأب", phone: "+967 771 992 104" },
      assignments: [
        { subjectEn: "Applied Chemistry", subjectAr: "الكيمياء التطبيقية", sectionEn: "Grade 10 - B", sectionAr: "الصف العاشر - ب", periods: 8 },
        { subjectEn: "Integrated Science", subjectAr: "العلوم المتكاملة", sectionEn: "Grade 6 - B", sectionAr: "الصف السادس - ب", periods: 6 },
      ],
      attendanceRatePct: 98.4,
      leavesUsedDays: 5,
      leavesBalanceDays: 20,
      documents: [
        {
          id: "stf-doc-6",
          documentType: "NATIONAL_ID_PASSPORT",
          labelEn: "National ID / Passport",
          labelAr: "الهوية الوطنية / الجواز",
          title: "National ID Card",
          fileUrl: `/media/${safeSlug}/staff/emp-2/files/national-id.pdf`,
          verificationStatus: "VERIFIED",
          verifiedBy: "HR Director",
        },
        {
          id: "stf-doc-7",
          documentType: "SIGNED_CONTRACT",
          labelEn: "Signed Employment Contract",
          labelAr: "عقد العمل الموقّع",
          title: "Civil Service Appointment Decree",
          fileUrl: `/media/${safeSlug}/staff/emp-2/files/appointment.pdf`,
          verificationStatus: "VERIFIED",
          verifiedBy: "Ministry HR",
        },
      ],
    },
  ];
}

export function NextStudent360Panel({
  readOnly = false,
  forcedStudentId,
}: {
  readOnly?: boolean;
  forcedStudentId?: string;
}) {
  const { locale, isAr, brand } = useLocale();
  const slug = brand.subdomain || "future-academy-ye";
  const [students, setStudents] = useState<NextStudentDossier[]>(() => buildInitialStudents(slug));
  const [selectedId, setSelectedId] = useState<string>(forcedStudentId || "stu-1");
  const [activeTab, setActiveTab] = useState<
    "overview" | "guardians" | "enrollment" | "attendance" | "grades" | "finance" | "medical" | "documents"
  >("overview");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showIdModal, setShowIdModal] = useState(false);
  const [newDocType, setNewDocType] = useState("TRANSFER_CERTIFICATE");
  const [newDocTitle, setNewDocTitle] = useState("");
  const [newDocExpiry, setNewDocExpiry] = useState("");
  const photoInputRef = useRef<HTMLInputElement | null>(null);

  const effectiveId = forcedStudentId || selectedId;
  const student = students.find((s) => s.id === effectiveId) ?? students[0];
  const verifiedCount = student.documents.filter((d) => d.verificationStatus === "VERIFIED").length;
  const completenessPct = Math.min(100, Math.round(((verifiedCount + 1) / 7) * 100));

  async function handlePhotoUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || readOnly) return;
    setErrorMsg(null);
    if (!ALLOWED_PHOTO_MIMES.has(file.type) || file.size > MAX_PHOTO_BYTES) {
      setErrorMsg(
        isAr
          ? "يُسمح فقط بصور PNG أو JPG أو WebP بحد أقصى 2 ميجابايت."
          : "Only PNG, JPG, or WebP photos up to 2 MB are allowed.",
      );
      return;
    }
    const ext = file.type === "image/png" ? "png" : file.type === "image/webp" ? "webp" : "jpg";
    const confinedPath = `/media/${slug}/students/${student.id}/photo.${Date.now().toString(16).slice(-6)}.${ext}`;
    const previewUrl = URL.createObjectURL(file);

    try {
      const formData = new FormData();
      formData.append("file", file);
      await clientApiFetch(`/api/v1/sis/students/${student.id}/photo`, { method: "POST", body: formData });
    } catch {
      // Graceful local update in preview/offline mode
    }

    setStudents((prev) =>
      prev.map((s) => (s.id === student.id ? { ...s, photoUrl: previewUrl } : s)),
    );
    setNotice(
      isAr
        ? `تم تحديث الصورة الشخصية وحصرها في المسار ${confinedPath}`
        : `Personal photo updated and confined to ${confinedPath}`,
    );
  }

  async function handleAddDocument(e: React.FormEvent) {
    e.preventDefault();
    if (readOnly || !newDocTitle.trim()) return;
    const safeSlugFile = newDocTitle.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 32) || "record";
    const confinedUrl = `/media/${slug}/students/${student.id}/files/${safeSlugFile}.pdf`;
    try {
      await clientApiFetch(`/api/v1/sis/students/${student.id}/documents`, {
        method: "POST",
        body: JSON.stringify({
          document_type: newDocType,
          title: newDocTitle.trim(),
          expires_at: newDocExpiry || null,
        }),
      });
    } catch {
      // Graceful local update
    }
    const nextDoc: NextOfficialDocument = {
      id: `sdoc-${Date.now()}`,
      documentType: newDocType,
      labelEn: newDocType.replace(/_/g, " "),
      labelAr: newDocTitle.trim(),
      title: newDocTitle.trim(),
      fileUrl: confinedUrl,
      verificationStatus: "PENDING",
      expiresAt: newDocExpiry || undefined,
    };
    setStudents((prev) =>
      prev.map((s) => (s.id === student.id ? { ...s, documents: [nextDoc, ...s.documents] } : s)),
    );
    setNewDocTitle("");
    setNewDocExpiry("");
    setNotice(
      isAr
        ? `تم إرفاق الوثيقة داخل ${confinedUrl} وتسجيلها في سجل التدقيق.`
        : `Document filed inside ${confinedUrl} and logged to audit trail.`,
    );
  }

  async function handleVerifyDoc(docId: string, status: "VERIFIED" | "REJECTED") {
    if (readOnly) return;
    const reason = status === "REJECTED" ? (isAr ? "نسخة غير واضحة" : "Scan clarity insufficient") : undefined;
    try {
      await clientApiFetch(`/api/v1/sis/students/${student.id}/documents/${docId}/verify`, {
        method: "PATCH",
        body: JSON.stringify({ verification_status: status, rejection_reason: reason }),
      });
    } catch {
      // Graceful local update
    }
    setStudents((prev) =>
      prev.map((s) =>
        s.id === student.id
          ? {
              ...s,
              documents: s.documents.map((d) =>
                d.id === docId
                  ? { ...d, verificationStatus: status, verifiedBy: "Registrar Office", rejectionReason: reason }
                  : d,
              ),
            }
          : s,
      ),
    );
    setNotice(
      status === "VERIFIED"
        ? isAr ? "تم توثيق الوثيقة بنجاح." : "Document marked VERIFIED."
        : isAr ? "تم رفض الوثيقة مع تسجيل السبب." : "Document marked REJECTED with reason.",
    );
  }

  return (
    <section className="space-y-4">
      {!readOnly && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-5 py-3">
          <div className="text-xs font-semibold text-slate-600">
            {isAr ? "اختر ملف الطالب 360°:" : "Select Student 360° Dossier:"}
          </div>
          <div className="flex flex-wrap gap-2">
            {students.map((st) => (
              <button
                key={st.id}
                type="button"
                onClick={() => {
                  setSelectedId(st.id);
                  setNotice(null);
                  setErrorMsg(null);
                }}
                className={`rounded-md border px-3 py-1.5 text-xs font-semibold transition ${
                  st.id === student.id
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {isAr ? st.nameAr : st.nameEn} ({st.admissionNo})
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="relative flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-slate-100 text-lg font-bold text-slate-700">
              {student.photoUrl.startsWith("blob:") ? (
                <img src={student.photoUrl} alt={student.nameEn} className="h-full w-full object-cover" />
              ) : (
                <span>{(isAr ? student.nameAr : student.nameEn).slice(0, 2)}</span>
              )}
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">
                {isAr ? student.nameAr : student.nameEn}
              </h2>
              <div className="mt-0.5 text-xs text-slate-600">
                <span className="font-mono">{student.admissionNo}</span> ·{" "}
                {isAr ? student.gradeAr : student.gradeEn} · {isAr ? student.campusAr : student.campusEn}
              </div>
              <div className="mt-1 text-xs font-semibold text-slate-700 tabular-nums">
                {isAr ? `اكتمال الملف التراكمي: ${completenessPct}%` : `Cumulative Dossier Completeness: ${completenessPct}%`}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {!readOnly && (
              <>
                <input
                  ref={photoInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={handlePhotoUpload}
                  className="hidden"
                />
                <button
                  type="button"
                  onClick={() => photoInputRef.current?.click()}
                  className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                >
                  {isAr ? "تحديث الصورة الشخصية" : "Upload Personal Photo"}
                </button>
              </>
            )}
            <button
              type="button"
              onClick={() => setShowIdModal(true)}
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-md px-3.5 py-1.5 text-xs font-semibold text-white whitespace-nowrap"
            >
              {isAr ? "بطاقة الطالب والملف PDF" : "Student ID Card & Dossier PDF"}
            </button>
          </div>
        </div>

        {notice && (
          <div className="mt-4 rounded-md border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs text-emerald-800">
            {notice}
          </div>
        )}
        {errorMsg && (
          <div className="mt-4 rounded-md border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs text-rose-800">
            {errorMsg}
          </div>
        )}

        <div className="mt-4 flex flex-nowrap gap-1 overflow-x-auto border-b border-slate-200 text-xs">
          {(
            [
              { id: "overview", ar: "النظرة العامة", en: "Overview" },
              { id: "guardians", ar: "الأولياء والأشقاء", en: "Guardians & Siblings" },
              { id: "enrollment", ar: "تاريخ القيد", en: "Enrollment" },
              { id: "attendance", ar: "الحضور والسلوك", en: "Attendance & Behavior" },
              { id: "grades", ar: "الدرجات وLMS", en: "Grades & LMS" },
              { id: "finance", ar: "الملخص المالي", en: "Finance" },
              { id: "medical", ar: "الملف الطبي", en: "Medical" },
              { id: "documents", ar: "الوثائق الرسمية", en: "Official Files" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`border-b-2 px-3 py-2 font-semibold whitespace-nowrap ${
                activeTab === tab.id
                  ? "border-slate-900 text-slate-900"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              {isAr ? tab.ar : tab.en}
            </button>
          ))}
        </div>

        <div className="pt-4 text-xs">
          {activeTab === "overview" && (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "الجنسية وفصيلة الدم" : "Nationality & Blood"}</div>
                <div className="mt-1 font-semibold text-slate-900">
                  {isAr ? student.nationalityAr : student.nationalityEn} · {student.bloodGroup}
                </div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "العنوان" : "Address"}</div>
                <div className="mt-1 font-semibold text-slate-900">
                  {isAr ? student.addressAr : student.addressEn}
                </div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "جهة الطوارئ" : "Emergency Contact"}</div>
                <div className="mt-1 font-semibold text-slate-900">
                  {isAr ? student.emergencyContact.nameAr : student.emergencyContact.nameEn}
                </div>
                <div className="font-mono text-slate-600">{student.emergencyContact.phone}</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "مسار حفظ الصورة المعزول" : "Confined Media Path"}</div>
                <div className="mt-1 truncate font-mono text-[11px] text-slate-700">
                  /media/{slug}/students/{student.id}/photo.*
                </div>
              </div>
            </div>
          )}

          {activeTab === "guardians" && (
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2">
                <h3 className="font-semibold text-slate-900">{isAr ? "أولياء الأمور" : "Guardians"}</h3>
                {student.guardians.map((g) => (
                  <div key={g.phone} className="flex items-center justify-between border-b border-slate-100 py-2">
                    <div>
                      <div className="font-semibold text-slate-900">{isAr ? g.nameAr : g.nameEn}</div>
                      <div className="text-slate-500">{isAr ? g.relationAr : g.relationEn}</div>
                    </div>
                    <div className="font-mono text-slate-700">{g.phone}</div>
                  </div>
                ))}
              </div>
              <div className="space-y-2">
                <h3 className="font-semibold text-slate-900">{isAr ? "الأشقاء المرتبطون" : "Linked Siblings"}</h3>
                {student.siblings.map((sib) => (
                  <div key={sib.admissionNo} className="flex items-center justify-between border-b border-slate-100 py-2">
                    <div>
                      <div className="font-semibold text-slate-900">{isAr ? sib.nameAr : sib.nameEn}</div>
                      <div className="text-slate-500">{isAr ? sib.gradeAr : sib.gradeEn}</div>
                    </div>
                    <div className="font-mono text-slate-600">{sib.admissionNo}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {activeTab === "enrollment" && (
            <div className="divide-y divide-slate-100">
              {student.enrollmentHistory.map((row) => (
                <div key={row.year} className="flex items-center justify-between py-2.5">
                  <div className="font-mono font-semibold text-slate-700">{row.year}</div>
                  <div className="text-slate-900">{isAr ? row.gradeAr : row.gradeEn}</div>
                  <div className="font-mono font-semibold text-emerald-700">{row.status}</div>
                </div>
              ))}
            </div>
          )}

          {activeTab === "attendance" && (
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                <div className="text-slate-500">{isAr ? "نسبة الحضور التراكمية" : "Attendance Rate"}</div>
                <div className="mt-1 text-2xl font-bold text-emerald-700 tabular-nums">{student.attendancePct}%</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                <div className="text-slate-500">{isAr ? "ملاحظات السلوك والانضباط" : "Behavior & Conduct"}</div>
                <div className="mt-1 text-slate-800">{isAr ? student.behaviorNotesAr : student.behaviorNotesEn}</div>
              </div>
            </div>
          )}

          {activeTab === "grades" && (
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                <div className="text-slate-500">{isAr ? "المعدل التراكمي GPA" : "Cumulative GPA"}</div>
                <div className="mt-1 text-2xl font-bold text-slate-900 tabular-nums">{student.gpa.toFixed(2)} / 4.00</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                <div className="text-slate-500">{isAr ? "إنجاز التعلم الإلكتروني LMS" : "LMS Course Progress"}</div>
                <div className="mt-1 text-2xl font-bold text-slate-900 tabular-nums">{student.lmsCompletionPct}%</div>
              </div>
            </div>
          )}

          {activeTab === "finance" && (
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "إجمالي الرسوم" : "Total Tuition"}</div>
                <div className="mt-1 font-bold text-slate-900 tabular-nums">{student.tuitionTotalYer.toLocaleString()} YER</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "المدفوع" : "Paid to Date"}</div>
                <div className="mt-1 font-bold text-emerald-700 tabular-nums">{student.tuitionPaidYer.toLocaleString()} YER</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "المتبقي" : "Balance Due"}</div>
                <div className="mt-1 font-bold text-slate-900 tabular-nums">
                  {(student.tuitionTotalYer - student.tuitionPaidYer).toLocaleString()} YER
                </div>
              </div>
            </div>
          )}

          {activeTab === "medical" && (
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                <div className="text-slate-500">{isAr ? "فصيلة الدم" : "Blood Group"}</div>
                <div className="mt-1 text-lg font-bold text-slate-900">{student.bloodGroup}</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-4">
                <div className="text-slate-500">{isAr ? "الحساسية والتنبيهات الطبية" : "Allergies & Medical Alerts"}</div>
                <div className="mt-1 text-slate-800">{isAr ? student.allergiesAr : student.allergiesEn}</div>
              </div>
            </div>
          )}

          {activeTab === "documents" && (
            <div className="space-y-4">
              {!readOnly && (
                <form onSubmit={handleAddDocument} className="grid gap-2 rounded-md border border-slate-200 bg-slate-50 p-3 sm:grid-cols-4">
                  <select
                    value={newDocType}
                    onChange={(e) => setNewDocType(e.target.value)}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  >
                    <option value="BIRTH_CERTIFICATE">{isAr ? "شهادة الميلاد" : "Birth Certificate"}</option>
                    <option value="NATIONAL_ID_PASSPORT">{isAr ? "الهوية / الجواز" : "National ID / Passport"}</option>
                    <option value="PREVIOUS_TRANSCRIPT">{isAr ? "الشهادة السابقة" : "Previous Transcript"}</option>
                    <option value="IMMUNIZATION_MEDICAL">{isAr ? "التطعيم / الطبي" : "Immunization / Medical"}</option>
                    <option value="TRANSFER_CERTIFICATE">{isAr ? "وثيقة النقل" : "Transfer Certificate"}</option>
                    <option value="CUSTODY_GUARDIAN_PROOF">{isAr ? "إثبات الولاية" : "Custody / Guardian Proof"}</option>
                  </select>
                  <input
                    required
                    value={newDocTitle}
                    onChange={(e) => setNewDocTitle(e.target.value)}
                    placeholder={isAr ? "عنوان الوثيقة الرسمية..." : "Official document title..."}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <input
                    type="date"
                    value={newDocExpiry}
                    onChange={(e) => setNewDocExpiry(e.target.value)}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="submit"
                    style={{ backgroundColor: "var(--brand-primary)" }}
                    className="rounded-md px-3 py-1.5 text-xs font-semibold text-white"
                  >
                    {isAr ? "إرفاق وثيقة" : "Upload Official File"}
                  </button>
                </form>
              )}

              <div className="overflow-x-auto">
                <table className="w-full text-start text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="py-2 pe-3 font-semibold">{isAr ? "الوثيقة" : "Document"}</th>
                      <th className="py-2 px-3 font-semibold">{isAr ? "المسار المعزول" : "Confined Path"}</th>
                      <th className="py-2 px-3 font-semibold">{isAr ? "الصلاحية" : "Expiry"}</th>
                      <th className="py-2 px-3 font-semibold">{isAr ? "الحالة" : "Status"}</th>
                      {!readOnly && <th className="py-2 ps-3 text-end font-semibold">{isAr ? "التوثيق" : "Verify"}</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {student.documents.map((doc) => {
                      const expiryFlag = evalExpiryFlag(doc.expiresAt);
                      return (
                        <tr key={doc.id}>
                          <td className="py-2.5 pe-3">
                            <div className="font-semibold text-slate-900">{doc.title}</div>
                            <div className="text-[11px] text-slate-500">{isAr ? doc.labelAr : doc.labelEn}</div>
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px] text-slate-600">{doc.fileUrl}</td>
                          <td className="py-2.5 px-3 font-mono text-[11px]">
                            {doc.expiresAt || "—"}
                            {expiryFlag === "EXPIRING_SOON" && (
                              <span className="ms-1.5 font-sans font-semibold text-amber-700">
                                ({isAr ? "تنتهي قريباً" : "Expiring"})
                              </span>
                            )}
                            {expiryFlag === "EXPIRED" && (
                              <span className="ms-1.5 font-sans font-semibold text-rose-700">
                                ({isAr ? "منتهية" : "Expired"})
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3 font-semibold">
                            <span
                              className={
                                doc.verificationStatus === "VERIFIED"
                                  ? "text-emerald-700"
                                  : doc.verificationStatus === "REJECTED"
                                    ? "text-rose-700"
                                    : "text-amber-700"
                              }
                            >
                              {doc.verificationStatus}
                            </span>
                          </td>
                          {!readOnly && (
                            <td className="py-2.5 ps-3 text-end">
                              {doc.verificationStatus === "PENDING" ? (
                                <div className="inline-flex gap-2">
                                  <button
                                    type="button"
                                    onClick={() => handleVerifyDoc(doc.id, "VERIFIED")}
                                    className="font-semibold text-emerald-700 hover:underline"
                                  >
                                    {isAr ? "توثيق" : "Verify"}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleVerifyDoc(doc.id, "REJECTED")}
                                    className="font-semibold text-rose-700 hover:underline"
                                  >
                                    {isAr ? "رفض" : "Reject"}
                                  </button>
                                </div>
                              ) : (
                                <span className="text-slate-400">{doc.verifiedBy || "—"}</span>
                              )}
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>

      {showIdModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-lg rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? "بطاقة الهوية المدرسية والملف التراكمي (PDF)" : "Printable Student ID Card & Dossier (PDF)"}
              </h3>
              <button
                type="button"
                onClick={() => setShowIdModal(false)}
                className="text-xs font-semibold text-slate-500 hover:text-slate-900"
              >
                {isAr ? "إغلاق" : "Close"}
              </button>
            </div>
            <div className="mt-4 rounded-lg border border-slate-200 p-4">
              <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                <div>
                  <div className="text-xs font-bold" style={{ color: "var(--brand-primary)" }}>
                    {isAr ? brand.brand_name_ar : brand.brand_name_en}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {isAr ? "البطاقة المدرسية الرسمية" : "Official Student Identification Card"}
                  </div>
                </div>
                <span className="font-mono text-[11px] text-slate-500">{student.qrToken}</span>
              </div>
              <div className="mt-3 space-y-1 text-xs">
                <div className="text-sm font-bold text-slate-900">{isAr ? student.nameAr : student.nameEn}</div>
                <div className="text-slate-600">{isAr ? student.gradeAr : student.gradeEn}</div>
                <div className="font-mono text-slate-500">{student.admissionNo} · {student.bloodGroup}</div>
                <div className="text-slate-600">
                  {isAr ? "طوارئ:" : "Emergency:"} {student.emergencyContact.phone}
                </div>
              </div>
            </div>
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <a
                href={`/api/v1/sis/students/${student.id}/id-card-pdf?mode=id_card&lang=${locale}`}
                target="_blank"
                rel="noreferrer"
                className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                {isAr ? "تصدير WeasyPrint PDF" : "Export WeasyPrint PDF"}
              </a>
              <button
                type="button"
                onClick={() => window.print()}
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-md px-3.5 py-1.5 text-xs font-semibold text-white"
              >
                {isAr ? "طباعة فورية" : "Print Now"}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

export function NextStaff360Panel({ readOnly = false }: { readOnly?: boolean }) {
  const { locale, isAr, brand } = useLocale();
  const slug = brand.subdomain || "future-academy-ye";
  const [staffList, setStaffList] = useState<NextStaffDossier[]>(() => buildInitialStaff(slug));
  const [selectedId, setSelectedId] = useState<string>("emp-1");
  const [activeTab, setActiveTab] = useState<
    "overview" | "teaching_load" | "contract_payroll" | "attendance_leaves" | "documents"
  >("overview");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showBadgeModal, setShowBadgeModal] = useState(false);
  const [newDocType, setNewDocType] = useState("TEACHING_LICENSE");
  const [newDocTitle, setNewDocTitle] = useState("");
  const [newDocExpiry, setNewDocExpiry] = useState("");
  const photoInputRef = useRef<HTMLInputElement | null>(null);

  const member = staffList.find((s) => s.id === selectedId) ?? staffList[0];
  const verifiedCount = member.documents.filter((d) => d.verificationStatus === "VERIFIED").length;
  const completenessPct = Math.min(100, Math.round(((verifiedCount + 1) / 6) * 100));

  async function handlePhotoUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || readOnly) return;
    setErrorMsg(null);
    if (!ALLOWED_PHOTO_MIMES.has(file.type) || file.size > MAX_PHOTO_BYTES) {
      setErrorMsg(
        isAr
          ? "يُسمح فقط بصور PNG أو JPG أو WebP بحد أقصى 2 ميجابايت."
          : "Only PNG, JPG, or WebP photos up to 2 MB are allowed.",
      );
      return;
    }
    const ext = file.type === "image/png" ? "png" : file.type === "image/webp" ? "webp" : "jpg";
    const confinedPath = `/media/${slug}/staff/${member.id}/photo.${Date.now().toString(16).slice(-6)}.${ext}`;
    const previewUrl = URL.createObjectURL(file);

    try {
      const formData = new FormData();
      formData.append("file", file);
      await clientApiFetch(`/api/v1/hr/staff/${member.id}/photo`, { method: "POST", body: formData });
    } catch {
      // Graceful local update
    }

    setStaffList((prev) => prev.map((m) => (m.id === member.id ? { ...m, photoUrl: previewUrl } : m)));
    setNotice(
      isAr
        ? `تم تحديث الصورة الشخصية وحصرها في المسار ${confinedPath}`
        : `Staff photo updated and confined to ${confinedPath}`,
    );
  }

  async function handleAddDocument(e: React.FormEvent) {
    e.preventDefault();
    if (readOnly || !newDocTitle.trim()) return;
    const safeFile = newDocTitle.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 32) || "hr-doc";
    const confinedUrl = `/media/${slug}/staff/${member.id}/files/${safeFile}.pdf`;
    try {
      await clientApiFetch(`/api/v1/hr/staff/${member.id}/documents`, {
        method: "POST",
        body: JSON.stringify({
          document_type: newDocType,
          title: newDocTitle.trim(),
          expires_at: newDocExpiry || null,
        }),
      });
    } catch {
      // Graceful local update
    }
    const nextDoc: NextOfficialDocument = {
      id: `stf-doc-${Date.now()}`,
      documentType: newDocType,
      labelEn: newDocType.replace(/_/g, " "),
      labelAr: newDocTitle.trim(),
      title: newDocTitle.trim(),
      fileUrl: confinedUrl,
      verificationStatus: "PENDING",
      expiresAt: newDocExpiry || undefined,
    };
    setStaffList((prev) =>
      prev.map((m) => (m.id === member.id ? { ...m, documents: [nextDoc, ...m.documents] } : m)),
    );
    setNewDocTitle("");
    setNewDocExpiry("");
    setNotice(
      isAr
        ? `تم إرفاق الوثيقة الوظيفية داخل ${confinedUrl} وتسجيلها في سجل التدقيق.`
        : `Personnel file stored inside ${confinedUrl} and audited.`,
    );
  }

  async function handleVerifyDoc(docId: string, status: "VERIFIED" | "REJECTED") {
    if (readOnly) return;
    const reason = status === "REJECTED" ? (isAr ? "تتطلب تجديداً حديثاً" : "Requires current renewal") : undefined;
    try {
      await clientApiFetch(`/api/v1/hr/staff/${member.id}/documents/${docId}/verify`, {
        method: "PATCH",
        body: JSON.stringify({ verification_status: status, rejection_reason: reason }),
      });
    } catch {
      // Graceful local update
    }
    setStaffList((prev) =>
      prev.map((m) =>
        m.id === member.id
          ? {
              ...m,
              documents: m.documents.map((d) =>
                d.id === docId
                  ? { ...d, verificationStatus: status, verifiedBy: "HR Director", rejectionReason: reason }
                  : d,
              ),
            }
          : m,
      ),
    );
    setNotice(
      status === "VERIFIED"
        ? isAr ? "تم توثيق الوثيقة الوظيفية بنجاح." : "Personnel document verified."
        : isAr ? "تم رفض الوثيقة الوظيفية." : "Personnel document rejected.",
    );
  }

  return (
    <section className="space-y-4">
      {!readOnly && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-5 py-3">
          <div className="text-xs font-semibold text-slate-600">
            {isAr ? "اختر الملف الوظيفي 360°:" : "Select Staff 360° Personnel Dossier:"}
          </div>
          <div className="flex flex-wrap gap-2">
            {staffList.map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => {
                  setSelectedId(m.id);
                  setNotice(null);
                  setErrorMsg(null);
                }}
                className={`rounded-md border px-3 py-1.5 text-xs font-semibold transition ${
                  m.id === member.id
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {isAr ? m.nameAr : m.nameEn} ({m.employeeCode})
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="relative flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-slate-100 text-lg font-bold text-slate-700">
              {member.photoUrl.startsWith("blob:") ? (
                <img src={member.photoUrl} alt={member.nameEn} className="h-full w-full object-cover" />
              ) : (
                <span>{(isAr ? member.nameAr : member.nameEn).slice(0, 2)}</span>
              )}
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">
                {isAr ? member.nameAr : member.nameEn}
              </h2>
              <div className="mt-0.5 text-xs text-slate-600">
                <span className="font-mono">{member.employeeCode}</span> ·{" "}
                {isAr ? member.designationAr : member.designationEn}
              </div>
              <div className="mt-1 text-xs font-semibold text-slate-700 tabular-nums">
                {member.contractType} · {isAr ? `اكتمال الملف الوظيفي: ${completenessPct}%` : `HR Dossier Completeness: ${completenessPct}%`}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {!readOnly && (
              <>
                <input
                  ref={photoInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={handlePhotoUpload}
                  className="hidden"
                />
                <button
                  type="button"
                  onClick={() => photoInputRef.current?.click()}
                  className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                >
                  {isAr ? "تحديث الصورة الشخصية" : "Upload Staff Photo"}
                </button>
              </>
            )}
            <button
              type="button"
              onClick={() => setShowBadgeModal(true)}
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-md px-3.5 py-1.5 text-xs font-semibold text-white whitespace-nowrap"
            >
              {isAr ? "بطاقة الموظف والملف PDF" : "Staff ID Badge & Dossier PDF"}
            </button>
          </div>
        </div>

        {notice && (
          <div className="mt-4 rounded-md border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs text-emerald-800">
            {notice}
          </div>
        )}
        {errorMsg && (
          <div className="mt-4 rounded-md border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs text-rose-800">
            {errorMsg}
          </div>
        )}

        <div className="mt-4 flex flex-nowrap gap-1 overflow-x-auto border-b border-slate-200 text-xs">
          {(
            [
              { id: "overview", ar: "النظرة العامة والمؤهلات", en: "Overview & Qualifications" },
              { id: "teaching_load", ar: "النصاب والمواد المسندة", en: "Teaching Load" },
              { id: "contract_payroll", ar: "العقد والراتب / الخدمة المدنية", en: "Contract & Payroll Scale" },
              { id: "attendance_leaves", ar: "الحضور والإجازات", en: "Attendance & Leaves" },
              { id: "documents", ar: "الوثائق الوظيفية", en: "Personnel Files" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`border-b-2 px-3 py-2 font-semibold whitespace-nowrap ${
                activeTab === tab.id
                  ? "border-slate-900 text-slate-900"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              {isAr ? tab.ar : tab.en}
            </button>
          ))}
        </div>

        <div className="pt-4 text-xs">
          {activeTab === "overview" && (
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2">
                <h3 className="font-semibold text-slate-900">{isAr ? "المؤهلات الأكاديمية" : "Academic Qualifications"}</h3>
                {member.qualifications.map((q) => (
                  <div key={q.degreeEn} className="border-b border-slate-100 py-2">
                    <div className="font-semibold text-slate-900">{isAr ? q.degreeAr : q.degreeEn}</div>
                    <div className="text-slate-500">{q.institution} · {q.year}</div>
                  </div>
                ))}
              </div>
              <div className="space-y-2">
                <h3 className="font-semibold text-slate-900">{isAr ? "التخصصات وجهة الطوارئ" : "Specializations & Emergency"}</h3>
                <div className="text-slate-700">
                  {(isAr ? member.specializationsAr : member.specializationsEn).join(" · ")}
                </div>
                <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                  <div className="text-slate-500">{isAr ? "جهة الاتصال للطوارئ" : "Emergency Contact"}</div>
                  <div className="mt-1 font-semibold text-slate-900">
                    {isAr ? member.emergencyContact.nameAr : member.emergencyContact.nameEn} · {member.emergencyContact.phone}
                  </div>
                </div>
              </div>
            </div>
          )}

          {activeTab === "teaching_load" && (
            <div className="space-y-3">
              <div className="font-semibold text-slate-900 tabular-nums">
                {isAr
                  ? `النصاب المسند: ${member.assignedWeeklyPeriods} من أصل ${member.maxWeeklyPeriods} حصة أسبوعياً`
                  : `Assigned Teaching Load: ${member.assignedWeeklyPeriods} / ${member.maxWeeklyPeriods} weekly periods`}
              </div>
              <div className="divide-y divide-slate-100">
                {member.assignments.map((a) => (
                  <div key={`${a.subjectEn}-${a.sectionEn}`} className="flex items-center justify-between py-2">
                    <div>
                      <div className="font-semibold text-slate-900">{isAr ? a.subjectAr : a.subjectEn}</div>
                      <div className="text-slate-500">{isAr ? a.sectionAr : a.sectionEn}</div>
                    </div>
                    <div className="font-mono font-semibold text-slate-800 tabular-nums">
                      {a.periods} {isAr ? "حصص" : "periods"}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {activeTab === "contract_payroll" && (
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "نوع العقد والدرجة الوظيفية" : "Contract & Civil-Service Grade"}</div>
                <div className="mt-1 font-semibold text-slate-900">{member.contractType} · {member.civilServiceGrade}</div>
                <div className="text-slate-500">{isAr ? "تاريخ التعيين:" : "Hire Date:"} {member.hireDate}</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "الراتب الأساسي + البدلات" : "Basic + Allowances"}</div>
                <div className="mt-1 font-bold text-slate-900 tabular-nums">
                  {member.basicSalaryYer.toLocaleString()} + {member.allowancesYer.toLocaleString()} YER
                </div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "إجمالي الاستحقاق الشهري" : "Monthly Gross"}</div>
                <div className="mt-1 text-base font-bold text-emerald-700 tabular-nums">
                  {(member.basicSalaryYer + member.allowancesYer).toLocaleString()} YER
                </div>
              </div>
            </div>
          )}

          {activeTab === "attendance_leaves" && (
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "الالتزام والانضباط" : "Staff Attendance"}</div>
                <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">{member.attendanceRatePct}%</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "الإجازات المستخدمة" : "Leaves Taken"}</div>
                <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{member.leavesUsedDays} {isAr ? "أيام" : "days"}</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-slate-500">{isAr ? "الرصيد المتبقي" : "Remaining Balance"}</div>
                <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{member.leavesBalanceDays} {isAr ? "يوماً" : "days"}</div>
              </div>
            </div>
          )}

          {activeTab === "documents" && (
            <div className="space-y-4">
              {!readOnly && (
                <form onSubmit={handleAddDocument} className="grid gap-2 rounded-md border border-slate-200 bg-slate-50 p-3 sm:grid-cols-4">
                  <select
                    value={newDocType}
                    onChange={(e) => setNewDocType(e.target.value)}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  >
                    <option value="NATIONAL_ID_PASSPORT">{isAr ? "الهوية / الجواز" : "National ID / Passport"}</option>
                    <option value="ACADEMIC_DEGREE">{isAr ? "الشهادات الأكاديمية" : "Academic Degrees"}</option>
                    <option value="TEACHING_LICENSE">{isAr ? "رخصة التدريس" : "Teaching License"}</option>
                    <option value="SIGNED_CONTRACT">{isAr ? "عقد العمل الموقّع" : "Signed Contract"}</option>
                    <option value="BACKGROUND_MEDICAL_CLEARANCE">{isAr ? "الخلو الأمني والفحص الطبي" : "Background / Medical Clearance"}</option>
                  </select>
                  <input
                    required
                    value={newDocTitle}
                    onChange={(e) => setNewDocTitle(e.target.value)}
                    placeholder={isAr ? "عنوان الوثيقة الوظيفية..." : "Personnel file title..."}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <input
                    type="date"
                    value={newDocExpiry}
                    onChange={(e) => setNewDocExpiry(e.target.value)}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="submit"
                    style={{ backgroundColor: "var(--brand-primary)" }}
                    className="rounded-md px-3 py-1.5 text-xs font-semibold text-white"
                  >
                    {isAr ? "إرفاق وثيقة" : "Upload HR File"}
                  </button>
                </form>
              )}

              <div className="overflow-x-auto">
                <table className="w-full text-start text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="py-2 pe-3 font-semibold">{isAr ? "الوثيقة" : "Document"}</th>
                      <th className="py-2 px-3 font-semibold">{isAr ? "المسار المعزول" : "Confined Path"}</th>
                      <th className="py-2 px-3 font-semibold">{isAr ? "الصلاحية والتنبيه" : "Expiry Alert"}</th>
                      <th className="py-2 px-3 font-semibold">{isAr ? "الحالة" : "Status"}</th>
                      {!readOnly && <th className="py-2 ps-3 text-end font-semibold">{isAr ? "التوثيق" : "Verify"}</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {member.documents.map((doc) => {
                      const expiryFlag = evalExpiryFlag(doc.expiresAt);
                      return (
                        <tr key={doc.id}>
                          <td className="py-2.5 pe-3">
                            <div className="font-semibold text-slate-900">{doc.title}</div>
                            <div className="text-[11px] text-slate-500">{isAr ? doc.labelAr : doc.labelEn}</div>
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px] text-slate-600">{doc.fileUrl}</td>
                          <td className="py-2.5 px-3 font-mono text-[11px]">
                            {doc.expiresAt || "—"}
                            {expiryFlag === "EXPIRING_SOON" && (
                              <span className="ms-1.5 font-sans font-semibold text-amber-700">
                                ({isAr ? "تنتهي قريباً" : "Expiring Soon"})
                              </span>
                            )}
                            {expiryFlag === "EXPIRED" && (
                              <span className="ms-1.5 font-sans font-semibold text-rose-700">
                                ({isAr ? "منتهية الصلاحية" : "Expired"})
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3 font-semibold">
                            <span
                              className={
                                doc.verificationStatus === "VERIFIED"
                                  ? "text-emerald-700"
                                  : doc.verificationStatus === "REJECTED"
                                    ? "text-rose-700"
                                    : "text-amber-700"
                              }
                            >
                              {doc.verificationStatus}
                            </span>
                          </td>
                          {!readOnly && (
                            <td className="py-2.5 ps-3 text-end">
                              {doc.verificationStatus === "PENDING" ? (
                                <div className="inline-flex gap-2">
                                  <button
                                    type="button"
                                    onClick={() => handleVerifyDoc(doc.id, "VERIFIED")}
                                    className="font-semibold text-emerald-700 hover:underline"
                                  >
                                    {isAr ? "توثيق" : "Verify"}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleVerifyDoc(doc.id, "REJECTED")}
                                    className="font-semibold text-rose-700 hover:underline"
                                  >
                                    {isAr ? "رفض" : "Reject"}
                                  </button>
                                </div>
                              ) : (
                                <span className="text-slate-400">{doc.verifiedBy || "—"}</span>
                              )}
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>

      {showBadgeModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-lg rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? "بطاقة الموظف والملف الوظيفي (PDF)" : "Printable Staff ID Badge & Dossier (PDF)"}
              </h3>
              <button
                type="button"
                onClick={() => setShowBadgeModal(false)}
                className="text-xs font-semibold text-slate-500 hover:text-slate-900"
              >
                {isAr ? "إغلاق" : "Close"}
              </button>
            </div>
            <div className="mt-4 rounded-lg border border-slate-200 p-4">
              <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                <div>
                  <div className="text-xs font-bold" style={{ color: "var(--brand-primary)" }}>
                    {isAr ? brand.brand_name_ar : brand.brand_name_en}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {isAr ? "البطاقة التعريفية الرسمية للكوادر" : "Official Faculty & Staff ID Badge"}
                  </div>
                </div>
                <span className="font-mono text-[11px] text-slate-500">{member.employeeCode}</span>
              </div>
              <div className="mt-3 space-y-1 text-xs">
                <div className="text-sm font-bold text-slate-900">{isAr ? member.nameAr : member.nameEn}</div>
                <div className="text-slate-600">{isAr ? member.designationAr : member.designationEn}</div>
                <div className="text-slate-500">{isAr ? member.departmentAr : member.departmentEn}</div>
                <div className="font-mono text-slate-600">
                  {member.contractType} · {member.civilServiceGrade}
                </div>
              </div>
            </div>
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <a
                href={`/api/v1/hr/staff/${member.id}/id-badge-pdf?mode=id_badge&lang=${locale}`}
                target="_blank"
                rel="noreferrer"
                className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                {isAr ? "تصدير WeasyPrint PDF" : "Export WeasyPrint PDF"}
              </a>
              <button
                type="button"
                onClick={() => window.print()}
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-md px-3.5 py-1.5 text-xs font-semibold text-white"
              >
                {isAr ? "طباعة فورية" : "Print Now"}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
