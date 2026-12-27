import { useState } from 'react';
import {
  Barcode,
  BookOpen,
  CheckCircle2,
  FileAudio,
  FileText,
  Landmark,
  Link2,
  Plus,
  Search,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  buildLibraryFineGlJournal,
  INITIAL_LIBRARY_COLLECTIONS,
  INITIAL_LIBRARY_FINES,
  INITIAL_LIBRARY_ITEMS,
  validateDigitalLibraryAssetUrl,
  type BalancedGlJournalEntry,
  type LibraryCatalogItem,
  type LibraryFineItem,
  type LibraryScopeType,
} from '../../utils/phaseE4CampusLifeLogic';

interface MultiScopeLibraryPanelProps {
  locale: PortalLocale;
  tenantSlug: string;
  onJumpToCurricula?: () => void;
  onJumpToRemoteExams?: () => void;
}

const SCOPE_LABELS: Record<LibraryScopeType | 'ALL', { ar: string; en: string }> = {
  ALL: { ar: 'كل النطاقات', en: 'All Scopes' },
  TENANT: { ar: 'المكتبة المركزية', en: 'Tenant Central' },
  CAMPUS: { ar: 'مكتبة الفرع', en: 'Campus Library' },
  GRADE: { ar: 'مكتبة الصف (PRE0–PhD)', en: 'Grade Shelf (PRE0–PhD)' },
  DIGITAL: { ar: 'المكتبة الرقمية E-Library', en: 'Digital E-Library' },
};

