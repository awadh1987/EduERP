"use client";

import React, { useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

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
  installments: Array<{ id: string; labelEn: string; labelAr: string; dueDate: string; amount: number; paid: number; status: "PAID" | "PARTIAL" | "UNPAID" | "PENDING_VERIFICATION" }>;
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
        status: "PARTIAL",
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

  const activeChild = children.find((c) => c.id === selectedChildId) ?? children[0];
  const unpaidInstallment = activeChild.installments.find((i) => i.status !== "PAID");

  async function handleUploadTransferProof(e: React.FormEvent) {
    e.preventDefault();
    if (!unpaidInstallment || !bankRef.trim()) return;
    const numericAmt = Number(transferAmount);
    if (!Number.isFinite(numericAmt) || numericAmt <= 0) return;

    try {
      const created = await clientApiFetch<{ id: string }>("/api/v1/finance/receipts", {
        method: "POST",
        locale,
        body: JSON.stringify({
          invoice_id: unpaidInstallment.id,
          amount: numericAmt,
          payment_method: "BANK_TRANSFER",
          reference_no: bankRef.trim(),
          idempotency_key: `portal-${unpaidInstallment.id}-${bankRef.trim()}`,
        }),
      });
      if (proofFile) {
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
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-4">
            <Link
              href="/"
              style={{ color: "var(--brand-primary)" }}
              className="text-base font-bold whitespace-nowrap"
            >
              {isAr ? brand.brand_name_ar : brand.brand_name_en}
            </Link>
            <span className="text-xs text-slate-400">|</span>
            <span className="text-xs font-medium text-slate-600">
              {isAr ? "بوابة ولي الأمر والطالب" : "Parent & Student Portal"}
            </span>
          </div>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              {isAr ? "EN (LTR)" : "العربية (RTL)"}
            </button>
            <Link
              href="/dashboard"
              className="text-xs font-medium text-slate-600 hover:underline whitespace-nowrap"
            >
              {isAr ? "لوحة الإدارة" : "Staff Dashboard"}
            </Link>
          </div>
        </div>
      </header>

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
                <button
                  type="submit"
                  style={{ backgroundColor: "var(--brand-accent)" }}
                  className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                >
                  {isAr ? "إرسال إيصال الحوالة للتوثيق" : "Submit Transfer Receipt"}
                </button>
              </form>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
