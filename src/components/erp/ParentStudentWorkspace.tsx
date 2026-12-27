import { useState, type FormEvent } from 'react';
import {
  BookOpen,
  CheckCircle2,
  CreditCard,
  FileText,
  GraduationCap,
  LogOut,
  MessageSquare,
  ShieldCheck,
  Upload,
  Video,
  PlayCircle,
  BookMarked,
  Wallet,
  QrCode,
  UserCheck,
  Briefcase,
} from 'lucide-react';
import { ActionButton } from './ActionButton';
import { ParentLmsOversight } from './ParentLmsOversight';
import { PersistentTopbar } from './PersistentTopbar';
import { PortalMessagingPanel } from './PortalMessagingPanel';
import {
  ParentOnlineCheckoutPanel,
  TeacherPayslipsAndPayoutPanel,
} from './PortalPaymentsAndPayoutsPanel';
import { Staff360ProfilePanel } from './Staff360ProfilePanel';
import { Student360ProfilePanel } from './Student360ProfilePanel';
import { StudentExamRunnerAndSyllabus } from './StudentExamRunnerAndSyllabus';
import { StudentLearningPlayer } from './StudentLearningPlayer';
import { UniversalUploader } from './UniversalUploader';
import studentPortraitImg from '../../assets/images/student_portrait_avatar_1798322253479.jpg';
import teacherPortraitImg from '../../assets/images/teacher_portrait_avatar_1798322252976.jpg';
import {
  buildSeedStaff360Profiles,
  buildSeedStudent360Profiles,
} from '../../utils/phaseE72DossiersLogic';
import type {
  PortalBankReceipt,
  PortalLocale,
  PortalRoute,
  SchoolBrandPreset,
} from '../../utils/frontendPortalsLogic';
import { submitBankTransferSlip } from '../../utils/frontendPortalsLogic';
import {
  buildReportCardPayload,
  formatMoney,
  type ReportCardPayload,
} from '../../utils/liveErpAppLogic';
import {
  INITIAL_PARENT_LMS_SUMMARIES,
  type DiscussionThread,
  type LmsAssessment,
  type LmsCourse,
  type QuestionBankItem,
} from '../../utils/onlineLearningLogic';
import {
  INITIAL_CAMPUS_PTC_EVENTS,
  INITIAL_LIBRARY_ITEMS,
  INITIAL_PUBLIC_APPLICATION_STATUSES,
  INITIAL_STUDENT_WALLETS,
} from '../../utils/phaseE4CampusLifeLogic';

interface ParentStudentWorkspaceProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  brand: SchoolBrandPreset;
  receipts: PortalBankReceipt[];
  onReceiptsChange: (next: PortalBankReceipt[]) => void;
  lmsCourses: LmsCourse[];
  lmsQuestionBank: QuestionBankItem[];
  lmsAssessments: LmsAssessment[];
  lmsDiscussions: DiscussionThread[];
  onLmsDiscussionsChange: (next: DiscussionThread[]) => void;
  onOpenReportCard: (payload: ReportCardPayload) => void;
  onOpenApplicationStatus?: (token: string) => void;
  onNavigate: (route: PortalRoute) => void;
  onOpenDevMode: () => void;
}

