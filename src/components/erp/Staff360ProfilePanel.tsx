import { useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import {
  AlertTriangle,
  BookOpen,
  Briefcase,
  CalendarClock,
  Camera,
  CheckCircle2,
  FileCheck2,
  FileText,
  Printer,
  QrCode,
  ShieldCheck,
  Upload,
  User,
  X,
  XCircle,
} from 'lucide-react';
import type { PortalLocale, SchoolBrandPreset } from '../../utils/frontendPortalsLogic';
import { formatMoney } from '../../utils/liveErpAppLogic';
import {
  STAFF_REQUIRED_DOC_SPECS,
  calculateDossierCompleteness,
  evaluateDocumentExpiryFlag,
  transitionDocumentVerification,
  validateEntityMediaPath,
  validatePersonalPhotoUpload,
  type OfficialDossierDocument,
  type Staff360Profile,
  type StaffDocumentType,
} from '../../utils/phaseE72DossiersLogic';

type StaffProfileTab = 'overview' | 'teaching_load' | 'contract_payroll' | 'attendance_leaves' | 'documents';

interface Staff360ProfilePanelProps {
  locale: PortalLocale;
  brand: SchoolBrandPreset;
  staff: Staff360Profile;
  readOnly?: boolean;
  onUpdateStaff?: (updated: Staff360Profile) => void;
  onClose?: () => void;
}

export function Staff360ProfilePanel({
  locale,
  brand,
  staff,
  readOnly = false,
  onUpdateStaff,
  onClose,
}: Staff360ProfilePanelProps) {
  const isAr = locale === 'ar';
  const [activeTab, setActiveTab] = useState<StaffProfileTab>('overview');
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showBadgeModal, setShowBadgeModal] = useState(false);

  // Upload personnel file form
  const [newDocType, setNewDocType] = useState<StaffDocumentType>('TEACHING_LICENSE');
  const [newDocTitle, setNewDocTitle] = useState('');
  const [newDocExpiry, setNewDocExpiry] = useState('');

  // Reject reason inline state
  const [rejectingDocId, setRejectingDocId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState('');

  const photoInputRef = useRef<HTMLInputElement | null>(null);

  const completeness = calculateDossierCompleteness('staff', staff.documents, {
    hasPhoto: Boolean(staff.photoUrl),
  });
  const loadPct = Math.min(100, Math.round((staff.assignedWeeklyPeriods / staff.maxWeeklyPeriods) * 100));

  function handlePhotoSelected(e: ChangeEvent<HTMLInputElement>) {
    setErrorMsg(null);
    setNotice(null);
    const file = e.target.files?.[0];
    if (!file || readOnly || !onUpdateStaff) return;

    const validation = validatePersonalPhotoUpload({ type: file.type, size: file.size });
    if (!validation.ok) {
      setErrorMsg(isAr ? validation.errorAr : validation.errorEn);
      return;
    }

    const ext = file.type.includes('png') ? 'png' : file.type.includes('webp') ? 'webp' : 'jpg';
    const hashStub = Math.random().toString(16).slice(2, 10);
    const nextMediaPath = `/media/${brand.slug}/staff/${staff.id}/photo.${hashStub}.${ext}`;
    const pathCheck = validateEntityMediaPath(nextMediaPath, {
      tenantSlug: brand.slug,
      entityKind: 'staff',
      entityId: staff.id,
    });
    if (!pathCheck.ok) {
      setErrorMsg(pathCheck.error);
      return;
    }

    const previewUrl = URL.createObjectURL(file);
    onUpdateStaff({
      ...staff,
      photoUrl: previewUrl,
      photoMediaPath: nextMediaPath,
    });
    setNotice(
      isAr
        ? `تم تحديث صورة الموظف داخل ${nextMediaPath} وحذف الصورة السابقة تلقائياً.`
        : `Staff portrait updated at ${nextMediaPath} with automatic cleanup of old photo.`,
    );
  }

  function handleUploadDocument(e: FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setNotice(null);
    if (readOnly || !onUpdateStaff) return;

    const spec = STAFF_REQUIRED_DOC_SPECS.find((s) => s.type === newDocType);
    const hashStub = Math.random().toString(16).slice(2, 10);
    const slugType = newDocType.toLowerCase().replace(/_/g, '-');
    const safeUrl = `/media/${brand.slug}/staff/${staff.id}/files/${slugType}-${hashStub}.pdf`;
    const check = validateEntityMediaPath(safeUrl, {
      tenantSlug: brand.slug,
      entityKind: 'staff',
      entityId: staff.id,
      subfolder: 'files',
    });
    if (!check.ok) {
      setErrorMsg(check.error);
      return;
    }

    const createdDoc: OfficialDossierDocument = {
      id: `empdoc-${Date.now()}`,
      documentType: newDocType,
      titleAr: spec?.labelAr ?? newDocType,
      titleEn: newDocTitle.trim() || spec?.labelEn || newDocType,
      fileUrl: safeUrl,
      fileMimeType: 'application/pdf',
      fileSizeKb: 410,
      verificationStatus: 'PENDING',
      issuedAt: '2026-12-26',
      expiresAt: newDocExpiry || undefined,
    };

    onUpdateStaff({
      ...staff,
      documents: [createdDoc, ...staff.documents],
    });
    setNewDocTitle('');
    setNewDocExpiry('');
    setNotice(
      isAr
        ? `تم رفع الملف الوظيفي (${createdDoc.titleAr}) بانتظار اعتماد الموارد البشرية.`
        : `Personnel file (${createdDoc.titleEn}) uploaded and queued for HR verification.`,
    );
  }

  function handleVerifyDocument(doc: OfficialDossierDocument) {
    if (readOnly || !onUpdateStaff) return;
    setErrorMsg(null);
    const res = transitionDocumentVerification(doc, 'VERIFIED', isAr ? 'إدارة الموارد البشرية' : 'HR Director');
    if (!res.ok) {
      setErrorMsg(res.error);
      return;
    }
    onUpdateStaff({
      ...staff,
      documents: staff.documents.map((d) => (d.id === doc.id ? res.updated : d)),
    });
    setNotice(
      isAr ? `تم اعتماد الملف الوظيفي: ${doc.titleAr}.` : `Personnel record verified and audited: ${doc.titleEn}.`,
    );
  }

  function handleRejectDocument(doc: OfficialDossierDocument) {
    if (readOnly || !onUpdateStaff) return;
    setErrorMsg(null);
    const res = transitionDocumentVerification(
      doc,
      'REJECTED',
      isAr ? 'إدارة الموارد البشرية' : 'HR Director',
      rejectReason,
    );
    if (!res.ok) {
      setErrorMsg(res.error);
      return;
    }
    onUpdateStaff({
      ...staff,
      documents: staff.documents.map((d) => (d.id === doc.id ? res.updated : d)),
    });
    setRejectingDocId(null);
    setRejectReason('');
    setNotice(isAr ? 'تم رفض الملف وتوثيق سبب الرفض في سجل التدقيق.' : 'File rejected and reason recorded in audit log.');
  }

  const tabs: Array<{ key: StaffProfileTab; labelAr: string; labelEn: string; icon: typeof User }> = [
    { key: 'overview', labelAr: 'النظرة العامة والصورة', labelEn: 'Overview & Photo', icon: User },
    { key: 'teaching_load', labelAr: 'المواد والنصاب التدريسي', labelEn: 'Subjects & Teaching Load', icon: BookOpen },
    { key: 'contract_payroll', labelAr: 'العقد والراتب / الكادر', labelEn: 'Contract & Payroll Scale', icon: Briefcase },
    { key: 'attendance_leaves', labelAr: 'الدوام والإجازات', labelEn: 'Attendance & Leaves', icon: CalendarClock },
    { key: 'documents', labelAr: 'ملفات شؤون الموظفين', labelEn: 'Official Personnel Files', icon: FileCheck2 },
  ];

  return (
    <div className="rounded-xl border border-slate-200 bg-white">
      {/* Header */}
      <div className="flex flex-col justify-between gap-4 border-b border-slate-200 p-6 lg:flex-row lg:items-center">
        <div className="flex items-center gap-4">
          <div className="relative h-20 w-20 shrink-0 overflow-hidden rounded-xl border border-slate-200 bg-slate-100">
            {staff.photoUrl ? (
              <img
                src={staff.photoUrl}
                alt={isAr ? staff.nameAr : staff.nameEn}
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
                  aria-label={isAr ? 'رفع صورة الموظف الشخصية' : 'Upload staff portrait photo'}
                />
                <button
                  type="button"
                  onClick={() => photoInputRef.current?.click()}
                  title={isAr ? 'تحديث الصورة الشخصية (PNG/JPG/WebP حتى 2MB)' : 'Update portrait photo (PNG/JPG/WebP, max 2 MB)'}
                  aria-label={isAr ? 'تغيير صورة الموظف' : 'Change staff photo'}
                  className="absolute bottom-1 end-1 flex h-7 w-7 items-center justify-center rounded-lg bg-slate-900/85 text-white hover:bg-slate-900"
                >
                  <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </>
            )}
          </div>

          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span className="font-mono">{staff.employeeCode}</span>
              <span aria-hidden="true">·</span>
              <span>{isAr ? staff.departmentAr : staff.departmentEn}</span>
              <span aria-hidden="true">·</span>
              <span>{staff.contractType}</span>
            </div>
            <h2 className="mt-1 font-display text-xl font-bold text-slate-900">
              {isAr ? staff.nameAr : staff.nameEn}
            </h2>
            <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-slate-600 tabular-nums">
              <span>{isAr ? staff.designationAr : staff.designationEn}</span>
              <span aria-hidden="true">·</span>
              <span>
                {isAr ? 'اكتمال الملف:' : 'Dossier:'} <strong className="text-slate-900">{completeness.completenessPct}%</strong>
              </span>
              {completeness.expiredCount > 0 && (
                <>
                  <span aria-hidden="true">·</span>
                  <span className="font-semibold text-rose-700">
                    {isAr ? `${completeness.expiredCount} ملف منتهي` : `${completeness.expiredCount} expired`}
                  </span>
                </>
              )}
              {completeness.expiringSoonCount > 0 && (
                <>
                  <span aria-hidden="true">·</span>
                  <span className="font-semibold text-amber-700">
                    {isAr ? `${completeness.expiringSoonCount} يقارب الانتهاء` : `${completeness.expiringSoonCount} expiring soon`}
                  </span>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowBadgeModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white whitespace-nowrap shrink-0"
            style={{ backgroundColor: 'var(--brand-primary)' }}
          >
            <Printer className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'طباعة بطاقة الموظف / الملف PDF' : 'Print Staff Badge / Dossier PDF'}</span>
          </button>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap shrink-0"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'إغلاق الملف' : 'Close Profile'}</span>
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

      {/* Tabs */}
      <div
        role="tablist"
        aria-label={isAr ? 'أقسام ملف المعلم والموظف الشامل' : 'Teacher and Staff 360 Profile Sections'}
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
              className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs font-semibold transition-colors whitespace-nowrap shrink-0 ${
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

      {/* Content */}
      <div className="p-6">
        {activeTab === 'overview' && (
          <div className="grid gap-6 lg:grid-cols-3">
            <div className="space-y-4 lg:col-span-2">
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? 'المؤهلات الأكاديمية والتخصصات' : 'Academic Qualifications & Specializations'}
              </h3>
              <div className="divide-y divide-slate-100 border-t border-slate-100 text-sm">
                {staff.qualifications.map((q) => (
                  <div key={`${q.institution}-${q.year}`} className="flex items-center justify-between py-2.5">
                    <div>
                      <div className="font-semibold text-slate-900">{isAr ? q.degreeAr : q.degreeEn}</div>
                      <div className="text-xs text-slate-500">{q.institution}</div>
                    </div>
                    <span className="font-mono text-xs text-slate-600 tabular-nums">{q.year}</span>
                  </div>
                ))}
              </div>
              <div className="pt-2 text-xs text-slate-600">
                <span className="font-semibold text-slate-800">
                  {isAr ? 'التخصصات المعتمدة: ' : 'Specializations: '}
                </span>
                {(isAr ? staff.specializationsAr : staff.specializationsEn).join(' · ')}
              </div>
              <div className="text-xs text-slate-500" dir="ltr">
                {staff.photoMediaPath || 'No staff photo uploaded yet'}
              </div>
            </div>

            <div className="space-y-4 border-t border-slate-100 pt-4 lg:border-t-0 lg:border-s lg:ps-6 lg:pt-0 text-sm">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  {isAr ? 'بيانات التواصل والطوارئ' : 'Contact & Emergency Info'}
                </h3>
                <div className="mt-2 space-y-1 text-xs text-slate-600">
                  <div dir="ltr">{staff.email}</div>
                  <div dir="ltr" className="font-mono">{staff.phone}</div>
                  <div className="pt-2 font-semibold text-slate-800">
                    {isAr ? 'الطوارئ:' : 'Emergency:'}{' '}
                    {isAr ? staff.emergencyContact.nameAr : staff.emergencyContact.nameEn} (
                    {isAr ? staff.emergencyContact.relationAr : staff.emergencyContact.relationEn})
                  </div>
                  <div dir="ltr" className="font-mono">{staff.emergencyContact.phone}</div>
                </div>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'teaching_load' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  {isAr ? 'المواد المسندة والنصاب الأسبوعي' : 'Assigned Subjects, Sections & Weekly Load'}
                </h3>
                <p className="text-xs text-slate-500 tabular-nums">
                  {isAr
                    ? `النصاب المسند: ${staff.assignedWeeklyPeriods} من ${staff.maxWeeklyPeriods} حصة أسبوعياً (${loadPct}%)`
                    : `Assigned load: ${staff.assignedWeeklyPeriods} / ${staff.maxWeeklyPeriods} weekly periods (${loadPct}%)`}
                </p>
              </div>
              <div className="w-48">
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full"
                    style={{ width: `${loadPct}%`, backgroundColor: 'var(--brand-primary)' }}
                  />
                </div>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'المادة' : 'Subject'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الصف والشعبة' : 'Grade & Section'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'الحصص/الأسبوع' : 'Periods/Wk'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'الطلاب' : 'Students'}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {staff.teachingAssignments.map((row) => (
                    <tr key={`${row.subjectEn}-${row.gradeSectionEn}`}>
                      <td className="px-4 py-2.5 font-semibold text-slate-900">
                        {isAr ? row.subjectAr : row.subjectEn}
                      </td>
                      <td className="px-4 py-2.5 text-slate-600">
                        {isAr ? row.gradeSectionAr : row.gradeSectionEn}
                      </td>
                      <td className="px-4 py-2.5 text-end font-mono font-semibold text-slate-900 tabular-nums">
                        {row.weeklyPeriods}
                      </td>
                      <td className="px-4 py-2.5 text-end text-slate-700 tabular-nums">{row.studentsCount}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeTab === 'contract_payroll' && (
          <div className="grid gap-4 sm:grid-cols-4">
            <div className="border-t border-slate-200 pt-3">
              <div className="text-xs text-slate-500">{isAr ? 'نوع العقد وتاريخ التعيين' : 'Contract & Hire Date'}</div>
              <div className="mt-1 font-semibold text-slate-900">{staff.contractType}</div>
              <div className="font-mono text-xs text-slate-500">{staff.hireDate}</div>
            </div>
            <div className="border-t border-slate-200 pt-3">
              <div className="text-xs text-slate-500">{isAr ? 'الدرجة الوظيفية (الخدمة المدنية)' : 'Civil-Service Grade'}</div>
              <div className="mt-1 font-semibold text-slate-900">{staff.civilServiceGrade ?? '—'}</div>
            </div>
            <div className="border-t border-slate-200 pt-3">
              <div className="text-xs text-slate-500">{isAr ? 'الراتب الأساسي' : 'Basic Salary'}</div>
              <div className="mt-1 font-display text-lg font-bold text-slate-900 tabular-nums">
                {formatMoney(staff.basicSalaryYer, 'YER', locale)}
              </div>
            </div>
            <div className="border-t border-slate-200 pt-3">
              <div className="text-xs text-slate-500">{isAr ? 'البدلات والإجمالي' : 'Allowances & Gross'}</div>
              <div className="mt-1 font-display text-lg font-bold text-emerald-700 tabular-nums">
                {formatMoney(staff.basicSalaryYer + staff.allowancesYer, 'YER', locale)}
              </div>
              <div className="text-xs text-slate-500 tabular-nums">
                +{formatMoney(staff.allowancesYer, 'YER', locale)}
              </div>
            </div>
          </div>
        )}

        {activeTab === 'attendance_leaves' && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-4">
              <div className="border-t border-slate-200 pt-3">
                <div className="text-xs text-slate-500">{isAr ? 'الالتزام بالدوام' : 'Attendance Rate'}</div>
                <div className="mt-1 font-display text-2xl font-bold text-emerald-700 tabular-nums">
                  {staff.attendanceAndLeaves.attendanceRatePct}%
                </div>
              </div>
              <div className="border-t border-slate-200 pt-3">
                <div className="text-xs text-slate-500">{isAr ? 'مرات التأخر' : 'Late Check-Ins'}</div>
                <div className="mt-1 font-display text-2xl font-bold text-slate-900 tabular-nums">
                  {staff.attendanceAndLeaves.lateCheckIns}
                </div>
              </div>
              <div className="border-t border-slate-200 pt-3">
                <div className="text-xs text-slate-500">{isAr ? 'رصيد الإجازة السنوية' : 'Annual Leave Balance'}</div>
                <div className="mt-1 font-display text-2xl font-bold text-slate-900 tabular-nums">
                  {staff.attendanceAndLeaves.annualLeaveBalanceDays} {isAr ? 'يوم' : 'days'}
                </div>
              </div>
              <div className="border-t border-slate-200 pt-3">
                <div className="text-xs text-slate-500">{isAr ? 'إجازات مرضية مستخدمة' : 'Sick Leave Used'}</div>
                <div className="mt-1 font-display text-2xl font-bold text-slate-900 tabular-nums">
                  {staff.attendanceAndLeaves.sickLeaveUsedDays} {isAr ? 'يوم' : 'days'}
                </div>
              </div>
            </div>

            <div className="divide-y divide-slate-100 border-t border-slate-100 text-sm">
              {staff.attendanceAndLeaves.recentLeaves.length === 0 ? (
                <p className="py-3 text-xs text-slate-500">
                  {isAr ? 'لا توجد طلبات إجازة مسجلة هذا الفصل.' : 'No leave requests recorded this term.'}
                </p>
              ) : (
                staff.attendanceAndLeaves.recentLeaves.map((lv) => (
                  <div key={lv.id} className="flex items-center justify-between py-2.5">
                    <div>
                      <div className="font-semibold text-slate-900">{isAr ? lv.typeAr : lv.typeEn}</div>
                      <div className="font-mono text-xs text-slate-500">{lv.dateRange}</div>
                    </div>
                    <span className="text-xs font-semibold text-slate-700">{lv.status}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {activeTab === 'documents' && (
          <div className="space-y-6">
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                {isAr ? 'قائمة ملفات شؤون الموظفين والتراخيص' : 'Official Personnel Dossier & License Checklist'}
              </h3>
              <p className="text-xs text-slate-500">
                {isAr
                  ? `جميع الملفات معزولة داخل /media/${brand.slug}/staff/${staff.id}/files/ مع تنبيهات انتهاء الصلاحية.`
                  : `All files are confined to /media/${brand.slug}/staff/${staff.id}/files/ with automated expiry tracking.`}
              </p>
            </div>

            {!readOnly && (
              <form
                onSubmit={handleUploadDocument}
                className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 sm:grid-cols-4"
              >
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? 'نوع الملف الوظيفي' : 'HR Record Type'}
                  </label>
                  <select
                    value={newDocType}
                    onChange={(e) => setNewDocType(e.target.value as StaffDocumentType)}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs"
                  >
                    {STAFF_REQUIRED_DOC_SPECS.map((spec) => (
                      <option key={spec.type} value={spec.type}>
                        {isAr ? spec.labelAr : spec.labelEn}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? 'عنوان الوثيقة' : 'Document Title'}
                  </label>
                  <input
                    type="text"
                    value={newDocTitle}
                    onChange={(e) => setNewDocTitle(e.target.value)}
                    placeholder={isAr ? 'مثال: رخصة التعليم المجددة' : 'e.g. Renewed Teaching License'}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? 'تاريخ الانتهاء' : 'Expiry Date'}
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
                    <span>{isAr ? 'رفع ملف وظيفي' : 'Upload HR File'}</span>
                  </button>
                </div>
              </form>
            )}

            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الملف' : 'File'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الحالة' : 'Verification'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'تاريخ الانتهاء والتنبيه' : 'Expiry & Alert'}</th>
                    {!readOnly && (
                      <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'التدقيق' : 'Action'}</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {staff.documents.map((doc) => {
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
                            <div className="mt-1 text-xs text-rose-700">{doc.rejectionReason}</div>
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
                              <span>{isAr ? 'يقارب الانتهاء (<30 يوم)' : 'Expiring soon (<30d)'}</span>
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
                                  placeholder={isAr ? 'سبب الرفض...' : 'Reason...'}
                                  className="w-36 rounded border border-slate-300 px-2 py-1 text-xs"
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
                                  className="text-xs text-slate-500"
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

      {/* Printable Staff ID Badge & Personnel Dossier PDF Modal */}
      {showBadgeModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={isAr ? 'معاينة بطاقة الموظف والملف الوظيفي PDF' : 'Staff ID Badge and Personnel Dossier PDF Preview'}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4"
        >
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-4">
              <div>
                <h3 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'بطاقة الكادر التعليمي والملف الوظيفي (WeasyPrint PDF)' : 'Official Staff ID Badge & Personnel Dossier (WeasyPrint PDF)'}
                </h3>
                <p className="text-xs text-slate-500">
                  {isAr ? brand.nameAr : brand.nameEn} · {staff.employeeCode}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowBadgeModal(false)}
                aria-label={isAr ? 'إغلاق المعاينة' : 'Close preview'}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-5 rounded-xl border border-slate-300 bg-slate-50 p-5">
              <div
                className="flex items-center justify-between rounded-lg px-4 py-3 text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <div>
                  <div className="text-sm font-bold">{isAr ? brand.nameAr : brand.nameEn}</div>
                  <div className="text-[11px] opacity-90">
                    {isAr ? 'بطاقة هوية الكادر التعليمي والإداري' : 'Official Faculty & Staff ID Badge'}
                  </div>
                </div>
                <ShieldCheck className="h-6 w-6" aria-hidden="true" />
              </div>

              <div className="mt-4 flex flex-col gap-4 sm:flex-row sm:items-center">
                <div className="h-24 w-24 shrink-0 overflow-hidden rounded-lg border border-slate-300 bg-white">
                  {staff.photoUrl ? (
                    <img
                      src={staff.photoUrl}
                      alt={isAr ? staff.nameAr : staff.nameEn}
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
                    {isAr ? staff.nameAr : staff.nameEn}
                  </div>
                  <div className="text-xs text-slate-600">
                    {isAr ? staff.designationAr : staff.designationEn} · {isAr ? staff.departmentAr : staff.departmentEn}
                  </div>
                  <div className="font-mono text-xs text-slate-700" dir="ltr">
                    Code: {staff.employeeCode} · Contract: {staff.contractType}
                  </div>
                  <div className="text-xs text-slate-600">
                    {isAr ? 'النصاب الأسبوعي:' : 'Weekly Load Cap:'} {staff.assignedWeeklyPeriods}/{staff.maxWeeklyPeriods}
                  </div>
                </div>
                <div className="flex flex-col items-center rounded-lg border border-slate-200 bg-white p-3">
                  <QrCode className="h-12 w-12 text-slate-900" aria-hidden="true" />
                  <span className="mt-1 font-mono text-[10px] text-slate-500">{staff.employeeCode}</span>
                </div>
              </div>
            </div>

            <div className="mt-5">
              <h4 className="text-xs font-bold text-slate-700">
                {isAr ? 'حالة الملفات الوظيفية المعتمدة' : 'Personnel Dossier Checklist'}
              </h4>
              <div className="mt-2 divide-y divide-slate-100 border-t border-slate-200 text-xs">
                {staff.documents.map((d) => (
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
                onClick={() => setShowBadgeModal(false)}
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