export function MultiScopeLibraryPanel({
  locale,
  tenantSlug,
  onJumpToCurricula,
  onJumpToRemoteExams,
}: MultiScopeLibraryPanelProps) {
  const isAr = locale === 'ar';
  const [scopeFilter, setScopeFilter] = useState<LibraryScopeType | 'ALL'>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [items, setItems] = useState<LibraryCatalogItem[]>(INITIAL_LIBRARY_ITEMS);
  const [fines, setFines] = useState<LibraryFineItem[]>(INITIAL_LIBRARY_FINES);
  const [lastGlJournal, setLastGlJournal] = useState<BalancedGlJournalEntry | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Quick Catalog Form
  const [showAddForm, setShowAddForm] = useState(false);
  const [newTitleEn, setNewTitleEn] = useState('');
  const [newTitleAr, setNewTitleAr] = useState('');
  const [newIsbn, setNewIsbn] = useState('978-9953-99-100-4');
  const [newDdc, setNewDdc] = useState('510.71');
  const [newScope, setNewScope] = useState<LibraryScopeType>('DIGITAL');
  const [newGrade, setNewGrade] = useState('G10');
  const [newDigitalUrl, setNewDigitalUrl] = useState(`/media/${tenantSlug}/library/calculus-workbook.pdf`);

  const filteredItems = items.filter((item) => {
    if (scopeFilter !== 'ALL' && item.scopeType !== scopeFilter) return false;
    const q = searchQuery.trim().toLowerCase();
    if (!q) return true;
    return (
      item.titleEn.toLowerCase().includes(q) ||
      item.titleAr.toLowerCase().includes(q) ||
      item.isbn.toLowerCase().includes(q) ||
      item.barcode.toLowerCase().includes(q) ||
      item.ddcCode.toLowerCase().includes(q)
    );
  });

  function handleCheckoutCopy(itemId: string) {
    setItems((prev) =>
      prev.map((it) =>
        it.id === itemId && it.availableCopies > 0
          ? { ...it, availableCopies: it.scopeType === 'DIGITAL' ? it.availableCopies : it.availableCopies - 1 }
          : it,
      ),
    );
    setNotice(
      isAr
        ? 'تم تسجيل الإعارة بالباركود وتحديث توفر النسخ.'
        : 'Barcode loan recorded and copy availability updated.',
    );
  }

  function handlePostFineToGl(fineId: string) {
    const fine = fines.find((f) => f.id === fineId);
    if (!fine || fine.postedToGl) return;
    const result = buildLibraryFineGlJournal(fine);
    if (!result.ok) {
      setNotice(result.error);
      return;
    }
    setFines((prev) =>
      prev.map((f) =>
        f.id === fineId
          ? {
              ...f,
              postedToGl: true,
              glJournalRef: result.journal.journalRef,
              studentInvoiceRef: result.studentInvoiceRef,
            }
          : f,
      ),
    );
    setLastGlJournal(result.journal);
    setNotice(
      isAr
        ? `تم ترحيل الغرامة (${fine.amountYer.toLocaleString()} ر.ي) إلى فاتورة الطالب ${result.studentInvoiceRef} والقيد المتوازن (مدين 1200 / دائن 4150).`
        : `Posted overdue fine (${fine.amountYer.toLocaleString()} YER) to Student Invoice ${result.studentInvoiceRef} & balanced GL (DR 1200 / CR 4150).`,
    );
  }

  function handleAddCatalogItem() {
    if (!newTitleEn.trim() || !newTitleAr.trim()) return;
    if (newScope === 'DIGITAL' && !validateDigitalLibraryAssetUrl(newDigitalUrl, tenantSlug)) {
      setNotice(
        isAr
          ? `يجب أن يكون رابط الملف الرقمي داخل /media/${tenantSlug}/ بامتداد PDF أو ePub أو MP3 أو MP4.`
          : `Digital asset URL must stay inside /media/${tenantSlug}/ with an allowlisted format (.pdf, .epub, .mp3, .mp4).`,
      );
      return;
    }
    const created: LibraryCatalogItem = {
      id: `item-${Date.now()}`,
      collectionId: newScope === 'DIGITAL' ? 'col-digital' : 'col-grade-g10',
      scopeType: newScope,
      isbn: newIsbn.trim() || '978-0-00-000000-0',
      ddcCode: newDdc.trim() || '000',
      marcTag: newScope === 'DIGITAL' ? 'MARC 856$u /media/elib' : 'MARC 082$a',
      barcode: `BC-${newGrade}-${String(items.length + 501)}`,
      titleAr: newTitleAr.trim(),
      titleEn: newTitleEn.trim(),
      authorEn: 'Faculty Press',
      gradeCode: newScope === 'GRADE' || newScope === 'DIGITAL' ? newGrade : null,
      availableCopies: newScope === 'DIGITAL' ? 999 : 10,
      totalCopies: newScope === 'DIGITAL' ? 999 : 10,
      digitalAssetUrl: newScope === 'DIGITAL' ? newDigitalUrl.trim() : undefined,
      digitalFormat: newScope === 'DIGITAL' ? 'PDF' : undefined,
      linkedCurriculumUnit: 'CURR-G10-MATH-U2',
    };
    setItems((prev) => [created, ...prev]);
    setNewTitleEn('');
    setNewTitleAr('');
    setShowAddForm(false);
    setNotice(
      isAr ? 'تمت فهرسة المرجع الجديد وفق DDC/MARC بنجاح.' : 'Cataloged new DDC/MARC item successfully.',
    );
  }

  return (
    <div className="space-y-6">
      {/* Header & Collections Strip */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
          <div>
            <h2 className="font-display text-lg font-bold text-slate-900">
              {isAr
                ? 'المكتبات متعددة النطاق والمكتبة الرقمية (DDC / MARC)'
                : 'Multi-Scope Libraries & Digital E-Library (DDC / MARC)'}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {isAr
                ? 'مكتبة مركزية للمؤسسة · مكتبات الفروع · أرفف الصفوف (PRE0–PG-PHD) · أصول رقمية محصورة في /media/ · ترحيل تلقائي للغرامات إلى الأستاذ العام.'
                : 'Tenant central · Campus branches · Grade shelves (PRE0–PG-PHD) · /media/-confined digital assets · automated GL overdue fine posting.'}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowAddForm((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white whitespace-nowrap shrink-0"
            style={{ backgroundColor: 'var(--brand-primary)' }}
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'فهرسة كتاب / أصل رقمي' : 'Catalog Item / E-Asset'}</span>
          </button>
        </div>

        {/* Scope Collections Summary */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {INITIAL_LIBRARY_COLLECTIONS.map((col) => (
            <button
              key={col.id}
              type="button"
              onClick={() => setScopeFilter(col.scopeType)}
              className={`rounded-lg border p-3.5 text-start transition ${
                scopeFilter === col.scopeType
                  ? 'border-slate-900 bg-slate-50'
                  : 'border-slate-200 bg-white hover:bg-slate-50'
              }`}
            >
              <div className="font-mono text-[11px] font-semibold text-slate-500">
                {col.scopeType}
                {col.gradeCode ? ` · ${col.gradeCode}` : col.campusCode ? ` · ${col.campusCode}` : ''}
              </div>
              <div className="mt-1 text-xs font-bold text-slate-900 line-clamp-2">
                {isAr ? col.nameAr : col.nameEn}
              </div>
              <div className="mt-2 font-mono text-sm font-bold text-slate-800 tabular-nums">
                {col.itemCount.toLocaleString()} {isAr ? 'عنوان' : 'titles'}
              </div>
            </button>
          ))}
        </div>

        {notice && (
          <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-semibold text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            <span>{notice}</span>
          </div>
        )}

        {showAddForm && (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3">
            <div className="text-xs font-bold text-slate-900">
              {isAr ? 'إضافة سجل فهرسة DDC/MARC جديد' : 'Add New DDC/MARC Catalog Entry'}
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <input
                type="text"
                placeholder={isAr ? 'العنوان بالعربية' : 'Title (Arabic)'}
                value={newTitleAr}
                onChange={(e) => setNewTitleAr(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              />
              <input
                type="text"
                placeholder={isAr ? 'العنوان بالإنجليزية' : 'Title (English)'}
                value={newTitleEn}
                onChange={(e) => setNewTitleEn(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              />
              <select
                value={newScope}
                onChange={(e) => setNewScope(e.target.value as LibraryScopeType)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                <option value="TENANT">TENANT</option>
                <option value="CAMPUS">CAMPUS</option>
                <option value="GRADE">GRADE (PRE0–PG-PHD)</option>
                <option value="DIGITAL">DIGITAL E-LIBRARY</option>
              </select>
              <input
                type="text"
                dir="ltr"
                value={newIsbn}
                onChange={(e) => setNewIsbn(e.target.value)}
                placeholder="ISBN"
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs"
              />
              <input
                type="text"
                dir="ltr"
                value={newDdc}
                onChange={(e) => setNewDdc(e.target.value)}
                placeholder="DDC (e.g. 512.007)"
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs"
              />
              <input
                type="text"
                dir="ltr"
                value={newGrade}
                onChange={(e) => setNewGrade(e.target.value)}
                placeholder="Grade (G10, PG-PHD)"
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs"
              />
              {newScope === 'DIGITAL' && (
                <input
                  type="text"
                  dir="ltr"
                  value={newDigitalUrl}
                  onChange={(e) => setNewDigitalUrl(e.target.value)}
                  className="sm:col-span-3 rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs"
                />
              )}
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowAddForm(false)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700"
              >
                {isAr ? 'إلغاء' : 'Cancel'}
              </button>
              <button
                type="button"
                onClick={handleAddCatalogItem}
                className="rounded-lg px-3.5 py-1.5 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                {isAr ? 'حفظ في الفهرس' : 'Save Catalog Entry'}
              </button>
            </div>
          </div>
        )}

        {/* Filter & Search Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-1.5">
            {(['ALL', 'TENANT', 'CAMPUS', 'GRADE', 'DIGITAL'] as const).map((sc) => (
              <button
                key={sc}
                type="button"
                onClick={() => setScopeFilter(sc)}
                className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold whitespace-nowrap ${
                  scopeFilter === sc
                    ? 'border-slate-900 bg-slate-900 text-white'
                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                {isAr ? SCOPE_LABELS[sc].ar : SCOPE_LABELS[sc].en}
              </button>
            ))}
          </div>
          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute top-2.5 start-3 h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={isAr ? 'بحث بالعنوان أو ISBN أو DDC...' : 'Search title, ISBN, DDC, barcode...'}
              className="w-full rounded-lg border border-slate-300 py-2 ps-8 pe-3 text-xs focus:border-slate-900 focus:outline-none"
            />
          </div>
        </div>

        {/* Catalog Table */}
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="border-y border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="py-2.5 px-3 text-start font-semibold">{isAr ? 'المرجع / المؤلف' : 'Title & Author'}</th>
                <th className="py-2.5 px-3 text-start font-semibold">DDC / MARC / ISBN</th>
                <th className="py-2.5 px-3 text-start font-semibold">{isAr ? 'الربط بالمنهج والاختبار' : 'Curriculum / Exam Link'}</th>
                <th className="py-2.5 px-3 text-start font-semibold">{isAr ? 'التوفر / الأصول' : 'Availability / Asset'}</th>
                <th className="py-2.5 px-3 text-end font-semibold">{isAr ? 'إجراء' : 'Circulation'}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredItems.map((item) => (
                <tr key={item.id} className="hover:bg-slate-50/60">
                  <td className="py-3 px-3">
                    <div className="font-semibold text-slate-900">
                      {isAr ? item.titleAr : item.titleEn}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      {item.authorEn} · <span className="font-mono">{item.scopeType}</span>
                      {item.gradeCode ? ` · ${item.gradeCode}` : ''}
                    </div>
                  </td>
                  <td className="py-3 px-3 font-mono text-[11px] text-slate-700">
                    <div>DDC {item.ddcCode} · {item.barcode}</div>
                    <div className="text-slate-500">{item.isbn} · {item.marcTag}</div>
                  </td>
                  <td className="py-3 px-3 text-[11px]">
                    {item.linkedCurriculumUnit ? (
                      <div className="space-y-1">
                        <button
                          type="button"
                          onClick={onJumpToCurricula}
                          className="inline-flex items-center gap-1 font-mono font-semibold text-sky-700 hover:underline"
                        >
                          <Link2 className="h-3 w-3" aria-hidden="true" />
                          <span>{item.linkedCurriculumUnit}</span>
                        </button>
                        {item.linkedExamCode && (
                          <div>
                            <button
                              type="button"
                              onClick={onJumpToRemoteExams}
                              className="inline-flex items-center gap-1 font-mono font-semibold text-indigo-700 hover:underline"
                            >
                              <BookOpen className="h-3 w-3" aria-hidden="true" />
                              <span>{item.linkedExamCode}</span>
                            </button>
                          </div>
                        )}
                      </div>
                    ) : (
                      <span className="text-slate-400">—</span>
                    )}
                  </td>
                  <td className="py-3 px-3">
                    {item.digitalAssetUrl ? (
                      <div className="space-y-0.5">
                        <div className="inline-flex items-center gap-1 font-semibold text-emerald-700">
                          {item.digitalFormat === 'AUDIO' ? (
                            <FileAudio className="h-3.5 w-3.5" aria-hidden="true" />
                          ) : (
                            <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          <span>{item.digitalFormat} · /media/</span>
                        </div>
                        <div dir="ltr" className="font-mono text-[10px] text-slate-500 truncate max-w-[180px]">
                          {item.digitalAssetUrl}
                        </div>
                      </div>
                    ) : (
                      <span className="font-mono font-semibold text-slate-800 tabular-nums">
                        {item.availableCopies} / {item.totalCopies} {isAr ? 'نسخة' : 'copies'}
                      </span>
                    )}
                  </td>
                  <td className="py-3 px-3 text-end">
                    <button
                      type="button"
                      onClick={() => handleCheckoutCopy(item.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
                    >
                      <Barcode className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>
                        {item.scopeType === 'DIGITAL'
                          ? isAr
                            ? 'فتح القارئ الرقمي'
                            : 'Open E-Reader'
                          : isAr
                            ? 'إعارة بالباركود'
                            : 'Barcode Issue'}
                      </span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Automated Overdue Fines -> Student Invoices & Balanced Double-Entry GL */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
          <div>
            <h3 className="font-display text-base font-bold text-slate-900">
              {isAr
                ? 'غرامات التأخير والترحيل التلقائي لفواتير الطلاب والأستاذ العام'
                : 'Overdue Fines → Student Invoices & Balanced GL (DR 1200 / CR 4150)'}
            </h3>
            <p className="text-xs text-slate-500">
              {isAr
                ? 'كل ترحيل غرامة ينشئ قيداً محاسبياً مزدوجاً متوازناً ويسجل في سجل التدقيق غير القابل للتعديل.'
                : 'Each fine posting generates a balanced Double-Entry journal and triggers an append-only audit log entry.'}
            </p>
          </div>
          <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold text-slate-600">
            <Landmark className="h-4 w-4 text-slate-500" aria-hidden="true" />
            <span>DR 1200 AR / CR 4150 Fine Rev</span>
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="border-b border-slate-200 text-slate-500">
              <tr>
                <th className="py-2 text-start font-semibold">{isAr ? 'مرجع الإعارة' : 'Loan Ref'}</th>
                <th className="py-2 text-start font-semibold">{isAr ? 'الطالب' : 'Student'}</th>
                <th className="py-2 text-start font-semibold">{isAr ? 'الكتاب' : 'Book'}</th>
                <th className="py-2 text-start font-semibold">{isAr ? 'أيام التأخير' : 'Overdue'}</th>
                <th className="py-2 text-end font-semibold">{isAr ? 'الغرامة (YER)' : 'Fine (YER)'}</th>
                <th className="py-2 text-end font-semibold">{isAr ? 'الترحيل المحاسبي' : 'GL / Invoice'}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {fines.map((fine) => (
                <tr key={fine.id}>
                  <td className="py-2.5 font-mono font-semibold text-slate-800">{fine.loanRef}</td>
                  <td className="py-2.5 text-slate-800">
                    {isAr ? fine.studentNameAr : fine.studentNameEn}
                    <span className="ms-1.5 font-mono text-[11px] text-slate-500">({fine.studentNo})</span>
                  </td>
                  <td className="py-2.5 text-slate-600">{isAr ? fine.bookTitleAr : fine.bookTitleEn}</td>
                  <td className="py-2.5 font-mono text-amber-700 tabular-nums">
                    {fine.daysOverdue} {isAr ? 'أيام' : 'days'}
                  </td>
                  <td className="py-2.5 text-end font-mono font-bold text-slate-900 tabular-nums">
                    {fine.amountYer.toLocaleString()} YER
                  </td>
                  <td className="py-2.5 text-end">
                    {fine.postedToGl ? (
                      <span className="font-mono text-[11px] font-semibold text-emerald-700">
                        {fine.glJournalRef} · {fine.studentInvoiceRef}
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => handlePostFineToGl(fine.id)}
                        className="rounded-lg px-3 py-1.5 text-[11px] font-semibold text-white whitespace-nowrap"
                        style={{ backgroundColor: 'var(--brand-primary)' }}
                      >
                        {isAr ? 'ترحيل إلى الفاتورة والأستاذ العام' : 'Post to Invoice & GL'}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {lastGlJournal && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 font-mono font-bold text-emerald-900">
              <span>{lastGlJournal.journalRef} — {lastGlJournal.memo}</span>
              <span>
                DR {lastGlJournal.totalDebit.toLocaleString()} = CR {lastGlJournal.totalCredit.toLocaleString()} {lastGlJournal.currency}
              </span>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
