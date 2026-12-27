import { useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ExternalLink,
  MessageSquare,
  Video,
} from 'lucide-react';
import type { PortalLocale, SchoolBrandPreset } from '../../utils/frontendPortalsLogic';
import {
  buildLiveJoinConfig,
  type ParentChildLmsSummary,
} from '../../utils/onlineLearningLogic';

interface ParentLmsOversightProps {
  locale: PortalLocale;
  brand: SchoolBrandPreset;
  summary: ParentChildLmsSummary;
}

export function ParentLmsOversight({ locale, brand, summary }: ParentLmsOversightProps) {
  const isAr = locale === 'ar';
  const [activeEmbedId, setActiveEmbedId] = useState<string | null>(null);

  return (
    <div className="space-y-6">
      {/* Header Summary Strip */}
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="text-xs font-medium text-slate-500">
            {isAr ? 'إنجاز المقررات الإلكتروني' : 'Overall Course Completion'}
          </div>
          <div
            className="mt-2 font-display text-2xl font-bold tabular-nums"
            style={{ color: 'var(--brand-primary)' }}
          >
            {summary.overallCompletionPct}%
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {isAr ? summary.nameAr : summary.nameEn} · {isAr ? summary.gradeAr : summary.gradeEn}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="text-xs font-medium text-slate-500">
            {isAr ? 'الفصول المباشرة القادمة' : 'Upcoming Live Classes'}
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
            {summary.upcomingLiveClasses.length}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {isAr ? 'روابط آمنة ومعتمدة من المدرسة' : 'School-verified safe join links'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="text-xs font-medium text-slate-500">
            {isAr ? 'واجبات متأخرة عن الموعد' : 'Overdue Assignments'}
          </div>
          <div
            className={`mt-2 font-display text-2xl font-bold tabular-nums ${
              summary.overdueAssignments.length > 0 ? 'text-rose-700' : 'text-emerald-700'
            }`}
          >
            {summary.overdueAssignments.length}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {summary.overdueAssignments.length > 0
              ? isAr
                ? 'يرجى المتابعة مع الطالب للتسليم'
                : 'Action needed to submit online'
              : isAr
                ? 'جميع الواجبات مسلّمة في وقتها'
                : 'All assignments submitted on time'}
          </div>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Per-Course Completion Progress */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-6 space-y-4">
          <div className="flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-slate-500" aria-hidden="true" />
            <h2 className="font-display text-base font-bold text-slate-900">
              {isAr ? 'تقدم المقررات الإلكترونية' : 'Per-Course Completion Progress'}
            </h2>
          </div>

          <div className="space-y-4">
            {summary.courses.map((course) => (
              <div key={course.courseId} className="space-y-1.5">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-slate-900">
                    {isAr ? course.titleAr : course.titleEn}
                  </span>
                  <span className="font-bold text-slate-800 tabular-nums shrink-0">
                    {course.completionPct}%
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full"
                    style={{
                      width: `${course.completionPct}%`,
                      backgroundColor:
                        course.completionPct === 100 ? '#059669' : 'var(--brand-primary)',
                    }}
                  />
                </div>
                <div className="text-[11px] text-slate-500">
                  {isAr ? 'آخر نشاط:' : 'Last activity:'}{' '}
                  {isAr ? course.lastActiveAr : course.lastActiveEn}
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* Upcoming Live Classes with Safe Join / Embed */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-6 space-y-4">
          <div className="flex items-center gap-2">
            <Video className="h-4 w-4 text-slate-500" aria-hidden="true" />
            <h2 className="font-display text-base font-bold text-slate-900">
              {isAr ? 'الحصص الافتراضية المباشرة القادمة' : 'Upcoming Live Virtual Classes'}
            </h2>
          </div>

          <div className="divide-y divide-slate-100">
            {summary.upcomingLiveClasses.map((live) => {
              const join = buildLiveJoinConfig(
                {
                  id: live.sessionId,
                  provider: live.provider,
                  roomSlug: live.roomSlug,
                  externalUrl: live.externalUrl,
                },
                brand.slug,
              );
              const embedOpen = activeEmbedId === live.sessionId;
              return (
                <div key={live.sessionId} className="py-3.5 space-y-2.5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="text-[11px] font-medium text-slate-500">
                        <span className="font-mono font-semibold text-slate-700">
                          {live.provider}
                        </span>
                        {' · '}
                        {live.scheduledStart}
                      </div>
                      <div className="mt-0.5 text-sm font-semibold text-slate-900">
                        {isAr ? live.titleAr : live.titleEn}
                      </div>
                    </div>

                    {join.mode === 'EMBED' ? (
                      <button
                        type="button"
                        onClick={() => setActiveEmbedId(embedOpen ? null : live.sessionId)}
                        className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold text-white whitespace-nowrap"
                        style={{ backgroundColor: 'var(--brand-primary)' }}
                      >
                        <Video className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {embedOpen
                            ? isAr
                              ? 'إغلاق المعاينة'
                              : 'Close Preview'
                            : isAr
                              ? 'انضمام مدمج (Jitsi)'
                              : 'Join Embedded Room'}
                        </span>
                      </button>
                    ) : join.externalUrl ? (
                      <a
                        href={join.externalUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                      >
                        <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{isAr ? 'انضمام آمن' : 'Safe External Join'}</span>
                      </a>
                    ) : null}
                  </div>

                  {embedOpen && join.embedUrl && (
                    <div className="rounded-lg border border-slate-200 bg-slate-900 p-3 text-xs text-slate-200">
                      <div className="font-mono text-[11px] text-slate-300">{join.embedUrl}</div>
                      <div className="mt-1 text-slate-300">
                        {isAr
                          ? 'غرفة بث مباشر مدمجة ومؤمّنة برمز حضور خاص بالطالب.'
                          : 'Sandboxed Jitsi Meet room authenticated with a student attendance token.'}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>

        {/* Overdue Assignments */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-5 space-y-4">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-600" aria-hidden="true" />
            <h2 className="font-display text-base font-bold text-slate-900">
              {isAr ? 'الواجبات المتأخرة' : 'Overdue Assignments'}
            </h2>
          </div>

          {summary.overdueAssignments.length === 0 ? (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-xs font-medium text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                {isAr
                  ? 'لا توجد واجبات متأخرة حالياً — أداء منتظم وممتاز.'
                  : 'Zero overdue assignments — student is completely on schedule.'}
              </span>
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {summary.overdueAssignments.map((item) => (
                <div key={item.id} className="py-3 space-y-1">
                  <div className="text-[11px] font-semibold text-rose-700">
                    {isAr ? item.courseAr : item.courseEn} ·{' '}
                    {isAr ? `استحقاق: ${item.dueDate}` : `Due: ${item.dueDate}`}
                  </div>
                  <div className="text-sm font-semibold text-slate-900">
                    {isAr ? item.titleAr : item.titleEn}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Recent Assessment Scores & Teacher Feedback */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 lg:col-span-7 space-y-4">
          <div className="flex items-center gap-2">
            <MessageSquare className="h-4 w-4 text-slate-500" aria-hidden="true" />
            <h2 className="font-display text-base font-bold text-slate-900">
              {isAr ? 'أحدث التقييمات وملاحظات المعلمين' : 'Recent Assessment Scores & Teacher Feedback'}
            </h2>
          </div>

          <div className="divide-y divide-slate-100">
            {summary.recentScores.map((sc) => (
              <div key={sc.id} className="py-3.5 space-y-1.5">
                <div className="flex items-center justify-between gap-3">
                  <div className="text-sm font-bold text-slate-900">
                    {isAr ? sc.titleAr : sc.titleEn}
                  </div>
                  <div className="font-display text-sm font-bold text-emerald-700 tabular-nums shrink-0">
                    {sc.score} / {sc.maxScore}
                  </div>
                </div>
                <p className="text-xs text-slate-600">
                  {isAr ? sc.teacherFeedbackAr : sc.teacherFeedbackEn}
                </p>
                <div className="text-[11px] text-slate-400 font-mono">{sc.gradedAt}</div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
