"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { executeOrQueueOfflineMutation } from "@/lib/offlineOutbox";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";

interface OpsModuleProps {
  campusId?: string;
}

function Banner({ notice, error }: { notice: string | null; error: string | null }) {
  return (
    <>
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}
    </>
  );
}

async function resolveDefaultCampusId(campusId: string | undefined, locale: "ar" | "en"): Promise<string | undefined> {
  if (campusId) return campusId;
  try {
    const list = await clientApiFetch<Array<{ id: string }>>("/api/v1/campuses", { locale });
    return Array.isArray(list) && list[0]?.id ? String(list[0].id) : undefined;
  } catch {
    return undefined;
  }
}

// ------------------------------------------------------------------
// 1. Live Transport Panel (Routes & Student Assignments CRUD)
// ------------------------------------------------------------------
export function LiveTransportPanel({ campusId }: OpsModuleProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = getInstitutionTerms(brand.institution_type, locale);
  const [routes, setRoutes] = useState<Array<Record<string, unknown>>>([]);
  const [assignments, setAssignments] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Record<string, unknown> | null>(null);
  const [form, setForm] = useState({ route_code: "", name_en: "", name_ar: "", vehicle_plate: "", seat_capacity: 30, is_active: true });
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Record<string, unknown> | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [r, a] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/operations/transport/routes", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/operations/transport/assignments", { locale }).catch(() => []),
      ]);
      setRoutes(Array.isArray(r) ? r : []);
      setAssignments(Array.isArray(a) ? a : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load transport data.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return routes.filter(
      (r) =>
        !q ||
        String(r.route_code || "").toLowerCase().includes(q) ||
        String(r.name_en || "").toLowerCase().includes(q) ||
        String(r.name_ar || "").toLowerCase().includes(q) ||
        String(r.vehicle_plate || "").toLowerCase().includes(q),
    );
  }, [routes, search]);

  function openAdd() {
    setEditing(null);
    setModalErr(null);
    setForm({ route_code: "", name_en: "", name_ar: "", vehicle_plate: "", seat_capacity: 30, is_active: true });
    setModalOpen(true);
  }

  function openEdit(r: Record<string, unknown>) {
    setEditing(r);
    setModalErr(null);
    setForm({
      route_code: String(r.route_code || ""),
      name_en: String(r.name_en || ""),
      name_ar: String(r.name_ar || ""),
      vehicle_plate: String(r.vehicle_plate || ""),
      seat_capacity: Number(r.seat_capacity) || 30,
      is_active: r.is_active !== false,
    });
    setModalOpen(true);
  }

  async function handleSave() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editing) {
        await clientApiFetch(`/api/v1/operations/transport/routes/${String(editing.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: form.name_en.trim(),
            name_ar: form.name_ar.trim(),
            vehicle_plate: form.vehicle_plate.trim() || null,
            seat_capacity: Number(form.seat_capacity),
            is_active: form.is_active,
          }),
        });
        setNotice(isAr ? `تم تحديث مسار ${terms.transportLabel}.` : `${terms.transportLabel} route updated.`);
      } else {
        const cid = await resolveDefaultCampusId(campusId, locale);
        await clientApiFetch("/api/v1/operations/transport/routes", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: cid,
            route_code: form.route_code.trim().toUpperCase(),
            name_en: form.name_en.trim(),
            name_ar: form.name_ar.trim(),
            vehicle_plate: form.vehicle_plate.trim() || null,
            seat_capacity: Number(form.seat_capacity),
          }),
        });
        setNotice(isAr ? `تم إضافة خط ${terms.transportLabel} وحفظه.` : `${terms.transportLabel} route created.`);
      }
      setModalOpen(false);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save route.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/operations/transport/routes/${String(deleting.id)}`, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم حذف مسار النقل." : "Transport route deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete route.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const routeSel = useBulkSelection(filtered, (r) => String(r.id || ""));
  const [bulkBusy, setBulkBusy] = useState(false);

  async function printTransportManifests(format: "merged_pdf" | "zip", routeIds?: string[]) {
    setBulkBusy(true);
    setError(null);
    try {
      const { filename } = await downloadBulkBinary("/api/v1/documents/batch/print-operations", {
        locale,
        body: {
          doc_kind: "TRANSPORT_MANIFESTS",
          route_ids: routeIds && routeIds.length > 0 ? routeIds : undefined,
          campus_id: campusId || undefined,
          output_format: format,
          locale,
        },
        fallbackFilename: `transport_manifests.${format === "zip" ? "zip" : "pdf"}`,
      });
      setNotice(isAr ? `تم تحميل كشوف الحافلات: ${filename}` : `Downloaded bus manifests: ${filename}`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Transport manifest print failed.");
    } finally {
      setBulkBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <CrudToolbar
        isAr={isAr}
        title={isAr ? `مسارات ${terms.transportLabel}` : `${terms.transportLabel} Routes`}
        totalCount={filtered.length}
        search={search}
        onSearchChange={setSearch}
        addLabelAr="إضافة مسار نقل"
        addLabelEn="Add Route"
        onAdd={openAdd}
        onRefresh={load}
        refreshing={loading}
        onQuickPdfPack={() => void printTransportManifests("merged_pdf")}
        quickPdfLabelAr="كشوف ركاب النقل PDF"
        quickPdfLabelEn="Transport Manifests PDF"
      />
      <BulkActionBar
        isAr={isAr}
        selectedCount={routeSel.selectedCount}
        totalMatchingCount={filtered.length}
        onSelectAllMatching={() => routeSel.selectAllMatching(filtered.map((r) => String(r.id || "")))}
        onClear={routeSel.clearSelection}
        busy={bulkBusy}
        pdfPackOptions={[
          {
            id: "bus-pdf",
            labelAr: "كشوف المسارات المحددة (PDF مدمج)",
            labelEn: "Selected Route Manifests (PDF)",
            onClick: () => void printTransportManifests("merged_pdf", routeSel.selectedIds),
          },
          {
            id: "bus-zip",
            labelAr: "كشوف المسارات المحددة (حزمة ZIP)",
            labelEn: "Selected Route Manifests (ZIP)",
            onClick: () => void printTransportManifests("zip", routeSel.selectedIds),
          },
        ]}
        onBulkDelete={async () => {
          const failed: string[] = [];
          for (const id of routeSel.selectedIds) {
            try {
              await clientApiFetch(`/api/v1/operations/transport/routes/${id}`, { method: "DELETE", locale });
            } catch (err) {
              failed.push(err instanceof Error ? err.message : id);
            }
          }
          routeSel.clearSelection();
          if (failed.length > 0) {
            setError(
              isAr
                ? `فشل حذف ${failed.length} مسار: ${failed[0]}`
                : `Failed to delete ${failed.length} route(s): ${failed[0]}`,
            );
          }
          await load();
        }}
      />

      {loading ? (
        <div className="text-xs text-slate-500">{isAr ? "جاري التحميل..." : "Loading..."}</div>
      ) : filtered.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr={`لا توجد مسارات ${terms.transportLabel} بعد`}
          titleEn={`No ${terms.transportLabel.toLowerCase()} routes configured yet`}
          workflowSteps={[
            { ar: "1. أضف مسار النقل وسعة المركبة", en: "1. Add route & capacity" },
            { ar: "2. وزّع الطلاب على المسارات", en: "2. Assign riders to routes" },
            { ar: "3. اطبع كشوف الركاب PDF", en: "3. Print manifests PDF" },
          ]}
          ctaLabelAr="إضافة أول مسار"
          ctaLabelEn="Add First Route"
          onAdd={openAdd}
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
          <table className="w-full text-start text-xs">
            <thead className="border-b bg-slate-50 text-slate-600 dark:bg-slate-800">
              <tr>
                <th className="w-10 px-3 py-3">
                  <input type="checkbox" checked={routeSel.allVisibleSelected} onChange={routeSel.selectAllVisible} />
                </th>
                <th className="px-4 py-3">{isAr ? "الكود" : "Code"}</th>
                <th className="px-4 py-3">{isAr ? "اسم المسار" : "Route Name"}</th>
                <th className="px-4 py-3">{isAr ? "رقم اللوحة" : "Vehicle Plate"}</th>
                <th className="px-4 py-3">{isAr ? "المقاعد" : "Capacity"}</th>
                <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y dark:divide-white/5">
              {filtered.map((r) => (
                <tr key={String(r.id)} className={routeSel.isSelected(String(r.id)) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}>
                  <td className="px-3 py-2.5">
                    <input type="checkbox" checked={routeSel.isSelected(String(r.id))} onChange={() => routeSel.toggleOne(String(r.id))} />
                  </td>
                  <td className="px-4 py-2.5 font-mono font-bold">{String(r.route_code)}</td>
                  <td className="px-4 py-2.5 font-semibold">{String(isAr ? r.name_ar : r.name_en)}</td>
                  <td className="px-4 py-2.5 font-mono">{String(r.vehicle_plate || "—")}</td>
                  <td className="px-4 py-2.5">{String(r.seat_capacity)}</td>
                  <td className="px-4 py-2.5 flex gap-2">
                    <button type="button" onClick={() => openEdit(r)} className="rounded border px-2.5 py-1 font-semibold hover:bg-slate-50">
                      {isAr ? "تعديل" : "Edit"}
                    </button>
                    <button type="button" onClick={() => setDeleting(r)} className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50">
                      {isAr ? "حذف" : "Delete"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="rounded-xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
        <div className="font-bold">
          {isAr
            ? `توزيع الطلاب على مسارات ${terms.transportLabel} (${assignments.length})`
            : `Student Route Assignments (${assignments.length})`}
        </div>
        {assignments.length === 0 ? (
          <p className="mt-2 text-slate-400">{isAr ? "لا يوجد طلاب معيّنون على المسارات بعد." : "No students assigned to routes yet."}</p>
        ) : (
          <ul className="mt-2 space-y-1.5">
            {assignments.map((a) => (
              <li key={String(a.id)} className="rounded border p-2 dark:border-white/10">
                {String(isAr ? a.full_name_ar : a.full_name_en)} → <strong className="font-mono">{String(a.route_code)}</strong>
              </li>
            ))}
          </ul>
        )}
      </div>

      <CrudModal
        open={modalOpen}
        isAr={isAr}
        title={editing ? (isAr ? "تعديل مسار النقل" : "Edit Bus Route") : isAr ? "إضافة مسار نقل جديد" : "Add Bus Route"}
        onClose={() => setModalOpen(false)}
        onSubmit={handleSave}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editing)} value={form.route_code} onChange={(e) => setForm({ ...form, route_code: e.target.value.toUpperCase() })} placeholder="BUS-01" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <input value={form.vehicle_plate} onChange={(e) => setForm({ ...form, vehicle_plate: e.target.value })} placeholder="Vehicle Plate No" className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={form.name_en} onChange={(e) => setForm({ ...form, name_en: e.target.value })} placeholder="Route Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={form.name_ar} onChange={(e) => setForm({ ...form, name_ar: e.target.value })} placeholder="اسم المسار (عربي)" className="rounded-lg border px-3 py-2" />
          <input type="number" min={1} max={120} value={form.seat_capacity} onChange={(e) => setForm({ ...form, seat_capacity: Number(e.target.value) })} placeholder="Capacity" className="rounded-lg border px-3 py-2" />
          {editing && (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
              <span>{isAr ? "نشط" : "Active"}</span>
            </label>
          )}
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting ? `${String(deleting.route_code)} — ${String(isAr ? deleting.name_ar : deleting.name_en)}` : ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={handleDelete}
      />
    </div>
  );
}

// ------------------------------------------------------------------
// 2. Live Library & Inventory Panel (Collections, Books, Stock CRUD)
// ------------------------------------------------------------------
export function LiveLibraryInventoryPanel({ campusId }: OpsModuleProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = getInstitutionTerms(brand.institution_type, locale);
  const [subTab, setSubTab] = useState<"inventory" | "collections" | "items">("inventory");
  const [collections, setCollections] = useState<Array<Record<string, unknown>>>([]);
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [inventory, setInventory] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Inventory Modal
  const [invModalOpen, setInvModalOpen] = useState(false);
  const [editingInv, setEditingInv] = useState<Record<string, unknown> | null>(null);
  const [invForm, setInvForm] = useState({ sku: "", item_category: "TEXTBOOK", name_en: "", name_ar: "", quantity_on_hand: 10, unit_price: 5 });

  // Collection Modal
  const [colModalOpen, setColModalOpen] = useState(false);
  const [editingCol, setEditingCol] = useState<Record<string, unknown> | null>(null);
  const [colForm, setColForm] = useState({ code: "", scope_type: "MAIN_CAMPUS", name_en: "", name_ar: "" });

  // Book Modal
  const [bookModalOpen, setBookModalOpen] = useState(false);
  const [bookForm, setBookForm] = useState({ collection_id: "", ddc_code: "000", title_en: "", title_ar: "", author_name: "", isbn: "" });

  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<{ kind: "inventory" | "collection" | "item"; id: string; label: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [c, it, inv] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/library/collections", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/library/items", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/operations/inventory/items", { locale }).catch(() => []),
      ]);
      const cList = Array.isArray(c) ? c : [];
      setCollections(cList);
      setItems(Array.isArray(it) ? it : []);
      setInventory(Array.isArray(inv) ? inv : []);
      if (cList[0]?.id && !bookForm.collection_id) {
        setBookForm((b) => ({ ...b, collection_id: String(cList[0].id) }));
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load library/inventory.");
    } finally {
      setLoading(false);
    }
  }, [locale, bookForm.collection_id]);

  useEffect(() => {
    load();
  }, [load]);

  const filteredInv = useMemo(() => {
    const q = search.trim().toLowerCase();
    return inventory.filter(
      (i) => !q || String(i.sku || "").toLowerCase().includes(q) || String(i.name_en || "").toLowerCase().includes(q) || String(i.name_ar || "").toLowerCase().includes(q),
    );
  }, [inventory, search]);

  const filteredCols = useMemo(() => {
    const q = search.trim().toLowerCase();
    return collections.filter(
      (c) => !q || String(c.code || "").toLowerCase().includes(q) || String(c.name_en || "").toLowerCase().includes(q) || String(c.name_ar || "").toLowerCase().includes(q),
    );
  }, [collections, search]);

  const filteredBooks = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter(
      (b) => !q || String(b.title_en || "").toLowerCase().includes(q) || String(b.title_ar || "").toLowerCase().includes(q) || String(b.author_name || "").toLowerCase().includes(q),
    );
  }, [items, search]);

  async function saveInventory() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editingInv) {
        await clientApiFetch(`/api/v1/operations/inventory/items/${String(editingInv.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: invForm.name_en.trim(),
            name_ar: invForm.name_ar.trim(),
            quantity_on_hand: Number(invForm.quantity_on_hand),
            unit_price: Number(invForm.unit_price),
          }),
        });
        setNotice(isAr ? "تم تحديث الصنف المخزني." : "Inventory item updated.");
      } else {
        const cid = await resolveDefaultCampusId(campusId, locale);
        await clientApiFetch("/api/v1/operations/inventory/items", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: cid,
            sku: invForm.sku.trim().toUpperCase(),
            item_category: invForm.item_category,
            name_en: invForm.name_en.trim(),
            name_ar: invForm.name_ar.trim(),
            quantity_on_hand: Number(invForm.quantity_on_hand),
            unit_price: Number(invForm.unit_price),
          }),
        });
        setNotice(isAr ? "تم إضافة الصنف إلى المخزون." : "Inventory item added.");
      }
      setInvModalOpen(false);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save inventory item.");
    } finally {
      setBusy(false);
    }
  }

  async function saveCollection() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editingCol) {
        await clientApiFetch(`/api/v1/library/collections/${String(editingCol.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({ name_en: colForm.name_en.trim(), name_ar: colForm.name_ar.trim() }),
        });
        setNotice(isAr ? "تم تحديث مجموعة المكتبة." : "Library collection updated.");
      } else {
        const cid = await resolveDefaultCampusId(campusId, locale);
        await clientApiFetch("/api/v1/library/collections", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: cid,
            code: colForm.code.trim().toUpperCase(),
            scope_type: colForm.scope_type,
            name_en: colForm.name_en.trim(),
            name_ar: colForm.name_ar.trim(),
          }),
        });
        setNotice(isAr ? "تم إنشاء مجموعة المكتبة." : "Library collection created.");
      }
      setColModalOpen(false);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save collection.");
    } finally {
      setBusy(false);
    }
  }

  async function saveBook() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/library/items", {
        method: "POST",
        locale,
        body: JSON.stringify({
          collection_id: bookForm.collection_id,
          ddc_code: bookForm.ddc_code.trim(),
          title_en: bookForm.title_en.trim(),
          title_ar: bookForm.title_ar.trim(),
          author_name: bookForm.author_name.trim(),
          isbn: bookForm.isbn.trim() || undefined,
        }),
      });
      setBookModalOpen(false);
      setNotice(isAr ? "تمت فهرسة الكتاب في المكتبة." : "Library title cataloged.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to catalog book.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      const url =
        deleting.kind === "inventory"
          ? `/api/v1/operations/inventory/items/${deleting.id}`
          : deleting.kind === "collection"
            ? `/api/v1/library/collections/${deleting.id}`
            : `/api/v1/library/items/${deleting.id}`;
      await clientApiFetch(url, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم الحذف بنجاح." : "Record deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const invSel = useBulkSelection(filteredInv, (i) => String(i.id || ""));
  const booksSel = useBulkSelection(filteredBooks, (b) => String(b.id || ""));
  const [opsBulkBusy, setOpsBulkBusy] = useState(false);

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <div className="flex flex-wrap gap-2">
        {(
          [
            ["inventory", "Inventory & Textbooks", "المخزون والكتب"],
            ["collections", "Library Collections", "مجموعات المكتبة"],
            ["items", "Cataloged Titles", "فهرس العناوين"],
          ] as const
        ).map(([id, en, ar]) => (
          <button
            key={id}
            type="button"
            onClick={() => setSubTab(id)}
            className={`rounded-lg px-3.5 py-2 text-xs font-bold ${subTab === id ? "bg-indigo-600 text-white" : "border bg-white text-slate-700"}`}
          >
            {isAr ? ar : en}
          </button>
        ))}
      </div>

      {subTab === "inventory" && (
        <>
          <CrudToolbar
            isAr={isAr}
            title={terms.inventoryStudioTitle}
            totalCount={filteredInv.length}
            search={search}
            onSearchChange={setSearch}
            addLabelAr="إضافة صنف مخزني"
            addLabelEn="Add Inventory Item"
            onAdd={() => {
              setEditingInv(null);
              setModalErr(null);
              setInvForm({ sku: "", item_category: "TEXTBOOK", name_en: "", name_ar: "", quantity_on_hand: 10, unit_price: 5 });
              setInvModalOpen(true);
            }}
            onRefresh={load}
            refreshing={loading}
            bulkModuleKey="inventory_items"
            bulkCampusId={campusId}
            onBulkComplete={load}
            onQuickPdfPack={() =>
              void downloadBulkBinary("/api/v1/documents/batch/print-operations", {
                locale,
                body: { doc_kind: "INVENTORY_SHEETS", campus_id: campusId || undefined, output_format: "merged_pdf", locale },
                fallbackFilename: "inventory_sheet.pdf",
              })
                .then(({ filename }) => setNotice(isAr ? `تم تحميل كشف الجرد: ${filename}` : `Downloaded: ${filename}`))
                .catch((err) => setError(err instanceof Error ? err.message : "Inventory PDF failed"))
            }
            quickPdfLabelAr="كشف الجرد PDF"
            quickPdfLabelEn="Inventory Sheet PDF"
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={invSel.selectedCount}
            totalMatchingCount={filteredInv.length}
            onSelectAllMatching={() => invSel.selectAllMatching(filteredInv.map((x) => String(x.id || "")))}
            onClear={invSel.clearSelection}
            busy={opsBulkBusy}
            onExportXlsx={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/inventory_items", {
                locale,
                body: { format: "XLSX", campus_id: campusId || undefined },
                fallbackFilename: "inventory.xlsx",
              }).catch((err) => setError(err instanceof Error ? err.message : "Export failed"))
            }
            onExportCsv={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/inventory_items", {
                locale,
                body: { format: "CSV", campus_id: campusId || undefined },
                fallbackFilename: "inventory.csv",
              }).catch((err) => setError(err instanceof Error ? err.message : "Export failed"))
            }
            onPrintPdfPack={() => {
              setOpsBulkBusy(true);
              void downloadBulkBinary("/api/v1/documents/batch/print-operations", {
                locale,
                body: { doc_kind: "INVENTORY_SHEETS", item_ids: invSel.selectedIds, campus_id: campusId || undefined, output_format: "merged_pdf", locale },
                fallbackFilename: "inventory_selected.pdf",
              })
                .then(({ filename }) => setNotice(isAr ? `تم تحميل كشف الجرد: ${filename}` : `Downloaded: ${filename}`))
                .catch((err) => setError(err instanceof Error ? err.message : "Print failed"))
                .finally(() => setOpsBulkBusy(false));
            }}
            onBulkDelete={async () => {
              const failed: string[] = [];
              for (const id of invSel.selectedIds) {
                try {
                  await clientApiFetch(`/api/v1/operations/inventory/items/${id}`, { method: "DELETE", locale });
                } catch (err) {
                  failed.push(err instanceof Error ? err.message : id);
                }
              }
              invSel.clearSelection();
              if (failed.length > 0) {
                setError(
                  isAr
                    ? `فشل حذف ${failed.length} صنف: ${failed[0]}`
                    : `Failed to delete ${failed.length} item(s): ${failed[0]}`,
                );
              }
              await load();
            }}
          />
          {filteredInv.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد أصناف مخزون بعد"
              titleEn="No inventory items yet"
              onAdd={() => {
                setEditingInv(null);
                setInvModalOpen(true);
              }}
            />
          ) : (
            <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
              <table className="w-full text-start text-xs">
                <thead className="border-b bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-3">
                      <input type="checkbox" checked={invSel.allVisibleSelected} onChange={invSel.selectAllVisible} />
                    </th>
                    <th className="px-4 py-3">SKU</th>
                    <th className="px-4 py-3">{isAr ? "اسم الصنف" : "Item"}</th>
                    <th className="px-4 py-3">{isAr ? "الكمية" : "Qty"}</th>
                    <th className="px-4 py-3">{isAr ? "السعر" : "Unit Price"}</th>
                    <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {filteredInv.map((inv) => (
                    <tr key={String(inv.id)} className={invSel.isSelected(String(inv.id)) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}>
                      <td className="px-3 py-2.5">
                        <input type="checkbox" checked={invSel.isSelected(String(inv.id))} onChange={() => invSel.toggleOne(String(inv.id))} />
                      </td>
                      <td className="px-4 py-2.5 font-mono font-bold">{String(inv.sku)}</td>
                      <td className="px-4 py-2.5 font-semibold">{String(isAr ? inv.name_ar : inv.name_en)}</td>
                      <td className="px-4 py-2.5 font-mono">{String(inv.quantity_on_hand)}</td>
                      <td className="px-4 py-2.5 font-mono">{String(inv.unit_price)}</td>
                      <td className="px-4 py-2.5 flex gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingInv(inv);
                            setModalErr(null);
                            setInvForm({
                              sku: String(inv.sku || ""),
                              item_category: String(inv.item_category || "TEXTBOOK"),
                              name_en: String(inv.name_en || ""),
                              name_ar: String(inv.name_ar || ""),
                              quantity_on_hand: Number(inv.quantity_on_hand) || 0,
                              unit_price: Number(inv.unit_price) || 0,
                            });
                            setInvModalOpen(true);
                          }}
                          className="rounded border px-2.5 py-1 font-semibold hover:bg-slate-50"
                        >
                          {isAr ? "تعديل" : "Edit"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleting({ kind: "inventory", id: String(inv.id), label: String(inv.sku) })}
                          className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                        >
                          {isAr ? "حذف" : "Delete"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {subTab === "collections" && (
        <>
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "مجموعات المكتبة" : "Library Collections"}
            totalCount={filteredCols.length}
            search={search}
            onSearchChange={setSearch}
            addLabelAr="إضافة مجموعة"
            addLabelEn="Add Collection"
            onAdd={() => {
              setEditingCol(null);
              setModalErr(null);
              setColForm({ code: "", scope_type: "MAIN_CAMPUS", name_en: "", name_ar: "" });
              setColModalOpen(true);
            }}
            onRefresh={load}
          />
          {filteredCols.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد مجموعات مكتبة بعد"
              titleEn="No library collections yet"
              onAdd={() => {
                setEditingCol(null);
                setColModalOpen(true);
              }}
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
              {filteredCols.map((c) => (
                <div key={String(c.id)} className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div>
                    <div className="font-mono font-bold">{String(c.code)}</div>
                    <div className="font-semibold">{String(isAr ? c.name_ar : c.name_en)}</div>
                  </div>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setEditingCol(c);
                        setColForm({ code: String(c.code || ""), scope_type: String(c.scope_type || "MAIN_CAMPUS"), name_en: String(c.name_en || ""), name_ar: String(c.name_ar || "") });
                        setColModalOpen(true);
                      }}
                      className="rounded border px-2 py-1 font-semibold"
                    >
                      {isAr ? "تعديل" : "Edit"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeleting({ kind: "collection", id: String(c.id), label: String(c.code) })}
                      className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700"
                    >
                      {isAr ? "حذف" : "Delete"}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {subTab === "items" && (
        <>
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "عناوين الكتب والوسائط" : "Cataloged Library Titles"}
            totalCount={filteredBooks.length}
            search={search}
            onSearchChange={setSearch}
            addLabelAr="فهرسة كتاب"
            addLabelEn="Catalog Book"
            onAdd={() => {
              setModalErr(null);
              setBookModalOpen(true);
            }}
            onRefresh={load}
            bulkModuleKey="library_books"
            bulkCampusId={campusId}
            onBulkComplete={load}
            onQuickPdfPack={() =>
              void downloadBulkBinary("/api/v1/documents/batch/print-operations", {
                locale,
                body: { doc_kind: "LIBRARY_CATALOG", campus_id: campusId || undefined, output_format: "merged_pdf", locale },
                fallbackFilename: "library_catalog_barcodes.pdf",
              })
                .then(({ filename }) => setNotice(isAr ? `تم تحميل الفهرس وملصقات الباركود: ${filename}` : `Downloaded: ${filename}`))
                .catch((err) => setError(err instanceof Error ? err.message : "Library PDF failed"))
            }
            quickPdfLabelAr="فهرس وباركود PDF"
            quickPdfLabelEn="Catalog & Barcodes PDF"
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={booksSel.selectedCount}
            totalMatchingCount={filteredBooks.length}
            onSelectAllMatching={() => booksSel.selectAllMatching(filteredBooks.map((b) => String(b.id || "")))}
            onClear={booksSel.clearSelection}
            busy={opsBulkBusy}
            onExportXlsx={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/library_books", {
                locale,
                body: { format: "XLSX", campus_id: campusId || undefined },
                fallbackFilename: "library_books.xlsx",
              }).catch((err) => setError(err instanceof Error ? err.message : "Export failed"))
            }
            onPrintPdfPack={() => {
              setOpsBulkBusy(true);
              void downloadBulkBinary("/api/v1/documents/batch/print-operations", {
                locale,
                body: { doc_kind: "LIBRARY_CATALOG", item_ids: booksSel.selectedIds, campus_id: campusId || undefined, output_format: "merged_pdf", locale },
                fallbackFilename: "library_barcodes.pdf",
              })
                .then(({ filename }) => setNotice(isAr ? `تم تحميل ملصقات الباركود: ${filename}` : `Downloaded: ${filename}`))
                .catch((err) => setError(err instanceof Error ? err.message : "Print failed"))
                .finally(() => setOpsBulkBusy(false));
            }}
            onBulkDelete={async () => {
              const failed: string[] = [];
              for (const id of booksSel.selectedIds) {
                try {
                  await clientApiFetch(`/api/v1/library/items/${id}`, { method: "DELETE", locale });
                } catch (err) {
                  failed.push(err instanceof Error ? err.message : id);
                }
              }
              booksSel.clearSelection();
              if (failed.length > 0) {
                setError(
                  isAr
                    ? `فشل حذف ${failed.length} كتاب: ${failed[0]}`
                    : `Failed to delete ${failed.length} book(s): ${failed[0]}`,
                );
              }
              await load();
            }}
          />
          {filteredBooks.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد كتب مفهرسة بعد"
              titleEn="No library books cataloged yet"
              onAdd={() => setBookModalOpen(true)}
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
              {filteredBooks.map((b) => (
                <div key={String(b.id)} className={`flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900 ${booksSel.isSelected(String(b.id)) ? "ring-2 ring-blue-400" : ""}`}>
                  <div className="flex items-start gap-2.5">
                    <input type="checkbox" className="mt-1" checked={booksSel.isSelected(String(b.id))} onChange={() => booksSel.toggleOne(String(b.id))} />
                    <div>
                      <div className="font-bold">{String(isAr ? b.title_ar : b.title_en)}</div>
                      <div className="text-slate-500">{String(b.author_name || "")} · DDC {String(b.ddc_code || "")}</div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setDeleting({ kind: "item", id: String(b.id), label: String(isAr ? b.title_ar : b.title_en) })}
                    className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      <CrudModal open={invModalOpen} isAr={isAr} title={editingInv ? (isAr ? "تعديل صنف" : "Edit Item") : isAr ? "إضافة صنف مخزني" : "Add Inventory Item"} onClose={() => setInvModalOpen(false)} onSubmit={saveInventory} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editingInv)} value={invForm.sku} onChange={(e) => setInvForm({ ...invForm, sku: e.target.value.toUpperCase() })} placeholder="SKU (BK-101)" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <select disabled={Boolean(editingInv)} value={invForm.item_category} onChange={(e) => setInvForm({ ...invForm, item_category: e.target.value })} className="rounded-lg border px-3 py-2 disabled:bg-slate-100">
            <option value="TEXTBOOK">TEXTBOOK</option>
            <option value="UNIFORM">UNIFORM</option>
            <option value="STATIONERY">STATIONERY</option>
            <option value="LAB_EQUIPMENT">LAB_EQUIPMENT</option>
          </select>
          <input required value={invForm.name_en} onChange={(e) => setInvForm({ ...invForm, name_en: e.target.value })} placeholder="Item Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={invForm.name_ar} onChange={(e) => setInvForm({ ...invForm, name_ar: e.target.value })} placeholder="اسم الصنف (عربي)" className="rounded-lg border px-3 py-2" />
          <input type="number" min={0} value={invForm.quantity_on_hand} onChange={(e) => setInvForm({ ...invForm, quantity_on_hand: Number(e.target.value) })} placeholder="Quantity" className="rounded-lg border px-3 py-2" />
          <input type="number" min={0} step="0.01" value={invForm.unit_price} onChange={(e) => setInvForm({ ...invForm, unit_price: Number(e.target.value) })} placeholder="Unit Price" className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <CrudModal open={colModalOpen} isAr={isAr} title={editingCol ? (isAr ? "تعديل مجموعة" : "Edit Collection") : isAr ? "إضافة مجموعة مكتبة" : "Add Library Collection"} onClose={() => setColModalOpen(false)} onSubmit={saveCollection} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editingCol)} value={colForm.code} onChange={(e) => setColForm({ ...colForm, code: e.target.value.toUpperCase() })} placeholder="LIB-MAIN" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <select disabled={Boolean(editingCol)} value={colForm.scope_type} onChange={(e) => setColForm({ ...colForm, scope_type: e.target.value })} className="rounded-lg border px-3 py-2 disabled:bg-slate-100">
            <option value="MAIN_CAMPUS">MAIN_CAMPUS</option>
            <option value="GRADE_LEVEL">GRADE_LEVEL</option>
            <option value="DIGITAL_COMMONS">DIGITAL_COMMONS</option>
          </select>
          <input required value={colForm.name_en} onChange={(e) => setColForm({ ...colForm, name_en: e.target.value })} placeholder="Collection Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={colForm.name_ar} onChange={(e) => setColForm({ ...colForm, name_ar: e.target.value })} placeholder="اسم المجموعة (عربي)" className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <CrudModal open={bookModalOpen} isAr={isAr} title={isAr ? "فهرسة عنوان كتاب جديد" : "Catalog Library Book"} onClose={() => setBookModalOpen(false)} onSubmit={saveBook} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select required value={bookForm.collection_id} onChange={(e) => setBookForm({ ...bookForm, collection_id: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
            <option value="">{isAr ? "اختر مجموعة المكتبة..." : "Select Collection..."}</option>
            {collections.map((c) => <option key={String(c.id)} value={String(c.id)}>{String(isAr ? c.name_ar : c.name_en)}</option>)}
          </select>
          <input required value={bookForm.title_en} onChange={(e) => setBookForm({ ...bookForm, title_en: e.target.value })} placeholder="Title (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={bookForm.title_ar} onChange={(e) => setBookForm({ ...bookForm, title_ar: e.target.value })} placeholder="العنوان (عربي)" className="rounded-lg border px-3 py-2" />
          <input required value={bookForm.author_name} onChange={(e) => setBookForm({ ...bookForm, author_name: e.target.value })} placeholder="Author Name" className="rounded-lg border px-3 py-2" />
          <input required value={bookForm.ddc_code} onChange={(e) => setBookForm({ ...bookForm, ddc_code: e.target.value })} placeholder="DDC (e.g. 510)" className="rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting?.label || ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={confirmDelete} />
    </div>
  );
}

// ------------------------------------------------------------------
// 3. Live Campus Life Module Panel (Clinic, Canteen, Hostel/Events/QA)
// ------------------------------------------------------------------
export function LiveCampusLifeModulePanel({
  mode,
  campusId,
}: {
  mode: "health_counseling" | "canteen_wallet" | "campus_life_hub";
  campusId?: string;
}) {
  const { locale, isAr, brand } = useLocale();
  const terms = getInstitutionTerms(brand.institution_type, locale);
  const [dataA, setDataA] = useState<Array<Record<string, unknown>>>([]);
  const [dataB, setDataB] = useState<Array<Record<string, unknown>>>([]);
  const [dataC, setDataC] = useState<Array<Record<string, unknown>>>([]);
  const [events, setEvents] = useState<Array<Record<string, unknown>>>([]);
  const [students, setStudents] = useState<Array<Record<string, unknown>>>([]);
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  // Modals
  const [visitModal, setVisitModal] = useState(false);
  const [visitForm, setVisitForm] = useState({ student_id: "", complaint: "", action_taken: "" });

  const [walletModal, setWalletModal] = useState(false);
  const [editingWallet, setEditingWallet] = useState<Record<string, unknown> | null>(null);
  const [walletForm, setWalletForm] = useState({ student_id: "", currency_code: "YER", balance_amount: 0, daily_spend_cap: 5000 });

  const [qaModal, setQaModal] = useState(false);
  const [editingQa, setEditingQa] = useState<Record<string, unknown> | null>(null);
  const [qaForm, setQaForm] = useState({ framework_code: "COGNIA", title_en: "", title_ar: "", compliance_score_pct: 90 });

  const [eventModal, setEventModal] = useState(false);
  const [eventForm, setEventForm] = useState({ title_en: "", title_ar: "", starts_at: "", ends_at: "", max_slots: 50 });

  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);

  const load = useCallback(async () => {
    setError(null);
    const stuRes = await clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>("/api/v1/sis/students", { locale }).catch(() => []);
    const stuList = Array.isArray(stuRes) ? stuRes : stuRes.items || [];
    setStudents(stuList);
    if (stuList[0]?.id) {
      setVisitForm((v) => (v.student_id ? v : { ...v, student_id: String(stuList[0].id) }));
      setWalletForm((w) => (w.student_id ? w : { ...w, student_id: String(stuList[0].id) }));
    }

    if (mode === "health_counseling") {
      const [v, c] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/clinic/visits", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/counseling/cases", { locale }).catch(() => []),
      ]);
      setDataA(Array.isArray(v) ? v : []);
      setDataB(Array.isArray(c) ? c : []);
    } else if (mode === "canteen_wallet") {
      const [w, tx] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/canteen/wallets", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/canteen/transactions", { locale }).catch(() => []),
      ]);
      setDataA(Array.isArray(w) ? w : []);
      setDataB(Array.isArray(tx) ? tx : []);
    } else {
      const [sub, hos, qa, ev] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/substitutions", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/hostel/allocations", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/qa-packs", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campus-life/events", { locale }).catch(() => []),
      ]);
      setDataA(Array.isArray(sub) ? sub : []);
      setDataB(Array.isArray(hos) ? hos : []);
      setDataC(Array.isArray(qa) ? qa : []);
      setEvents(Array.isArray(ev) ? ev : []);
    }
  }, [mode, locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleSaveVisit() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/campus-life/clinic/visits", {
        method: "POST",
        locale,
        body: JSON.stringify({ ...visitForm, campus_id: campusId || undefined }),
      });
      setVisitModal(false);
      setNotice(isAr ? "تم تسجيل زيارة العيادة." : "Clinic visit logged.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save visit.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveWallet() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editingWallet) {
        const res = await executeOrQueueOfflineMutation({
          tenantSlug: brand?.slug,
          category: "pos_receipt",
          label_ar: `تحديث سقف محفظة المقصف (${walletForm.daily_spend_cap})`,
          label_en: `Update canteen wallet cap (${walletForm.daily_spend_cap})`,
          endpoint: `/api/v1/campus-life/canteen/wallets/${String(editingWallet.id)}`,
          method: "PATCH",
          locale,
          payload: { daily_spend_cap: Number(walletForm.daily_spend_cap) },
        });
        setNotice(
          res.queued
            ? isAr
              ? "🟠 بدون إنترنت: تم حفظ تحديث المحفظة في طابور المزامنة المحلي."
              : "🟠 Offline: canteen wallet update queued locally."
            : isAr
              ? "تم تحديث سقف الصرف للمحفظة."
              : "Wallet daily spend cap updated.",
        );
      } else {
        const res = await executeOrQueueOfflineMutation({
          tenantSlug: brand?.slug,
          category: "pos_receipt",
          label_ar: `إنشاء محفظة مقصف (${walletForm.balance_amount} ${walletForm.currency_code})`,
          label_en: `Create canteen wallet (${walletForm.balance_amount} ${walletForm.currency_code})`,
          endpoint: "/api/v1/campus-life/canteen/wallets",
          method: "POST",
          locale,
          payload: {
            student_id: walletForm.student_id,
            currency_code: walletForm.currency_code,
            balance_amount: Number(walletForm.balance_amount),
            daily_spend_cap: Number(walletForm.daily_spend_cap),
          },
        });
        setNotice(
          res.queued
            ? isAr
              ? "🟠 بدون إنترنت: تم حفظ إنشاء محفظة المقصف في طابور المزامنة المحلي."
              : "🟠 Offline: canteen wallet creation queued locally."
            : isAr
              ? "تم إنشاء محفظة الطالب الرقمية."
              : "Student wallet created.",
        );
      }
      setWalletModal(false);
      if (typeof navigator === "undefined" || navigator.onLine !== false) {
        await load();
      }
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save wallet.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveQa() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editingQa) {
        await clientApiFetch(`/api/v1/campus-life/qa-packs/${String(editingQa.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            title_en: qaForm.title_en.trim(),
            title_ar: qaForm.title_ar.trim(),
            compliance_score_pct: Number(qaForm.compliance_score_pct),
          }),
        });
        setNotice(isAr ? "تم تحديث ملف الجودة." : "QA pack updated.");
      } else {
        await clientApiFetch("/api/v1/campus-life/qa-packs", {
          method: "POST",
          locale,
          body: JSON.stringify({ ...qaForm, compliance_score_pct: Number(qaForm.compliance_score_pct) }),
        });
        setNotice(isAr ? "تم إنشاء ملف الجودة والاعتماد." : "QA pack created.");
      }
      setQaModal(false);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save QA pack.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveEvent() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/campus-life/events", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || undefined,
          title_en: eventForm.title_en.trim(),
          title_ar: eventForm.title_ar.trim(),
          starts_at: new Date(eventForm.starts_at).toISOString(),
          ends_at: new Date(eventForm.ends_at).toISOString(),
          max_slots: Number(eventForm.max_slots),
        }),
      });
      setEventModal(false);
      setNotice(isAr ? `تمت جدولة الفعالية في ${terms.eventsLabel}.` : "Campus event created.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create event.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(deleting.url, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم حذف السجل." : "Record deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  if (mode === "health_counseling") {
    return (
      <div className="space-y-4 text-xs">
        <Banner notice={notice} error={error} />
        <CrudToolbar
          isAr={isAr}
          title={terms.clinicTitle}
          totalCount={dataA.length + dataB.length}
          search={search}
          onSearchChange={setSearch}
          addLabelAr="تسجيل زيارة عيادة"
          addLabelEn="Log Clinic Visit"
          onAdd={() => {
            setModalErr(null);
            setVisitForm((v) => ({ ...v, complaint: "", action_taken: "" }));
            setVisitModal(true);
          }}
          onRefresh={load}
        />
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">
              {isAr
                ? terms.type === "COLLEGE_UNIVERSITY"
                  ? `زيارات العيادة الجامعية (${dataA.length})`
                  : `زيارات العيادة (${dataA.length})`
                : `Clinic Visits (${dataA.length})`}
            </div>
            {dataA.length === 0 ? (
              <p className="mt-2 text-slate-400">{isAr ? "لا توجد زيارات مسجلة." : "No clinic visits recorded yet."}</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {dataA.map((v) => (
                  <li key={String(v.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                    <span><strong>{String(isAr ? v.full_name_ar : v.full_name_en)}</strong> — {String(v.complaint)}</span>
                    <button type="button" onClick={() => setDeleting({ url: `/api/v1/campus-life/clinic/visits/${String(v.id)}`, label: String(v.complaint) })} className="text-rose-600 hover:underline">
                      {isAr ? "حذف" : "Delete"}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">
              {isAr
                ? terms.type === "COLLEGE_UNIVERSITY"
                  ? `حالات الإرشاد الأكاديمي والدعم الطلابي (${dataB.length})`
                  : `حالات الإرشاد والحماية (${dataB.length})`
                : terms.type === "COLLEGE_UNIVERSITY"
                  ? `Academic Advising & Counseling Cases (${dataB.length})`
                  : `Counseling Cases (${dataB.length})`}
            </div>
            {dataB.length === 0 ? (
              <p className="mt-2 text-slate-400">{isAr ? "لا توجد حالات إرشاد مسجلة." : "No counseling cases recorded."}</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {dataB.map((c) => (
                  <li key={String(c.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                    <span>{String(c.case_type)} · {String(c.confidentiality_level)} ({String(c.status)})</span>
                    <button type="button" onClick={() => setDeleting({ url: `/api/v1/campus-life/counseling/cases/${String(c.id)}`, label: String(c.case_type) })} className="text-rose-600 hover:underline">
                      {isAr ? "حذف" : "Delete"}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
        <CrudModal open={visitModal} isAr={isAr} title={isAr ? "تسجيل زيارة عيادة" : "Log Clinic Visit"} onClose={() => setVisitModal(false)} onSubmit={handleSaveVisit} busy={busy} error={modalErr}>
          <div className="space-y-3 text-xs">
            <select required value={visitForm.student_id} onChange={(e) => setVisitForm({ ...visitForm, student_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
              {students.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.full_name_ar : s.full_name_en)}</option>)}
            </select>
            <input required value={visitForm.complaint} onChange={(e) => setVisitForm({ ...visitForm, complaint: e.target.value })} placeholder={isAr ? "الشكوى أو الأعراض" : "Complaint / Symptoms"} className="w-full rounded-lg border px-3 py-2" />
            <input required value={visitForm.action_taken} onChange={(e) => setVisitForm({ ...visitForm, action_taken: e.target.value })} placeholder={isAr ? "الإجراء الطبي المتخذ" : "Action Taken"} className="w-full rounded-lg border px-3 py-2" />
          </div>
        </CrudModal>
        <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting?.label || ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={handleConfirmDelete} />
      </div>
    );
  }

  if (mode === "canteen_wallet") {
    return (
      <div className="space-y-4 text-xs">
        <Banner notice={notice} error={error} />
        <CrudToolbar
          isAr={isAr}
          title={terms.walletCanteenTitle}
          totalCount={dataA.length}
          addLabelAr="إنشاء محفظة طالب"
          addLabelEn="Create Student Wallet"
          onAdd={() => {
            setEditingWallet(null);
            setModalErr(null);
            setWalletModal(true);
          }}
          onRefresh={load}
        />
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">{isAr ? `محافظ الطلاب (${dataA.length})` : `Student Wallets (${dataA.length})`}</div>
            {dataA.length === 0 ? (
              <p className="mt-2 text-slate-400">{isAr ? "لا توجد محافظ مفعّلة بعد." : "No student wallets created yet."}</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {dataA.map((w) => (
                  <li key={String(w.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                    <div>
                      <div className="font-semibold">{String(isAr ? w.full_name_ar : w.full_name_en)}</div>
                      <div className="font-mono text-slate-500">{String(w.balance_amount)} {String(w.currency_code)} · Cap: {String(w.daily_spend_cap || "—")}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingWallet(w);
                        setWalletForm({ student_id: String(w.student_id || ""), currency_code: String(w.currency_code || "YER"), balance_amount: Number(w.balance_amount) || 0, daily_spend_cap: Number(w.daily_spend_cap) || 5000 });
                        setWalletModal(true);
                      }}
                      className="rounded border px-2 py-1 font-semibold"
                    >
                      {isAr ? "تعديل الحد" : "Edit Cap"}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">{`${terms.walletPosTransactionsLabel} (${dataB.length})`}</div>
            {dataB.length === 0 ? (
              <p className="mt-2 text-slate-400">{isAr ? "لا توجد عمليات بيع مسجلة." : "No POS transactions logged yet."}</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {dataB.map((tx) => (
                  <li key={String(tx.id)} className="flex justify-between rounded border p-2 dark:border-white/10">
                    <span>{String(tx.tx_type)}</span>
                    <strong className="font-mono">{String(tx.amount)}</strong>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
        <CrudModal open={walletModal} isAr={isAr} title={editingWallet ? (isAr ? "تعديل سقف المحفظة" : "Edit Wallet Cap") : isAr ? "إنشاء محفظة طالب" : "Create Student Wallet"} onClose={() => setWalletModal(false)} onSubmit={handleSaveWallet} busy={busy} error={modalErr}>
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            {!editingWallet && (
              <select required value={walletForm.student_id} onChange={(e) => setWalletForm({ ...walletForm, student_id: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
                <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
                {students.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.full_name_ar : s.full_name_en)}</option>)}
              </select>
            )}
            {!editingWallet && (
              <input type="number" min={0} value={walletForm.balance_amount} onChange={(e) => setWalletForm({ ...walletForm, balance_amount: Number(e.target.value) })} placeholder="Opening Balance" className="rounded-lg border px-3 py-2" />
            )}
            <input type="number" min={0} value={walletForm.daily_spend_cap} onChange={(e) => setWalletForm({ ...walletForm, daily_spend_cap: Number(e.target.value) })} placeholder="Daily Spend Cap" className="rounded-lg border px-3 py-2" />
          </div>
        </CrudModal>
      </div>
    );
  }

  return (
    <div className="space-y-4 text-xs">
      <Banner notice={notice} error={error} />
      <CrudToolbar
        isAr={isAr}
        title={terms.campusLifeHubTitle}
        totalCount={dataC.length + events.length}
        addLabelAr="إضافة ملف جودة"
        addLabelEn="Add QA Pack"
        onAdd={() => {
          setEditingQa(null);
          setModalErr(null);
          setQaForm({ framework_code: "COGNIA", title_en: "", title_ar: "", compliance_score_pct: 90 });
          setQaModal(true);
        }}
        onRefresh={load}
        extraActions={
          <button
            type="button"
            onClick={() => {
              setModalErr(null);
              setEventForm({ title_en: "", title_ar: "", starts_at: "", ends_at: "", max_slots: 50 });
              setEventModal(true);
            }}
            className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-100"
          >
            {isAr ? "+ فعالية جديدة" : "+ Add Event"}
          </button>
        }
      />

      <div className="grid gap-4 md:grid-cols-2">
        {terms.type === "COLLEGE_UNIVERSITY" && (
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="font-bold">
              {isAr
                ? `السكن الجامعي (${dataB.length})`
                : `University Housing Allocations (${dataB.length})`}
            </div>
            {dataB.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد غرف مسكنة." : "No university housing allocated yet."}</p> : (
              <ul className="mt-2 space-y-1">
                {dataB.map((h) => (
                  <li key={String(h.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                    <span>{String(h.building_name)} · {String(h.room_no)}/{String(h.bed_no)}</span>
                    <button type="button" onClick={() => setDeleting({ url: `/api/v1/campus-life/hostel/allocations/${String(h.id)}`, label: `${String(h.building_name)} ${String(h.room_no)}` })} className="text-rose-600 hover:underline">{isAr ? "حذف" : "Delete"}</button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">
            {terms.type === "COLLEGE_UNIVERSITY"
              ? isAr
                ? `المؤتمرات والفعاليات الأكاديمية (${events.length})`
                : `Academic Conferences & Events (${events.length})`
              : `${terms.eventsLabel} (${events.length})`}
          </div>
          {events.length === 0 ? (
            <p className="mt-2 text-slate-400">{isAr ? "لا توجد فعاليات مجدولة." : "No campus events scheduled."}</p>
          ) : (
            <ul className="mt-2 space-y-1.5">
              {events.map((ev) => (
                <li key={String(ev.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                  <span>{String(isAr ? ev.title_ar : ev.title_en)}</span>
                  <button
                    type="button"
                    onClick={() => setDeleting({ url: `/api/v1/campus-life/events/${String(ev.id)}`, label: String(isAr ? ev.title_ar : ev.title_en) })}
                    className="text-rose-600 hover:underline"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">
            {terms.type === "COLLEGE_UNIVERSITY"
              ? isAr
                ? `الجودة والاعتماد الأكاديمي (${dataC.length})`
                : `Academic Quality & Accreditation (${dataC.length})`
              : isAr
                ? `ملفات الجودة والاعتماد (${dataC.length})`
                : `QA Accreditation Packs (${dataC.length})`}
          </div>
          {dataC.length === 0 ? (
            <p className="mt-2 text-slate-400">{isAr ? "لا توجد ملفات جودة." : "No QA evidence packs yet."}</p>
          ) : (
            <ul className="mt-2 space-y-1.5">
              {dataC.map((q) => (
                <li key={String(q.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                  <span><strong className="font-mono">{String(q.framework_code)}</strong> — {String(isAr ? q.title_ar : q.title_en)} ({String(q.compliance_score_pct)}%)</span>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setEditingQa(q);
                        setQaForm({ framework_code: String(q.framework_code || "COGNIA"), title_en: String(q.title_en || ""), title_ar: String(q.title_ar || ""), compliance_score_pct: Number(q.compliance_score_pct) || 90 });
                        setQaModal(true);
                      }}
                      className="rounded border px-2 py-0.5 font-semibold"
                    >
                      {isAr ? "تعديل" : "Edit"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeleting({ url: `/api/v1/campus-life/qa-packs/${String(q.id)}`, label: String(isAr ? q.title_ar : q.title_en) })}
                      className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                    >
                      {isAr ? "حذف" : "Delete"}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        {terms.type !== "COLLEGE_UNIVERSITY" && (
          <>
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="font-bold">{`${terms.substitutionsLabel} (${dataA.length})`}</div>
              {dataA.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد بدائل مسجلة." : "No substitute assignments yet."}</p> : (
                <ul className="mt-2 space-y-1">{dataA.map((s) => <li key={String(s.id)} className="rounded border p-2 dark:border-white/10">{String(s.sub_date)} · P{String(s.period_no)} ({String(s.status)})</li>)}</ul>
              )}
            </div>

            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="font-bold">
                {isAr ? `السكن الطلابي (${dataB.length})` : `Hostel Allocations (${dataB.length})`}
              </div>
              {dataB.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد غرف مسكنة." : "No hostel beds allocated yet."}</p> : (
                <ul className="mt-2 space-y-1">
                  {dataB.map((h) => (
                    <li key={String(h.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                      <span>{String(h.building_name)} · {String(h.room_no)}/{String(h.bed_no)}</span>
                      <button type="button" onClick={() => setDeleting({ url: `/api/v1/campus-life/hostel/allocations/${String(h.id)}`, label: `${String(h.building_name)} ${String(h.room_no)}` })} className="text-rose-600 hover:underline">{isAr ? "حذف" : "Delete"}</button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </>
        )}
      </div>

      <CrudModal open={qaModal} isAr={isAr} title={editingQa ? (isAr ? "تعديل ملف الجودة" : "Edit QA Pack") : isAr ? "إضافة ملف جودة" : "Add QA Pack"} onClose={() => setQaModal(false)} onSubmit={handleSaveQa} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editingQa)} value={qaForm.framework_code} onChange={(e) => setQaForm({ ...qaForm, framework_code: e.target.value.toUpperCase() })} placeholder="COGNIA" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <input type="number" min={0} max={100} value={qaForm.compliance_score_pct} onChange={(e) => setQaForm({ ...qaForm, compliance_score_pct: Number(e.target.value) })} placeholder="Compliance %" className="rounded-lg border px-3 py-2" />
          <input required value={qaForm.title_en} onChange={(e) => setQaForm({ ...qaForm, title_en: e.target.value })} placeholder="QA Title (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={qaForm.title_ar} onChange={(e) => setQaForm({ ...qaForm, title_ar: e.target.value })} placeholder="عنوان ملف الجودة (عربي)" className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <CrudModal open={eventModal} isAr={isAr} title={isAr ? `جدولة فعالية — ${terms.eventsLabel}` : "Schedule Campus Event"} onClose={() => setEventModal(false)} onSubmit={handleSaveEvent} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={eventForm.title_en} onChange={(e) => setEventForm({ ...eventForm, title_en: e.target.value })} placeholder="Event Title (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={eventForm.title_ar} onChange={(e) => setEventForm({ ...eventForm, title_ar: e.target.value })} placeholder="عنوان الفعالية (عربي)" className="rounded-lg border px-3 py-2" />
          <input required type="datetime-local" value={eventForm.starts_at} onChange={(e) => setEventForm({ ...eventForm, starts_at: e.target.value })} className="rounded-lg border px-3 py-2" />
          <input required type="datetime-local" value={eventForm.ends_at} onChange={(e) => setEventForm({ ...eventForm, ends_at: e.target.value })} className="rounded-lg border px-3 py-2" />
          <input type="number" min={1} value={eventForm.max_slots} onChange={(e) => setEventForm({ ...eventForm, max_slots: Number(e.target.value) })} placeholder="Max Slots" className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting?.label || ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={handleConfirmDelete} />
    </div>
  );
}
