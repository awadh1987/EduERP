import { useMemo, useState } from 'react';
import {
  INITIAL_CAMPUSES,
  INITIAL_PROGRAMS,
} from '../data/phase1Artifacts';
import {
  approveApplicationWorkflow,
  evaluateTransferRequest,
  validatePublicAdmissionForm,
  type AdmissionApplicationRecord,
  type GuardianRecord,
  type PublicAdmissionInput,
  type StudentRecord,
  type TransferRecord,
} from '../utils/authSisLogic';

interface SisAdmissionsViewProps {
  applications: AdmissionApplicationRecord[];
  students: StudentRecord[];
  guardians: GuardianRecord[];
  transfers: TransferRecord[];
  onSubmitApplication: (app: AdmissionApplicationRecord) => void;
  onReviewApplication: (id: string, status: AdmissionApplicationRecord['status']) => void;
  onApproveApplication: (result: {
    updatedApplication: AdmissionApplicationRecord;
    newStudent: StudentRecord;
    guardian: GuardianRecord;
    guardianReused: boolean;
  }) => void;
  onIssueTransfer: (transfer: TransferRecord, updatedStudent: StudentRecord) => void;
  onOpenFile: (fileId: string) => void;
}

type SisTab = 'queue' | 'public-form' | 'directory' | 'transfers';

const INITIAL_FORM: PublicAdmissionInput = {
  campusId: 'cmp-main',
  programGradeId: 'pg-g4-main',
  studentNameEn: '',
  studentNameAr: '',
  dateOfBirth: '',
  gender: 'MALE',
  guardianNameEn: '',
  guardianNameAr: '',
  guardianPhone: '',
  guardianRelationship: 'FATHER',
  publicZoningCode: '',
};

const STATUS_STYLE: Record<string, string> = {
  INQUIRY: 'text-slate-600',
  APPLIED: 'text-[#1E3A8A]',
  DOC_REVIEW: 'text-amber-700',
  EXAM: 'text-amber-700',
  ACCEPTED: 'text-emerald-700',
  ENROLLED: 'text-emerald-700',
  REJECTED: 'text-rose-700',
  ACTIVE: 'text-emerald-700',
  TRANSFERRED: 'text-amber-700',
};

