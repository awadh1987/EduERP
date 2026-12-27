"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";
import BookDocumentPreviewModal, {
  type PreviewableDocument,
} from "@/components/shared/BookDocumentPreviewModal";

interface LibraryStudioPanelProps {
  campusId?: string | null;
}

interface CollectionRow {
  id: string;
  code: string;
  scope_type: "TENANT" | "CAMPUS" | "GRADE" | "DIGITAL";
  campus_id: string | null;
  campus_name_en?: string | null;
  campus_name_ar?: string | null;
  grade_id: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  grade_code: string | null;
  name_en: string;
  name_ar: string;
  description_en: string | null;
  description_ar: string | null;
  loan_days_default: number;
  daily_fine_amount: number;
  max_loans_per_student: number;
  is_digital_enabled: boolean;
  is_active: boolean;
  titles_count?: number;
  copies_count?: number;
}

interface BookItemRow {
  id: string;
  collection_id: string;
  collection_code?: string;
  collection_en?: string;
  collection_ar?: string;
  ddc_code: string;
  ddc_call_number: string;
  isbn: string | null;
  isbn_13: string | null;
  title_en: string;
  title_ar: string;
  author_name: string;
  publisher: string | null;
  publish_year: number | null;
  edition: string | null;
  language: string;
  media_type: "PRINT" | "EBOOK_PDF" | "EPUB" | "AUDIO" | "VIDEO";
  cover_image_url: string | null;
  digital_file_path: string | null;
  digital_mime_type: string | null;
  digital_original_filename: string | null;
  digital_page_count: number | null;
  is_downloadable: boolean;
  has_digital_ebook: boolean;
  stream_url: string | null;
  subjects_tags: string[];
  summary_en: string | null;
  summary_ar: string | null;
  total_copies: number;
  available_copies: number;
  loaned_copies: number;
  reserved_copies: number;
}

interface CopyRow {
  id: string;
  item_id: string;
  barcode: string;
  accession_no: string;
  campus_id: string | null;
  shelf_location: string | null;
  aisle_location: string | null;
  condition: "NEW" | "GOOD" | "WORN" | "DAMAGED" | "LOST";
  status: "AVAILABLE" | "LOANED" | "RESERVED" | "MAINTENANCE";
  title_en?: string;
  title_ar?: string;
  ddc_call_number?: string;
  active_borrower_en?: string | null;
  active_borrower_ar?: string | null;
  active_due_date?: string | null;
  notes?: string | null;
}

interface LoanRow {
  id: string;
  copy_id: string;
  item_id: string;
  barcode: string;
  title_en: string;
  title_ar: string;
  collection_code: string;
  collection_daily_fine: number;
  borrower_type: "STUDENT" | "STAFF";
  student_id: string | null;
  borrower_code: string | null;
  borrower_name_en: string | null;
  borrower_name_ar: string | null;
  checked_out_at: string;
  due_date: string;
  renewed_count: number;
  returned_at: string | null;
  return_condition: string | null;
  overdue_days: number;
  fine_amount: number;
  fine_id: string | null;
  fine_status: string | null;
  effective_status: string;
  notes: string | null;
}

interface ReservationRow {
  id: string;
  item_id: string;
  copy_id: string | null;
  borrower_type: string;
  borrower_code: string | null;
  borrower_name_en: string | null;
  borrower_name_ar: string | null;
  title_en: string;
  title_ar: string;
  reserved_copy_barcode: string | null;
  queue_position: number;
  status: string;
  expires_at: string | null;
  created_at: string;
}

interface FineRow {
  id: string;
  loan_id: string | null;
  full_name_en: string | null;
  full_name_ar: string | null;
  amount: number;
  currency_code: string;
  debit_gl_code: string;
  credit_gl_code: string;
  status: string;
  created_at: string;
}

