"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface FinancialClearanceData {
  student_id: string;
  academic_no: string;
  student_name_ar: string;
  student_name_en: string;
  faculty_name_ar?: string | null;
  faculty_name_en?: string | null;
  specialization_name_ar?: string | null;
  specialization_name_en?: string | null;
  financial_clearance_ok: boolean;
  total_billed: number;
  total_paid: number;
  outstanding_balance: number;
  overdue_count: number;
  currency_code: string;
  status_label_ar: string;
  status_label_en: string;
}

interface StudentServiceReq {
  id: string;
  request_type: string;
  request_label_ar: string;
  request_label_en: string;
  semester_label?: string | null;
  financial_clearance_ok: boolean;
  status: string;
  decision_notes?: string | null;
  created_at?: string | null;
}

const REQUEST_OPTIONS: Array<{ value: string; ar: string; en: string }> = [
  { value: "ENROLLMENT_PROOF", ar: "إفادة قيد جامعية", en: "University Enrollment Proof" },
  { value: "EXAM_ENTRY_CARD", ar: "بطاقة دخول الامتحان", en: "Exam Entry Permit Card" },
  { value: "FINANCIAL_CLEARANCE", ar: "طلب إخلاء طرف مالي", en: "Financial Clearance" },
  { value: "FREEZE_SEMESTER", ar: "طلب وقف قيد", en: "Freeze Semester Registration" },
  { value: "POSTPONE_TERM", ar: "طلب تأجيل فصل دراسي", en: "Postpone Academic Term" },
  { value: "MAJOR_TRANSFER", ar: "طلب تحويل تخصص", en: "Major / Specialization Transfer" },
  { value: "GRADE_APPEAL", ar: "طلب تظلم درجات", en: "Grade Appeal / Review" },
];

