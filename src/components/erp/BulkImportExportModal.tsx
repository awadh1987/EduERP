import { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  RotateCcw,
  Upload,
  X,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  BULK_ENTITY_COLUMNS,
  BULK_ENTITY_SAMPLE_CSV,
  parseImportTextToRows,
  serializeExportContent,
  validateBulkImportRows,
  type BulkDryRunResult,
  type BulkEntityType,
  type BulkExportFormat,
  type BulkImportFormat,
} from '../../utils/phaseE2WorkspaceLogic';

interface BulkImportExportModalProps {
  isOpen: boolean;
  onClose: () => void;
  locale: PortalLocale;
  entityType: BulkEntityType;
  onChangeEntity?: (next: BulkEntityType) => void;
  onCommitted?: (entityType: BulkEntityType, committedCount: number) => void;
}

const ENTITY_LABELS: Record<BulkEntityType, { ar: string; en: string }> = {
  STUDENTS: { ar: 'الطلاب', en: 'Students' },
  GUARDIANS: { ar: 'أولياء الأمور', en: 'Guardians' },
  GRADES: { ar: 'الدرجات', en: 'Grades' },
  FEES: { ar: 'الرسوم المالية', en: 'Fees' },
  STAFF: { ar: 'الكادر الوظيفي', en: 'Staff' },
  TIMETABLES: { ar: 'الجداول الدراسية', en: 'Timetables' },
  EXAM_ROSTER: { ar: 'كشف الاختبارات عن بُعد', en: 'Exam Roster' },
  MINISTRY_INTAKE: { ar: 'دفعة القبول الوزاري', en: 'Ministry Intake' },
};

