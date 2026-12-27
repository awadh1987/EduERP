"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useLocale } from "@/lib/i18n";

export function NextPhaseE4ModulePanel({
  mode,
  enabledModules,
  onToggleModule,
}: {
  mode: "library_inventory" | "health_counseling" | "canteen_wallet" | "campus_life_hub";
  enabledModules?: Record<string, boolean>;
  onToggleModule?: (key: string) => void;
}) {
  const { isAr } = useLocale();
  const [finePosted, setFinePosted] = useState(false);
  const [abacRole, setAbacRole] = useState<"counselor" | "teacher">("counselor");
  const [posMessage, setPosMessage] = useState<string | null>(null);
  const [subAssigned, setSubAssigned] = useState(false);

  if (mode === "library_inventory") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              {isAr ? "المكتبات متعددة النطاق والمكتبة الرقمية (DDC/MARC)" : "Multi-Scope Libraries & Digital E-Library (DDC/MARC)"}
            </h2>
            <p className="text-xs text-slate-500">
              {isAr
                ? "مكتبة المؤسسة · الفروع · الصفوف (PRE0–PG-PHD) · أصول /media/ الرقمية · ترحيل الغرامات إلى GL 1200/4150."
                : "Tenant, Campus, Grade (PRE0–PG-PHD) & Digital /media/ collections · automated GL fine posting (DR 1200 / CR 4150)."}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setFinePosted(true)}
            style={{ backgroundColor: "var(--brand-primary)" }}
            className="rounded-lg px-3.5 py-2 text-xs font-semibold text-white"
          >
            {finePosted
              ? isAr
                ? "تم ترحيل الغرامة (DR 1200 / CR 4150)"
                : "Fine Posted (DR 1200 / CR 4150)"
              : isAr
                ? "ترحيل غرامة تأخير إلى الأستاذ العام"
                : "Post Overdue Fine to GL"}
          </button>
        </div>
        <div className="grid gap-3 sm:grid-cols-4 text-xs">
          {[
            { scope: "TENANT", labelEn: "Central Library", labelAr: "المكتبة المركزية", count: "4,820" },
            { scope: "CAMPUS", labelEn: "Girls Campus Shelf", labelAr: "مكتبة فرع البنات", count: "1,640" },
            { scope: "GRADE · G10", labelEn: "Grade 10 STEM Shelf", labelAr: "أرفف الصف العاشر", count: "310" },
            { scope: "DIGITAL", labelEn: "E-Library (/media/)", labelAr: "المكتبة الرقمية", count: "1,290" },
          ].map((c) => (
            <div key={c.scope} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="font-mono text-[11px] text-slate-500">{c.scope}</div>
              <div className="mt-1 font-bold text-slate-900">{isAr ? c.labelAr : c.labelEn}</div>
              <div className="mt-1 font-mono font-semibold text-slate-700 tabular-nums">{c.count}</div>
            </div>
          ))}
        </div>
      </section>
    );
  }

  if (mode === "health_counseling") {
    const allowed = abacRole === "counselor";
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              {isAr ? "العيادة المدرسية والإرشاد السري (ABAC)" : "Health Clinic & Confidential Counseling (Strict ABAC)"}
            </h2>
            <p className="text-xs text-slate-500">
              {isAr
                ? "حساسية الطعام مرتبطة بالمقصف، وتسهيلات IEP (+20 دقيقة) مرتبطة بالاختبارات عن بُعد."
                : "Food allergies auto-sync to Canteen POS; IEP extended time (+20m) syncs to Remote Exams."}
            </p>
          </div>
          <select
            value={abacRole}
            onChange={(e) => setAbacRole(e.target.value as "counselor" | "teacher")}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
          >
            <option value="counselor">{isAr ? "مرشد طلابي (مصرح)" : "Counselor (Authorized)"}</option>
            <option value="teacher">{isAr ? "معلم (محجوب 403)" : "Teacher (403 ABAC Denied)"}</option>
          </select>
        </div>
        <div className={`rounded-lg border p-4 text-xs ${allowed ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-rose-200 bg-rose-50 text-rose-900"}`}>
          {allowed
            ? isAr
              ? "CNS-2026-0041 · تسهيلات IEP (+20 دقيقة في الاختبارات عن بُعد) · مسجل في audit_logs."
              : "CNS-2026-0041 · IEP Accommodation (+20m Remote Exam extended time) · logged to audit_logs."
            : isAr
              ? "403 مرفوض (ABAC): المعلمون غير مخولين بالاطلاع على ملفات الإرشاد والحماية السرية."
              : "403 ABAC Denied: Teachers cannot view confidential Counseling & Safeguarding records."}
        </div>
      </section>
    );
  }

  if (mode === "canteen_wallet") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div className="border-b border-slate-100 pb-3">
          <h2 className="text-base font-bold text-slate-900">
            {isAr ? "المحفظة الرقمية ونقطة بيع المقصف (GL 2150)" : "Student Digital Wallet & Canteen POS (GL 2150)"}
          </h2>
          <p className="text-xs text-slate-500">
            {isAr
              ? "حساب التزامات المحافظ 2150 · سقف إنفاق يومي · حظر تلقائي للحساسية الغذائية."
              : "Prepaid Liability GL 2150 · Daily Spend Cap · Automatic Health/Clinic Allergen Blocking."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() =>
              setPosMessage(
                isAr
                  ? "تم حظر الصنف تلقائياً: يحتوي على الفول السوداني المسجل في ملف عيادة الطالب."
                  : "ALLERGY BLOCKED: Item contains PEANUTS listed on student's Health/Clinic profile.",
              )
            }
            className="rounded-lg border border-rose-300 bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-800"
          >
            {isAr ? "اختبار حظر حساسية الفول السوداني" : "Test Peanut Allergy Block"}
          </button>
          <button
            type="button"
            onClick={() =>
              setPosMessage(
                isAr
                  ? "تم الدفع بنجاح (850 ر.ي) وترحيل القيد المتوازن: مدين 2150 / دائن 4160."
                  : "Checkout approved (850 YER) — posted balanced GL journal DR 2150 / CR 4160.",
              )
            }
            style={{ backgroundColor: "var(--brand-primary)" }}
            className="rounded-lg px-3.5 py-2 text-xs font-semibold text-white"
          >
            {isAr ? "شراء صنف آمن (850 ر.ي · GL 2150)" : "Checkout Safe Wrap (850 YER · GL 2150)"}
          </button>
        </div>
        {posMessage && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs font-semibold text-slate-800">
            {posMessage}
          </div>
        )}
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
      <div className="border-b border-slate-100 pb-3">
        <h2 className="text-base font-bold text-slate-900">
          {isAr
            ? "الاحتياط الذكي، السكن الداخلي، لقاءات PTC (Jitsi)، الخريجين (QR) والجودة"
            : "Substitutions, Hostel, PTC (Jitsi), Alumni QR & QA Evidence Packs"}
        </h2>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <button
          type="button"
          onClick={() => setSubAssigned(true)}
          style={{ backgroundColor: "var(--brand-primary)" }}
          className="rounded-lg px-3.5 py-2 font-semibold text-white"
        >
          {subAssigned
            ? isAr
              ? "تم تعيين البديل بدون تعارض وإرسال الإشعار"
              : "Clash-Free Substitute Assigned + Notified"
            : isAr
              ? "تعيين معلم احتياط بنقرة واحدة (SUN P1)"
              : "1-Click Assign Clash-Free Substitute (SUN P1)"}
        </button>
        <Link
          href="/apply/status/APPQ-APP-2026-0101"
          className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 font-semibold text-slate-700 hover:bg-slate-50"
        >
          {isAr ? "تتبع طلب قبول QR" : "Public Application QR Tracker"}
        </Link>
        <Link
          href="/verify/VRF-DOC-202612-RC101-7D4C9A4F"
          className="rounded-lg border border-emerald-300 bg-emerald-50 px-3.5 py-2 font-semibold text-emerald-800 hover:bg-emerald-100"
        >
          {isAr ? "تحقق شهادة خريج (/verify/...)" : "Verify Alumni Transcript (/verify/...)"}
        </Link>
      </div>
      {enabledModules && onToggleModule && (
        <div className="border-t border-slate-200 pt-4">
          <div className="mb-2 text-xs font-bold text-slate-800">
            {isAr ? "بوابة تفعيل الوحدات (enabled_modules)" : "Live enabled_modules Feature Gating"}
          </div>
          <div className="flex flex-wrap gap-2">
            {["library_inventory", "health_counseling", "canteen_wallet", "campus_life_hub"].map((k) => (
              <label key={k} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs">
                <input
                  type="checkbox"
                  checked={enabledModules[k] !== false}
                  onChange={() => onToggleModule(k)}
                />
                <span className="font-mono">{k}</span>
              </label>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
