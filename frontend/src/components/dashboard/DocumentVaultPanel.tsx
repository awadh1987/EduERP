"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  BulkActionBar,
  CrudEmptyState,
  CrudModal,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";

// ------------------------------------------------------------------
// Shared Types & Constants
// ------------------------------------------------------------------
export interface VaultDocumentRow {
  id: string;
  campus_id: string | null;
  campus_name_en: string | null;
  campus_name_ar: string | null;
  academic_year_id: string | null;
  grade_id: string | null;
  grade_name_en: string | null;
  grade_name_ar: string | null;
  section_id: string | null;
  section_name_en: string | null;
  section_name_ar: string | null;
  owner_type: string;
  owner_id: string | null;
  owner_label_en: string | null;
  owner_label_ar: string | null;
  owner_code: string | null;
  category: string;
  title: string;
  original_filename: string;
  storage_path: string;
  mime_type: string;
  size_bytes: number;
  sha256_hash: string;
  version_no: number;
  parent_doc_id: string | null;
  approval_status: "PENDING" | "APPROVED" | "REJECTED";
  rejection_reason: string | null;
  expires_at: string | null;
  expiry_status: "NONE" | "VALID" | "EXPIRING_SOON" | "EXPIRED";
  days_to_expiry: number | null;
  visibility: string;
  uploaded_by_name: string | null;
  approved_by_name: string | null;
  file_url: string;
  created_at: string;
}

interface StorageUsageInfo {
  used_bytes: number;
  quota_bytes: number;
  used_mb: number;
  quota_mb: number;
  used_pct: number;
}

interface ChecklistRow {
  id: string;
  target_role: "STUDENT" | "ADMISSION" | "STAFF";
  stage_or_grade_id: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  category: string;
  title_en: string;
  title_ar: string;
  is_mandatory: boolean;
  is_active: boolean;
}

interface CompletionMatrixRow {
  entity_id: string;
  owner_type: string;
  code: string;
  full_name_en: string;
  full_name_ar: string;
  grade_en: string | null;
  grade_ar: string | null;
  section_en: string | null;
  section_ar: string | null;
  required_count: number;
  approved_count: number;
  pending_count: number;
  completion_pct: number;
  missing_requirements: Array<{ category: string; title_en: string; title_ar: string; status: string }>;
  total_uploaded_docs: number;
}

interface TemplatePackRow {
  id: string;
  code: string;
  pack_type: "COA" | "FEE_STRUCTURES" | "CHECKLISTS" | "CERT_LAYOUTS";
  name_en: string;
  name_ar: string;
  description_en: string | null;
  description_ar: string | null;
  payload_json: Record<string, unknown>;
  is_active: boolean;
}

export const VAULT_CATEGORIES: Array<{ value: string; en: string; ar: string }> = [
  { value: "ID_PASSPORT", en: "ID / Passport", ar: "الهوية / جواز السفر" },
  { value: "BIRTH_CERT", en: "Birth Certificate", ar: "شهادة الميلاد" },
  { value: "TRANSCRIPT", en: "Transcript / Grades", ar: "الشهادات والسجل الأكاديمي" },
  { value: "MEDICAL", en: "Medical & Health", ar: "الوثائق الطبية والصحية" },
  { value: "CONTRACT", en: "Contract / Agreement", ar: "العقود والاتفاقيات" },
  { value: "BANK_SLIP", en: "Bank Slip / Receipt", ar: "إيصال بنكي / سند مالي" },
  { value: "CERTIFICATE", en: "Certificate / Degree", ar: "الشهادات والمؤهلات" },
  { value: "CURRICULUM", en: "Curriculum / Syllabus", ar: "المناهج والخطط الدراسية" },
  { value: "POLICY", en: "Policy / Handbook", ar: "السياسات واللوائح" },
  { value: "OTHER", en: "Other Document", ar: "وثيقة أخرى" },
];

export const VAULT_VISIBILITIES: Array<{ value: string; en: string; ar: string }> = [
  { value: "ADMIN_ONLY", en: "Admin Only", ar: "للإدارة فقط" },
  { value: "STAFF", en: "Staff & Teachers", ar: "للكادر الإداري والتعليمي" },
  { value: "STUDENT_PARENT", en: "Student & Parent Portal", ar: "مرئي في بوابة الأسرة والطالب" },
  { value: "PUBLIC_VERIFIED", en: "Public QR Verified", ar: "موثّق عام عبر QR" },
];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function catLabel(cat: string, isAr: boolean): string {
  const f = VAULT_CATEGORIES.find((c) => c.value === cat);
  return f ? (isAr ? f.ar : f.en) : cat;
}

