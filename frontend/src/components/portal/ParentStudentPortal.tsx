"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextPersistentTopbar } from "@/components/shared/PhaseE2ToolbarAndModals";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import { createStudentOnlineCheckoutApi, upsertStaffPayoutMethodApi } from "@/lib/phaseE10CommercialApi";
import PortalDocumentsTab from "@/components/portal/PortalDocumentsTab";
import BookDocumentPreviewModal, {
  type PreviewableDocument,
} from "@/components/shared/BookDocumentPreviewModal";

interface PortalStudyResource extends PreviewableDocument {
  source_kind?: string;
  size_bytes?: number;
  subject_code?: string | null;
  subject_en?: string | null;
  subject_ar?: string | null;
  subject_color_hex?: string | null;
  curriculum_en?: string | null;
  curriculum_ar?: string | null;
}

interface PortalTimetableSlot {
  id?: string;
  day_of_week: number;
  period_number?: number;
  start_time: string;
  end_time: string;
  room_code?: string | null;
  room_name: string | null;
  slot_type?: string;
  subject_code?: string | null;
  subject_en: string | null;
  subject_ar: string | null;
  subject_color_hex?: string | null;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
  substitute_teacher_name_en?: string | null;
  substitute_teacher_name_ar?: string | null;
  section_name_en?: string | null;
  section_name_ar?: string | null;
  is_substitute?: boolean;
}

interface PortalChild {
  id: string;
  admission_no: string;
  campus_id: string;
  name_en: string;
  name_ar: string;
  grade_en: string;
  grade_ar: string;
  section_name: string;
  campus_name_en: string;
  campus_name_ar: string;
  current_term_id: string | null;
  attendance_rate: number;
  gpa_pct: number | null;
  recent_attendance: Array<{ date: string; status: string; note: string }>;
  grades: Array<{
    exam_en: string;
    exam_ar: string;
    marks_obtained: number | null;
    max_marks: number | null;
    grade_letter: string | null;
  }>;
  invoices: Array<{
    id: string;
    invoice_no: string;
    status: string;
    total_amount: number;
    paid_amount: number;
    currency_code: string;
    due_date: string | null;
  }>;
  wallet: { balance: number; daily_spend_limit: number | null; is_frozen: boolean } | null;
  health: { blood_type: string | null; allergies: string | null; chronic_conditions: string | null } | null;
  timetable: PortalTimetableSlot[];
  study_resources?: PortalStudyResource[];
}

interface PortalOverviewData {
  tenant_slug: string;
  currency_code: string;
  user: {
    user_id: string;
    email: string;
    full_name_en: string;
    full_name_ar: string;
    roles: string[];
  };
  children: PortalChild[];
  teacher_profile: {
    id: string;
    employee_no: string;
    full_name_en: string;
    full_name_ar: string;
    job_title_en: string;
    job_title_ar: string;
    department_en: string;
    department_ar: string;
    basic_salary: number;
    currency_code: string;
    payslips: Array<{
      id: string;
      month_year: string;
      run_status: string;
      gross_salary: number;
      deductions: number;
      net_salary: number;
    }>;
    payout_method: {
      payout_type: string;
      bank_name: string | null;
      account_holder_name: string | null;
      iban_or_account: string | null;
      wallet_provider: string | null;
      wallet_phone: string | null;
      currency_code: string;
    } | null;
    timetable?: PortalTimetableSlot[];
    study_resources?: PortalStudyResource[];
  } | null;
  payment_gateways: Array<{
    provider: string;
    adapter_type: string;
    display_name_en: string;
    display_name_ar: string;
    supported_currencies: string[];
  }>;
  courses: Array<{
    id: string;
    code: string;
    title_en: string;
    title_ar: string;
    description_en: string | null;
    description_ar: string | null;
    status: string;
  }>;
  live_sessions: Array<{
    id: string;
    title_en: string;
    title_ar: string;
    provider: string;
    meeting_url: string | null;
    scheduled_start: string;
    status: string;
  }>;
}

interface ChatThreadRow {
  id: string;
  subject?: string;
  title?: string;
  created_at?: string;
}

interface ChatMessageRow {
  id: string;
  body: string;
  sender_name?: string;
  created_at?: string;
}

