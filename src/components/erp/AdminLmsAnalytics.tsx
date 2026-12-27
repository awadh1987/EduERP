import { useMemo, useState } from 'react';
import { BarChart3, BookOpen, Download, Users, Video } from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  computeLmsAnalytics,
  type GradeStageLmsMetric,
  type LiveClassroomSession,
  type LmsCourse,
} from '../../utils/onlineLearningLogic';

interface AdminLmsAnalyticsProps {
  locale: PortalLocale;
  courses: LmsCourse[];
  liveSessions: LiveClassroomSession[];
  stageMetrics: GradeStageLmsMetric[];
}

export function AdminLmsAnalytics({
  locale,
  courses,
  liveSessions,
  stageMetrics,
}: AdminLmsAnalyticsProps) {
  const isAr = locale === 'ar';
  const [stageFilter, setStageFilter] = useState<GradeStageLmsMetric['stageCode'] | 'ALL'>('ALL');

  const summary = useMemo(
    () => computeLmsAnalytics(courses, liveSessions, stageMetrics),
    [courses, liveSessions, stageMetrics],
  );

  const visibleStages = useMemo(
    () =>
      stageFilter === 'ALL'
        ? stageMetrics
        : stageMetrics.filter((m) => m.stageCode === stageFilter),
    [stageMetrics, stageFilter],
  );

  const totalSections = stageMetrics.reduce((sum, s) => sum + s.sectionCount, 0);

  return (
    <div className="space-y-6">
      {/* KPI Strip */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>{isAr ? 'المقررات النشطة' : 'Active Courses'}</span>
            <BookOpen className="h-4 w-4 text-slate-400" aria-hidden="true" />
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
            {summary.activeCourses}
          </div>
          <div className="mt-1 text-xs text-slate-500 tabular-nums">
            {isAr
              ? `موزعة على ${totalSections} شعبة (تمهيدي–دكتوراه)`
              : `Across ${totalSections} sections (Pre-0 to Post-College)`}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>{isAr ? 'حضور الفصول المباشرة' : 'Live Session Attendance'}</span>
            <Video className="h-4 w-4 text-slate-400" aria-hidden="true" />
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-emerald-700 tabular-nums">
            {summary.avgLiveAttendancePct}%
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {isAr ? 'Jitsi المدمج + الجلسات الخارجية' : 'Embedded Jitsi & external providers'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>{isAr ? 'متوسط درجات التقييم' : 'Avg Assessment Score'}</span>
            <BarChart3 className="h-4 w-4 text-slate-400" aria-hidden="true" />
          </div>
          <div
            className="mt-2 font-display text-2xl font-bold tabular-nums"
            style={{ color: 'var(--brand-primary)' }}
          >
            {summary.avgAssessmentPct}%
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {isAr ? 'الاختبارات الموقوتة والواجبات' : 'Timed quizzes & rubric-graded essays'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>{isAr ? 'المتعلمون النشطون والحزم' : 'Active Learners & Offline'}</span>
            <Users className="h-4 w-4 text-slate-400" aria-hidden="true" />
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
            {summary.activeLearners.toLocaleString(isAr ? 'ar-YE' : 'en-US')}
          </div>
          <div className="mt-1 flex items-center gap-1 text-xs text-slate-500 tabular-nums">
            <Download className="h-3 w-3" aria-hidden="true" />
            <span>
              {summary.totalOfflineDownloads.toLocaleString(isAr ? 'ar-YE' : 'en-US')}{' '}
              {isAr ? 'تنزيل حزمة دون اتصال' : 'offline packet downloads'}
            </span>
          </div>
        </div>
      </div>

      {/* Grade / Stage Breakdown Table (Pre-0 through Post-College) */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-base font-bold text-slate-900">
              {isAr
                ? 'تحليلات التعلم الإلكتروني حسب المرحلة (تمهيدي PRE0 حتى الدكتوراه)'
                : 'LMS Performance & Engagement by Stage (Pre-0 through Post-College)'}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              {isAr
                ? 'مقارنة معدلات الحضور المباشر، متوسط التقييمات، وإتمام المقررات عبر جميع المراحل الـ 35.'
                : 'Live classroom attendance, average assessment score, and completion rate across all 35 separated sections.'}
            </p>
          </div>

          <select
            aria-label={isAr ? 'تصفية حسب المرحلة الدراسية' : 'Filter by education stage'}
            value={stageFilter}
            onChange={(e) =>
              setStageFilter(e.target.value as GradeStageLmsMetric['stageCode'] | 'ALL')
            }
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800"
          >
            <option value="ALL">{isAr ? 'كل المراحل (Pre-0 – دكتوراه)' : 'All Stages (Pre-0 – Postgrad)'}</option>
            {stageMetrics.map((m) => (
              <option key={m.stageCode} value={m.stageCode}>
                {isAr ? m.stageAr : m.stageEn}
              </option>
            ))}
          </select>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-2.5 pe-3 text-start font-semibold">
                  {isAr ? 'المرحلة / الصفوف' : 'Stage / Grade Range'}
                </th>
                <th className="py-2.5 px-3 text-end font-semibold">
                  {isAr ? 'الشعب' : 'Sections'}
                </th>
                <th className="py-2.5 px-3 text-end font-semibold">
                  {isAr ? 'المقررات' : 'Courses'}
                </th>
                <th className="py-2.5 px-3 text-end font-semibold">
                  {isAr ? 'المتعلمون' : 'Learners'}
                </th>
                <th className="py-2.5 px-3 text-end font-semibold">
                  {isAr ? 'حضور المباشر' : 'Live Attendance'}
                </th>
                <th className="py-2.5 px-3 text-end font-semibold">
                  {isAr ? 'متوسط التقييم' : 'Avg Score'}
                </th>
                <th className="py-2.5 ps-3 text-end font-semibold">
                  {isAr ? 'إتمام المقررات' : 'Completion'}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {visibleStages.map((row) => (
                <tr key={row.stageCode} className="hover:bg-slate-50/70">
                  <td className="py-3 pe-3">
                    <div className="font-semibold text-slate-900">
                      {isAr ? row.stageAr : row.stageEn}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {isAr ? row.gradeRangeAr : row.gradeRangeEn}
                    </div>
                  </td>
                  <td className="py-3 px-3 text-end font-mono text-slate-700 tabular-nums">
                    {row.sectionCount}
                  </td>
                  <td className="py-3 px-3 text-end font-semibold text-slate-800 tabular-nums">
                    {row.activeCourses}
                  </td>
                  <td className="py-3 px-3 text-end text-slate-700 tabular-nums">
                    {row.activeLearners}
                  </td>
                  <td className="py-3 px-3 text-end tabular-nums">
                    <span className="font-semibold text-emerald-700">{row.liveAttendancePct}%</span>
                  </td>
                  <td className="py-3 px-3 text-end tabular-nums">
                    <div className="inline-flex items-center justify-end gap-2">
                      <div className="hidden sm:block h-1.5 w-16 overflow-hidden rounded-full bg-slate-100">
                        <div
                          className="h-full"
                          style={{
                            width: `${row.avgAssessmentPct}%`,
                            backgroundColor: 'var(--brand-primary)',
                          }}
                        />
                      </div>
                      <span className="font-bold text-slate-900">{row.avgAssessmentPct}%</span>
                    </div>
                  </td>
                  <td className="py-3 ps-3 text-end tabular-nums">
                    <span className="font-semibold text-slate-800">{row.courseCompletionPct}%</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
