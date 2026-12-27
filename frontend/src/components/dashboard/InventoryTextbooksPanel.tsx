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

interface InventoryTextbooksPanelProps {
  campusId?: string | null;
}

type ItemType = "TEXTBOOK" | "UNIFORM" | "LAB_SUPPLY" | "IT_EQUIPMENT" | "STATIONERY" | "GENERAL";

interface InventoryItemRow {
  id: string;
  campus_id: string;
  campus_name_en?: string | null;
  campus_name_ar?: string | null;
  sku: string;
  item_category: string;
  item_type: ItemType;
  grade_id: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  subject_id: string | null;
  subject_code?: string | null;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  isbn_or_sku: string | null;
  name_en: string;
  name_ar: string;
  warehouse_location: string | null;
  unit_of_measure: string;
  quantity_on_hand: number;
  ledger_balance: number;
  movement_count: number;
  reorder_level: number;
  is_low_stock: boolean;
  unit_cost: number;
  sale_price: number;
  supplier_vendor_id: string | null;
  vendor_name_en?: string | null;
  vendor_name_ar?: string | null;
  cover_or_photo_url: string | null;
  spec_sheet_url: string | null;
  spec_sheet_stream_url?: string | null;
  description_en?: string | null;
  description_ar?: string | null;
}

interface StockMovementRow {
  id: string;
  item_id: string;
  sku: string;
  item_type: string;
  item_name_en: string;
  item_name_ar: string;
  campus_name_en?: string | null;
  campus_name_ar?: string | null;
  target_campus_name_en?: string | null;
  target_campus_name_ar?: string | null;
  movement_type: string;
  quantity_delta: number;
  balance_after: number;
  unit_cost: number;
  reference_doc: string | null;
  student_code?: string | null;
  student_name_en?: string | null;
  student_name_ar?: string | null;
  actor_name_en?: string | null;
  actor_name_ar?: string | null;
  notes: string | null;
  created_at: string;
}

interface KitItemRow {
  id: string;
  inventory_item_id: string;
  sku: string;
  item_type: string;
  name_en: string;
  name_ar: string;
  quantity_per_student: number;
  quantity_on_hand: number;
  is_mandatory: boolean;
}

interface TextbookKitRow {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  grade_id: string;
  grade_code: string;
  grade_name_en: string;
  grade_name_ar: string;
  academic_year_id: string;
  academic_year_code: string;
  is_returnable: boolean;
  issued_count: number;
  returned_count: number;
  items: KitItemRow[];
}

interface DistributionRow {
  id: string;
  distribution_no: string;
  kit_id: string;
  kit_code: string;
  kit_name_en: string;
  kit_name_ar: string;
  is_returnable: boolean;
  student_id: string;
  admission_no: string;
  student_name_en: string;
  student_name_ar: string;
  grade_name_en: string;
  grade_name_ar: string;
  section_name_en?: string | null;
  section_name_ar?: string | null;
  status: string;
  issue_condition: string;
  return_condition: string | null;
  items_json: Array<{
    inventory_item_id: string;
    sku: string;
    name_en: string;
    name_ar: string;
    issued_qty: number;
    returned_qty: number;
  }>;
  issued_at: string;
  returned_at: string | null;
  receipt_pdf_url: string;
}

const ITEM_TYPES: Array<{ id: ItemType; en: string; ar: string }> = [
  { id: "TEXTBOOK", en: "Textbook", ar: "كتاب مدرسي" },
  { id: "UNIFORM", en: "Uniform", ar: "زي مدرسي" },
  { id: "LAB_SUPPLY", en: "Lab Supply", ar: "مستلزمات مختبر" },
  { id: "IT_EQUIPMENT", en: "IT Equipment", ar: "أجهزة تقنية" },
  { id: "STATIONERY", en: "Stationery", ar: "قرطاسية" },
  { id: "GENERAL", en: "General", ar: "عام" },
];

