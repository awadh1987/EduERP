import { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileSpreadsheet,
  QrCode,
  ShieldAlert,
  ShieldCheck,
  UploadCloud,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import type { EducationStageCode } from '../../utils/phase8BudgetEquityLogic';
import type { ManagedDocumentRecord } from '../../utils/phaseE2WorkspaceLogic';
import {
  INITIAL_PROCTOR_ATTEMPTS,
  INITIAL_REMOTE_EXAM_SESSIONS,
  buildAll35GradeProctoringPolicies,
  buildExamAdmissionPermitRecord,
  evaluateExamFeeEligibility,
  reviewFlaggedAttemptMakerChecker,
  syncSessionToGradebookMakerChecker,
  type GradeProctoringPolicyRow,
  type ProctorAttemptRecord,
  type ProctoringTier,
  type RemoteExamSessionRecord,
} from '../../utils/phaseE3CurriculaExamsLogic';

interface RemoteExamsProctorConsoleProps {
  locale: PortalLocale;
  tenantSlug: string;
  schoolNameAr: string;
  schoolNameEn: string;
  sector: 'PRIVATE' | 'PUBLIC';
  documents: ManagedDocumentRecord[];
  onDocumentsChange: (next: ManagedDocumentRecord[]) => void;
  onOpenPublicVerify: (token: string) => void;
  onOpenBulkExamRoster: () => void;
}

type ConsoleTab = 'live_proctor' | 'policy_matrix_35' | 'permits_eligibility';

export function RemoteExamsProctorConsole({
  locale,
  tenantSlug,
  schoolNameAr,
  schoolNameEn,
  sector,
  documents,
  onDocumentsChange,
  onOpenPublicVerify,
  onOpenBulkExamRoster,
}: RemoteExamsProctorConsoleProps) {
  const isAr = locale === 'ar';
  const [activeTab, setActiveTab] = useState<ConsoleTab>('live_proctor');
  const [policySector, setPolicySector] = useState<'PRIVATE' | 'PUBLIC'>(sector);
  const [policies, setPolicies] = useState<GradeProctoringPolicyRow[]>(() =>
    buildAll35GradeProctoringPolicies(sector),
  );
  const [stageFilter, setStageFilter] = useState<'ALL' | EducationStageCode>('ALL');

  const [sessions, setSessions] = useState<RemoteExamSessionRecord[]>(INITIAL_REMOTE_EXAM_SESSIONS);
  const [attempts, setAttempts] = useState<ProctorAttemptRecord[]>(INITIAL_PROCTOR_ATTEMPTS);
  const [checkerActorId, setCheckerActorId] = useState<string>('principal-ali');
  const [reviewRationale, setReviewRationale] = useState<string>(
    'Verified brief ISP outage from campus gateway logs; cleared for grading.',
  );
  const [banner, setBanner] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  // Permit & Fee Clearance simulator state
  const [permitStudentNo, setPermitStudentNo] = useState('STU-2026-101');
  const [permitStudentNameEn, setPermitStudentNameEn] = useState('Ahmed Mansour Al-Qahtani');
  const [permitStudentNameAr, setPermitStudentNameAr] = useState('أحمد منصور القحطاني');
  const [permitGradeCode, setPermitGradeCode] = useState('G10');
  const [permitSeatNo, setPermitSeatNo] = useState('A-01');
  const [permitIepExtra, setPermitIepExtra] = useState(15);
  const [permitBalanceYer, setPermitBalanceYer] = useState(0);
  const [permitMinistryGrant, setPermitMinistryGrant] = useState(false);

  const flaggedCount = attempts.filter((a) => a.status === 'FLAGGED').length;
  const issuedPermits = documents.filter((d) => d.docType === 'EXAM_ADMISSION_PERMIT');

  const visiblePolicies = policies.filter((p) =>
    stageFilter === 'ALL' ? true : p.stageCode === stageFilter,
  );

  const eligibility = evaluateExamFeeEligibility({
    sector: policySector,
    balanceDueYer: permitBalanceYer,
    hasMinistryGrant: permitMinistryGrant,
    requireFeeClearance: policySector === 'PRIVATE',
  });

  function handleSwitchSector(nextSector: 'PRIVATE' | 'PUBLIC') {
    setPolicySector(nextSector);
    setPolicies(buildAll35GradeProctoringPolicies(nextSector));
  }

  function handleUpdatePolicyTier(entryKey: string, tier: ProctoringTier) {
    setPolicies((prev) =>
      prev.map((row) =>
        row.entryKey === entryKey
          ? {
              ...row,
              proctoringTier: tier,
              requireFullscreen: tier !== 'LIGHT_GUIDED',
              requireSafeExamBrowser: tier === 'STRICT_IDENTITY_SEB',
              requireWebcamIdCheck: tier === 'STRICT_IDENTITY_SEB',
              maxTabSwitches: tier === 'LIGHT_GUIDED' ? 5 : tier === 'STRICT_IDENTITY_SEB' ? 1 : 2,
            }
          : row,
      ),
    );
  }

  function handleUpdateIepPct(entryKey: string, pct: number) {
    setPolicies((prev) =>
      prev.map((row) => (row.entryKey === entryKey ? { ...row, defaultIepExtraPct: pct } : row)),
    );
  }

  function handleAdjudicateFlag(
    attempt: ProctorAttemptRecord,
    decision: 'CLEAR_AND_ACCEPT' | 'CONFIRM_INVALIDATION',
  ) {
    const res = reviewFlaggedAttemptMakerChecker(attempt, checkerActorId, decision, reviewRationale);
    if (!res.ok || !res.updatedAttempt) {
      setBanner({ kind: 'err', text: isAr ? res.errorAr || 'خطأ' : res.errorEn || 'Error' });
      return;
    }
    setAttempts((prev) => prev.map((a) => (a.id === attempt.id ? res.updatedAttempt! : a)));
    setBanner({
      kind: 'ok',
      text: isAr
        ? `تم البت الثنائي في محاولة ${attempt.studentNameAr} (${res.updatedAttempt.status}) وتوثيقه في سجل التدقيق.`
        : `Maker-Checker decision recorded for ${attempt.studentNameEn} (${res.updatedAttempt.status}) with immutable audit log.`,
    });
  }

  function handleSyncGradebook(session: RemoteExamSessionRecord) {
    const res = syncSessionToGradebookMakerChecker(session, attempts, checkerActorId);
    if (!res.ok) {
      setBanner({ kind: 'err', text: isAr ? res.errorAr || 'خطأ' : res.errorEn || 'Error' });
      return;
    }
    setSessions((prev) =>
      prev.map((s) => (s.id === session.id ? { ...s, status: 'GRADEBOOK_SYNCED' } : s)),
    );
    setAttempts((prev) =>
      prev.map((a) =>
        a.sessionId === session.id && (a.status === 'SUBMITTED' || a.status === 'CLEARED')
          ? { ...a, syncedToGradebook: true }
          : a,
      ),
    );
    setBanner({
      kind: 'ok',
      text: isAr
        ? `تم ترحيل ${res.syncedCount} نتيجة إلى سجل الدرجات وإرسال حدث EXAM_RESULT_PUBLISHED عبر HMAC-SHA256.`
        : `Synced ${res.syncedCount} attempt(s) to exam_results and emitted EXAM_RESULT_PUBLISHED via HMAC-SHA256 webhook.`,
    });
  }

  function handleIssueExamPermit() {
    if (!eligibility.eligible) {
      setBanner({ kind: 'err', text: isAr ? eligibility.reasonAr : eligibility.reasonEn });
      return;
    }
    const permit = buildExamAdmissionPermitRecord({
      tenantSlug,
      schoolNameAr,
      schoolNameEn,
      examCode: 'EXM-2026-G10-PHYS',
      examTitleAr: 'اختبار الفيزياء عن بُعد',
      examTitleEn: 'Remote Physics Midterm',
      studentNo: permitStudentNo,
      studentNameAr: permitStudentNameAr,
      studentNameEn: permitStudentNameEn,
      gradeCode: permitGradeCode,
      seatNo: permitSeatNo,
      iepExtraMinutes: permitIepExtra,
    });
    const deduped = [permit, ...documents.filter((d) => d.verificationToken !== permit.verificationToken)];
    onDocumentsChange(deduped);
    setBanner({
      kind: 'ok',
      text: isAr
        ? `تم إصدار تصريح دخول الاختبار (${permit.documentNo}) برمز تحقق QR فعّال.`
        : `Issued QR Exam Admission Permit (${permit.documentNo}) ready for public verification.`,
    });
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col justify-between gap-4 border-b border-slate-200 pb-5 sm:flex-row sm:items-end">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            {isAr
              ? 'الاختبارات عن بُعد والمراقبة الذكية · 35 صفاً وشعبة · مؤقت خادم وتدقيق غير قابل للتعديل'
              : 'Remote Exams & Live Proctor Console · All 35 Grade Entries · Server-Authoritative Timer'}
          </div>
          <h2 className="mt-1 font-display text-2xl font-bold text-slate-900">
            {isAr ? 'إدارة الاختبارات عن بُعد والمراقبة الحية' : 'Remote Exams & Proctoring Suite'}
          </h2>
        </div>

        <button
          type="button"
          onClick={onOpenBulkExamRoster}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap shrink-0"
        >
          <FileSpreadsheet className="h-4 w-4 text-slate-600" aria-hidden="true" />
          <span>{isAr ? 'استيراد / تصدير كشف الاختبار (EXAM_ROSTER)' : 'Bulk Import / Export Exam Roster'}</span>
        </button>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2">
        {[
          {
            id: 'live_proctor' as const,
            ar: `المراقبة الحية والحوادث (${flaggedCount})`,
            en: `Live Proctor & Incident Queue (${flaggedCount})`,
          },
          {
            id: 'policy_matrix_35' as const,
            ar: 'مصفوفة سياسات المراقبة (35 صفاً وشعبة)',
            en: '35-Grade Proctoring Policy Matrix',
          },
          {
            id: 'permits_eligibility' as const,
            ar: `تصاريح الدخول QR والأهلية (${issuedPermits.length})`,
            en: `QR Admission Permits & Eligibility (${issuedPermits.length})`,
          },
        ].map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`rounded-lg border px-3.5 py-2 text-xs font-semibold transition-colors whitespace-nowrap shrink-0 ${
                active
                  ? 'border-transparent text-white shadow-xs'
                  : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
              }`}
              style={active ? { backgroundColor: 'var(--brand-primary)' } : undefined}
            >
              {isAr ? tab.ar : tab.en}
            </button>
          );
        })}
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-semibold ${
            banner.kind === 'ok'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
              : 'border-rose-200 bg-rose-50 text-rose-900'
          }`}
        >
          <div className="flex items-center gap-2">
            {banner.kind === 'ok' ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            ) : (
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
            )}
            <span>{banner.text}</span>
          </div>
          <button type="button" onClick={() => setBanner(null)} className="underline">
            {isAr ? 'إغلاق' : 'Dismiss'}
          </button>
        </div>
      )}

      {/* TAB 1: LIVE PROCTOR MONITOR, INCIDENT REVIEW & GRADEBOOK SYNC */}
      {activeTab === 'live_proctor' && (
        <div className="space-y-6">
          {/* Active Sessions & Gradebook Sync */}
          <div className="grid gap-4 lg:grid-cols-3">
            {sessions.map((s) => (
              <div key={s.id} className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="font-mono font-bold text-slate-600">{s.examCode}</span>
                  <span
                    className={`font-bold ${
                      s.status === 'GRADEBOOK_SYNCED'
                        ? 'text-emerald-700'
                        : s.status === 'LIVE'
                          ? 'text-sky-700'
                          : 'text-slate-600'
                    }`}
                  >
                    {s.status}
                  </span>
                </div>
                <div>
                  <div className="text-sm font-bold text-slate-900">
                    {isAr ? s.titleAr : s.titleEn}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-500">
                    {s.gradeCode} ({s.sectionCode}) · {s.proctoringTier} · {s.durationMinutes}m (+{s.graceMinutes}m grace)
                  </div>
                </div>
                <div className="flex items-center justify-between border-t border-slate-100 pt-3">
                  <span className="text-xs text-slate-500">
                    {isAr ? s.windowLabelAr : s.windowLabelEn}
                  </span>
                  <button
                    type="button"
                    disabled={s.status === 'GRADEBOOK_SYNCED' || s.status === 'SCHEDULED'}
                    onClick={() => handleSyncGradebook(s)}
                    className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-white disabled:opacity-45 whitespace-nowrap"
                    style={{ backgroundColor: 'var(--brand-primary)' }}
                  >
                    <UploadCloud className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{isAr ? 'ترحيل للدرجات' : 'Sync Gradebook'}</span>
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Maker-Checker Reviewer Controls */}
          <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0" aria-hidden="true" />
                <span>
                  {isAr
                    ? 'قائمة المراقبة الحية ومراجعة الحوادث الثنائية (Maker-Checker)'
                    : 'Live Attempt Monitor & Maker-Checker Incident Review Queue'}
                </span>
              </div>
              <label className="flex items-center gap-2 text-xs font-semibold text-slate-600">
                <span>{isAr ? 'المراجع (Checker):' : 'Reviewer (Checker):'}</span>
                <select
                  value={checkerActorId}
                  onChange={(e) => setCheckerActorId(e.target.value)}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800"
                >
                  <option value="principal-ali">
                    {isAr ? 'د. علي الحداد (مراجع مستقل)' : 'Dr. Ali Al-Haddad (Independent Checker)'}
                  </option>
                  <option value="proctor-saeed">
                    {isAr ? 'أ. سعيد (رافع البلاغ — اختبار المنع)' : 'Proctor Saeed (Flag Raiser — Test Block)'}
                  </option>
                  <option value="teacher-reem">
                    {isAr ? 'أ. ريم (منشئة الاختبار — اختبار منع الترحيل)' : 'Ms. Reem (Exam Author — Test Sync Block)'}
                  </option>
                </select>
              </label>
            </div>
            <input
              type="text"
              value={reviewRationale}
              onChange={(e) => setReviewRationale(e.target.value)}
              aria-label={isAr ? 'مبرر التدقيق' : 'Audit review rationale'}
              className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-800"
            />
          </div>

          {/* Attempts Table */}
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-start text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3 text-start">{isAr ? 'الطالب والصف' : 'Student & Grade'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'التقدم و IEP' : 'Progress & IEP'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'القياس والانقطاع' : 'Telemetry'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'الدرجة' : 'Score'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'الحالة / الإجراء' : 'Status / Review'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {attempts.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/60">
                    <td className="px-4 py-3.5">
                      <div className="font-semibold text-slate-900">
                        {isAr ? a.studentNameAr : a.studentNameEn}
                      </div>
                      <div className="text-xs text-slate-500 font-mono">
                        {a.studentNo} · {a.gradeCode} · {a.examCode}
                      </div>
                      {a.flagReasonEn && (
                        <div className="mt-1 text-xs font-medium text-amber-800">
                          {isAr ? a.flagReasonAr : a.flagReasonEn}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3.5 text-xs tabular-nums">
                      <div className="font-mono font-semibold text-slate-800">
                        {a.answeredCount} / {a.totalQuestions}
                      </div>
                      <div className="text-slate-500">
                        {a.iepExtraMinutes > 0
                          ? `IEP +${a.iepExtraMinutes}m`
                          : isAr
                            ? 'وقت قياسي'
                            : 'Standard time'}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-xs tabular-nums text-slate-700">
                      <div>
                        {isAr ? 'تبديل تبويب:' : 'Tabs:'}{' '}
                        <span className="font-mono font-bold">{a.tabSwitchCount}</span>
                      </div>
                      <div className="text-slate-500">{a.lastCheckpointAt}</div>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-sm font-bold text-slate-900 tabular-nums">
                      {a.scorePct !== null ? `${a.scorePct}%` : '—'}
                    </td>
                    <td className="px-4 py-3.5 text-xs">
                      {a.status === 'FLAGGED' ? (
                        <div className="flex flex-wrap gap-1.5">
                          <button
                            type="button"
                            onClick={() => handleAdjudicateFlag(a, 'CLEAR_AND_ACCEPT')}
                            className="rounded-lg bg-emerald-700 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 whitespace-nowrap"
                          >
                            {isAr ? 'تبرئة وقبول' : 'Clear & Accept'}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleAdjudicateFlag(a, 'CONFIRM_INVALIDATION')}
                            className="rounded-lg bg-rose-700 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-800 whitespace-nowrap"
                          >
                            {isAr ? 'إلغاء المحاولة' : 'Invalidate'}
                          </button>
                        </div>
                      ) : (
                        <div>
                          <span
                            className={`font-bold ${
                              a.status === 'INVALIDATED'
                                ? 'text-rose-700'
                                : a.status === 'CLEARED' || a.status === 'SUBMITTED'
                                  ? 'text-emerald-700'
                                  : 'text-sky-700'
                            }`}
                          >
                            {a.status}
                          </span>
                          {a.syncedToGradebook && (
                            <div className="text-[11px] font-semibold text-emerald-700">
                              {isAr ? 'مُرحّل إلى سجل الدرجات' : 'Synced to Gradebook'}
                            </div>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 2: ALL 35 SEPARATED GRADE PROCTORING POLICY MATRIX */}
      {activeTab === 'policy_matrix_35' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center gap-2">
              {(['ALL', 'PRE_K', 'PRIMARY', 'PREP', 'SECONDARY', 'COLLEGE', 'POSTGRAD'] as const).map(
                (st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setStageFilter(st)}
                    className={`rounded-lg border px-2.5 py-1 text-xs font-semibold whitespace-nowrap ${
                      stageFilter === st
                        ? 'border-slate-900 bg-slate-900 text-white'
                        : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    {st === 'ALL' ? `${isAr ? 'الكل' : 'All'} (${policies.length})` : st}
                  </button>
                ),
              )}
            </div>

            <div className="flex items-center gap-2 text-xs font-semibold">
              <span className="text-slate-500">{isAr ? 'القطاع:' : 'Sector:'}</span>
              <button
                type="button"
                onClick={() => handleSwitchSector('PRIVATE')}
                className={`rounded-lg border px-2.5 py-1 ${
                  policySector === 'PRIVATE'
                    ? 'border-slate-900 bg-slate-900 text-white'
                    : 'border-slate-200 bg-white text-slate-700'
                }`}
              >
                PRIVATE
              </button>
              <button
                type="button"
                onClick={() => handleSwitchSector('PUBLIC')}
                className={`rounded-lg border px-2.5 py-1 ${
                  policySector === 'PUBLIC'
                    ? 'border-slate-900 bg-slate-900 text-white'
                    : 'border-slate-200 bg-white text-slate-700'
                }`}
              >
                PUBLIC
              </button>
            </div>
          </div>

          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-start text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-3 text-start">#</th>
                  <th className="px-3 py-3 text-start">{isAr ? 'الصف والشعبة (35)' : 'Grade & Section (35)'}</th>
                  <th className="px-3 py-3 text-start">{isAr ? 'مستوى المراقبة' : 'Proctoring Tier'}</th>
                  <th className="px-3 py-3 text-start">{isAr ? 'ضوابط الأمان' : 'Enforcement'}</th>
                  <th className="px-3 py-3 text-start">{isAr ? 'تسهيلات IEP' : 'IEP Extra %'}</th>
                  <th className="px-3 py-3 text-start">{isAr ? 'الأهلية / الإعفاء' : 'Fee / Exemption'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visiblePolicies.map((row, idx) => (
                  <tr key={row.entryKey} className="hover:bg-slate-50/60">
                    <td className="px-3 py-2.5 font-mono text-slate-500 tabular-nums">{idx + 1}</td>
                    <td className="px-3 py-2.5">
                      <div className="font-semibold text-slate-900">
                        {isAr ? row.gradeNameAr : row.gradeNameEn}
                      </div>
                      <div className="font-mono text-[11px] text-slate-500">
                        {row.stageCode} · {row.gradeCode} · {row.genderScope}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <select
                        aria-label={`Proctoring tier for ${row.entryKey}`}
                        value={row.proctoringTier}
                        onChange={(e) =>
                          handleUpdatePolicyTier(row.entryKey, e.target.value as ProctoringTier)
                        }
                        className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-semibold text-slate-800"
                      >
                        <option value="LIGHT_GUIDED">LIGHT_GUIDED</option>
                        <option value="BROWSER_LOCK_TELEMETRY">BROWSER_LOCK_TELEMETRY</option>
                        <option value="STRICT_IDENTITY_SEB">STRICT_IDENTITY_SEB</option>
                      </select>
                    </td>
                    <td className="px-3 py-2.5 text-slate-600 tabular-nums">
                      {row.requireSafeExamBrowser
                        ? 'SEB · Photo ID · Tabs≤1'
                        : row.requireFullscreen
                          ? `Fullscreen · Tabs≤${row.maxTabSwitches}`
                          : `Guided · Grace ${row.disconnectGraceMinutes}m`}
                    </td>
                    <td className="px-3 py-2.5">
                      <select
                        aria-label={`IEP extension for ${row.entryKey}`}
                        value={row.defaultIepExtraPct}
                        onChange={(e) => handleUpdateIepPct(row.entryKey, Number(e.target.value))}
                        className="rounded-md border border-slate-200 bg-white px-2 py-1 font-mono text-xs text-slate-800 tabular-nums"
                      >
                        <option value={0}>0%</option>
                        <option value={25}>+25%</option>
                        <option value={50}>+50%</option>
                        <option value={100}>+100%</option>
                      </select>
                    </td>
                    <td className="px-3 py-2.5 font-semibold">
                      {row.publicMinistryExemption ? (
                        <span className="text-emerald-700">
                          {isAr ? 'إعفاء وزاري (PUBLIC)' : 'Ministry Exempt'}
                        </span>
                      ) : (
                        <span className="text-slate-700">
                          {isAr ? 'تحقق رسوم / منحة' : 'Fee / Grant Check'}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 3: QR EXAM ADMISSION PERMITS & FEE/GRANT ELIGIBILITY */}
      {activeTab === 'permits_eligibility' && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <QrCode className="h-4 w-4" style={{ color: 'var(--brand-primary)' }} aria-hidden="true" />
              <span>
                {isAr
                  ? 'إصدار تصريح دخول اختبار رسمي موثّق برمز QR'
                  : 'Issue Official QR Exam Admission Permit'}
              </span>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 text-xs">
              <label className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? 'رقم الطالب' : 'Student No'}</span>
                <input
                  type="text"
                  value={permitStudentNo}
                  onChange={(e) => setPermitStudentNo(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-slate-900"
                />
              </label>
              <label className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? 'الصف والمقعد' : 'Grade & Seat'}</span>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={permitGradeCode}
                    onChange={(e) => setPermitGradeCode(e.target.value)}
                    className="w-1/2 rounded-lg border border-slate-200 px-3 py-2 text-slate-900"
                  />
                  <input
                    type="text"
                    value={permitSeatNo}
                    onChange={(e) => setPermitSeatNo(e.target.value)}
                    className="w-1/2 rounded-lg border border-slate-200 px-3 py-2 text-slate-900"
                  />
                </div>
              </label>
              <label className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? 'الاسم بالإنجليزية' : 'Student Name (EN)'}</span>
                <input
                  type="text"
                  value={permitStudentNameEn}
                  onChange={(e) => setPermitStudentNameEn(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-slate-900"
                />
              </label>
              <label className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? 'الاسم بالعربية' : 'Student Name (AR)'}</span>
                <input
                  type="text"
                  value={permitStudentNameAr}
                  onChange={(e) => setPermitStudentNameAr(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-slate-900"
                />
              </label>
              <label className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? 'الرصيد المتبقي (ر.ي)' : 'Balance Due (YER)'}</span>
                <input
                  type="number"
                  min={0}
                  value={permitBalanceYer}
                  onChange={(e) => setPermitBalanceYer(Number(e.target.value) || 0)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-slate-900 tabular-nums"
                />
              </label>
              <label className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? 'تسهيلات IEP (دقائق)' : 'IEP Extra Minutes'}</span>
                <input
                  type="number"
                  min={0}
                  max={240}
                  value={permitIepExtra}
                  onChange={(e) => setPermitIepExtra(Number(e.target.value) || 0)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-slate-900 tabular-nums"
                />
              </label>
            </div>

            <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
              <input
                type="checkbox"
                checked={permitMinistryGrant}
                onChange={(e) => setPermitMinistryGrant(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300"
              />
              <span>
                {isAr
                  ? 'مشمول بمنحة وزارية (MINISTRY_GRANT — يتجاوز حجز الرسوم)'
                  : 'Covered by MINISTRY_GRANT (bypasses tuition balance hold)'}
              </span>
            </label>

            <div
              className={`rounded-lg border px-3.5 py-2.5 text-xs font-semibold ${
                eligibility.eligible
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                  : 'border-rose-200 bg-rose-50 text-rose-900'
              }`}
            >
              {eligibility.fundingTag} · {isAr ? eligibility.reasonAr : eligibility.reasonEn}
            </div>

            <button
              type="button"
              onClick={handleIssueExamPermit}
              className="inline-flex w-full items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-xs font-semibold text-white hover:opacity-95"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              <span>{isAr ? 'إصدار تصريح دخول الاختبار (QR)' : 'Issue Official QR Exam Permit'}</span>
            </button>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
            <div className="text-sm font-bold text-slate-900">
              {isAr ? 'تصاريح الاختبارات الصادرة (/verify/[token])' : 'Issued Exam Permits (/verify/[token])'}
            </div>
            {issuedPermits.length === 0 ? (
              <p className="text-xs text-slate-500">
                {isAr
                  ? 'لم يتم إصدار تصريح في هذه الجلسة بعد. اضغط على زر الإصدار لتوليد وثيقة QR فورية.'
                  : 'No exam permits issued in this session yet. Issue one on the left to generate a live QR verification record.'}
              </p>
            ) : (
              <div className="divide-y divide-slate-100">
                {issuedPermits.map((doc) => (
                  <div key={doc.id} className="flex items-start justify-between gap-3 py-3">
                    <div className="min-w-0">
                      <div className="font-mono text-xs font-bold text-slate-900">
                        {doc.documentNo}
                      </div>
                      <div className="text-xs text-slate-700">
                        {isAr ? doc.titleAr : doc.titleEn}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {isAr ? doc.subjectLabelAr : doc.subjectLabelEn}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => onOpenPublicVerify(doc.verificationToken)}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100 whitespace-nowrap shrink-0"
                    >
                      {isAr ? 'تحقق QR' : 'Verify QR'}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
