"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { VAULT_CATEGORIES, type VaultDocumentRow } from "@/components/dashboard/DocumentVaultPanel";

interface PortalChecklistItem {
  checklist_id: string;
  category: string;
  title_en: string;
  title_ar: string;
  is_mandatory: boolean;
  status: "APPROVED" | "PENDING" | "REJECTED" | "MISSING";
  rejection_reason: string | null;
  latest_document_id: string | null;
  latest_filename: string | null;
}

interface PortalStudentChecklist {
  student_id: string;
  admission_no: string;
  full_name_en: string;
  full_name_ar: string;
  mandatory_total: number;
  mandatory_approved: number;
  mandatory_submitted: number;
  completion_pct: number;
  submitted_pct: number;
  items: PortalChecklistItem[];
}

interface BrandedDownloadGroup {
  student_id: string;
  admission_no: string;
  full_name_en: string;
  full_name_ar: string;
  actions: Array<{
    key: string;
    label_en: string;
    label_ar: string;
    url: string;
  }>;
}

interface PortalDocumentsPayload {
  students: Array<{ id: string; admission_no: string; full_name_en: string; full_name_ar: string }>;
  documents: VaultDocumentRow[];
  checklists: PortalStudentChecklist[];
  branded_downloads: BrandedDownloadGroup[];
}

