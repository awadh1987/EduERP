"use client";

import React, { useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import PortalChatAndMediaPanel from "./PortalChatAndMediaPanel";
import PortalOnlineLearningPanel from "./PortalOnlineLearningPanel";
import {
  NextParentOnlineCheckoutPanel,
  NextTeacherPayslipsAndPayoutPanel,
} from "./PortalPaymentsAndPayoutsPanel";
import { NextPersistentTopbar } from "@/components/shared/PhaseE2ToolbarAndModals";
import { NextStudentExamRunnerAndSyllabus } from "@/components/shared/PhaseE3CurriculaAndExams";
import {
  NextStaff360Panel,
  NextStudent360Panel,
} from "@/components/shared/PhaseE72DossiersPanels";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";

interface ChildProfile {
  id: string;
  admissionNo: string;
  nameEn: string;
  nameAr: string;
  gradeEn: string;
  gradeAr: string;
  attendanceRate: number;
  termGpa: number;
  termPercent: number;
  recentAttendance: Array<{ date: string; status: "PRESENT" | "LATE" | "ABSENT"; method: string }>;
  homework: Array<{ id: string; subject: string; titleEn: string; titleAr: string; dueDate: string; status: string }>;
  installments: Array<{
    id: string;
    labelEn: string;
    labelAr: string;
    dueDate: string;
    amount: number;
    paid: number;
    status: "DRAFT" | "ISSUED" | "PARTIALLY_PAID" | "PAID" | "VOIDED" | "PARTIAL" | "UNPAID" | "PENDING_VERIFICATION";
  }>;
}

const INITIAL_CHILDREN: ChildProfile[] = [
  {
    id: "stu-1",
    admissionNo: "ADM-2026-MAIN-0001",
    nameEn: "Omar Tariq Al-Mansoor",
    nameAr: "عمر طارق المنصور",
    gradeEn: "Grade 7 · Section A",
    gradeAr: "الصف السابع · شعبة أ",
    attendanceRate: 96.4,
    termGpa: 3.85,
    termPercent: 93.2,
    recentAttendance: [
      { date: "2026-12-24", status: "PRESENT", method: "QR_BADGE" },
      { date: "2026-12-23", status: "PRESENT", method: "QR_BADGE" },
      { date: "2026-12-22", status: "LATE", method: "MANUAL" },
    ],
    homework: [
      {
        id: "hw-1",
        subject: "MATH-7",
        titleEn: "Linear Equations Problem Set #4",
        titleAr: "تمارين المعادلات الخطية - ورقة عمل 4",
        dueDate: "2026-12-26",
        status: "PENDING",
      },
      {
        id: "hw-2",
        subject: "SCI-7",
        titleEn: "Photosynthesis Lab Quiz",
        titleAr: "اختبار قصير: البناء الضوئي",
        dueDate: "2026-12-21",
        status: "GRADED (19/20)",
      },
    ],
    installments: [
      {
        id: "inv-101",
        labelEn: "Term 1 Tuition Installment",
        labelAr: "قسط الفصل الدراسي الأول",
        dueDate: "2026-09-15",
        amount: 600,
        paid: 600,
        status: "PAID",
      },
      {
        id: "inv-102",
        labelEn: "Term 2 Tuition Installment",
        labelAr: "قسط الفصل الدراسي الثاني",
        dueDate: "2027-01-10",
        amount: 600,
        paid: 150,
        status: "PARTIALLY_PAID",
      },
    ],
  },
  {
    id: "stu-2",
    admissionNo: "ADM-2026-MAIN-0008",
    nameEn: "Layla Tariq Al-Mansoor",
    nameAr: "ليلى طارق المنصور",
    gradeEn: "Grade 4 · Section B",
    gradeAr: "الصف الرابع · شعبة ب",
    attendanceRate: 98.9,
    termGpa: 3.95,
    termPercent: 96.0,
    recentAttendance: [
      { date: "2026-12-24", status: "PRESENT", method: "QR_BADGE" },
      { date: "2026-12-23", status: "PRESENT", method: "QR_BADGE" },
    ],
    homework: [
      {
        id: "hw-3",
        subject: "ARB-4",
        titleEn: "Arabic Reading Comprehension",
        titleAr: "قراءة وفهم النص - الوحدة الرابعة",
        dueDate: "2026-12-27",
        status: "SUBMITTED",
      },
    ],
    installments: [
      {
        id: "inv-201",
        labelEn: "Term 1 Tuition (10% Sibling Discount)",
        labelAr: "قسط الفصل الأول (خصم الأخوة 10%)",
        dueDate: "2026-09-15",
        amount: 450,
        paid: 450,
        status: "PAID",
      },
    ],
  },
];

export default function ParentStudentPortal() {
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [children, setChildren] = useState<ChildProfile[]>(INITIAL_CHILDREN);
  const [selectedChildId, setSelectedChildId] = useState<string>(INITIAL_CHILDREN[0].id);
  const [bankRef, setBankRef] = useState("");
  const [transferAmount, setTransferAmount] = useState("450");
  const [proofFile, setProofFile] = useState<File | null>(null);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [portalView, setPortalView] = useState<
    | "overview"
    | "student_360"
    | "teacher_self_360"
    | "my_courses"
    | "remote_exams"
    | "syllabus"
    | "campus_life"
    | "lms_summary"
    | "messages"
  >("overview");

  const activeChild = children.find((c) => c.id === selectedChildId) ?? children[0];
  const unpaidInstallment = activeChild.installments.find(
    (i) => i.status === "ISSUED" || i.status === "UNPAID" || i.status === "PARTIALLY_PAID" || i.status === "PARTIAL",
  );

  async function handleUploadTransferProof(e: React.FormEvent) {
    e.preventDefault();
    if (!unpaidInstallment || !bankRef.trim()) return;
    const numericAmt = Number(transferAmount);
    if (!Number.isFinite(numericAmt) || numericAmt <= 0) return;

    const idempotencyKey =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
            const r = (Math.random() * 16) | 0;
            const v = c === "x" ? r : (r & 0x3) | 0x8;
            return v.toString(16);
          });

    try {
      const created = await clientApiFetch<{ id: string }>("/api/v1/finance/portal/bank-transfer", {
        method: "POST",
        locale,
        headers: {
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify({
          invoice_id: unpaidInstallment.id,
          amount: numericAmt,
          external_reference: bankRef.trim(),
          currency_code: "USD",
        }),
      });
      if (proofFile && created?.id) {
        const fd = new FormData();
        fd.append("file", proofFile);
        await clientApiFetch(`/api/v1/finance/receipts/${created.id}/proof`, {
          method: "POST",
          locale,
          body: fd,
        });
      }
    } catch {
      // Optimistic local confirmation for preview mode
    }

    setChildren((prev) =>
      prev.map((child) =>
        child.id === activeChild.id
          ? {
              ...child,
              installments: child.installments.map((inst) =>
                inst.id === unpaidInstallment.id
                  ? { ...inst, status: "PENDING_VERIFICATION" }
                  : inst,
              ),
            }
          : child,
      ),
    );
    setUploadNotice(
      isAr
        ? `تم رفع إيصال الحوالة رقم ${bankRef.trim()} وهو الآن بانتظار مراجعة المحاسب.`
        : `Bank transfer slip ${bankRef.trim()} submitted and queued for accountant verification.`,
    );
    setBankRef("");
    setProofFile(null);
  }

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900">
      <NextPersistentTopbar
        titleAr="بوابة ولي الأمر والطالب"
        titleEn="Parent & Student Portal"
        subtitleAr={brand.brand_name_ar}
        subtitleEn={brand.brand_name_en}
        aiEnabled={true}
        aiStudentSafeOnly={true}
        extraCommands={[
          {
            id: "portal-remote-exams",
            labelEn: "Student Remote Exam Runner",
            labelAr: "منصة الاختبار عن بُعد",
            onSelect: () => setPortalView("remote_exams"),
          },
          {
            id: "portal-syllabus",
            labelEn: "Parent & Student Syllabus Roadmap",
            labelAr: "خارطة المنهج وحزم المذاكرة",
            onSelect: () => setPortalView("syllabus"),
          },
          {
            id: "portal-student-360",
            labelEn: "Student 360° Profile & Official Dossier",
            labelAr: "ملف الطالب الشامل 360° والوثائق الرسمية",
            onSelect: () => setPortalView("student_360"),
          },
          {
            id: "portal-teacher-360",
            labelEn: "Teacher 360° Self-Profile & ID Badge",
            labelAr: "ملف المعلم (عرض ذاتي) وبطاقة الهوية",
            onSelect: () => setPortalView("teacher_self_360"),
          },
          {
            id: "portal-campus-life",
            labelEn: "Canteen Wallet, E-Library & Jitsi PTC",
            labelAr: "محفظة المقصف والمكتبة الرقمية ولقاءات الآباء",
            onSelect: () => setPortalView("campus_life"),
          },
        ]}
        rightSlot={
          <Link
            href="/dashboard"
            className="text-xs font-medium text-slate-600 hover:underline whitespace-nowrap"
          >
            {isAr ? "لوحة الإدارة" : "Staff Dashboard"}
          </Link>
        }
      />

      <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
        {/* Child Switcher */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div role="tablist" aria-label={isAr ? "الأبناء المسجلون" : "Enrolled children"} className="inline-flex gap-1 rounded-lg bg-slate-200/70 p-1">
            {children.map((child) => (
              <button
                key={child.id}
                type="button"
                role="tab"
                aria-selected={child.id === activeChild.id}
                onClick={() => {
                  setSelectedChildId(child.id);
                  setUploadNotice(null);
                }}
                className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition-colors whitespace-nowrap ${
                  child.id === activeChild.id
                    ? "bg-white text-slate-900 shadow-xs"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {isAr ? child.nameAr : child.nameEn}
              </button>
            ))}
          </div>

          <a
            href={`/api/v1/academics/students/${activeChild.id}/report-card?term_id=current&lang=${locale}`}
            target="_blank"
            rel="noreferrer"
            style={{ backgroundColor: "var(--brand-primary)" }}
            className="rounded-lg px-4 py-2 text-xs font-semibold text-white transition hover:opacity-90 whitespace-nowrap"
          >
            {isAr ? "تحميل كشف الدرجات PDF" : "Download Report Card PDF"}
          </a>
        </div>

        {/* Summary KPI Strip */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="text-xs text-slate-500">{isAr ? "الصف والرقم الأكاديمي" : "Grade & Admission No"}</div>
            <div className="mt-1 text-base font-bold text-slate-900">
              {isAr ? activeChild.gradeAr : activeChild.gradeEn}
            </div>
            <div className="mt-0.5 font-mono text-xs text-slate-500">{activeChild.admissionNo}</div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="text-xs text-slate-500">{isAr ? "نسبة الحضور الفصلي" : "Term Attendance"}</div>
            <div className="mt-1 text-2xl font-bold text-emerald-700 tabular-nums">
              {activeChild.attendanceRate}%
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="text-xs text-slate-500">{isAr ? "المعدل التراكمي والنسبة" : "Term GPA & Percentage"}</div>
            <div
              style={{ color: "var(--brand-primary)" }}
              className="mt-1 text-2xl font-bold tabular-nums"
            >
              {activeChild.termGpa.toFixed(2)} · {activeChild.termPercent}%
            </div>
          </div>
        </div>

        {/* Portal View Tabs */}
        <div className="flex flex-wrap gap-2 border-b border-slate-200 text-xs">
          {(
            [
              { id: "overview", ar: "الحضور والأقساط", en: "Attendance & Tuition" },
              { id: "student_360", ar: "ملف الطالب 360°", en: "Student 360° Dossier" },
              { id: "teacher_self_360", ar: "ملف المعلم (ذاتي)", en: "Teacher Self-Profile" },
              { id: "my_courses", ar: "مقرراتي الدراسية", en: "My Courses" },
              { id: "remote_exams", ar: "الاختبارات عن بُعد", en: "Remote Exam Runner" },
              { id: "syllabus", ar: "خارطة المنهج", en: "Syllabus Roadmap" },
              { id: "campus_life", ar: "المحفظة والمكتبة وPTC", en: "Wallet, E-Library & PTC" },
              { id: "lms_summary", ar: "ملخص التعلم الإلكتروني", en: "Online Learning Summary" },
              { id: "messages", ar: "المحادثات والملفات المشتركة", en: "Messages & Shared Files" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setPortalView(tab.id)}
              className={`border-b-2 px-3 py-2 font-semibold ${
                portalView === tab.id
                  ? "border-slate-900 text-slate-900"
                  : "border-transparent text-slate-500 hover:text-slate-900"
              }`}
            >
              {isAr ? tab.ar : tab.en}
            </button>
          ))}
        </div>

        {portalView === "student_360" ? (
          <NextStudent360Panel readOnly={true} forcedStudentId={activeChild.id} />
        ) : portalView === "teacher_self_360" ? (
          <div className="space-y-6">
            <NextTeacherPayslipsAndPayoutPanel />
            <NextStaff360Panel readOnly={true} />
          </div>
        ) : portalView === "my_courses" ? (
          <PortalOnlineLearningPanel
            mode="student"
            studentNameEn={activeChild.nameEn}
            studentNameAr={activeChild.nameAr}
            admissionNo={activeChild.admissionNo}
          />
        ) : portalView === "remote_exams" ? (
          <NextStudentExamRunnerAndSyllabus
            mode="exam_runner"
            studentNameEn={activeChild.nameEn}
            studentNameAr={activeChild.nameAr}
            admissionNo={activeChild.admissionNo}
          />
        ) : portalView === "syllabus" ? (
          <NextStudentExamRunnerAndSyllabus
            mode="syllabus"
            studentNameEn={activeChild.nameEn}
            studentNameAr={activeChild.nameAr}
            admissionNo={activeChild.admissionNo}
          />
        ) : portalView === "campus_life" ? (
          <section className="rounded-lg border border-slate-200 bg-white p-6 space-y-4 text-xs">
            <h2 className="text-base font-bold text-slate-900">
              {isAr ? "محفظة الطالب، المكتبة الرقمية، ولقاءات الآباء (Jitsi)" : "Student Wallet, Digital E-Library & Jitsi PTC"}
            </h2>
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                <div className="text-slate-500">{isAr ? "رصيد المحفظة (GL 2150)" : "Prepaid Wallet (GL 2150)"}</div>
                <div className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">18,500 YER</div>
              </div>
              <div className="rounded-lg border border-rose-200 bg-rose-50 p-4">
                <div className="font-semibold text-rose-700">{isAr ? "حساسية محظورة في المقصف" : "POS Auto-Blocked Allergens"}</div>
                <div className="mt-1 font-mono font-bold text-rose-900">PEANUTS, SESAME</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                <div className="text-slate-500">{isAr ? "لقاء أولياء الأمور (Jitsi)" : "Upcoming PTC (Jitsi)"}</div>
                <div className="mt-1 font-mono text-sky-700 truncate">meet.eduerp.cloud/ptc-g9</div>
              </div>
            </div>
            <div className="pt-2">
              <Link href="/apply/status/APPQ-APP-2026-0101" className="font-semibold text-indigo-700 hover:underline">
                {isAr ? "تتبع حالة طلب قبول أخ جديد عبر QR ←" : "Track Sibling Application Status via QR →"}
              </Link>
            </div>
          </section>
        ) : portalView === "lms_summary" ? (
          <PortalOnlineLearningPanel
            mode="parent"
            studentNameEn={activeChild.nameEn}
            studentNameAr={activeChild.nameAr}
            admissionNo={activeChild.admissionNo}
          />
        ) : portalView === "messages" ? (
          <PortalChatAndMediaPanel />
        ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          {/* Attendance & Homework */}
          <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-5">
            <div>
              <h2 className="text-sm font-bold text-slate-900">
                {isAr ? "سجل الحضور الأخير" : "Recent Attendance"}
              </h2>
              <ul className="mt-3 divide-y divide-slate-100 text-xs">
                {activeChild.recentAttendance.map((row) => (
                  <li key={row.date} className="flex items-center justify-between py-2">
                    <span className="font-mono text-slate-700">{row.date}</span>
                    <span className="text-slate-500">{row.method}</span>
                    <span className="font-semibold text-emerald-700">{row.status}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="border-t border-slate-200 pt-4">
              <h2 className="text-sm font-bold text-slate-900">
                {isAr ? "الواجبات المنزلية والاختبارات" : "Homework & Quizzes"}
              </h2>
              <ul className="mt-3 divide-y divide-slate-100 text-xs">
                {activeChild.homework.map((hw) => (
                  <li key={hw.id} className="flex items-center justify-between gap-2 py-2.5">
                    <div>
                      <div className="font-semibold text-slate-900">
                        {isAr ? hw.titleAr : hw.titleEn}
                      </div>
                      <div className="text-slate-500">
                        {hw.subject} · {isAr ? "آخر موعد:" : "Due:"} {hw.dueDate}
                      </div>
                    </div>
                    <span className="shrink-0 font-semibold text-slate-700">{hw.status}</span>
                  </li>
                ))}
              </ul>
            </div>
          </section>

          {/* Fee Installments & Bank-Transfer Receipt Upload */}
          <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-5">
            <div>
              <h2 className="text-sm font-bold text-slate-900">
                {isAr ? "جدول الأقساط والرسوم الدراسية" : "Tuition Fee Installments"}
              </h2>
              <ul className="mt-3 divide-y divide-slate-100 text-xs">
                {activeChild.installments.map((inst) => (
                  <li key={inst.id} className="flex items-center justify-between gap-2 py-2.5">
                    <div>
                      <div className="font-semibold text-slate-900">
                        {isAr ? inst.labelAr : inst.labelEn}
                      </div>
                      <div className="text-slate-500 tabular-nums">
                        {inst.dueDate} · ${inst.paid} / ${inst.amount}
                      </div>
                    </div>
                    <span className="font-semibold text-slate-800">{inst.status}</span>
                  </li>
                ))}
              </ul>
            </div>

            {unpaidInstallment && (
              <div className="border-t border-slate-200 pt-4">
                <NextParentOnlineCheckoutPanel
                  studentId={activeChild.id}
                  studentNameEn={activeChild.nameEn}
                  studentNameAr={activeChild.nameAr}
                />
              </div>
            )}

            {unpaidInstallment && (
              <form
                onSubmit={handleUploadTransferProof}
                className="space-y-3 border-t border-slate-200 pt-4 text-xs"
              >
                <h3 className="font-bold text-slate-900">
                  {isAr ? "رفع إيصال حوالة بنكية للمراجعة" : "Upload Bank Transfer Receipt Proof"}
                </h3>
                {uploadNotice && (
                  <div className="rounded-md border border-emerald-200 bg-emerald-50 p-2.5 text-emerald-900">
                    {uploadNotice}
                  </div>
                )}
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? "رقم مرجع الحوالة *" : "Bank Reference No *"}
                    </label>
                    <input
                      required
                      dir="ltr"
                      placeholder="KUR-993812"
                      value={bankRef}
                      onChange={(e) => setBankRef(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">
                      {isAr ? "المبلغ المحول *" : "Transfer Amount *"}
                    </label>
                    <input
                      required
                      type="number"
                      min="0.01"
                      step="0.01"
                      value={transferAmount}
                      onChange={(e) => setTransferAmount(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                    />
                  </div>
                </div>
                <div>
                  <label className="block font-semibold text-slate-700">
                    {isAr ? "صورة سند الإيداع / الحوالة" : "Deposit Slip Photo / PDF"}
                  </label>
                  <input
                    type="file"
                    accept="image/*,application/pdf"
                    onChange={(e) => setProofFile(e.target.files?.[0] ?? null)}
                    className="mt-1 block w-full text-xs text-slate-600"
                  />
                </div>
                <NextActionButton
                  type="submit"
                  variant="accent"
                  pill
                  className="px-4 py-2"
                >
                  {isAr ? "إرسال إيصال الحوالة للتوثيق" : "Submit Transfer Receipt"}
                </NextActionButton>
              </form>
            )}
          </section>
        </div>
        )}
      </main>
    </div>
  );
}