export default function ParentStudentPortal() {
  const { locale, dir, isAr, brand } = useLocale();
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [data, setData] = useState<PortalOverviewData | null>(null);
  const [activeChildId, setActiveChildId] = useState<string>("");
  const [portalTab, setPortalTab] = useState<
    "overview" | "timetable" | "textbooks" | "grades" | "fees" | "documents" | "lms" | "teacher" | "messages"
  >("overview");
  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);

  // Bank transfer receipt form
  const [selectedInvoiceId, setSelectedInvoiceId] = useState("");
  const [selectedInstallmentId, setSelectedInstallmentId] = useState("");
  const [bankRef, setBankRef] = useState("");
  const [transferAmount, setTransferAmount] = useState("");
  const [selectedGateway, setSelectedGateway] = useState("");
  const [proofFile, setProofFile] = useState<File | null>(null);
  const [portalSchedule, setPortalSchedule] = useState<{
    currency_code: string;
    total_invoiced: number;
    total_paid: number;
    total_credited: number;
    advance_credit_balance: number;
    closing_ar_balance: number;
    itemized_lines: Array<{
      id: string;
      invoice_no: string;
      fee_category: string;
      description_en: string;
      description_ar: string;
      line_total: number;
      currency_code: string;
    }>;
    installments: Array<{
      id: string;
      invoice_id: string;
      invoice_no: string;
      currency_code: string;
      installment_no: number;
      label_en: string;
      label_ar: string;
      due_date: string;
      amount: number;
      paid_amount: number;
      remaining_amount: number;
      status: string;
    }>;
  } | null>(null);

  // Teacher payout form
  const [payoutMethod, setPayoutMethod] = useState<"BANK_TRANSFER_WPS" | "MOBILE_WALLET" | "CASH">("BANK_TRANSFER_WPS");
  const [holderName, setHolderName] = useState("");
  const [bankName, setBankName] = useState("");
  const [iban, setIban] = useState("");

  // Messages
  const [threads, setThreads] = useState<ChatThreadRow[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string>("");
  const [messages, setMessages] = useState<ChatMessageRow[]>([]);
  const [newMessage, setNewMessage] = useState("");

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<PortalOverviewData>("/api/v1/portal/me/overview", { locale });
      setData(res);
      if (res.children.length > 0) {
        const first = res.children[0];
        setActiveChildId((prev) => prev || first.id);
        const unpaid = first.invoices.find((i) => i.status !== "PAID");
        if (unpaid) {
          setSelectedInvoiceId(unpaid.id);
          setTransferAmount(String(Math.max(0, unpaid.total_amount - unpaid.paid_amount)));
        }
      }
      if (res.payment_gateways.length > 0) {
        setSelectedGateway((prev) => prev || res.payment_gateways[0].provider);
      }
      if (res.teacher_profile) {
        setHolderName(res.teacher_profile.payout_method?.account_holder_name || res.teacher_profile.full_name_en);
        setBankName(res.teacher_profile.payout_method?.bank_name || "");
        setIban(res.teacher_profile.payout_method?.iban_or_account || "");
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load portal data.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    if (portalTab !== "messages") return;
    clientApiFetch<ChatThreadRow[]>("/api/v1/communications/chat/threads", { locale })
      .then((rows) => {
        const list = Array.isArray(rows) ? rows : [];
        setThreads(list);
        if (list[0]?.id && !activeThreadId) setActiveThreadId(list[0].id);
      })
      .catch(() => setThreads([]));
  }, [portalTab, locale, activeThreadId]);

  useEffect(() => {
    if (!activeThreadId || portalTab !== "messages") return;
    clientApiFetch<ChatMessageRow[]>(`/api/v1/communications/chat/threads/${activeThreadId}/messages`, { locale })
      .then((rows) => setMessages(Array.isArray(rows) ? rows : []))
      .catch(() => setMessages([]));
  }, [activeThreadId, portalTab, locale]);

  const activeChild = data?.children.find((c) => c.id === activeChildId) || data?.children[0] || null;
  const isStaff = Boolean(data?.user.roles?.some((r) => !["PARENT", "STUDENT"].includes(r)));

  const loadPortalSchedule = useCallback(async () => {
    if (!activeChild?.id || portalTab !== "fees") return;
    try {
      const res = await clientApiFetch<typeof portalSchedule>(
        `/api/v1/finance/tuition/portal/students/${activeChild.id}/schedule`,
        { locale },
      );
      setPortalSchedule(res);
    } catch {
      setPortalSchedule(null);
    }
  }, [activeChild?.id, portalTab, locale]);

  useEffect(() => {
    loadPortalSchedule();
  }, [loadPortalSchedule]);

  async function handleUploadBankReceipt(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedInvoiceId || !bankRef.trim() || !transferAmount) return;
    setNotice(null);
    setErrorMsg(null);
    try {
      const idempotencyKey =
        typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
      const receipt = await clientApiFetch<{ receipt_id?: string; id?: string }>(
        "/api/v1/finance/tuition/portal/bank-transfer",
        {
          method: "POST",
          locale,
          headers: { "Idempotency-Key": idempotencyKey },
          body: JSON.stringify({
            invoice_id: selectedInvoiceId,
            installment_id: selectedInstallmentId || null,
            amount: Number(transferAmount),
            external_reference: bankRef.trim(),
            currency_code: activeChild?.invoices.find((i) => i.id === selectedInvoiceId)?.currency_code || data?.currency_code || "USD",
          }),
        },
      );
      const rid = receipt.receipt_id || receipt.id;
      if (proofFile && rid) {
        const fd = new FormData();
        fd.append("file", proofFile);
        await clientApiFetch(`/api/v1/finance/receipts/${rid}/proof`, {
          method: "POST",
          locale,
          body: fd,
        });
      }
      setBankRef("");
      setProofFile(null);
      setNotice(isAr ? "تم إرسال إيصال التحويل البنكي للمراجعة بنجاح." : "Bank transfer receipt submitted for verification.");
      await loadOverview();
      await loadPortalSchedule();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit bank transfer.");
    }
  }

  async function handleOnlineCheckout(ikey: string) {
    if (!activeChild || !selectedInvoiceId || !selectedGateway) return;
    setNotice(null);
    setErrorMsg(null);
    const inv = activeChild.invoices.find((i) => i.id === selectedInvoiceId);
    if (!inv) return;
    const entered = Number(transferAmount);
    const due = entered > 0 ? entered : Math.max(0, inv.total_amount - inv.paid_amount);
    try {
      const res = await createStudentOnlineCheckoutApi(
        {
          provider: selectedGateway,
          payment_purpose: "TUITION_INVOICE",
          amount: due,
          currency_code: inv.currency_code,
          student_id: activeChild.id,
          invoice_id: inv.id,
          campus_id: activeChild.campus_id,
          return_url: window.location.href,
        },
        ikey,
        locale,
      );
      const checkoutUrl = typeof res.checkout_url === "string" ? res.checkout_url : "";
      if (checkoutUrl && /^https?:\/\//i.test(checkoutUrl)) {
        window.location.assign(checkoutUrl);
        return;
      }
      setNotice(
        isAr
          ? `تم إنشاء معاملة الدفع الإلكتروني (${res.status || "PENDING"}).`
          : `Online checkout initiated (${res.status || "PENDING"}).`,
      );
      await loadOverview();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Online checkout failed.");
    }
  }

  async function handleSavePayout(ikey: string) {
    if (!data?.teacher_profile) return;
    setNotice(null);
    setErrorMsg(null);
    try {
      await upsertStaffPayoutMethodApi(
        data.teacher_profile.id,
        {
          payout_method: payoutMethod,
          account_holder_name: holderName.trim(),
          currency_code: data.teacher_profile.currency_code || "USD",
          bank_name: bankName.trim() || undefined,
          iban: iban.trim() || undefined,
        },
        ikey,
        locale,
      );
      setNotice(isAr ? "تم حفظ طريقة استلام الراتب بنجاح." : "Payout method saved.");
      await loadOverview();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save payout method.");
    }
  }

  async function handleSendMessage(e: React.FormEvent) {
    e.preventDefault();
    if (!activeThreadId || !newMessage.trim()) return;
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/communications/chat/threads/${activeThreadId}/messages`, {
        method: "POST",
        locale,
        body: JSON.stringify({ body: newMessage.trim() }),
      });
      setNewMessage("");
      const updated = await clientApiFetch<ChatMessageRow[]>(
        `/api/v1/communications/chat/threads/${activeThreadId}/messages`,
        { locale },
      );
      setMessages(Array.isArray(updated) ? updated : []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to send message.");
    }
  }

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <NextPersistentTopbar
        titleAr={`${brand.brand_name_ar} — بوابة الأسرة والطالب والمعلم`}
        titleEn={`${brand.brand_name_en} — Family, Student & Teacher Portal`}
        hideTenantSelectors
        rightSlot={
          isStaff ? (
            <Link
              href="/dashboard"
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-white/10"
            >
              {isAr ? "لوحة الإدارة" : "Admin Dashboard"}
            </Link>
          ) : undefined
        }
      />

      <main className="mx-auto max-w-6xl space-y-6 p-6">
        {notice && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
            {notice}
          </div>
        )}
        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
            {errorMsg}
          </div>
        )}

        {loading ? (
          <div className="rounded-xl border bg-white p-10 text-center text-xs text-slate-500">
            {isAr ? "جاري تحميل بيانات البوابة من قاعدة البيانات..." : "Loading live portal data..."}
          </div>
        ) : (
          <>
            {/* Child Selector (for Parents with multiple children) */}
            {data && data.children.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="flex flex-wrap items-center gap-2">
                  {data.children.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => setActiveChildId(c.id)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-bold ${
                        activeChild?.id === c.id
                          ? "bg-indigo-600 text-white"
                          : "border border-slate-200 text-slate-700 dark:border-white/10 dark:text-slate-300"
                      }`}
                    >
                      {isAr ? c.name_ar : c.name_en} ({c.admission_no})
                    </button>
                  ))}
                </div>
                {activeChild && activeChild.current_term_id && (
                  <a
                    href={`/api/v1/academics/students/${activeChild.id}/report-card?term_id=${activeChild.current_term_id}&lang=${locale}`}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90"
                  >
                    {isAr ? "تحميل كشف الدرجات PDF" : "Download Report Card"}
                  </a>
                )}
              </div>
            )}

            {/* Portal Navigation Tabs */}
            <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
              {(
                [
                  ["overview", "Overview & Attendance", "الملخص والحضور"],
                  ["timetable", "Timetable", "الجدول الدراسي"],
                  ["textbooks", "Textbooks & Resources", "الكتب والمصادر"],
                  ["grades", "Grades & Exams", "الدرجات والاختبارات"],
                  ["fees", "Fees & Receipts", "الرسوم والإيصالات"],
                  ["documents", "My Documents & Downloads", "الوثائق والملفات"],
                  ["lms", "LMS & Live Classes", "الدروس والفصول المباشرة"],
                  ...(data?.teacher_profile ? ([["teacher", "Teacher Payslips & Payout", "رواتب المعلم"]] as const) : []),
                  ["messages", "Messages", "المحادثات والتنبيهات"],
                ] as const
              ).map(([id, en, ar]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setPortalTab(id as typeof portalTab)}
                  className={`rounded-lg px-3.5 py-2 text-xs font-bold ${
                    portalTab === id
                      ? "bg-indigo-600 text-white"
                      : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
                  }`}
                >
                  {isAr ? ar : en}
                </button>
              ))}
            </div>

            {portalTab === "overview" && (
              activeChild ? (
                <div className="space-y-6">
                  <div className="grid gap-4 sm:grid-cols-4">
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">{isAr ? "نسبة الحضور" : "Attendance Rate"}</div>
                      <div className="mt-1 text-2xl font-extrabold">{activeChild.attendance_rate}%</div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">{isAr ? "المعدل الأكاديمي" : "Academic Average"}</div>
                      <div className="mt-1 text-2xl font-extrabold">
                        {activeChild.gpa_pct !== null ? `${activeChild.gpa_pct}%` : "—"}
                      </div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">{isAr ? "رصيد محفظة المقصف" : "Canteen Wallet"}</div>
                      <div className="mt-1 text-2xl font-extrabold">
                        {activeChild.wallet ? `${activeChild.wallet.balance.toLocaleString()} ${data?.currency_code}` : "—"}
                      </div>
                    </div>
                    <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">{isAr ? "الصف والشعبة" : "Grade & Section"}</div>
                      <div className="mt-1 text-sm font-bold">
                        {(isAr ? activeChild.grade_ar : activeChild.grade_en) || "—"} {activeChild.section_name}
                      </div>
                    </div>
                  </div>

                  <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">{isAr ? "سجل الحضور الأخير" : "Recent Attendance"}</h2>
                    {activeChild.recent_attendance.length === 0 ? (
                      <div className="mt-3 text-xs text-slate-500">
                        {isAr ? "لا توجد سجلات حضور مسجلة بعد." : "No attendance records logged yet."}
                      </div>
                    ) : (
                      <div className="mt-3 divide-y text-xs">
                        {activeChild.recent_attendance.map((a, idx) => (
                          <div key={idx} className="flex items-center justify-between py-2">
                            <span className="font-mono">{a.date}</span>
                            <span className="font-bold">{a.status}</span>
                            <span className="text-slate-500">{a.note || "—"}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <div className="rounded-xl border border-dashed bg-white p-10 text-center text-sm text-slate-500 dark:border-white/10 dark:bg-slate-900">
                  {isAr
                    ? "لا يوجد طلاب مرتبطون بهذا الحساب حالياً. تواصل مع إدارة المدرسة لربط ملف الطالب."
                    : "No students are linked to this account yet. Contact school administration to link a student profile."}
                </div>
              )
            )}

            {portalTab === "timetable" && (() => {
              const ttSlots = activeChild?.timetable?.length
                ? activeChild.timetable
                : data?.teacher_profile?.timetable || [];
              const dayLabels = [
                { day: 0, en: "Sunday", ar: "الأحد" },
                { day: 1, en: "Monday", ar: "الإثنين" },
                { day: 2, en: "Tuesday", ar: "الثلاثاء" },
                { day: 3, en: "Wednesday", ar: "الأربعاء" },
                { day: 4, en: "Thursday", ar: "الخميس" },
                { day: 5, en: "Friday", ar: "الجمعة" },
                { day: 6, en: "Saturday", ar: "السبت" },
              ];
              const extraDays = new Set(ttSlots.map((s) => s.day_of_week));
              const visDays = dayLabels.filter((d) => d.day <= 4 || extraDays.has(d.day));
              const bands = Array.from(
                new Set(ttSlots.map((s) => `${s.start_time.slice(0, 5)}-${s.end_time.slice(0, 5)}`)),
              ).sort();

              return (
                <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-sm font-bold">{isAr ? "الجدول الدراسي الأسبوعي المباشر" : "Live Weekly Timetable"}</h2>
                      <p className="text-[11px] text-slate-500">
                        {activeChild
                          ? `${isAr ? activeChild.grade_ar : activeChild.grade_en} — ${activeChild.section_name}`
                          : data?.teacher_profile
                            ? isAr
                              ? `جدول المعلم: ${data.teacher_profile.full_name_ar}`
                              : `Teacher Schedule: ${data.teacher_profile.full_name_en}`
                            : ""}
                      </p>
                    </div>
                    {activeChild && (
                      <a
                        href={`/api/v1/portal/documents/pdf/${activeChild.id}/timetable?lang=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-500"
                      >
                        🖨️ {isAr ? "طباعة الجدول PDF" : "Print Timetable PDF"}
                      </a>
                    )}
                  </div>

                  {ttSlots.length === 0 ? (
                    <div className="py-6 text-center text-xs text-slate-500">
                      {isAr ? "لم يتم نشر جدول دراسي للشعبة بعد." : "No timetable slots published yet."}
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[680px] border-collapse text-xs">
                        <thead>
                          <tr className="border-b bg-slate-50 dark:border-white/10 dark:bg-slate-800">
                            <th className="border-e px-3 py-2 text-start font-bold dark:border-white/10">
                              {isAr ? "اليوم" : "Day"}
                            </th>
                            {bands.map((b, idx) => (
                              <th key={b} className="border-e px-2 py-2 text-center dark:border-white/10">
                                <div className="font-bold">P{idx + 1}</div>
                                <div className="font-mono text-[10px] text-slate-400">{b}</div>
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y dark:divide-white/10">
                          {visDays.map((d) => (
                            <tr key={d.day}>
                              <td className="border-e bg-slate-50/60 px-3 py-2.5 font-bold dark:border-white/10 dark:bg-slate-800/40">
                                {isAr ? d.ar : d.en}
                              </td>
                              {bands.map((b) => {
                                const matches = ttSlots.filter(
                                  (s) => s.day_of_week === d.day && `${s.start_time.slice(0, 5)}-${s.end_time.slice(0, 5)}` === b,
                                );
                                return (
                                  <td key={b} className="border-e p-1.5 align-top dark:border-white/10">
                                    {matches.length === 0 ? (
                                      <div className="py-3 text-center text-slate-300">—</div>
                                    ) : (
                                      <div className="space-y-1">
                                        {matches.map((slot, i) => (
                                          <div
                                            key={slot.id || i}
                                            style={{ borderInlineStartColor: slot.subject_color_hex || "#4F46E5" }}
                                            className="rounded-lg border border-s-4 bg-slate-50 p-2 dark:border-white/10 dark:bg-slate-800/70"
                                          >
                                            <div className="font-bold">
                                              {slot.slot_type === "BREAK"
                                                ? isAr
                                                  ? "استراحة"
                                                  : "Break"
                                                : isAr
                                                  ? slot.subject_ar || slot.subject_en
                                                  : slot.subject_en || slot.subject_ar}
                                            </div>
                                            {(slot.teacher_name_en || slot.section_name_en) && (
                                              <div className="text-[10px] text-slate-500">
                                                {slot.section_name_en
                                                  ? isAr
                                                    ? slot.section_name_ar
                                                    : slot.section_name_en
                                                  : isAr
                                                    ? slot.substitute_teacher_name_ar || slot.teacher_name_ar
                                                    : slot.substitute_teacher_name_en || slot.teacher_name_en}
                                              </div>
                                            )}
                                            <div className="mt-1 flex flex-wrap gap-1 text-[10px]">
                                              {(slot.room_name || slot.room_code) && (
                                                <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono font-semibold text-indigo-700">
                                                  {slot.room_name || slot.room_code}
                                                </span>
                                              )}
                                              {(slot.substitute_teacher_name_en || slot.is_substitute) && (
                                                <span className="rounded bg-amber-100 px-1.5 py-0.5 font-bold text-amber-800">
                                                  {isAr ? "احتياط" : "Sub"}
                                                </span>
                                              )}
                                            </div>
                                          </div>
                                        ))}
                                      </div>
                                    )}
                                  </td>
                                );
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              );
            })()}

            {portalTab === "textbooks" && (() => {
              const resList = activeChild?.study_resources?.length
                ? activeChild.study_resources
                : data?.teacher_profile?.study_resources || [];
              return (
                <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <div>
                    <h2 className="text-sm font-bold">
                      {isAr ? "الكتب المدرسية ومصادر المواد الدراسية" : "Assigned Textbooks & Subject Resources"}
                    </h2>
                    <p className="text-[11px] text-slate-500">
                      {isAr
                        ? "اضغط على «قراءة الكتاب» لمعاينة الكتب والمذكرات مباشرة داخل المتصفح."
                        : "Click Read / Preview to open assigned textbooks and syllabi inline in the reader."}
                    </p>
                  </div>
                  {resList.length === 0 ? (
                    <div className="py-8 text-center text-xs text-slate-500">
                      {isAr ? "لا توجد كتب أو مصادر منشورة لهذا الصف حالياً." : "No textbooks or subject resources published yet."}
                    </div>
                  ) : (
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
                      {resList.map((r) => (
                        <div
                          key={r.id}
                          className="flex flex-col justify-between rounded-xl border p-3.5 shadow-xs dark:border-white/10"
                        >
                          <div className="flex items-start gap-3">
                            {r.cover_image_url ? (
                              /* eslint-disable-next-line @next/next/no-img-element */
                              <img
                                src={r.cover_image_url}
                                alt={r.title_en}
                                className="h-14 w-11 shrink-0 rounded-lg object-cover ring-1 ring-slate-200"
                              />
                            ) : (
                              <div
                                className="flex h-14 w-11 shrink-0 items-center justify-center rounded-lg text-lg text-white"
                                style={{ backgroundColor: r.subject_color_hex || "#4F46E5" }}
                              >
                                📖
                              </div>
                            )}
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1">
                                <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-indigo-700">
                                  {r.resource_type}
                                </span>
                                {r.subject_en && (
                                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                    {isAr ? r.subject_ar || r.subject_en : r.subject_en}
                                  </span>
                                )}
                              </div>
                              <div className="mt-1 truncate font-extrabold">
                                {isAr ? r.title_ar : r.title_en}
                              </div>
                              <div className="mt-0.5 text-[10px] text-slate-400">
                                {r.page_count ? `${r.page_count} ${isAr ? "صفحة" : "pages"}` : r.original_filename || "Resource"}
                              </div>
                            </div>
                          </div>
                          <div className="mt-3 flex items-center justify-between border-t pt-2.5 dark:border-white/10">
                            <button
                              type="button"
                              onClick={() => setPreviewDoc(r)}
                              className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500"
                            >
                              📖 {isAr ? "قراءة ومعاينة" : "Read / Preview"}
                            </button>
                            {!r.is_downloadable && (
                              <span className="text-[10px] font-semibold text-amber-600">
                                {isAr ? "قراءة فقط" : "Read-Only"}
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })()}

            {portalTab === "grades" && (
              <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                <h2 className="text-sm font-bold">{isAr ? "نتائج الاختبارات والدرجات" : "Exam Results & Grades"}</h2>
                {!activeChild || activeChild.grades.length === 0 ? (
                  <div className="mt-4 text-xs text-slate-500">
                    {isAr ? "لا توجد درجات منشورة بعد." : "No exam results published yet."}
                  </div>
                ) : (
                  <div className="mt-4 divide-y text-xs">
                    {activeChild.grades.map((g, i) => (
                      <div key={i} className="flex items-center justify-between py-2.5">
                        <span className="font-semibold">{isAr ? g.exam_ar : g.exam_en}</span>
                        <span className="font-mono font-bold">
                          {g.marks_obtained ?? "—"} / {g.max_marks ?? "—"} {g.grade_letter ? `(${g.grade_letter})` : ""}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {portalTab === "fees" && (
              <div className="space-y-6">
                {/* Summary + Statement Exports */}
                {activeChild && (
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                    <div className="flex flex-wrap gap-6 text-xs">
                      <div>
                        <div className="text-slate-500">{isAr ? "إجمالي الرسوم" : "Total Billed"}</div>
                        <div className="font-mono text-sm font-bold">
                          {(portalSchedule?.total_invoiced ?? 0).toFixed(2)} {portalSchedule?.currency_code || data?.currency_code || "USD"}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-500">{isAr ? "المدفوع" : "Paid"}</div>
                        <div className="font-mono text-sm font-bold text-emerald-700">
                          {(portalSchedule?.total_paid ?? 0).toFixed(2)}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-500">{isAr ? "المتبقي المستحق" : "Balance Due"}</div>
                        <div className="font-mono text-sm font-bold text-indigo-600">
                          {(portalSchedule?.closing_ar_balance ?? 0).toFixed(2)}
                        </div>
                      </div>
                      {(portalSchedule?.advance_credit_balance ?? 0) > 0 && (
                        <div>
                          <div className="text-slate-500">{isAr ? "رصيد دائن مقدم" : "Advance Credit"}</div>
                          <div className="font-mono text-sm font-bold text-emerald-600">
                            {portalSchedule?.advance_credit_balance.toFixed(2)}
                          </div>
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-2 text-xs">
                      <a
                        href={`/api/v1/finance/tuition/students/${activeChild.id}/statement/export?format=pdf&lang=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 font-semibold text-indigo-700 hover:bg-indigo-100"
                      >
                        {isAr ? "تحميل كشف الحساب (PDF)" : "Statement (PDF)"}
                      </a>
                      <a
                        href={`/api/v1/finance/tuition/students/${activeChild.id}/statement/export?format=csv&lang=${locale}`}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg border px-3 py-1.5 font-semibold hover:bg-slate-50"
                      >
                        {isAr ? "كشف الحساب (CSV)" : "Statement (CSV)"}
                      </a>
                    </div>
                  </div>
                )}

                {/* Multi-Part Installment Schedule */}
                {portalSchedule && portalSchedule.installments.length > 0 && (
                  <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">
                      {isAr ? "جدول الأقساط الدراسية متعددة الدفعات" : "Multi-Part Installment Schedule"}
                    </h2>
                    <div className="mt-3 overflow-x-auto text-xs">
                      <table className="w-full text-start">
                        <thead className="border-b bg-slate-50 dark:bg-slate-800">
                          <tr>
                            <th className="px-2.5 py-2">#</th>
                            <th className="px-2.5 py-2">{isAr ? "القسط" : "Installment"}</th>
                            <th className="px-2.5 py-2">{isAr ? "الاستحقاق" : "Due Date"}</th>
                            <th className="px-2.5 py-2">{isAr ? "المبلغ" : "Amount"}</th>
                            <th className="px-2.5 py-2">{isAr ? "المدفوع" : "Paid"}</th>
                            <th className="px-2.5 py-2">{isAr ? "المتبقي" : "Due"}</th>
                            <th className="px-2.5 py-2">{isAr ? "الحالة" : "Status"}</th>
                            <th className="px-2.5 py-2">{isAr ? "إجراء" : "Action"}</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y dark:divide-white/5">
                          {portalSchedule.installments.map((inst) => (
                            <tr key={inst.id}>
                              <td className="px-2.5 py-2 font-mono">{inst.installment_no}</td>
                              <td className="px-2.5 py-2 font-semibold">{isAr ? inst.label_ar : inst.label_en}</td>
                              <td className="px-2.5 py-2 font-mono">{inst.due_date}</td>
                              <td className="px-2.5 py-2 font-mono">{inst.amount.toFixed(2)} {inst.currency_code}</td>
                              <td className="px-2.5 py-2 font-mono text-emerald-700">{inst.paid_amount.toFixed(2)}</td>
                              <td className="px-2.5 py-2 font-mono font-bold">{inst.remaining_amount.toFixed(2)}</td>
                              <td className="px-2.5 py-2">
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                    inst.status === "PAID"
                                      ? "bg-emerald-100 text-emerald-800"
                                      : inst.status === "PARTIALLY_PAID"
                                        ? "bg-amber-100 text-amber-800"
                                        : inst.status === "OVERDUE"
                                          ? "bg-rose-100 text-rose-800"
                                          : "bg-slate-100 text-slate-700"
                                  }`}
                                >
                                  {inst.status}
                                </span>
                              </td>
                              <td className="px-2.5 py-2">
                                {inst.status !== "PAID" && (
                                  <div className="flex gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setSelectedInvoiceId(inst.invoice_id);
                                        setSelectedInstallmentId(inst.id);
                                        setTransferAmount(String(inst.remaining_amount));
                                      }}
                                      className="rounded bg-indigo-600 px-2.5 py-1 font-bold text-white"
                                    >
                                      {isAr ? "سداد القسط" : "Pay Full"}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setSelectedInvoiceId(inst.invoice_id);
                                        setSelectedInstallmentId(inst.id);
                                        setTransferAmount(String(Number((inst.remaining_amount / 2).toFixed(2))));
                                      }}
                                      className="rounded border px-2 py-1 font-semibold"
                                    >
                                      {isAr ? "دفعة جزئية" : "Partial"}
                                    </button>
                                  </div>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="grid gap-6 lg:grid-cols-2">
                  <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">{isAr ? "تفاصيل الرسوم والفواتير" : "Itemized Tuition & Invoices"}</h2>
                    {portalSchedule && portalSchedule.itemized_lines.length > 0 && (
                      <div className="space-y-1.5 border-b pb-3 text-xs dark:border-white/10">
                        {portalSchedule.itemized_lines.map((ln) => (
                          <div key={ln.id} className="flex items-center justify-between">
                            <span>{isAr ? ln.description_ar : ln.description_en}</span>
                            <span className="font-mono font-semibold">{ln.line_total.toFixed(2)} {ln.currency_code}</span>
                          </div>
                        ))}
                      </div>
                    )}
                    {!activeChild || activeChild.invoices.length === 0 ? (
                      <div className="text-xs text-slate-500">
                        {isAr ? "لا توجد فواتير رسوم مستحقة حالياً." : "No tuition invoices issued yet."}
                      </div>
                    ) : (
                      <div className="space-y-2 text-xs">
                        {activeChild.invoices.map((inv) => (
                          <div key={inv.id} className="flex items-center justify-between rounded-lg border p-3 dark:border-white/10">
                            <div>
                              <div className="font-mono font-bold">{inv.invoice_no}</div>
                              <div className="text-slate-500">{inv.status} · Due: {inv.due_date || "—"}</div>
                            </div>
                            <div className="text-end font-mono font-bold">
                              {inv.paid_amount} / {inv.total_amount} {inv.currency_code}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                    <h2 className="text-sm font-bold">
                      {isAr ? "سداد قسط / رفع إيصال حوالة بنكية أو دفع إلكتروني" : "Pay Installment / Upload Bank Slip or Pay Online"}
                    </h2>
                    {!activeChild || activeChild.invoices.length === 0 ? (
                      <div className="text-xs text-slate-500">
                        {isAr ? "اختر فاتورة مستحقة عند صدورها." : "No invoices available for payment."}
                      </div>
                    ) : (
                      <form onSubmit={handleUploadBankReceipt} className="space-y-3 text-xs">
                        <select
                          value={selectedInvoiceId}
                          onChange={(e) => {
                            setSelectedInvoiceId(e.target.value);
                            setSelectedInstallmentId("");
                          }}
                          className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
                        >
                          {activeChild.invoices.map((inv) => (
                            <option key={inv.id} value={inv.id}>
                              {inv.invoice_no} ({inv.total_amount - inv.paid_amount} {inv.currency_code} due)
                            </option>
                          ))}
                        </select>
                        {portalSchedule && portalSchedule.installments.some((i) => i.status !== "PAID") && (
                          <select
                            value={selectedInstallmentId}
                            onChange={(e) => {
                              const id = e.target.value;
                              setSelectedInstallmentId(id);
                              const m = portalSchedule.installments.find((x) => x.id === id);
                              if (m) {
                                setSelectedInvoiceId(m.invoice_id);
                                setTransferAmount(String(m.remaining_amount));
                              }
                            }}
                            className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
                          >
                            <option value="">{isAr ? "توزيع تلقائي على أقدم قسط" : "Auto-allocate to oldest unpaid installment"}</option>
                            {portalSchedule.installments
                              .filter((i) => i.status !== "PAID")
                              .map((inst) => (
                                <option key={inst.id} value={inst.id}>
                                  #{inst.installment_no} {isAr ? inst.label_ar : inst.label_en} — {inst.remaining_amount.toFixed(2)} ({inst.due_date})
                                </option>
                              ))}
                          </select>
                        )}
                        <input
                          required
                          type="number"
                          step="0.01"
                          min="0.01"
                          value={transferAmount}
                          onChange={(e) => setTransferAmount(e.target.value)}
                          placeholder={isAr ? "المبلغ (كامل القسط أو دفعة جزئية)" : "Amount (Full installment or custom partial)"}
                          className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
                        />
                        <input
                          required
                          value={bankRef}
                          onChange={(e) => setBankRef(e.target.value)}
                          placeholder={isAr ? "رقم المرجع البنكي / الحوالة" : "Bank Reference / Wire Number"}
                          className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
                        />
                        <input
                          type="file"
                          accept="image/*,application/pdf"
                          onChange={(e) => setProofFile(e.target.files?.[0] || null)}
                          className="w-full text-xs"
                        />
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="submit"
                            className="rounded-lg bg-indigo-600 px-4 py-2 font-semibold text-white hover:opacity-90"
                          >
                            {isAr ? "إرسال إيصال الحوالة" : "Submit Bank Transfer Slip"}
                          </button>
                          {data && data.payment_gateways.length > 0 && (
                            <NextActionButton variant="secondary" onAction={handleOnlineCheckout}>
                              {isAr ? `دفع إلكتروني (${selectedGateway})` : `Pay Online (${selectedGateway})`}
                            </NextActionButton>
                          )}
                        </div>
                      </form>
                    )}
                  </div>
                </div>
              </div>
            )}

            {portalTab === "lms" && (
              <div className="grid gap-6 md:grid-cols-2">
                <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <h2 className="text-sm font-bold">{isAr ? "المقررات الإلكترونية" : "Published LMS Courses"}</h2>
                  {!data || data.courses.length === 0 ? (
                    <div className="mt-4 text-xs text-slate-500">
                      {isAr ? "لا توجد مقررات منشورة بعد." : "No LMS courses published yet."}
                    </div>
                  ) : (
                    <div className="mt-4 space-y-2 text-xs">
                      {data.courses.map((c) => (
                        <div key={c.id} className="rounded-lg border p-3 dark:border-white/10">
                          <div className="font-bold">{isAr ? c.title_ar : c.title_en}</div>
                          <div className="font-mono text-[11px] text-slate-500">{c.code} · {c.status}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <h2 className="text-sm font-bold">{isAr ? "الفصول الافتراضية المباشرة" : "Live Classroom Sessions"}</h2>
                  {!data || data.live_sessions.length === 0 ? (
                    <div className="mt-4 text-xs text-slate-500">
                      {isAr ? "لا توجد جلسات مباشرة مجدولة." : "No live sessions scheduled yet."}
                    </div>
                  ) : (
                    <div className="mt-4 space-y-2 text-xs">
                      {data.live_sessions.map((s) => (
                        <div key={s.id} className="flex items-center justify-between rounded-lg border p-3 dark:border-white/10">
                          <div>
                            <div className="font-bold">{isAr ? s.title_ar : s.title_en}</div>
                            <div className="text-slate-500">{s.scheduled_start} · {s.provider}</div>
                          </div>
                          {s.meeting_url && /^https:\/\//i.test(s.meeting_url) && (
                            <a href={s.meeting_url} target="_blank" rel="noreferrer" className="rounded-lg bg-emerald-600 px-3 py-1 font-bold text-white">
                              {isAr ? "انضمام" : "Join"}
                            </a>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {portalTab === "teacher" && data?.teacher_profile && (
              <div className="grid gap-6 md:grid-cols-2">
                <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <h2 className="text-sm font-bold">{isAr ? "قسائم الراتب الشهرية" : "My Payslips"}</h2>
                  {data.teacher_profile.payslips.length === 0 ? (
                    <div className="mt-4 text-xs text-slate-500">
                      {isAr ? "لا توجد قسائم راتب مسجلة بعد." : "No payslips generated yet."}
                    </div>
                  ) : (
                    <div className="mt-4 space-y-2 text-xs">
                      {data.teacher_profile.payslips.map((ps) => (
                        <div key={ps.id} className="flex items-center justify-between rounded-lg border p-3 dark:border-white/10">
                          <span className="font-mono font-bold">{ps.month_year} ({ps.run_status})</span>
                          <span className="font-mono font-bold text-emerald-700">
                            {ps.net_salary.toLocaleString()} {data.teacher_profile?.currency_code}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="space-y-3 rounded-xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
                  <h2 className="text-sm font-bold">{isAr ? "طريقة استلام الراتب" : "Salary Payout Method"}</h2>
                  <select
                    value={payoutMethod}
                    onChange={(e) => setPayoutMethod(e.target.value as typeof payoutMethod)}
                    className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950"
                  >
                    <option value="BANK_TRANSFER_WPS">Bank Transfer (WPS)</option>
                    <option value="MOBILE_WALLET">Mobile Wallet</option>
                    <option value="CASH">Cash</option>
                  </select>
                  <input value={holderName} onChange={(e) => setHolderName(e.target.value)} placeholder="Account Holder Name" className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <input value={bankName} onChange={(e) => setBankName(e.target.value)} placeholder="Bank / Wallet Provider" className="w-full rounded-lg border px-3 py-2 dark:bg-slate-950" />
                  <input dir="ltr" value={iban} onChange={(e) => setIban(e.target.value)} placeholder="IBAN / Account / Wallet Number" className="w-full rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                  <NextActionButton variant="primary" pill onAction={handleSavePayout} className="w-full">
                    {isAr ? "حفظ تفضيل الراتب" : "Save Payout Preference"}
                  </NextActionButton>
                </div>
              </div>
            )}

            {portalTab === "documents" && (
              <PortalDocumentsTab activeChildId={activeChild?.id} />
            )}

            {portalTab === "messages" && (
              <div className="grid gap-6 md:grid-cols-3">
                <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <h2 className="text-sm font-bold">{isAr ? "المحادثات" : "Threads"}</h2>
                  {threads.length === 0 ? (
                    <div className="mt-4 text-xs text-slate-500">
                      {isAr ? "لا توجد محادثات حالياً." : "No active chat threads yet."}
                    </div>
                  ) : (
                    <div className="mt-3 space-y-2 text-xs">
                      {threads.map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setActiveThreadId(t.id)}
                          className={`block w-full rounded-lg border p-2.5 text-start ${
                            activeThreadId === t.id ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-500/15" : ""
                          }`}
                        >
                          {t.subject || t.title || t.id.slice(0, 8)}
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex flex-col rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900 md:col-span-2">
                  <h2 className="text-sm font-bold">{isAr ? "الرسائل" : "Messages"}</h2>
                  <div className="mt-3 flex-1 space-y-2 text-xs">
                    {messages.length === 0 ? (
                      <div className="text-slate-500">{isAr ? "اختر محادثة لعرض الرسائل." : "Select a thread to view messages."}</div>
                    ) : (
                      messages.map((m) => (
                        <div key={m.id} className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-800">
                          <div className="font-semibold">{m.sender_name || "User"}</div>
                          <div>{m.body}</div>
                        </div>
                      ))
                    )}
                  </div>
                  {activeThreadId && (
                    <form onSubmit={handleSendMessage} className="mt-4 flex gap-2">
                      <input
                        value={newMessage}
                        onChange={(e) => setNewMessage(e.target.value)}
                        placeholder={isAr ? "اكتب رسالتك..." : "Type a message..."}
                        className="flex-1 rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
                      />
                      <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white">
                        {isAr ? "إرسال" : "Send"}
                      </button>
                    </form>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </main>
      <BookDocumentPreviewModal
        open={Boolean(previewDoc)}
        doc={previewDoc}
        isAr={isAr}
        onClose={() => setPreviewDoc(null)}
      />
    </div>
  );
}