const CHILDREN = [
  {
    id: 'child-salma',
    admissionNo: 'ADM-2026-0041',
    nameAr: 'سلمى عبدالله اليافعي',
    nameEn: 'Salma Abdullah Al-Yafei',
    gradeAr: 'الصف السادس - ب (بنات)',
    gradeEn: 'Grade 6 - B (Girls)',
    attendancePct: 98,
    gpa: 3.85,
    pendingHomework: 2,
    balanceDueYer: 145000,
    scores: [
      { code: 'MATH', subjectAr: 'الرياضيات المتقدمة', subjectEn: 'Mathematics', score: 96 },
      { code: 'SCI', subjectAr: 'العلوم والمختبر', subjectEn: 'Integrated Science', score: 95 },
      { code: 'ARB', subjectAr: 'اللغة العربية', subjectEn: 'Arabic Language', score: 98 },
      { code: 'ENG', subjectAr: 'اللغة الإنجليزية', subjectEn: 'English Language', score: 93 },
      { code: 'ICT', subjectAr: 'الحاسوب والروبوتيك', subjectEn: 'Computing & Robotics', score: 97 },
    ],
  },
  {
    id: 'child-yousef',
    admissionNo: 'ADM-2026-0089',
    nameAr: 'يوسف عبدالله اليافعي',
    nameEn: 'Yousef Abdullah Al-Yafei',
    gradeAr: 'الصف الرابع - أ (بنين)',
    gradeEn: 'Grade 4 - A (Boys)',
    attendancePct: 96,
    gpa: 3.62,
    pendingHomework: 1,
    balanceDueYer: 120000,
    scores: [
      { code: 'MATH', subjectAr: 'الرياضيات', subjectEn: 'Mathematics', score: 91 },
      { code: 'SCI', subjectAr: 'العلوم', subjectEn: 'Science', score: 90 },
      { code: 'ARB', subjectAr: 'اللغة العربية', subjectEn: 'Arabic Language', score: 94 },
      { code: 'ENG', subjectAr: 'اللغة الإنجليزية', subjectEn: 'English Language', score: 88 },
      { code: 'ICT', subjectAr: 'مهارات الحاسوب', subjectEn: 'Computer Skills', score: 92 },
    ],
  },
];

const HOMEWORK_LIST = [
  {
    id: 'hw-1',
    subjectAr: 'الرياضيات',
    subjectEn: 'Mathematics',
    titleAr: 'تمارين الكسور العشرية والنسب المئوية (صفحة 44)',
    titleEn: 'Decimals & Percentages Practice Set (Page 44)',
    dueAr: 'الخميس · 10 سبتمبر',
    dueEn: 'Thu · Sep 10',
    statusAr: 'قيد التسليم',
    statusEn: 'Pending',
  },
  {
    id: 'hw-2',
    subjectAr: 'العلوم والمختبر',
    subjectEn: 'Integrated Science',
    titleAr: 'تقرير تجربة الدوائر الكهربائية البسيطة',
    titleEn: 'Simple Electric Circuits Lab Report',
    dueAr: 'الأحد · 13 سبتمبر',
    dueEn: 'Sun · Sep 13',
    statusAr: 'قيد التسليم',
    statusEn: 'Pending',
  },
  {
    id: 'hw-3',
    subjectAr: 'اللغة الإنجليزية',
    subjectEn: 'English Language',
    titleAr: 'اختبار قراءة قصير عبر المنصة (الوحدة 2)',
    titleEn: 'Online Reading Comprehension Quiz (Unit 2)',
    dueAr: 'مكتمل · 19/20',
    dueEn: 'Completed · 19/20',
    statusAr: 'تم التصحيح',
    statusEn: 'Graded',
  },
];