export default function LibraryStudioPanel({ campusId }: LibraryStudioPanelProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [activeTab, setActiveTab] = useState<"collections" | "catalog" | "circulation">("catalog");
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Core data
  const [collections, setCollections] = useState<CollectionRow[]>([]);
  const [books, setBooks] = useState<BookItemRow[]>([]);
  const [loans, setLoans] = useState<LoanRow[]>([]);
  const [reservations, setReservations] = useState<ReservationRow[]>([]);
  const [fines, setFines] = useState<FineRow[]>([]);
  const [campuses, setCampuses] = useState<Array<{ id: string; name_en: string; name_ar: string }>>([]);
  const [grades, setGrades] = useState<Array<{ id: string; code: string; name_en: string; name_ar: string }>>([]);
  const [students, setStudents] = useState<Array<{ id: string; admission_no: string; full_name_en: string; full_name_ar: string }>>([]);

  // Filters
  const [search, setSearch] = useState("");
  const [filterCollectionId, setFilterCollectionId] = useState("");
  const [filterDigitalOnly, setFilterDigitalOnly] = useState(false);
  const [filterAvailableOnly, setFilterAvailableOnly] = useState(false);
  const [catalogView, setCatalogView] = useState<"grid" | "table">("grid");
  const [loanFilter, setLoanFilter] = useState<"ACTIVE" | "OVERDUE" | "RETURNED" | "ALL">("ACTIVE");

  // Preview eBook Modal
  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);

  // Collection Modal
  const [colModalOpen, setColModalOpen] = useState(false);
  const [editingCol, setEditingCol] = useState<CollectionRow | null>(null);
  const [colForm, setColForm] = useState({
    code: "",
    scope_type: "TENANT" as "TENANT" | "CAMPUS" | "GRADE" | "DIGITAL",
    campus_id: "",
    grade_id: "",
    name_en: "",
    name_ar: "",
    description_en: "",
    description_ar: "",
    loan_days_default: 14,
    daily_fine_amount: 1,
    max_loans_per_student: 3,
    is_digital_enabled: true,
  });

  // Catalog Book Modal
  const [bookModalOpen, setBookModalOpen] = useState(false);
  const [editingBook, setEditingBook] = useState<BookItemRow | null>(null);
  const [bookForm, setBookForm] = useState({
    collection_id: "",
    title_en: "",
    title_ar: "",
    author_name: "",
    isbn_13: "",
    ddc_call_number: "000",
    publisher: "",
    publish_year: "",
    edition: "",
    language: "ar",
    media_type: "PRINT" as "PRINT" | "EBOOK_PDF" | "EPUB" | "AUDIO" | "VIDEO",
    is_downloadable: true,
    subjects_tags: "",
    summary_en: "",
    summary_ar: "",
    initial_copies_count: 2,
    shelf_location: "S-01",
    aisle_location: "A-1",
  });
  const [coverFile, setCoverFile] = useState<File | null>(null);
  const [ebookFile, setEbookFile] = useState<File | null>(null);

  // Physical Copies Drawer/Modal
  const [copiesTarget, setCopiesTarget] = useState<BookItemRow | null>(null);
  const [itemCopies, setItemCopies] = useState<CopyRow[]>([]);
  const [copiesLoading, setCopiesLoading] = useState(false);
  const [batchCopyForm, setBatchCopyForm] = useState({
    count: 2,
    shelf_location: "S-01",
    aisle_location: "A-1",
    condition: "NEW" as "NEW" | "GOOD" | "WORN" | "DAMAGED" | "LOST",
  });

  // Circulation Desk State
  const [checkoutForm, setCheckoutForm] = useState({
    copy_barcode: "",
    borrower_type: "STUDENT" as "STUDENT" | "STAFF",
    student_id: "",
    student_code: "",
    staff_code: "",
    due_date: "",
    notes: "",
  });
  const [checkinForm, setCheckinForm] = useState({
    copy_barcode: "",
    return_condition: "GOOD" as "NEW" | "GOOD" | "WORN" | "DAMAGED" | "LOST",
    waive_fine: false,
    notes: "",
  });
  const [resModalOpen, setResModalOpen] = useState(false);
  const [resForm, setResForm] = useState({ item_id: "", student_id: "", expires_in_days: 7, notes: "" });

  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [cols, its, lns, ress, fns, cmps, grds, stus] = await Promise.all([
        clientApiFetch<CollectionRow[]>("/api/v1/library/collections", { locale }).catch(() => []),
        clientApiFetch<BookItemRow[]>("/api/v1/library/items", { locale }).catch(() => []),
        clientApiFetch<LoanRow[]>(`/api/v1/library/circulation/loans?loan_status=${loanFilter}`, { locale }).catch(() => []),
        clientApiFetch<ReservationRow[]>("/api/v1/library/circulation/reservations", { locale }).catch(() => []),
        clientApiFetch<FineRow[]>("/api/v1/library/fines", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; name_en: string; name_ar: string }>>("/api/v1/sis/campuses", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; code: string; name_en: string; name_ar: string }>>("/api/v1/academics/programs", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; admission_no: string; full_name_en: string; full_name_ar: string }>>("/api/v1/sis/students?limit=200", { locale }).catch(() => []),
      ]);
      setCollections(Array.isArray(cols) ? cols : []);
      setBooks(Array.isArray(its) ? its : []);
      setLoans(Array.isArray(lns) ? lns : []);
      setReservations(Array.isArray(ress) ? ress : []);
      setFines(Array.isArray(fns) ? fns : []);
      setCampuses(Array.isArray(cmps) ? cmps : []);
      setGrades(Array.isArray(grds) ? grds : []);
      setStudents(Array.isArray(stus) ? stus : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load library studio.");
    } finally {
      setLoading(false);
    }
  }, [locale, loanFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const filteredBooks = useMemo(() => {
    const q = search.trim().toLowerCase();
    return books.filter((b) => {
      if (filterCollectionId && b.collection_id !== filterCollectionId) return false;
      if (filterDigitalOnly && !b.has_digital_ebook) return false;
      if (filterAvailableOnly && b.available_copies <= 0) return false;
      if (!q) return true;
      return (
        b.title_en.toLowerCase().includes(q) ||
        b.title_ar.toLowerCase().includes(q) ||
        b.author_name.toLowerCase().includes(q) ||
        (b.isbn_13 || b.isbn || "").toLowerCase().includes(q) ||
        (b.ddc_call_number || b.ddc_code || "").toLowerCase().includes(q)
      );
    });
  }, [books, search, filterCollectionId, filterDigitalOnly, filterAvailableOnly]);

  const bookSel = useBulkSelection(filteredBooks, (b) => b.id);

  // KPI metrics
  const totalCopies = useMemo(() => books.reduce((a, b) => a + (b.total_copies || 0), 0), [books]);
  const digitalTitles = useMemo(() => books.filter((b) => b.has_digital_ebook).length, [books]);
  const overdueLoansCount = useMemo(
    () => loans.filter((l) => l.effective_status === "OVERDUE").length,
    [loans],
  );
  const unpaidFinesSum = useMemo(
    () => fines.filter((f) => f.status === "POSTED").reduce((a, f) => a + (f.amount || 0), 0),
    [fines],
  );

  // ------------------------------------------------------------------
  // Handlers: Collections
  // ------------------------------------------------------------------
  function openCreateCollection() {
    setEditingCol(null);
    setModalErr(null);
    setColForm({
      code: "",
      scope_type: "TENANT",
      campus_id: campusId || campuses[0]?.id || "",
      grade_id: "",
      name_en: "",
      name_ar: "",
      description_en: "",
      description_ar: "",
      loan_days_default: 14,
      daily_fine_amount: 1,
      max_loans_per_student: 3,
      is_digital_enabled: true,
    });
    setColModalOpen(true);
  }

  function openEditCollection(c: CollectionRow) {
    setEditingCol(c);
    setModalErr(null);
    setColForm({
      code: c.code,
      scope_type: c.scope_type,
      campus_id: c.campus_id || "",
      grade_id: c.grade_id || "",
      name_en: c.name_en,
      name_ar: c.name_ar,
      description_en: c.description_en || "",
      description_ar: c.description_ar || "",
      loan_days_default: c.loan_days_default ?? 14,
      daily_fine_amount: c.daily_fine_amount ?? 0,
      max_loans_per_student: c.max_loans_per_student ?? 3,
      is_digital_enabled: Boolean(c.is_digital_enabled),
    });
    setColModalOpen(true);
  }

  async function saveCollection() {
    setBusy(true);
    setModalErr(null);
    try {
      const payload: Record<string, unknown> = {
        scope_type: colForm.scope_type,
        campus_id: colForm.campus_id || null,
        grade_id: colForm.grade_id || null,
        name_en: colForm.name_en.trim(),
        name_ar: colForm.name_ar.trim(),
        description_en: colForm.description_en.trim() || null,
        description_ar: colForm.description_ar.trim() || null,
        loan_days_default: Number(colForm.loan_days_default) || 14,
        daily_fine_amount: Number(colForm.daily_fine_amount) || 0,
        max_loans_per_student: Number(colForm.max_loans_per_student) || 3,
        is_digital_enabled: colForm.is_digital_enabled,
      };
      if (editingCol) {
        await clientApiFetch(`/api/v1/library/collections/${editingCol.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(payload),
        });
        setNotice(isAr ? "تم تحديث مجموعة المكتبة بنجاح." : "Library collection updated.");
      } else {
        await clientApiFetch("/api/v1/library/collections", {
          method: "POST",
          locale,
          body: JSON.stringify({ ...payload, code: colForm.code.trim().toUpperCase() }),
        });
        setNotice(isAr ? "تم إنشاء مجموعة المكتبة بنجاح." : "Library collection created.");
      }
      setColModalOpen(false);
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save collection.");
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------------
  // Handlers: Catalog Books + Cover / eBook Upload
  // ------------------------------------------------------------------
  function openCreateBook() {
    setEditingBook(null);
    setModalErr(null);
    setCoverFile(null);
    setEbookFile(null);
    setBookForm({
      collection_id: collections[0]?.id || "",
      title_en: "",
      title_ar: "",
      author_name: "",
      isbn_13: "",
      ddc_call_number: "500.1",
      publisher: "",
      publish_year: String(new Date().getFullYear()),
      edition: "1st",
      language: "ar",
      media_type: "PRINT",
      is_downloadable: true,
      subjects_tags: "",
      summary_en: "",
      summary_ar: "",
      initial_copies_count: 2,
      shelf_location: "S-01",
      aisle_location: "A-1",
    });
    setBookModalOpen(true);
  }

  function openEditBook(b: BookItemRow) {
    setEditingBook(b);
    setModalErr(null);
    setCoverFile(null);
    setEbookFile(null);
    setBookForm({
      collection_id: b.collection_id,
      title_en: b.title_en,
      title_ar: b.title_ar,
      author_name: b.author_name,
      isbn_13: b.isbn_13 || b.isbn || "",
      ddc_call_number: b.ddc_call_number || b.ddc_code || "000",
      publisher: b.publisher || "",
      publish_year: b.publish_year ? String(b.publish_year) : "",
      edition: b.edition || "",
      language: b.language || "ar",
      media_type: b.media_type || "PRINT",
      is_downloadable: b.is_downloadable !== false,
      subjects_tags: (b.subjects_tags || []).join(", "),
      summary_en: b.summary_en || "",
      summary_ar: b.summary_ar || "",
      initial_copies_count: 0,
      shelf_location: "S-01",
      aisle_location: "A-1",
    });
    setBookModalOpen(true);
  }

  async function saveBook() {
    setBusy(true);
    setModalErr(null);
    try {
      const tags = bookForm.subjects_tags
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const baseBody: Record<string, unknown> = {
        collection_id: bookForm.collection_id,
        title_en: bookForm.title_en.trim(),
        title_ar: bookForm.title_ar.trim(),
        author_name: bookForm.author_name.trim(),
        isbn_13: bookForm.isbn_13.trim() || null,
        isbn: bookForm.isbn_13.trim() || null,
        ddc_code: bookForm.ddc_call_number.trim() || "000",
        ddc_call_number: bookForm.ddc_call_number.trim() || "000",
        publisher: bookForm.publisher.trim() || null,
        publish_year: bookForm.publish_year ? Number(bookForm.publish_year) : null,
        edition: bookForm.edition.trim() || null,
        language: bookForm.language,
        media_type: bookForm.media_type,
        is_downloadable: bookForm.is_downloadable,
        subjects_tags: tags,
        summary_en: bookForm.summary_en.trim() || null,
        summary_ar: bookForm.summary_ar.trim() || null,
      };

      let targetId = editingBook?.id || "";
      if (editingBook) {
        await clientApiFetch(`/api/v1/library/items/${editingBook.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(baseBody),
        });
      } else {
        const created = await clientApiFetch<{ id: string }>("/api/v1/library/items", {
          method: "POST",
          locale,
          body: JSON.stringify({
            ...baseBody,
            initial_copies_count: Number(bookForm.initial_copies_count) || 0,
            campus_id: campusId || campuses[0]?.id || null,
            shelf_location: bookForm.shelf_location.trim() || null,
            aisle_location: bookForm.aisle_location.trim() || null,
          }),
        });
        targetId = created.id;
      }

      // Upload cover image if chosen
      if (coverFile && targetId) {
        const fd = new FormData();
        fd.append("file", coverFile);
        const res = await fetch(`/api/v1/library/items/${targetId}/upload-cover`, {
          method: "POST",
          credentials: "include",
          headers: { "X-Requested-With": "school-erp-web" },
          body: fd,
        });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || "Cover upload failed.");
        }
      }

      // Upload digital PDF/EPUB eBook if chosen
      if (ebookFile && targetId) {
        const fd = new FormData();
        fd.append("file", ebookFile);
        const res = await fetch(
          `/api/v1/library/items/${targetId}/upload-digital?is_downloadable=${bookForm.is_downloadable}`,
          {
            method: "POST",
            credentials: "include",
            headers: { "X-Requested-With": "school-erp-web" },
            body: fd,
          },
        );
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || "Digital eBook upload failed.");
        }
      }

      setBookModalOpen(false);
      setNotice(
        editingBook
          ? isAr ? "تم تحديث بيانات الكتاب بنجاح." : "Book catalog record updated."
          : isAr ? "تمت فهرسة الكتاب وتوليد النسخ والباركود بنجاح." : "Book cataloged & physical copies generated.",
      );
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save book.");
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------------
  // Handlers: Physical Copies & Printable Barcode Labels PDF
  // ------------------------------------------------------------------
  async function openCopiesDrawer(book: BookItemRow) {
    setCopiesTarget(book);
    setCopiesLoading(true);
    setModalErr(null);
    try {
      const list = await clientApiFetch<CopyRow[]>(`/api/v1/library/copies?item_id=${book.id}`, { locale });
      setItemCopies(Array.isArray(list) ? list : []);
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to load copies.");
    } finally {
      setCopiesLoading(false);
    }
  }

  async function addBatchCopies() {
    if (!copiesTarget) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch(`/api/v1/library/items/${copiesTarget.id}/copies`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          count: Number(batchCopyForm.count) || 1,
          campus_id: campusId || campuses[0]?.id || null,
          shelf_location: batchCopyForm.shelf_location.trim() || null,
          aisle_location: batchCopyForm.aisle_location.trim() || null,
          condition: batchCopyForm.condition,
        }),
      });
      setNotice(isAr ? "تمت إضافة النسخ المطبوعة وتوليد الباركود تلقائياً." : "Physical copies & sequential barcodes added.");
      await openCopiesDrawer(copiesTarget);
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to add copies.");
    } finally {
      setBusy(false);
    }
  }

  async function printBarcodeLabels(opts: { item_ids?: string[]; copy_ids?: string[] }) {
    setBusy(true);
    setError(null);
    try {
      await downloadBulkBinary("/api/v1/library/copies/barcode-labels-pdf", {
        method: "POST",
        locale,
        body: {
          item_ids: opts.item_ids || [],
          copy_ids: opts.copy_ids || [],
          locale,
        },
        fallbackFilename: "library_barcode_labels.pdf",
      });
      setNotice(isAr ? "تم تجهيز ملف ملصقات الباركود وكعب الكتب PDF." : "Barcode & spine labels PDF downloaded.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to export barcode labels PDF.");
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------------
  // Handlers: Circulation Desk (Checkout, Checkin, Renew, Fine Collect, Reservations)
  // ------------------------------------------------------------------
  async function handleCheckout(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ barcode: string; due_date: string }>(
        "/api/v1/library/circulation/checkout",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            copy_barcode: checkoutForm.copy_barcode.trim(),
            borrower_type: checkoutForm.borrower_type,
            student_id: checkoutForm.borrower_type === "STUDENT" && checkoutForm.student_id ? checkoutForm.student_id : null,
            student_code: checkoutForm.borrower_type === "STUDENT" && !checkoutForm.student_id ? checkoutForm.student_code.trim() : null,
            staff_code: checkoutForm.borrower_type === "STAFF" ? checkoutForm.staff_code.trim() : null,
            due_date: checkoutForm.due_date || null,
            notes: checkoutForm.notes.trim() || null,
          }),
        },
      );
      setCheckoutForm((p) => ({ ...p, copy_barcode: "", notes: "" }));
      setNotice(
        isAr
          ? `تمت الإعارة بنجاح للنسخة ${res.barcode} — تاريخ الاستحقاق: ${res.due_date}`
          : `Checked out copy ${res.barcode} — Due date: ${res.due_date}`,
      );
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Checkout failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCheckin(payload: {
    loan_id?: string;
    copy_barcode?: string;
    return_condition?: "NEW" | "GOOD" | "WORN" | "DAMAGED" | "LOST";
    waive_fine?: boolean;
  }) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{
        barcode: string;
        overdue_days: number;
        fine_amount: number;
        next_copy_status: string;
      }>("/api/v1/library/circulation/checkin", {
        method: "POST",
        locale,
        body: JSON.stringify({
          loan_id: payload.loan_id || null,
          copy_barcode: payload.copy_barcode || null,
          return_condition: payload.return_condition || "GOOD",
          waive_fine: Boolean(payload.waive_fine),
        }),
      });
      setCheckinForm((p) => ({ ...p, copy_barcode: "", notes: "" }));
      setNotice(
        res.fine_amount > 0
          ? isAr
            ? `تم الإرجاع (${res.barcode}) · تأخير ${res.overdue_days} يوم — تم ترحيل غرامة ${res.fine_amount} إلى القيد المحاسبي (1200/4150).`
            : `Checked in ${res.barcode} · ${res.overdue_days}d overdue — Fine ${res.fine_amount} posted to GL (DR 1200 / CR 4150).`
          : isAr
            ? `تم إرجاع النسخة ${res.barcode} بنجاح (${res.next_copy_status}).`
            : `Checked in copy ${res.barcode} (${res.next_copy_status}).`,
      );
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Check-in failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRenew(loanId: string) {
    setBusy(true);
    setError(null);
    try {
      const res = await clientApiFetch<{ new_due_date: string }>("/api/v1/library/circulation/renew", {
        method: "POST",
        locale,
        body: JSON.stringify({ loan_id: loanId }),
      });
      setNotice(isAr ? `تم تجديد الإعارة حتى ${res.new_due_date}` : `Loan renewed until ${res.new_due_date}`);
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Renew failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCollectFine(fineId: string) {
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/library/fines/${fineId}/collect`, { method: "POST", locale });
      setNotice(
        isAr
          ? "تم تحصيل الغرامة وترحيل القيد المحاسبي (مدين الصندوق 1101 / دائن الذمم 1200)."
          : "Fine collected & posted to GL (DR 1101 Cash / CR 1200 AR).",
      );
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Fine collection failed.");
    } finally {
      setBusy(false);
    }
  }

  async function createReservation() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/library/circulation/reservations", {
        method: "POST",
        locale,
        body: JSON.stringify({
          item_id: resForm.item_id,
          borrower_type: "STUDENT",
          student_id: resForm.student_id,
          expires_in_days: Number(resForm.expires_in_days) || 7,
          notes: resForm.notes.trim() || null,
        }),
      });
      setResModalOpen(false);
      setNotice(isAr ? "تم تسجيل الحجز في طابور الانتظار." : "Reservation added to holds queue.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Reservation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleFulfillReservation(resId: string) {
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/library/circulation/reservations/${resId}/fulfill`, {
        method: "POST",
        locale,
      });
      setNotice(isAr ? "تم تسليم الحجز وتحويله إلى إعارة نشطة." : "Reservation fulfilled & checked out.");
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Fulfill failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelReservation(resId: string) {
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/library/circulation/reservations/${resId}/cancel`, {
        method: "POST",
        locale,
      });
      setNotice(isAr ? "تم إلغاء الحجز وتحرير النسخة." : "Reservation cancelled.");
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Cancel failed.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(deleting.url, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم الحذف بنجاح." : "Record deleted.");
      await loadAll();
      if (copiesTarget) await openCopiesDrawer(copiesTarget);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  function openBookReader(b: BookItemRow) {
    if (!b.stream_url) return;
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
      cover_image_url: b.cover_image_url,
    });
  }

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="space-y-5">
      {/* Studio Header & KPI Strip */}
      <div className="rounded-2xl border border-slate-200 bg-gradient-to-br from-indigo-950 via-slate-900 to-teal-950 p-5 text-white shadow-lg dark:border-white/10">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[11px] font-extrabold uppercase tracking-wider text-teal-300">
              {isAr ? "استوديو المكتبة الذكية والإعارة (OPAC)" : "Smart Library OPAC & Circulation Studio"}
            </div>
            <h2 className="mt-1 text-lg font-extrabold">
              {isAr ? "المكتبات متعددة النطاق، الكتب الرقمية، الباركود والإعارة" : "Collections, Cataloged Titles, Digital eBooks & Circulation Desk"}
            </h2>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={openCreateCollection}
              className="rounded-xl border border-white/20 bg-white/10 px-3.5 py-2 text-xs font-bold text-white hover:bg-white/20"
            >
              + {isAr ? "مجموعة مكتبية" : "New Collection"}
            </button>
            <button
              type="button"
              onClick={openCreateBook}
              className="rounded-xl bg-teal-500 px-3.5 py-2 text-xs font-extrabold text-slate-950 hover:bg-teal-400"
            >
              + {isAr ? "فهرسة كتاب جديد" : "Catalog Book"}
            </button>
          </div>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-4">
          <div className="rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="text-[11px] text-slate-300">{isAr ? "المجموعات / العناوين" : "Collections / Titles"}</div>
            <div className="mt-1 text-xl font-extrabold">{collections.length} / {books.length}</div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="text-[11px] text-slate-300">{isAr ? "النسخ المطبوعة / الرقمية" : "Physical Copies / eBooks"}</div>
            <div className="mt-1 text-xl font-extrabold">{totalCopies} / {digitalTitles}</div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="text-[11px] text-slate-300">{isAr ? "إعارات متأخرة" : "Overdue Loans"}</div>
            <div className={`mt-1 text-xl font-extrabold ${overdueLoansCount > 0 ? "text-rose-300" : "text-emerald-300"}`}>
              {overdueLoansCount}
            </div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="text-[11px] text-slate-300">{isAr ? "غرامات غير محصلة (GL 1200)" : "Uncollected Fines (GL 1200)"}</div>
            <div className="mt-1 text-xl font-extrabold text-amber-300">{unpaidFinesSum.toFixed(2)}</div>
          </div>
        </div>
      </div>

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

      {/* 3 Primary Studio Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap gap-1.5">
          {(
            [
              ["collections", "Collections", "مجموعات المكتبة", collections.length],
              ["catalog", "Cataloged Titles & Copies", "الفهرس والنسخ", books.length],
              ["circulation", "Circulation Desk", "الإعارة والإرجاع", loans.length],
            ] as const
          ).map(([id, en, ar, cnt]) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`rounded-lg px-3.5 py-2 text-xs font-bold transition ${
                activeTab === id
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {isAr ? ar : en} <span className="ms-1 rounded-full bg-black/15 px-1.5 py-0.5 text-[10px]">{cnt}</span>
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={loadAll}
          className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-50 dark:border-white/10"
        >
          ↻ {isAr ? "تحديث" : "Refresh"}
        </button>
      </div>

      {loading ? (
        <div className="rounded-xl border bg-white p-10 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري تحميل بيانات المكتبة..." : "Loading library studio..."}
        </div>
      ) : (
        <>
          {/* TAB 1: COLLECTIONS */}
          {activeTab === "collections" && (
            <div className="space-y-4">
              {collections.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد مجموعات مكتبية بعد"
                  titleEn="No library collections yet"
                  descAr="أنشئ مجموعة مكتبية مع سياسات الإعارة والغرامات."
                  descEn="Create a collection with loan days, fine rate, and scope."
                  ctaLabelAr="إضافة مجموعة"
                  ctaLabelEn="Add Collection"
                  onAdd={openCreateCollection}
                />
              ) : (
                <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                  {collections.map((c) => (
                    <div
                      key={c.id}
                      className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900"
                    >
                      <div>
                        <div className="flex items-start justify-between gap-2">
                          <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-extrabold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                            {c.code}
                          </span>
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                            {c.scope_type}
                          </span>
                        </div>
                        <h3 className="mt-2 text-sm font-extrabold">{isAr ? c.name_ar : c.name_en}</h3>
                        {(c.description_ar || c.description_en) && (
                          <p className="mt-1 line-clamp-2 text-xs text-slate-500">
                            {isAr ? c.description_ar || c.description_en : c.description_en || c.description_ar}
                          </p>
                        )}
                        <div className="mt-3 grid grid-cols-3 gap-2 rounded-xl bg-slate-50 p-2.5 text-center text-[11px] dark:bg-slate-800/60">
                          <div>
                            <div className="text-slate-400">{isAr ? "مدة الإعارة" : "Loan Days"}</div>
                            <div className="font-extrabold">{c.loan_days_default}d</div>
                          </div>
                          <div>
                            <div className="text-slate-400">{isAr ? "غرامة يومية" : "Daily Fine"}</div>
                            <div className="font-extrabold">{Number(c.daily_fine_amount || 0).toFixed(2)}</div>
                          </div>
                          <div>
                            <div className="text-slate-400">{isAr ? "حد الطالب" : "Max Loans"}</div>
                            <div className="font-extrabold">{c.max_loans_per_student}</div>
                          </div>
                        </div>
                        <div className="mt-2.5 flex flex-wrap gap-1.5 text-[10px] font-semibold">
                          <span className="rounded bg-teal-50 px-2 py-0.5 text-teal-800 dark:bg-teal-500/20 dark:text-teal-200">
                            {c.titles_count ?? 0} {isAr ? "عنوان" : "titles"} · {c.copies_count ?? 0} {isAr ? "نسخة" : "copies"}
                          </span>
                          {c.is_digital_enabled && (
                            <span className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-700">
                              📖 {isAr ? "الكتب الرقمية مفعلة" : "Digital Enabled"}
                            </span>
                          )}
                          {(c.grade_name_en || c.grade_code) && (
                            <span className="rounded bg-amber-50 px-2 py-0.5 text-amber-800">
                              {isAr ? c.grade_name_ar || c.grade_code : c.grade_name_en || c.grade_code}
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="mt-4 flex items-center justify-end gap-2 border-t pt-3 text-xs dark:border-white/10">
                        <button
                          type="button"
                          onClick={() => openEditCollection(c)}
                          className="rounded-lg border px-2.5 py-1 font-semibold hover:bg-slate-50 dark:border-white/10"
                        >
                          {isAr ? "تعديل" : "Edit"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleting({ url: `/api/v1/library/collections/${c.id}`, label: isAr ? c.name_ar : c.name_en })}
                          className="rounded-lg border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                        >
                          {isAr ? "حذف" : "Delete"}
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* TAB 2: CATALOGED TITLES & COPIES */}
          {activeTab === "catalog" && (
            <div className="space-y-4">
              {/* Filter Bar */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs dark:border-white/10 dark:bg-slate-900">
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder={isAr ? "بحث بالعنوان، المؤلف، ISBN، DDC، أو الباركود..." : "Search title, author, ISBN, DDC, or barcode..."}
                    className="w-64 rounded-lg border px-3 py-1.5 dark:border-white/10 dark:bg-slate-950"
                  />
                  <select
                    value={filterCollectionId}
                    onChange={(e) => setFilterCollectionId(e.target.value)}
                    className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "كل المجموعات" : "All Collections"}</option>
                    {collections.map((c) => (
                      <option key={c.id} value={c.id}>
                        {isAr ? c.name_ar : c.name_en}
                      </option>
                    ))}
                  </select>
                  <label className="flex items-center gap-1.5 font-semibold">
                    <input type="checkbox" checked={filterDigitalOnly} onChange={(e) => setFilterDigitalOnly(e.target.checked)} />
                    <span>{isAr ? "رقمي PDF/EPUB" : "Digital eBooks"}</span>
                  </label>
                  <label className="flex items-center gap-1.5 font-semibold">
                    <input type="checkbox" checked={filterAvailableOnly} onChange={(e) => setFilterAvailableOnly(e.target.checked)} />
                    <span>{isAr ? "متاح للإعارة" : "Available"}</span>
                  </label>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => printBarcodeLabels({ item_ids: bookSel.selectedIds.length ? bookSel.selectedIds : undefined })}
                    disabled={busy}
                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 font-bold text-indigo-700 hover:bg-indigo-100"
                  >
                    🖨️ {isAr ? "طباعة ملصقات الباركود PDF" : "Print Barcode Labels PDF"}
                  </button>
                  <div className="flex overflow-hidden rounded-lg border dark:border-white/10">
                    <button
                      type="button"
                      onClick={() => setCatalogView("grid")}
                      className={`px-2.5 py-1 font-bold ${catalogView === "grid" ? "bg-indigo-600 text-white" : ""}`}
                    >
                      ▦
                    </button>
                    <button
                      type="button"
                      onClick={() => setCatalogView("table")}
                      className={`px-2.5 py-1 font-bold ${catalogView === "table" ? "bg-indigo-600 text-white" : ""}`}
                    >
                      ☰
                    </button>
                  </div>
                </div>
              </div>

              {filteredBooks.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد عناوين مفهرسة مطابقة"
                  titleEn="No cataloged books match"
                  descAr="أضف كتاباً جديداً مع صورة الغلاف والكتاب الرقمي والنسخ المطبوعة."
                  descEn="Catalog a book with cover art, digital eBook PDF/EPUB, and physical copies."
                  ctaLabelAr="فهرسة كتاب"
                  ctaLabelEn="Catalog Book"
                  onAdd={openCreateBook}
                />
              ) : catalogView === "grid" ? (
                <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                  {filteredBooks.map((b) => (
                    <div
                      key={b.id}
                      className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 shadow-sm transition hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900"
                    >
                      <div className="flex gap-3">
                        <div className="relative h-28 w-20 shrink-0 overflow-hidden rounded-xl border border-slate-200 bg-gradient-to-br from-indigo-100 to-teal-100 dark:border-white/10 dark:from-indigo-950 dark:to-teal-950">
                          {b.cover_image_url ? (
                            // eslint-disable-next-line @next/next/no-img-element
                            <img src={b.cover_image_url} alt={b.title_en} className="h-full w-full object-cover" />
                          ) : (
                            <div className="flex h-full flex-col items-center justify-center p-1 text-center text-[10px] font-extrabold text-indigo-800 dark:text-indigo-200">
                              <span className="text-2xl">📚</span>
                              <span className="mt-1 font-mono">{b.ddc_call_number}</span>
                            </div>
                          )}
                          <input
                            type="checkbox"
                            checked={bookSel.isSelected(b.id)}
                            onChange={() => bookSel.toggleOne(b.id)}
                            className="absolute start-1.5 top-1.5 h-3.5 w-3.5 accent-indigo-600"
                          />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1 text-[10px] font-bold">
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                              DDC {b.ddc_call_number}
                            </span>
                            {b.has_digital_ebook && (
                              <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-indigo-700">
                                📖 eBook
                              </span>
                            )}
                            <span className="rounded bg-teal-50 px-1.5 py-0.5 text-teal-800">
                              {b.available_copies}/{b.total_copies} {isAr ? "متاح" : "avail"}
                            </span>
                          </div>
                          <h4 className="mt-1.5 line-clamp-2 text-sm font-extrabold">{isAr ? b.title_ar : b.title_en}</h4>
                          <div className="mt-0.5 text-xs text-slate-500">{b.author_name}</div>
                          {b.isbn_13 && <div className="mt-0.5 font-mono text-[10px] text-slate-400">ISBN: {b.isbn_13}</div>}
                          {b.subjects_tags?.length > 0 && (
                            <div className="mt-1.5 flex flex-wrap gap-1">
                              {b.subjects_tags.slice(0, 3).map((t) => (
                                <span key={t} className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                  #{t}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>

                      <div className="mt-3 flex flex-wrap items-center justify-between gap-1.5 border-t pt-3 text-[11px] dark:border-white/10">
                        <div className="flex flex-wrap gap-1.5">
                          <button
                            type="button"
                            onClick={() => openCopiesDrawer(b)}
                            className="rounded-lg bg-slate-900 px-2.5 py-1 font-bold text-white hover:bg-slate-800 dark:bg-slate-700"
                          >
                            🏷️ {isAr ? `النسخ (${b.total_copies})` : `Copies (${b.total_copies})`}
                          </button>
                          {b.has_digital_ebook && (
                            <button
                              type="button"
                              onClick={() => openBookReader(b)}
                              className="rounded-lg bg-indigo-600 px-2.5 py-1 font-bold text-white hover:bg-indigo-500"
                            >
                              📖 {isAr ? "قراءة" : "Read"}
                            </button>
                          )}
                        </div>
                        <div className="flex gap-1">
                          <button
                            type="button"
                            onClick={() => openEditBook(b)}
                            className="rounded-lg border px-2 py-1 font-semibold hover:bg-slate-50 dark:border-white/10"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleting({ url: `/api/v1/library/items/${b.id}`, label: isAr ? b.title_ar : b.title_en })}
                            className="rounded-lg border border-rose-200 px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                          >
                            ✕
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
                  <table className="w-full text-start text-xs">
                    <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-800/60">
                      <tr>
                        <th className="p-3">
                          <input type="checkbox" checked={bookSel.allVisibleSelected} onChange={bookSel.selectAllVisible} />
                        </th>
                        <th className="p-3">{isAr ? "العنوان والمؤلف" : "Title & Author"}</th>
                        <th className="p-3">DDC / ISBN</th>
                        <th className="p-3">{isAr ? "المجموعة" : "Collection"}</th>
                        <th className="p-3">{isAr ? "النسخ (متاح/إجمالي)" : "Copies (Avail/Total)"}</th>
                        <th className="p-3">{isAr ? "إجراءات" : "Actions"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y dark:divide-white/10">
                      {filteredBooks.map((b) => (
                        <tr key={b.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="p-3">
                            <input type="checkbox" checked={bookSel.isSelected(b.id)} onChange={() => bookSel.toggleOne(b.id)} />
                          </td>
                          <td className="p-3">
                            <div className="font-bold">{isAr ? b.title_ar : b.title_en}</div>
                            <div className="text-[11px] text-slate-500">{b.author_name}</div>
                          </td>
                          <td className="p-3 font-mono text-[11px]">
                            <div>{b.ddc_call_number}</div>
                            <div className="text-slate-400">{b.isbn_13 || "—"}</div>
                          </td>
                          <td className="p-3">{isAr ? b.collection_ar : b.collection_en}</td>
                          <td className="p-3 font-bold">
                            <span className={b.available_copies > 0 ? "text-emerald-700" : "text-rose-600"}>
                              {b.available_copies}
                            </span>{" "}
                            / {b.total_copies}
                          </td>
                          <td className="p-3">
                            <div className="flex flex-wrap gap-1.5">
                              <button type="button" onClick={() => openCopiesDrawer(b)} className="rounded bg-slate-900 px-2 py-1 text-[11px] font-bold text-white">
                                {isAr ? "النسخ" : "Copies"}
                              </button>
                              {b.has_digital_ebook && (
                                <button type="button" onClick={() => openBookReader(b)} className="rounded bg-indigo-600 px-2 py-1 text-[11px] font-bold text-white">
                                  eBook
                                </button>
                              )}
                              <button type="button" onClick={() => openEditBook(b)} className="rounded border px-2 py-1 text-[11px] font-semibold">
                                {isAr ? "تعديل" : "Edit"}
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <BulkActionBar
                isAr={isAr}
                selectedCount={bookSel.selectedCount}
                onClear={bookSel.clearSelection}
                busy={busy}
                onPrintPdfPack={() => printBarcodeLabels({ item_ids: bookSel.selectedIds })}
                pdfPackLabelAr="طباعة ملصقات الباركود للمحدد PDF"
                pdfPackLabelEn="Print Selected Barcode Labels PDF"
              />
            </div>
          )}

          {/* TAB 3: CIRCULATION DESK */}
          {activeTab === "circulation" && (
            <div className="space-y-5">
              {/* Fast Barcode Check-Out & Check-In Panels */}
              <div className="grid gap-4 lg:grid-cols-2">
                {/* Check-Out Card */}
                <form
                  onSubmit={handleCheckout}
                  className="space-y-3 rounded-2xl border border-indigo-200 bg-white p-4 shadow-sm dark:border-indigo-500/30 dark:bg-slate-900"
                >
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-extrabold text-indigo-900 dark:text-indigo-200">
                      📤 {isAr ? "إعارة سريعة بالباركود (Check-Out)" : "Fast Barcode Check-Out"}
                    </h3>
                    <select
                      value={checkoutForm.borrower_type}
                      onChange={(e) => setCheckoutForm({ ...checkoutForm, borrower_type: e.target.value as "STUDENT" | "STAFF" })}
                      className="rounded-lg border px-2 py-1 text-xs font-bold dark:bg-slate-950"
                    >
                      <option value="STUDENT">{isAr ? "طالب" : "Student"}</option>
                      <option value="STAFF">{isAr ? `موظف / ${terms.instructorSingular}` : `Staff / ${terms.instructorSingular}`}</option>
                    </select>
                  </div>
                  <div className="grid gap-2.5 text-xs sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block font-semibold">{isAr ? "باركود النسخة" : "Copy Barcode"}</label>
                      <input
                        required
                        value={checkoutForm.copy_barcode}
                        onChange={(e) => setCheckoutForm({ ...checkoutForm, copy_barcode: e.target.value })}
                        placeholder="LIB-MAIN-2026-00001"
                        className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
                      />
                    </div>
                    {checkoutForm.borrower_type === "STUDENT" ? (
                      <div>
                        <label className="mb-1 block font-semibold">{isAr ? "الطالب" : "Student"}</label>
                        <select
                          value={checkoutForm.student_id}
                          onChange={(e) => setCheckoutForm({ ...checkoutForm, student_id: e.target.value })}
                          className="w-full rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
                        >
                          <option value="">{isAr ? "اختر طالباً أو أدخل رقمه..." : "Select student or enter code..."}</option>
                          {students.map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.admission_no} — {isAr ? s.full_name_ar : s.full_name_en}
                            </option>
                          ))}
                        </select>
                        {!checkoutForm.student_id && (
                          <input
                            value={checkoutForm.student_code}
                            onChange={(e) => setCheckoutForm({ ...checkoutForm, student_code: e.target.value })}
                            placeholder={isAr ? "أو الرقم الأكاديمي للطالب" : "Or student admission code"}
                            className="mt-1.5 w-full rounded-lg border px-3 py-1.5 font-mono dark:border-white/10 dark:bg-slate-950"
                          />
                        )}
                      </div>
                    ) : (
                      <div>
                        <label className="mb-1 block font-semibold">{isAr ? "رقم الموظف / اسم المستخدم" : "Staff Code / Username"}</label>
                        <input
                          required
                          value={checkoutForm.staff_code}
                          onChange={(e) => setCheckoutForm({ ...checkoutForm, staff_code: e.target.value })}
                          placeholder="EMP-001 / username"
                          className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
                        />
                      </div>
                    )}
                    <div>
                      <label className="mb-1 block font-semibold">{isAr ? "تاريخ الاستحقاق (اختياري)" : "Due Date (Optional)"}</label>
                      <input
                        type="date"
                        value={checkoutForm.due_date}
                        onChange={(e) => setCheckoutForm({ ...checkoutForm, due_date: e.target.value })}
                        className="w-full rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-semibold">{isAr ? "ملاحظات" : "Notes"}</label>
                      <input
                        value={checkoutForm.notes}
                        onChange={(e) => setCheckoutForm({ ...checkoutForm, notes: e.target.value })}
                        className="w-full rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
                      />
                    </div>
                  </div>
                  <button
                    type="submit"
                    disabled={busy}
                    className="w-full rounded-xl bg-indigo-600 py-2 text-xs font-extrabold text-white hover:bg-indigo-500 disabled:opacity-50"
                  >
                    {isAr ? "تأكيد الإعارة" : "Complete Check-Out"}
                  </button>
                </form>

                {/* Check-In Card */}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    handleCheckin({
                      copy_barcode: checkinForm.copy_barcode.trim(),
                      return_condition: checkinForm.return_condition,
                      waive_fine: checkinForm.waive_fine,
                    });
                  }}
                  className="space-y-3 rounded-2xl border border-teal-200 bg-white p-4 shadow-sm dark:border-teal-500/30 dark:bg-slate-900"
                >
                  <h3 className="text-sm font-extrabold text-teal-900 dark:text-teal-200">
                    📥 {isAr ? "إرجاع سريع وحساب الغرامات (Check-In)" : "Fast Barcode Check-In & Auto GL Fine"}
                  </h3>
                  <div className="grid gap-2.5 text-xs sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block font-semibold">{isAr ? "باركود النسخة المرجعة" : "Returned Copy Barcode"}</label>
                      <input
                        required
                        value={checkinForm.copy_barcode}
                        onChange={(e) => setCheckinForm({ ...checkinForm, copy_barcode: e.target.value })}
                        placeholder="LIB-MAIN-2026-00001"
                        className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-semibold">{isAr ? "حالة النسخة عند الإرجاع" : "Return Condition"}</label>
                      <select
                        value={checkinForm.return_condition}
                        onChange={(e) => setCheckinForm({ ...checkinForm, return_condition: e.target.value as "NEW" | "GOOD" | "WORN" | "DAMAGED" | "LOST" })}
                        className="w-full rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
                      >
                        <option value="GOOD">{isAr ? "جيدة (GOOD)" : "Good"}</option>
                        <option value="NEW">{isAr ? "جديدة (NEW)" : "New"}</option>
                        <option value="WORN">{isAr ? "مستهلكة (WORN)" : "Worn"}</option>
                        <option value="DAMAGED">{isAr ? "تالفة (DAMAGED)" : "Damaged"}</option>
                        <option value="LOST">{isAr ? "مفقودة (LOST)" : "Lost"}</option>
                      </select>
                    </div>
                  </div>
                  <label className="flex items-center gap-2 text-xs font-semibold">
                    <input
                      type="checkbox"
                      checked={checkinForm.waive_fine}
                      onChange={(e) => setCheckinForm({ ...checkinForm, waive_fine: e.target.checked })}
                    />
                    <span>{isAr ? "إعفاء من غرامة التأخير (عدم ترحيل قيد GL)" : "Waive overdue fine (skip GL posting)"}</span>
                  </label>
                  <button
                    type="submit"
                    disabled={busy}
                    className="w-full rounded-xl bg-teal-600 py-2 text-xs font-extrabold text-white hover:bg-teal-500 disabled:opacity-50"
                  >
                    {isAr ? "تسجيل الإرجاع وتحديث الحالة" : "Complete Check-In"}
                  </button>
                </form>
              </div>

              {/* Active & Historical Loans Table */}
              <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-extrabold">{isAr ? "سجل الإعارات النشطة والمنتهية" : "Circulation Loans"}</h3>
                  <div className="flex gap-1.5 text-xs">
                    {(["ACTIVE", "OVERDUE", "RETURNED", "ALL"] as const).map((f) => (
                      <button
                        key={f}
                        type="button"
                        onClick={() => setLoanFilter(f)}
                        className={`rounded-lg px-2.5 py-1 font-bold ${loanFilter === f ? "bg-indigo-600 text-white" : "border text-slate-600 dark:border-white/10 dark:text-slate-300"}`}
                      >
                        {f}
                      </button>
                    ))}
                  </div>
                </div>
                {loans.length === 0 ? (
                  <p className="py-6 text-center text-xs text-slate-500">{isAr ? "لا توجد إعارات مطابقة." : "No matching circulation loans."}</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-start text-xs">
                      <thead className="bg-slate-50 text-[11px] font-bold text-slate-500 dark:bg-slate-800/60">
                        <tr>
                          <th className="p-2.5">{isAr ? "الباركود / الكتاب" : "Barcode / Book"}</th>
                          <th className="p-2.5">{isAr ? "المستعير" : "Borrower"}</th>
                          <th className="p-2.5">{isAr ? "تاريخ الاستحقاق" : "Due Date"}</th>
                          <th className="p-2.5">{isAr ? "الحالة والغرامة" : "Status & Fine"}</th>
                          <th className="p-2.5">{isAr ? "إجراءات سريعة" : "Quick Actions"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y dark:divide-white/10">
                        {loans.map((l) => (
                          <tr key={l.id}>
                            <td className="p-2.5">
                              <div className="font-mono text-[11px] font-bold text-indigo-700 dark:text-indigo-300">{l.barcode}</div>
                              <div className="font-semibold">{isAr ? l.title_ar : l.title_en}</div>
                            </td>
                            <td className="p-2.5">
                              <div className="font-bold">{isAr ? l.borrower_name_ar || l.borrower_name_en : l.borrower_name_en}</div>
                              <div className="font-mono text-[10px] text-slate-400">{l.borrower_code} · {l.borrower_type}</div>
                            </td>
                            <td className="p-2.5 font-mono">
                              <div>{l.due_date}</div>
                              {l.overdue_days > 0 && (
                                <span className="inline-block rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-extrabold text-rose-700">
                                  {isAr ? `متأخر ${l.overdue_days} يوم` : `${l.overdue_days}d overdue`}
                                </span>
                              )}
                            </td>
                            <td className="p-2.5">
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                                  l.effective_status === "OVERDUE"
                                    ? "bg-rose-100 text-rose-700"
                                    : l.effective_status === "ACTIVE"
                                      ? "bg-indigo-100 text-indigo-700"
                                      : "bg-emerald-100 text-emerald-700"
                                }`}
                              >
                                {l.effective_status}
                              </span>
                              {l.fine_amount > 0 && (
                                <div className="mt-1 font-mono text-[11px] font-bold text-amber-700">
                                  Fine: {l.fine_amount.toFixed(2)} ({l.fine_status || "POSTED"})
                                </div>
                              )}
                            </td>
                            <td className="p-2.5">
                              <div className="flex flex-wrap gap-1.5">
                                {!l.returned_at && (
                                  <>
                                    <button
                                      type="button"
                                      disabled={busy}
                                      onClick={() => handleRenew(l.id)}
                                      className="rounded-lg border border-indigo-200 px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-50"
                                    >
                                      ↻ {isAr ? "تجديد" : "Renew"}
                                    </button>
                                    <button
                                      type="button"
                                      disabled={busy}
                                      onClick={() => handleCheckin({ loan_id: l.id, return_condition: "GOOD" })}
                                      className="rounded-lg bg-teal-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-teal-500"
                                    >
                                      📥 {isAr ? "إرجاع" : "Return"}
                                    </button>
                                  </>
                                )}
                                {l.fine_id && l.fine_status === "POSTED" && (
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => handleCollectFine(l.fine_id!)}
                                    className="rounded-lg bg-amber-500 px-2.5 py-1 text-[11px] font-extrabold text-slate-950 hover:bg-amber-400"
                                  >
                                    💵 {isAr ? "تحصيل الغرامة (1101)" : "Collect Fine"}
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Reservations Queue & Uncollected Fines */}
              <div className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div className="mb-3 flex items-center justify-between">
                    <h3 className="text-sm font-extrabold">🔖 {isAr ? "طابور الحجوزات" : "Reservations Queue"} ({reservations.length})</h3>
                    <button
                      type="button"
                      onClick={() => {
                        setModalErr(null);
                        setResForm({ item_id: books[0]?.id || "", student_id: students[0]?.id || "", expires_in_days: 7, notes: "" });
                        setResModalOpen(true);
                      }}
                      className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-bold text-white"
                    >
                      + {isAr ? "حجز كتاب" : "Place Hold"}
                    </button>
                  </div>
                  {reservations.length === 0 ? (
                    <p className="py-4 text-center text-xs text-slate-400">{isAr ? "لا توجد حجوزات حالياً." : "No reservations in queue."}</p>
                  ) : (
                    <div className="divide-y text-xs dark:divide-white/10">
                      {reservations.map((r) => (
                        <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                          <div>
                            <div className="font-bold">
                              #{r.queue_position} · {isAr ? r.title_ar : r.title_en}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              {isAr ? r.borrower_name_ar || r.borrower_name_en : r.borrower_name_en} ({r.status})
                            </div>
                          </div>
                          {r.status === "ACTIVE" && (
                            <div className="flex gap-1.5">
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleFulfillReservation(r.id)}
                                className="rounded bg-emerald-600 px-2 py-1 text-[11px] font-bold text-white"
                              >
                                {isAr ? "تسليم" : "Fulfill"}
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => handleCancelReservation(r.id)}
                                className="rounded border border-rose-200 px-2 py-1 text-[11px] font-bold text-rose-700"
                              >
                                {isAr ? "إلغاء" : "Cancel"}
                              </button>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Library Fines GL Panel */}
                <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <h3 className="mb-3 text-sm font-extrabold">
                    💰 {isAr ? "غرامات المكتبة المرحّلة للقيود (1200/4150)" : "GL-Posted Library Fines (DR 1200 / CR 4150)"}
                  </h3>
                  {fines.length === 0 ? (
                    <p className="py-4 text-center text-xs text-slate-400">{isAr ? "لا توجد غرامات مسجلة." : "No library fines recorded."}</p>
                  ) : (
                    <div className="divide-y text-xs dark:divide-white/10">
                      {fines.slice(0, 10).map((f) => (
                        <div key={f.id} className="flex items-center justify-between py-2">
                          <div>
                            <div className="font-bold">{isAr ? f.full_name_ar || f.full_name_en : f.full_name_en}</div>
                            <div className="font-mono text-[10px] text-slate-400">
                              DR {f.debit_gl_code} / CR {f.credit_gl_code} · {f.amount.toFixed(2)} {f.currency_code}
                            </div>
                          </div>
                          {f.status === "POSTED" ? (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleCollectFine(f.id)}
                              className="rounded-lg bg-amber-500 px-2.5 py-1 text-[11px] font-extrabold text-slate-950"
                            >
                              {isAr ? "تحصيل (1101/1200)" : "Collect (1101/1200)"}
                            </button>
                          ) : (
                            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-extrabold text-emerald-700">
                              {f.status}
                            </span>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </>
      )}

      {/* Modal: Add / Edit Collection */}
      <CrudModal
        open={colModalOpen}
        onClose={() => setColModalOpen(false)}
        title={editingCol ? (isAr ? "تعديل مجموعة مكتبية" : "Edit Library Collection") : (isAr ? "إنشاء مجموعة مكتبية جديدة" : "New Library Collection")}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={saveCollection}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {!editingCol && (
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "رمز المجموعة" : "Collection Code"}</label>
              <input
                required
                value={colForm.code}
                onChange={(e) => setColForm({ ...colForm, code: e.target.value })}
                placeholder="SCI-LIB"
                className="w-full rounded-lg border px-3 py-2 font-mono uppercase dark:bg-slate-950"
              />
            </div>
          )}
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "نطاق المجموعة" : "Scope Type"}</label>
            <select
              value={colForm.scope_type}
              onChange={(e) => setColForm({ ...colForm, scope_type: e.target.value as CollectionRow["scope_type"] })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            >
              <option value="TENANT">TENANT ({terms.wholeEntityLabel})</option>
              <option value="CAMPUS">CAMPUS ({isAr ? "فرع محدد" : "Campus"})</option>
              <option value="GRADE">GRADE ({terms.programSingular})</option>
              <option value="DIGITAL">DIGITAL ({isAr ? "مكتبة رقمية" : "Digital Only"})</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الاسم بالإنجليزية" : "Name (English)"}</label>
            <input
              required
              value={colForm.name_en}
              onChange={(e) => setColForm({ ...colForm, name_en: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الاسم بالعربية" : "Name (Arabic)"}</label>
            <input
              required
              dir="rtl"
              value={colForm.name_ar}
              onChange={(e) => setColForm({ ...colForm, name_ar: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الفرع" : "Campus"}</label>
            <select
              value={colForm.campus_id}
              onChange={(e) => setColForm({ ...colForm, campus_id: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            >
              <option value="">{isAr ? "جميع الفروع" : "All Campuses"}</option>
              {campuses.map((c) => (
                <option key={c.id} value={c.id}>{isAr ? c.name_ar : c.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الصف الدراسي" : "Grade"}</label>
            <select
              value={colForm.grade_id}
              onChange={(e) => setColForm({ ...colForm, grade_id: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            >
              <option value="">{terms.allPrograms}</option>
              {grades.map((g) => (
                <option key={g.id} value={g.id}>{g.code} — {isAr ? g.name_ar : g.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "أيام الإعارة الافتراضية" : "Default Loan Days"}</label>
            <input
              type="number"
              min={1}
              max={365}
              value={colForm.loan_days_default}
              onChange={(e) => setColForm({ ...colForm, loan_days_default: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الغرامة اليومية للتأخير" : "Daily Overdue Fine"}</label>
            <input
              type="number"
              step="0.5"
              min={0}
              value={colForm.daily_fine_amount}
              onChange={(e) => setColForm({ ...colForm, daily_fine_amount: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الحد الأقصى للإعارة للطالب" : "Max Loans Per Student"}</label>
            <input
              type="number"
              min={1}
              max={50}
              value={colForm.max_loans_per_student}
              onChange={(e) => setColForm({ ...colForm, max_loans_per_student: Number(e.target.value) })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            />
          </div>
          <label className="flex items-center gap-2 self-end pb-2 font-semibold">
            <input
              type="checkbox"
              checked={colForm.is_digital_enabled}
              onChange={(e) => setColForm({ ...colForm, is_digital_enabled: e.target.checked })}
            />
            <span>{isAr ? "تفعيل القراءة الرقمية (eBook)" : "Enable Digital eBooks"}</span>
          </label>
          <div className="sm:col-span-2">
            <label className="mb-1 block font-semibold">{isAr ? "الوصف (عربي)" : "Description (AR)"}</label>
            <textarea
              rows={2}
              dir="rtl"
              value={colForm.description_ar}
              onChange={(e) => setColForm({ ...colForm, description_ar: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            />
          </div>
        </div>
      </CrudModal>

      {/* Modal: Catalog / Edit Book */}
      <CrudModal
        open={bookModalOpen}
        onClose={() => setBookModalOpen(false)}
        title={editingBook ? (isAr ? "تعديل بطاقة الكتاب" : "Edit Cataloged Book") : (isAr ? "فهرسة كتاب جديد ونسخه" : "Catalog New Book & Copies")}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={saveBook}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label className="mb-1 block font-semibold">{isAr ? "المجموعة المكتبية" : "Collection"}</label>
            <select
              required
              value={bookForm.collection_id}
              onChange={(e) => setBookForm({ ...bookForm, collection_id: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
            >
              <option value="">{isAr ? "اختر المجموعة..." : "Select collection..."}</option>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>{c.code} — {isAr ? c.name_ar : c.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "عنوان الكتاب (إنجليزي)" : "Title (English)"}</label>
            <input required value={bookForm.title_en} onChange={(e) => setBookForm({ ...bookForm, title_en: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "عنوان الكتاب (عربي)" : "Title (Arabic)"}</label>
            <input required dir="rtl" value={bookForm.title_ar} onChange={(e) => setBookForm({ ...bookForm, title_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "المؤلف" : "Author"}</label>
            <input required value={bookForm.author_name} onChange={(e) => setBookForm({ ...bookForm, author_name: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">ISBN-13</label>
            <input value={bookForm.isbn_13} onChange={(e) => setBookForm({ ...bookForm, isbn_13: e.target.value })} placeholder="978-..." className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "رقم التصنيف (DDC)" : "DDC Call Number"}</label>
            <input required value={bookForm.ddc_call_number} onChange={(e) => setBookForm({ ...bookForm, ddc_call_number: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "دار النشر / السنة" : "Publisher & Year"}</label>
            <div className="flex gap-1.5">
              <input value={bookForm.publisher} onChange={(e) => setBookForm({ ...bookForm, publisher: e.target.value })} placeholder={isAr ? "الناشر" : "Publisher"} className="flex-1 rounded-lg border px-2.5 py-2 dark:bg-slate-950" />
              <input type="number" value={bookForm.publish_year} onChange={(e) => setBookForm({ ...bookForm, publish_year: e.target.value })} placeholder="2026" className="w-20 rounded-lg border px-2 py-2 dark:bg-slate-950" />
            </div>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "اللغة / الوسيط" : "Language / Media"}</label>
            <div className="flex gap-1.5">
              <select value={bookForm.language} onChange={(e) => setBookForm({ ...bookForm, language: e.target.value })} className="w-24 rounded-lg border px-2 py-2 dark:bg-slate-950">
                <option value="ar">العربية</option>
                <option value="en">English</option>
                <option value="fr">Français</option>
              </select>
              <select value={bookForm.media_type} onChange={(e) => setBookForm({ ...bookForm, media_type: e.target.value as BookItemRow["media_type"] })} className="flex-1 rounded-lg border px-2 py-2 dark:bg-slate-950">
                <option value="PRINT">PRINT</option>
                <option value="EBOOK_PDF">EBOOK_PDF</option>
                <option value="EPUB">EPUB</option>
              </select>
            </div>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الوسوم الموضوعية (مفصولة بفاصلة)" : "Subject Tags (comma-separated)"}</label>
            <input value={bookForm.subjects_tags} onChange={(e) => setBookForm({ ...bookForm, subjects_tags: e.target.value })} placeholder="Physics, STEM, Grade 10" className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "صورة الغلاف (PNG/JPG/WEBP)" : "Cover Art Image"}</label>
            <input type="file" accept=".png,.jpg,.jpeg,.webp" onChange={(e) => setCoverFile(e.target.files?.[0] || null)} className="w-full rounded-lg border px-2 py-1.5 text-[11px]" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "ملف الكتاب الرقمي (PDF / EPUB)" : "Digital eBook (PDF / EPUB)"}</label>
            <input type="file" accept=".pdf,.epub" onChange={(e) => setEbookFile(e.target.files?.[0] || null)} className="w-full rounded-lg border px-2 py-1.5 text-[11px]" />
          </div>
          {!editingBook && (
            <div className="grid grid-cols-3 gap-2 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 sm:col-span-2 dark:border-indigo-500/30 dark:bg-indigo-950/20">
              <div>
                <label className="mb-1 block font-bold">{isAr ? "عدد النسخ المطبوعة" : "Initial Copies"}</label>
                <input type="number" min={0} max={100} value={bookForm.initial_copies_count} onChange={(e) => setBookForm({ ...bookForm, initial_copies_count: Number(e.target.value) })} className="w-full rounded-lg border px-2 py-1.5 dark:bg-slate-950" />
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "الممر (Aisle)" : "Aisle"}</label>
                <input value={bookForm.aisle_location} onChange={(e) => setBookForm({ ...bookForm, aisle_location: e.target.value })} className="w-full rounded-lg border px-2 py-1.5 dark:bg-slate-950" />
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "الرف (Shelf)" : "Shelf"}</label>
                <input value={bookForm.shelf_location} onChange={(e) => setBookForm({ ...bookForm, shelf_location: e.target.value })} className="w-full rounded-lg border px-2 py-1.5 dark:bg-slate-950" />
              </div>
            </div>
          )}
          <div className="sm:col-span-2">
            <label className="mb-1 block font-semibold">{isAr ? "نبذة عن الكتاب" : "Summary"}</label>
            <textarea rows={2} value={isAr ? bookForm.summary_ar : bookForm.summary_en} onChange={(e) => setBookForm(isAr ? { ...bookForm, summary_ar: e.target.value } : { ...bookForm, summary_en: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
        </div>
      </CrudModal>

      {/* Modal: Physical Copies & Barcode Labels */}
      <CrudModal
        open={Boolean(copiesTarget)}
        onClose={() => setCopiesTarget(null)}
        title={copiesTarget ? `${isAr ? "نسخ الكتاب:" : "Physical Copies:"} ${isAr ? copiesTarget.title_ar : copiesTarget.title_en}` : ""}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={addBatchCopies}
        submitLabelAr="توليد نسخ إضافية"
        submitLabelEn="Generate Additional Copies"
      >
        <div className="space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
            <div className="font-bold">
              {isAr ? `إجمالي النسخ المسجلة: ${itemCopies.length}` : `Registered Physical Copies: ${itemCopies.length}`}
            </div>
            {copiesTarget && itemCopies.length > 0 && (
              <button
                type="button"
                onClick={() => printBarcodeLabels({ item_ids: [copiesTarget.id] })}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500"
              >
                🖨️ {isAr ? "طباعة ملصقات الباركود PDF" : "Print Barcode Labels PDF"}
              </button>
            )}
          </div>

          <div className="grid grid-cols-4 gap-2 rounded-xl border p-3 dark:border-white/10">
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "العدد" : "Qty"}</label>
              <input type="number" min={1} max={100} value={batchCopyForm.count} onChange={(e) => setBatchCopyForm({ ...batchCopyForm, count: Number(e.target.value) })} className="w-full rounded border px-2 py-1.5 dark:bg-slate-950" />
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "الممر" : "Aisle"}</label>
              <input value={batchCopyForm.aisle_location} onChange={(e) => setBatchCopyForm({ ...batchCopyForm, aisle_location: e.target.value })} className="w-full rounded border px-2 py-1.5 dark:bg-slate-950" />
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "الرف" : "Shelf"}</label>
              <input value={batchCopyForm.shelf_location} onChange={(e) => setBatchCopyForm({ ...batchCopyForm, shelf_location: e.target.value })} className="w-full rounded border px-2 py-1.5 dark:bg-slate-950" />
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "الحالة" : "Condition"}</label>
              <select value={batchCopyForm.condition} onChange={(e) => setBatchCopyForm({ ...batchCopyForm, condition: e.target.value as CopyRow["condition"] })} className="w-full rounded border px-2 py-1.5 dark:bg-slate-950">
                <option value="NEW">NEW</option>
                <option value="GOOD">GOOD</option>
                <option value="WORN">WORN</option>
              </select>
            </div>
          </div>

          {copiesLoading ? (
            <div className="py-4 text-center text-slate-400">{isAr ? "جاري التحميل..." : "Loading copies..."}</div>
          ) : itemCopies.length === 0 ? (
            <div className="py-4 text-center text-slate-400">{isAr ? "لا توجد نسخ مطبوعة بعد." : "No physical copies yet."}</div>
          ) : (
            <div className="max-h-60 divide-y overflow-y-auto rounded-xl border dark:divide-white/10 dark:border-white/10">
              {itemCopies.map((cp) => (
                <div key={cp.id} className="flex items-center justify-between px-3 py-2">
                  <div>
                    <div className="font-mono font-bold text-indigo-700 dark:text-indigo-300">{cp.barcode}</div>
                    <div className="text-[10px] text-slate-500">
                      {cp.accession_no} · {cp.aisle_location || "—"} / {cp.shelf_location || "—"} · {cp.condition}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                        cp.status === "AVAILABLE"
                          ? "bg-emerald-100 text-emerald-700"
                          : cp.status === "LOANED"
                            ? "bg-amber-100 text-amber-800"
                            : "bg-slate-200 text-slate-700"
                      }`}
                    >
                      {cp.status}
                    </span>
                    {cp.status !== "LOANED" && (
                      <button
                        type="button"
                        onClick={() => setDeleting({ url: `/api/v1/library/copies/${cp.id}`, label: cp.barcode })}
                        className="text-rose-600 hover:underline"
                      >
                        ✕
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </CrudModal>

      {/* Modal: Place Hold / Reservation */}
      <CrudModal
        open={resModalOpen}
        onClose={() => setResModalOpen(false)}
        title={isAr ? "حجز كتاب لطالب" : "Place Library Book Reservation"}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={createReservation}
      >
        <div className="space-y-3 text-xs">
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الكتاب" : "Book Title"}</label>
            <select required value={resForm.item_id} onChange={(e) => setResForm({ ...resForm, item_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              {books.map((b) => (
                <option key={b.id} value={b.id}>{isAr ? b.title_ar : b.title_en} ({b.available_copies}/{b.total_copies})</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الطالب" : "Student"}</label>
            <select required value={resForm.student_id} onChange={(e) => setResForm({ ...resForm, student_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              {students.map((s) => (
                <option key={s.id} value={s.id}>{s.admission_no} — {isAr ? s.full_name_ar : s.full_name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "مدة صلاحية الحجز (أيام)" : "Hold Expiry (Days)"}</label>
            <input type="number" min={1} max={30} value={resForm.expires_in_days} onChange={(e) => setResForm({ ...resForm, expires_in_days: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        onCancel={() => setDeleting(null)}
        onConfirm={confirmDelete}
        isAr={isAr}
        busy={busy}
        itemLabel={deleting?.label || ""}
      />

      <BookDocumentPreviewModal
        open={Boolean(previewDoc)}
        doc={previewDoc}
        isAr={isAr}
        onClose={() => setPreviewDoc(null)}
      />
    </div>
  );
}
