import { useState } from 'react';
import {
  Award,
  BedDouble,
  CalendarClock,
  CheckCircle2,
  FileCheck2,
  QrCode,
  RefreshCw,
  Sliders,
  Video,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  buildPtcJitsiUrl,
  findClashFreeSubstitutes,
  INITIAL_ALUMNI_REQUESTS,
  INITIAL_CAMPUS_PTC_EVENTS,
  INITIAL_HOSTEL_ALLOCATIONS,
  INITIAL_QA_EVIDENCE_PACKS,
  INITIAL_SUBSTITUTIONS,
  INITIAL_TEACHER_CANDIDATES,
  type AlumniTranscriptRequest,
  type CampusPtcEvent,
  type EnabledModulesMap,
  type OptionalFeatureModuleKey,
  type SubstitutionAssignment,
} from '../../utils/phaseE4CampusLifeLogic';

interface CampusLifeHubPanelProps {
  locale: PortalLocale;
  tenantSlug: string;
  enabledModules: EnabledModulesMap;
  onToggleEnabledModule: (key: OptionalFeatureModuleKey) => void;
  onOpenPublicVerify: (token: string) => void;
}

const FEATURE_MODULE_LABELS: Array<{ key: OptionalFeatureModuleKey; en: string; ar: string }> = [
  { key: 'library_inventory', en: 'Multi-Scope Libraries', ar: 'المكتبات متعددة النطاق' },
  { key: 'health_counseling', en: 'Health & Counseling', ar: 'العيادة والإرشاد' },
  { key: 'canteen_wallet', en: 'Wallet & Canteen POS', ar: 'المحفظة والمقصف' },
  { key: 'campus_life_hub', en: 'Substitutions / Hostel / PTC / QA', ar: 'الاحتياط والسكن والفعاليات والجودة' },
  { key: 'transport', en: 'School Transport', ar: 'النقل المدرسي' },
  { key: 'curricula', en: 'Curricula Studio', ar: 'استوديو المناهج' },
  { key: 'remote_exams', en: 'Remote Exams', ar: 'الاختبارات عن بُعد' },
  { key: 'online_learning', en: 'Online Learning (LMS)', ar: 'التعليم الإلكتروني' },
  { key: 'ai_copilot', en: 'AI Copilot & Assistants (Gemini / Ollama)', ar: 'المساعد الذكي والذكاء الاصطناعي' },
];

