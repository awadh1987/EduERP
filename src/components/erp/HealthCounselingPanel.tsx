import { useState } from 'react';
import {
  AlertTriangle,
  BellRing,
  CheckCircle2,
  HeartPulse,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Stethoscope,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import type { DemoRoleKey } from '../../utils/liveErpAppLogic';
import {
  canRoleAccessCounselingCase,
  INITIAL_CLINIC_VISITS,
  INITIAL_COUNSELING_CASES,
  INITIAL_HEALTH_PROFILES,
  type ClinicVisitRecord,
  type CounselingSafeguardingCase,
} from '../../utils/phaseE4CampusLifeLogic';

interface HealthCounselingPanelProps {
  locale: PortalLocale;
  activeRole: DemoRoleKey;
  onJumpToRemoteExams?: () => void;
}

export function HealthCounselingPanel({
  locale,
  activeRole,
  onJumpToRemoteExams,
}: HealthCounselingPanelProps) {
  const isAr = locale === 'ar';
  const [visits, setVisits] = useState<ClinicVisitRecord[]>(INITIAL_CLINIC_VISITS);
  const [cases, setCases] = useState<CounselingSafeguardingCase[]>(INITIAL_COUNSELING_CASES);
  const [abacRoleCheck, setAbacRoleCheck] = useState<string>(
    activeRole === 'principal' || activeRole === 'super_admin' ? activeRole : 'counselor',
  );
  const [abacCampusCheck, setAbacCampusCheck] = useState<string>('ALL');
  const [selectedStudentId, setSelectedStudentId] = useState(INITIAL_HEALTH_PROFILES[0].studentId);
  const [complaint, setComplaint] = useState('');
  const [actionTaken, setActionTaken] = useState('');
  const [sendEmergencyAlert, setSendEmergencyAlert] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);

  function handleLogClinicVisit() {
    if (!complaint.trim()) return;
    const stu = INITIAL_HEALTH_PROFILES.find((p) => p.studentId === selectedStudentId) ?? INITIAL_HEALTH_PROFILES[0];
    const created: ClinicVisitRecord = {
      id: `vis-${Date.now()}`,
      studentId: stu.studentId,
      studentNameAr: stu.studentNameAr,
      studentNameEn: stu.studentNameEn,
      visitedAt: '2026-12-26 11:30 AM',
      complaintAr: complaint.trim(),
      complaintEn: complaint.trim(),
      actionTakenAr: actionTaken.trim() || 'تقييم مبدئي ومتابعة التمريض',
      actionTakenEn: actionTaken.trim() || 'Initial nurse triage & observation',
      parentEmergencyAlertSent: sendEmergencyAlert,
    };
    setVisits((prev) => [created, ...prev]);
    setComplaint('');
    setActionTaken('');
    setNotice(
      sendEmergencyAlert
        ? isAr
          ? `تم تسجيل زيارة العيادة وإرسال تنبيه طارئ لولي الأمر (${stu.emergencyPhone}) عبر notification_outbox.`
          : `Clinic visit logged & emergency parent alert queued to ${stu.emergencyPhone} via notification_outbox.`
        : isAr
          ? 'تم تسجيل زيارة العيادة بنجاح.'
          : 'Clinic visit recorded successfully.',
    );
  }

  function handleSyncIepToExams(caseId: string) {
    setCases((prev) =>
      prev.map((c) =>
        c.id === caseId
          ? {
              ...c,
              iepExtraExamMinutes: c.iepExtraExamMinutes > 0 ? c.iepExtraExamMinutes : 15,
              syncedToRemoteExams: true,
            }
          : c,
      ),
    );
    setNotice(
      isAr
        ? 'تمت مزامنة وقت التسهيلات الفردية (IEP) مباشرة مع قواعد الاختبارات عن بُعد وتسجيل العملية في audit_logs.'
        : 'IEP extended exam time synced directly to Remote Exams proctoring engine & logged in append-only audit_logs.',
    );
  }

  return (
    <div className="space-y-6">
      {/* Health & Clinic Profiles */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <HeartPulse className="h-5 w-5 text-rose-600" aria-hidden="true" />
            <div>
              <h2 className="font-display text-lg font-bold text-slate-900">
                {isAr ? 'العيادة المدرسية وسجلات التطعيم والحساسية' : 'Campus Health Clinic, Immunizations & Allergies'}
              </h2>
              <p className="text-xs text-slate-500">
                {isAr
                  ? 'الحساسية الغذائية مرتبطة لحظياً بحظر أصناف المقصف وتنبيهات الطوارئ لأولياء الأمور.'
                  : 'Food allergies auto-sync with Canteen POS allergen blocking & emergency parent alerts.'}
              </p>
            </div>
          </div>
        </div>

        {notice && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-semibold text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            <span>{notice}</span>
          </div>
        )}

        <div className="grid gap-4 md:grid-cols-2">
          {INITIAL_HEALTH_PROFILES.map((profile) => (
            <div key={profile.studentId} className="rounded-lg border border-slate-200 bg-slate-50 p-4 space-y-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <div className="font-bold text-slate-900">
                  {isAr ? profile.studentNameAr : profile.studentNameEn}
                </div>
                <span className="font-mono text-slate-600">
                  {profile.gradeCode} · {profile.bloodType}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-rose-800 font-semibold">
                <AlertTriangle className="h-3.5 w-3.5 text-rose-600 shrink-0" aria-hidden="true" />
                <span>{isAr ? 'حساسية مسجلة:' : 'Active Allergies:'}</span>
                <span className="font-mono">{profile.allergies.join(', ')}</span>
              </div>
              <div className="text-slate-600">
                {isAr ? 'التطعيمات:' : 'Immunizations:'}{' '}
                {profile.immunizations
                  .map((im) => `${isAr ? im.nameAr : im.nameEn} (${im.status})`)
                  .join(' · ')}
              </div>
              <div className="font-mono text-[11px] text-slate-500">
                {isAr ? 'هاتف الطوارئ:' : 'Emergency Contact:'} {profile.emergencyPhone}
              </div>
            </div>
          ))}
        </div>

        {/* Log Clinic Visit + Emergency Parent Alert */}
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-bold text-slate-900">
            <Stethoscope className="h-4 w-4 text-slate-700" aria-hidden="true" />
            <span>{isAr ? 'تسجيل زيارة عيادة وإشعار ولي الأمر' : 'Log Clinic Visit & Emergency Parent Alert'}</span>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <select
              value={selectedStudentId}
              onChange={(e) => setSelectedStudentId(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
            >
              {INITIAL_HEALTH_PROFILES.map((p) => (
                <option key={p.studentId} value={p.studentId}>
                  {isAr ? p.studentNameAr : p.studentNameEn} ({p.gradeCode})
                </option>
              ))}
            </select>
            <input
              type="text"
              value={complaint}
              onChange={(e) => setComplaint(e.target.value)}
              placeholder={isAr ? 'الشكوى الطبية (مثال: ارتفاع حرارة)' : 'Symptoms / Complaint (e.g. Mild fever)'}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
            />
            <input
              type="text"
              value={actionTaken}
              onChange={(e) => setActionTaken(e.target.value)}
              placeholder={isAr ? 'الإجراء التمريضي المتخذ' : 'Nurse action taken'}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={sendEmergencyAlert}
                onChange={(e) => setSendEmergencyAlert(e.target.checked)}
                className="rounded border-slate-300"
              />
              <BellRing className="h-3.5 w-3.5 text-amber-600" aria-hidden="true" />
              <span>
                {isAr
                  ? 'إرسال تنبيه طارئ فوري لولي الأمر (SMS / WhatsApp Outbox)'
                  : 'Send immediate emergency parent alert (SMS / WhatsApp Outbox)'}
              </span>
            </label>
            <button
              type="button"
              onClick={handleLogClinicVisit}
              className="rounded-lg px-4 py-2 text-xs font-semibold text-white whitespace-nowrap"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              {isAr ? 'تسجيل الزيارة' : 'Record Clinic Visit'}
            </button>
          </div>
        </div>

        {/* Recent Clinic Visits */}
        <div className="divide-y divide-slate-100 text-xs">
          {visits.map((v) => (
            <div key={v.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
              <div>
                <span className="font-semibold text-slate-900">
                  {isAr ? v.studentNameAr : v.studentNameEn}
                </span>
                <span className="mx-1.5 text-slate-300">·</span>
                <span className="text-slate-700">{isAr ? v.complaintAr : v.complaintEn}</span>
                <div className="text-[11px] text-slate-500">
                  {isAr ? v.actionTakenAr : v.actionTakenEn}
                </div>
              </div>
              <div className="text-end font-mono text-[11px]">
                <div className="text-slate-500">{v.visitedAt}</div>
                {v.parentEmergencyAlertSent && (
                  <div className="font-semibold text-emerald-700">
                    {isAr ? 'تم تنبيه ولي الأمر' : 'Parent Alert Sent'}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Strictly ABAC-Isolated Counseling & Safeguarding */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <Lock className="h-5 w-5 text-slate-800" aria-hidden="true" />
            <div>
              <h3 className="font-display text-base font-bold text-slate-900">
                {isAr
                  ? 'ملفات الإرشاد النفسي والحماية السرية (عزل صارم عبر ABAC)'
                  : 'Confidential Counseling, Safeguarding & IEP Accommodations (Strict ABAC)'}
              </h3>
              <p className="text-xs text-slate-500">
                {isAr
                  ? 'مقيدة حصرياً بالمرشد الطلابي والمدير ضمن نطاق الفرع فقط — محجوبة عن المعلمين والمحاسبين مع ربط مباشر بوقت التسهيلات في الاختبارات عن بُعد.'
                  : 'Restricted to authorized Counselor/Principal within campus scope; denied to Teachers/Accountants; IEP flags sync directly to Remote Exams.'}
              </p>
            </div>
          </div>

          {/* Interactive ABAC Scope Verification Selector */}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              aria-label="ABAC Role Scope"
              value={abacRoleCheck}
              onChange={(e) => setAbacRoleCheck(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-semibold text-slate-800"
            >
              <option value="counselor">{isAr ? 'دور: مرشد طلابي (مصرح)' : 'Role: Counselor (Allowed)'}</option>
              <option value="principal">{isAr ? 'دور: مدير المدرسة (مصرح)' : 'Role: Principal (Allowed)'}</option>
              <option value="teacher">{isAr ? 'دور: معلم (محجوب 403)' : 'Role: Teacher (403 Denied)'}</option>
              <option value="accountant">{isAr ? 'دور: محاسب (محجوب 403)' : 'Role: Accountant (403 Denied)'}</option>
            </select>
            <select
              aria-label="ABAC Campus Scope"
              value={abacCampusCheck}
              onChange={(e) => setAbacCampusCheck(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-slate-800"
            >
              <option value="ALL">ALL CAMPUSES</option>
              <option value="MAIN-GIRLS">MAIN-GIRLS</option>
              <option value="MAIN-BOYS">MAIN-BOYS</option>
            </select>
          </div>
        </div>

        <div className="space-y-3">
          {cases.map((item) => {
            const access = canRoleAccessCounselingCase({
              role: abacRoleCheck,
              userCampusCode: abacCampusCheck,
              caseCampusCode: item.campusCode,
            });
            return (
              <div
                key={item.id}
                className={`rounded-lg border p-4 text-xs ${
                  access.allowed ? 'border-slate-200 bg-slate-50/70' : 'border-rose-200 bg-rose-50/60'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-mono font-bold text-slate-900">
                    {item.caseNo} · {item.campusCode} · {item.category}
                  </div>
                  <span className="font-mono text-[11px] text-slate-500">{item.confidentialityLevel}</span>
                </div>

                {access.allowed ? (
                  <div className="mt-2.5 space-y-2.5">
                    <div className="font-semibold text-slate-800">
                      {isAr ? item.studentNameAr : item.studentNameEn} —{' '}
                      <span className="font-normal text-slate-700">
                        {isAr ? item.summaryAr : item.summaryEn}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-2.5">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-emerald-700">
                        <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {item.iepExtraExamMinutes > 0
                            ? isAr
                              ? `تسهيل الاختبارات عن بُعد: +${item.iepExtraExamMinutes} دقيقة (${item.syncedToRemoteExams ? 'متزامن' : 'قيد المزامنة'})`
                              : `Remote Exam IEP Extra Time: +${item.iepExtraExamMinutes} min (${item.syncedToRemoteExams ? 'Synced' : 'Pending'})`
                            : isAr
                              ? access.reasonAr
                              : access.reasonEn}
                        </span>
                      </span>
                      <div className="flex items-center gap-2">
                        {!item.syncedToRemoteExams && (
                          <button
                            type="button"
                            onClick={() => handleSyncIepToExams(item.id)}
                            className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-800 hover:bg-slate-100"
                          >
                            {isAr ? 'مزامنة IEP (+15 د) مع الاختبارات' : 'Sync IEP (+15m) to Remote Exams'}
                          </button>
                        )}
                        {item.syncedToRemoteExams && onJumpToRemoteExams && (
                          <button
                            type="button"
                            onClick={onJumpToRemoteExams}
                            className="font-semibold text-indigo-700 hover:underline"
                          >
                            {isAr ? 'عرض في الاختبارات عن بُعد ←' : 'View in Remote Exams →'}
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="mt-2.5 flex items-center gap-2 font-semibold text-rose-800">
                    <ShieldAlert className="h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
                    <span>{isAr ? access.reasonAr : access.reasonEn}</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