export default function StudentAffairsPortalTab({ studentId }: { studentId?: string }) {
  const { locale, isAr } = useLocale();
  const [clearance, setClearance] = useState<FinancialClearanceData | null>(null);
  const [requests, setRequests] = useState<StudentServiceReq[]>([]);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [requestType, setRequestType] = useState("ENROLLMENT_PROOF");
  const [semesterLabel, setSemesterLabel] = useState("Fall Semester 2026-2027");
  const [reasonNotes, setReasonNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [downloadingKind, setDownloadingKind] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = studentId ? `?student_id=${encodeURIComponent(studentId)}` : "";
      const [cRes, rRes] = await Promise.all([
        clientApiFetch<FinancialClearanceData>(`/api/v1/higher-ed/student-affairs/clearance${qs}`, { locale }),
        clientApiFetch<StudentServiceReq[]>(`/api/v1/higher-ed/student-affairs/requests${qs}`, { locale }),
      ]);
      setClearance(cRes);
      setRequests(Array.isArray(rRes) ? rRes : []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load Student Affairs data.");
    } finally {
      setLoading(false);
    }
  }, [studentId, locale]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleSubmitRequest(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/higher-ed/student-affairs/requests", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_id: studentId || undefined,
          request_type: requestType,
          semester_label: semesterLabel.trim() || "Fall Semester 2026-2027",
          payload_json: reasonNotes.trim() ? { notes: reasonNotes.trim() } : {},
        }),
      });
      setReasonNotes("");
      setNotice(isAr ? "تم تقديم طلب الخدمة الطلابية بنجاح وإرساله لعمادة شؤون الطلاب." : "Student Affairs request submitted successfully.");
      await loadAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit request.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDownloadPdf(docKind: "ENROLLMENT_PROOF" | "EXAM_ENTRY_CARD") {
    setDownloadingKind(docKind);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams({ doc_kind: docKind, locale });
      if (studentId) qs.set("student_id", studentId);
      const res = await fetch(`/api/v1/higher-ed/student-affairs/exam-entry-permit-pdf?${qs.toString()}`, {
        credentials: "include",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        const msg =
          typeof err?.detail === "string"
            ? err.detail
            : (isAr ? err?.detail?.message_ar : err?.detail?.message_en) || `Download failed (${res.status})`;
        throw new Error(msg);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${docKind.toLowerCase()}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to download PDF.");
    } finally {
      setDownloadingKind(null);
    }
  }

  return (
    <div className="space-y-6">
      {notice && (
        <div className="rounded-xl border border-emerald-300 bg-emerald-50 p-3.5 text-xs font-bold text-emerald-800 dark:border-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-300 bg-rose-50 p-3.5 text-xs font-bold text-rose-800 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* Financial Clearance & Instant QR PDF Documents */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-base font-extrabold">
              {isAr ? "حالة إخلاء الطرف المالي (براءة الذمة)" : "Financial Clearance Status"}
            </h3>
            {clearance && (
              <span
                className={`rounded-full px-3 py-0.5 text-xs font-bold ${
                  clearance.financial_clearance_ok
                    ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                    : "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300"
                }`}
              >
                {clearance.financial_clearance_ok ? (isAr ? "مُخلى مالياً ✓" : "Cleared ✓") : isAr ? "موقوف مالياً" : "Balance Due"}
              </span>
            )}
          </div>
          {loading ? (
            <p className="mt-3 text-xs text-slate-500">{isAr ? "جارٍ التحقق من الرصيد..." : "Checking balance..."}</p>
          ) : clearance ? (
            <div className="mt-4 space-y-3">
              <p className="text-xs text-slate-600 dark:text-slate-300">
                {isAr ? clearance.status_label_ar : clearance.status_label_en}
              </p>
              <div className="grid grid-cols-3 gap-2 text-center text-xs">
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
                  <div className="text-slate-500">{isAr ? "إجمالي الرسوم" : "Billed"}</div>
                  <div className="mt-1 font-extrabold tabular-nums">
                    {clearance.total_billed.toLocaleString()} {clearance.currency_code}
                  </div>
                </div>
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
                  <div className="text-slate-500">{isAr ? "المدفوع" : "Paid"}</div>
                  <div className="mt-1 font-extrabold text-emerald-700 tabular-nums dark:text-emerald-300">
                    {clearance.total_paid.toLocaleString()} {clearance.currency_code}
                  </div>
                </div>
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
                  <div className="text-slate-500">{isAr ? "المتبقي" : "Balance"}</div>
                  <div className="mt-1 font-extrabold text-rose-700 tabular-nums dark:text-rose-300">
                    {clearance.outstanding_balance.toLocaleString()} {clearance.currency_code}
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 flex flex-col justify-between dark:border-white/10 dark:bg-slate-900">
          <div>
            <h3 className="text-base font-extrabold">
              {isAr ? "الوثائق الجامعية الفورية الموثقة بـ QR" : "Instant QR-Verified University PDFs"}
            </h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {isAr
                ? "حمّل إفادة القيد الجامعية أو بطاقة دخول الامتحان النهائي بختم الجامعة ورمز التحقق QR."
                : "Download your official Enrollment Proof or Exam Entry Permit stamped with QR verification."}
            </p>
          </div>
          <div className="mt-4 flex flex-wrap gap-2.5">
            <button
              type="button"
              disabled={downloadingKind !== null}
              onClick={() => handleDownloadPdf("ENROLLMENT_PROOF")}
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-xl px-4 py-2.5 text-xs font-bold text-white shadow-xs transition hover:opacity-90 disabled:opacity-50"
            >
              {downloadingKind === "ENROLLMENT_PROOF"
                ? isAr
                  ? "جارٍ التوليد..."
                  : "Generating..."
                : isAr
                  ? "تحميل إفادة قيد جامعية (PDF)"
                  : "Download Enrollment Proof (PDF)"}
            </button>
            <button
              type="button"
              disabled={downloadingKind !== null}
              onClick={() => handleDownloadPdf("EXAM_ENTRY_CARD")}
              className="rounded-xl border border-emerald-600 bg-emerald-600 px-4 py-2.5 text-xs font-bold text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-50"
            >
              {downloadingKind === "EXAM_ENTRY_CARD"
                ? isAr
                  ? "جارٍ التوليد..."
                  : "Generating..."
                : isAr
                  ? "تحميل بطاقة دخول الامتحان (PDF)"
                  : "Download Exam Entry Permit (PDF)"}
            </button>
          </div>
        </div>
      </div>

      {/* Submit New Student Affairs Request */}
      <form
        onSubmit={handleSubmitRequest}
        className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-white/10 dark:bg-slate-900"
      >
        <h3 className="text-base font-extrabold">
          {isAr ? "تقديم نموذج إلكتروني لشؤون الطلاب" : "Submit a Student Affairs Service Request"}
        </h3>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-bold mb-1">{isAr ? "نوع الخدمة / النموذج *" : "Request Type *"}</label>
            <select
              value={requestType}
              onChange={(e) => setRequestType(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            >
              {REQUEST_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {isAr ? opt.ar : opt.en}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-bold mb-1">{isAr ? "الفصل الدراسي" : "Academic Semester"}</label>
            <input
              value={semesterLabel}
              onChange={(e) => setSemesterLabel(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            />
          </div>
        </div>
        <div>
          <label className="block text-xs font-bold mb-1">{isAr ? "التفاصيل أو المبررات (اختياري)" : "Details / Justification (Optional)"}</label>
          <textarea
            rows={2}
            value={reasonNotes}
            onChange={(e) => setReasonNotes(e.target.value)}
            placeholder={isAr ? "اكتب تفاصيل الطلب أو سبب التأجيل / التظلم..." : "Enter request details or notes..."}
            className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
          />
        </div>
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={submitting}
            style={{ backgroundColor: "var(--brand-primary)" }}
            className="rounded-xl px-5 py-2 text-xs font-bold text-white transition hover:opacity-90 disabled:opacity-50"
          >
            {submitting ? (isAr ? "جارٍ الإرسال..." : "Submitting...") : isAr ? "إرسال الطلب" : "Submit Request"}
          </button>
        </div>
      </form>

      {/* Requests History Table */}
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
        <table className="min-w-full divide-y divide-slate-200 text-xs dark:divide-white/10">
          <thead className="bg-slate-50 dark:bg-slate-800/60">
            <tr>
              <th className="px-4 py-3 text-start font-bold">{isAr ? "الخدمة المطلوبة" : "Service Request"}</th>
              <th className="px-4 py-3 text-start font-bold">{isAr ? "الفصل الدراسي" : "Semester"}</th>
              <th className="px-4 py-3 text-start font-bold">{isAr ? "الحالة" : "Status"}</th>
              <th className="px-4 py-3 text-start font-bold">{isAr ? "ملاحظات شؤون الطلاب" : "Decision Notes"}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-white/5">
            {requests.map((r) => (
              <tr key={r.id}>
                <td className="px-4 py-3 font-bold">{isAr ? r.request_label_ar : r.request_label_en}</td>
                <td className="px-4 py-3">{r.semester_label || "—"}</td>
                <td className="px-4 py-3 font-bold">{r.status}</td>
                <td className="px-4 py-3 text-slate-600 dark:text-slate-300">{r.decision_notes || "—"}</td>
              </tr>
            ))}
            {!loading && requests.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-8 text-center text-slate-500">
                  {isAr ? "لم تقم بتقديم أي طلبات شؤون طلاب بعد." : "You have not submitted any Student Affairs requests yet."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