export function BulkImportExportModal({
  isOpen,
  onClose,
  locale,
  entityType,
  onChangeEntity,
  onCommitted,
}: BulkImportExportModalProps) {
  const isAr = locale === 'ar';
  const [activeEntity, setActiveEntity] = useState<BulkEntityType>(entityType);
  const [importFormat, setImportFormat] = useState<BulkImportFormat>('CSV');
  const [rawInput, setRawInput] = useState<string>(BULK_ENTITY_SAMPLE_CSV[entityType]);
  const [parsedRows, setParsedRows] = useState<Record<string, string>[]>([]);
  const [dryRunResult, setDryRunResult] = useState<BulkDryRunResult | null>(null);
  const [commitStatus, setCommitStatus] = useState<'IDLE' | 'COMMITTED' | 'ROLLED_BACK'>('IDLE');
  const [exportNotice, setExportNotice] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);

  if (!isOpen) return null;

  const currentEntity = onChangeEntity ? entityType : activeEntity;
  const cols = BULK_ENTITY_COLUMNS[currentEntity];

  function handleEntitySwitch(next: BulkEntityType) {
    setActiveEntity(next);
    onChangeEntity?.(next);
    setRawInput(BULK_ENTITY_SAMPLE_CSV[next]);
    setParsedRows([]);
    setDryRunResult(null);
    setCommitStatus('IDLE');
    setParseError(null);
  }

  function handleLoadSampleWithErrors() {
    const base = BULK_ENTITY_SAMPLE_CSV[currentEntity];
    const brokenRow =
      currentEntity === 'GRADES'
        ? '\nSTU-2026-999,MATH-10,2026-T1,145'
        : currentEntity === 'FEES'
          ? '\nSTU-2026-999,TUITION-T1,-50,INVALID'
          : currentEntity === 'STAFF'
            ? '\nEMP-099,موظف اختباري,TEACHER,bad-email'
            : currentEntity === 'TIMETABLES'
              ? '\nG10-A,INVALID_DAY,19,MATH-10,EMP-041'
              : currentEntity === 'EXAM_ROSTER'
                ? '\nEXM-2026-G10-MATH,STU-2026-101,G10,360,A-09'
                : currentEntity === 'MINISTRY_INTAKE'
                  ? '\nMOE-2026-9001,طالب مكرر,Duplicate Student,G10,Z1,123'
                  : '\n,,,';
    setImportFormat('CSV');
    setRawInput(base + brokenRow);
    setDryRunResult(null);
    setCommitStatus('IDLE');
  }

  function handleDryRunValidate() {
    setParseError(null);
    setCommitStatus('IDLE');
    try {
      const rows = parseImportTextToRows(importFormat, rawInput);
      setParsedRows(rows);
      const report = validateBulkImportRows(currentEntity, rows);
      setDryRunResult(report);
    } catch (err) {
      setParseError(err instanceof Error ? err.message : 'Unable to parse import payload.');
    }
  }

  function handleAtomicCommit() {
    if (!dryRunResult) {
      handleDryRunValidate();
      return;
    }
    if (!dryRunResult.canCommit) {
      setCommitStatus('ROLLED_BACK');
      return;
    }
    setCommitStatus('COMMITTED');
    onCommitted?.(currentEntity, dryRunResult.validRows);
  }

  function handleExport(format: BulkExportFormat) {
    const sampleRows =
      parsedRows.length > 0
        ? parsedRows
        : parseImportTextToRows('CSV', BULK_ENTITY_SAMPLE_CSV[currentEntity]);
    const payload = serializeExportContent(currentEntity, sampleRows, format);
    try {
      const blob = new Blob([payload.content], { type: payload.mimeType });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = payload.filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      // Headless fallback
    }
    setExportNotice(
      isAr
        ? `تم تصدير ${sampleRows.length} سجل بصيغة ${format} مع تعقيم صيغ الجداول.`
        : `Exported ${sampleRows.length} sanitized ${currentEntity} rows as ${format}.`,
    );
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={isAr ? 'الاستيراد والتصدير الجماعي' : 'Bulk Import & Export'}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      onClick={onClose}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <FileSpreadsheet className="h-5 w-5 text-slate-700" aria-hidden="true" />
            <div>
              <h2 className="font-display text-base font-bold text-slate-900">
                {isAr
                  ? `الاستيراد والتصدير الجماعي — ${ENTITY_LABELS[currentEntity].ar}`
                  : `Bulk Import & Export — ${ENTITY_LABELS[currentEntity].en}`}
              </h2>
              <p className="text-xs text-slate-500">
                {isAr
                  ? 'يدعم XLSX و CSV و JSON و PDF مع فحص تجريبي (Dry-Run) وتراجع ذري تلقائي عند أي خطأ.'
                  : 'Supports XLSX, CSV, JSON, and PDF with dry-run row validation & atomic rollback.'}
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-6">
          {/* Entity Switcher + Export Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1.5">
              {(Object.keys(ENTITY_LABELS) as BulkEntityType[]).map((ent) => (
                <button
                  key={ent}
                  type="button"
                  onClick={() => handleEntitySwitch(ent)}
                  className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold ${
                    currentEntity === ent
                      ? 'border-slate-900 bg-slate-900 text-white'
                      : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  {isAr ? ENTITY_LABELS[ent].ar : ENTITY_LABELS[ent].en}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-xs font-semibold text-slate-500">
                {isAr ? 'تصدير:' : 'Export:'}
              </span>
              {(['XLSX', 'CSV', 'JSON', 'PDF'] as BulkExportFormat[]).map((fmt) => (
                <button
                  key={fmt}
                  type="button"
                  onClick={() => handleExport(fmt)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                >
                  <Download className="h-3 w-3" aria-hidden="true" />
                  <span>{fmt}</span>
                </button>
              ))}
            </div>
          </div>

          {exportNotice && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{exportNotice}</span>
            </div>
          )}

          {/* Import Controls */}
          <div className="space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <label className="text-xs font-semibold text-slate-700">
                  {isAr ? 'صيغة الاستيراد:' : 'Import Format:'}
                </label>
                {(['CSV', 'XLSX', 'JSON'] as BulkImportFormat[]).map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => setImportFormat(fmt)}
                    className={`rounded-md border px-2.5 py-1 text-xs font-semibold ${
                      importFormat === fmt
                        ? 'border-slate-900 bg-slate-100 text-slate-900'
                        : 'border-slate-200 text-slate-600'
                    }`}
                  >
                    {fmt}
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setImportFormat('CSV');
                    setRawInput(BULK_ENTITY_SAMPLE_CSV[currentEntity]);
                    setDryRunResult(null);
                    setCommitStatus('IDLE');
                  }}
                  className="text-xs font-semibold text-slate-600 hover:underline"
                >
                  {isAr ? 'تحميل نموذج صحيح' : 'Load Valid Template'}
                </button>
                <button
                  type="button"
                  onClick={handleLoadSampleWithErrors}
                  className="text-xs font-semibold text-amber-700 hover:underline"
                >
                  {isAr ? 'اختبار صف به خطأ (Rollback)' : 'Test Invalid Row (Rollback)'}
                </button>
              </div>
            </div>

            <textarea
              rows={5}
              dir="ltr"
              value={rawInput}
              onChange={(e) => setRawInput(e.target.value)}
              className="w-full rounded-xl border border-slate-300 p-3 font-mono text-xs text-slate-800 focus:border-slate-900 focus:outline-none"
            />
            <div className="text-[11px] text-slate-500">
              {isAr ? 'الأعمدة المطلوبة:' : 'Required columns:'}{' '}
              <span className="font-mono font-semibold text-slate-700">{cols.join(', ')}</span>
            </div>
          </div>

          {parseError && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {parseError}
            </div>
          )}

          {/* Dry-Run Validation Report & Row Highlighting */}
          {dryRunResult && (
            <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-bold text-slate-900">
                  {isAr ? 'نتائج الفحص التجريبي (Dry-Run)' : 'Dry-Run Validation Summary'}
                </div>
                <div className="flex items-center gap-3 text-xs font-semibold tabular-nums">
                  <span className="text-slate-700">
                    {isAr ? `الإجمالي: ${dryRunResult.totalRows}` : `Total: ${dryRunResult.totalRows}`}
                  </span>
                  <span className="text-emerald-700">
                    {isAr ? `سليم: ${dryRunResult.validRows}` : `Valid: ${dryRunResult.validRows}`}
                  </span>
                  <span className={dryRunResult.errorRows > 0 ? 'text-rose-700' : 'text-slate-500'}>
                    {isAr ? `أخطاء: ${dryRunResult.errorRows}` : `Errors: ${dryRunResult.errorRows}`}
                  </span>
                </div>
              </div>

              {dryRunResult.atomicRollbackTriggered && (
                <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-900">
                  <RotateCcw className="h-4 w-4 shrink-0 mt-0.5 text-rose-600" aria-hidden="true" />
                  <span>
                    {isAr
                      ? 'سياسة التراجع الذري (Atomic Rollback): وجود أي صف غير صالح يمنع حفظ أي صف جزئياً حتى تصحيح جميع الأخطاء أدناه.'
                      : 'Atomic Rollback Guard Active: Any invalid row blocks partial commits (0 rows written) until all highlighted errors below are fixed.'}
                  </span>
                </div>
              )}

              {/* Highlighted Rows Table */}
              <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
                <table className="w-full text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-3 py-2 text-start font-semibold">#</th>
                      {cols.map((c) => (
                        <th key={c} className="px-3 py-2 text-start font-mono font-semibold">
                          {c}
                        </th>
                      ))}
                      <th className="px-3 py-2 text-start font-semibold">
                        {isAr ? 'حالة الفحص' : 'Validation'}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {parsedRows.map((row, idx) => {
                      const rowNo = idx + 1;
                      const rowErrors = dryRunResult.errors.filter((e) => e.rowIndex === rowNo);
                      const hasError = rowErrors.length > 0;
                      return (
                        <tr
                          key={rowNo}
                          className={hasError ? 'bg-rose-50/80 text-rose-900' : 'bg-emerald-50/30'}
                        >
                          <td className="px-3 py-2 font-mono font-semibold">{rowNo}</td>
                          {cols.map((c) => (
                            <td key={c} className="px-3 py-2 font-mono">
                              {row[c] || <span className="text-rose-500 italic">—</span>}
                            </td>
                          ))}
                          <td className="px-3 py-2">
                            {hasError ? (
                              <span className="inline-flex items-center gap-1 font-semibold text-rose-700">
                                <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                                {isAr ? rowErrors[0].messageAr : rowErrors[0].messageEn}
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 font-semibold text-emerald-700">
                                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                                {isAr ? 'جاهز للحفظ' : 'Valid'}
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {commitStatus === 'COMMITTED' && dryRunResult && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-900">
              <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" aria-hidden="true" />
              <span>
                {isAr
                  ? `تم اعتماد وحفظ ${dryRunResult.validRows} صفوف بنجاح داخل معاملة واحدة.`
                  : `Atomically committed ${dryRunResult.validRows} verified rows in a single transaction.`}
              </span>
            </div>
          )}

          {commitStatus === 'ROLLED_BACK' && (
            <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-semibold text-rose-900">
              <RotateCcw className="h-4 w-4 text-rose-600 shrink-0" aria-hidden="true" />
              <span>
                {isAr
                  ? 'تم التراجع الذري الكامل (Rolled Back — 0 صفوف محفوظة) بسبب وجود أخطاء في البيانات.'
                  : 'Transaction rolled back atomically (0 rows committed) due to row validation errors.'}
              </span>
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            {isAr ? 'إغلاق' : 'Close'}
          </button>
          <button
            type="button"
            onClick={handleDryRunValidate}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-900 bg-white px-4 py-2 text-xs font-semibold text-slate-900 hover:bg-slate-100"
          >
            <Upload className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'فحص تجريبي (Dry-Run)' : 'Run Dry-Run Validation'}</span>
          </button>
          <button
            type="button"
            onClick={handleAtomicCommit}
            className="rounded-lg px-4 py-2 text-xs font-semibold text-white hover:opacity-90"
            style={{ backgroundColor: 'var(--brand-primary, #1E3A8A)' }}
          >
            {isAr ? 'اعتماد وحفظ ذري (Commit)' : 'Commit Import (Atomic)'}
          </button>
        </div>
      </div>
    </div>
  );
}