export function SisAdmissionsView({
  applications,
  students,
  guardians,
  transfers,
  onSubmitApplication,
  onReviewApplication,
  onApproveApplication,
  onIssueTransfer,
  onOpenFile,
}: SisAdmissionsViewProps) {
  const [activeTab, setActiveTab] = useState<SisTab>('queue');
  const [campusFilter, setCampusFilter] = useState<string>('ALL');
  const [directorySearch, setDirectorySearch] = useState<string>('');
  const [feedbackBanner, setFeedbackBanner] = useState<string | null>(null);

  // Public admission form state
  const [form, setForm] = useState<PublicAdmissionInput>(INITIAL_FORM);
  const [formErrors, setFormErrors] = useState<Record<string, string>>({});

  // Transfer certificate form state
  const [transferStudentId, setTransferStudentId] = useState<string>(students[0]?.id ?? '');
  const [transferType, setTransferType] = useState<'EXTERNAL_TC' | 'INTERNAL_CAMPUS'>('EXTERNAL_TC');
  const [destinationSchool, setDestinationSchool] = useState<string>('');
  const [toCampusId, setToCampusId] = useState<string>('cmp-north');
  const [transferReason, setTransferReason] = useState<string>('');
  const [overrideClearances, setOverrideClearances] = useState<boolean>(false);
  const [transferError, setTransferError] = useState<string | null>(null);

  const availablePrograms = useMemo(
    () => INITIAL_PROGRAMS.filter((p) => p.campusId === form.campusId),
    [form.campusId],
  );

  const filteredStudents = useMemo(() => {
    const q = directorySearch.trim().toLowerCase();
    return students.filter((s) => {
      if (campusFilter !== 'ALL' && s.campusId !== campusFilter) return false;
      if (!q) return true;
      return (
        s.admissionNo.toLowerCase().includes(q) ||
        s.fullNameEn.toLowerCase().includes(q) ||
        s.fullNameAr.includes(q) ||
        s.guardianPhone.includes(q)
      );
    });
  }, [students, campusFilter, directorySearch]);

  const activeTransferStudents = useMemo(
    () => students.filter((s) => s.status === 'ACTIVE'),
    [students],
  );

  function handleCampusChange(nextCampusId: string) {
    const firstProgram = INITIAL_PROGRAMS.find((p) => p.campusId === nextCampusId);
    setForm((prev) => ({
      ...prev,
      campusId: nextCampusId,
      programGradeId: firstProgram?.id ?? '',
    }));
  }

  function handlePublicSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errors = validatePublicAdmissionForm(form);
    setFormErrors(errors);
    if (Object.keys(errors).length > 0) return;

    const campus = INITIAL_CAMPUSES.find((c) => c.id === form.campusId)!;
    const program = INITIAL_PROGRAMS.find((p) => p.id === form.programGradeId)!;
    const seq = String(applications.length + 103).padStart(4, '0');
    const newApp: AdmissionApplicationRecord = {
      id: `app-${Date.now()}`,
      applicationNo: `APP-2026-P${seq}`,
      campusId: campus.id,
      campusCode: campus.code,
      campusNameEn: campus.nameEn,
      academicYearCode: '2026-2027',
      programGradeId: program.id,
      programNameEn: program.nameEn,
      studentNameEn: form.studentNameEn.trim(),
      studentNameAr: form.studentNameAr.trim(),
      dateOfBirth: form.dateOfBirth.trim(),
      gender: form.gender,
      guardianNameEn: form.guardianNameEn.trim(),
      guardianNameAr: form.guardianNameAr.trim(),
      guardianPhone: form.guardianPhone.trim(),
      guardianRelationship: form.guardianRelationship,
      publicZoningCode: form.publicZoningCode.trim() || null,
      status: 'APPLIED',
      submittedAt: '2026-12-24',
    };

    onSubmitApplication(newApp);
    setForm(INITIAL_FORM);
    setFormErrors({});
    setFeedbackBanner(
      `Public application ${newApp.applicationNo} submitted for ${newApp.studentNameEn} (${campus.code}).`,
    );
    setActiveTab('queue');
  }

  function handleApprove(app: AdmissionApplicationRecord) {
    const result = approveApplicationWorkflow({
      application: app,
      existingStudents: students,
      existingGuardians: guardians,
    });
    onApproveApplication(result);
    setFeedbackBanner(
      `Approved ${app.applicationNo}: created ${result.newStudent.admissionNo}, ${
        result.guardianReused ? 'linked existing sibling guardian' : 'created guardian'
      }, and enrolled in ${result.newStudent.campusCode}.`,
    );
  }

  function handleTransferSubmit(e: React.FormEvent) {
    e.preventDefault();
    setTransferError(null);
    const targetStudent = students.find((s) => s.id === transferStudentId);
    if (!targetStudent) {
      setTransferError('Select an active student to transfer.');
      return;
    }

    const targetCampus = INITIAL_CAMPUSES.find((c) => c.id === toCampusId) ?? null;
    const outcome = evaluateTransferRequest({
      student: targetStudent,
      transferType,
      destinationSchoolName: destinationSchool,
      toCampus: targetCampus,
      reason: transferReason,
      overrideClearances,
      existingTransfersCount: transfers.length,
    });

    if (!outcome.ok) {
      setTransferError(outcome.error);
      return;
    }

    onIssueTransfer(outcome.transfer, outcome.updatedStudent);
    setDestinationSchool('');
    setTransferReason('');
    setOverrideClearances(false);
    setFeedbackBanner(
      `Issued ${outcome.transfer.certificateNo} (${outcome.transfer.transferType}) for ${outcome.transfer.studentNameEn}.`,
    );
  }

  return (
    <div className="space-y-6">
      {/* KPI Summary Strip */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-lg border border-slate-200 bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Pending Admissions</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900 tabular-nums">
            {applications.filter((a) => a.status !== 'ENROLLED' && a.status !== 'REJECTED').length}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Active Enrolled Students</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900 tabular-nums">
            {students.filter((s) => s.status === 'ACTIVE').length}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Linked Guardians</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900 tabular-nums">
            {guardians.length}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Transfer Certificates</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900 tabular-nums">
            {transfers.length}
          </div>
        </div>
      </div>

      {/* Sub-navigation Tabs + Source link */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="SIS workflow tabs"
          className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-200/70 p-1"
        >
          {(
            [
              { key: 'queue', label: `Registrar Queue (${applications.length})` },
              { key: 'public-form', label: 'Public Admission Form' },
              { key: 'directory', label: `Student Directory (${students.length})` },
              { key: 'transfers', label: `Transfer Certificates (${transfers.length})` },
            ] as const
          ).map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.key}
              onClick={() => setActiveTab(tab.key)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap transition-colors ${
                activeTab === tab.key
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={() => onOpenFile('router-sis')}
          className="rounded-lg border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap hover:bg-slate-50"
        >
          Inspect sis/router.py
        </button>
      </div>

      {feedbackBanner && (
        <div
          role="status"
          className="flex items-center justify-between gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900"
        >
          <span>{feedbackBanner}</span>
          <button
            type="button"
            onClick={() => setFeedbackBanner(null)}
            className="font-medium text-emerald-800 hover:underline shrink-0"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Tab 1: Registrar Review & Approval Queue */}
      {activeTab === 'queue' && (
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
          <div className="border-b border-slate-200 px-5 py-4">
            <h2 className="text-base font-semibold text-slate-900">
              Registrar Admissions Queue
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Approving an application atomically generates <code className="font-mono">admission_no</code>,
              creates the student record, deduplicates the guardian, and creates the enrollment.
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50/70 text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-5 py-3">Application</th>
                  <th className="px-4 py-3">Applicant</th>
                  <th className="px-4 py-3">Campus &amp; Grade</th>
                  <th className="px-4 py-3">Guardian</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {applications.map((app) => (
                  <tr key={app.id} className="hover:bg-slate-50/80">
                    <td className="px-5 py-3.5 font-mono text-xs text-slate-900">
                      <div className="font-semibold">{app.applicationNo}</div>
                      <div className="text-slate-500">{app.submittedAt}</div>
                    </td>
                    <td className="px-4 py-3.5 text-xs">
                      <div className="font-medium text-slate-900">{app.studentNameEn}</div>
                      <div className="text-slate-500">{app.studentNameAr}</div>
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      <div className="font-medium text-slate-800">{app.campusCode}</div>
                      <div>{app.programNameEn}</div>
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      <div>{app.guardianNameEn}</div>
                      <div className="font-mono text-[11px] text-slate-500">{app.guardianPhone}</div>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs font-semibold">
                      <span className={STATUS_STYLE[app.status] ?? 'text-slate-700'}>
                        {app.status}
                      </span>
                    </td>
                    <td className="px-5 py-3.5 text-right text-xs">
                      {app.status !== 'ENROLLED' && app.status !== 'REJECTED' ? (
                        <div className="inline-flex items-center gap-2">
                          {app.status === 'APPLIED' && (
                            <button
                              type="button"
                              aria-label={`Mark ${app.applicationNo} for doc review`}
                              onClick={() => onReviewApplication(app.id, 'DOC_REVIEW')}
                              className="rounded-md border border-slate-200 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
                            >
                              Doc Review
                            </button>
                          )}
                          <button
                            type="button"
                            aria-label={`Approve and enroll ${app.applicationNo}`}
                            onClick={() => handleApprove(app)}
                            className="rounded-md bg-[#1E3A8A] px-2.5 py-1 font-medium text-white hover:bg-[#1E3A8A]/90"
                          >
                            Approve &amp; Enroll
                          </button>
                        </div>
                      ) : (
                        <span className="text-slate-400">Completed</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 2: Public Online Admission Application Form */}
      {activeTab === 'public-form' && (
        <form
          onSubmit={handlePublicSubmit}
          noValidate
          className="rounded-lg border border-slate-200 bg-white p-6 space-y-5"
        >
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Public Online Admission Application
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Mirrors <code className="font-mono">POST /api/v1/public/admissions</code> with strict
              campus/grade binding and bilingual guardian fields.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="adm-campus" className="block text-xs font-medium text-slate-700">
                Target Campus
              </label>
              <select
                id="adm-campus"
                value={form.campusId}
                onChange={(e) => handleCampusChange(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              >
                {INITIAL_CAMPUSES.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.code} — {c.nameEn}
                  </option>
                ))}
              </select>
              {formErrors.campusId && (
                <p className="mt-1 text-xs text-rose-600">{formErrors.campusId}</p>
              )}
            </div>

            <div>
              <label htmlFor="adm-program" className="block text-xs font-medium text-slate-700">
                Grade / Academic Program
              </label>
              <select
                id="adm-program"
                value={form.programGradeId}
                onChange={(e) => setForm({ ...form, programGradeId: e.target.value })}
                className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              >
                {availablePrograms.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.nameEn}
                  </option>
                ))}
              </select>
              {formErrors.programGradeId && (
                <p className="mt-1 text-xs text-rose-600">{formErrors.programGradeId}</p>
              )}
            </div>

            <div>
              <label htmlFor="adm-name-en" className="block text-xs font-medium text-slate-700">
                Student Full Name (English)
              </label>
              <input
                id="adm-name-en"
                type="text"
                value={form.studentNameEn}
                onChange={(e) => setForm({ ...form, studentNameEn: e.target.value })}
                placeholder="e.g. Zaid Hassan Al-Qadhi"
                className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
              {formErrors.studentNameEn && (
                <p className="mt-1 text-xs text-rose-600">{formErrors.studentNameEn}</p>
              )}
            </div>

            <div>
              <label htmlFor="adm-name-ar" className="block text-xs font-medium text-slate-700">
                Student Full Name (Arabic)
              </label>
              <input
                id="adm-name-ar"
                type="text"
                dir="rtl"
                value={form.studentNameAr}
                onChange={(e) => setForm({ ...form, studentNameAr: e.target.value })}
                placeholder="مثال: زيد حسن القاضي"
                className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
              {formErrors.studentNameAr && (
                <p className="mt-1 text-xs text-rose-600">{formErrors.studentNameAr}</p>
              )}
            </div>

            <div>
              <label htmlFor="adm-dob" className="block text-xs font-medium text-slate-700">
                Date of Birth
              </label>
              <input
                id="adm-dob"
                type="date"
                value={form.dateOfBirth}
                onChange={(e) => setForm({ ...form, dateOfBirth: e.target.value })}
                className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
              {formErrors.dateOfBirth && (
                <p className="mt-1 text-xs text-rose-600">{formErrors.dateOfBirth}</p>
              )}
            </div>

            <div>
              <label htmlFor="adm-gender" className="block text-xs font-medium text-slate-700">
                Gender
              </label>
              <select
                id="adm-gender"
                value={form.gender}
                onChange={(e) => setForm({ ...form, gender: e.target.value as 'MALE' | 'FEMALE' })}
                className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              >
                <option value="MALE">Male</option>
                <option value="FEMALE">Female</option>
              </select>
            </div>

            <div>
              <label htmlFor="adm-g-en" className="block text-xs font-medium text-slate-700">
                Guardian Full Name (English)
              </label>
              <input
                id="adm-g-en"
                type="text"
                value={form.guardianNameEn}
                onChange={(e) => setForm({ ...form, guardianNameEn: e.target.value })}
                placeholder="e.g. Hassan Al-Qadhi"
                className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
              {formErrors.guardianNameEn && (
                <p className="mt-1 text-xs text-rose-600">{formErrors.guardianNameEn}</p>
              )}
            </div>

            <div>
              <label htmlFor="adm-g-ar" className="block text-xs font-medium text-slate-700">
                Guardian Full Name (Arabic)
              </label>
              <input
                id="adm-g-ar"
                type="text"
                dir="rtl"
                value={form.guardianNameAr}
                onChange={(e) => setForm({ ...form, guardianNameAr: e.target.value })}
                placeholder="مثال: حسن القاضي"
                className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
              {formErrors.guardianNameAr && (
                <p className="mt-1 text-xs text-rose-600">{formErrors.guardianNameAr}</p>
              )}
            </div>

            <div>
              <label htmlFor="adm-g-phone" className="block text-xs font-medium text-slate-700">
                Guardian Primary Phone / WhatsApp
              </label>
              <input
                id="adm-g-phone"
                type="text"
                value={form.guardianPhone}
                onChange={(e) => setForm({ ...form, guardianPhone: e.target.value })}
                placeholder="+967771234567"
                className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
              {formErrors.guardianPhone && (
                <p className="mt-1 text-xs text-rose-600">{formErrors.guardianPhone}</p>
              )}
            </div>

            <div>
              <label htmlFor="adm-zoning" className="block text-xs font-medium text-slate-700">
                Public District Zoning Code (Optional)
              </label>
              <input
                id="adm-zoning"
                type="text"
                value={form.publicZoningCode}
                onChange={(e) => setForm({ ...form, publicZoningCode: e.target.value })}
                placeholder="ZONE-SN-01"
                className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
            </div>
          </div>

          <div className="flex justify-end border-t border-slate-100 pt-4">
            <button
              type="submit"
              className="rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
            >
              Submit Public Application
            </button>
          </div>
        </form>
      )}

      {/* Tab 3: Multi-Campus Student Directory */}
      {activeTab === 'directory' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <label htmlFor="dir-campus-filter" className="text-xs font-medium text-slate-600">
                Campus
              </label>
              <select
                id="dir-campus-filter"
                value={campusFilter}
                onChange={(e) => setCampusFilter(e.target.value)}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 focus:border-[#1E3A8A] focus:outline-none"
              >
                <option value="ALL">All Campuses</option>
                {INITIAL_CAMPUSES.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.code} — {c.nameEn}
                  </option>
                ))}
              </select>
            </div>

            <div className="w-full sm:w-72">
              <label htmlFor="dir-search" className="sr-only">
                Search students
              </label>
              <input
                id="dir-search"
                type="search"
                value={directorySearch}
                onChange={(e) => setDirectorySearch(e.target.value)}
                placeholder="Search admission no, name, or phone..."
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50/70 text-xs font-medium text-slate-500">
                  <tr>
                    <th className="px-5 py-3">Admission No</th>
                    <th className="px-4 py-3">Student</th>
                    <th className="px-4 py-3">Campus &amp; Grade</th>
                    <th className="px-4 py-3">Guardian</th>
                    <th className="px-4 py-3">Clearance</th>
                    <th className="px-5 py-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredStudents.map((stu) => (
                    <tr key={stu.id} className="hover:bg-slate-50/80">
                      <td className="px-5 py-3.5 font-mono text-xs">
                        <div className="font-semibold text-slate-900">{stu.admissionNo}</div>
                        <div className="text-[11px] text-slate-500">Roll #{stu.rollNumber}</div>
                      </td>
                      <td className="px-4 py-3.5 text-xs">
                        <div className="font-medium text-slate-900">{stu.fullNameEn}</div>
                        <div className="text-slate-500">{stu.fullNameAr}</div>
                      </td>
                      <td className="px-4 py-3.5 text-xs text-slate-600">
                        <div className="font-medium text-slate-800">{stu.campusCode}</div>
                        <div>
                          {stu.programNameEn} · {stu.sectionNameEn}
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-xs text-slate-600">
                        <div>
                          {stu.guardianNameEn} ({stu.guardianRelationship})
                        </div>
                        <div className="font-mono text-[11px] text-slate-500">
                          {stu.guardianPhone}
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-xs tabular-nums">
                        {stu.unpaidBalance > 0 || stu.unreturnedBooks > 0 ? (
                          <span className="text-amber-700">
                            ${stu.unpaidBalance} due · {stu.unreturnedBooks} book
                          </span>
                        ) : (
                          <span className="text-emerald-700">Cleared</span>
                        )}
                      </td>
                      <td className="px-5 py-3.5 font-mono text-xs font-semibold">
                        <span className={STATUS_STYLE[stu.status] ?? 'text-slate-700'}>
                          {stu.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                  {filteredStudents.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-5 py-8 text-center text-xs text-slate-500">
                        No students match the selected campus or search query.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Tab 4: Transfer Certificates */}
      {activeTab === 'transfers' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <form
            onSubmit={handleTransferSubmit}
            className="rounded-lg border border-slate-200 bg-white p-6 space-y-4 lg:col-span-5"
          >
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Issue Transfer Certificate
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Mirrors <code className="font-mono">POST /api/v1/sis/students/{'{id}'}/transfers</code>{' '}
                with live invoice &amp; library clearance checks.
              </p>
            </div>

            <div>
              <label htmlFor="trf-student" className="block text-xs font-medium text-slate-700">
                Active Student
              </label>
              <select
                id="trf-student"
                value={transferStudentId}
                onChange={(e) => setTransferStudentId(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              >
                {activeTransferStudents.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.admissionNo} — {s.fullNameEn} ({s.campusCode})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="trf-type" className="block text-xs font-medium text-slate-700">
                Transfer Type
              </label>
              <select
                id="trf-type"
                value={transferType}
                onChange={(e) =>
                  setTransferType(e.target.value as 'EXTERNAL_TC' | 'INTERNAL_CAMPUS')
                }
                className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              >
                <option value="EXTERNAL_TC">External Transfer Certificate (TC)</option>
                <option value="INTERNAL_CAMPUS">Internal Campus Transfer</option>
              </select>
            </div>

            {transferType === 'EXTERNAL_TC' ? (
              <div>
                <label htmlFor="trf-dest" className="block text-xs font-medium text-slate-700">
                  Destination School Name
                </label>
                <input
                  id="trf-dest"
                  type="text"
                  value={destinationSchool}
                  onChange={(e) => setDestinationSchool(e.target.value)}
                  placeholder="e.g. Modern Horizon International School"
                  className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                />
              </div>
            ) : (
              <div>
                <label htmlFor="trf-campus" className="block text-xs font-medium text-slate-700">
                  Destination Campus
                </label>
                <select
                  id="trf-campus"
                  value={toCampusId}
                  onChange={(e) => setToCampusId(e.target.value)}
                  className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                >
                  {INITIAL_CAMPUSES.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.code} — {c.nameEn}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div>
              <label htmlFor="trf-reason" className="block text-xs font-medium text-slate-700">
                Reason
              </label>
              <input
                id="trf-reason"
                type="text"
                value={transferReason}
                onChange={(e) => setTransferReason(e.target.value)}
                placeholder="Family relocation"
                className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              />
            </div>

            {transferType === 'EXTERNAL_TC' && (
              <label className="flex items-center gap-2 text-xs text-slate-600">
                <input
                  type="checkbox"
                  checked={overrideClearances}
                  onChange={(e) => setOverrideClearances(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-[#1E3A8A]"
                />
                Override pending finance/library clearances (Principal authorization)
              </label>
            )}

            {transferError && (
              <p role="alert" className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                {transferError}
              </p>
            )}

            <button
              type="submit"
              className="w-full rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
            >
              Issue Transfer Certificate
            </button>
          </form>

          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-7">
            <div className="border-b border-slate-200 px-5 py-4">
              <h3 className="text-sm font-semibold text-slate-900">Issued Transfer Ledger</h3>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 bg-slate-50/70 font-medium text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Certificate No</th>
                    <th className="px-4 py-3">Student</th>
                    <th className="px-4 py-3">Type &amp; Destination</th>
                    <th className="px-4 py-3">Clearances</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {transfers.map((trf) => (
                    <tr key={trf.id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3 font-mono font-semibold text-slate-900">
                        <div>{trf.certificateNo}</div>
                        <div className="font-normal text-slate-500">{trf.effectiveDate}</div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-medium text-slate-900">{trf.studentNameEn}</div>
                        <div className="font-mono text-slate-500">{trf.admissionNo}</div>
                      </td>
                      <td className="px-4 py-3 text-slate-600">
                        <div className="font-mono font-medium text-slate-800">{trf.transferType}</div>
                        <div>{trf.destinationSchoolName ?? trf.toCampusNameEn}</div>
                      </td>
                      <td className="px-4 py-3">
                        <div className={trf.financialClearance ? 'text-emerald-700' : 'text-amber-700'}>
                          Finance: {trf.financialClearance ? 'Clear' : 'Override'}
                        </div>
                        <div className={trf.libraryClearance ? 'text-emerald-700' : 'text-amber-700'}>
                          Library: {trf.libraryClearance ? 'Clear' : 'Override'}
                        </div>
                      </td>
                    </tr>
                  ))}
                  {transfers.length === 0 && (
                    <tr>
                      <td colSpan={4} className="px-4 py-10 text-center text-slate-500">
                        No transfer certificates issued yet. Use the form on the left to issue one.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