export default function InventoryTextbooksPanel({ campusId }: InventoryTextbooksPanelProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [activeTab, setActiveTab] = useState<"items" | "ledger" | "kits">("items");
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Data
  const [items, setItems] = useState<InventoryItemRow[]>([]);
  const [movements, setMovements] = useState<StockMovementRow[]>([]);
  const [kits, setKits] = useState<TextbookKitRow[]>([]);
  const [distributions, setDistributions] = useState<DistributionRow[]>([]);
  const [campuses, setCampuses] = useState<Array<{ id: string; name_en: string; name_ar: string }>>([]);
  const [grades, setGrades] = useState<Array<{ id: string; code: string; name_en: string; name_ar: string }>>([]);
  const [subjects, setSubjects] = useState<Array<{ id: string; code: string; name_en: string; name_ar: string }>>([]);
  const [years, setYears] = useState<Array<{ id: string; code: string; name_en: string; name_ar: string; is_current?: boolean }>>([]);
  const [sections, setSections] = useState<Array<{ id: string; name_en: string; name_ar: string; program_grade_id?: string }>>([]);
  const [vendors, setVendors] = useState<Array<{ id: string; name_en: string; name_ar: string }>>([]);
  const [students, setStudents] = useState<Array<{ id: string; admission_no: string; full_name_en: string; full_name_ar: string }>>([]);

  // Filters
  const [search, setSearch] = useState("");
  const [filterType, setFilterType] = useState<string>("");
  const [filterGrade, setFilterGrade] = useState<string>("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [movFilterType, setMovFilterType] = useState<string>("ALL");

  // Modals
  const [itemModalOpen, setItemModalOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<InventoryItemRow | null>(null);
  const [itemForm, setItemForm] = useState({
    campus_id: "",
    sku: "",
    isbn_or_sku: "",
    item_type: "TEXTBOOK" as ItemType,
    grade_id: "",
    subject_id: "",
    name_en: "",
    name_ar: "",
    warehouse_location: "WH-MAIN",
    unit_of_measure: "PCS",
    quantity_on_hand: 20,
    reorder_level: 5,
    unit_cost: 4,
    sale_price: 6,
    supplier_vendor_id: "",
  });
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [specFile, setSpecFile] = useState<File | null>(null);

  // Stock Movement Quick Modal
  const [movModalItem, setMovModalItem] = useState<InventoryItemRow | null>(null);
  const [movForm, setMovForm] = useState({
    movement_type: "STOCK_IN" as "STOCK_IN" | "STOCK_OUT" | "TRANSFER" | "ADJUSTMENT",
    quantity: 10,
    adjustment_direction: "INCREASE" as "INCREASE" | "DECREASE",
    target_campus_id: "",
    unit_cost: "",
    reference_doc: "",
    notes: "",
  });

  // Textbook Kit Creator Modal
  const [kitModalOpen, setKitModalOpen] = useState(false);
  const [kitForm, setKitForm] = useState({
    code: "",
    name_en: "",
    name_ar: "",
    grade_id: "",
    academic_year_id: "",
    is_returnable: true,
    items: [] as Array<{ inventory_item_id: string; quantity_per_student: number }>,
  });

  // Bulk Issue Kit Modal
  const [issueKit, setIssueKit] = useState<TextbookKitRow | null>(null);
  const [issueForm, setIssueForm] = useState({
    mode: "section" as "section" | "students",
    section_id: "",
    student_ids: [] as string[],
    issue_condition: "NEW" as "NEW" | "GOOD" | "WORN",
    notes: "",
  });

  // Year-End Return Modal
  const [returnDist, setReturnDist] = useState<DistributionRow | null>(null);
  const [returnForm, setReturnForm] = useState({
    return_condition: "GOOD" as "NEW" | "GOOD" | "WORN" | "DAMAGED" | "LOST",
    notes: "",
  });

  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [its, movs, kts, dists, cmps, grds, subs, yrs, secs, vnds, stus] = await Promise.all([
        clientApiFetch<InventoryItemRow[]>("/api/v1/operations/inventory/items", { locale }).catch(() => []),
        clientApiFetch<StockMovementRow[]>(`/api/v1/operations/inventory/movements?movement_type=${movFilterType}`, { locale }).catch(() => []),
        clientApiFetch<TextbookKitRow[]>("/api/v1/operations/textbook-kits", { locale }).catch(() => []),
        clientApiFetch<DistributionRow[]>("/api/v1/operations/textbook-kits/distributions", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; name_en: string; name_ar: string }>>("/api/v1/sis/campuses", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; code: string; name_en: string; name_ar: string }>>("/api/v1/academics/programs", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; code: string; name_en: string; name_ar: string }>>("/api/v1/academics/subjects", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; code: string; name_en: string; name_ar: string; is_current?: boolean }>>("/api/v1/academics/years", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; name_en: string; name_ar: string; program_grade_id?: string }>>("/api/v1/academics/sections", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; name_en: string; name_ar: string }>>("/api/v1/finance/ap/vendors", { locale }).catch(() => []),
        clientApiFetch<Array<{ id: string; admission_no: string; full_name_en: string; full_name_ar: string }>>("/api/v1/sis/students?limit=250", { locale }).catch(() => []),
      ]);
      setItems(Array.isArray(its) ? its : []);
      setMovements(Array.isArray(movs) ? movs : []);
      setKits(Array.isArray(kts) ? kts : []);
      setDistributions(Array.isArray(dists) ? dists : []);
      setCampuses(Array.isArray(cmps) ? cmps : []);
      setGrades(Array.isArray(grds) ? grds : []);
      setSubjects(Array.isArray(subs) ? subs : []);
      setYears(Array.isArray(yrs) ? yrs : []);
      setSections(Array.isArray(secs) ? secs : []);
      setVendors(Array.isArray(vnds) ? vnds : []);
      setStudents(Array.isArray(stus) ? stus : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load inventory & textbooks studio.");
    } finally {
      setLoading(false);
    }
  }, [locale, movFilterType]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((i) => {
      if (filterType && i.item_type !== filterType) return false;
      if (filterGrade && i.grade_id !== filterGrade) return false;
      if (lowStockOnly && !i.is_low_stock) return false;
      if (!q) return true;
      return (
        i.sku.toLowerCase().includes(q) ||
        (i.isbn_or_sku || "").toLowerCase().includes(q) ||
        i.name_en.toLowerCase().includes(q) ||
        i.name_ar.toLowerCase().includes(q)
      );
    });
  }, [items, search, filterType, filterGrade, lowStockOnly]);

  const distSel = useBulkSelection(distributions, (d) => d.id);

  // KPI metrics
  const totalUnits = useMemo(() => items.reduce((a, i) => a + (i.quantity_on_hand || 0), 0), [items]);
  const lowStockCount = useMemo(() => items.filter((i) => i.is_low_stock).length, [items]);
  const stockValue = useMemo(
    () => items.reduce((a, i) => a + (i.quantity_on_hand || 0) * (i.unit_cost || 0), 0),
    [items],
  );

  // ------------------------------------------------------------------
  // Handlers: Inventory Item CRUD + Media
  // ------------------------------------------------------------------
  function openCreateItem() {
    setEditingItem(null);
    setModalErr(null);
    setPhotoFile(null);
    setSpecFile(null);
    setItemForm({
      campus_id: campusId || campuses[0]?.id || "",
      sku: "",
      isbn_or_sku: "",
      item_type: "TEXTBOOK",
      grade_id: "",
      subject_id: "",
      name_en: "",
      name_ar: "",
      warehouse_location: "WH-A1",
      unit_of_measure: "PCS",
      quantity_on_hand: 25,
      reorder_level: 5,
      unit_cost: 5,
      sale_price: 8,
      supplier_vendor_id: "",
    });
    setItemModalOpen(true);
  }

  function openEditItem(it: InventoryItemRow) {
    setEditingItem(it);
    setModalErr(null);
    setPhotoFile(null);
    setSpecFile(null);
    setItemForm({
      campus_id: it.campus_id,
      sku: it.sku,
      isbn_or_sku: it.isbn_or_sku || it.sku,
      item_type: it.item_type || "GENERAL",
      grade_id: it.grade_id || "",
      subject_id: it.subject_id || "",
      name_en: it.name_en,
      name_ar: it.name_ar,
      warehouse_location: it.warehouse_location || "",
      unit_of_measure: it.unit_of_measure || "PCS",
      quantity_on_hand: it.quantity_on_hand,
      reorder_level: it.reorder_level,
      unit_cost: it.unit_cost,
      sale_price: it.sale_price,
      supplier_vendor_id: it.supplier_vendor_id || "",
    });
    setItemModalOpen(true);
  }

  async function saveItem() {
    setBusy(true);
    setModalErr(null);
    try {
      const payload: Record<string, unknown> = {
        item_type: itemForm.item_type,
        grade_id: itemForm.grade_id || null,
        subject_id: itemForm.subject_id || null,
        isbn_or_sku: itemForm.isbn_or_sku.trim() || itemForm.sku.trim().toUpperCase(),
        name_en: itemForm.name_en.trim(),
        name_ar: itemForm.name_ar.trim(),
        warehouse_location: itemForm.warehouse_location.trim() || null,
        unit_of_measure: itemForm.unit_of_measure.trim().toUpperCase() || "PCS",
        reorder_level: Number(itemForm.reorder_level) || 0,
        unit_cost: Number(itemForm.unit_cost) || 0,
        sale_price: Number(itemForm.sale_price) || 0,
        unit_price: Number(itemForm.sale_price) || 0,
        supplier_vendor_id: itemForm.supplier_vendor_id || null,
      };
      let targetId = editingItem?.id || "";
      if (editingItem) {
        await clientApiFetch(`/api/v1/operations/inventory/items/${editingItem.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(payload),
        });
      } else {
        const created = await clientApiFetch<{ id: string }>("/api/v1/operations/inventory/items", {
          method: "POST",
          locale,
          body: JSON.stringify({
            ...payload,
            campus_id: itemForm.campus_id || campusId || campuses[0]?.id,
            sku: itemForm.sku.trim().toUpperCase(),
            quantity_on_hand: Number(itemForm.quantity_on_hand) || 0,
          }),
        });
        targetId = created.id;
      }

      if (photoFile && targetId) {
        const fd = new FormData();
        fd.append("file", photoFile);
        const res = await fetch(`/api/v1/operations/inventory/items/${targetId}/upload-media?kind=photo`, {
          method: "POST",
          credentials: "include",
          headers: { "X-Requested-With": "school-erp-web" },
          body: fd,
        });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || "Photo upload failed.");
        }
      }

      if (specFile && targetId) {
        const fd = new FormData();
        fd.append("file", specFile);
        const res = await fetch(`/api/v1/operations/inventory/items/${targetId}/upload-media?kind=spec_sheet`, {
          method: "POST",
          credentials: "include",
          headers: { "X-Requested-With": "school-erp-web" },
          body: fd,
        });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || "Spec sheet upload failed.");
        }
      }

      setItemModalOpen(false);
      setNotice(editingItem ? (isAr ? "تم تحديث الصنف المخزني." : "Inventory item updated.") : (isAr ? "تمت إضافة الصنف المخزني بنجاح." : "Inventory item created."));
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save inventory item.");
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------------
  // Handlers: Atomic Stock Movement (In / Out / Transfer / Adjust)
  // ------------------------------------------------------------------
  function openMovementModal(it: InventoryItemRow, defaultType: "STOCK_IN" | "STOCK_OUT" | "TRANSFER" | "ADJUSTMENT") {
    setMovModalItem(it);
    setModalErr(null);
    setMovForm({
      movement_type: defaultType,
      quantity: 10,
      adjustment_direction: "INCREASE",
      target_campus_id: campuses.find((c) => c.id !== it.campus_id)?.id || "",
      unit_cost: String(it.unit_cost || 0),
      reference_doc: "",
      notes: "",
    });
  }

  async function submitMovement() {
    if (!movModalItem) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ quantity_on_hand: number }>("/api/v1/operations/inventory/movements", {
        method: "POST",
        locale,
        body: JSON.stringify({
          item_id: movModalItem.id,
          movement_type: movForm.movement_type,
          quantity: Number(movForm.quantity) || 1,
          adjustment_direction: movForm.adjustment_direction,
          target_campus_id: movForm.movement_type === "TRANSFER" ? movForm.target_campus_id : null,
          unit_cost: movForm.unit_cost ? Number(movForm.unit_cost) : null,
          reference_doc: movForm.reference_doc.trim() || null,
          notes: movForm.notes.trim() || null,
        }),
      });
      setMovModalItem(null);
      setNotice(
        isAr
          ? `تم تسجيل حركة المخزون بنجاح — الرصيد الحالي: ${res.quantity_on_hand}`
          : `Stock movement recorded — New balance: ${res.quantity_on_hand}`,
      );
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Stock movement failed.");
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------------
  // Handlers: Grade Textbook Kits & Bulk Student Distribution
  // ------------------------------------------------------------------
  function openCreateKit() {
    setModalErr(null);
    const curYr = years.find((y) => y.is_current) || years[0];
    const firstTextbook = items.find((i) => i.item_type === "TEXTBOOK") || items[0];
    setKitForm({
      code: "",
      name_en: "",
      name_ar: "",
      grade_id: grades[0]?.id || "",
      academic_year_id: curYr?.id || "",
      is_returnable: true,
      items: firstTextbook ? [{ inventory_item_id: firstTextbook.id, quantity_per_student: 1 }] : [],
    });
    setKitModalOpen(true);
  }

  async function saveKit() {
    setBusy(true);
    setModalErr(null);
    try {
      if (kitForm.items.length === 0) {
        throw new Error(isAr ? "أضف صنفاً واحداً على الأقل إلى الحزمة." : "Add at least one item to the textbook kit.");
      }
      await clientApiFetch("/api/v1/operations/textbook-kits", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || campuses[0]?.id || null,
          code: kitForm.code.trim().toUpperCase(),
          name_en: kitForm.name_en.trim(),
          name_ar: kitForm.name_ar.trim(),
          grade_id: kitForm.grade_id,
          academic_year_id: kitForm.academic_year_id,
          is_returnable: kitForm.is_returnable,
          items: kitForm.items.map((x) => ({
            inventory_item_id: x.inventory_item_id,
            quantity_per_student: Number(x.quantity_per_student) || 1,
            is_mandatory: true,
          })),
        }),
      });
      setKitModalOpen(false);
      setNotice(isAr ? `تم إنشاء حزمة ${terms.textbooksLabel} بنجاح.` : "Kit created.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save kit.");
    } finally {
      setBusy(false);
    }
  }

  function openBulkIssueModal(k: TextbookKitRow) {
    setIssueKit(k);
    setModalErr(null);
    const matchingSec = sections.find((s) => s.program_grade_id === k.grade_id) || sections[0];
    setIssueForm({
      mode: "section",
      section_id: matchingSec?.id || "",
      student_ids: [],
      issue_condition: "NEW",
      notes: "",
    });
  }

  async function submitBulkIssue() {
    if (!issueKit) return;
    setBusy(true);
    setModalErr(null);
    try {
      const body =
        issueForm.mode === "section"
          ? { section_id: issueForm.section_id, issue_condition: issueForm.issue_condition, notes: issueForm.notes.trim() || null }
          : { student_ids: issueForm.student_ids, issue_condition: issueForm.issue_condition, notes: issueForm.notes.trim() || null };
      const res = await clientApiFetch<{ issued_count: number; skipped_count: number }>(
        `/api/v1/operations/textbook-kits/${issueKit.id}/bulk-issue`,
        {
          method: "POST",
          locale,
          body: JSON.stringify(body),
        },
      );
      setIssueKit(null);
      setNotice(
        isAr
          ? `تم تسليم الحزمة إلى ${res.issued_count} طالب (تم تخطي ${res.skipped_count} مستلمين سابقاً) وخصم الكميات تلقائياً من المخزون.`
          : `Issued kit to ${res.issued_count} students (${res.skipped_count} already issued skipped) and atomically decremented stock.`,
      );
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Bulk issue failed.");
    } finally {
      setBusy(false);
    }
  }

  async function submitReturnDistribution() {
    if (!returnDist) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch(`/api/v1/operations/textbook-kits/distributions/${returnDist.id}/return`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          return_condition: returnForm.return_condition,
          notes: returnForm.notes.trim() || null,
        }),
      });
      setReturnDist(null);
      setNotice(isAr ? "تم استلام الكتب المرجعة وإعادتها إلى رصيد المخزون." : "Textbooks returned and stock balance restored.");
      await loadAll();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Return workflow failed.");
    } finally {
      setBusy(false);
    }
  }

  async function exportMovements(fmt: "csv" | "pdf") {
    setBusy(true);
    setError(null);
    try {
      await downloadBulkBinary(
        `/api/v1/operations/inventory/movements/export?fmt=${fmt}&movement_type=${movFilterType}&locale=${locale}`,
        {
          method: "GET",
          locale,
          fallbackFilename: `stock_movements.${fmt}`,
        },
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Export failed.");
    } finally {
      setBusy(false);
    }
  }

  async function printBatchReceipts() {
    if (distSel.selectedCount === 0) return;
    setBusy(true);
    setError(null);
    try {
      await downloadBulkBinary("/api/v1/operations/textbook-kits/distributions/batch-receipts-pdf", {
        method: "POST",
        locale,
        body: { distribution_ids: distSel.selectedIds, locale },
        fallbackFilename: "textbook_handover_receipts.pdf",
      });
      setNotice(isAr ? "تم تنزيل حزمة سندات التسليم الرسمية PDF." : "Batch handover receipts PDF downloaded.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Batch receipt PDF failed.");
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
      setNotice(isAr ? "تمت العملية بنجاح." : "Record removed.");
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="space-y-5">
      {/* Studio Hero Header */}
      <div className="rounded-2xl border border-slate-200 bg-gradient-to-br from-slate-900 via-emerald-950 to-indigo-950 p-5 text-white shadow-lg dark:border-white/10">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[11px] font-extrabold uppercase tracking-wider text-emerald-300">
              {terms.inventoryStudioTitle}
            </div>
            <h2 className="mt-1 text-lg font-extrabold">
              {isAr ? "إدارة المخزون، دفتر الحركات الذري، وحزم توزيع الكتب للطلاب" : "Stock Control, Immutable Movement Ledger & Grade Textbook Kits"}
            </h2>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={openCreateKit}
              className="rounded-xl border border-white/20 bg-white/10 px-3.5 py-2 text-xs font-bold text-white hover:bg-white/20"
            >
              + {isAr ? "حزمة كتب صفية" : "New Textbook Kit"}
            </button>
            <button
              type="button"
              onClick={openCreateItem}
              className="rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-extrabold text-slate-950 hover:bg-emerald-400"
            >
              + {isAr ? "صنف مخزني جديد" : "Add Inventory Item"}
            </button>
          </div>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-4">
          <div className="rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="text-[11px] text-slate-300">{isAr ? "إجمالي الأصناف / الوحدات" : "SKUs / Total Units"}</div>
            <div className="mt-1 text-xl font-extrabold">{items.length} / {totalUnits.toLocaleString()}</div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="text-[11px] text-slate-300">{isAr ? "تنبيهات انخفاض المخزون" : "Low-Stock Alerts"}</div>
            <div className={`mt-1 text-xl font-extrabold ${lowStockCount > 0 ? "text-amber-300" : "text-emerald-300"}`}>
              {lowStockCount}
            </div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="text-[11px] text-slate-300">{isAr ? "قيمة المخزون بالتكلفة" : "Inventory Cost Value"}</div>
            <div className="mt-1 text-xl font-extrabold">{stockValue.toLocaleString(undefined, { maximumFractionDigits: 2 })}</div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="text-[11px] text-slate-300">{isAr ? "حزم الكتب / سندات التوزيع" : "Grade Kits / Distributions"}</div>
            <div className="mt-1 text-xl font-extrabold">{kits.length} / {distributions.length}</div>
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

      {/* 3 Primary Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap gap-1.5">
          {(
            [
              ["items", `Items & ${terms.textbooksLabel}`, `المخزون و${terms.textbooksLabel}`, items.length],
              ["ledger", "Stock Movement Ledger", "حركة المخزون", movements.length],
              ["kits", "Grade Textbook Kits & Distribution", "توزيع الكتب والزي للطلاب", kits.length],
            ] as const
          ).map(([id, en, ar, cnt]) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`rounded-lg px-3.5 py-2 text-xs font-bold transition ${
                activeTab === id
                  ? "bg-emerald-600 text-white shadow-sm"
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
          {isAr ? "جاري تحميل بيانات المخزون والكتب..." : "Loading inventory & textbooks studio..."}
        </div>
      ) : (
        <>
          {/* TAB 1: ITEMS & TEXTBOOKS */}
          {activeTab === "items" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs dark:border-white/10 dark:bg-slate-900">
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder={isAr ? "بحث بالاسم، SKU، أو ISBN..." : "Search name, SKU, or ISBN..."}
                    className="w-60 rounded-lg border px-3 py-1.5 dark:border-white/10 dark:bg-slate-950"
                  />
                  <select
                    value={filterType}
                    onChange={(e) => setFilterType(e.target.value)}
                    className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "كل الأنواع" : "All Types"}</option>
                    {ITEM_TYPES.map((t) => (
                      <option key={t.id} value={t.id}>{isAr ? t.ar : t.en}</option>
                    ))}
                  </select>
                  <select
                    value={filterGrade}
                    onChange={(e) => setFilterGrade(e.target.value)}
                    className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                  >
                    <option value="">{terms.allPrograms}</option>
                    {grades.map((g) => (
                      <option key={g.id} value={g.id}>{isAr ? g.name_ar : g.name_en}</option>
                    ))}
                  </select>
                  <label className="flex items-center gap-1.5 font-bold text-amber-700 dark:text-amber-300">
                    <input type="checkbox" checked={lowStockOnly} onChange={(e) => setLowStockOnly(e.target.checked)} />
                    <span>⚠️ {isAr ? "نقص المخزون فقط" : "Low Stock Only"}</span>
                  </label>
                </div>
              </div>

              {filteredItems.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد أصناف مخزنية مطابقة"
                  titleEn="No matching inventory items"
                  descAr={`أضف ${terms.textbooksLabel} والمستلزمات لمتابعة الأرصدة والتوزيع.`}
                  descEn="Add textbooks, uniforms, and supplies to track live stock balances."
                  ctaLabelAr="إضافة صنف"
                  ctaLabelEn="Add Item"
                  onAdd={openCreateItem}
                />
              ) : (
                <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
                  <table className="w-full text-start text-xs">
                    <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-800/60">
                      <tr>
                        <th className="p-3">{isAr ? "الصنف / SKU" : "Item / SKU"}</th>
                        <th className="p-3">{isAr ? `النوع / ${terms.programSingular} و${terms.subjectSingular}` : `Type / ${terms.programSingular} & ${terms.subjectSingular}`}</th>
                        <th className="p-3">{isAr ? "الموقع" : "Location"}</th>
                        <th className="p-3">{isAr ? "الرصيد / حد الطلب" : "On Hand / Reorder"}</th>
                        <th className="p-3">{isAr ? "التكلفة / البيع" : "Cost / Sale"}</th>
                        <th className="p-3">{isAr ? "حركات سريعة وإدارة" : "Quick Stock & Actions"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y dark:divide-white/10">
                      {filteredItems.map((it) => (
                        <tr key={it.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="p-3">
                            <div className="flex items-center gap-2.5">
                              {it.cover_or_photo_url ? (
                                // eslint-disable-next-line @next/next/no-img-element
                                <img src={it.cover_or_photo_url} alt={it.name_en} className="h-10 w-10 rounded-lg border object-cover" />
                              ) : (
                                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-emerald-50 text-base dark:bg-emerald-950">
                                  {it.item_type === "TEXTBOOK" ? "📘" : it.item_type === "UNIFORM" ? "👕" : "📦"}
                                </div>
                              )}
                              <div>
                                <div className="font-bold">{isAr ? it.name_ar : it.name_en}</div>
                                <div className="font-mono text-[10px] text-slate-400">
                                  {it.sku} {it.isbn_or_sku && it.isbn_or_sku !== it.sku ? `· ${it.isbn_or_sku}` : ""}
                                </div>
                              </div>
                            </div>
                          </td>
                          <td className="p-3">
                            <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                              {it.item_type}
                            </span>
                            {(it.grade_name_en || it.subject_name_en) && (
                              <div className="mt-1 text-[11px] text-slate-500">
                                {[
                                  isAr ? it.grade_name_ar : it.grade_name_en,
                                  isAr ? it.subject_name_ar : it.subject_name_en,
                                ]
                                  .filter(Boolean)
                                  .join(" · ")}
                              </div>
                            )}
                          </td>
                          <td className="p-3 text-[11px]">
                            <div>{it.warehouse_location || "—"}</div>
                            <div className="text-slate-400">{isAr ? it.campus_name_ar : it.campus_name_en}</div>
                          </td>
                          <td className="p-3">
                            <div className="flex items-center gap-1.5">
                              <span className={`text-sm font-extrabold ${it.is_low_stock ? "text-rose-600" : "text-emerald-700"}`}>
                                {it.quantity_on_hand}
                              </span>
                              <span className="text-[10px] text-slate-400">{it.unit_of_measure}</span>
                            </div>
                            <div className="text-[10px] text-slate-400">
                              {isAr ? `حد إعادة الطلب: ${it.reorder_level}` : `Reorder <= ${it.reorder_level}`}
                            </div>
                          </td>
                          <td className="p-3 font-mono text-[11px]">
                            <div>{it.unit_cost.toFixed(2)}</div>
                            <div className="text-emerald-700">{it.sale_price.toFixed(2)}</div>
                          </td>
                          <td className="p-3">
                            <div className="flex flex-wrap gap-1">
                              <button
                                type="button"
                                onClick={() => openMovementModal(it, "STOCK_IN")}
                                className="rounded bg-emerald-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-emerald-500"
                              >
                                +{isAr ? "توريد" : "In"}
                              </button>
                              <button
                                type="button"
                                onClick={() => openMovementModal(it, "STOCK_OUT")}
                                className="rounded bg-amber-500 px-2 py-1 text-[11px] font-bold text-slate-950 hover:bg-amber-400"
                              >
                                −{isAr ? "صرف" : "Out"}
                              </button>
                              <button
                                type="button"
                                onClick={() => openMovementModal(it, "ADJUSTMENT")}
                                className="rounded border px-2 py-1 text-[11px] font-semibold hover:bg-slate-50 dark:border-white/10"
                              >
                                {isAr ? "تسوية/نقل" : "Adjust"}
                              </button>
                              {it.spec_sheet_stream_url && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setPreviewDoc({
                                      id: it.id,
                                      title_en: it.name_en,
                                      title_ar: it.name_ar,
                                      resource_type: "SPEC_SHEET",
                                      mime_type: it.spec_sheet_url?.endsWith(".pdf") ? "application/pdf" : "image/png",
                                      stream_url: it.spec_sheet_stream_url,
                                    })
                                  }
                                  className="rounded border border-indigo-200 px-2 py-1 text-[11px] font-semibold text-indigo-700"
                                >
                                  📄
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => openEditItem(it)}
                                className="rounded border px-2 py-1 text-[11px] font-semibold dark:border-white/10"
                              >
                                {isAr ? "تعديل" : "Edit"}
                              </button>
                              <button
                                type="button"
                                onClick={() => setDeleting({ url: `/api/v1/operations/inventory/items/${it.id}`, label: isAr ? it.name_ar : it.name_en })}
                                className="rounded border border-rose-200 px-2 py-1 text-[11px] text-rose-700"
                              >
                                ✕
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* TAB 2: IMMUTABLE STOCK MOVEMENT LEDGER */}
          {activeTab === "ledger" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs dark:border-white/10 dark:bg-slate-900">
                <div className="flex flex-wrap gap-1.5">
                  {["ALL", "STOCK_IN", "STOCK_OUT", "TRANSFER", "ADJUSTMENT", "STUDENT_ISSUE", "STUDENT_RETURN"].map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setMovFilterType(t)}
                      className={`rounded-lg px-2.5 py-1 font-bold ${
                        movFilterType === t
                          ? "bg-emerald-600 text-white"
                          : "border text-slate-600 dark:border-white/10 dark:text-slate-300"
                      }`}
                    >
                      {t}
                    </button>
                  ))}
                </div>
                <div className="flex gap-1.5">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => exportMovements("csv")}
                    className="rounded-lg border px-3 py-1.5 font-bold hover:bg-slate-50 dark:border-white/10"
                  >
                    📄 CSV
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => exportMovements("pdf")}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500"
                  >
                    🖨️ {isAr ? "تصدير PDF" : "Export PDF"}
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
                <table className="w-full text-start text-xs">
                  <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-800/60">
                    <tr>
                      <th className="p-3">{isAr ? "التاريخ" : "Timestamp"}</th>
                      <th className="p-3">{isAr ? "الصنف" : "Item"}</th>
                      <th className="p-3">{isAr ? "نوع الحركة" : "Movement"}</th>
                      <th className="p-3">{isAr ? "التغير" : "Delta"}</th>
                      <th className="p-3">{isAr ? "الرصيد بعد" : "Balance After"}</th>
                      <th className="p-3">{isAr ? "المرجع / الطالب" : "Ref / Student"}</th>
                      <th className="p-3">{isAr ? "المسؤول" : "Actor"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/10">
                    {movements.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="p-8 text-center text-slate-400">
                          {isAr ? "لا توجد حركات مخزنية مسجلة." : "No stock movements recorded yet."}
                        </td>
                      </tr>
                    ) : (
                      movements.map((m) => (
                        <tr key={m.id}>
                          <td className="p-3 font-mono text-[11px] text-slate-500">{m.created_at.slice(0, 16).replace("T", " ")}</td>
                          <td className="p-3">
                            <div className="font-bold">{isAr ? m.item_name_ar : m.item_name_en}</div>
                            <div className="font-mono text-[10px] text-slate-400">{m.sku}</div>
                          </td>
                          <td className="p-3">
                            <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-bold dark:bg-slate-800">
                              {m.movement_type}
                            </span>
                          </td>
                          <td className={`p-3 font-mono font-extrabold ${m.quantity_delta > 0 ? "text-emerald-600" : "text-rose-600"}`}>
                            {m.quantity_delta > 0 ? `+${m.quantity_delta}` : m.quantity_delta}
                          </td>
                          <td className="p-3 font-mono font-bold">{m.balance_after}</td>
                          <td className="p-3 text-[11px]">
                            <div className="font-mono">{m.reference_doc || "—"}</div>
                            {m.student_name_en && (
                              <div className="text-indigo-600">
                                {isAr ? m.student_name_ar : m.student_name_en} ({m.student_code})
                              </div>
                            )}
                          </td>
                          <td className="p-3 text-[11px] text-slate-500">{isAr ? m.actor_name_ar : m.actor_name_en}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* TAB 3: GRADE TEXTBOOK KITS & STUDENT DISTRIBUTION */}
          {activeTab === "kits" && (
            <div className="space-y-5">
              {/* Grade Kits Grid */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-extrabold">{isAr ? `حزم ${terms.textbooksLabel} حسب ${terms.programSingular}` : `${terms.programSingular} ${terms.textbooksLabel} Kits`}</h3>
                  <button
                    type="button"
                    onClick={openCreateKit}
                    className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-500"
                  >
                    + {isAr ? "إنشاء حزمة صفية" : "Create Grade Kit"}
                  </button>
                </div>

                {kits.length === 0 ? (
                  <CrudEmptyState
                    isAr={isAr}
                    titleAr={`لا توجد حزم ${terms.textbooksLabel} بعد`}
                    titleEn="No textbook kits defined yet"
                    descAr="أنشئ حزمة كتب/زي لكل صف دراسي لتوزيعها جماعياً على الشعب أو الطلاب."
                    descEn="Bundle required textbooks & uniforms per Grade to bulk-issue to Sections or students."
                    ctaLabelAr="إنشاء حزمة"
                    ctaLabelEn="Create Kit"
                    onAdd={openCreateKit}
                  />
                ) : (
                  <div className="grid gap-4 md:grid-cols-2">
                    {kits.map((k) => (
                      <div key={k.id} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="flex items-center gap-2">
                              <span className="rounded bg-emerald-50 px-2 py-0.5 font-mono text-[11px] font-extrabold text-emerald-800">
                                {k.code}
                              </span>
                              <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                                {isAr ? k.grade_name_ar : k.grade_name_en} · {k.academic_year_code}
                              </span>
                            </div>
                            <h4 className="mt-1.5 text-sm font-extrabold">{isAr ? k.name_ar : k.name_en}</h4>
                          </div>
                          <button
                            type="button"
                            onClick={() => openBulkIssueModal(k)}
                            className="rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-extrabold text-white hover:bg-indigo-500"
                          >
                            🚀 {isAr ? "توزيع جماعي للطلاب" : "Bulk Issue Kit"}
                          </button>
                        </div>

                        <div className="mt-3 space-y-1.5 rounded-xl bg-slate-50 p-2.5 text-xs dark:bg-slate-800/50">
                          {k.items.map((ki) => (
                            <div key={ki.id} className="flex items-center justify-between">
                              <span>
                                <strong className="font-mono">{ki.quantity_per_student}×</strong> {isAr ? ki.name_ar : ki.name_en}
                              </span>
                              <span className={`font-mono text-[11px] font-bold ${ki.quantity_on_hand <= 5 ? "text-rose-600" : "text-emerald-700"}`}>
                                {isAr ? `متوفر: ${ki.quantity_on_hand}` : `Stock: ${ki.quantity_on_hand}`}
                              </span>
                            </div>
                          ))}
                        </div>

                        <div className="mt-3 flex items-center justify-between text-[11px] text-slate-500">
                          <span>
                            {isAr
                              ? `مُسلّم: ${k.issued_count} طالب · مُرجع: ${k.returned_count}`
                              : `Issued: ${k.issued_count} · Returned: ${k.returned_count}`}
                          </span>
                          <button
                            type="button"
                            onClick={() => setDeleting({ url: `/api/v1/operations/textbook-kits/${k.id}`, label: isAr ? k.name_ar : k.name_en })}
                            className="text-rose-600 hover:underline"
                          >
                            {isAr ? "حذف / أرشفة" : "Delete"}
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Student Kit Distributions Table */}
              <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <h3 className="mb-3 text-sm font-extrabold">
                  📋 {isAr ? "سجل توزيع وإرجاع الكتب للطلاب" : "Student Textbook Handovers & Returns"} ({distributions.length})
                </h3>
                {distributions.length === 0 ? (
                  <p className="py-6 text-center text-xs text-slate-400">
                    {isAr ? "لم يتم توزيع أي حزم كتب على الطلاب بعد." : "No student textbook kits distributed yet."}
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-start text-xs">
                      <thead className="bg-slate-50 text-[11px] font-bold text-slate-500 dark:bg-slate-800/60">
                        <tr>
                          <th className="p-2.5">
                            <input type="checkbox" checked={distSel.allVisibleSelected} onChange={distSel.selectAllVisible} />
                          </th>
                          <th className="p-2.5">{isAr ? "رقم السند" : "Handover No"}</th>
                          <th className="p-2.5">{isAr ? "الطالب / الشعبة" : "Student / Section"}</th>
                          <th className="p-2.5">{isAr ? "الحزمة والأصناف" : "Kit & Items"}</th>
                          <th className="p-2.5">{isAr ? "الحالة" : "Status"}</th>
                          <th className="p-2.5">{isAr ? "السند والإرجاع" : "Receipt & Return"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y dark:divide-white/10">
                        {distributions.map((d) => (
                          <tr key={d.id}>
                            <td className="p-2.5">
                              <input type="checkbox" checked={distSel.isSelected(d.id)} onChange={() => distSel.toggleOne(d.id)} />
                            </td>
                            <td className="p-2.5 font-mono text-[11px] font-bold">{d.distribution_no}</td>
                            <td className="p-2.5">
                              <div className="font-bold">{isAr ? d.student_name_ar : d.student_name_en}</div>
                              <div className="text-[10px] text-slate-400">
                                {d.admission_no} · {isAr ? d.grade_name_ar : d.grade_name_en}
                              </div>
                            </td>
                            <td className="p-2.5">
                              <div className="font-semibold">{isAr ? d.kit_name_ar : d.kit_name_en}</div>
                              <div className="text-[10px] text-slate-400">
                                {d.items_json?.length || 0} {isAr ? "صنف" : "items"} · {d.issue_condition}
                              </div>
                            </td>
                            <td className="p-2.5">
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                                  d.status === "RETURNED"
                                    ? "bg-emerald-100 text-emerald-700"
                                    : d.status === "PARTIALLY_RETURNED"
                                      ? "bg-amber-100 text-amber-800"
                                      : "bg-indigo-100 text-indigo-700"
                                }`}
                              >
                                {d.status}
                              </span>
                            </td>
                            <td className="p-2.5">
                              <div className="flex flex-wrap gap-1.5">
                                <a
                                  href={`${d.receipt_pdf_url}?locale=${locale}`}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-100"
                                >
                                  🖨️ {isAr ? "سند PDF" : "Receipt PDF"}
                                </a>
                                {d.status !== "RETURNED" && (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setReturnDist(d);
                                      setModalErr(null);
                                      setReturnForm({ return_condition: "GOOD", notes: "" });
                                    }}
                                    className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-500"
                                  >
                                    ↩️ {isAr ? "إرجاع نهاية العام" : "Return"}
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
                <BulkActionBar
                  isAr={isAr}
                  selectedCount={distSel.selectedCount}
                  onClear={distSel.clearSelection}
                  busy={busy}
                  onPrintPdfPack={printBatchReceipts}
                  pdfPackLabelAr="طباعة سندات التسليم المحددة PDF"
                  pdfPackLabelEn="Print Selected Handover Receipts PDF"
                />
              </div>
            </div>
          )}
        </>
      )}

      {/* Modal: Add / Edit Inventory Item */}
      <CrudModal
        open={itemModalOpen}
        onClose={() => setItemModalOpen(false)}
        title={editingItem ? (isAr ? "تعديل الصنف المخزني" : "Edit Inventory Item") : (isAr ? `إضافة صنف مخزني / ${terms.textbooksLabel}` : `Add Inventory / ${terms.textbooksLabel} Item`)}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={saveItem}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {!editingItem && (
            <div>
              <label className="mb-1 block font-semibold">SKU</label>
              <input required value={itemForm.sku} onChange={(e) => setItemForm({ ...itemForm, sku: e.target.value })} placeholder="TXT-G5-MATH" className="w-full rounded-lg border px-3 py-2 font-mono uppercase dark:bg-slate-950" />
            </div>
          )}
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "نوع الصنف" : "Item Type"}</label>
            <select value={itemForm.item_type} onChange={(e) => setItemForm({ ...itemForm, item_type: e.target.value as ItemType })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              {ITEM_TYPES.map((t) => (
                <option key={t.id} value={t.id}>{isAr ? t.ar : t.en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الاسم (إنجليزي)" : "Name (English)"}</label>
            <input required value={itemForm.name_en} onChange={(e) => setItemForm({ ...itemForm, name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الاسم (عربي)" : "Name (Arabic)"}</label>
            <input required dir="rtl" value={itemForm.name_ar} onChange={(e) => setItemForm({ ...itemForm, name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الصف المرتبط" : "Linked Grade"}</label>
            <select value={itemForm.grade_id} onChange={(e) => setItemForm({ ...itemForm, grade_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              <option value="">{isAr ? `بدون ${terms.programSingular} محدد` : "None"}</option>
              {grades.map((g) => (
                <option key={g.id} value={g.id}>{g.code} — {isAr ? g.name_ar : g.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "المادة المرتبطة" : "Linked Subject"}</label>
            <select value={itemForm.subject_id} onChange={(e) => setItemForm({ ...itemForm, subject_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              <option value="">{isAr ? "بدون مادة" : "None"}</option>
              {subjects.map((s) => (
                <option key={s.id} value={s.id}>{s.code} — {isAr ? s.name_ar : s.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">ISBN / Barcode</label>
            <input value={itemForm.isbn_or_sku} onChange={(e) => setItemForm({ ...itemForm, isbn_or_sku: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "موقع المستودع / وحدة القياس" : "Warehouse & Unit"}</label>
            <div className="flex gap-1.5">
              <input value={itemForm.warehouse_location} onChange={(e) => setItemForm({ ...itemForm, warehouse_location: e.target.value })} placeholder="WH-A1" className="flex-1 rounded-lg border px-2.5 py-2 dark:bg-slate-950" />
              <input value={itemForm.unit_of_measure} onChange={(e) => setItemForm({ ...itemForm, unit_of_measure: e.target.value })} placeholder="PCS" className="w-20 rounded-lg border px-2 py-2 uppercase dark:bg-slate-950" />
            </div>
          </div>
          {!editingItem && (
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "الرصيد الافتتاحي" : "Opening Quantity"}</label>
              <input type="number" min={0} value={itemForm.quantity_on_hand} onChange={(e) => setItemForm({ ...itemForm, quantity_on_hand: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
            </div>
          )}
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "حد إعادة الطلب" : "Reorder Level"}</label>
            <input type="number" min={0} value={itemForm.reorder_level} onChange={(e) => setItemForm({ ...itemForm, reorder_level: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "تكلفة الوحدة" : "Unit Cost"}</label>
            <input type="number" step="0.01" min={0} value={itemForm.unit_cost} onChange={(e) => setItemForm({ ...itemForm, unit_cost: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "سعر البيع" : "Sale Price"}</label>
            <input type="number" step="0.01" min={0} value={itemForm.sale_price} onChange={(e) => setItemForm({ ...itemForm, sale_price: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block font-semibold">{isAr ? "المورد" : "Supplier Vendor"}</label>
            <select value={itemForm.supplier_vendor_id} onChange={(e) => setItemForm({ ...itemForm, supplier_vendor_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              <option value="">{isAr ? "بدون مورد محدد" : "No vendor"}</option>
              {vendors.map((v) => (
                <option key={v.id} value={v.id}>{isAr ? v.name_ar : v.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "صورة الصنف / الغلاف" : "Item Photo / Cover"}</label>
            <input type="file" accept=".png,.jpg,.jpeg,.webp" onChange={(e) => setPhotoFile(e.target.files?.[0] || null)} className="w-full rounded border px-2 py-1 text-[11px]" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "ملف المواصفات (PDF/Image)" : "Spec Sheet (PDF/Image)"}</label>
            <input type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" onChange={(e) => setSpecFile(e.target.files?.[0] || null)} className="w-full rounded border px-2 py-1 text-[11px]" />
          </div>
        </div>
      </CrudModal>

      {/* Modal: Quick Stock Movement */}
      <CrudModal
        open={Boolean(movModalItem)}
        onClose={() => setMovModalItem(null)}
        title={movModalItem ? `${isAr ? "حركة مخزنية:" : "Stock Movement:"} ${movModalItem.sku}` : ""}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={submitMovement}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "نوع الحركة" : "Movement Type"}</label>
            <select value={movForm.movement_type} onChange={(e) => setMovForm({ ...movForm, movement_type: e.target.value as typeof movForm.movement_type })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              <option value="STOCK_IN">STOCK_IN ({isAr ? "توريد للمخزن" : "Stock In"})</option>
              <option value="STOCK_OUT">STOCK_OUT ({isAr ? "صرف من المخزن" : "Stock Out"})</option>
              <option value="TRANSFER">TRANSFER ({isAr ? "تحويل بين الفروع" : "Campus Transfer"})</option>
              <option value="ADJUSTMENT">ADJUSTMENT ({isAr ? "تسوية جرد" : "Audit Adjustment"})</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "الكمية" : "Quantity"}</label>
            <input type="number" min={1} required value={movForm.quantity} onChange={(e) => setMovForm({ ...movForm, quantity: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          {movForm.movement_type === "ADJUSTMENT" && (
            <div className="sm:col-span-2">
              <label className="mb-1 block font-semibold">{isAr ? "اتجاه التسوية" : "Adjustment Direction"}</label>
              <select value={movForm.adjustment_direction} onChange={(e) => setMovForm({ ...movForm, adjustment_direction: e.target.value as "INCREASE" | "DECREASE" })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
                <option value="INCREASE">{isAr ? "زيادة الرصيد (+)" : "Increase (+)"}</option>
                <option value="DECREASE">{isAr ? "تخفيض الرصيد (-)" : "Decrease (-)"}</option>
              </select>
            </div>
          )}
          {movForm.movement_type === "TRANSFER" && (
            <div className="sm:col-span-2">
              <label className="mb-1 block font-semibold">{isAr ? "الفرع المستلم" : "Target Campus"}</label>
              <select required value={movForm.target_campus_id} onChange={(e) => setMovForm({ ...movForm, target_campus_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
                <option value="">{isAr ? "اختر الفرع..." : "Select campus..."}</option>
                {campuses.filter((c) => c.id !== movModalItem?.campus_id).map((c) => (
                  <option key={c.id} value={c.id}>{isAr ? c.name_ar : c.name_en}</option>
                ))}
              </select>
            </div>
          )}
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "رقم المستند المرجعي" : "Reference Doc"}</label>
            <input value={movForm.reference_doc} onChange={(e) => setMovForm({ ...movForm, reference_doc: e.target.value })} placeholder="PO-2026-001" className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "تكلفة الوحدة" : "Unit Cost"}</label>
            <input type="number" step="0.01" min={0} value={movForm.unit_cost} onChange={(e) => setMovForm({ ...movForm, unit_cost: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block font-semibold">{isAr ? "ملاحظات" : "Notes"}</label>
            <input value={movForm.notes} onChange={(e) => setMovForm({ ...movForm, notes: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
          </div>
        </div>
      </CrudModal>

      {/* Modal: Create Textbook Kit */}
      <CrudModal
        open={kitModalOpen}
        onClose={() => setKitModalOpen(false)}
        title={isAr ? `إنشاء حزمة ${terms.textbooksLabel} لـ${terms.programSingular}` : `Create ${terms.programSingular} Kit`}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={saveKit}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "رمز الحزمة" : "Kit Code"}</label>
              <input required value={kitForm.code} onChange={(e) => setKitForm({ ...kitForm, code: e.target.value })} placeholder="KIT-G5-2026" className="w-full rounded-lg border px-3 py-2 font-mono uppercase dark:bg-slate-950" />
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "الصف الدراسي" : "Grade"}</label>
              <select required value={kitForm.grade_id} onChange={(e) => setKitForm({ ...kitForm, grade_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
                {grades.map((g) => (
                  <option key={g.id} value={g.id}>{g.code} — {isAr ? g.name_ar : g.name_en}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "اسم الحزمة (إنجليزي)" : "Kit Name (EN)"}</label>
              <input required value={kitForm.name_en} onChange={(e) => setKitForm({ ...kitForm, name_en: e.target.value })} placeholder="Grade 5 Textbooks Bundle" className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "اسم الحزمة (عربي)" : "Kit Name (AR)"}</label>
              <input required dir="rtl" value={kitForm.name_ar} onChange={(e) => setKitForm({ ...kitForm, name_ar: e.target.value })} placeholder="حزمة كتب الصف الخامس" className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
            </div>
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "العام الدراسي" : "Academic Year"}</label>
              <select required value={kitForm.academic_year_id} onChange={(e) => setKitForm({ ...kitForm, academic_year_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
                {years.map((y) => (
                  <option key={y.id} value={y.id}>{y.code} — {isAr ? y.name_ar : y.name_en}</option>
                ))}
              </select>
            </div>
            <label className="flex items-center gap-2 self-end pb-2 font-semibold">
              <input type="checkbox" checked={kitForm.is_returnable} onChange={(e) => setKitForm({ ...kitForm, is_returnable: e.target.checked })} />
              <span>{isAr ? "قابلة للاسترجاع نهاية العام" : "Returnable at Year-End"}</span>
            </label>
          </div>

          <div className="space-y-2 rounded-xl border p-3 dark:border-white/10">
            <div className="flex items-center justify-between">
              <span className="font-bold">{isAr ? "مكونات الحزمة" : "Kit Contents"}</span>
              <button
                type="button"
                onClick={() => {
                  const next = items[0]?.id || "";
                  if (next) setKitForm({ ...kitForm, items: [...kitForm.items, { inventory_item_id: next, quantity_per_student: 1 }] });
                }}
                className="rounded bg-emerald-600 px-2 py-1 text-[11px] font-bold text-white"
              >
                + {isAr ? "إضافة صنف" : "Add Item"}
              </button>
            </div>
            {kitForm.items.map((row, idx) => (
              <div key={idx} className="flex items-center gap-2">
                <select
                  value={row.inventory_item_id}
                  onChange={(e) => {
                    const next = [...kitForm.items];
                    next[idx] = { ...row, inventory_item_id: e.target.value };
                    setKitForm({ ...kitForm, items: next });
                  }}
                  className="flex-1 rounded border px-2 py-1.5 dark:bg-slate-950"
                >
                  {items.map((it) => (
                    <option key={it.id} value={it.id}>
                      {it.sku} — {isAr ? it.name_ar : it.name_en} ({it.quantity_on_hand})
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={row.quantity_per_student}
                  onChange={(e) => {
                    const next = [...kitForm.items];
                    next[idx] = { ...row, quantity_per_student: Number(e.target.value) };
                    setKitForm({ ...kitForm, items: next });
                  }}
                  className="w-16 rounded border px-2 py-1.5 text-center dark:bg-slate-950"
                />
                <button
                  type="button"
                  onClick={() => setKitForm({ ...kitForm, items: kitForm.items.filter((_, i) => i !== idx) })}
                  className="text-rose-600"
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        </div>
      </CrudModal>

      {/* Modal: Bulk Issue Kit */}
      <CrudModal
        open={Boolean(issueKit)}
        onClose={() => setIssueKit(null)}
        title={issueKit ? `${isAr ? "توزيع حزمة:" : "Bulk Issue Kit:"} ${isAr ? issueKit.name_ar : issueKit.name_en}` : ""}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={submitBulkIssue}
        submitLabelAr="تأكيد التوزيع وخصم المخزون"
        submitLabelEn="Confirm Bulk Issue & Decrement Stock"
      >
        <div className="space-y-3 text-xs">
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setIssueForm({ ...issueForm, mode: "section" })}
              className={`flex-1 rounded-lg py-2 font-bold ${issueForm.mode === "section" ? "bg-indigo-600 text-white" : "border"}`}
            >
              {isAr ? "شعبة كاملة" : "Entire Section"}
            </button>
            <button
              type="button"
              onClick={() => setIssueForm({ ...issueForm, mode: "students" })}
              className={`flex-1 rounded-lg py-2 font-bold ${issueForm.mode === "students" ? "bg-indigo-600 text-white" : "border"}`}
            >
              {isAr ? "طلاب محددون" : "Selected Students"}
            </button>
          </div>

          {issueForm.mode === "section" ? (
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "الشعبة الدراسية" : "Section"}</label>
              <select required value={issueForm.section_id} onChange={(e) => setIssueForm({ ...issueForm, section_id: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
                <option value="">{isAr ? `اختر ${terms.sectionSingular}...` : `Select ${terms.sectionSingular}...`}</option>
                {sections.map((s) => (
                  <option key={s.id} value={s.id}>{isAr ? s.name_ar : s.name_en}</option>
                ))}
              </select>
            </div>
          ) : (
            <div>
              <label className="mb-1 block font-semibold">{isAr ? "اختر الطلاب" : "Select Students"} ({issueForm.student_ids.length})</label>
              <div className="max-h-44 space-y-1 overflow-y-auto rounded-xl border p-2 dark:border-white/10">
                {students.map((st) => {
                  const checked = issueForm.student_ids.includes(st.id);
                  return (
                    <label key={st.id} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 hover:bg-slate-50 dark:hover:bg-slate-800">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setIssueForm({
                            ...issueForm,
                            student_ids: checked
                              ? issueForm.student_ids.filter((id) => id !== st.id)
                              : [...issueForm.student_ids, st.id],
                          })
                        }
                      />
                      <span className="font-mono text-[11px]">{st.admission_no}</span>
                      <span className="font-semibold">{isAr ? st.full_name_ar : st.full_name_en}</span>
                    </label>
                  );
                })}
              </div>
            </div>
          )}

          <div>
            <label className="mb-1 block font-semibold">{isAr ? "حالة الكتب عند التسليم" : "Condition on Handover"}</label>
            <select value={issueForm.issue_condition} onChange={(e) => setIssueForm({ ...issueForm, issue_condition: e.target.value as "NEW" | "GOOD" | "WORN" })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              <option value="NEW">NEW ({isAr ? "جديدة" : "New"})</option>
              <option value="GOOD">GOOD ({isAr ? "جيدة" : "Good"})</option>
              <option value="WORN">WORN ({isAr ? "مستعملة" : "Worn"})</option>
            </select>
          </div>
        </div>
      </CrudModal>

      {/* Modal: Year-End Textbook Return */}
      <CrudModal
        open={Boolean(returnDist)}
        onClose={() => setReturnDist(null)}
        title={returnDist ? `${isAr ? "استرجاع كتب الطالب:" : "Return Textbooks:"} ${returnDist.distribution_no}` : ""}
        isAr={isAr}
        busy={busy}
        error={modalErr}
        onSubmit={submitReturnDistribution}
        submitLabelAr="تأكيد الاسترجاع وإعادة للمخزون"
        submitLabelEn="Confirm Return & Restore Stock"
      >
        <div className="space-y-3 text-xs">
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "حالة الكتب المسترجعة" : "Return Condition"}</label>
            <select value={returnForm.return_condition} onChange={(e) => setReturnForm({ ...returnForm, return_condition: e.target.value as typeof returnForm.return_condition })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950">
              <option value="GOOD">GOOD ({isAr ? "سليمة - تعاد للمخزون" : "Good - Restore Stock"})</option>
              <option value="NEW">NEW ({isAr ? "جديدة - تعاد للمخزون" : "New - Restore Stock"})</option>
              <option value="WORN">WORN ({isAr ? "مستهلكة - تعاد للمخزون" : "Worn - Restore Stock"})</option>
              <option value="DAMAGED">DAMAGED ({isAr ? "تالفة" : "Damaged"})</option>
              <option value="LOST">LOST ({isAr ? "مفقودة - لا تعاد للمخزون" : "Lost - Do Not Restore"})</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block font-semibold">{isAr ? "ملاحظات الاستلام" : "Return Notes"}</label>
            <textarea rows={2} value={returnForm.notes} onChange={(e) => setReturnForm({ ...returnForm, notes: e.target.value })} className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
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
