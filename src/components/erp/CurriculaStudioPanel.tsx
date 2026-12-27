import { useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Download,
  ExternalLink,
  FileCheck2,
  Lock,
  Plus,
  ShieldCheck,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import type { EducationStageCode } from '../../utils/phase8BudgetEquityLogic';
import {
  INITIAL_CURRICULA,
  INITIAL_CURRICULUM_FRAMEWORKS,
  approveCurriculumUnitMakerChecker,
  computeCurriculumComplianceHeatmap,
  recordTeacherPacingProgress,
  type CurriculumControlRole,
  type CurriculumRecord,
} from '../../utils/phaseE3CurriculaExamsLogic';

interface CurriculaStudioPanelProps {
  locale: PortalLocale;
  sector: 'PRIVATE' | 'PUBLIC';
  onOpenOnlineLearning: () => void;
}

const ROLE_TABS: Array<{
  key: CurriculumControlRole;
  ar: string;
  en: string;
  scopeAr: string;
  scopeEn: string;
}> = [
  {
    key: 'MINISTRY_AUDITOR',
    ar: 'الوزارة والمدقق (قراءة فقط)',
    en: 'Ministry & Auditor (Read-Only)',
    scopeAr: 'خريطة الالتزام بالمعايير الوطنية',
    scopeEn: 'National Standards Compliance Heatmap',
  },
  {
    key: 'PRINCIPAL_HOD',
    ar: 'المدير ورئيس القسم (اعتماد ثنائي)',
    en: 'Principal & HoD (Maker-Checker)',
    scopeAr: 'اعتماد الوحدات وخطط الدروس',
    scopeEn: 'Unit Sign-Off & Pacing Approval',
  },
  {
    key: 'TEACHER',
    ar: 'المعلم (التتبع الأسبوعي)',
    en: 'Teacher (Weekly Pacing)',
    scopeAr: 'تقدم التدريس والربط بـ LMS وبنك الأسئلة',
    scopeEn: 'Weekly Pacing, LMS & Question Bank Links',
  },
  {
    key: 'PARENT_STUDENT',
    ar: 'معاينة ولي الأمر والطالب',
    en: 'Parent & Student Roadmap',
    scopeAr: 'خارطة المنهج وحزم المذاكرة',
    scopeEn: 'Syllabus Roadmap & Study Packets',
  },
];

export function CurriculaStudioPanel({
  locale,
  sector,
  onOpenOnlineLearning,
}: CurriculaStudioPanelProps) {
  const isAr = locale === 'ar';
  const [activePanel, setActivePanel] = useState<CurriculumControlRole>('PRINCIPAL_HOD');
  const [curricula, setCurricula] = useState<CurriculumRecord[]>(INITIAL_CURRICULA);
  const [stageFilter, setStageFilter] = useState<'ALL' | EducationStageCode>('ALL');
  const [checkerActorId, setCheckerActorId] = useState<string>('principal-ali');
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [newOutcomeTitle, setNewOutcomeTitle] = useState('');

  const heatmap = computeCurriculumComplianceHeatmap(curricula, stageFilter);
  const totalUnits = curricula.reduce((sum, c) => sum + c.units.length, 0);
  const approvedUnits = curricula.reduce(
    (sum, c) =>
      sum + c.units.filter((u) => u.status === 'APPROVED' || u.status === 'PUBLISHED').length,
    0,
  );
  const pendingUnits = curricula.flatMap((c) =>
    c.units
      .filter((u) => u.status === 'PENDING_HOD_APPROVAL')
      .map((unit) => ({ curriculum: c, unit })),
  );

  function handleApproveUnit(curriculumId: string, unitId: string) {
    const targetCur = curricula.find((c) => c.id === curriculumId);
    const targetUnit = targetCur?.units.find((u) => u.id === unitId);
    if (!targetCur || !targetUnit) return;

    const actorNames: Record<string, { en: string; ar: string }> = {
      'principal-ali': { en: 'Dr. Ali Al-Haddad (Principal)', ar: 'د. علي الحداد (المدير)' },
      'hod-stem': { en: 'Dr. Tariq Al-Qadhi (HoD STEM)', ar: 'د. طارق القاضي (رئيس القسم)' },
      'teacher-khaled': { en: 'Mr. Khaled Al-Yamani (Author)', ar: 'أ. خالد اليماني (المُعد)' },
      'teacher-reem': { en: 'Ms. Reem Al-Saggaf (Author)', ar: 'أ. ريم السقاف (المُعد)' },
    };
    const meta = actorNames[checkerActorId] ?? { en: checkerActorId, ar: checkerActorId };
    const result = approveCurriculumUnitMakerChecker(
      targetUnit,
      checkerActorId,
      meta.en,
      meta.ar,
    );
    if (!result.ok || !result.updatedUnit) {
      setFeedback({
        kind: 'err',
        text: isAr
          ? result.errorAr || 'تعذر الاعتماد.'
          : result.errorEn || 'Approval blocked.',
      });
      return;
    }
    setCurricula((prev) =>
      prev.map((c) =>
        c.id === curriculumId
          ? {
              ...c,
              units: c.units.map((u) => (u.id === unitId ? result.updatedUnit! : u)),
            }
          : c,
      ),
    );
    setFeedback({
      kind: 'ok',
      text: isAr
        ? `تم اعتماد الوحدة (${targetUnit.titleAr}) بتوقيع ${meta.ar}.`
        : `Approved "${targetUnit.titleEn}" via Maker-Checker sign-off by ${meta.en}.`,
    });
  }

  function handleLogTeacherHours(curriculumId: string, unitId: string) {
    setCurricula((prev) =>
      prev.map((c) =>
        c.id === curriculumId
          ? {
              ...c,
              units: c.units.map((u) =>
                u.id === unitId ? recordTeacherPacingProgress(u, 2, 3) : u,
              ),
            }
          : c,
      ),
    );
    setFeedback({
      kind: 'ok',
      text: isAr
        ? 'تم تسجيل ساعتين تدريسيتين وتحديث إتقان نواتج التعلم المرتبطة.'
        : 'Logged +2 delivered instructional hours and updated linked learning outcome mastery.',
    });
  }

  function handleAddOutcomeTag(curriculumId: string, unitId: string) {
    const cleaned = newOutcomeTitle.trim();
    if (cleaned.length < 4) return;
    setCurricula((prev) =>
      prev.map((c) =>
        c.id === curriculumId
          ? {
              ...c,
              units: c.units.map((u) =>
                u.id === unitId
                  ? {
                      ...u,
                      outcomes: [
                        ...u.outcomes,
                        {
                          id: `lo-custom-${Date.now()}`,
                          code: `${c.gradeCode}.OUT.${u.outcomes.length + 1}`,
                          titleAr: cleaned,
                          titleEn: cleaned,
                          bloomLevel: 'APPLY',
                          masteryPct: 75,
                          linkedLmsLessonId: 'les-new',
                          linkedQuestionTag: `${c.gradeCode}-TAG-${u.outcomes.length + 1}`,
                        },
                      ],
                    }
                  : u,
              ),
            }
          : c,
      ),
    );
    setNewOutcomeTitle('');
    setFeedback({
      kind: 'ok',
      text: isAr
        ? 'تمت إضافة ناتج التعلم وربطه بوسم بنك الأسئلة.'
        : 'Added learning outcome and linked it to Question Bank tagging.',
    });
  }

  return (
    <div className="space-y-6">
      {/* Header & Summary KPIs */}
      <div className="flex flex-col justify-between gap-4 border-b border-slate-200 pb-5 sm:flex-row sm:items-end">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            {isAr
              ? `استوديو المناهج العلمية · القطاع ${sector === 'PUBLIC' ? 'الحكومي' : 'الأهلي/الدولي'} · 35 شعبة وصف`
              : `Scientific Curricula Studio · ${sector === 'PUBLIC' ? 'Public Sector' : 'Private / International'} · 35 Grade Entries`}
          </div>
          <h2 className="mt-1 font-display text-2xl font-bold text-slate-900">
            {isAr
              ? 'لوحات التحكم بالمناهج ونواتج التعلم'
              : 'Scientific Curricula & Standards Control Panels'}
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-6 text-sm">
          <div>
            <div className="text-xs text-slate-500">{isAr ? 'الأطر المعتمدة' : 'Frameworks'}</div>
            <div className="font-display text-xl font-bold text-slate-900 tabular-nums">
              {INITIAL_CURRICULUM_FRAMEWORKS.length}
            </div>
          </div>
          <div>
            <div className="text-xs text-slate-500">{isAr ? 'الوحدات المعتمدة' : 'Approved Units'}</div>
            <div className="font-display text-xl font-bold text-emerald-700 tabular-nums">
              {approvedUnits} / {totalUnits}
            </div>
          </div>
          <div>
            <div className="text-xs text-slate-500">{isAr ? 'بانتظار الاعتماد' : 'Pending Sign-Off'}</div>
            <div className="font-display text-xl font-bold text-amber-700 tabular-nums">
              {pendingUnits.length}
            </div>
          </div>
        </div>
      </div>

      {/* Role-Scoped Control Panel Switcher */}
      <div
        role="tablist"
        aria-label={isAr ? 'لوحات تحكم المناهج حسب الدور' : 'Role-scoped curriculum control panels'}
        className="flex flex-wrap gap-2"
      >
        {ROLE_TABS.map((tab) => {
          const active = activePanel === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => {
                setActivePanel(tab.key);
                setFeedback(null);
              }}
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

      {feedback && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs font-semibold ${
            feedback.kind === 'ok'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
              : 'border-rose-200 bg-rose-50 text-rose-900'
          }`}
        >
          <div className="flex items-center gap-2">
            {feedback.kind === 'ok' ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            ) : (
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
            )}
            <span>{feedback.text}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="underline hover:opacity-80"
          >
            {isAr ? 'إغلاق' : 'Dismiss'}
          </button>
        </div>
      )}

      {/* 1. MINISTRY / AUDITOR PANEL (READ-ONLY COMPLIANCE HEATMAP) */}
      {activePanel === 'MINISTRY_AUDITOR' && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-5 py-4">
            <div className="flex items-center gap-2.5 text-sm font-semibold text-slate-800">
              <Lock className="h-4 w-4 text-slate-500 shrink-0" aria-hidden="true" />
              <span>
                {isAr
                  ? 'وضع القراءة فقط للوزارة والمدقق الخارجي — لا يسمح بالتعديل، جميع السجلات موثقة في سجل التدقيق غير القابل للتعديل.'
                  : 'Read-only Ministry & External Auditor scope — mutations disabled; backed by immutable audit logs.'}
              </span>
            </div>
            <select
              aria-label={isAr ? 'تصفية المرحلة الدراسية' : 'Filter education stage'}
              value={stageFilter}
              onChange={(e) => setStageFilter(e.target.value as 'ALL' | EducationStageCode)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700"
            >
              <option value="ALL">{isAr ? 'جميع المراحل (Pre-0 إلى PhD)' : 'All 6 Stages (Pre-0 to PhD)'}</option>
              <option value="PRE_K">{isAr ? 'التمهيدي والروضة' : 'Pre-0 & KG'}</option>
              <option value="PRIMARY">{isAr ? 'الابتدائية (1–6)' : 'Primary (G1–G6)'}</option>
              <option value="PREP">{isAr ? 'الإعدادية (7–9)' : 'Preparatory (G7–G9)'}</option>
              <option value="SECONDARY">{isAr ? 'الثانوية (10–12)' : 'Secondary (G10–G12)'}</option>
              <option value="COLLEGE">{isAr ? 'الكلية والبكالوريوس' : 'College (Y1–Y4)'}</option>
              <option value="POSTGRAD">{isAr ? 'الدراسات العليا' : 'Postgraduate'}</option>
            </select>
          </div>

          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-start text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3 text-start">{isAr ? 'المرحلة الدراسية' : 'Education Stage'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'المناهج' : 'Curricula'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'الوحدات المعتمدة' : 'Approved Units'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'نسبة تغطية الخطة' : 'Pacing Coverage'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'متوسط إتقان النواتج' : 'Outcome Mastery'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'حالة الالتزام' : 'Compliance'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {heatmap.map((row) => (
                  <tr key={row.stageCode} className="hover:bg-slate-50/60">
                    <td className="px-4 py-3.5 font-semibold text-slate-900">
                      {isAr ? row.stageLabelAr : row.stageLabelEn}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-700 tabular-nums">
                      {row.totalCurricula}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-700 tabular-nums">
                      {row.approvedUnits} / {row.totalUnits}
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-2.5">
                        <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full"
                            style={{
                              width: `${row.pacingCoveragePct}%`,
                              backgroundColor:
                                row.pacingCoveragePct >= 80 ? '#059669' : '#d97706',
                            }}
                          />
                        </div>
                        <span className="font-mono text-xs font-semibold text-slate-800 tabular-nums">
                          {row.pacingCoveragePct}%
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs font-semibold text-slate-800 tabular-nums">
                      {row.avgMasteryPct}%
                    </td>
                    <td className="px-4 py-3.5 text-xs font-bold">
                      <span
                        className={
                          row.complianceStatus === 'COMPLIANT'
                            ? 'text-emerald-700'
                            : row.complianceStatus === 'ON_TRACK'
                              ? 'text-amber-700'
                              : 'text-rose-700'
                        }
                      >
                        {row.complianceStatus === 'COMPLIANT'
                          ? isAr
                            ? 'مطابق للمعايير'
                            : 'COMPLIANT'
                          : row.complianceStatus === 'ON_TRACK'
                            ? isAr
                              ? 'ضمن المسار'
                              : 'ON TRACK'
                            : isAr
                              ? 'يحتاج متابعة'
                              : 'ATTENTION'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            {INITIAL_CURRICULUM_FRAMEWORKS.map((fw) => (
              <div key={fw.id} className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="text-xs font-mono font-semibold text-slate-500">
                  {fw.code} · {fw.frameworkType} · {fw.sectorScope}
                </div>
                <div className="mt-1 text-sm font-bold text-slate-900">
                  {isAr ? fw.nameAr : fw.nameEn}
                </div>
                <div className="mt-1 text-xs text-slate-600">
                  {isAr ? fw.authorityAr : fw.authorityEn}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 2. PRINCIPAL / HOD PANEL (MAKER-CHECKER UNIT APPROVAL) */}
      {activePanel === 'PRINCIPAL_HOD' && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex items-center gap-2.5 text-sm font-semibold text-slate-800">
              <ShieldCheck className="h-4 w-4 text-emerald-700 shrink-0" aria-hidden="true" />
              <span>
                {isAr
                  ? 'حوكمة الاعتماد الثنائي (Maker-Checker): يُمنع مُعد الوحدة من اعتماد خطة درسه بنفسه.'
                  : 'Maker-Checker Enforcement: curriculum authors cannot self-approve their own unit plans.'}
              </span>
            </div>
            <label className="flex items-center gap-2 text-xs font-semibold text-slate-600">
              <span>{isAr ? 'المُعتمد الحالي:' : 'Acting Checker:'}</span>
              <select
                value={checkerActorId}
                onChange={(e) => setCheckerActorId(e.target.value)}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800"
              >
                <option value="principal-ali">
                  {isAr ? 'د. علي الحداد (مدير المدرسة)' : 'Dr. Ali Al-Haddad (Principal)'}
                </option>
                <option value="hod-stem">
                  {isAr ? 'د. طارق القاضي (رئيس قسم العلوم)' : 'Dr. Tariq Al-Qadhi (HoD STEM)'}
                </option>
                <option value="teacher-khaled">
                  {isAr ? 'أ. خالد اليماني (اختبار منع الاعتماد الذاتي)' : 'Mr. Khaled Al-Yamani (Test Self-Approval Block)'}
                </option>
                <option value="teacher-reem">
                  {isAr ? 'أ. ريم السقاف (اختبار منع الاعتماد الذاتي)' : 'Ms. Reem Al-Saggaf (Test Self-Approval Block)'}
                </option>
              </select>
            </label>
          </div>

          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-start text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3 text-start">{isAr ? 'الصف والمادة' : 'Grade & Subject'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'الوحدة الدراسية' : 'Curriculum Unit'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'المُعد (Maker)' : 'Author (Maker)'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'التقدم' : 'Pacing'}</th>
                  <th className="px-4 py-3 text-start">{isAr ? 'الحالة والاعتماد' : 'Status / Sign-Off'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {curricula.flatMap((c) =>
                  c.units.map((u) => (
                    <tr key={u.id} className="hover:bg-slate-50/60">
                      <td className="px-4 py-3.5">
                        <div className="font-semibold text-slate-900">
                          {c.gradeCode} · {isAr ? c.subjectAr : c.subjectEn}
                        </div>
                        <div className="text-xs text-slate-500">
                          {c.frameworkType} · {u.weekRange}
                        </div>
                      </td>
                      <td className="px-4 py-3.5 font-medium text-slate-800">
                        {isAr ? u.titleAr : u.titleEn}
                      </td>
                      <td className="px-4 py-3.5 text-xs text-slate-700">
                        {isAr ? u.makerNameAr : u.makerNameEn}
                      </td>
                      <td className="px-4 py-3.5 font-mono text-xs text-slate-700 tabular-nums">
                        {u.deliveredHours} / {u.plannedHours}h
                      </td>
                      <td className="px-4 py-3.5">
                        {u.status === 'PENDING_HOD_APPROVAL' ? (
                          <button
                            type="button"
                            onClick={() => handleApproveUnit(c.id, u.id)}
                            className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold text-white hover:opacity-95 whitespace-nowrap"
                            style={{ backgroundColor: 'var(--brand-primary)' }}
                          >
                            <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{isAr ? 'اعتماد الوحدة' : 'Sign Off Unit'}</span>
                          </button>
                        ) : (
                          <div className="text-xs">
                            <span className="font-bold text-emerald-700">
                              {isAr ? 'معتمدة' : 'APPROVED'}
                            </span>
                            {u.checkerNameEn && (
                              <div className="text-[11px] text-slate-500">
                                {isAr ? u.checkerNameAr : u.checkerNameEn}
                              </div>
                            )}
                          </div>
                        )}
                      </td>
                    </tr>
                  )),
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 3. TEACHER PANEL (WEEKLY PACING & LMS/QUESTION BANK LINKS) */}
      {activePanel === 'TEACHER' && (
        <div className="space-y-4">
          {curricula.slice(0, 4).map((c) => (
            <div key={c.id} className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                <div>
                  <div className="text-xs font-mono text-slate-500">
                    {c.code} · {c.gradeCode} · {c.frameworkType}
                  </div>
                  <h3 className="font-display text-base font-bold text-slate-900">
                    {isAr ? c.subjectAr : c.subjectEn}
                  </h3>
                </div>
                <button
                  type="button"
                  onClick={onOpenOnlineLearning}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 whitespace-nowrap"
                >
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isAr ? 'فتح المقرر وبنك الأسئلة في LMS' : 'Open LMS Course & Question Bank'}</span>
                </button>
              </div>

              <div className="space-y-4">
                {c.units.map((u) => {
                  const pct = Math.min(100, Math.round((u.deliveredHours / u.plannedHours) * 100));
                  return (
                    <div key={u.id} className="space-y-3 border-b border-slate-100 pb-4 last:border-b-0 last:pb-0">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <div className="text-sm font-semibold text-slate-900">
                            {isAr ? u.titleAr : u.titleEn}
                          </div>
                          <div className="text-xs text-slate-500 tabular-nums">
                            {u.weekRange} · {u.deliveredHours}/{u.plannedHours}h ({pct}%) · {u.status}
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleLogTeacherHours(c.id, u.id)}
                          className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                        >
                          {isAr ? '+ تسجيل ساعتين تدريس' : '+ Log 2h Pacing'}
                        </button>
                      </div>

                      <div className="space-y-2">
                        {u.outcomes.map((o) => (
                          <div
                            key={o.id}
                            className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-700"
                          >
                            <div>
                              <span className="font-mono font-semibold text-slate-900">{o.code}</span>
                              {' · '}
                              <span>{isAr ? o.titleAr : o.titleEn}</span>
                              {' · '}
                              <span className="text-slate-500">
                                {o.bloomLevel} · #{o.linkedQuestionTag}
                              </span>
                            </div>
                            <span className="font-mono font-bold text-emerald-700 tabular-nums">
                              {o.masteryPct}%
                            </span>
                          </div>
                        ))}
                      </div>

                      {c.id === 'cur-g6-math' && u.id === 'u-g6-2' && (
                        <div className="flex flex-wrap items-center gap-2 pt-1">
                          <input
                            type="text"
                            value={newOutcomeTitle}
                            onChange={(e) => setNewOutcomeTitle(e.target.value)}
                            placeholder={
                              isAr
                                ? 'إضافة ناتج تعلم جديد ووسمه في بنك الأسئلة...'
                                : 'Add a learning outcome & tag for Question Bank...'
                            }
                            className="min-w-[240px] flex-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-800"
                          />
                          <button
                            type="button"
                            onClick={() => handleAddOutcomeTag(c.id, u.id)}
                            className="inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-semibold text-white whitespace-nowrap"
                            style={{ backgroundColor: 'var(--brand-primary)' }}
                          >
                            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{isAr ? 'وسم الناتج' : 'Tag Outcome'}</span>
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 4. PARENT & STUDENT ROADMAP PREVIEW */}
      {activePanel === 'PARENT_STUDENT' && (
        <div className="grid gap-4 md:grid-cols-2">
          {curricula.slice(0, 4).map((c) => (
            <div key={c.id} className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
              <div>
                <div className="text-xs font-mono text-slate-500">
                  {c.gradeCode} · {c.frameworkType} · {c.academicYear}
                </div>
                <h3 className="mt-1 font-display text-base font-bold text-slate-900">
                  {isAr ? c.subjectAr : c.subjectEn}
                </h3>
              </div>

              {c.units.map((u) => {
                const mastery = Math.round(
                  u.outcomes.reduce((s, o) => s + o.masteryPct, 0) / Math.max(1, u.outcomes.length),
                );
                return (
                  <div key={u.id} className="space-y-2 border-t border-slate-100 pt-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-semibold text-slate-900">
                          {isAr ? u.titleAr : u.titleEn}
                        </div>
                        <div className="text-xs text-slate-500">{u.weekRange}</div>
                      </div>
                      <span className="font-mono text-xs font-bold text-emerald-700 tabular-nums">
                        {mastery}%
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${mastery}%`, backgroundColor: 'var(--brand-primary)' }}
                      />
                    </div>
                    <div className="flex items-center justify-between pt-1 text-xs">
                      <span className="inline-flex items-center gap-1 text-slate-600">
                        <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {u.outcomes.length} {isAr ? 'نواتج تعلم' : 'learning outcomes'}
                        </span>
                      </span>
                      <a
                        href={u.studyPacketUrl}
                        onClick={(e) => {
                          e.preventDefault();
                          setFeedback({
                            kind: 'ok',
                            text: isAr
                              ? `تم تجهيز حزمة المذاكرة الآمنة (${u.studyPacketUrl}) للتحميل دون اتصال.`
                              : `Prepared offline study packet (${u.studyPacketUrl}) from tenant /media/ storage.`,
                          });
                        }}
                        className="inline-flex items-center gap-1 font-semibold hover:underline"
                        style={{ color: 'var(--brand-primary)' }}
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{isAr ? 'حزمة المذاكرة PDF' : 'Study Packet PDF'}</span>
                      </a>
                    </div>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
