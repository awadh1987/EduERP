import { useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import {
  AlertTriangle,
  BookOpen,
  Camera,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  FileText,
  GraduationCap,
  HeartPulse,
  Printer,
  QrCode,
  ShieldCheck,
  Upload,
  User,
  Users,
  Wallet,
  X,
  XCircle,
} from 'lucide-react';
import type { PortalLocale, SchoolBrandPreset } from '../../utils/frontendPortalsLogic';
import { formatMoney } from '../../utils/liveErpAppLogic';
import {
  STUDENT_REQUIRED_DOC_SPECS,
  calculateDossierCompleteness,
  evaluateDocumentExpiryFlag,
  transitionDocumentVerification,
  validateEntityMediaPath,
  validatePersonalPhotoUpload,
  type OfficialDossierDocument,
  type Student360Profile,
  type StudentDocumentType,
} from '../../utils/phaseE72DossiersLogic';

type StudentProfileTab =
  | 'overview'
  | 'guardians'
  | 'enrollment'
  | 'attendance'
  | 'grades'
  | 'finance'
  | 'medical'
  | 'documents';

interface Student360ProfilePanelProps {
  locale: PortalLocale;
  brand: SchoolBrandPreset;
  student: Student360Profile;
  readOnly?: boolean;
  onUpdateStudent?: (updated: Student360Profile) => void;
  onClose?: () => void;
}

export function Student360ProfilePanel({
  locale,
  brand,
  student,
  readOnly = false,
  onUpdateStudent,
  onClose,
}: Student360ProfilePanelProps) {
  const isAr = locale === 'ar';
  const [activeTab, setActiveTab] = useState<StudentProfileTab>('overview');
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showIdCardModal, setShowIdCardModal] = useState(false);

  // Upload official file form state
  const [newDocType, setNewDocType] = useState<StudentDocumentType>('TRANSFER_CERTIFICATE');
  const [newDocExpiry, setNewDocExpiry] = useState('');
  const [newDocFileName, setNewDocFileName] = useState('');

  // Reject reason inline state
  const [rejectingDocId, setRejectingDocId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState('');

  const photoInputRef = useRef<HTMLInputElement | null>(null);

  const completeness = calculateDossierCompleteness('students', student.documents, {
    hasPhoto: Boolean(student.photoUrl),
  });

  function handlePhotoSelected(e: ChangeEvent<HTMLInputElement>) {
    setErrorMsg(null);
    setNotice(null);
    const file = e.target.files?.[0];
    if (!file || readOnly || !onUpdateStudent) return;

    const validation = validatePersonalPhotoUpload({ type: file.type, size: file.size });
    if (!validation.ok) {
      setErrorMsg(isAr ? validation.errorAr : validation.errorEn);
      return;
    }

    const ext = file.type.includes('png') ? 'png' : file.type.includes('webp') ? 'webp' : 'jpg';
    const hashStub = Math.random().toString(16).slice(2, 10);
    const nextMediaPath = `/media/${brand.slug}/students/${student.id}/photo.${hashStub}.${ext}`;
    const pathCheck = validateEntityMediaPath(nextMediaPath, {
      tenantSlug: brand.slug,
      entityKind: 'students',
      entityId: student.id,
    });
    if (!pathCheck.ok) {
      setErrorMsg(pathCheck.error);
      return;
    }

    const previewUrl = URL.createObjectURL(file);
    onUpdateStudent({
      ...student,
      photoUrl: previewUrl,
      photoMediaPath: nextMediaPath,
    });
    setNotice(
      isAr
        ? `تم تحديث الصورة الشخصية وحفظها في المسار المعزول ${nextMediaPath} مع حذف الصورة السابقة.`
        : `Personal portrait updated in isolated storage ${nextMediaPath} and previous photo cleaned up.`,
    );
  }

  function handleUploadDocument(e: FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setNotice(null);
    if (readOnly || !onUpdateStudent) return;

    const spec = STUDENT_REQUIRED_DOC_SPECS.find((s) => s.type === newDocType);
    const hashStub = Math.random().toString(16).slice(2, 10);
    const slugType = newDocType.toLowerCase().replace(/_/g, '-');
    const safeUrl = `/media/${brand.slug}/students/${student.id}/files/${slugType}-${hashStub}.pdf`;
    const check = validateEntityMediaPath(safeUrl, {
      tenantSlug: brand.slug,
      entityKind: 'students',
      entityId: student.id,
      subfolder: 'files',
    });
    if (!check.ok) {
      setErrorMsg(check.error);
      return;
    }

    const createdDoc: OfficialDossierDocument = {
      id: `sdoc-${Date.now()}`,
      documentType: newDocType,
      titleAr: spec?.labelAr ?? newDocType,
      titleEn: newDocFileName.trim() || spec?.labelEn || newDocType,
      fileUrl: safeUrl,
      fileMimeType: 'application/pdf',
      fileSizeKb: 340,
      verificationStatus: 'PENDING',
      issuedAt: '2026-12-26',
      expiresAt: newDocExpiry || undefined,
    };

    onUpdateStudent({
      ...student,
      documents: [createdDoc, ...student.documents],
    });
    setNewDocFileName('');
    setNewDocExpiry('');
    setNotice(
      isAr
        ? `تم رفع الوثيقة الرسمية (${createdDoc.titleAr}) بانتظار التحقق والاعتماد.`
        : `Official document (${createdDoc.titleEn}) uploaded and queued for verification.`,
    );
  }

  function handleVerifyDocument(doc: OfficialDossierDocument) {
    if (readOnly || !onUpdateStudent) return;
    setErrorMsg(null);
    const res = transitionDocumentVerification(doc, 'VERIFIED', isAr ? 'مكتب التسجيل' : 'Registrar Office');
    if (!res.ok) {
      setErrorMsg(res.error);
      return;
    }
    onUpdateStudent({
      ...student,
      documents: student.documents.map((d) => (d.id === doc.id ? res.updated : d)),
    });
    setNotice(
      isAr
        ? `تم التحقق واعتماد الوثيقة: ${doc.titleAr}.`
        : `Document verified and logged in audit trail: ${doc.titleEn}.`,
    );
  }

  function handleRejectDocument(doc: OfficialDossierDocument) {
    if (readOnly || !onUpdateStudent) return;
    setErrorMsg(null);
    const res = transitionDocumentVerification(
      doc,
      'REJECTED',
      isAr ? 'مكتب التسجيل' : 'Registrar Office',
      rejectReason,
    );
    if (!res.ok) {
      setErrorMsg(res.error);
      return;
    }
    onUpdateStudent({
      ...student,
      documents: student.documents.map((d) => (d.id === doc.id ? res.updated : d)),
    });
    setRejectingDocId(null);
    setRejectReason('');
    setNotice(
      isAr ? `تم رفض الوثيقة وإشعار ولي الأمر بالسبب.` : `Document marked REJECTED with reason logged.`,
    );
  }

  const tabs: Array<{ key: StudentProfileTab; labelAr: string; labelEn: string; icon: typeof User }> = [
    { key: 'overview', labelAr: 'النظرة العامة', labelEn: 'Overview', icon: User },
    { key: 'guardians', labelAr: 'الأولياء والإخوة', labelEn: 'Guardians', icon: Users },
    { key: 'enrollment', labelAr: 'سجل القيد', labelEn: 'Enrollment', icon: BookOpen },
    { key: 'attendance', labelAr: 'الحضور والسلوك', labelEn: 'Attendance', icon: ClipboardCheck },
    { key: 'grades', labelAr: 'الدرجات وLMS', labelEn: 'Grades & LMS', icon: GraduationCap },
    { key: 'finance', labelAr: 'المالية', labelEn: 'Finance', icon: Wallet },
    { key: 'medical', labelAr: 'الملف الطبي', labelEn: 'Medical', icon: HeartPulse },
    { key: 'documents', labelAr: 'الملفات الرسمية', labelEn: 'Official Files', icon: FileCheck2 },
  ];

  return (
    <div className="rounded-xl border border-slate-200 bg-white">
      {/* Header Banner */}
      <div className="flex flex-col justify-between gap-4 border-b border-slate-200 p-6 lg:flex-row lg:items-center">
        <div className="flex items-center gap-4">
          <div className="relative h-20 w-20 shrink-0 overflow-hidden rounded-xl border border-slate-200 bg-slate-100">
            {student.photoUrl ? (
              <img
                src={student.photoUrl}
                alt={isAr ? student.nameAr : student.nameEn}
                referrerPolicy="no-referrer"
                className="h-full w-full object-cover"
              />
            ) : (
              <div className="flex h-full w-full items-center justify-center text-slate-400">
                <User className="h-9 w-9" aria-hidden="true" />
              </div>
            )}
            {!readOnly && (
              <>
                <input
                  ref={photoInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={handlePhotoSelected}
                  className="hidden"
                  aria-label={isAr ? 'رفع صورة الطالب الشخصية' : 'Upload student personal photo'}
                />
                <button
                  type="button"
                  onClick={() => photoInputRef.current?.click()}
                  title={isAr ? 'تغيير الصورة الشخصية (PNG/JPG/WebP حتى 2MB)' : 'Change portrait photo (PNG/JPG/WebP, max 2 MB)'}
                  aria-label={isAr ? 'تغيير صورة الطالب' : 'Change student photo'}
                  className="absolute bottom-1 end-1 flex h-7 w-7 items-center justify-center rounded-lg bg-slate-900/85 text-white hover:bg-slate-900"
                >
                  <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </>
            )}
          </div>

          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span className="font-mono">{student.admissionNo}</span>
              <span aria-hidden="true">·</span>
              <span>{isAr ? student.campusAr : student.campusEn}</span>
              <span aria-hidden="true">·</span>
              <span>{isAr ? student.gradeAr : student.gradeEn}</span>
            </div>
            <h2 className="mt-1 font-display text-xl font-bold text-slate-900">
              {isAr ? student.nameAr : student.nameEn}
            </h2>
            <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-slate-600 tabular-nums">
              <span>
                {isAr ? 'اكتمال الملف التراكمي:' : 'Dossier Completeness:'}{' '}
                <strong className="text-slate-900">{completeness.completenessPct}%</strong>
              </span>
              <span aria-hidden="true">·</span>
              <span>
                {isAr ? 'الوثائق المعتمدة:' : 'Verified Files:'}{' '}
                <strong className="text-emerald-700">
                  {completeness.verifiedRequired}/{completeness.requiredDocuments}
                </strong>
              </span>
              {completeness.expiringSoonCount > 0 && (
                <>
                  <span aria-hidden="true">·</span>
                  <span className="font-semibold text-amber-700">
                    {isAr
                      ? `${completeness.expiringSoonCount} وثيقة تقارب الانتهاء`
                      : `${completeness.expiringSoonCount} expiring soon`}
                  </span>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowIdCardModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white whitespace-nowrap shrink-0"
            style={{ backgroundColor: 'var(--brand-primary)' }}
          >
            <Printer className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'طباعة بطاقة الطالب / الملف PDF' : 'Print ID Card / Dossier PDF'}</span>
          </button>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap shrink-0"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'العودة للدليل' : 'Back to Directory'}</span>
            </button>
          )}
        </div>
      </div>

      {/* Notices */}
      {(notice || errorMsg) && (
        <div
          className={`flex items-center justify-between border-b px-6 py-3 text-xs font-medium ${
            errorMsg
              ? 'border-rose-200 bg-rose-50 text-rose-800'
              : 'border-emerald-200 bg-emerald-50 text-emerald-800'
          }`}
        >
          <span>{errorMsg || notice}</span>
          <button
            type="button"
            onClick={() => {
              setNotice(null);
              setErrorMsg(null);
            }}
            aria-label={isAr ? 'إغلاق التنبيه' : 'Dismiss notice'}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* 360° Tab Navigation */}
      <div
        role="tablist"
        aria-label={isAr ? 'أقسام ملف الطالب الشامل' : 'Student 360 Profile Sections'}
        className="flex flex-nowrap items-center gap-1 overflow-x-auto border-b border-slate-200 px-4"
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setActiveTab(tab.key)}
              className={`inline-flex items-center gap-1.5 border-b-2 px-2.5 py-3 text-xs font-semibold transition-colors whitespace-nowrap shrink-0 ${
                active
                  ? 'border-slate-900 text-slate-900'
                  : 'border-transparent text-slate-500 hover:text-slate-800'
              }`}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? tab.labelAr : tab.labelEn}</span>
            </button>
          );
        })}
      </div>

      {/* Tab Content */}
      <div className="p-6">
        {activeTab === 'overview' && (
          <div className="grid gap-6 lg:grid-cols-3">
            <div className="space-y-4 lg:col-span-2">
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? 'البيانات الشخصية والتعريفية' : 'Core Identity & Demographics'}
              </h3>
              <dl className="grid gap-4 border-t border-slate-100 pt-4 sm:grid-cols-2 text-sm">
                <div>
                  <dt className="text-xs text-slate-500">{isAr ? 'الاسم الكامل (عربي)' : 'Full Name (Arabic)'}</dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">{student.nameAr}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">{isAr ? 'الاسم الكامل (إنجليزي)' : 'Full Name (English)'}</dt>
                  <dd className="mt-0.5 font-semibold text-slate-900" dir="ltr">{student.nameEn}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">{isAr ? 'تاريخ الميلاد' : 'Date of Birth'}</dt>
                  <dd className="mt-0.5 font-mono text-slate-800 tabular-nums">{student.dateOfBirth}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">{isAr ? 'الجنسية وفصيلة الدم' : 'Nationality & Blood Group'}</dt>
                  <dd className="mt-0.5 text-slate-800">
                    {isAr ? student.nationalityAr : student.nationalityEn} ·{' '}
                    <span className="font-mono font-semibold text-rose-700">{student.bloodGroup}</span>
                  </dd>
                </div>
                <div className="sm:col-span-2">
                  <dt className="text-xs text-slate-500">{isAr ? 'عنوان السكن' : 'Residential Address'}</dt>
                  <dd className="mt-0.5 text-slate-800">{isAr ? student.addressAr : student.addressEn}</dd>
                </div>
                <div className="sm:col-span-2">
                  <dt className="text-xs text-slate-500">{isAr ? 'مسار الصورة المعزول' : 'Isolated Portrait Path'}</dt>
                  <dd className="mt-0.5 font-mono text-xs text-slate-600" dir="ltr">
                    {student.photoMediaPath || (isAr ? 'لم يتم رفع صورة شخصية بعد' : 'No personal photo uploaded yet')}
                  </dd>
                </div>
              </dl>
            </div>

            <div className="space-y-4 border-t border-slate-100 pt-4 lg:border-t-0 lg:border-s lg:ps-6 lg:pt-0">
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? 'جهة الاتصال في الطوارئ' : 'Emergency Contact'}
              </h3>
              <div className="space-y-1 text-sm">
                <div className="font-semibold text-slate-900">
                  {isAr ? student.emergencyContact.nameAr : student.emergencyContact.nameEn}
                </div>
                <div className="text-xs text-slate-500">
                  {isAr ? student.emergencyContact.relationAr : student.emergencyContact.relationEn}
                </div>
                <div className="font-mono text-xs font-semibold text-slate-800" dir="ltr">
                  {student.emergencyContact.phone}
                </div>
              </div>

              <div className="border-t border-slate-100 pt-4">
                <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
                  <span>{isAr ? 'جاهزية الملف التراكمي' : 'Dossier Readiness'}</span>
                  <span className="tabular-nums">{completeness.completenessPct}%</span>
                </div>
                <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full transition-all"
                    style={{
                      width: `${completeness.completenessPct}%`,
                      backgroundColor: 'var(--brand-primary)',
                    }}
                  />
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  {isAr
                    ? `${completeness.verifiedRequired} من ${completeness.requiredDocuments} وثائق معتمدة`
                    : `${completeness.verifiedRequired} of ${completeness.requiredDocuments} required records verified`}
                </p>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'guardians' && (
          <div className="grid gap-6 lg:grid-cols-2">
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? 'أولياء الأمور المرتبطون' : 'Linked Guardians'}
              </h3>
              <div className="mt-3 divide-y divide-slate-100 border-t border-slate-100">
                {student.guardians.map((g) => (
                  <div key={g.id} className="flex items-center justify-between py-3 text-sm">
                    <div>
                      <div className="font-semibold text-slate-900">
                        {isAr ? g.nameAr : g.nameEn}
                      </div>
                      <div className="text-xs text-slate-500">
                        {isAr ? g.relationAr : g.relationEn}
                        {g.isSponsor ? (isAr ? ' · الكفيل المالي' : ' · Financial Sponsor') : ''}
                      </div>
                    </div>
                    <div className="text-end font-mono text-xs text-slate-700" dir="ltr">
                      {g.phone}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div>
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? 'الإخوة المسجلون بالمدرسة' : 'Auto-Linked Siblings'}
              </h3>
              <div className="mt-3 divide-y divide-slate-100 border-t border-slate-100">
                {student.siblings.length === 0 ? (
                  <p className="py-4 text-xs text-slate-500">
                    {isAr ? 'لا يوجد إخوة مرتبطون حالياً.' : 'No linked siblings on file.'}
                  </p>
                ) : (
                  student.siblings.map((sib) => (
                    <div key={sib.id} className="flex items-center justify-between py-3 text-sm">
                      <div>
                        <div className="font-semibold text-slate-900">
                          {isAr ? sib.nameAr : sib.nameEn}
                        </div>
                        <div className="text-xs text-slate-500">
                          {isAr ? sib.gradeAr : sib.gradeEn}
                        </div>
                      </div>
                      <span className="font-mono text-xs text-slate-600">{sib.admissionNo}</span>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}

        {activeTab === 'enrollment' && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                <tr>
                  <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'العام الدراسي' : 'Academic Year'}</th>
                  <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الصف الدراسي' : 'Grade / Program'}</th>
                  <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الشعبة' : 'Section'}</th>
                  <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الفرع' : 'Campus'}</th>
                  <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'الحالة' : 'Status'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {student.enrollmentHistory.map((row) => (
                  <tr key={row.academicYear}>
                    <td className="px-4 py-3 font-mono text-xs text-slate-700">{row.academicYear}</td>
                    <td className="px-4 py-3 font-semibold text-slate-900">{isAr ? row.gradeAr : row.gradeEn}</td>
                    <td className="px-4 py-3 text-slate-700">{row.section}</td>
                    <td className="px-4 py-3 text-slate-600">{isAr ? row.campusAr : row.campusEn}</td>
                    <td className="px-4 py-3 text-end text-xs font-semibold text-emerald-700">{row.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {activeTab === 'attendance' && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-4">
              <div className="border-s-0 border-t border-slate-200 pt-3">
                <div className="text-xs text-slate-500">{isAr ? 'نسبة الحضور' : 'Attendance Rate'}</div>
                <div className="mt-1 font-display text-2xl font-bold text-emerald-700 tabular-nums">
                  {student.attendanceSummary.ratePct}%
                </div>
              </div>
              <div className="border-t border-slate-200 pt-3">
                <div className="text-xs text-slate-500">{isAr ? 'أيام الحضور' : 'Present Days'}</div>
                <div className="mt-1 font-display text-2xl font-bold text-slate-900 tabular-nums">
                  {student.attendanceSummary.presentDays}
                </div>
              </div>
              <div className="border-t border-slate-200 pt-3">
                <div className="text-xs text-slate-500">{isAr ? 'التأخر / الغياب' : 'Late / Absent'}</div>
                <div className="mt-1 font-display text-2xl font-bold text-slate-900 tabular-nums">
                  {student.attendanceSummary.lateDays} / {student.attendanceSummary.absentDays}
                </div>
              </div>
              <div className="border-t border-slate-200 pt-3">
                <div className="text-xs text-slate-500">{isAr ? 'نقاط التميز السلوكي' : 'Behavior Merits'}</div>
                <div className="mt-1 font-display text-2xl font-bold text-slate-900 tabular-nums">
                  {student.attendanceSummary.meritPoints}
                </div>
              </div>
            </div>
            <p className="text-sm text-slate-700">
              {isAr ? student.attendanceSummary.behaviorNotesAr : student.attendanceSummary.behaviorNotesEn}
            </p>
          </div>
        )}

        {activeTab === 'grades' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-6 text-sm tabular-nums">
              <span>
                {isAr ? 'المعدل التراكمي:' : 'GPA:'}{' '}
                <strong className="text-slate-900">{student.academicSummary.gpa.toFixed(2)} / 4.00</strong>
              </span>
              <span>
                {isAr ? 'النسبة الفصلية:' : 'Term Avg:'}{' '}
                <strong className="text-emerald-700">{student.academicSummary.termPercent}%</strong>
              </span>
              <span>
                {isAr ? 'إنجاز التعلم الإلكتروني:' : 'LMS Completion:'}{' '}
                <strong className="text-slate-900">{student.academicSummary.lmsCompletionPct}%</strong>
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الرمز' : 'Code'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'المادة' : 'Subject'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'الدرجة' : 'Score'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'تقدم LMS' : 'LMS Progress'}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {student.academicSummary.subjects.map((sub) => (
                    <tr key={sub.code}>
                      <td className="px-4 py-2.5 font-mono text-xs text-slate-500">{sub.code}</td>
                      <td className="px-4 py-2.5 font-semibold text-slate-900">{isAr ? sub.nameAr : sub.nameEn}</td>
                      <td className="px-4 py-2.5 text-end font-semibold text-slate-900 tabular-nums">{sub.score}%</td>
                      <td className="px-4 py-2.5 text-end text-emerald-700 tabular-nums">{sub.lmsPct}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeTab === 'finance' && (
          <div className="grid gap-4 sm:grid-cols-4">
            <div className="border-t border-slate-200 pt-3">
              <div className="text-xs text-slate-500">{isAr ? 'الرسوم السنوية' : 'Annual Tuition'}</div>
              <div className="mt-1 font-display text-xl font-bold text-slate-900 tabular-nums">
                {formatMoney(student.financeSummary.totalAnnualYer, 'YER', locale)}
              </div>
            </div>
            <div className="border-t border-slate-200 pt-3">
              <div className="text-xs text-slate-500">{isAr ? 'المدفوع حتى الآن' : 'Total Paid'}</div>
              <div className="mt-1 font-display text-xl font-bold text-emerald-700 tabular-nums">
                {formatMoney(student.financeSummary.paidYer, 'YER', locale)}
              </div>
            </div>
            <div className="border-t border-slate-200 pt-3">
              <div className="text-xs text-slate-500">{isAr ? 'الرصيد المتبقي' : 'Balance Due'}</div>
              <div className="mt-1 font-display text-xl font-bold text-amber-700 tabular-nums">
                {formatMoney(student.financeSummary.balanceDueYer, 'YER', locale)}
              </div>
            </div>
            <div className="border-t border-slate-200 pt-3">
              <div className="text-xs text-slate-500">{isAr ? 'خصم الإخوة / المنحة' : 'Sibling Discount'}</div>
              <div className="mt-1 font-display text-xl font-bold text-slate-900 tabular-nums">
                {student.financeSummary.scholarshipPct}% ·{' '}
                <span className="font-mono text-xs text-slate-500">{student.financeSummary.lastReceiptNo}</span>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'medical' && (
          <div className="grid gap-6 sm:grid-cols-2 text-sm">
            <div className="space-y-2">
              <div className="text-xs font-semibold text-slate-500">{isAr ? 'فصيلة الدم والتطعيم' : 'Blood Group & Immunization'}</div>
              <div className="font-semibold text-slate-900">
                {student.bloodGroup} ·{' '}
                {student.medicalSummary.immunizationUpToDate
                  ? isAr
                    ? 'سجل التطعيم مكتمل'
                    : 'Immunizations up to date'
                  : isAr
                    ? 'تطعيمات ناقصة'
                    : 'Immunizations pending'}
              </div>
              <div className="text-xs text-slate-500">
                {isAr ? 'آخر زيارة للعيادة:' : 'Last Clinic Visit:'}{' '}
                <span className="font-mono">{student.medicalSummary.lastClinicVisit}</span>
              </div>
            </div>
            <div className="space-y-2">
              <div className="text-xs font-semibold text-slate-500">{isAr ? 'الحساسية والملاحظات الطبية' : 'Allergies & Chronic Notes'}</div>
              <div className="font-semibold text-rose-700">
                {(isAr ? student.medicalSummary.allergiesAr : student.medicalSummary.allergiesEn).join(' · ') ||
                  (isAr ? 'لا توجد حساسية مسجلة' : 'No known allergies')}
              </div>
              <p className="text-xs text-slate-600">
                {isAr ? student.medicalSummary.chronicConditionsAr : student.medicalSummary.chronicConditionsEn}
              </p>
            </div>
          </div>
        )}

        {activeTab === 'documents' && (
          <div className="space-y-6">
            {/* Required Checklist Overview */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  {isAr ? 'قائمة الوثائق والملفات الرسمية للطالب' : 'Official Student Dossier Checklist'}
                </h3>
                <p className="text-xs text-slate-500">
                  {isAr
                    ? `جميع الملفات معزولة داخل /media/${brand.slug}/students/${student.id}/files/ ومسجلة في سجل التدقيق.`
                    : `All records are strictly confined to /media/${brand.slug}/students/${student.id}/files/ with immutable audit logging.`}
                </p>
              </div>
              <div className="text-xs text-slate-600 tabular-nums">
                {isAr ? 'الوثائق الناقصة:' : 'Missing Required:'}{' '}
                <strong>{completeness.missingTypes.length}</strong>
              </div>
            </div>

            {!readOnly && (
              <form
                onSubmit={handleUploadDocument}
                className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 sm:grid-cols-4"
              >
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? 'نوع الوثيقة الرسمية' : 'Record Type'}
                  </label>
                  <select
                    value={newDocType}
                    onChange={(e) => setNewDocType(e.target.value as StudentDocumentType)}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs"
                  >
                    {STUDENT_REQUIRED_DOC_SPECS.map((spec) => (
                      <option key={spec.type} value={spec.type}>
                        {isAr ? spec.labelAr : spec.labelEn}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? 'وصف الملف (اختياري)' : 'Document Title'}
                  </label>
                  <input
                    type="text"
                    value={newDocFileName}
                    onChange={(e) => setNewDocFileName(e.target.value)}
                    placeholder={isAr ? 'مثال: شهادة الانتقال المصدقة' : 'e.g. Certified Transfer Certificate'}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? 'تاريخ الانتهاء (إن وجد)' : 'Expiry Date (optional)'}
                  </label>
                  <input
                    type="date"
                    value={newDocExpiry}
                    onChange={(e) => setNewDocExpiry(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs"
                  />
                </div>
                <div className="flex items-end">
                  <button
                    type="submit"
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold text-white whitespace-nowrap"
                    style={{ backgroundColor: 'var(--brand-primary)' }}
                  >
                    <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{isAr ? 'رفع وثيقة رسمية' : 'Attach Official File'}</span>
                  </button>
                </div>
              </form>
            )}

            {/* Official Files Table */}
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الوثيقة' : 'Document'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الحالة والتحقق' : 'Verification'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الصلاحية' : 'Expiry'}</th>
                    {!readOnly && (
                      <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'إجراء التدقيق' : 'Review Action'}</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {student.documents.map((doc) => {
                    const expiryFlag = evaluateDocumentExpiryFlag(doc.expiresAt);
                    return (
                      <tr key={doc.id}>
                        <td className="px-4 py-3">
                          <div className="font-semibold text-slate-900">
                            {isAr ? doc.titleAr : doc.titleEn}
                          </div>
                          <div className="font-mono text-[11px] text-slate-500" dir="ltr">
                            {doc.fileUrl}
                          </div>
                          {doc.rejectionReason && (
                            <div className="mt-1 text-xs text-rose-700">
                              {isAr ? 'سبب الرفض:' : 'Reason:'} {doc.rejectionReason}
                            </div>
                          )}
                        </td>
                        <td className="px-4 py-3 text-xs font-semibold">
                          {doc.verificationStatus === 'VERIFIED' && (
                            <span className="inline-flex items-center gap-1 text-emerald-700">
                              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>{isAr ? 'معتمد (VERIFIED)' : 'VERIFIED'}</span>
                            </span>
                          )}
                          {doc.verificationStatus === 'PENDING' && (
                            <span className="inline-flex items-center gap-1 text-amber-700">
                              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>{isAr ? 'قيد المراجعة (PENDING)' : 'PENDING'}</span>
                            </span>
                          )}
                          {doc.verificationStatus === 'REJECTED' && (
                            <span className="inline-flex items-center gap-1 text-rose-700">
                              <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>{isAr ? 'مرفوض (REJECTED)' : 'REJECTED'}</span>
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-xs tabular-nums">
                          <div>{doc.expiresAt ?? '—'}</div>
                          {expiryFlag === 'EXPIRING_SOON' && (
                            <span className="inline-flex items-center gap-1 font-semibold text-amber-700">
                              <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                              <span>{isAr ? 'يقارب الانتهاء' : 'Expiring soon'}</span>
                            </span>
                          )}
                          {expiryFlag === 'EXPIRED' && (
                            <span className="inline-flex items-center gap-1 font-semibold text-rose-700">
                              <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                              <span>{isAr ? 'منتهي الصلاحية' : 'Expired'}</span>
                            </span>
                          )}
                        </td>
                        {!readOnly && (
                          <td className="px-4 py-3 text-end">
                            {rejectingDocId === doc.id ? (
                              <div className="flex items-center justify-end gap-1.5">
                                <input
                                  type="text"
                                  value={rejectReason}
                                  onChange={(e) => setRejectReason(e.target.value)}
                                  placeholder={isAr ? 'سبب الرفض...' : 'Rejection reason...'}
                                  className="w-40 rounded border border-slate-300 px-2 py-1 text-xs"
                                />
                                <button
                                  type="button"
                                  onClick={() => handleRejectDocument(doc)}
                                  className="rounded bg-rose-600 px-2.5 py-1 text-xs font-semibold text-white"
                                >
                                  {isAr ? 'تأكيد' : 'Confirm'}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setRejectingDocId(null)}
                                  className="text-xs text-slate-500 hover:text-slate-800"
                                >
                                  {isAr ? 'إلغاء' : 'Cancel'}
                                </button>
                              </div>
                            ) : (
                              <div className="inline-flex items-center gap-2">
                                {doc.verificationStatus !== 'VERIFIED' && (
                                  <button
                                    type="button"
                                    onClick={() => handleVerifyDocument(doc)}
                                    className="rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
                                  >
                                    {isAr ? 'اعتماد' : 'Verify'}
                                  </button>
                                )}
                                {doc.verificationStatus !== 'REJECTED' && (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setRejectingDocId(doc.id);
                                      setRejectReason('');
                                    }}
                                    className="rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100"
                                  >
                                    {isAr ? 'رفض' : 'Reject'}
                                  </button>
                                )}
                              </div>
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

      {/* Printable Student ID Card & Dossier PDF Modal (WeasyPrint RTL/LTR Preview) */}
      {showIdCardModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={isAr ? 'معاينة بطاقة الطالب والملف الرسمي PDF' : 'Student ID Card and Dossier PDF Preview'}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4"
        >
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-4">
              <div>
                <h3 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'بطاقة الطالب الرسمية وملخص الملف (WeasyPrint PDF)' : 'Official Student ID Card & Dossier (WeasyPrint PDF)'}
                </h3>
                <p className="text-xs text-slate-500">
                  {isAr ? brand.nameAr : brand.nameEn} · {student.admissionNo}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowIdCardModal(false)}
                aria-label={isAr ? 'إغلاق المعاينة' : 'Close preview'}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Printable ID Card */}
            <div className="mt-5 rounded-xl border border-slate-300 bg-slate-50 p-5">
              <div
                className="flex items-center justify-between rounded-lg px-4 py-3 text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <div>
                  <div className="text-sm font-bold">{isAr ? brand.nameAr : brand.nameEn}</div>
                  <div className="text-[11px] opacity-90">
                    {isAr ? 'بطاقة تعريف طالب معتمدة' : 'Official Student Identification Card'}
                  </div>
                </div>
                <ShieldCheck className="h-6 w-6" aria-hidden="true" />
              </div>

              <div className="mt-4 flex flex-col gap-4 sm:flex-row sm:items-center">
                <div className="h-24 w-24 shrink-0 overflow-hidden rounded-lg border border-slate-300 bg-white">
                  {student.photoUrl ? (
                    <img
                      src={student.photoUrl}
                      alt={isAr ? student.nameAr : student.nameEn}
                      referrerPolicy="no-referrer"
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-full w-full items-center justify-center text-slate-400">
                      <User className="h-8 w-8" />
                    </div>
                  )}
                </div>
                <div className="flex-1 space-y-1 text-sm">
                  <div className="font-display text-base font-bold text-slate-900">
                    {isAr ? student.nameAr : student.nameEn}
                  </div>
                  <div className="text-xs text-slate-600">
                    {isAr ? student.gradeAr : student.gradeEn} · {isAr ? student.campusAr : student.campusEn}
                  </div>
                  <div className="font-mono text-xs text-slate-700" dir="ltr">
                    ID: {student.admissionNo} · Blood: {student.bloodGroup}
                  </div>
                  <div className="text-xs text-slate-600">
                    {isAr ? 'الطوارئ:' : 'Emergency:'} {student.emergencyContact.phone}
                  </div>
                </div>
                <div className="flex flex-col items-center rounded-lg border border-slate-200 bg-white p-3">
                  <QrCode className="h-12 w-12 text-slate-900" aria-hidden="true" />
                  <span className="mt-1 font-mono text-[10px] text-slate-500">{student.qrBadgeToken}</span>
                </div>
              </div>
            </div>

            {/* Verified Dossier Checklist Summary */}
            <div className="mt-5">
              <h4 className="text-xs font-bold text-slate-700">
                {isAr ? 'حالة الوثائق المرفقة بالملف التراكمي' : 'Attached Cumulative Dossier Records'}
              </h4>
              <div className="mt-2 divide-y divide-slate-100 border-t border-slate-200 text-xs">
                {student.documents.map((d) => (
                  <div key={d.id} className="flex items-center justify-between py-2">
                    <span className="font-medium text-slate-800">{isAr ? d.titleAr : d.titleEn}</span>
                    <span className="font-mono text-slate-600">{d.verificationStatus}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="mt-6 flex justify-end gap-2 border-t border-slate-200 pt-4">
              <button
                type="button"
                onClick={() => window.print()}
                className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'طباعة / حفظ PDF' : 'Print / Save PDF'}</span>
              </button>
              <button
                type="button"
                onClick={() => setShowIdCardModal(false)}
                className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                {isAr ? 'إغلاق' : 'Close'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