export function ParentStudentWorkspace({
  locale,
  onToggleLocale,
  brand,
  receipts,
  onReceiptsChange,
  lmsCourses,
  lmsQuestionBank,
  lmsAssessments,
  lmsDiscussions,
  onLmsDiscussionsChange,
  onOpenReportCard,
  onOpenApplicationStatus,
  onNavigate,
}: ParentStudentWorkspaceProps) {
  const isAr = locale === 'ar';
  const [activeChildId, setActiveChildId] = useState<string>(CHILDREN[0].id);
  const [activeTab, setActiveTab] = useState<
    | 'my_courses'
    | 'student_360'
    | 'teacher_self_360'
    | 'remote_exams'
    | 'syllabus'
    | 'campus_life'
    | 'lms_summary'
    | 'academics'
    | 'messages'
    | 'finance'
  >('my_courses');
  const [studentDossiers] = useState(() =>
    buildSeedStudent360Profiles(brand.slug, studentPortraitImg),
  );
  const [teacherSelfProfiles] = useState(() =>
    buildSeedStaff360Profiles(brand.slug, teacherPortraitImg),
  );
  const [childDailyCapMap, setChildDailyCapMap] = useState<Record<string, number>>({
    'child-salma': 2500,
    'child-yousef': 1500,
  });
  const [bookedPtcIds, setBookedPtcIds] = useState<string[]>(['ptc-1']);
  const [bankRef, setBankRef] = useState('');
  const [amountInput, setAmountInput] = useState('145000');
  const [slipNotice, setSlipNotice] = useState<string | null>(null);

  const child = CHILDREN.find((c) => c.id === activeChildId) ?? CHILDREN[0];
  const activeStudentDossier =
    studentDossiers.find((s) => s.admissionNo === child.admissionNo) ?? studentDossiers[0];
  const teacherSelfProfile = teacherSelfProfiles[0];

  function handleOpenPdf() {
    const payload = buildReportCardPayload({
      studentNameAr: child.nameAr,
      studentNameEn: child.nameEn,
      admissionNo: child.admissionNo,
      gradeAr: child.gradeAr,
      gradeEn: child.gradeEn,
      attendancePct: child.attendancePct,
      scores: child.scores,
    });
    onOpenReportCard(payload);
  }

  function handleUploadReceipt(e: FormEvent) {
    e.preventDefault();
    const numericAmount = Number(amountInput) || 0;
    if (!bankRef.trim() || numericAmount <= 0) return;

    const updated = submitBankTransferSlip(receipts, {
      studentId: child.id,
      studentNameEn: child.nameEn,
      studentNameAr: child.nameAr,
      installmentLabelEn: 'Tuition Installment Payment',
      installmentLabelAr: 'دفعة قسط دراسي',
      referenceNo: bankRef.trim(),
      amount: numericAmount,
      proofFileName: `${bankRef.trim().toLowerCase()}.jpg`,
    });
    if ('error' in updated) {
      setSlipNotice(updated.error);
      return;
    }
    onReceiptsChange(updated.nextList);
    setBankRef('');
    setSlipNotice(
      isAr
        ? `تم رفع إيصال التحويل (${updated.receipt.referenceNo}) وإرساله إلى قسم المحاسبة للتحقق.`
        : `Transfer receipt (${updated.receipt.referenceNo}) submitted to the Finance verification queue.`,
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Persistent Topbar with AR/EN, Campus/Year, Ctrl+K, Edge Sync, and Chat Drawer */}
      <PersistentTopbar
        locale={locale}
        onToggleLocale={onToggleLocale}
        titleAr="بوابة ولي الأمر والطالب"
        titleEn="Parent & Student Portal"
        subtitleAr={brand.nameAr}
        subtitleEn={brand.nameEn}
        maxWidthClass="max-w-6xl"
        aiCopilotEnabled={true}
        aiRole="STUDENT"
        aiTenantSlug={brand.slug}
        aiSector={brand.sector}
        aiEdgeMode={brand.sector === 'PUBLIC'}
        aiStudentSafeOnly={true}
        leadingIcon={
          <span
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-white"
            style={{ backgroundColor: 'var(--brand-primary)' }}
          >
            <GraduationCap className="h-4 w-4" aria-hidden="true" />
          </span>
        }
        rightActions={
          <button
            type="button"
            onClick={() => onNavigate('/login')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'تبديل الدور' : 'Switch Role'}</span>
          </button>
        }
        commandItems={[
          { id: 'p-courses', labelEn: 'My Courses & Live Sessions', labelAr: 'مقرراتي الدراسية والفصول المباشرة', categoryEn: 'Learning', categoryAr: 'التعلم', onSelect: () => setActiveTab('my_courses') },
          { id: 'p-student-360', labelEn: 'Student 360° Profile & Official Dossier', labelAr: 'ملف الطالب الشامل 360° والوثائق الرسمية', categoryEn: 'Dossiers', categoryAr: 'الملفات', onSelect: () => setActiveTab('student_360') },
          { id: 'p-teacher-360', labelEn: 'Teacher 360° Self-Profile & ID Badge', labelAr: 'ملف المعلم (عرض ذاتي) وبطاقة الهوية', categoryEn: 'Dossiers', categoryAr: 'الملفات', onSelect: () => setActiveTab('teacher_self_360') },
          { id: 'p-exam', labelEn: 'Remote Exam Runner (Pre-Flight & Countdown)', labelAr: 'منصة الاختبار عن بُعد (فحص الجاهزية والمؤقت)', categoryEn: 'Assessments', categoryAr: 'الاختبارات', onSelect: () => setActiveTab('remote_exams') },
          { id: 'p-syllabus', labelEn: 'Visual Syllabus Roadmap & Study Packets', labelAr: 'خارطة المنهج وحزم المذاكرة', categoryEn: 'Curricula', categoryAr: 'المناهج', onSelect: () => setActiveTab('syllabus') },
          { id: 'p-campus', labelEn: 'Student Wallet, E-Library & Jitsi PTC', labelAr: 'محفظة الطالب والمكتبة الرقمية ولقاءات الآباء', categoryEn: 'Campus Life', categoryAr: 'الحياة المدرسية', onSelect: () => setActiveTab('campus_life') },
          { id: 'p-lms', labelEn: 'Online Learning Summary', labelAr: 'ملخص التعلم الإلكتروني', categoryEn: 'Learning', categoryAr: 'التعلم', onSelect: () => setActiveTab('lms_summary') },
          { id: 'p-acad', labelEn: 'Grades, Homework & Report Card PDF', labelAr: 'الدرجات والواجبات والشهادة PDF', categoryEn: 'Academics', categoryAr: 'الأكاديمية', onSelect: () => setActiveTab('academics') },
          { id: 'p-msg', labelEn: 'Messages, Shared Files & Uploader', labelAr: 'المحادثات والملفات والرفع الموحّد', categoryEn: 'Comms', categoryAr: 'التواصل', onSelect: () => setActiveTab('messages') },
          { id: 'p-fin', labelEn: 'Tuition & Bank Transfer Receipts', labelAr: 'الأقساط وإيصالات التحويل', categoryEn: 'Finance', categoryAr: 'المالية', onSelect: () => setActiveTab('finance') },
          { id: 'p-pdf', labelEn: 'Preview Official Report Card PDF', labelAr: 'معاينة الشهادة الرسمية PDF', categoryEn: 'Documents', categoryAr: 'الوثائق', onSelect: handleOpenPdf },
        ]}
      />

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {/* Children Selector */}
        <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div>
            <h1 className="font-display text-2xl font-bold text-slate-900">
              {isAr ? 'مرحباً، أ. عبدالله اليافعي' : 'Welcome, Abdullah Al-Yafei'}
            </h1>
            <p className="text-sm text-slate-600">
              {isAr
                ? 'تابع الحضور، الواجبات، الشهادات، وسداد الأقساط الدراسية لأبنائك.'
                : 'Track daily attendance, homework, report cards, and tuition installments.'}
            </p>
          </div>

          <div className="flex flex-wrap gap-2">
            {CHILDREN.map((c) => {
              const selected = c.id === child.id;
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => {
                    setActiveChildId(c.id);
                    setAmountInput(String(c.balanceDueYer));
                  }}
                  className={`rounded-xl border px-4 py-2.5 text-start transition-colors ${
                    selected
                      ? 'border-slate-900 bg-white shadow-sm'
                      : 'border-slate-200 bg-white/70 hover:bg-white'
                  }`}
                >
                  <div className="text-sm font-bold text-slate-900">
                    {isAr ? c.nameAr : c.nameEn}
                  </div>
                  <div className="text-xs text-slate-500">
                    {isAr ? c.gradeAr : c.gradeEn}
                  </div>
                </button>
              );
            })}
          </div>
        </section>

        {/* KPI Strip */}
        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'نسبة الحضور الفصلي' : 'Term Attendance'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-emerald-700 tabular-nums">
              {child.attendancePct}%
            </div>
            <div className="mt-1 text-xs text-slate-500">
              {isAr ? 'لا توجد أيام غياب غير مبرر' : 'Zero unexcused absences'}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'المعدل التراكمي' : 'Current GPA'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
              {child.gpa.toFixed(2)} / 4.00
            </div>
            <button
              type="button"
              onClick={handleOpenPdf}
              className="mt-1 text-xs font-semibold hover:underline"
              style={{ color: 'var(--brand-primary)' }}
            >
              {isAr ? 'معاينة الشهادة (PDF)' : 'Preview Report Card PDF'}
            </button>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'واجبات قيد التسليم' : 'Upcoming Assignments'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
              {child.pendingHomework}
            </div>
            <div className="mt-1 text-xs text-slate-500">
              {isAr ? 'التسليم القادم: الخميس' : 'Next due: Thursday'}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'الرصيد المتبقي للأقساط' : 'Installment Balance Due'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
              {formatMoney(child.balanceDueYer, 'YER', locale)}
            </div>
            <button
              type="button"
              onClick={() => setActiveTab('finance')}
              className="mt-1 text-xs font-semibold hover:underline"
              style={{ color: 'var(--brand-primary)' }}
            >
              {isAr ? 'رفع إيصال تحويل بنكي' : 'Upload bank transfer slip'}
            </button>
          </div>
        </section>

        {/* Tabs */}
        <div className="flex flex-nowrap items-center gap-1 overflow-x-auto border-b border-slate-200">
          <button
            type="button"
            onClick={() => setActiveTab('my_courses')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'my_courses'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <PlayCircle className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'مقرراتي الدراسية' : 'My Courses'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('student_360')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'student_360'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <UserCheck className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'ملف الطالب 360°' : 'Student 360° Dossier'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('teacher_self_360')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'teacher_self_360'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <Briefcase className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'ملف المعلم (عرض ذاتي)' : 'Teacher Self-Profile'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('remote_exams')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'remote_exams'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'الاختبارات عن بُعد' : 'Remote Exam Runner'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('syllabus')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'syllabus'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <BookMarked className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'خارطة المنهج' : 'Syllabus Roadmap'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('campus_life')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'campus_life'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <Wallet className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'المحفظة والمكتبة وPTC' : 'Wallet, E-Library & PTC'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('lms_summary')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'lms_summary'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <Video className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'ملخص التعلم الإلكتروني' : 'Online Learning'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('academics')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'academics'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <BookOpen className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'الأداء الأكاديمي' : 'Academics'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('messages')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'messages'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <MessageSquare className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'المحادثات والملفات' : 'Messages'}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('finance')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs sm:text-sm font-semibold transition-colors whitespace-nowrap shrink-0 ${
              activeTab === 'finance'
                ? 'border-slate-900 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <CreditCard className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'الأقساط والتحويل' : 'Tuition & Transfers'}</span>
          </button>
        </div>

        {activeTab === 'student_360' ? (
          <Student360ProfilePanel
            locale={locale}
            brand={brand}
            student={activeStudentDossier}
            readOnly={true}
          />
        ) : activeTab === 'teacher_self_360' ? (
          <div className="space-y-6">
            <TeacherPayslipsAndPayoutPanel locale={locale} />
            <Staff360ProfilePanel
              locale={locale}
              brand={brand}
              staff={teacherSelfProfile}
              readOnly={true}
            />
          </div>
        ) : activeTab === 'my_courses' ? (
          <StudentLearningPlayer
            locale={locale}
            brand={brand}
            studentNameAr={child.nameAr}
            studentNameEn={child.nameEn}
            admissionNo={child.admissionNo}
            courses={lmsCourses}
            questionBank={lmsQuestionBank}
            assessments={lmsAssessments}
            discussions={lmsDiscussions}
            onDiscussionsChange={onLmsDiscussionsChange}
          />
        ) : activeTab === 'remote_exams' ? (
          <StudentExamRunnerAndSyllabus
            mode="exam_runner"
            locale={locale}
            sector={brand.sector}
            studentNameAr={child.nameAr}
            studentNameEn={child.nameEn}
            admissionNo={child.admissionNo}
            gradeLabelAr={child.gradeAr}
            gradeLabelEn={child.gradeEn}
            balanceDueYer={child.balanceDueYer}
          />
        ) : activeTab === 'syllabus' ? (
          <StudentExamRunnerAndSyllabus
            mode="syllabus"
            locale={locale}
            sector={brand.sector}
            studentNameAr={child.nameAr}
            studentNameEn={child.nameEn}
            admissionNo={child.admissionNo}
            gradeLabelAr={child.gradeAr}
            gradeLabelEn={child.gradeEn}
            balanceDueYer={child.balanceDueYer}
          />
        ) : activeTab === 'campus_life' ? (
          (() => {
            const wlt =
              INITIAL_STUDENT_WALLETS.find((w) => w.studentId === child.id) ??
              INITIAL_STUDENT_WALLETS[0];
            const cap = childDailyCapMap[child.id] ?? wlt.dailyCapYer;
            return (
              <div className="space-y-6">
                {/* Student Wallet, Daily Cap & Health Allergy Guard */}
                <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                    <div>
                      <h2 className="font-display text-base font-bold text-slate-900">
                        {isAr ? 'محفظة المقصف وحماية الحساسية الغذائية' : 'Student Canteen Wallet & Allergy Safety Guard'}
                      </h2>
                      <p className="text-xs text-slate-500">
                        {isAr
                          ? 'تحكم ولي الأمر بسقف الإنفاق اليومي ومراجعة قيود الحساسية المربوطة بالعيادة.'
                          : 'Guardian daily spend cap control with automatic Health/Clinic allergen blocks at Canteen POS.'}
                      </p>
                    </div>
                    <span className="font-mono text-xs font-bold text-slate-700">{wlt.badgeQrCode}</span>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-3 text-xs">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                      <div className="text-slate-500">{isAr ? 'رصيد المحفظة الحالي' : 'Prepaid Wallet Balance'}</div>
                      <div className="mt-1 font-display text-xl font-bold text-slate-900 tabular-nums">
                        {formatMoney(wlt.balanceYer, 'YER', locale)}
                      </div>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                      <div className="text-slate-500">{isAr ? 'السقف اليومي للمقصف (YER)' : 'Daily Canteen Cap (YER)'}</div>
                      <div className="mt-1.5 flex items-center gap-2">
                        <input
                          type="number"
                          min={500}
                          step={250}
                          value={cap}
                          onChange={(e) =>
                            setChildDailyCapMap((prev) => ({
                              ...prev,
                              [child.id]: Number(e.target.value) || 1500,
                            }))
                          }
                          className="w-28 rounded-lg border border-slate-300 bg-white px-2.5 py-1 font-mono text-sm font-bold tabular-nums"
                        />
                        <span className="font-mono text-slate-500">YER</span>
                      </div>
                    </div>
                    <div className="rounded-lg border border-rose-200 bg-rose-50/70 p-4">
                      <div className="text-rose-700 font-semibold">{isAr ? 'أصناف محظورة تلقائياً (حساسية)' : 'Auto-Blocked Allergens'}</div>
                      <div className="mt-1 font-mono text-sm font-bold text-rose-900">
                        {wlt.allergies.join(', ')}
                      </div>
                    </div>
                  </div>
                </section>

                {/* Digital E-Library & Exam Reference Reading List */}
                <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-3">
                  <h3 className="font-display text-base font-bold text-slate-900">
                    {isAr ? 'قائمة قراءات المكتبة الرقمية ومراجع الاختبارات' : 'Digital E-Library & Exam Reference Reading List'}
                  </h3>
                  <div className="divide-y divide-slate-100 text-xs">
                    {INITIAL_LIBRARY_ITEMS.filter((it) => it.digitalAssetUrl || it.linkedExamCode).map((it) => (
                      <div key={it.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                        <div>
                          <div className="font-semibold text-slate-900">
                            {isAr ? it.titleAr : it.titleEn}
                          </div>
                          <div className="font-mono text-[11px] text-slate-500">
                            DDC {it.ddcCode} {it.linkedExamCode ? `· ${it.linkedExamCode}` : ''}{' '}
                            {it.digitalFormat ? `· ${it.digitalFormat}` : ''}
                          </div>
                        </div>
                        <span dir="ltr" className="font-mono text-[11px] text-emerald-700">
                          {it.digitalAssetUrl ?? it.barcode}
                        </span>
                      </div>
                    ))}
                  </div>
                </section>

                {/* Parent-Teacher Conferences (Jitsi) & Admissions QR Status */}
                <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <h3 className="font-display text-base font-bold text-slate-900">
                      {isAr ? 'لقاءات أولياء الأمور والمعلمين (Jitsi) وتتبع القبول' : 'Parent-Teacher Conferences (Jitsi) & Admissions QR'}
                    </h3>
                    {onOpenApplicationStatus && (
                      <button
                        type="button"
                        onClick={() =>
                          onOpenApplicationStatus(INITIAL_PUBLIC_APPLICATION_STATUSES[0].trackingToken)
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        <QrCode className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{isAr ? 'تتبع طلب قبول أخ جديد (QR)' : 'Track Sibling Application (QR)'}</span>
                      </button>
                    )}
                  </div>
                  <div className="space-y-2.5 text-xs">
                    {INITIAL_CAMPUS_PTC_EVENTS.map((ev) => {
                      const booked = bookedPtcIds.includes(ev.id);
                      return (
                        <div
                          key={ev.id}
                          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3.5"
                        >
                          <div>
                            <div className="font-bold text-slate-900">
                              {isAr ? ev.titleAr : ev.titleEn}
                            </div>
                            <div className="mt-0.5 font-mono text-[11px] text-slate-600">
                              {ev.scheduledAt} · <span className="text-sky-700">{ev.jitsiRoomUrl}</span>
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              setBookedPtcIds((prev) =>
                                prev.includes(ev.id) ? prev : [...prev, ev.id],
                              )
                            }
                            className={`rounded-lg px-3 py-1.5 text-xs font-semibold whitespace-nowrap ${
                              booked
                                ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                                : 'text-white'
                            }`}
                            style={booked ? undefined : { backgroundColor: 'var(--brand-primary)' }}
                          >
                            {booked
                              ? isAr
                                ? 'تم تأكيد الحجز'
                                : 'Seat Confirmed'
                              : isAr
                                ? 'حجز موعد Jitsi'
                                : 'Book PTC Slot'}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                </section>
              </div>
            );
          })()
        ) : activeTab === 'lms_summary' ? (
          <ParentLmsOversight
            locale={locale}
            brand={brand}
            summary={
              INITIAL_PARENT_LMS_SUMMARIES[child.id] ??
              INITIAL_PARENT_LMS_SUMMARIES['child-salma']
            }
          />
        ) : activeTab === 'messages' ? (
          <div className="space-y-6">
            <PortalMessagingPanel locale={locale} brand={brand} />
            <UniversalUploader
              locale={locale}
              tenantSlug={brand.slug}
              folder="chat"
              titleAr="رفع مرفقات الواجبات والمراسلات (مجزأ وقابل للاستئناف)"
              titleEn="Upload Homework & Message Attachments (Chunked & Resumable)"
            />
          </div>
        ) : activeTab === 'academics' ? (
          <div className="grid gap-6 lg:grid-cols-12">
            {/* Homework List */}
            <div className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-7 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'الواجبات والاختبارات القصيرة' : 'Homework & Online Quizzes'}
                </h2>
              </div>
              <div className="divide-y divide-slate-100">
                {HOMEWORK_LIST.map((hw) => (
                  <div key={hw.id} className="flex items-start justify-between gap-4 py-3.5">
                    <div className="space-y-0.5">
                      <div className="text-xs font-semibold text-slate-500">
                        {isAr ? hw.subjectAr : hw.subjectEn} · {isAr ? hw.dueAr : hw.dueEn}
                      </div>
                      <div className="text-sm font-semibold text-slate-900">
                        {isAr ? hw.titleAr : hw.titleEn}
                      </div>
                    </div>
                    <span
                      className={`text-xs font-semibold shrink-0 ${
                        hw.statusEn === 'Graded' ? 'text-emerald-700' : 'text-amber-700'
                      }`}
                    >
                      {isAr ? hw.statusAr : hw.statusEn}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            {/* Term Grades + PDF Action */}
            <div className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-5 space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'ملخص الدرجات الفصلية' : 'Term Grade Summary'}
                </h2>
                <button
                  type="button"
                  onClick={handleOpenPdf}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isAr ? 'الشهادة PDF' : 'Report Card PDF'}</span>
                </button>
              </div>

              <div className="divide-y divide-slate-100 text-sm">
                {child.scores.map((s) => (
                  <div key={s.code} className="flex items-center justify-between py-2.5">
                    <span className="text-slate-700">{isAr ? s.subjectAr : s.subjectEn}</span>
                    <span className="font-bold text-slate-900 tabular-nums">{s.score} / 100</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-6">
          <ParentOnlineCheckoutPanel
            locale={locale}
            studentId={child.id}
            studentNameEn={child.nameEn}
            studentNameAr={child.nameAr}
            defaultAmountYer={child.balanceDueYer}
          />
          <div className="grid gap-6 lg:grid-cols-12">
            {/* Upload Transfer Slip Form */}
            <form
              onSubmit={handleUploadReceipt}
              className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-5 space-y-4"
            >
              <div className="space-y-1">
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'رفع إيصال تحويل بنكي' : 'Submit Bank Transfer Receipt'}
                </h2>
                <p className="text-xs text-slate-500">
                  {isAr
                    ? 'يصل الإيصال مباشرة إلى طابور التحقق المالي في إدارة المدرسة.'
                    : 'Uploaded receipts route directly into the School Finance verification queue.'}
                </p>
              </div>

              {slipNotice && (
                <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{slipNotice}</span>
                </div>
              )}

              <div>
                <label
                  htmlFor="slip-ref"
                  className="block text-xs font-semibold text-slate-700 mb-1.5"
                >
                  {isAr ? 'رقم مرجع التحويل البنكي *' : 'Bank Transfer Reference *'}
                </label>
                <input
                  id="slip-ref"
                  type="text"
                  required
                  value={bankRef}
                  onChange={(e) => setBankRef(e.target.value)}
                  placeholder="KUR-2026-88421"
                  className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="slip-amt"
                  className="block text-xs font-semibold text-slate-700 mb-1.5"
                >
                  {isAr
                    ? 'المبلغ المحوّل (YER) *'
                    : 'Transferred Amount (YER) *'}
                </label>
                <input
                  id="slip-amt"
                  type="number"
                  min={1}
                  required
                  value={amountInput}
                  onChange={(e) => setAmountInput(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-900 tabular-nums focus:border-slate-900 focus:outline-none"
                />
              </div>

              <ActionButton
                type="submit"
                variant="primary"
                pill
                method="POST"
                icon={<Upload className="h-4 w-4" aria-hidden="true" />}
                className="w-full py-2.5 text-sm"
              >
                {isAr ? 'إرسال إيصال التحويل للمحاسبة' : 'Submit Slip for Verification'}
              </ActionButton>
            </form>

            {/* Submitted Receipts History */}
            <div className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-7 space-y-4">
              <h2 className="font-display text-base font-bold text-slate-900">
                {isAr ? 'سجل الإيصالات وحالة التحقق' : 'Submitted Receipts & Verification Status'}
              </h2>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="border-b border-slate-200 text-xs text-slate-500">
                    <tr>
                      <th className="py-2.5 text-start font-semibold">
                        {isAr ? 'الطالب' : 'Student'}
                      </th>
                      <th className="py-2.5 text-start font-semibold">
                        {isAr ? 'المرجع البنكي' : 'Bank Ref'}
                      </th>
                      <th className="py-2.5 text-end font-semibold">
                        {isAr ? 'المبلغ' : 'Amount'}
                      </th>
                      <th className="py-2.5 text-end font-semibold">
                        {isAr ? 'الحالة' : 'Status'}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {receipts.map((r) => (
                      <tr key={r.id}>
                        <td className="py-3 font-medium text-slate-900">
                          {isAr ? r.studentNameAr : r.studentNameEn}
                        </td>
                        <td className="py-3 font-mono text-xs text-slate-600">
                          {r.referenceNo}
                        </td>
                        <td className="py-3 text-end font-semibold text-slate-900 tabular-nums">
                          {formatMoney(r.amount, 'YER', locale)}
                        </td>
                        <td className="py-3 text-end text-xs font-semibold">
                          <span
                            className={
                              r.status === 'VERIFIED'
                                ? 'text-emerald-700'
                                : r.status === 'REJECTED'
                                  ? 'text-rose-700'
                                  : 'text-amber-700'
                            }
                          >
                            {r.status === 'VERIFIED'
                              ? isAr
                                ? 'معتمد'
                                : 'Verified'
                              : r.status === 'REJECTED'
                                ? isAr
                                  ? 'مرفوض'
                                  : 'Rejected'
                                : isAr
                                  ? 'قيد المراجعة'
                                  : 'Pending Review'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
          </div>
        )}

        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-6 text-xs text-slate-500">
          <button
            type="button"
            onClick={() => onNavigate('/')}
            className="hover:text-slate-900 hover:underline"
          >
            {isAr ? 'العودة لموقع المدرسة العام' : 'Return to Public School Website'}
          </button>
          <span>{isAr ? brand.nameAr : brand.nameEn}</span>
        </footer>
      </main>
    </div>
  );
}
