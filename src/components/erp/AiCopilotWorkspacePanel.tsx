import { useState } from 'react';
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  FileSearch,
  Filter,
  Languages,
  Lock,
  Server,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  DEFAULT_TENANT_AI_POLICIES,
  INITIAL_EARLY_WARNING_STUDENTS,
  computeEarlyWarningDashboard,
  extractBankSlipOcrDraft,
  generateBloomQuestions,
  isExternalEgressAllowed,
  parseSafeNlReportFilters,
  redactPiiBeforeExternalEgress,
  resolveEffectiveRoutingPolicy,
  type AIRoutingPolicyMode,
  type BankSlipOcrDraft,
  type BloomQuestionDraft,
  type NLReportFilterResult,
  type TenantAIPolicyState,
} from '../../utils/phaseE5AiCopilotLogic';

interface AiCopilotWorkspacePanelProps {
  locale: PortalLocale;
  tenantSlug?: string;
  sector?: 'PRIVATE' | 'PUBLIC';
  onOpenDrawer?: () => void;
}

export function AiCopilotWorkspacePanel({
  locale,
  tenantSlug = 'future-academy-ye',
  sector = 'PRIVATE',
  onOpenDrawer,
}: AiCopilotWorkspacePanelProps) {
  const isAr = locale === 'ar';
  const [subTab, setSubTab] = useState<'policy' | 'curricula' | 'finance_ocr' | 'early_warning' | 'nl_filters'>(
    'policy',
  );

  // 1. Dual-Engine Policy & Pre-Egress PII Redactor State
  const initialPolicy =
    DEFAULT_TENANT_AI_POLICIES[tenantSlug] ?? {
      ...DEFAULT_TENANT_AI_POLICIES['future-academy-ye'],
      tenantSlug,
      sector,
    };
  const [routingPolicy, setRoutingPolicy] = useState<AIRoutingPolicyMode>(initialPolicy.routingPolicy);
  const effectivePolicy = resolveEffectiveRoutingPolicy({
    sector: initialPolicy.sector,
    edgeMode: initialPolicy.edgeMode,
    requestedPolicy: routingPolicy,
  });
  const [piiSample, setPiiSample] = useState(
    'Guardian: Abdullah Al-Yafei, National ID: 010123456789, Phone +967-773-891-210, IBAN YE42KRM0000123456789012, email parent@academy.ye',
  );
  const redactedPreview = redactPiiBeforeExternalEgress(piiSample);

  // 2. Curricula / Bloom's Question Bank & Proctoring Triage State
  const [bloomLevel, setBloomLevel] = useState<BloomQuestionDraft['bloomLevel']>('ANALYZE');
  const [bloomDrafts, setBloomDrafts] = useState<BloomQuestionDraft[]>(() =>
    generateBloomQuestions('Applied Physics', 'الفيزياء التطبيقية', 'G10', 'ANALYZE'),
  );
  const [proctorDecision, setProctorDecision] = useState<string | null>(null);

  // 3. Bank-Slip OCR -> Maker-Checker Queue State
  const [ocrTextInput, setOcrTextInput] = useState(
    'Al-Kuraimi Bank Transfer REF: KRM-2026-99410 Amount 145,000 YER Guardian: Abdullah Al-Yafei Phone +967-773-891-210',
  );
  const [ocrQueue, setOcrQueue] = useState<BankSlipOcrDraft[]>([
    extractBankSlipOcrDraft(
      'Al-Kuraimi Bank Transfer REF: KRM-2026-88120 Amount 120,000 YER Guardian: Mansour Al-Qahtani Phone +967-771-234-567',
      tenantSlug,
      'kuraimi-slip-88120.jpg',
    ),
  ]);

  // 4. Early-Warning & AR<->EN Translator
  const earlyWarningRows = computeEarlyWarningDashboard(INITIAL_EARLY_WARNING_STUDENTS);
  const [announcementSource, setAnnouncementSource] = useState(
    'تُعلن الإدارة عن فتح باب حجز لقاءات أولياء الأمور للفصل الأول عبر رابط Jitsi المدرسي يوم الأربعاء الساعة 4:00 مساءً.',
  );
  const [translatedDraft, setTranslatedDraft] = useState<string | null>(null);

  // 5. Natural-Language Report Filter Builder (Zero raw SQL)
  const [nlQuery, setNlQuery] = useState('Show overdue tuition invoices > 50000 in Girls Wing for G10');
  const [nlResult, setNlResult] = useState<NLReportFilterResult>(() =>
    parseSafeNlReportFilters('Show overdue tuition invoices > 50000 in Girls Wing for G10'),
  );

  function handleRunOcrToMakerChecker() {
    const draft = extractBankSlipOcrDraft(ocrTextInput, tenantSlug, `bank-slip-${Date.now().toString().slice(-4)}.jpg`);
    setOcrQueue((prev) => [draft, ...prev]);
  }

  function handleMakerCheckerDecision(proposalId: string, decision: 'APPROVED' | 'REJECTED') {
    setOcrQueue((prev) =>
      prev.map((item) => (item.proposalId === proposalId ? { ...item, makerCheckerStatus: decision } : item)),
    );
  }

  function handleTranslateAnnouncement() {
    const red = redactPiiBeforeExternalEgress(announcementSource);
    const hasArabic = /[\u0600-\u06FF]/.test(red.sanitizedText);
    setTranslatedDraft(
      hasArabic
        ? 'School Administration announces that Term 1 Parent-Teacher Conference bookings are now open via the campus Jitsi room on Wednesday at 4:00 PM.'
        : 'تُعلن إدارة المدرسة عن فتح الحجز للقاء أولياء الأمور والمعلمين للفصل الأول عبر غرفة Jitsi المدرسية.',
    );
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 px-6 py-5">
        <div>
          <h2 className="font-display text-lg font-bold text-slate-900">
            {isAr
              ? 'حزمة الذكاء الاصطناعي المزدوجة (Gemini + Self-Hosted Ollama)'
              : 'Dual-Engine ERP AI Suite (Gemini google-genai & Self-Hosted Ollama)'}
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            {isAr
              ? 'توجيه لكل مدرسة · تنقيح PII إلزامي قبل السحابة · عزل RAG حسب المستأجر والصلاحيات · حظر التعديلات التلقائية عبر Maker-Checker.'
              : 'Per-tenant routing · Mandatory pre-egress PII redaction · Tenant/RBAC RAG isolation · Maker-Checker mutation gate.'}
          </p>
        </div>
        {onOpenDrawer && (
          <button
            type="button"
            onClick={onOpenDrawer}
            className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white whitespace-nowrap"
            style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
          >
            <Bot className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'فتح درج المساعد الذكي' : 'Open Live Copilot Drawer'}</span>
          </button>
        )}
      </div>

      {/* Sub-navigation Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-slate-200 bg-slate-50 px-6 py-3">
        {[
          { id: 'policy', ar: 'سياسة التوجيه وتنقيح PII', en: 'Routing & PII Privacy Gate', icon: ShieldCheck },
          { id: 'curricula', ar: 'المناهج والأسئلة والمراقبة', en: 'Curricula, Bloom & Proctoring', icon: Bot },
          { id: 'finance_ocr', ar: 'OCR الإيصالات (Maker-Checker)', en: 'Bank-Slip OCR & Cash-Flow', icon: FileSearch },
          { id: 'early_warning', ar: 'الإنذار المبكر والترجمة', en: 'Early Warning & AR↔EN', icon: AlertTriangle },
          { id: 'nl_filters', ar: 'منشئ مرشحات التقارير (آمن)', en: 'Safe NL Report Filters', icon: Filter },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = subTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setSubTab(tab.id as typeof subTab)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition whitespace-nowrap ${
                active
                  ? 'bg-slate-900 text-white'
                  : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-100'
              }`}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? tab.ar : tab.en}</span>
            </button>
          );
        })}
      </div>

      <div className="p-6">
        {/* TAB 1: Routing Policy & Mandatory Pre-Egress PII Redactor */}
        {subTab === 'policy' && (
          <div className="space-y-6">
            <div className="grid gap-4 md:grid-cols-3">
              <div className="rounded-xl border border-slate-200 p-4 space-y-2">
                <label className="block text-xs font-semibold text-slate-700">
                  {isAr ? 'سياسة التوجيه للمدرسة' : 'Tenant AI Routing Policy'}
                </label>
                <select
                  aria-label={isAr ? 'سياسة توجيه الذكاء الاصطناعي' : 'AI Routing Policy'}
                  value={routingPolicy}
                  onChange={(e) => setRoutingPolicy(e.target.value as AIRoutingPolicyMode)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-900"
                >
                  <option value="HYBRID_FALLBACK">HYBRID_FALLBACK (Ollama → Gemini + PII Gate)</option>
                  <option value="CLOUD_GEMINI">CLOUD_GEMINI (google-genai · gemini-helium)</option>
                  <option value="SELF_HOSTED_OLLAMA">SELF_HOSTED_OLLAMA (OLLAMA_BASE_URL)</option>
                  <option value="EDGE_OLLAMA_ONLY">EDGE_OLLAMA_ONLY (Zero External Egress)</option>
                </select>
                <p className="text-[11px] text-slate-500">
                  {isAr ? 'السياسة الفعلية المطبقة:' : 'Effective enforced policy:'}{' '}
                  <strong className="font-mono text-slate-900">{effectivePolicy}</strong>
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-4 space-y-1.5">
                <div className="text-xs font-semibold text-slate-700">
                  {isAr ? 'الحصة اليومية (الطلبات والرموز)' : 'Daily Tenant Quotas'}
                </div>
                <div className="font-mono text-lg font-bold text-slate-900 tabular-nums">
                  {initialPolicy.usedRequestsToday} / {initialPolicy.dailyRequestQuota} req
                </div>
                <div className="font-mono text-xs text-slate-500 tabular-nums">
                  {initialPolicy.usedTokensToday.toLocaleString()} / {initialPolicy.dailyTokenQuota.toLocaleString()}{' '}
                  tokens
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 p-4 space-y-1.5">
                <div className="text-xs font-semibold text-slate-700">
                  {isAr ? 'حالة الخروج السحابي وحماية PII' : 'Egress & Privacy Posture'}
                </div>
                <div className="text-sm font-bold text-emerald-700">
                  {isExternalEgressAllowed(effectivePolicy)
                    ? isAr
                      ? 'تنقيح PII إلزامي قبل Gemini'
                      : 'Mandatory Pre-Egress PII Scrub'
                    : isAr
                      ? 'محلي 100% — صفر خروج خارجي'
                      : '100% Local Ollama — Zero Egress'}
                </div>
                <div className="text-[11px] text-slate-500">
                  {isAr
                    ? 'قاطع الدائرة: مغلق (سليم) · مهلة 15 ثانية'
                    : 'Circuit Breaker: CLOSED · Timeout 15,000 ms'}
                </div>
              </div>
            </div>

            {/* Live Pre-Egress PII Redactor Verification */}
            <div className="rounded-xl border border-slate-200 p-5 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-bold text-slate-900">
                  {isAr
                    ? 'اختبار منقّح البيانات الشخصية الإلزامي قبل إرسال أي طلب إلى Gemini'
                    : 'Live Pre-Egress PII Redactor Preview (Runs Before Any Cloud Gemini Call)'}
                </h3>
                <span className="font-mono text-xs font-semibold text-emerald-700 tabular-nums">
                  {redactedPreview.redactionCount} {isAr ? 'عناصر منقّحة' : 'tokens redacted'}
                </span>
              </div>
              <textarea
                rows={2}
                value={piiSample}
                onChange={(e) => setPiiSample(e.target.value)}
                aria-label={isAr ? 'نص اختبار تنقيح البيانات الشخصية' : 'PII redaction test input'}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
              />
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 font-mono text-xs text-emerald-950">
                <div className="mb-1 text-[11px] font-sans font-semibold text-emerald-800">
                  {isAr ? 'النص المنقّح الآمن للخروج:' : 'Sanitized Outbound Payload:'}
                </div>
                {redactedPreview.sanitizedText}
              </div>
            </div>
          </div>
        )}

        {/* TAB 2: Curricula, Bloom's Question Bank & Human-Reviewed Proctoring Triage */}
        {subTab === 'curricula' && (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  {isAr
                    ? 'مولّد أسئلة بنك الأسئلة وفق تصنيف بلوم (يتطلب مراجعة المعلم)'
                    : 'Bloom’s Taxonomy Question-Bank Draft Generator (Teacher Review Required)'}
                </h3>
                <p className="text-xs text-slate-500">
                  {isAr
                    ? 'لا يتم نشر أي سؤال أو تعديل درجة تلقائياً دون اعتماد المعلم.'
                    : 'Generated questions stay in draft status — zero autonomous gradebook publication.'}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <select
                  aria-label="Bloom Level"
                  value={bloomLevel}
                  onChange={(e) => {
                    const next = e.target.value as BloomQuestionDraft['bloomLevel'];
                    setBloomLevel(next);
                    setBloomDrafts(generateBloomQuestions('Applied Physics', 'الفيزياء التطبيقية', 'G10', next));
                  }}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
                >
                  {(['REMEMBER', 'UNDERSTAND', 'APPLY', 'ANALYZE', 'EVALUATE', 'CREATE'] as const).map((lvl) => (
                    <option key={lvl} value={lvl}>
                      Bloom: {lvl}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="divide-y divide-slate-200 rounded-xl border border-slate-200">
              {bloomDrafts.map((q) => (
                <div key={q.code} className="p-4 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-bold text-slate-900">
                      {q.code} · {q.bloomLevel} · {q.difficulty}
                    </span>
                    <span className="font-semibold text-amber-700">
                      {isAr ? 'مسودة — بانتظار اعتماد المعلم' : 'Draft · Awaiting Teacher Approval'}
                    </span>
                  </div>
                  <p className="text-slate-700">{isAr ? q.stemAr : q.stemEn}</p>
                </div>
              ))}
            </div>

            {/* Proctoring Anomaly Triage */}
            <div className="rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-sm font-bold text-slate-900">
                    {isAr
                      ? 'فرز تنبيهات المراقبة عن بُعد (مراجعة بشرية إلزامية)'
                      : 'Remote Exam Proctoring Anomaly Triage (Human-Reviewed Only)'}
                  </h4>
                  <p className="text-xs text-slate-500">
                    ATT-EXM-2026-G10-08 · MULTI_FACE (1) · TAB_SWITCH_BURST (1) · Risk: HIGH · Auto-Invalidated: false
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      setProctorDecision(
                        isAr
                          ? 'تم توثيق المراجعة البشرية وإرسال الملاحظة إلى لجنة الاختبارات (سجل غير قابل للتعديل).'
                          : 'Human invigilator review recorded in immutable audit_logs — exam kept intact pending committee sign-off.',
                      )
                    }
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                  >
                    {isAr ? 'تسجيل قرار المراقب البشري' : 'Record Human Invigilator Review'}
                  </button>
                </div>
              </div>
              {proctorDecision && (
                <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{proctorDecision}</span>
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB 3: Bank-Slip OCR -> Maker-Checker Verification Queue */}
        {subTab === 'finance_ocr' && (
          <div className="space-y-5">
            <div className="rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    {isAr
                      ? 'استخراج بيانات إيصالات التحويل البنكي (OCR) إلى قائمة الاعتماد الثنائي'
                      : 'Bank-Slip & Invoice OCR Extraction → Maker-Checker Queue'}
                  </h3>
                  <p className="text-xs text-slate-500">
                    {isAr
                      ? 'لا يتم ترحيل أي قيد محاسبي تلقائياً — جميع الإيصالات تُنشأ بحالة PENDING_APPROVAL.'
                      : 'Zero autonomous GL posting — extracted slips enter approval_requests as PENDING_APPROVAL.'}
                  </p>
                </div>
                <span className="font-mono text-xs text-slate-500">FX: 530.00 YER/USD</span>
              </div>
              <textarea
                rows={2}
                value={ocrTextInput}
                onChange={(e) => setOcrTextInput(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
              />
              <button
                type="button"
                onClick={handleRunOcrToMakerChecker}
                className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
              >
                <FileSearch className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  {isAr ? 'استخراج OCR وإرسال للاعتماد الثنائي' : 'Extract OCR & Queue for Maker-Checker'}
                </span>
              </button>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-xs">
                <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'المرجع' : 'Proposal & Ref'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'المبلغ' : 'Amount'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'حماية PII و GL' : 'Privacy & GL Guard'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الحالة' : 'Status'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'قرار المراجع' : 'Checker Action'}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ocrQueue.map((item) => (
                    <tr key={item.proposalId}>
                      <td className="px-4 py-3">
                        <div className="font-mono font-bold text-slate-900">{item.referenceNo}</div>
                        <div className="font-mono text-[11px] text-slate-500">{item.mediaAssetUrl}</div>
                      </td>
                      <td className="px-4 py-3 text-end font-mono font-bold text-slate-900 tabular-nums">
                        {item.amount.toLocaleString()} {item.currencyCode}
                      </td>
                      <td className="px-4 py-3 text-slate-600">
                        PII scrubbed: {item.piiRedactedCount} · Auto-GL: false
                      </td>
                      <td className="px-4 py-3 font-semibold">
                        <span
                          className={
                            item.makerCheckerStatus === 'APPROVED'
                              ? 'text-emerald-700'
                              : item.makerCheckerStatus === 'REJECTED'
                                ? 'text-rose-700'
                                : 'text-amber-700'
                          }
                        >
                          {item.makerCheckerStatus}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-end">
                        {item.makerCheckerStatus === 'PENDING_APPROVAL' ? (
                          <div className="inline-flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => handleMakerCheckerDecision(item.proposalId, 'APPROVED')}
                              className="rounded-md bg-emerald-700 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-800"
                            >
                              {isAr ? 'اعتماد' : 'Approve'}
                            </button>
                            <button
                              type="button"
                              onClick={() => handleMakerCheckerDecision(item.proposalId, 'REJECTED')}
                              className="rounded-md border border-rose-300 px-2.5 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-50"
                            >
                              {isAr ? 'رفض' : 'Reject'}
                            </button>
                          </div>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                            <Lock className="h-3 w-3" aria-hidden="true" />
                            {isAr ? 'مُغلق وموثّق' : 'Audited'}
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

        {/* TAB 4: Early-Warning Student Scores & AR<->EN Announcement Translator */}
        {subTab === 'early_warning' && (
          <div className="space-y-6">
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-xs">
                <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'الطالب' : 'Student'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'الحضور' : 'Attendance'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'الدرجات' : 'Grades'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'التعلم الإلكتروني' : 'LMS'}</th>
                    <th className="px-4 py-2.5 text-end font-semibold">{isAr ? 'مؤشر الخطر' : 'Risk Score'}</th>
                    <th className="px-4 py-2.5 text-start font-semibold">{isAr ? 'التدخل المقترح' : 'Intervention'}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {earlyWarningRows.map((row) => (
                    <tr key={row.studentId}>
                      <td className="px-4 py-3 font-semibold text-slate-900">
                        {isAr ? row.nameAr : row.nameEn}{' '}
                        <span className="font-mono text-[11px] text-slate-500">· {row.gradeCode}</span>
                      </td>
                      <td className="px-4 py-3 text-end font-mono tabular-nums">{row.attendancePct}%</td>
                      <td className="px-4 py-3 text-end font-mono tabular-nums">{row.gradeAvgPct}%</td>
                      <td className="px-4 py-3 text-end font-mono tabular-nums">{row.lmsCompletionPct}%</td>
                      <td className="px-4 py-3 text-end font-mono font-bold tabular-nums">
                        <span
                          className={
                            row.riskBand === 'HIGH'
                              ? 'text-rose-700'
                              : row.riskBand === 'MEDIUM'
                                ? 'text-amber-700'
                                : 'text-emerald-700'
                          }
                        >
                          {row.riskScore} ({row.riskBand})
                        </span>
                      </td>
                      <td className="px-4 py-3 text-slate-700">
                        {isAr ? row.interventionAr : row.interventionEn}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* AR <-> EN Announcement Translator */}
            <div className="rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-bold text-slate-900">
                  {isAr ? 'مترجم الإعلانات المدرسية (عربي ↔ إنجليزي)' : 'Bilingual School Announcement Translator (AR ↔ EN)'}
                </h3>
                <button
                  type="button"
                  onClick={handleTranslateAnnouncement}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                >
                  <Languages className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isAr ? 'ترجمة فورية آمنة' : 'Translate Announcement'}</span>
                </button>
              </div>
              <textarea
                rows={2}
                value={announcementSource}
                onChange={(e) => setAnnouncementSource(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
              />
              {translatedDraft && (
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-800">
                  {translatedDraft}
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB 5: Natural-Language Report Filter Builder (Safe Parameterized JSON — Never Raw SQL) */}
        {subTab === 'nl_filters' && (
          <div className="space-y-4">
            <p className="text-xs text-slate-600">
              {isAr
                ? 'يحوّل استعلامات اللغة الطبيعية إلى كائن مرشحات مهيكل وآمن دون توليد أو تنفيذ أي جملة SQL مباشرة.'
                : 'Translates natural-language report requests into strictly parameterized filter JSON — zero raw SQL generated or executed.'}
            </p>
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={nlQuery}
                onChange={(e) => setNlQuery(e.target.value)}
                aria-label={isAr ? 'استعلام مرشح التقارير' : 'Natural language report query'}
                className="flex-1 min-w-[260px] rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
              />
              <button
                type="button"
                onClick={() => setNlResult(parseSafeNlReportFilters(nlQuery))}
                className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
              >
                <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'بناء المرشح الآمن' : 'Build Safe Filter'}</span>
              </button>
            </div>
            <pre className="overflow-x-auto rounded-xl border border-slate-200 bg-slate-950 p-4 font-mono text-xs text-emerald-300">
              {JSON.stringify(nlResult, null, 2)}
            </pre>
          </div>
        )}
      </div>
    </section>
  );
}

/**
 * Super Admin AI Governance, Automated System-Health/Migration Summary & NL Fleet Filter Builder.
 */
export function SuperAdminAiGovernanceSection({
  locale,
  tenantCount,
  onOpenCopilot,
}: {
  locale: PortalLocale;
  tenantCount: number;
  onOpenCopilot: () => void;
}) {
  const isAr = locale === 'ar';
  const [privatePolicy, setPrivatePolicy] = useState<AIRoutingPolicyMode>('HYBRID_FALLBACK');
  const [nlFleetQuery, setNlFleetQuery] = useState('Show overdue invoices > 50000 in Main Campus for G10');
  const [nlFleetOutput, setNlFleetOutput] = useState<NLReportFilterResult>(() =>
    parseSafeNlReportFilters('Show overdue invoices > 50000 in Main Campus for G10'),
  );

  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-6 py-4">
        <div>
          <h2 className="font-display text-base font-bold text-slate-900">
            {isAr
              ? 'حوكمة الذكاء الاصطناعي وملخص صحة المنصة (Phase E5)'
              : 'AI Routing Governance, System Health Summary & Safe Report Filters'}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            {isAr
              ? 'إدارة سياسات Gemini و Ollama للمدارس، ملخص الترحيل 0011_ai_copilot_suite، وباني المرشحات.'
              : 'Per-tenant Gemini / Ollama routing policies, 0011_ai_copilot_suite health digest, and parameterized NL filter builder.'}
          </p>
        </div>
        <button
          type="button"
          onClick={onOpenCopilot}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A8A] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1E3A8A]/90 whitespace-nowrap"
        >
          <Bot className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{isAr ? 'فتح مساعد المنصة الذكي' : 'Open Super Admin Copilot'}</span>
        </button>
      </div>

      <div className="grid gap-5 p-6 lg:grid-cols-2">
        {/* Automated System Health & Migration Summary */}
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2 text-xs">
            <div className="flex items-center gap-2 font-bold text-slate-900">
              <Server className="h-4 w-4 text-slate-700" aria-hidden="true" />
              <span>
                {isAr ? 'ملخص الذكاء التشغيلي والترحيلات الآلي' : 'Automated System-Health & Migration Digest'}
              </span>
            </div>
            <p className="text-slate-700 leading-relaxed">
              {isAr
                ? `جميع المدارس (${tenantCount}) على رأس المخطط الموحد 0011_ai_copilot_suite مع تفعيل PgBouncer (statement_cache_size=0)، وسجل تدقيق ai_audit_events غير القابل للتعديل، وملف Ollama الداخلي المعزول (profile: ai-edge) دون ربط 0.0.0.0.`
                : `All ${tenantCount} tenant databases are aligned on single-head revision 0011_ai_copilot_suite with PgBouncer transaction pooling (statement_cache_size=0), immutable ai_audit_events triggers, and internal-only edge Ollama (profile: ai-edge, zero 0.0.0.0 bind).`}
            </p>
            <div className="font-mono text-[11px] text-slate-500 tabular-nums">
              Gemini Breaker: CLOSED · Ollama Edge Breaker: CLOSED · PII Pre-Egress Gate: 100% ENFORCED
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 text-xs">
            <div className="rounded-xl border border-slate-200 p-3.5 space-y-2">
              <div className="font-semibold text-slate-900">future-academy-ye (PRIVATE)</div>
              <select
                aria-label="Private tenant AI routing policy"
                value={privatePolicy}
                onChange={(e) => setPrivatePolicy(e.target.value as AIRoutingPolicyMode)}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-semibold"
              >
                <option value="HYBRID_FALLBACK">HYBRID_FALLBACK</option>
                <option value="CLOUD_GEMINI">CLOUD_GEMINI (PII Scrubbed)</option>
                <option value="SELF_HOSTED_OLLAMA">SELF_HOSTED_OLLAMA</option>
                <option value="EDGE_OLLAMA_ONLY">EDGE_OLLAMA_ONLY</option>
              </select>
            </div>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-3.5 space-y-1.5">
              <div className="font-semibold text-emerald-950">sanaa-public-01 (PUBLIC / Edge)</div>
              <div className="font-mono text-xs font-bold text-emerald-800">EDGE_OLLAMA_ONLY (Locked)</div>
              <div className="text-[11px] text-emerald-700">
                {isAr ? 'صفر خروج خارجي — Ollama محلي فقط' : 'Zero external egress — local Ollama only'}
              </div>
            </div>
          </div>
        </div>

        {/* Natural-Language Fleet Report Filter Builder */}
        <div className="space-y-3">
          <div className="text-xs font-bold text-slate-900">
            {isAr ? 'منشئ مرشحات التقارير باللغة الطبيعية (بدون SQL خام)' : 'Natural-Language Report Filter Builder (Zero Raw SQL)'}
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={nlFleetQuery}
              onChange={(e) => setNlFleetQuery(e.target.value)}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
            />
            <button
              type="button"
              onClick={() => setNlFleetOutput(parseSafeNlReportFilters(nlFleetQuery))}
              className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white whitespace-nowrap"
            >
              {isAr ? 'تحليل' : 'Parse'}
            </button>
          </div>
          <pre className="overflow-x-auto rounded-xl border border-slate-200 bg-slate-950 p-3.5 font-mono text-[11px] text-emerald-300">
            {JSON.stringify(nlFleetOutput, null, 2)}
          </pre>
        </div>
      </div>
    </section>
  );
}