function StatusBadge({ status, isAr }: { status: string; isAr: boolean }) {
  const cls =
    status === "APPROVED"
      ? "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300"
      : status === "REJECTED"
        ? "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300"
        : "bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300";
  const lbl =
    status === "APPROVED"
      ? isAr ? "معتمد" : "Approved"
      : status === "REJECTED"
        ? isAr ? "مرفوض" : "Rejected"
        : isAr ? "بانتظار المراجعة" : "Pending";
  return <span className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-bold ${cls}`}>{lbl}</span>;
}

function ExpiryBadge({ status, days, expiresAt, isAr }: { status: string; days: number | null; expiresAt: string | null; isAr: boolean }) {
  if (!expiresAt || status === "NONE") return null;
  if (status === "EXPIRED") {
    return (
      <span className="inline-flex rounded-full border border-rose-300 bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
        {isAr ? "منتهية الصلاحية" : "Expired"} ({expiresAt.slice(0, 10)})
      </span>
    );
  }
  if (status === "EXPIRING_SOON") {
    return (
      <span className="inline-flex rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
        {isAr ? `تنتهي خلال ${Math.max(0, days ?? 0)} يوم` : `Expires in ${Math.max(0, days ?? 0)}d`}
      </span>
    );
  }
  return (
    <span className="inline-flex rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[10px] text-slate-600 dark:border-white/10 dark:bg-slate-800 dark:text-slate-300">
      {expiresAt.slice(0, 10)}
    </span>
  );
}

// ------------------------------------------------------------------
// Reusable Inline Preview & Approve/Reject Modals
// ------------------------------------------------------------------
function DocumentPreviewModal({
  doc,
  isAr,
  onClose,
}: {
  doc: VaultDocumentRow | null;
  isAr: boolean;
  onClose: () => void;
}) {
  if (!doc) return null;
  const isImage = doc.mime_type.startsWith("image/");
  const isPdf = doc.mime_type === "application/pdf";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-xs">
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-white/10 dark:bg-slate-900">
        <div className="flex items-center justify-between border-b px-5 py-3 dark:border-white/10">
          <div className="min-w-0">
            <div className="truncate text-sm font-bold">{doc.title}</div>
            <div className="truncate font-mono text-[11px] text-slate-500">
              {doc.original_filename} · v{doc.version_no} · {formatBytes(doc.size_bytes)}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <a
              href={`${doc.file_url}?download=true`}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-500"
            >
              {isAr ? "تحميل الملف" : "Download"}
            </a>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-white/10 dark:hover:bg-slate-800"
            >
              {isAr ? "إغلاق" : "Close"}
            </button>
          </div>
        </div>
        <div className="flex-1 overflow-auto bg-slate-100 p-4 dark:bg-slate-950">
          {isPdf ? (
            <iframe
              src={doc.file_url}
              title={doc.title}
              className="h-[68vh] w-full rounded-lg border bg-white"
            />
          ) : isImage ? (
            <div className="flex justify-center">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={doc.file_url}
                alt={doc.title}
                className="max-h-[68vh] rounded-lg border object-contain shadow"
              />
            </div>
          ) : (
            <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-600 dark:border-white/10 dark:bg-slate-900 dark:text-slate-300">
              <div className="text-sm font-bold">
                {isAr ? "المعاينة المباشرة متاحة لملفات PDF والصور فقط" : "Inline preview is supported for PDF and image files"}
              </div>
              <p className="mt-2">
                {isAr
                  ? "اضغط على زر التحميل أعلاه لحفظ وفتح ملف Office أو CSV بأمان."
                  : "Click Download above to save and open this Office / CSV file securely."}
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------
// Reusable Tenant Template Packs Browser (One-Click Apply)
// ------------------------------------------------------------------
export function TenantTemplatePacksCard({
  onApplied,
}: {
  onApplied?: () => void;
} = {}) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [packs, setPacks] = useState<TemplatePackRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [applyingId, setApplyingId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadPacks = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const rows = await clientApiFetch<TemplatePackRow[]>("/api/v1/documents/vault/template-packs", { locale });
      setPacks(Array.isArray(rows) ? rows : []);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to load global template packs.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    void loadPacks();
  }, [loadPacks]);

  async function applyPack(pack: TemplatePackRow) {
    setApplyingId(pack.id);
    setNotice(null);
    setErr(null);
    try {
      const res = await clientApiFetch<{ applied_count: number; skipped_count: number; pack_code: string }>(
        `/api/v1/documents/vault/template-packs/${pack.id}/apply`,
        { method: "POST", locale },
      );
      setNotice(
        isAr
          ? `تم تطبيق الحزمة (${pack.name_ar}): تم إنشاء/تحديث ${res.applied_count} عنصر وتجاوز ${res.skipped_count} موجود مسبقاً.`
          : `Applied pack (${pack.name_en}): ${res.applied_count} applied, ${res.skipped_count} already existed.`,
      );
      onApplied?.();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to apply template pack.");
    } finally {
      setApplyingId(null);
    }
  }

  return (
    <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-extrabold">
              {isAr ? "مكتبة حزم القوالب الجاهزة من المنصة (تطبيق بنقرة واحدة)" : "Platform Global Template Packs (One-Click Apply)"}
            </h3>
            <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[10px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
              {terms.entityTypeLabel}
            </span>
          </div>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {isAr
              ? `استورد الدليل المحاسبي، هياكل الرسوم، قوائم الوثائق الإلزامية، وقوالب الشهادات الرسمية المخصصة مباشرة إلى ${terms.possessiveEntityAr}.`
              : `Clone institution-tailored Chart of Accounts, Fee Structures, Compliance Checklists, and Official Certificate Layouts directly into ${terms.possessiveEntityEn}.`}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadPacks()}
          className="rounded-lg border px-3 py-1.5 font-semibold hover:bg-slate-50 dark:border-white/10 dark:hover:bg-slate-800"
        >
          {isAr ? "تحديث" : "Refresh"}
        </button>
      </div>
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {err && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 font-semibold text-rose-800">
          {err}
        </div>
      )}
      {loading ? (
        <div className="py-4 text-center text-slate-500">{isAr ? "جاري تحميل الحزم..." : "Loading template packs..."}</div>
      ) : packs.length === 0 ? (
        <CrudEmptyState isAr={isAr} titleAr="لا توجد حزم قوالب متاحة حالياً" titleEn="No global template packs available" />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {packs.map((p) => (
            <div key={p.id} className="flex flex-col justify-between rounded-xl border p-4 dark:border-white/10">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-mono text-[10px] font-bold text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300">
                    {p.pack_type}
                  </span>
                  <span className="font-mono text-[10px] text-slate-400">{p.code}</span>
                </div>
                <div className="mt-2 text-xs font-extrabold">{isAr ? p.name_ar : p.name_en}</div>
                <p className="mt-1 text-[11px] text-slate-500">
                  {isAr ? p.description_ar || p.description_en : p.description_en || p.description_ar}
                </p>
              </div>
              <div className="mt-3 flex justify-end">
                <button
                  type="button"
                  disabled={applyingId === p.id}
                  onClick={() => void applyPack(p)}
                  className="rounded-lg bg-indigo-600 px-3.5 py-1.5 font-bold text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {applyingId === p.id
                    ? isAr ? "جاري التطبيق..." : "Applying..."
                    : isAr ? "تطبيق الحزمة بنقرة واحدة" : "Apply Template Pack"}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------
// Reusable Contextual Mini-Vault (Embeddable in Student & Staff Dossiers)
// ------------------------------------------------------------------
export function ContextualMiniVault({
  ownerType,
  ownerId,
  ownerName,
  campusId,
}: {
  ownerType: "STUDENT" | "STAFF";
  ownerId: string;
  ownerName: string;
  campusId?: string;
}) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [docs, setDocs] = useState<VaultDocumentRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [category, setCategory] = useState(ownerType === "STUDENT" ? "BIRTH_CERT" : "CONTRACT");
  const [visibility, setVisibility] = useState(ownerType === "STUDENT" ? "STUDENT_PARENT" : "STAFF");
  const [expiresAt, setExpiresAt] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [previewDoc, setPreviewDoc] = useState<VaultDocumentRow | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadDocs = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const qs = new URLSearchParams({ owner_type: ownerType, owner_id: ownerId });
      const res = await clientApiFetch<{ items: VaultDocumentRow[] }>(`/api/v1/documents/vault?${qs.toString()}`, {
        locale,
      });
      setDocs(res.items || []);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to load documents.");
    } finally {
      setLoading(false);
    }
  }, [ownerType, ownerId, locale]);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs]);

  async function handleMultiUpload(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    setUploading(true);
    setNotice(null);
    setErr(null);
    try {
      const fd = new FormData();
      Array.from(fileList)
        .slice(0, 20)
        .forEach((f) => fd.append("files", f));
      fd.append("owner_type", ownerType);
      fd.append("owner_id", ownerId);
      fd.append("category", category);
      fd.append("visibility", visibility);
      if (campusId) fd.append("campus_id", campusId);
      if (expiresAt) fd.append("expires_at", expiresAt);
      const res = await clientApiFetch<{ uploaded_count: number }>("/api/v1/documents/vault/upload-multi", {
        method: "POST",
        locale,
        body: fd,
      });
      setNotice(
        isAr
          ? `تم رفع وحفظ ${res.uploaded_count} وثيقة في خزنة ${ownerName}.`
          : `Uploaded ${res.uploaded_count} document(s) to ${ownerName}'s vault.`,
      );
      setExpiresAt("");
      await loadDocs();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function quickDecide(docId: string, decision: "APPROVE" | "REJECT") {
    let reason: string | undefined;
    if (decision === "REJECT") {
      const prompted = window.prompt(isAr ? "أدخل سبب رفض الوثيقة:" : "Enter rejection reason:");
      if (!prompted || !prompted.trim()) return;
      reason = prompted.trim();
    }
    try {
      await clientApiFetch(`/api/v1/documents/vault/${docId}/decision`, {
        method: "POST",
        locale,
        body: JSON.stringify({ decision, rejection_reason: reason }),
      });
      await loadDocs();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Decision failed.");
    }
  }

  return (
    <div className="space-y-3 text-xs">
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {err && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 font-semibold text-rose-800">
          {err}
        </div>
      )}

      {/* Upload bar */}
      <div className="rounded-xl border border-dashed border-indigo-300 bg-indigo-50/40 p-3 dark:border-indigo-700 dark:bg-indigo-950/20">
        <div className="grid gap-2 sm:grid-cols-3">
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-900"
          >
            {VAULT_CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>
                {isAr ? c.ar : c.en}
              </option>
            ))}
          </select>
          <select
            value={visibility}
            onChange={(e) => setVisibility(e.target.value)}
            className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-900"
          >
            {VAULT_VISIBILITIES.map((v) => (
              <option key={v.value} value={v.value}>
                {isAr ? v.ar : v.en}
              </option>
            ))}
          </select>
          <input
            type="date"
            value={expiresAt}
            onChange={(e) => setExpiresAt(e.target.value)}
            title={isAr ? "تاريخ الانتهاء (اختياري)" : "Expiry Date (Optional)"}
            className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-900"
          />
        </div>
        <div className="mt-2 flex items-center justify-between gap-2">
          <span className="text-[11px] text-slate-600 dark:text-slate-400">
            {isAr ? "ارفع حتى 20 ملفاً دفعة واحدة (PDF, DOCX, XLSX, CSV, JPG, PNG, WEBP)" : "Upload up to 20 files at once (PDF, DOCX, XLSX, CSV, JPG, PNG, WEBP)"}
          </span>
          <label className="cursor-pointer rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500">
            {uploading ? (isAr ? "جاري الرفع..." : "Uploading...") : isAr ? "+ رفع وثائق" : "+ Upload Files"}
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".pdf,.docx,.xlsx,.csv,.jpg,.jpeg,.png,.webp"
              onChange={(e) => void handleMultiUpload(e.target.files)}
              className="hidden"
            />
          </label>
        </div>
      </div>

      {/* Document list */}
      {loading ? (
        <div className="py-6 text-center text-slate-500">{isAr ? "جاري تحميل الوثائق..." : "Loading vault documents..."}</div>
      ) : docs.length === 0 ? (
        <div className="rounded-xl border border-dashed p-6 text-center text-slate-500 dark:border-white/10">
          {isAr ? "لا توجد وثائق مرفوعة في هذا الملف بعد." : "No documents archived in this record yet."}
        </div>
      ) : (
        <div className="max-h-72 space-y-2 overflow-y-auto pe-1">
          {docs.map((d) => (
            <div
              key={d.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-2.5 dark:border-white/10 dark:bg-slate-900"
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="truncate font-bold">{d.title}</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] dark:bg-slate-800">
                    v{d.version_no}
                  </span>
                  <StatusBadge status={d.approval_status} isAr={isAr} />
                  <ExpiryBadge status={d.expiry_status} days={d.days_to_expiry} expiresAt={d.expires_at} isAr={isAr} />
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  {catLabel(d.category, isAr)} · {d.original_filename} · {formatBytes(d.size_bytes)}
                </div>
                {d.rejection_reason && (
                  <div className="mt-0.5 text-[11px] font-semibold text-rose-700">
                    {isAr ? "سبب الرفض:" : "Reason:"} {d.rejection_reason}
                  </div>
                )}
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setPreviewDoc(d)}
                  className="rounded border px-2 py-1 font-semibold hover:bg-slate-50 dark:border-white/10"
                >
                  {isAr ? "معاينة" : "Preview"}
                </button>
                {d.approval_status !== "APPROVED" && (
                  <button
                    type="button"
                    onClick={() => void quickDecide(d.id, "APPROVE")}
                    className="rounded border border-emerald-200 px-2 py-1 font-semibold text-emerald-700 hover:bg-emerald-50"
                  >
                    {isAr ? "اعتماد" : "Approve"}
                  </button>
                )}
                {d.approval_status !== "REJECTED" && (
                  <button
                    type="button"
                    onClick={() => void quickDecide(d.id, "REJECT")}
                    className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                  >
                    {isAr ? "رفض" : "Reject"}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      <DocumentPreviewModal doc={previewDoc} isAr={isAr} onClose={() => setPreviewDoc(null)} />
    </div>
  );
}

// ------------------------------------------------------------------
// Main Media & Document Vault Panel (SchoolAdminDashboard)
// ------------------------------------------------------------------
type ScopeKey =
  | "ALL"
  | "GENERAL"
  | "BY_CAMPUS"
  | "BY_GRADE_SECTION"
  | "STUDENT"
  | "STAFF"
  | "FINANCE_VOUCHER"
  | "EXPIRING_SOON";

export default function DocumentVaultPanel({
  activeCampusId,
  activeYearId,
}: {
  activeCampusId?: string;
  activeYearId?: string;
}) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);

  const [mainTab, setMainTab] = useState<"vault" | "zip_match" | "matrix" | "cms_media" | "template_packs">("vault");
  const [scope, setScope] = useState<ScopeKey>("ALL");
  const [selectedCampusId, setSelectedCampusId] = useState<string>(activeCampusId || "");
  const [selectedGradeId, setSelectedGradeId] = useState<string>("");
  const [selectedSectionId, setSelectedSectionId] = useState<string>("");
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [search, setSearch] = useState<string>("");

  // Lookup lists
  const [campuses, setCampuses] = useState<Array<{ id: string; name_en: string; name_ar: string }>>([]);
  const [grades, setGrades] = useState<Array<{ id: string; name_en: string; name_ar: string }>>([]);
  const [sections, setSections] = useState<Array<{ id: string; program_grade_id: string; name_en: string; name_ar: string }>>([]);

  // Vault list state
  const [docs, setDocs] = useState<VaultDocumentRow[]>([]);
  const [totalDocs, setTotalDocs] = useState(0);
  const [expiringSoonCount, setExpiringSoonCount] = useState(0);
  const [usage, setUsage] = useState<StorageUsageInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Multi-file Drag & Drop Uploader state
  const [dragging, setDragging] = useState(false);
  const [queuedFiles, setQueuedFiles] = useState<File[]>([]);
  const [uploadMeta, setUploadMeta] = useState({
    owner_type: "GENERAL",
    owner_id: "",
    category: "OTHER",
    title: "",
    visibility: "ADMIN_ONLY",
    expires_at: "",
    parent_doc_id: "",
  });
  const [uploadingMulti, setUploadingMulti] = useState(false);

  // Preview & Decision Modals
  const [previewDoc, setPreviewDoc] = useState<VaultDocumentRow | null>(null);
  const [decisionDoc, setDecisionDoc] = useState<VaultDocumentRow | null>(null);
  const [decisionType, setDecisionType] = useState<"APPROVE" | "REJECT">("APPROVE");
  const [rejectionReason, setRejectionReason] = useState("");
  const [decisionBusy, setDecisionBusy] = useState(false);

  // Bulk ZIP Auto-Match state
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [zipMode, setZipMode] = useState<"AUTO" | "STUDENT" | "STAFF">("AUTO");
  const [zipFallbackCat, setZipFallbackCat] = useState("OTHER");
  const [zipBusy, setZipBusy] = useState(false);
  const [zipSummary, setZipSummary] = useState<{
    matched_count: number;
    unmatched_count: number;
    rejected_count: number;
    matched: Array<Record<string, unknown>>;
    unmatched: Array<Record<string, unknown>>;
    rejected: Array<Record<string, unknown>>;
  } | null>(null);

  // Completion Matrix & Checklists state
  const [matrixRole, setMatrixRole] = useState<"STUDENT" | "STAFF">("STUDENT");
  const [matrixRows, setMatrixRows] = useState<CompletionMatrixRow[]>([]);
  const [matrixSummary, setMatrixSummary] = useState<{
    total_entities: number;
    fully_compliant_count: number;
    incomplete_count: number;
    average_completion_pct: number;
  } | null>(null);
  const [checklists, setChecklists] = useState<ChecklistRow[]>([]);
  const [checklistModalOpen, setChecklistModalOpen] = useState(false);
  const [checklistForm, setChecklistForm] = useState({
    target_role: "STUDENT" as "STUDENT" | "ADMISSION" | "STAFF",
    category: "BIRTH_CERT",
    title_en: "",
    title_ar: "",
    is_mandatory: true,
  });

  // Legacy Site CMS Media Library state
  const [cmsMedia, setCmsMedia] = useState<Array<Record<string, unknown>>>([]);
  const [cmsUploading, setCmsUploading] = useState(false);

  // Sync activeCampusId prop
  useEffect(() => {
    if (activeCampusId) setSelectedCampusId(activeCampusId);
  }, [activeCampusId]);

  // Load lookup scopes
  useEffect(() => {
    Promise.all([
      clientApiFetch<Array<{ id: string; name_en: string; name_ar: string }>>("/api/v1/campuses", { locale }).catch(() => []),
      clientApiFetch<Array<{ id: string; name_en: string; name_ar: string }>>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<Array<{ id: string; program_grade_id: string; name_en: string; name_ar: string }>>("/api/v1/academics/sections", { locale }).catch(() => []),
    ]).then(([c, g, s]) => {
      setCampuses(Array.isArray(c) ? c : []);
      setGrades(Array.isArray(g) ? g : []);
      setSections(Array.isArray(s) ? s : []);
    });
  }, [locale]);

  const loadVaultDocs = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams();
      if (scope === "GENERAL") qs.set("owner_type", "GENERAL");
      else if (scope === "STUDENT") qs.set("owner_type", "STUDENT");
      else if (scope === "STAFF") qs.set("owner_type", "STAFF");
      else if (scope === "FINANCE_VOUCHER") qs.set("owner_type", "FINANCE_VOUCHER");
      else if (scope === "EXPIRING_SOON") qs.set("expiring_within_days", "30");

      if (selectedCampusId && (scope === "BY_CAMPUS" || activeCampusId)) {
        qs.set("campus_id", selectedCampusId);
      }
      if (scope === "BY_GRADE_SECTION") {
        if (selectedGradeId) qs.set("grade_id", selectedGradeId);
        if (selectedSectionId) qs.set("section_id", selectedSectionId);
      }
      if (activeYearId) qs.set("academic_year_id", activeYearId);
      if (categoryFilter) qs.set("category", categoryFilter);
      if (statusFilter) qs.set("approval_status", statusFilter);
      if (search.trim()) qs.set("search", search.trim());

      const res = await clientApiFetch<{
        items: VaultDocumentRow[];
        total: number;
        expiring_soon_count: number;
        storage_usage: StorageUsageInfo;
      }>(`/api/v1/documents/vault?${qs.toString()}`, { locale });

      setDocs(res.items || []);
      setTotalDocs(res.total || 0);
      setExpiringSoonCount(res.expiring_soon_count || 0);
      setUsage(res.storage_usage || null);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : "Failed to load Document Vault.");
    } finally {
      setLoading(false);
    }
  }, [scope, selectedCampusId, selectedGradeId, selectedSectionId, activeCampusId, activeYearId, categoryFilter, statusFilter, search, locale]);

  const loadMatrix = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams({ target_role: matrixRole });
      if (selectedCampusId) qs.set("campus_id", selectedCampusId);
      if (selectedGradeId) qs.set("grade_id", selectedGradeId);
      if (selectedSectionId) qs.set("section_id", selectedSectionId);
      const [mat, chks] = await Promise.all([
        clientApiFetch<{
          summary: typeof matrixSummary;
          rows: CompletionMatrixRow[];
        }>(`/api/v1/documents/vault/completion-matrix?${qs.toString()}`, { locale }),
        clientApiFetch<ChecklistRow[]>("/api/v1/documents/vault/checklists", { locale }),
      ]);
      setMatrixSummary(mat.summary || null);
      setMatrixRows(mat.rows || []);
      setChecklists(Array.isArray(chks) ? chks : []);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : "Failed to load completion matrix.");
    } finally {
      setLoading(false);
    }
  }, [matrixRole, selectedCampusId, selectedGradeId, selectedSectionId, locale]);

  const loadCmsMedia = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await clientApiFetch<Array<Record<string, unknown>>>("/api/v1/cms/media", { locale });
      setCmsMedia(Array.isArray(rows) ? rows : []);
    } catch {
      setCmsMedia([]);
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    if (mainTab === "vault") void loadVaultDocs();
    else if (mainTab === "matrix") void loadMatrix();
    else if (mainTab === "cms_media") void loadCmsMedia();
  }, [mainTab, loadVaultDocs, loadMatrix, loadCmsMedia]);

  const sel = useBulkSelection(docs, (d) => d.id);

  const visibleSections = useMemo(
    () => sections.filter((s) => !selectedGradeId || s.program_grade_id === selectedGradeId),
    [sections, selectedGradeId],
  );

  // Handlers
  async function handleMultiUploadSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (queuedFiles.length === 0) return;
    setUploadingMulti(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const fd = new FormData();
      queuedFiles.slice(0, 20).forEach((f) => fd.append("files", f));
      fd.append("owner_type", uploadMeta.owner_type);
      if (uploadMeta.owner_id.trim()) fd.append("owner_id", uploadMeta.owner_id.trim());
      fd.append("category", uploadMeta.category);
      if (uploadMeta.title.trim()) fd.append("title", uploadMeta.title.trim());
      fd.append("visibility", uploadMeta.visibility);
      if (uploadMeta.expires_at) fd.append("expires_at", uploadMeta.expires_at);
      if (uploadMeta.parent_doc_id.trim()) fd.append("parent_doc_id", uploadMeta.parent_doc_id.trim());
      if (selectedCampusId) fd.append("campus_id", selectedCampusId);
      if (activeYearId) fd.append("academic_year_id", activeYearId);
      if (selectedGradeId) fd.append("grade_id", selectedGradeId);
      if (selectedSectionId) fd.append("section_id", selectedSectionId);

      const res = await clientApiFetch<{ uploaded_count: number }>("/api/v1/documents/vault/upload-multi", {
        method: "POST",
        locale,
        body: fd,
      });
      setQueuedFiles([]);
      setUploadMeta((m) => ({ ...m, title: "", parent_doc_id: "" }));
      setNotice(
        isAr
          ? `تم رفع وفحص ${res.uploaded_count} ملف بنجاح مع بصمة SHA-256.`
          : `Successfully validated and uploaded ${res.uploaded_count} file(s) with SHA-256 verification.`,
      );
      await loadVaultDocs();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Multi-file upload failed.");
    } finally {
      setUploadingMulti(false);
    }
  }

  async function handleZipMatchSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!zipFile) return;
    setZipBusy(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", zipFile);
      fd.append("default_owner_type", zipMode);
      fd.append("default_category", zipFallbackCat);
      if (selectedCampusId) fd.append("campus_id", selectedCampusId);
      const res = await clientApiFetch<NonNullable<typeof zipSummary>>("/api/v1/documents/vault/upload-zip-match", {
        method: "POST",
        locale,
        body: fd,
      });
      setZipSummary(res);
      setZipFile(null);
      setNotice(
        isAr
          ? `اكتملت مطابقة الأرشيف: تمت مطابقة ${res.matched_count} ملف، غير مطابق ${res.unmatched_count}، مرفوض أمنياً ${res.rejected_count}.`
          : `ZIP Auto-Match completed: ${res.matched_count} matched, ${res.unmatched_count} unmatched, ${res.rejected_count} rejected.`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "ZIP auto-match failed.");
    } finally {
      setZipBusy(false);
    }
  }

  async function submitDecision() {
    if (!decisionDoc) return;
    setDecisionBusy(true);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/documents/vault/${decisionDoc.id}/decision`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          decision: decisionType,
          rejection_reason: decisionType === "REJECT" ? rejectionReason.trim() : null,
        }),
      });
      setDecisionDoc(null);
      setRejectionReason("");
      setNotice(
        decisionType === "APPROVE"
          ? isAr ? "تم اعتماد الوثيقة وإشعار المرسل." : "Document approved and uploader notified."
          : isAr ? "تم رفض الوثيقة وإرسال السبب للمرسل." : "Document rejected and uploader notified.",
      );
      await loadVaultDocs();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Decision failed.");
    } finally {
      setDecisionBusy(false);
    }
  }

  async function handleBulkDownloadZip() {
    if (sel.selectedCount === 0) return;
    setErrorMsg(null);
    try {
      const { filename } = await downloadBulkBinary("/api/v1/documents/vault/download-zip", {
        locale,
        body: { doc_ids: sel.selectedIds },
        fallbackFilename: "vault_documents.zip",
      });
      setNotice(isAr ? `تم تنزيل الأرشيف المضغوط: ${filename}` : `Downloaded ZIP bundle: ${filename}`);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "ZIP download failed.");
    }
  }

  async function handleBulkDeleteDocs() {
    if (sel.selectedCount === 0) return;
    await clientApiFetch("/api/v1/documents/vault/bulk-delete", {
      method: "POST",
      locale,
      body: JSON.stringify({ doc_ids: sel.selectedIds }),
    });
    sel.clearSelection();
    setNotice(isAr ? "تم حذف الوثائق المحددة من الخزنة والتخزين بأمان." : "Selected documents permanently deleted.");
    await loadVaultDocs();
  }

  async function handleCreateChecklist() {
    try {
      await clientApiFetch("/api/v1/documents/vault/checklists", {
        method: "POST",
        locale,
        body: JSON.stringify(checklistForm),
      });
      setChecklistModalOpen(false);
      setChecklistForm({ target_role: "STUDENT", category: "BIRTH_CERT", title_en: "", title_ar: "", is_mandatory: true });
      setNotice(isAr ? "تمت إضافة متطلب الوثيقة بنجاح." : "Document checklist requirement added.");
      await loadMatrix();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to add checklist item.");
    }
  }

  async function handleDeleteChecklist(id: string) {
    try {
      await clientApiFetch(`/api/v1/documents/vault/checklists/${id}`, { method: "DELETE", locale });
      await loadMatrix();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
    }
  }

  async function handleCmsUpload(file: File | null) {
    if (!file) return;
    setCmsUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      await clientApiFetch("/api/v1/cms/media/upload?folder=cms", { method: "POST", locale, body: fd });
      await loadCmsMedia();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "CMS media upload failed.");
    } finally {
      setCmsUploading(false);
    }
  }

  const scopeTreeItems: Array<{ key: ScopeKey; labelAr: string; labelEn: string; badge?: number }> = [
    { key: "ALL", labelAr: "كل الوثائق", labelEn: "All Documents" },
    { key: "GENERAL", labelAr: `${terms.entityDefiniteAr} عامة`, labelEn: `General ${terms.entityName}` },
    { key: "BY_CAMPUS", labelAr: "حسب الفرع", labelEn: "By Campus" },
    { key: "BY_GRADE_SECTION", labelAr: `حسب ${terms.programSingular} و${terms.sectionSingular}`, labelEn: `By ${terms.programSingular} & ${terms.sectionSingular}` },
    { key: "STUDENT", labelAr: "ملفات الطلاب", labelEn: "Students Vault" },
    { key: "STAFF", labelAr: "ملفات الموظفين", labelEn: "Staff Vault" },
    { key: "FINANCE_VOUCHER", labelAr: "مستندات المالية", labelEn: "Finance Vouchers" },
    { key: "EXPIRING_SOON", labelAr: "تنتهي قريباً (30 يوماً)", labelEn: "Expiring Soon", badge: expiringSoonCount },
  ];

  return (
    <div className="space-y-4 text-xs">
      {/* Header & Top Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-base font-extrabold">
            {isAr ? "مدير الوسائط والوثائق (الخزنة المؤسسية — DMS)" : "Media & Document Vault (Enterprise DMS)"}
          </h2>
          <p className="text-[11px] text-slate-500">
            {isAr
              ? `عزل تام حسب ${terms.entityDefiniteAr} والفرع و${terms.programSingular} والطالب والموظف · فحص Magic Bytes · تتبع الإصدارات وتواريخ الانتهاء`
              : "Per-tenant/campus/section/student/staff isolation · Magic-byte verified · Versioned & expiry-tracked"}
          </p>
        </div>
        {usage && (
          <div className="min-w-[200px] rounded-xl border bg-slate-50 px-3 py-2 dark:border-white/10 dark:bg-slate-800/60">
            <div className="flex items-center justify-between text-[11px] font-semibold">
              <span>{isAr ? "حصة التخزين" : "Storage Quota"}</span>
              <span className="font-mono">{usage.used_mb} / {usage.quota_mb} MB</span>
            </div>
            <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
              <div
                className={`h-full rounded-full ${usage.used_pct > 85 ? "bg-rose-500" : "bg-indigo-600"}`}
                style={{ width: `${Math.max(2, usage.used_pct)}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* Mode Tabs */}
      <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
        {(
          [
            ["vault", "خزنة الوثائق (رفع متعدد)", "Document Vault (Multi-Upload)"],
            ["zip_match", "المطابقة التلقائية لأرشيف ZIP", "Bulk ZIP Auto-Match"],
            ["matrix", "مصفوفة اكتمال الوثائق المطلوبة", "Completion Matrix & Checklists"],
            ["template_packs", "حزم القوالب الجاهزة", "Global Template Packs"],
            ["cms_media", "وسائط الموقع (CMS)", "Website Media (CMS)"],
          ] as const
        ).map(([id, ar, en]) => (
          <button
            key={id}
            type="button"
            onClick={() => setMainTab(id)}
            className={`rounded-lg px-3.5 py-2 font-bold transition ${
              mainTab === id
                ? "bg-indigo-600 text-white"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            {isAr ? ar : en}
          </button>
        ))}
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}

      {/* TAB 1: Main Document Vault with Left Scope Tree */}
      {mainTab === "vault" && (
        <div className="grid gap-4 lg:grid-cols-12">
          {/* Left Scope Tree */}
          <aside className="space-y-3 rounded-2xl border border-slate-200 bg-white p-3 lg:col-span-3 dark:border-white/10 dark:bg-slate-900">
            <div className="px-2 text-[11px] font-extrabold uppercase tracking-wide text-slate-500">
              {isAr ? "شجرة نطاقات الخزنة" : "Vault Scope Tree"}
            </div>
            <div className="space-y-1">
              {scopeTreeItems.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => {
                    setScope(item.key);
                    if (item.key === "GENERAL" || item.key === "STUDENT" || item.key === "STAFF" || item.key === "FINANCE_VOUCHER") {
                      setUploadMeta((m) => ({ ...m, owner_type: item.key }));
                    }
                  }}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-start font-semibold transition ${
                    scope === item.key
                      ? "bg-indigo-600 text-white"
                      : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                  }`}
                >
                  <span>{isAr ? item.labelAr : item.labelEn}</span>
                  {item.badge !== undefined && item.badge > 0 && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                        scope === item.key ? "bg-white text-rose-700" : "bg-rose-100 text-rose-700"
                      }`}
                    >
                      {item.badge}
                    </span>
                  )}
                </button>
              ))}
            </div>

            {/* Dynamic Sub-selectors for Campus / Grade & Section */}
            {scope === "BY_CAMPUS" && (
              <div className="border-t pt-3 dark:border-white/10">
                <label className="mb-1 block text-[11px] font-bold text-slate-500">
                  {isAr ? "اختر الفرع" : "Select Campus"}
                </label>
                <select
                  value={selectedCampusId}
                  onChange={(e) => setSelectedCampusId(e.target.value)}
                  className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-950"
                >
                  <option value="">{isAr ? "كل الفروع" : "All Campuses"}</option>
                  {campuses.map((c) => (
                    <option key={c.id} value={c.id}>
                      {isAr ? c.name_ar : c.name_en}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {scope === "BY_GRADE_SECTION" && (
              <div className="space-y-2 border-t pt-3 dark:border-white/10">
                <select
                  value={selectedGradeId}
                  onChange={(e) => {
                    setSelectedGradeId(e.target.value);
                    setSelectedSectionId("");
                  }}
                  className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-950"
                >
                  <option value="">{terms.allPrograms}</option>
                  {grades.map((g) => (
                    <option key={g.id} value={g.id}>
                      {isAr ? g.name_ar : g.name_en}
                    </option>
                  ))}
                </select>
                <select
                  value={selectedSectionId}
                  onChange={(e) => setSelectedSectionId(e.target.value)}
                  className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-950"
                >
                  <option value="">{terms.allSections}</option>
                  {visibleSections.map((s) => (
                    <option key={s.id} value={s.id}>
                      {isAr ? s.name_ar : s.name_en}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </aside>

          {/* Right Workspace */}
          <div className="space-y-4 lg:col-span-9">
            {/* Multi-File Drag-and-Drop Uploader */}
            <form
              onSubmit={(e) => void handleMultiUploadSubmit(e)}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                if (e.dataTransfer.files?.length) {
                  setQueuedFiles((prev) => [...prev, ...Array.from(e.dataTransfer.files)].slice(0, 20));
                }
              }}
              className={`rounded-2xl border-2 border-dashed p-4 transition ${
                dragging
                  ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-950/40"
                  : "border-slate-300 bg-white dark:border-white/15 dark:bg-slate-900"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-extrabold">
                    {isAr ? "اسحب وأفلت حتى 20 ملفاً هنا للرفع المتعدد" : "Drag & Drop up to 20 files here for Multi-File Upload"}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    PDF · DOCX · XLSX · CSV · JPG · PNG · WEBP ({isAr ? "فحص تلقائي للتوقيع الثنائي ومنع الانتحال" : "Strict magic-byte & SHA-256 verification"})
                  </div>
                </div>
                <label className="cursor-pointer rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1.5 font-bold text-indigo-700 hover:bg-indigo-100">
                  {isAr ? "اختيار ملفات..." : "Choose Files..."}
                  <input
                    type="file"
                    multiple
                    accept=".pdf,.docx,.xlsx,.csv,.jpg,.jpeg,.png,.webp"
                    onChange={(e) => {
                      if (e.target.files?.length) {
                        setQueuedFiles((prev) => [...prev, ...Array.from(e.target.files!)].slice(0, 20));
                      }
                      e.target.value = "";
                    }}
                    className="hidden"
                  />
                </label>
              </div>

              <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
                <select
                  value={uploadMeta.owner_type}
                  onChange={(e) => setUploadMeta({ ...uploadMeta, owner_type: e.target.value })}
                  className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                >
                  <option value="GENERAL">{isAr ? `عام ${terms.entityForAr}` : "GENERAL"}</option>
                  <option value="CAMPUS">{isAr ? "فرع" : "CAMPUS"}</option>
                  <option value="SECTION">{terms.sectionSingular}</option>
                  <option value="STUDENT">{isAr ? "طالب" : "STUDENT"}</option>
                  <option value="STAFF">{isAr ? "موظف" : "STAFF"}</option>
                  <option value="GUARDIAN">{isAr ? "ولي أمر" : "GUARDIAN"}</option>
                  <option value="FINANCE_VOUCHER">{isAr ? "مستند مالي" : "FINANCE_VOUCHER"}</option>
                  <option value="ADMISSION">{isAr ? "طلب قبول" : "ADMISSION"}</option>
                </select>
                <select
                  value={uploadMeta.category}
                  onChange={(e) => setUploadMeta({ ...uploadMeta, category: e.target.value })}
                  className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                >
                  {VAULT_CATEGORIES.map((c) => (
                    <option key={c.value} value={c.value}>
                      {isAr ? c.ar : c.en}
                    </option>
                  ))}
                </select>
                <select
                  value={uploadMeta.visibility}
                  onChange={(e) => setUploadMeta({ ...uploadMeta, visibility: e.target.value })}
                  className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                >
                  {VAULT_VISIBILITIES.map((v) => (
                    <option key={v.value} value={v.value}>
                      {isAr ? v.ar : v.en}
                    </option>
                  ))}
                </select>
                <input
                  value={uploadMeta.title}
                  onChange={(e) => setUploadMeta({ ...uploadMeta, title: e.target.value })}
                  placeholder={isAr ? "عنوان الوثيقة (اختياري)" : "Document Title (Optional)"}
                  className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                />
                <input
                  type="date"
                  value={uploadMeta.expires_at}
                  onChange={(e) => setUploadMeta({ ...uploadMeta, expires_at: e.target.value })}
                  title={isAr ? "تاريخ انتهاء الصلاحية" : "Expiry Date"}
                  className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                />
              </div>

              {uploadMeta.parent_doc_id && (
                <div className="mt-2 flex items-center justify-between rounded-lg bg-amber-50 px-3 py-1.5 text-[11px] font-semibold text-amber-900">
                  <span>
                    {isAr ? "وضع رفع إصدار جديد (تحديث للوثيقة):" : "Uploading new version for parent doc:"}{" "}
                    <code className="font-mono">{uploadMeta.parent_doc_id.slice(0, 8)}</code>
                  </span>
                  <button
                    type="button"
                    onClick={() => setUploadMeta({ ...uploadMeta, parent_doc_id: "" })}
                    className="underline"
                  >
                    {isAr ? "إلغاء" : "Cancel"}
                  </button>
                </div>
              )}

              {queuedFiles.length > 0 && (
                <div className="mt-3 space-y-2 border-t pt-3 dark:border-white/10">
                  <div className="flex flex-wrap gap-1.5">
                    {queuedFiles.map((f, idx) => (
                      <span
                        key={`${f.name}-${idx}`}
                        className="inline-flex items-center gap-1.5 rounded-full border bg-slate-100 px-2.5 py-1 text-[11px] dark:border-white/10 dark:bg-slate-800"
                      >
                        <span className="max-w-[160px] truncate font-medium">{f.name}</span>
                        <span className="text-slate-400">({formatBytes(f.size)})</span>
                        <button
                          type="button"
                          onClick={() => setQueuedFiles((prev) => prev.filter((_, i) => i !== idx))}
                          className="font-bold text-rose-600"
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setQueuedFiles([])}
                      className="rounded-lg border px-3 py-1.5 font-semibold"
                    >
                      {isAr ? "مسح القائمة" : "Clear"}
                    </button>
                    <button
                      type="submit"
                      disabled={uploadingMulti}
                      className="rounded-lg bg-indigo-600 px-4 py-1.5 font-bold text-white hover:bg-indigo-500 disabled:opacity-50"
                    >
                      {uploadingMulti
                        ? isAr ? "جاري الرفع والفحص..." : "Validating & Uploading..."
                        : isAr ? `رفع ${queuedFiles.length} ملف الآن` : `Upload ${queuedFiles.length} File(s)`}
                    </button>
                  </div>
                </div>
              )}
            </form>

            {/* Filter & Search Toolbar */}
            <div className="flex flex-wrap items-center gap-2 rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={isAr ? "بحث بالاسم أو الطالب أو الموظف..." : "Search title, filename, student, staff..."}
                className="min-w-[200px] flex-1 rounded-lg border px-3 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              >
                <option value="">{isAr ? "كل التصنيفات" : "All Categories"}</option>
                {VAULT_CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {isAr ? c.ar : c.en}
                  </option>
                ))}
              </select>
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              >
                <option value="">{isAr ? "كل الحالات" : "All Statuses"}</option>
                <option value="PENDING">{isAr ? "بانتظار المراجعة" : "PENDING"}</option>
                <option value="APPROVED">{isAr ? "معتمد" : "APPROVED"}</option>
                <option value="REJECTED">{isAr ? "مرفوض" : "REJECTED"}</option>
              </select>
              <button
                type="button"
                onClick={() => void loadVaultDocs()}
                className="rounded-lg border px-3 py-1.5 font-semibold hover:bg-slate-50 dark:border-white/10"
              >
                {isAr ? `تحديث (${totalDocs})` : `Refresh (${totalDocs})`}
              </button>
            </div>

            {/* Bulk Selection Action Bar */}
            <BulkActionBar
              isAr={isAr}
              selectedCount={sel.selectedCount}
              onClear={sel.clearSelection}
              workflowActions={[
                {
                  id: "download-zip",
                  labelAr: "تنزيل المحدد كـ ZIP",
                  labelEn: "Download ZIP",
                  icon: "📦",
                  tone: "indigo",
                  onClick: () => void handleBulkDownloadZip(),
                },
              ]}
              onBulkDelete={handleBulkDeleteDocs}
              deleteLabelAr="حذف الوثائق المحددة"
              deleteLabelEn="Bulk Delete"
              deleteActionType="delete"
            />

            {/* Documents Table */}
            {loading ? (
              <div className="rounded-xl border bg-white p-8 text-center text-slate-500 dark:border-white/10 dark:bg-slate-900">
                {isAr ? "جاري تحميل الوثائق..." : "Loading documents..."}
              </div>
            ) : docs.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا توجد وثائق في هذا النطاق بعد"
                titleEn="No documents in this scope yet"
              />
            ) : (
              <div className="overflow-x-auto rounded-2xl border bg-white dark:border-white/10 dark:bg-slate-900">
                <table className="w-full text-start text-xs">
                  <thead className="border-b bg-slate-50 text-slate-600 dark:border-white/10 dark:bg-slate-800">
                    <tr>
                      <th className="w-9 px-3 py-3">
                        <input
                          type="checkbox"
                          checked={sel.allVisibleSelected}
                          onChange={sel.selectAllVisible}
                        />
                      </th>
                      <th className="px-3 py-3">{isAr ? "الوثيقة والملف" : "Document & File"}</th>
                      <th className="px-3 py-3">{isAr ? "النطاق والمالك" : "Scope & Owner"}</th>
                      <th className="px-3 py-3">{isAr ? "التصنيف والصلاحية" : "Category & Expiry"}</th>
                      <th className="px-3 py-3">{isAr ? "الحالة" : "Status"}</th>
                      <th className="px-3 py-3">{isAr ? "إجراءات" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {docs.map((d) => (
                      <tr key={d.id} className={sel.isSelected(d.id) ? "bg-indigo-50/50 dark:bg-indigo-950/20" : ""}>
                        <td className="px-3 py-2.5">
                          <input
                            type="checkbox"
                            checked={sel.isSelected(d.id)}
                            onChange={() => sel.toggleOne(d.id)}
                          />
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-1.5">
                            <span className="font-bold">{d.title}</span>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] dark:bg-slate-800">
                              v{d.version_no}
                            </span>
                          </div>
                          <div className="font-mono text-[10px] text-slate-500">
                            {d.original_filename} · {formatBytes(d.size_bytes)}
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="font-semibold">
                            {d.owner_type}
                            {d.owner_code ? ` · ${d.owner_code}` : ""}
                          </div>
                          <div className="text-[11px] text-slate-500">
                            {(isAr ? d.owner_label_ar : d.owner_label_en) || (isAr ? d.campus_name_ar : d.campus_name_en) || "—"}
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          <div>{catLabel(d.category, isAr)}</div>
                          <div className="mt-0.5">
                            <ExpiryBadge status={d.expiry_status} days={d.days_to_expiry} expiresAt={d.expires_at} isAr={isAr} />
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          <StatusBadge status={d.approval_status} isAr={isAr} />
                          {d.rejection_reason && (
                            <div className="mt-1 max-w-[160px] truncate text-[10px] text-rose-700" title={d.rejection_reason}>
                              {d.rejection_reason}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="flex flex-wrap gap-1">
                            <button
                              type="button"
                              onClick={() => setPreviewDoc(d)}
                              className="rounded border px-2 py-1 font-semibold hover:bg-slate-50 dark:border-white/10"
                            >
                              {isAr ? "معاينة" : "Preview"}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setDecisionDoc(d);
                                setDecisionType("APPROVE");
                                setRejectionReason("");
                              }}
                              className="rounded border border-emerald-200 px-2 py-1 font-semibold text-emerald-700 hover:bg-emerald-50"
                            >
                              {isAr ? "مراجعة" : "Review"}
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setUploadMeta((m) => ({
                                  ...m,
                                  parent_doc_id: d.id,
                                  owner_type: d.owner_type,
                                  owner_id: d.owner_id || "",
                                  category: d.category,
                                  title: d.title,
                                }))
                              }
                              className="rounded border border-indigo-200 px-2 py-1 font-semibold text-indigo-700 hover:bg-indigo-50"
                            >
                              {isAr ? "+ إصدار" : "+ Version"}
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
        </div>
      )}

      {/* TAB 2: Bulk ZIP Auto-Match Uploader */}
      {mainTab === "zip_match" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => void handleZipMatchSubmit(e)}
            className="space-y-4 rounded-2xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900"
          >
            <div>
              <h3 className="text-sm font-extrabold">
                {isAr ? "رفع ومطابقة أرشيف ZIP تلقائياً للطلاب والموظفين" : "Bulk ZIP Auto-Match Uploader (Students & Staff)"}
              </h3>
              <p className="mt-1 text-[11px] text-slate-500">
                {isAr
                  ? "قم بتسمية الملفات داخل الأرشيف بصيغة <الرقم_الأكاديمي>.jpg أو <الرقم_الأكاديمي>_transcript.pdf أو <الرقم_الوظيفي>_contract.pdf ليتم ربطها تلقائياً مع فحص Zip-Slip و Magic Bytes."
                  : "Name archive entries as <admission_no>.jpg, <admission_no>_transcript.pdf, or <employee_code>_contract.pdf. Protected by Zip-Slip, Zip-Bomb, and Magic-Byte guards."}
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <select
                value={zipMode}
                onChange={(e) => setZipMode(e.target.value as "AUTO" | "STUDENT" | "STAFF")}
                className="rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              >
                <option value="AUTO">{isAr ? "تلقائي (طلاب + موظفون)" : "Auto-Match (Students & Staff)"}</option>
                <option value="STUDENT">{isAr ? "الطلاب فقط (admission_no)" : "Students Only (admission_no)"}</option>
                <option value="STAFF">{isAr ? "الموظفون فقط (employee_code)" : "Staff Only (employee_code)"}</option>
              </select>
              <select
                value={zipFallbackCat}
                onChange={(e) => setZipFallbackCat(e.target.value)}
                className="rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              >
                {VAULT_CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {isAr ? `التصنيف الافتراضي: ${c.ar}` : `Fallback: ${c.en}`}
                  </option>
                ))}
              </select>
              <input
                type="file"
                accept=".zip,application/zip"
                onChange={(e) => setZipFile(e.target.files?.[0] || null)}
                className="rounded-lg border px-3 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={!zipFile || zipBusy}
                className="rounded-lg bg-indigo-600 px-5 py-2 font-bold text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {zipBusy ? (isAr ? "جاري فحص ومطابقة الأرشيف..." : "Inspecting & Matching ZIP...") : isAr ? "بدء المطابقة التلقائية" : "Run ZIP Auto-Match"}
              </button>
            </div>
          </form>

          {zipSummary && (
            <div className="space-y-3 rounded-2xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-emerald-900">
                  <div className="text-[11px] font-bold">{isAr ? "تمت مطابقتها وحفظها" : "Matched & Archived"}</div>
                  <div className="text-2xl font-extrabold">{zipSummary.matched_count}</div>
                </div>
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-amber-900">
                  <div className="text-[11px] font-bold">{isAr ? "غير مطابقة (رمز غير موجود)" : "Unmatched Codes"}</div>
                  <div className="text-2xl font-extrabold">{zipSummary.unmatched_count}</div>
                </div>
                <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-rose-900">
                  <div className="text-[11px] font-bold">{isAr ? "مرفوضة أمنياً (Zip-Slip / Magic Bytes)" : "Rejected (Security / Magic Bytes)"}</div>
                  <div className="text-2xl font-extrabold">{zipSummary.rejected_count}</div>
                </div>
              </div>

              {zipSummary.matched.length > 0 && (
                <div>
                  <div className="mb-1.5 font-bold text-emerald-700">{isAr ? "الملفات المطابقة:" : "Matched Files:"}</div>
                  <div className="max-h-48 overflow-y-auto rounded-lg border">
                    <table className="w-full text-start text-[11px]">
                      <thead className="bg-slate-50 dark:bg-slate-800">
                        <tr>
                          <th className="px-3 py-2">{isAr ? "الملف" : "File"}</th>
                          <th className="px-3 py-2">{isAr ? "المالك" : "Owner"}</th>
                          <th className="px-3 py-2">{isAr ? "التصنيف" : "Category"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y">
                        {zipSummary.matched.map((m, i) => (
                          <tr key={i}>
                            <td className="px-3 py-1.5 font-mono">{String(m.filename)}</td>
                            <td className="px-3 py-1.5">
                              {String(m.owner_type)} · {String(m.owner_code)} ({String(isAr ? m.owner_name_ar : m.owner_name_en)})
                            </td>
                            <td className="px-3 py-1.5">{catLabel(String(m.category), isAr)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {zipSummary.rejected.length > 0 && (
                <div>
                  <div className="mb-1.5 font-bold text-rose-700">{isAr ? "الملفات المرفوضة:" : "Rejected Entries:"}</div>
                  <ul className="space-y-1 text-[11px] text-rose-700">
                    {zipSummary.rejected.map((r, i) => (
                      <li key={i} className="rounded border border-rose-200 bg-rose-50/50 px-3 py-1.5 font-mono">
                        {String(r.filename)} — [{String(r.reason_code)}] {String(r.reason)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB 3: Required Document Completion Matrix & Checklists */}
      {mainTab === "matrix" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setMatrixRole("STUDENT")}
                className={`rounded-lg px-3.5 py-1.5 font-bold ${matrixRole === "STUDENT" ? "bg-indigo-600 text-white" : "border"}`}
              >
                {isAr ? "اكتمال ملفات الطلاب" : "Students Completion"}
              </button>
              <button
                type="button"
                onClick={() => setMatrixRole("STAFF")}
                className={`rounded-lg px-3.5 py-1.5 font-bold ${matrixRole === "STAFF" ? "bg-indigo-600 text-white" : "border"}`}
              >
                {isAr ? "اكتمال ملفات الموظفين" : "Staff Completion"}
              </button>
            </div>
            <button
              type="button"
              onClick={() => setChecklistModalOpen(true)}
              className="rounded-lg bg-emerald-600 px-3.5 py-1.5 font-bold text-white hover:bg-emerald-500"
            >
              {isAr ? "+ إضافة وثيقة مطلوبة" : "+ Add Required Checklist Item"}
            </button>
          </div>

          {matrixSummary && (
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{isAr ? "إجمالي الملفات" : "Total Records"}</div>
                <div className="mt-1 text-2xl font-extrabold">{matrixSummary.total_entities}</div>
              </div>
              <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{isAr ? "مكتمل 100%" : "100% Compliant"}</div>
                <div className="mt-1 text-2xl font-extrabold text-emerald-600">{matrixSummary.fully_compliant_count}</div>
              </div>
              <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{isAr ? "ناقص وثائق" : "Incomplete"}</div>
                <div className="mt-1 text-2xl font-extrabold text-amber-600">{matrixSummary.incomplete_count}</div>
              </div>
              <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{isAr ? "متوسط الاكتمال" : "Average Completion"}</div>
                <div className="mt-1 text-2xl font-extrabold text-indigo-600">{matrixSummary.average_completion_pct}%</div>
              </div>
            </div>
          )}

          {/* Matrix Table */}
          <div className="overflow-x-auto rounded-2xl border bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start text-xs">
              <thead className="border-b bg-slate-50 dark:border-white/10 dark:bg-slate-800">
                <tr>
                  <th className="px-4 py-3">{isAr ? "الرمز" : "Code"}</th>
                  <th className="px-4 py-3">{isAr ? "الاسم" : "Name"}</th>
                  <th className="px-4 py-3">{isAr ? "نسبة الاكتمال" : "Completion %"}</th>
                  <th className="px-4 py-3">{isAr ? "الوثائق الناقصة / المعلقة" : "Missing / Pending Categories"}</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-white/5">
                {matrixRows.map((r) => (
                  <tr key={r.entity_id}>
                    <td className="px-4 py-2.5 font-mono font-bold">{r.code}</td>
                    <td className="px-4 py-2.5">
                      <div className="font-semibold">{isAr ? r.full_name_ar : r.full_name_en}</div>
                      <div className="text-[11px] text-slate-500">
                        {(isAr ? r.grade_ar : r.grade_en) || "—"} {r.section_en ? `· ${isAr ? r.section_ar : r.section_en}` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-2.5">
                      <div className="flex items-center gap-2">
                        <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                          <div
                            className={`h-full rounded-full ${r.completion_pct >= 100 ? "bg-emerald-500" : r.completion_pct >= 50 ? "bg-amber-500" : "bg-rose-500"}`}
                            style={{ width: `${r.completion_pct}%` }}
                          />
                        </div>
                        <span className="font-mono font-bold">{r.completion_pct}%</span>
                      </div>
                    </td>
                    <td className="px-4 py-2.5">
                      {r.missing_requirements.length === 0 ? (
                        <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold text-emerald-800">
                          {isAr ? "جميع الوثائق مكتملة ومعتمدة" : "All mandatory docs verified"}
                        </span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {r.missing_requirements.map((m, idx) => (
                            <span
                              key={idx}
                              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                m.status === "PENDING"
                                  ? "bg-amber-100 text-amber-800"
                                  : "bg-rose-100 text-rose-800"
                              }`}
                            >
                              {isAr ? m.title_ar : m.title_en} ({m.status})
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Configured Checklist Rules */}
          <div className="rounded-2xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="mb-2 font-extrabold">{isAr ? "قائمة متطلبات الوثائق المفعّلة" : "Active Document Requirement Checklists"}</div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {checklists.map((c) => (
                <div key={c.id} className="flex items-center justify-between rounded-xl border p-3 dark:border-white/10">
                  <div>
                    <div className="flex items-center gap-1.5">
                      <span className="rounded bg-indigo-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-indigo-800">
                        {c.target_role}
                      </span>
                      <span className="font-bold">{isAr ? c.title_ar : c.title_en}</span>
                    </div>
                    <div className="mt-0.5 text-[10px] text-slate-500">
                      {catLabel(c.category, isAr)} · {c.is_mandatory ? (isAr ? "إلزامي" : "Mandatory") : (isAr ? "اختياري" : "Optional")}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleDeleteChecklist(c.id)}
                    className="rounded border border-rose-200 px-2 py-1 text-[10px] font-bold text-rose-700 hover:bg-rose-50"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: Global Template Packs */}
      {mainTab === "template_packs" && <TenantTemplatePacksCard />}

      {/* TAB 5: Website Media Library (CMS) */}
      {mainTab === "cms_media" && (
        <div className="space-y-4">
          <label className="block cursor-pointer rounded-2xl border-2 border-dashed border-slate-300 bg-white p-6 text-center dark:border-white/15 dark:bg-slate-900">
            <div className="font-bold">
              {cmsUploading
                ? isAr ? "جاري رفع الوسائط..." : "Uploading CMS media..."
                : isAr ? `اضغط لرفع صورة أو ملف وسائط لـ${terms.publicSiteLabel} (PNG/JPG/WebP/SVG/PDF)` : "Click to upload website media (PNG/JPG/WebP/SVG/PDF)"}
            </div>
            <input type="file" onChange={(e) => void handleCmsUpload(e.target.files?.[0] || null)} className="hidden" />
          </label>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {cmsMedia.map((m) => (
              <div key={String(m.id)} className="flex items-center justify-between rounded-xl border bg-white p-3 dark:border-white/10 dark:bg-slate-900">
                <div className="min-w-0">
                  <div className="truncate font-bold">{String(m.original_filename)}</div>
                  <a href={String(m.public_url)} target="_blank" rel="noreferrer" className="block truncate font-mono text-[11px] text-indigo-600 hover:underline">
                    {String(m.public_url)}
                  </a>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Modals */}
      <DocumentPreviewModal doc={previewDoc} isAr={isAr} onClose={() => setPreviewDoc(null)} />

      <CrudModal
        open={Boolean(decisionDoc)}
        isAr={isAr}
        title={isAr ? "اعتماد أو رفض الوثيقة" : "Approve or Reject Document"}
        onClose={() => setDecisionDoc(null)}
        onSubmit={submitDecision}
        submitLabelAr="حفظ القرار وإشعار المرسل"
        submitLabelEn="Submit Decision & Notify"
        busy={decisionBusy}
      >
        {decisionDoc && (
          <div className="space-y-3 text-xs">
            <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
              <div className="font-bold">{decisionDoc.title}</div>
              <div className="font-mono text-[11px] text-slate-500">{decisionDoc.original_filename}</div>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setDecisionType("APPROVE")}
                className={`flex-1 rounded-lg border py-2 font-bold ${
                  decisionType === "APPROVE" ? "border-emerald-600 bg-emerald-600 text-white" : ""
                }`}
              >
                {isAr ? "✓ اعتماد الوثيقة" : "✓ Approve"}
              </button>
              <button
                type="button"
                onClick={() => setDecisionType("REJECT")}
                className={`flex-1 rounded-lg border py-2 font-bold ${
                  decisionType === "REJECT" ? "border-rose-600 bg-rose-600 text-white" : ""
                }`}
              >
                {isAr ? "✕ رفض الوثيقة" : "✕ Reject"}
              </button>
            </div>
            {decisionType === "REJECT" && (
              <textarea
                required
                rows={3}
                value={rejectionReason}
                onChange={(e) => setRejectionReason(e.target.value)}
                placeholder={isAr ? "اكتب سبب الرفض بوضوح ليتمكن ولي الأمر أو الموظف من إعادة الرفع..." : "Enter clear rejection reason for the uploader..."}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              />
            )}
          </div>
        )}
      </CrudModal>

      <CrudModal
        open={checklistModalOpen}
        isAr={isAr}
        title={isAr ? "إضافة وثيقة مطلوبة لقائمة التحقق" : "Add Required Document Checklist Item"}
        onClose={() => setChecklistModalOpen(false)}
        onSubmit={handleCreateChecklist}
        submitLabelAr="إضافة المتطلب"
        submitLabelEn="Add Requirement"
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            value={checklistForm.target_role}
            onChange={(e) => setChecklistForm({ ...checklistForm, target_role: e.target.value as "STUDENT" | "ADMISSION" | "STAFF" })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="STUDENT">{isAr ? "الطلاب (STUDENT)" : "STUDENT"}</option>
            <option value="ADMISSION">{isAr ? "طلبات القبول (ADMISSION)" : "ADMISSION"}</option>
            <option value="STAFF">{isAr ? "الموظفون (STAFF)" : "STAFF"}</option>
          </select>
          <select
            value={checklistForm.category}
            onChange={(e) => setChecklistForm({ ...checklistForm, category: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            {VAULT_CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>
                {isAr ? c.ar : c.en}
              </option>
            ))}
          </select>
          <input
            required
            value={checklistForm.title_en}
            onChange={(e) => setChecklistForm({ ...checklistForm, title_en: e.target.value })}
            placeholder="Title (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={checklistForm.title_ar}
            onChange={(e) => setChecklistForm({ ...checklistForm, title_ar: e.target.value })}
            placeholder="العنوان (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <label className="flex items-center gap-2 sm:col-span-2">
            <input
              type="checkbox"
              checked={checklistForm.is_mandatory}
              onChange={(e) => setChecklistForm({ ...checklistForm, is_mandatory: e.target.checked })}
            />
            <span>{isAr ? "وثيقة إلزامية (تُحتسب في نسبة الاكتمال)" : "Mandatory document (counted in completion %)"}</span>
          </label>
        </div>
      </CrudModal>
    </div>
  );
}
