"use client";

import React from "react";
import Link from "next/link";
import { useLocale } from "@/lib/i18n";

interface UnregisteredSubdomainScreenProps {
  slug: string;
  baseDomain: string;
}

export default function UnregisteredSubdomainScreen({
  slug,
  baseDomain,
}: UnregisteredSubdomainScreenProps) {
  const { dir, isAr, toggleLocale } = useLocale();
  const cleanSlug = (slug || "").trim().toLowerCase();
  const cleanDomain = (baseDomain || "edu-ye.online").trim().toLowerCase();
  const registerHref = `https://${cleanDomain}/register-school?slug=${encodeURIComponent(cleanSlug)}`;
  const homeHref = `https://${cleanDomain}`;

  return (
    <div
      dir={dir}
      className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-slate-950 px-4 py-12 text-slate-100"
    >
      {/* Subtle radial glow */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_top,_rgba(79,70,229,0.28),_transparent_55%),radial-gradient(circle_at_bottom,_rgba(13,148,136,0.18),_transparent_55%)]"
      />

      <div className="relative z-10 w-full max-w-xl rounded-3xl border border-white/10 bg-slate-900/85 p-8 shadow-2xl backdrop-blur-xl sm:p-10">
        <div className="flex items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2 rounded-full border border-amber-400/30 bg-amber-500/10 px-3 py-1 text-[11px] font-extrabold text-amber-300">
            <span className="h-2 w-2 rounded-full bg-amber-400" />
            404 · {isAr ? "نطاق فرعي غير مسجل" : "Unregistered Subdomain"}
          </span>
          <button
            type="button"
            onClick={toggleLocale}
            className="rounded-lg border border-white/15 bg-white/5 px-3 py-1 text-xs font-bold text-slate-200 hover:bg-white/10"
          >
            {isAr ? "English" : "العربية"}
          </button>
        </div>

        <div className="mt-6 space-y-2 text-center">
          <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-indigo-600/20 text-2xl ring-1 ring-indigo-400/40">
            🏫
          </div>
          <h1 className="text-2xl font-extrabold tracking-tight text-white">
            {isAr ? "المنشأة غير مسجلة" : "Institution Subdomain Not Found"}
          </h1>
          <p className="text-sm font-semibold text-slate-300">
            {isAr ? "Institution Subdomain Not Found" : "المنشأة غير مسجلة في المنصة بعد"}
          </p>
        </div>

        <div className="mt-6 rounded-2xl border border-white/10 bg-slate-950/70 p-4 text-center">
          <div className="text-[11px] font-semibold text-slate-400">
            {isAr ? "النطاق الفرعي المطلوب" : "Requested Subdomain"}
          </div>
          <div
            dir="ltr"
            className="mt-1 font-mono text-base font-extrabold text-indigo-300 break-all"
          >
            https://{cleanSlug}.{cleanDomain}
          </div>
          <p className="mt-2 text-xs leading-relaxed text-slate-400">
            {isAr
              ? "هذا النطاق الفرعي غير مرتبط بأي مدرسة أو جامعة أو معهد أو روضة مسجلة حالياً. إذا كنت ترغب بحجز هذا النطاق وتجهيز منظومتك التعليمية فوراً بقاعدة بيانات معزولة، يمكنك البدء الآن."
              : "This subdomain is not yet linked to a provisioned school, university, institute, or nursery. You can claim this subdomain and provision your isolated ERP workspace in minutes."}
          </p>
        </div>

        <div className="mt-7 flex flex-col gap-3 sm:flex-row">
          <a
            href={registerHref}
            className="flex-1 rounded-xl bg-indigo-600 px-5 py-3 text-center text-sm font-extrabold text-white shadow-lg shadow-indigo-600/25 transition hover:bg-indigo-500"
          >
            {isAr
              ? `سجّل منشأتك على (${cleanSlug}) الآن ↗`
              : `Register Institution (${cleanSlug}) Now ↗`}
          </a>
          <Link
            href={homeHref}
            className="rounded-xl border border-white/15 bg-white/5 px-5 py-3 text-center text-sm font-bold text-slate-200 transition hover:bg-white/10"
          >
            {isAr ? "الصفحة الرئيسية للمنصة" : "Platform Home"}
          </Link>
        </div>
      </div>
    </div>
  );
}
