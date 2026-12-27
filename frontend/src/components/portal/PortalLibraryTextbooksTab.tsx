"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import BookDocumentPreviewModal, {
  type PreviewableDocument,
} from "@/components/shared/BookDocumentPreviewModal";

interface PortalLibraryTextbooksTabProps {
  studentId?: string | null;
  isAr: boolean;
  locale: "ar" | "en";
}

interface OpacCollection {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  loan_days_default: number;
  is_digital_enabled: boolean;
}

interface OpacBook {
  id: string;
  collection_id: string;
  collection_en?: string;
  collection_ar?: string;
  ddc_call_number: string;
  isbn_13: string | null;
  title_en: string;
  title_ar: string;
  author_name: string;
  language: string;
  media_type: string;
  cover_image_url: string | null;
  has_digital_ebook: boolean;
  stream_url: string | null;
  digital_mime_type: string | null;
  digital_original_filename: string | null;
  digital_page_count: number | null;
  is_downloadable: boolean;
  summary_en: string | null;
  summary_ar: string | null;
  total_copies: number;
  available_copies: number;
}

interface PortalLoan {
  id: string;
  barcode: string;
  title_en: string;
  title_ar: string;
  author_name: string;
  due_date: string;
  overdue_days: number;
  fine_amount: number;
  status: string;
}

interface PortalFine {
  id: string;
  amount: number;
  currency_code: string;
  status: string;
  created_at: string;
}

interface PortalReservation {
  id: string;
  item_id: string;
  title_en: string;
  title_ar: string;
  queue_position: number;
  status: string;
  expires_at: string | null;
}

interface IssuedTextbookDist {
  id: string;
  distribution_no: string;
  kit_code: string;
  kit_name_en: string;
  kit_name_ar: string;
  is_returnable: boolean;
  academic_year_code: string;
  grade_name_en: string;
  grade_name_ar: string;
  status: string;
  issue_condition: string;
  return_condition: string | null;
  items_json: Array<{
    sku: string;
    name_en: string;
    name_ar: string;
    issued_qty: number;
    returned_qty: number;
  }>;
  issued_at: string;
  receipt_pdf_url: string;
}