export function CampusLifeHubPanel({
  locale,
  tenantSlug,
  enabledModules,
  onToggleEnabledModule,
  onOpenPublicVerify,
}: CampusLifeHubPanelProps) {
  const isAr = locale === 'ar';
  const [subTab, setSubTab] = useState<'substitutions' | 'hostel' | 'ptc' | 'alumni' | 'qa' | 'flags'>('substitutions');
  const [substitutions, setSubstitutions] = useState<SubstitutionAssignment[]>(INITIAL_SUBSTITUTIONS);
  const [events, setEvents] = useState<CampusPtcEvent[]>(INITIAL_CAMPUS_PTC_EVENTS);
  const [alumniRequests, setAlumniRequests] = useState<AlumniTranscriptRequest[]>(INITIAL_ALUMNI_REQUESTS);
  const [newPtcTitle, setNewPtcTitle] = useState('');
  const [notice, setNotice] = useState<string | null>(null);

  function handleOneClickSubstitute(subId: string, teacherId: string, nameAr: string, nameEn: string) {
    setSubstitutions((prev) =>
      prev.map((s) =>
        s.id === subId
          ? {
              ...s,
              substituteTeacherId: teacherId,
              substituteTeacherNameAr: nameAr,
              substituteTeacherNameEn: nameEn,
              notifiedViaOutbox: true,
            }
          : s,
      ),
    );
    setNotice(
      isAr
        ? `تم تعيين المعلم البديل (${nameAr}) بنقرة واحدة بدون تعارض جدول وإرسال تنبيه عبر notification_outbox.`
        : `Assigned clash-free substitute (${nameEn}) in 1 click & queued notification via notification_outbox.`,
    );
  }

  function handleCreateJitsiPtc() {
    if (!newPtcTitle.trim()) return;
    const code = `PTC-2026-${String(events.length + 11)}`;
    const jitsiUrl = buildPtcJitsiUrl('eduerp.cloud', tenantSlug, code);
    const created: CampusPtcEvent = {
      id: `ptc-${Date.now()}`,
      code,
      titleAr: newPtcTitle.trim(),
      titleEn: newPtcTitle.trim(),
      scheduledAt: '2027-01-05 05:00 PM',
      mode: 'JITSI_HYBRID',
      jitsiRoomUrl: jitsiUrl,
      bookedParents: 1,
      capacity: 30,
    };
    setEvents((prev) => [created, ...prev]);
    setNewPtcTitle('');
    setNotice(
      isAr
        ? `تم إنشاء لقاء أولياء الأمور برابط Jitsi المباشر: ${jitsiUrl}`
        : `Created Parent-Teacher Conference with Jitsi link: ${jitsiUrl}`,
    );
  }

  function handleIssueAlumniQr(reqId: string) {
    setAlumniRequests((prev) =>
      prev.map((r) =>
        r.id === reqId
          ? {
              ...r,
              status: 'ISSUED_WITH_QR',
              verificationToken: 'VRF-DOC-202612-RC101-7D4C9A4F',
            }
          : r,
      ),
    );
    setNotice(
      isAr
        ? 'تم إصدار السجل الأكاديمي للخريج وربطه ببوابة التحقق العامة /verify/[token].'
        : 'Issued official Alumni Transcript linked to public QR verification (/verify/[token]).',
    );
  }

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
          <div>
            <h2 className="font-display text-lg font-bold text-slate-900">
              {isAr
                ? 'مركز الحياة المدرسية والعمليات المؤسسية'
                : 'Extended Campus-Life & Institutional Operations Hub'}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {isAr
                ? 'الاحتياط الذكي بدون تعارض · السكن الداخلي · لقاءات أولياء الأمور (Jitsi) · شهادات الخريجين (QR) · ملفات الاعتماد والجودة · بوابات تفعيل الوحدات.'
                : 'Clash-free Teacher Substitutions · Hostel/Boarding · PTC with Jitsi · Alumni QR Transcripts · QA Accreditation Packs · enabled_modules Gating.'}
            </p>
          </div>
        </div>

        {/* Sub-navigation */}
        <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-3">
          {[
            { id: 'substitutions' as const, icon: RefreshCw, en: '1-Click Substitutions', ar: 'جدول الاحتياط الذكي' },
            { id: 'hostel' as const, icon: BedDouble, en: 'Hostel / Boarding', ar: 'السكن الداخلي' },
            { id: 'ptc' as const, icon: Video, en: 'Events & PTC (Jitsi)', ar: 'الفعاليات ولقاءات الآباء' },
            { id: 'alumni' as const, icon: Award, en: 'Alumni Transcripts (QR)', ar: 'سجلات الخريجين (QR)' },
            { id: 'qa' as const, icon: FileCheck2, en: 'QA & Accreditation', ar: 'شواهد الجودة والاعتماد' },
            { id: 'flags' as const, icon: Sliders, en: 'enabled_modules Gating', ar: 'تفعيل/تعطيل الوحدات' },
          ].map((tab) => {
            const Icon = tab.icon;
            const active = subTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setSubTab(tab.id)}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold whitespace-nowrap ${
                  active
                    ? 'border-slate-900 bg-slate-900 text-white'
                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? tab.ar : tab.en}</span>
              </button>
            );
          })}
        </div>

        {notice && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-semibold text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            <span>{notice}</span>
          </div>
        )}

        {/* 1. Smart Timetable & 1-Click Teacher Substitutions */}
        {subTab === 'substitutions' && (
          <div className="space-y-4">
            <div className="text-xs text-slate-600">
              {isAr
                ? 'مرتبط تلقائياً بموافقات إجازات الموارد البشرية (HR Leave) وبوابة الإشعارات notification_outbox دون أي تعارض في الحصص.'
                : 'Auto-populated from approved HR Leave requests; suggests only clash-free available teachers and notifies via notification_outbox.'}
            </div>
            <div className="space-y-3">
              {substitutions.map((sub) => {
                const candidates = findClashFreeSubstitutes(
                  INITIAL_TEACHER_CANDIDATES,
                  sub.dayCode,
                  sub.periodNo,
                  sub.subjectCode,
                );
                return (
                  <div key={sub.id} className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-bold text-slate-900">
                        <span className="font-mono text-indigo-700">
                          {sub.dayCode} P{sub.periodNo} · {sub.sectionCode} · {sub.subjectCode}
                        </span>
                        <span className="mx-2 text-slate-300">|</span>
                        <span>
                          {isAr ? 'المعلم المجاز:' : 'Absent:'}{' '}
                          {isAr ? sub.absentTeacherNameAr : sub.absentTeacherNameEn}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-amber-700">{sub.leaveRef}</span>
                    </div>

                    {sub.substituteTeacherId ? (
                      <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 font-semibold text-emerald-900">
                        <span>
                          {isAr ? 'البديل المعتمد:' : 'Assigned Substitute:'}{' '}
                          {isAr ? sub.substituteTeacherNameAr : sub.substituteTeacherNameEn}
                        </span>
                        <span className="font-mono text-[11px]">Outbox Dispatched</span>
                      </div>
                    ) : (
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-slate-600 font-semibold">
                          {isAr ? 'معلمون متاحون بدون تعارض:' : 'Clash-Free Candidates (1-Click):'}
                        </span>
                        {candidates.map((cand) => (
                          <button
                            key={cand.teacherId}
                            type="button"
                            onClick={() =>
                              handleOneClickSubstitute(sub.id, cand.teacherId, cand.nameAr, cand.nameEn)
                            }
                            className="rounded-lg px-3 py-1.5 text-xs font-semibold text-white whitespace-nowrap"
                            style={{ backgroundColor: 'var(--brand-primary)' }}
                          >
                            {isAr ? cand.nameAr : cand.nameEn} ({cand.subjectCodes.join('/')})
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 2. Hostel / Boarding */}
        {subTab === 'hostel' && (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 text-start font-semibold">{isAr ? 'المبنى / الجناح' : 'Building / Wing'}</th>
                  <th className="py-2 text-start font-semibold">{isAr ? 'الغرفة / السرير' : 'Room / Bed'}</th>
                  <th className="py-2 text-start font-semibold">{isAr ? 'القسم' : 'Gender Scope'}</th>
                  <th className="py-2 text-start font-semibold">{isAr ? 'الطالب المقيم' : 'Boarder'}</th>
                  <th className="py-2 text-end font-semibold">{isAr ? 'الحالة' : 'Status'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {INITIAL_HOSTEL_ALLOCATIONS.map((h) => (
                  <tr key={h.id}>
                    <td className="py-2.5 font-semibold text-slate-900">
                      {isAr ? h.buildingAr : h.buildingEn}
                    </td>
                    <td className="py-2.5 font-mono text-slate-700">
                      {h.roomNo} · {h.bedNo}
                    </td>
                    <td className="py-2.5 font-mono text-slate-600">{h.genderScope}</td>
                    <td className="py-2.5 text-slate-800">
                      {isAr ? h.studentNameAr : h.studentNameEn}
                    </td>
                    <td className="py-2.5 text-end font-semibold text-emerald-700">{h.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* 3. Events & Parent-Teacher Conferences with Jitsi */}
        {subTab === 'ptc' && (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={newPtcTitle}
                onChange={(e) => setNewPtcTitle(e.target.value)}
                placeholder={isAr ? 'عنوان لقاء أولياء الأمور الجديد...' : 'New Parent-Teacher Conference title...'}
                className="flex-1 min-w-[220px] rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
              <button
                type="button"
                onClick={handleCreateJitsiPtc}
                className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white whitespace-nowrap"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <Video className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'إنشاء لقاء مع رابط Jitsi' : 'Schedule PTC with Jitsi Link'}</span>
              </button>
            </div>
            <div className="space-y-3">
              {events.map((ev) => (
                <div key={ev.id} className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-bold text-slate-900">
                      {isAr ? ev.titleAr : ev.titleEn}
                    </div>
                    <span className="inline-flex items-center gap-1 font-mono text-slate-600">
                      <CalendarClock className="h-3.5 w-3.5" aria-hidden="true" />
                      {ev.scheduledAt}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                    <span className="text-slate-600">
                      {ev.mode} · {ev.bookedParents}/{ev.capacity} {isAr ? 'ولي أمر مسجل' : 'parents booked'}
                    </span>
                    <span dir="ltr" className="font-mono font-semibold text-sky-700">
                      {ev.jitsiRoomUrl}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 4. Alumni Transcript Requests wired to /verify/[token] */}
        {subTab === 'alumni' && (
          <div className="space-y-3">
            {alumniRequests.map((req) => (
              <div key={req.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs">
                <div>
                  <div className="font-bold text-slate-900">
                    {isAr ? req.alumniNameAr : req.alumniNameEn} ·{' '}
                    <span className="font-mono text-slate-600">{req.requestNo}</span>
                  </div>
                  <div className="mt-0.5 text-slate-600">
                    {req.programEn} · {isAr ? 'دفعة' : 'Class of'} {req.graduationYear}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  {req.status === 'ISSUED_WITH_QR' ? (
                    <button
                      type="button"
                      onClick={() => onOpenPublicVerify(req.verificationToken)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 font-mono text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
                    >
                      <QrCode className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'التحقق عبر /verify/[token]' : 'Verify QR (/verify/[token])'}</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handleIssueAlumniQr(req.id)}
                      className="rounded-lg px-3 py-1.5 text-xs font-semibold text-white whitespace-nowrap"
                      style={{ backgroundColor: 'var(--brand-primary)' }}
                    >
                      {isAr ? 'إصدار السجل وختم QR' : 'Issue Signed Transcript + QR'}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        {/* 5. QA & Accreditation Evidence Packs */}
        {subTab === 'qa' && (
          <div className="grid gap-4 md:grid-cols-2">
            {INITIAL_QA_EVIDENCE_PACKS.map((pack) => (
              <div key={pack.id} className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-slate-500">{pack.packCode}</span>
                  <span className="font-semibold text-emerald-700">{pack.status}</span>
                </div>
                <div className="text-sm font-bold text-slate-900">
                  {isAr ? pack.titleAr : pack.titleEn}
                </div>
                <div className="text-slate-600">{pack.standardBody}</div>
                <div className="space-y-1">
                  <div className="flex justify-between font-mono text-[11px] tabular-nums">
                    <span>{pack.evidenceCount} {isAr ? 'شواهد موثقة' : 'verified evidence artifacts'}</span>
                    <span className="font-bold text-slate-900">{pack.readinessPct}%</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className="h-full rounded-full"
                      style={{ width: `${pack.readinessPct}%`, backgroundColor: 'var(--brand-primary)' }}
                    />
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* 6. Live enabled_modules Feature Gating Controls */}
        {subTab === 'flags' && (
          <div className="space-y-3">
            <p className="text-xs text-slate-600">
              {isAr
                ? 'تحكم فوري في بوابات تفعيل الوحدات (enabled_modules): تعطيل أي وحدة يخفيها فوراً من القائمة الجانبية ولوحة الأوامر Ctrl+K ويحجب مسارها.'
                : 'Live tenant enabled_modules feature gating: disabling a module immediately hides it from the sidebar and Ctrl+K command palette.'}
            </p>
            <div className="grid gap-2.5 sm:grid-cols-2">
              {FEATURE_MODULE_LABELS.map((item) => {
                const enabled = enabledModules[item.key];
                return (
                  <label
                    key={item.key}
                    className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs cursor-pointer"
                  >
                    <div>
                      <div className="font-semibold text-slate-900">
                        {isAr ? item.ar : item.en}
                      </div>
                      <div className="font-mono text-[11px] text-slate-500">{item.key}</div>
                    </div>
                    <input
                      type="checkbox"
                      checked={enabled}
                      onChange={() => onToggleEnabledModule(item.key)}
                      className="h-4 w-4 rounded border-slate-300"
                    />
                  </label>
                );
              })}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
