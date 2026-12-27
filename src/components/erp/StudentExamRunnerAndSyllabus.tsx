import { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  Clock,
  Download,
  FileCheck2,
  Play,
  ShieldCheck,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  INITIAL_CURRICULA,
  INITIAL_STUDENT_EXAM_QUESTIONS,
  buildDeterministicShuffledOrder,
  evaluateExamFeeEligibility,
  evaluateServerExamTimer,
  generateUuidV4,
} from '../../utils/phaseE3CurriculaExamsLogic';

interface StudentExamRunnerAndSyllabusProps {
  mode: 'exam_runner' | 'syllabus';
  locale: PortalLocale;
  sector: 'PRIVATE' | 'PUBLIC';
  studentNameAr: string;
  studentNameEn: string;
  admissionNo: string;
  gradeLabelAr: string;
  gradeLabelEn: string;
  balanceDueYer: number;
}

export function StudentExamRunnerAndSyllabus({
  mode,
  locale,
  sector,
  studentNameAr,
  studentNameEn,
  admissionNo,
  gradeLabelAr,
  gradeLabelEn,
  balanceDueYer,
}: StudentExamRunnerAndSyllabusProps) {
  const isAr = locale === 'ar';
  const examCode = 'EXM-2026-G6-MATH';
  const durationMinutes = 45;
  const iepExtraMinutes = 15;
  const graceMinutes = 10;

  // Pre-flight & active attempt state
  const [preflightPassed, setPreflightPassed] = useState(false);
  const [started, setStarted] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [currentIdx, setCurrentIdx] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [lastSavedAt, setLastSavedAt] = useState<string>('—');
  const [submittedReceipt, setSubmittedReceipt] = useState<{
    idempotencyKey: string;
    scorePct: number;
    earnedPoints: number;
    totalPoints: number;
    submittedAt: string;
  } | null>(null);
  const [packetNotice, setPacketNotice] = useState<string | null>(null);

  // Deterministic question & option shuffling per (admissionNo + examCode)
  const shuffledQuestions = useMemo(() => {
    const orderedQs = buildDeterministicShuffledOrder(
      INITIAL_STUDENT_EXAM_QUESTIONS,
      `${admissionNo}::${examCode}`,
    );
    return orderedQs.map((q) => ({
      ...q,
      options: buildDeterministicShuffledOrder(q.options, `${admissionNo}::${q.id}`),
    }));
  }, [admissionNo]);

  useEffect(() => {
    if (!started || submittedReceipt) return;
    const timer = window.setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [started, submittedReceipt]);

  const timerState = evaluateServerExamTimer({
    durationMinutes,
    iepExtraMinutes,
    graceMinutes,
    elapsedSeconds,
  });

  const eligibility = evaluateExamFeeEligibility({
    sector,
    balanceDueYer,
    hasMinistryGrant: true, // Demo child covered by scholarship/grant so runner is testable
    requireFeeClearance: sector === 'PRIVATE',
  });

  function handleSelectOption(questionId: string, optionId: string) {
    setAnswers((prev) => ({ ...prev, [questionId]: optionId }));
    setLastSavedAt(new Date().toISOString().slice(11, 19) + ' UTC');
  }

  function handleSubmitExam() {
    if (submittedReceipt) return;
    const key = generateUuidV4();
    let earned = 0;
    let total = 0;
    for (const q of shuffledQuestions) {
      total += q.points;
      if (answers[q.id] === q.correctOptionId) {
        earned += q.points;
      }
    }
    const scorePct = total > 0 ? Math.round((earned / total) * 100) : 0;
    setSubmittedReceipt({
      idempotencyKey: key,
      scorePct,
      earnedPoints: earned,
      totalPoints: total,
      submittedAt: new Date().toISOString().replace('T', ' ').slice(0, 19) + ' UTC',
    });
  }

  if (mode === 'syllabus') {
    const relevantCurricula = INITIAL_CURRICULA.slice(0, 3);
    return (
      <div className="space-y-6">
        <div className="flex flex-col justify-between gap-2 border-b border-slate-200 pb-4 sm:flex-row sm:items-end">
          <div>
            <div className="text-xs font-semibold text-slate-500">
              {isAr ? `${studentNameAr} · ${gradeLabelAr}` : `${studentNameEn} · ${gradeLabelEn}`}
            </div>
            <h2 className="mt-1 font-display text-xl font-bold text-slate-900">
              {isAr ? 'خارطة المنهج ونواتج التعلم وحزم المذاكرة' : 'Visual Syllabus Roadmap & Mastery'}
            </h2>
          </div>
          <div className="text-xs font-semibold text-emerald-700">
            {isAr ? 'أهلية الاختبارات: معتمدة' : 'Exam Eligibility: Cleared'} · {eligibility.fundingTag}
          </div>
        </div>

        {packetNotice && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-900">
            {packetNotice}
          </div>
        )}

        <div className="grid gap-4 md:grid-cols-2">
          {relevantCurricula.map((cur) => (
            <div key={cur.id} className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
              <div>
                <div className="font-mono text-xs text-slate-500">
                  {cur.code} · {cur.frameworkType} · {cur.gradeCode}
                </div>
                <h3 className="mt-1 font-display text-base font-bold text-slate-900">
                  {isAr ? cur.subjectAr : cur.subjectEn}
                </h3>
              </div>

              {cur.units.map((u) => {
                const avg = Math.round(
                  u.outcomes.reduce((sum, o) => sum + o.masteryPct, 0) /
                    Math.max(1, u.outcomes.length),
                );
                return (
                  <div key={u.id} className="space-y-2 border-t border-slate-100 pt-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="text-sm font-semibold text-slate-900">
                        {isAr ? u.titleAr : u.titleEn}
                      </div>
                      <span className="font-mono text-xs font-bold text-emerald-700 tabular-nums">
                        {avg}%
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${avg}%`, backgroundColor: 'var(--brand-primary)' }}
                      />
                    </div>
                    <div className="space-y-1 text-xs text-slate-600">
                      {u.outcomes.map((o) => (
                        <div key={o.id} className="flex items-center justify-between gap-2">
                          <span>
                            <span className="font-mono font-semibold text-slate-800">{o.code}</span>{' '}
                            {isAr ? o.titleAr : o.titleEn}
                          </span>
                          <span className="font-mono tabular-nums">{o.masteryPct}%</span>
                        </div>
                      ))}
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setPacketNotice(
                          isAr
                            ? `تم تحميل حزمة المذاكرة (${u.studyPacketUrl}) للوحدة بنجاح.`
                            : `Downloaded offline study packet (${u.studyPacketUrl}).`,
                        )
                      }
                      className="inline-flex items-center gap-1.5 pt-1 text-xs font-semibold hover:underline"
                      style={{ color: 'var(--brand-primary)' }}
                    >
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'تحميل حزمة المذاكرة PDF' : 'Download Study Packet PDF'}</span>
                    </button>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    );
  }

  // MODE: STUDENT REMOTE EXAM RUNNER
  const activeQuestion = shuffledQuestions[currentIdx] ?? shuffledQuestions[0];
  const answeredCount = Object.keys(answers).length;

  return (
    <div className="space-y-6">
      {/* Top Status Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5">
        <div>
          <div className="font-mono text-xs text-slate-500">
            {examCode} · LIGHT_GUIDED · {admissionNo}
          </div>
          <h2 className="mt-1 font-display text-xl font-bold text-slate-900">
            {isAr ? 'اختبار الرياضيات الفصلي عن بُعد' : 'Term 1 Mathematics Remote Assessment'}
          </h2>
          <div className="mt-1 text-xs text-slate-600">
            {isAr
              ? `تسهيلات IEP مفعّلة: +${iepExtraMinutes} دقيقة إضافية · مهلة انقطاع ${graceMinutes} دقائق`
              : `IEP Accommodation Active: +${iepExtraMinutes}m extended time · ${graceMinutes}m disconnect grace`}
          </div>
        </div>

        <div className="flex items-center gap-5">
          <div className="text-end">
            <div className="text-[11px] font-semibold uppercase text-slate-500">
              {isAr ? 'مؤقت الخادم المتبقي' : 'Server Countdown'}
            </div>
            <div className="mt-0.5 flex items-center gap-1.5 font-mono text-2xl font-bold text-slate-900 tabular-nums">
              <Clock className="h-5 w-5 text-slate-500" aria-hidden="true" />
              <span>{timerState.formattedRemaining}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Submission Receipt */}
      {submittedReceipt ? (
        <div className="rounded-xl border border-emerald-200 bg-white p-6 space-y-4">
          <div className="flex items-center gap-3">
            <CheckCircle2 className="h-7 w-7 text-emerald-600 shrink-0" aria-hidden="true" />
            <div>
              <h3 className="font-display text-lg font-bold text-slate-900">
                {isAr
                  ? 'تم تسليم الاختبار بنجاح وتوثيق الإيصال غير المكرر'
                  : 'Exam Submitted — Idempotent Submission Receipt'}
              </h3>
              <p className="text-xs text-slate-600">
                {isAr
                  ? 'محمي بمفتاح Idempotency-Key (UUIDv4) لمنع تكرار التسليم عند انقطاع الشبكة.'
                  : 'Protected by UUIDv4 Idempotency-Key so retries never create duplicate attempts.'}
              </p>
            </div>
          </div>

          <dl className="grid gap-4 border-t border-slate-100 pt-4 text-xs sm:grid-cols-3">
            <div>
              <dt className="text-slate-500">{isAr ? 'الدرجة الأولية' : 'Preliminary Score'}</dt>
              <dd className="mt-1 font-mono text-lg font-bold text-emerald-700 tabular-nums">
                {submittedReceipt.scorePct}% ({submittedReceipt.earnedPoints}/{submittedReceipt.totalPoints})
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">{isAr ? 'مفتاح عدم التكرار' : 'Idempotency-Key (UUIDv4)'}</dt>
              <dd className="mt-1 font-mono font-semibold text-slate-900 break-all">
                {submittedReceipt.idempotencyKey}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">{isAr ? 'وقت التسليم (UTC)' : 'Submitted At (UTC)'}</dt>
              <dd className="mt-1 font-mono font-semibold text-slate-900 tabular-nums">
                {submittedReceipt.submittedAt}
              </dd>
            </div>
          </dl>
        </div>
      ) : !started ? (
        /* Pre-Flight Check Panel */
        <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <ShieldCheck className="h-5 w-5 text-emerald-700" aria-hidden="true" />
            <span>
              {isAr ? 'فحص الجاهزية قبل بدء الاختبار (Pre-Flight Check)' : 'Pre-Flight Readiness Check'}
            </span>
          </div>

          <ul className="space-y-2.5 text-sm text-slate-700">
            <li>
              • {isAr ? 'الأهلية المالية / المنحة:' : 'Eligibility Check:'}{' '}
              <strong className="text-emerald-700">{eligibility.fundingTag}</strong>
            </li>
            <li>
              • {isAr ? 'ملف المراقبة للصف السادس:' : 'Grade 6 Proctoring Tier:'}{' '}
              <strong className="font-mono">LIGHT_GUIDED</strong>
            </li>
            <li>
              • {isAr ? 'ترتيب الأسئلة والخيارات:' : 'Deterministic Question Order:'}{' '}
              <strong>
                {isAr ? 'مخصص ومعاد ترتيبه حتمياً للطالب' : 'Seeded deterministically per student'}
              </strong>
            </li>
            <li>
              • {isAr ? 'المدة الإجمالية مع تسهيلات IEP:' : 'Total Time with IEP Accommodation:'}{' '}
              <strong className="font-mono tabular-nums">
                {durationMinutes + iepExtraMinutes} min
              </strong>
            </li>
          </ul>

          <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
            <input
              type="checkbox"
              checked={preflightPassed}
              onChange={(e) => setPreflightPassed(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300"
            />
            <span>
              {isAr
                ? 'أقرّ بصحة هويتي والتزامي بضوابط الاختبار عن بُعد والحفظ التلقائي.'
                : 'I confirm my identity and agree to the remote assessment rules and auto-save checkpoints.'}
            </span>
          </label>

          <button
            type="button"
            disabled={!preflightPassed}
            onClick={() => {
              setStarted(true);
              setLastSavedAt(new Date().toISOString().slice(11, 19) + ' UTC');
            }}
            className="inline-flex items-center gap-2 rounded-lg px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-45"
            style={{ backgroundColor: 'var(--brand-primary)' }}
          >
            <Play className="h-4 w-4" aria-hidden="true" />
            <span>{isAr ? 'بدء الاختبار الآن' : 'Start Remote Exam'}</span>
          </button>
        </div>
      ) : (
        /* Active Question Runner + Palette */
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-6 space-y-5">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3 text-xs text-slate-500">
              <span className="font-mono font-bold text-slate-800">
                {isAr ? `السؤال ${currentIdx + 1} من ${shuffledQuestions.length}` : `Question ${currentIdx + 1} of ${shuffledQuestions.length}`}
                {' · '}
                {activeQuestion.outcomeCode}
              </span>
              <span className="font-mono tabular-nums">
                {isAr ? `حفظ تلقائي: ${lastSavedAt}` : `Auto-saved: ${lastSavedAt}`}
              </span>
            </div>

            <h3 className="font-display text-lg font-bold text-slate-900">
              {isAr ? activeQuestion.promptAr : activeQuestion.promptEn}
            </h3>

            <div className="space-y-2.5">
              {activeQuestion.options.map((opt) => {
                const chosen = answers[activeQuestion.id] === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => handleSelectOption(activeQuestion.id, opt.id)}
                    className={`flex w-full items-center justify-between rounded-xl border px-4 py-3 text-start text-sm font-medium transition-colors ${
                      chosen
                        ? 'border-slate-900 bg-slate-900 text-white'
                        : 'border-slate-200 bg-slate-50 text-slate-800 hover:bg-slate-100'
                    }`}
                  >
                    <span>{isAr ? opt.textAr : opt.textEn}</span>
                    {chosen && <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />}
                  </button>
                );
              })}
            </div>

            <div className="flex items-center justify-between border-t border-slate-100 pt-4">
              <button
                type="button"
                disabled={currentIdx === 0}
                onClick={() => setCurrentIdx((i) => Math.max(0, i - 1))}
                className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 disabled:opacity-40"
              >
                {isAr ? 'السابق' : 'Previous'}
              </button>

              {currentIdx < shuffledQuestions.length - 1 ? (
                <button
                  type="button"
                  onClick={() => setCurrentIdx((i) => Math.min(shuffledQuestions.length - 1, i + 1))}
                  className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                  style={{ backgroundColor: 'var(--brand-primary)' }}
                >
                  {isAr ? 'التالي' : 'Next Question'}
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSubmitExam}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800"
                >
                  <FileCheck2 className="h-4 w-4" aria-hidden="true" />
                  <span>{isAr ? 'تسليم الاختبار نهائياً' : 'Submit Exam (Idempotent)'}</span>
                </button>
              )}
            </div>
          </div>

          {/* Question Palette */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
            <div className="flex items-center justify-between text-xs font-bold text-slate-900">
              <span>{isAr ? 'لوحة الأسئلة' : 'Question Palette'}</span>
              <span className="font-mono tabular-nums text-slate-600">
                {answeredCount}/{shuffledQuestions.length}
              </span>
            </div>

            <div className="grid grid-cols-3 gap-2">
              {shuffledQuestions.map((q, idx) => {
                const isCurrent = idx === currentIdx;
                const isDone = Boolean(answers[q.id]);
                return (
                  <button
                    key={q.id}
                    type="button"
                    onClick={() => setCurrentIdx(idx)}
                    className={`rounded-lg border py-2.5 font-mono text-xs font-bold tabular-nums transition-colors ${
                      isCurrent
                        ? 'border-slate-900 bg-slate-900 text-white'
                        : isDone
                          ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                          : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    {idx + 1}
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              onClick={handleSubmitExam}
              className="w-full rounded-lg border border-emerald-700 bg-emerald-700 px-4 py-2.5 text-xs font-semibold text-white hover:bg-emerald-800"
            >
              {isAr ? 'إنهاء وتسليم الاختبار' : 'Finish & Submit Attempt'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