export default function PortalLibraryTextbooksTab({
  studentId,
  isAr,
  locale,
}: PortalLibraryTextbooksTabProps) {
  const [subTab, setSubTab] = useState<"opac" | "my_loans" | "my_textbooks">("opac");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [colFilter, setColFilter] = useState("");
  const [digitalOnly, setDigitalOnly] = useState(false);

  const [collections, setCollections] = useState<OpacCollection[]>([]);
  const [books, setBooks] = useState<OpacBook[]>([]);
  const [loans, setLoans] = useState<PortalLoan[]>([]);
  const [fines, setFines] = useState<PortalFine[]>([]);
  const [reservations, setReservations] = useState<PortalReservation[]>([]);
  const [distributions, setDistributions] = useState<IssuedTextbookDist[]>([]);
  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (query.trim()) qs.set("q", query.trim());
      if (colFilter) qs.set("collection_id", colFilter);
      if (digitalOnly) qs.set("digital_only", "true");
      const sidQs = studentId ? `?student_id=${encodeURIComponent(studentId)}` : "";

      const [opacRes, actRes, txtRes] = await Promise.all([
        clientApiFetch<{ collections: OpacCollection[]; items: OpacBook[] }>(
          `/api/v1/library/portal/opac?${qs.toString()}`,
          { locale },
        ).catch(() => ({ collections: [], items: [] })),
        clientApiFetch<{ loans: PortalLoan[]; fines: PortalFine[]; reservations: PortalReservation[] }>(
          `/api/v1/library/portal/my-activity${sidQs}`,
          { locale },
        ).catch(() => ({ loans: [], fines: [], reservations: [] })),
        clientApiFetch<{ distributions: IssuedTextbookDist[] }>(
          `/api/v1/operations/portal/my-textbooks${sidQs}`,
          { locale },
        ).catch(() => ({ distributions: [] })),
      ]);

      setCollections(opacRes.collections || []);
      setBooks(opacRes.items || []);
      setLoans(actRes.loans || []);
      setFines(actRes.fines || []);
      setReservations(actRes.reservations || []);
      setDistributions(txtRes.distributions || []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load library OPAC.");
    } finally {
      setLoading(false);
    }
  }, [query, colFilter, digitalOnly, studentId, locale]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleReserve(bookId: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/library/portal/reservations", {
        method: "POST",
        locale,
        body: JSON.stringify({ item_id: bookId, student_id: studentId || null }),
      });
      setNotice(isAr ? "تم تسجيل حجز الكتاب بنجاح! سيظهر في قائمة حجوزاتي." : "Book reserved successfully! Check My Loans & Holds.");
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to place reservation.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelReservation(resId: string) {
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/library/portal/reservations/${resId}/cancel`, {
        method: "POST",
        locale,
      });
      setNotice(isAr ? "تم إلغاء الحجز." : "Reservation cancelled.");
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to cancel reservation.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="space-y-4">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}

      {/* Sub-Navigation */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap gap-1.5">
          {(
            [
              ["opac", "School Library OPAC", "فهرس المكتبة الرقمية والورقية", books.length],
              ["my_loans", "My Loans & Reservations", "إعاراتي وحجوزاتي", loans.length + reservations.length],
              ["my_textbooks", "My Issued Textbooks", "كتبي المدرسية المستلمة", distributions.length],
            ] as const
          ).map(([id, en, ar, cnt]) => (
            <button
              key={id}
              type="button"
              onClick={() => setSubTab(id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-bold ${
                subTab === id
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {isAr ? ar : en} ({cnt})
            </button>
          ))}
        </div>
      </div>

      {/* SUBTAB 1: SEARCHABLE OPAC & DIGITAL EBOOK READER */}
      {subTab === "opac" && (
        <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={isAr ? "ابحث في المكتبة بالعنوان أو المؤلف أو ISBN..." : "Search school library by title, author, or ISBN..."}
              className="min-w-[220px] flex-1 rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <select
              value={colFilter}
              onChange={(e) => setColFilter(e.target.value)}
              className="rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "كل المجموعات" : "All Collections"}</option>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>{isAr ? c.name_ar : c.name_en}</option>
              ))}
            </select>
            <label className="flex items-center gap-1.5 font-bold">
              <input type="checkbox" checked={digitalOnly} onChange={(e) => setDigitalOnly(e.target.checked)} />
              <span>📖 {isAr ? "الكتب الرقمية فقط" : "Digital eBooks Only"}</span>
            </label>
          </div>

          {loading ? (
            <div className="py-8 text-center text-xs text-slate-400">{isAr ? "جاري البحث في المكتبة..." : "Searching library catalog..."}</div>
          ) : books.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">
              {isAr ? "لا توجد كتب مطابقة لبحثك حالياً." : "No matching books found in the catalog."}
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {books.map((b) => (
                <div key={b.id} className="flex flex-col justify-between rounded-xl border p-3.5 text-xs dark:border-white/10">
                  <div className="flex gap-3">
                    <div className="h-24 w-16 shrink-0 overflow-hidden rounded-lg border bg-indigo-50 dark:border-white/10 dark:bg-indigo-950">
                      {b.cover_image_url ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={b.cover_image_url} alt={b.title_en} className="h-full w-full object-cover" />
                      ) : (
                        <div className="flex h-full items-center justify-center text-2xl">📚</div>
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap gap-1 text-[10px] font-bold">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          DDC {b.ddc_call_number}
                        </span>
                        <span className={`rounded px-1.5 py-0.5 ${b.available_copies > 0 ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"}`}>
                          {b.available_copies}/{b.total_copies} {isAr ? "متاح" : "avail"}
                        </span>
                      </div>
                      <h4 className="mt-1 line-clamp-2 font-extrabold">{isAr ? b.title_ar : b.title_en}</h4>
                      <div className="mt-0.5 text-[11px] text-slate-500">{b.author_name}</div>
                    </div>
                  </div>
                  <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t pt-2.5 dark:border-white/10">
                    {b.has_digital_ebook && b.stream_url && (
                      <button
                        type="button"
                        onClick={() =>
                          setPreviewDoc({
                            id: b.id,
                            title_en: b.title_en,
                            title_ar: b.title_ar,
                            resource_type: b.media_type,
                            original_filename: b.digital_original_filename || `${b.title_en}.pdf`,
                            mime_type: b.digital_mime_type || "application/pdf",
                            page_count: b.digital_page_count,
                            is_downloadable: b.is_downloadable,
                            stream_url: b.stream_url,
                          })
                        }
                        className="rounded-lg bg-indigo-600 px-2.5 py-1.5 font-bold text-white hover:bg-indigo-500"
                      >
                        📖 {isAr ? "قراءة الآن" : "Read eBook"}
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleReserve(b.id)}
                      className="rounded-lg border border-teal-200 bg-teal-50 px-2.5 py-1.5 font-bold text-teal-800 hover:bg-teal-100"
                    >
                      🔖 {isAr ? "حجز نسخة" : "Reserve"}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* SUBTAB 2: MY LOANS, FINES & RESERVATIONS */}
      {subTab === "my_loans" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
            <h3 className="text-sm font-extrabold">📚 {isAr ? "الكتب المستعارة حالياً والسابقة" : "My Library Loans"}</h3>
            {loans.length === 0 ? (
              <p className="mt-4 text-slate-400">{isAr ? "لا توجد إعارات مسجلة." : "No library loans found."}</p>
            ) : (
              <div className="mt-3 divide-y dark:divide-white/10">
                {loans.map((l) => (
                  <div key={l.id} className="flex items-center justify-between py-2.5">
                    <div>
                      <div className="font-bold">{isAr ? l.title_ar : l.title_en}</div>
                      <div className="font-mono text-[10px] text-slate-400">
                        {l.barcode} · {isAr ? "الاستحقاق:" : "Due:"} {l.due_date}
                      </div>
                    </div>
                    <div className="text-end">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                          l.status === "OVERDUE"
                            ? "bg-rose-100 text-rose-700"
                            : l.status === "ACTIVE"
                              ? "bg-indigo-100 text-indigo-700"
                              : "bg-emerald-100 text-emerald-700"
                        }`}
                      >
                        {l.status}
                      </span>
                      {l.overdue_days > 0 && (
                        <div className="mt-0.5 text-[10px] font-bold text-rose-600">
                          {isAr ? `متأخر ${l.overdue_days} يوم` : `${l.overdue_days}d overdue`}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="space-y-4">
            <div className="rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
              <h3 className="text-sm font-extrabold">🔖 {isAr ? "حجوزاتي" : "My Reservations"}</h3>
              {reservations.length === 0 ? (
                <p className="mt-3 text-slate-400">{isAr ? "لا توجد حجوزات." : "No reservations."}</p>
              ) : (
                <div className="mt-3 divide-y dark:divide-white/10">
                  {reservations.map((r) => (
                    <div key={r.id} className="flex items-center justify-between py-2">
                      <div>
                        <div className="font-bold">{isAr ? r.title_ar : r.title_en}</div>
                        <div className="text-[10px] text-slate-400">
                          #{r.queue_position} · {r.status}
                        </div>
                      </div>
                      {r.status === "ACTIVE" && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleCancelReservation(r.id)}
                          className="rounded border border-rose-200 px-2 py-1 text-[11px] font-bold text-rose-700"
                        >
                          {isAr ? "إلغاء" : "Cancel"}
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            {fines.length > 0 && (
              <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4 text-xs dark:border-amber-500/30 dark:bg-amber-950/20">
                <h3 className="text-sm font-extrabold text-amber-900 dark:text-amber-200">
                  💰 {isAr ? "غرامات المكتبة" : "Library Fines"}
                </h3>
                <div className="mt-2 divide-y dark:divide-white/10">
                  {fines.map((f) => (
                    <div key={f.id} className="flex items-center justify-between py-1.5">
                      <span className="font-mono font-bold">
                        {f.amount.toFixed(2)} {f.currency_code}
                      </span>
                      <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-extrabold">{f.status}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* SUBTAB 3: MY ISSUED TEXTBOOKS */}
      {subTab === "my_textbooks" && (
        <div className="space-y-4 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
          <h3 className="text-sm font-extrabold">📘 {isAr ? "حزم الكتب المدرسية والزي المستلمة" : "My Issued School Textbooks & Kits"}</h3>
          {distributions.length === 0 ? (
            <p className="py-6 text-center text-slate-400">
              {isAr ? "لم يتم تسليم أي حزم كتب مدرسية بعد." : "No school textbook kits issued yet."}
            </p>
          ) : (
            <div className="space-y-3">
              {distributions.map((d) => (
                <div key={d.id} className="rounded-xl border p-4 dark:border-white/10">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-mono text-[11px] font-bold text-indigo-600">{d.distribution_no} · {d.academic_year_code}</div>
                      <div className="text-sm font-extrabold">{isAr ? d.kit_name_ar : d.kit_name_en}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-extrabold text-emerald-700">
                        {d.status}
                      </span>
                      <a
                        href={`${d.receipt_pdf_url}?locale=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg bg-slate-900 px-3 py-1.5 font-bold text-white hover:opacity-90"
                      >
                        🖨️ {isAr ? "تحميل سند الاستلام PDF" : "Download Handover Receipt PDF"}
                      </a>
                    </div>
                  </div>
                  <div className="mt-3 grid gap-2 sm:grid-cols-2">
                    {(d.items_json || []).map((it, idx) => (
                      <div key={idx} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
                        <span className="font-semibold">{isAr ? it.name_ar : it.name_en}</span>
                        <span className="font-mono text-[11px] text-slate-500">
                          {isAr ? `مستلم: ${it.issued_qty} · مرجع: ${it.returned_qty}` : `Issued: ${it.issued_qty} · Returned: ${it.returned_qty}`}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <BookDocumentPreviewModal
        open={Boolean(previewDoc)}
        doc={previewDoc}
        isAr={isAr}
        onClose={() => setPreviewDoc(null)}
      />
    </div>
  );
}
