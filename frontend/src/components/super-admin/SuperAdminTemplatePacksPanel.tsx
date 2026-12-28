"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { CrudEmptyState, CrudModal, CrudToolbar } from "@/components/shared/CrudPrimitives";

interface GlobalTemplatePack {
  id: string;
  code: string;
  pack_type: "COA" | "FEE_STRUCTURES" | "CHECKLISTS" | "CERT_LAYOUTS";
  name_en: string;
  name_ar: string;
  description_en: string | null;
  description_ar: string | null;
  payload_json: Record<string, unknown>;
  is_active: boolean;
  created_by: string | null;
  created_at: string;
}

export default function SuperAdminTemplatePacksPanel() {
  const { locale, isAr } = useLocale();
  const [packs, setPacks] = useState<GlobalTemplatePack[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<GlobalTemplatePack | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const [form, setForm] = useState({
    code: "",
    pack_type: "CHECKLISTS" as GlobalTemplatePack["pack_type"],
    name_en: "",
    name_ar: "",
    description_en: "",
    description_ar: "",
    payload_text: "{}",
    is_active: true,
  });

  const loadPacks = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const rows = await clientApiFetch<GlobalTemplatePack[]>("/api/v1/super-admin/template-packs", { locale });
      setPacks(Array.isArray(rows) ? rows : []);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : "Failed to load global template packs.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    void loadPacks();
  }, [loadPacks]);

  const filtered = packs.filter((p) => {
    if (typeFilter && p.pack_type !== typeFilter) return false;
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      p.code.toLowerCase().includes(q) ||
      p.name_en.toLowerCase().includes(q) ||
      p.name_ar.toLowerCase().includes(q)
    );
  });

  function openCreate() {
    setEditing(null);
    setModalErr(null);
    setForm({
      code: "",
      pack_type: "CHECKLISTS",
      name_en: "",
      name_ar: "",
      description_en: "",
      description_ar: "",
      payload_text: JSON.stringify(
        {
          checklists: [
            { target_role: "STUDENT", category: "BIRTH_CERT", title_en: "Birth Certificate", title_ar: "شهادة الميلاد", is_mandatory: true },
          ],
        },
        null,
        2,
      ),
      is_active: true,
    });
    setModalOpen(true);
  }

  function openEdit(p: GlobalTemplatePack) {
    setEditing(p);
    setModalErr(null);
    setForm({
      code: p.code,
      pack_type: p.pack_type,
      name_en: p.name_en,
      name_ar: p.name_ar,
      description_en: p.description_en || "",
      description_ar: p.description_ar || "",
      payload_text: JSON.stringify(p.payload_json || {}, null, 2),
      is_active: p.is_active,
    });
    setModalOpen(true);
  }

  async function handleSave() {
    setBusy(true);
    setModalErr(null);
    let parsedPayload: Record<string, unknown> = {};
    try {
      parsedPayload = JSON.parse(form.payload_text || "{}");
    } catch {
      setModalErr(isAr ? "صيغة JSON في محتوى القالب غير صالحة." : "Invalid JSON payload.");
      setBusy(false);
      return;
    }

    try {
      if (editing) {
        await clientApiFetch(`/api/v1/super-admin/template-packs/${editing.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: form.name_en.trim(),
            name_ar: form.name_ar.trim(),
            description_en: form.description_en.trim() || null,
            description_ar: form.description_ar.trim() || null,
            payload_json: parsedPayload,
            is_active: form.is_active,
          }),
        });
        setNotice(isAr ? "تم تحديث حزمة القوالب العالمية." : "Global template pack updated.");
      } else {
        await clientApiFetch("/api/v1/super-admin/template-packs", {
          method: "POST",
          locale,
          body: JSON.stringify({
            code: form.code.trim().toUpperCase(),
            pack_type: form.pack_type,
            name_en: form.name_en.trim(),
            name_ar: form.name_ar.trim(),
            description_en: form.description_en.trim() || null,
            description_ar: form.description_ar.trim() || null,
            payload_json: parsedPayload,
            is_active: form.is_active,
          }),
        });
        setNotice(isAr ? "تم إنشاء حزمة القوالب العالمية بنجاح." : "Global template pack created.");
      }
      setModalOpen(false);
      await loadPacks();
    } catch (e: unknown) {
      setModalErr(e instanceof Error ? e.message : "Failed to save template pack.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(p: GlobalTemplatePack) {
    if (!window.confirm(isAr ? `حذف الحزمة "${p.name_ar}"؟` : `Delete template pack "${p.name_en}"?`)) return;
    try {
      await clientApiFetch(`/api/v1/super-admin/template-packs/${p.id}`, { method: "DELETE", locale });
      setNotice(isAr ? "تم حذف حزمة القوالب." : "Template pack deleted.");
      await loadPacks();
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : "Failed to delete template pack.");
    }
  }

  return (
    <div className="space-y-4 text-xs">
      <CrudToolbar
        isAr={isAr}
        title={isAr ? "مكتبة القوالب العالمية للمنصة (Global Template Packs)" : "Platform Global Template Library"}
        subtitle={
          isAr
            ? "إنشاء وإدارة حزم دليل الحسابات، هياكل الرسوم، قوائم الوثائق، وقوالب الشهادات التي تستطيع المدارس استنساخها بنقرة واحدة."
            : "Manage reusable CoA, Tuition Fee Structure, Document Checklist, and Official Certificate Layout packs for one-click tenant cloning."
        }
        totalCount={filtered.length}
        search={search}
        onSearchChange={setSearch}
        filterValue={typeFilter}
        onFilterChange={setTypeFilter}
        filterOptions={[
          { value: "", labelAr: "كل الأنواع", labelEn: "All Pack Types" },
          { value: "COA", labelAr: "دليل الحسابات (CoA)", labelEn: "Chart of Accounts (COA)" },
          { value: "FEE_STRUCTURES", labelAr: "هياكل الرسوم", labelEn: "Fee Structures" },
          { value: "CHECKLISTS", labelAr: "قوائم الوثائق الإلزامية", labelEn: "Document Checklists" },
          { value: "CERT_LAYOUTS", labelAr: "قوالب الشهادات والطباعة", labelEn: "Certificate Layouts" },
        ]}
        addLabelAr="إنشاء حزمة قوالب"
        addLabelEn="Create Template Pack"
        onAdd={openCreate}
        onRefresh={() => void loadPacks()}
        refreshing={loading}
      />

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border bg-white p-8 text-center text-slate-500">
          {isAr ? "جاري التحميل..." : "Loading template packs..."}
        </div>
      ) : filtered.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لا توجد حزم قوالب مطابقة"
          titleEn="No matching global template packs"
          ctaLabelAr="إضافة حزمة جديدة"
          ctaLabelEn="Create Template Pack"
          onAdd={openCreate}
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {filtered.map((p) => (
            <div
              key={p.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-mono text-[10px] font-bold text-indigo-800">
                      {p.pack_type}
                    </span>
                    <span className="font-mono text-[11px] font-bold text-slate-500">{p.code}</span>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                      p.is_active ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-500"
                    }`}
                  >
                    {p.is_active ? (isAr ? "مفعّلة" : "ACTIVE") : (isAr ? "معطّلة" : "INACTIVE")}
                  </span>
                </div>
                <div className="mt-2 text-sm font-extrabold">{isAr ? p.name_ar : p.name_en}</div>
                <div className="text-[11px] text-slate-400">{isAr ? p.name_en : p.name_ar}</div>
                <p className="mt-1.5 text-[11px] text-slate-600 dark:text-slate-300">
                  {isAr ? p.description_ar || p.description_en : p.description_en || p.description_ar}
                </p>
              </div>
              <div className="mt-4 flex items-center justify-end gap-2 border-t pt-3 dark:border-white/10">
                <button
                  type="button"
                  onClick={() => openEdit(p)}
                  className="rounded-lg border px-3 py-1.5 font-semibold hover:bg-slate-50 dark:border-white/10"
                >
                  {isAr ? "تعديل JSON والبيانات" : "Edit Pack"}
                </button>
                <button
                  type="button"
                  onClick={() => void handleDelete(p)}
                  className="rounded-lg border border-rose-200 px-3 py-1.5 font-semibold text-rose-700 hover:bg-rose-50"
                >
                  {isAr ? "حذف" : "Delete"}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <CrudModal
        open={modalOpen}
        isAr={isAr}
        title={editing ? (isAr ? "تعديل حزمة القوالب العالمية" : "Edit Global Template Pack") : (isAr ? "إنشاء حزمة قوالب عالمية" : "Create Global Template Pack")}
        onClose={() => setModalOpen(false)}
        onSubmit={handleSave}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            id="sa-tpl-code"
            name="pack_code"
            required
            disabled={Boolean(editing)}
            value={form.code}
            onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })}
            placeholder="Pack Code (e.g. STD_K12_FEES)"
            className="rounded-lg border px-3 py-2 font-mono disabled:opacity-60"
          />
          <select
            id="sa-tpl-pack-type"
            name="pack_type"
            disabled={Boolean(editing)}
            value={form.pack_type}
            onChange={(e) => setForm({ ...form, pack_type: e.target.value as GlobalTemplatePack["pack_type"] })}
            className="rounded-lg border px-3 py-2 disabled:opacity-60"
          >
            <option value="COA">COA (Chart of Accounts)</option>
            <option value="FEE_STRUCTURES">FEE_STRUCTURES (Tuition Fees)</option>
            <option value="CHECKLISTS">CHECKLISTS (Required Docs)</option>
            <option value="CERT_LAYOUTS">CERT_LAYOUTS (Print Layouts)</option>
          </select>
          <input
            id="sa-tpl-name-en"
            name="pack_name_en"
            required
            value={form.name_en}
            onChange={(e) => setForm({ ...form, name_en: e.target.value })}
            placeholder="Name (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            id="sa-tpl-name-ar"
            name="pack_name_ar"
            required
            dir="rtl"
            value={form.name_ar}
            onChange={(e) => setForm({ ...form, name_ar: e.target.value })}
            placeholder="الاسم (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            id="sa-tpl-description-en"
            name="pack_description_en"
            value={form.description_en}
            onChange={(e) => setForm({ ...form, description_en: e.target.value })}
            placeholder="Description (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            id="sa-tpl-description-ar"
            name="pack_description_ar"
            dir="rtl"
            value={form.description_ar}
            onChange={(e) => setForm({ ...form, description_ar: e.target.value })}
            placeholder="الوصف (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <textarea
            id="sa-tpl-payload-json"
            name="pack_payload_json"
            rows={7}
            dir="ltr"
            value={form.payload_text}
            onChange={(e) => setForm({ ...form, payload_text: e.target.value })}
            placeholder='{"checklists": [...]}'
            className="rounded-lg border px-3 py-2 font-mono text-[11px] sm:col-span-2"
          />
          <label htmlFor="sa-tpl-is-active" className="flex items-center gap-2 sm:col-span-2">
            <input
              id="sa-tpl-is-active"
              name="pack_is_active"
              type="checkbox"
              checked={form.is_active}
              onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
            />
            <span>{isAr ? "متاحة للمدارس للاستنساخ والتطبيق" : "Active and available for tenants to apply"}</span>
          </label>
        </div>
      </CrudModal>
    </div>
  );
}