function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function PortalDocumentsTab({
  activeChildId,
}: {
  activeChildId?: string;
}) {
  const { locale, isAr } = useLocale();
  const [payload, setPayload] = useState<PortalDocumentsPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Upload state
  const [dragging, setDragging] = useState(false);
  const [queuedFiles, setQueuedFiles] = useState<File[]>([]);
  const [category, setCategory] = useState("BIRTH_CERT");
  const [title, setTitle] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [replaceParentDocId, setReplaceParentDocId] = useState<string>("");
  const [uploading, setUploading] = useState(false);
  const [previewDoc, setPreviewDoc] = useState<VaultDocumentRow | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = activeChildId ? `?student_id=${encodeURIComponent(activeChildId)}` : "";
      const res = await clientApiFetch<PortalDocumentsPayload>(`/api/v1/portal/documents${qs}`, { locale });
      setPayload(res);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : "Failed to load portal documents.");
    } finally {
      setLoading(false);
    }
  }, [activeChildId, locale]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const effectiveStudentId = activeChildId || payload?.students?.[0]?.id || "";
  const activeChecklist =
    payload?.checklists?.find((c) => c.student_id === effectiveStudentId) || payload?.checklists?.[0] || null;
  const activeDownloads =
    payload?.branded_downloads?.find((b) => b.student_id === effectiveStudentId) ||
    payload?.branded_downloads?.[0] ||
    null;

  async function handlePortalUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!effectiveStudentId || queuedFiles.length === 0) return;
    setUploading(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const fd = new FormData();
      queuedFiles.slice(0, 10).forEach((f) => fd.append("files", f));
      fd.append("student_id", effectiveStudentId);
      fd.append("category", category);
      if (title.trim()) fd.append("title", title.trim());
      if (expiresAt) fd.append("expires_at", expiresAt);
      if (replaceParentDocId) fd.append("parent_doc_id", replaceParentDocId);

      const res = await clientApiFetch<{ uploaded_count: number }>("/api/v1/portal/documents/upload", {
        method: "POST",
        locale,
        body: fd,
      });
      setQueuedFiles([]);
      setTitle("");
      setExpiresAt("");
      setReplaceParentDocId("");
      setNotice(
        isAr
          ? `تم رفع ${res.uploaded_count} وثيقة بنجاح وأُرسلت لمراجعة إدارة المدرسة.`
          : `Uploaded ${res.uploaded_count} document(s) successfully for school verification.`,
      );
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Document upload failed.");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  if (loading) {
    return (
      <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
        {isAr ? "جاري تحميل الوثائق وقائمة المتطلبات..." : "Loading documents & required checklist..."}
      </div>
    );
  }

  return (
    <div className="space-y-6 text-xs">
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

      {/* 1. One-Click Tenant-Branded PDF Downloads */}
      {activeDownloads && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-extrabold">
                {isAr ? "الوثائق الرسمية المطبوعة بهوية المدرسة (PDF موثّق برمز QR)" : "Official School-Branded PDF Downloads (QR-Verified)"}
              </h2>
              <p className="text-[11px] text-slate-500">
                {isAr
                  ? "اضغط لتحميل بطاقة الطالب، الجدول الدراسي، كشف الدرجات، كشف الرسوم أو سندات الدفع مباشرة."
                  : "One-click official PDF downloads for ID Card, Class Timetable, Report Card, Tuition Statement & Payment Receipts."}
              </p>
            </div>
          </div>
          <div className="mt-4 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
            {activeDownloads.actions.map((act) => (
              <a
                key={act.key}
                href={`${act.url}?locale=${locale}`}
                target="_blank"
                rel="noreferrer"
                className="flex items-center justify-between rounded-xl border border-indigo-200 bg-indigo-50/50 px-3.5 py-2.5 font-bold text-indigo-900 transition hover:bg-indigo-100 dark:border-indigo-800/60 dark:bg-indigo-950/30 dark:text-indigo-200"
              >
                <span>{isAr ? act.label_ar : act.label_en}</span>
                <span className="ms-1 text-base">⬇</span>
              </a>
            ))}
          </div>
        </div>
      )}

      {/* 2. Required Documents Checklist + Completion Progress Bar */}
      {activeChecklist && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-extrabold">
                {isAr ? "قائمة الوثائق المطلوبة لملف الطالب" : "Required Student Documents Checklist"}
              </h2>
              <p className="text-[11px] text-slate-500">
                {isAr
                  ? `المعتمد: ${activeChecklist.mandatory_approved} من ${activeChecklist.mandatory_total} إلزامي (${activeChecklist.completion_pct}%)`
                  : `Verified: ${activeChecklist.mandatory_approved} of ${activeChecklist.mandatory_total} mandatory (${activeChecklist.completion_pct}%)`}
              </p>
            </div>
            <div className="w-48">
              <div className="flex justify-between text-[11px] font-bold">
                <span>{isAr ? "نسبة الاكتمال" : "Completion"}</span>
                <span className="font-mono">{activeChecklist.completion_pct}%</span>
              </div>
              <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                <div
                  className={`h-full rounded-full ${
                    activeChecklist.completion_pct >= 100
                      ? "bg-emerald-500"
                      : activeChecklist.completion_pct >= 50
                        ? "bg-amber-500"
                        : "bg-indigo-600"
                  }`}
                  style={{ width: `${Math.max(4, activeChecklist.completion_pct)}%` }}
                />
              </div>
            </div>
          </div>

          <div className="mt-4 grid gap-2.5 sm:grid-cols-2">
            {activeChecklist.items.map((item) => {
              const badgeCls =
                item.status === "APPROVED"
                  ? "bg-emerald-100 text-emerald-800 border-emerald-200"
                  : item.status === "PENDING"
                    ? "bg-amber-100 text-amber-800 border-amber-200"
                    : item.status === "REJECTED"
                      ? "bg-rose-100 text-rose-800 border-rose-200"
                      : "bg-slate-100 text-slate-700 border-slate-200";
              const statusTxt =
                item.status === "APPROVED"
                  ? isAr ? "معتمد ✓" : "Approved ✓"
                  : item.status === "PENDING"
                    ? isAr ? "قيد المراجعة" : "Pending Review"
                    : item.status === "REJECTED"
                      ? isAr ? "مرفوض — يرجى إعادة الرفع" : "Rejected — Re-upload"
                      : isAr ? "مطلوب رفعه" : "Missing";

              return (
                <div
                  key={item.checklist_id}
                  className="flex flex-col justify-between rounded-xl border p-3 dark:border-white/10"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="font-bold">
                        {isAr ? item.title_ar : item.title_en}
                        {item.is_mandatory && (
                          <span className="ms-1 text-rose-600">*</span>
                        )}
                      </div>
                      {item.latest_filename && (
                        <div className="font-mono text-[10px] text-slate-500">{item.latest_filename}</div>
                      )}
                    </div>
                    <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-bold ${badgeCls}`}>
                      {statusTxt}
                    </span>
                  </div>
                  {item.rejection_reason && (
                    <div className="mt-2 rounded-lg bg-rose-50 px-2.5 py-1.5 text-[11px] font-semibold text-rose-800">
                      {isAr ? "سبب الرفض:" : "Rejection reason:"} {item.rejection_reason}
                    </div>
                  )}
                  {(item.status === "MISSING" || item.status === "REJECTED") && (
                    <div className="mt-2 flex justify-end">
                      <button
                        type="button"
                        onClick={() => {
                          setCategory(item.category);
                          setTitle(isAr ? item.title_ar : item.title_en);
                          setReplaceParentDocId(item.status === "REJECTED" && item.latest_document_id ? item.latest_document_id : "");
                        }}
                        className="rounded-lg border border-indigo-200 px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-50"
                      >
                        {item.status === "REJECTED"
                          ? isAr ? "إعادة رفع نسخة مصححة" : "Upload Corrected Version"
                          : isAr ? "تحديد للرفع ↓" : "Select to Upload ↓"}
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* 3. Multi-File Drag & Drop Uploader */}
      {effectiveStudentId && (
        <form
          onSubmit={(e) => void handlePortalUpload(e)}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (e.dataTransfer.files?.length) {
              setQueuedFiles((prev) => [...prev, ...Array.from(e.dataTransfer.files)].slice(0, 10));
            }
          }}
          className={`rounded-2xl border-2 border-dashed p-5 transition ${
            dragging
              ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-950/30"
              : "border-slate-300 bg-white dark:border-white/15 dark:bg-slate-900"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-sm font-extrabold">
                {isAr ? "رفع الوثائق المطلوبة (اسحب وأفلت أو اختر ملفات)" : "Upload Required Documents (Drag & Drop or Browse)"}
              </div>
              <div className="text-[11px] text-slate-500">
                {isAr
                  ? "الصيغ المسموحة: PDF, JPG, PNG, WEBP, DOCX, XLSX, CSV (حتى 10 ملفات في المرة الواحدة)"
                  : "Allowed formats: PDF, JPG, PNG, WEBP, DOCX, XLSX, CSV (up to 10 files at once)"}
              </div>
            </div>
            <label className="cursor-pointer rounded-lg bg-indigo-600 px-3.5 py-2 font-bold text-white hover:bg-indigo-500">
              {isAr ? "اختر ملفات..." : "Choose Files..."}
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.docx,.xlsx,.csv,.jpg,.jpeg,.png,.webp"
                onChange={(e) => {
                  if (e.target.files?.length) {
                    setQueuedFiles((prev) => [...prev, ...Array.from(e.target.files!)].slice(0, 10));
                  }
                  e.target.value = "";
                }}
                className="hidden"
              />
            </label>
          </div>

          <div className="mt-3 grid gap-2 sm:grid-cols-3">
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              {VAULT_CATEGORIES.map((c) => (
                <option key={c.value} value={c.value}>
                  {isAr ? c.ar : c.en}
                </option>
              ))}
            </select>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder={isAr ? "عنوان الوثيقة (اختياري)" : "Document Title (Optional)"}
              className="rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <input
              type="date"
              value={expiresAt}
              onChange={(e) => setExpiresAt(e.target.value)}
              title={isAr ? "تاريخ الانتهاء (إن وجد)" : "Expiry Date (if applicable)"}
              className="rounded-lg border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
          </div>

          {queuedFiles.length > 0 && (
            <div className="mt-3 space-y-2 border-t pt-3 dark:border-white/10">
              <div className="flex flex-wrap gap-1.5">
                {queuedFiles.map((f, idx) => (
                  <span
                    key={`${f.name}-${idx}`}
                    className="inline-flex items-center gap-1.5 rounded-full border bg-slate-100 px-2.5 py-1 text-[11px] dark:border-white/10 dark:bg-slate-800"
                  >
                    <span className="max-w-[180px] truncate">{f.name}</span>
                    <span className="text-slate-400">({fmtSize(f.size)})</span>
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
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setQueuedFiles([])}
                  className="rounded-lg border px-3 py-1.5 font-semibold"
                >
                  {isAr ? "مسح" : "Clear"}
                </button>
                <button
                  type="submit"
                  disabled={uploading}
                  className="rounded-lg bg-emerald-600 px-4 py-1.5 font-bold text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  {uploading
                    ? isAr ? "جاري الرفع..." : "Uploading..."
                    : isAr ? `إرسال ${queuedFiles.length} ملف للمراجعة` : `Submit ${queuedFiles.length} File(s)`}
                </button>
              </div>
            </div>
          )}
        </form>
      )}

      {/* 4. Uploaded Documents Archive */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <h2 className="text-sm font-extrabold">
          {isAr ? `الوثائق المرفوعة (${payload?.documents?.length || 0})` : `Uploaded Documents (${payload?.documents?.length || 0})`}
        </h2>
        {!payload?.documents?.length ? (
          <div className="mt-4 rounded-xl border border-dashed p-6 text-center text-slate-500 dark:border-white/10">
            {isAr ? "لم يتم رفع أي وثائق لهذا الطالب بعد." : "No documents uploaded for this student yet."}
          </div>
        ) : (
          <div className="mt-3 space-y-2">
            {payload.documents.map((d) => {
              const badgeCls =
                d.approval_status === "APPROVED"
                  ? "bg-emerald-100 text-emerald-800 border-emerald-200"
                  : d.approval_status === "REJECTED"
                    ? "bg-rose-100 text-rose-800 border-rose-200"
                    : "bg-amber-100 text-amber-800 border-amber-200";
              const stLabel =
                d.approval_status === "APPROVED"
                  ? isAr ? "معتمد" : "Approved"
                  : d.approval_status === "REJECTED"
                    ? isAr ? "مرفوض" : "Rejected"
                    : isAr ? "بانتظار المراجعة" : "Pending";
              return (
                <div
                  key={d.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3 dark:border-white/10"
                >
                  <div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-bold">{d.title}</span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] dark:bg-slate-800">
                        v{d.version_no}
                      </span>
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${badgeCls}`}>
                        {stLabel}
                      </span>
                    </div>
                    <div className="mt-0.5 font-mono text-[10px] text-slate-500">
                      {d.original_filename} · {fmtSize(d.size_bytes)}
                    </div>
                    {d.rejection_reason && (
                      <div className="mt-1 text-[11px] font-semibold text-rose-700">
                        {isAr ? "سبب الرفض:" : "Reason:"} {d.rejection_reason}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setPreviewDoc(d)}
                      className="rounded-lg border px-2.5 py-1 font-semibold hover:bg-slate-50 dark:border-white/10"
                    >
                      {isAr ? "معاينة" : "Preview"}
                    </button>
                    <a
                      href={`${d.file_url}?download=true`}
                      className="rounded-lg bg-slate-900 px-2.5 py-1 font-semibold text-white hover:opacity-90 dark:bg-indigo-600"
                    >
                      {isAr ? "تحميل" : "Download"}
                    </a>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Inline Preview Modal */}
      {previewDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4">
          <div className="flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border bg-white shadow-2xl dark:border-white/10 dark:bg-slate-900">
            <div className="flex items-center justify-between border-b px-4 py-3 dark:border-white/10">
              <span className="truncate font-bold">{previewDoc.title}</span>
              <button
                type="button"
                onClick={() => setPreviewDoc(null)}
                className="rounded-lg border px-3 py-1 font-semibold"
              >
                {isAr ? "إغلاق" : "Close"}
              </button>
            </div>
            <div className="flex-1 overflow-auto bg-slate-100 p-4 dark:bg-slate-950">
              {previewDoc.mime_type === "application/pdf" ? (
                <iframe src={previewDoc.file_url} title={previewDoc.title} className="h-[64vh] w-full rounded bg-white" />
              ) : previewDoc.mime_type.startsWith("image/") ? (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img src={previewDoc.file_url} alt={previewDoc.title} className="mx-auto max-h-[64vh] rounded object-contain" />
              ) : (
                <div className="p-8 text-center">
                  <a href={`${previewDoc.file_url}?download=true`} className="rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white">
                    {isAr ? "تحميل الملف" : "Download File"}
                  </a>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
