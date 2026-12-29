import React from "react";
import Link from "next/link";

export default function NotFound() {
  return (
    <main className="flex min-h-[60vh] flex-col items-center justify-center px-4 py-16 text-center">
      <div className="max-w-md space-y-4 rounded-2xl border border-slate-200 bg-white p-8 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <p className="font-mono text-3xl font-black text-indigo-600">404</p>
        <h1 className="text-lg font-extrabold text-slate-900 dark:text-slate-100">
          الصفحة غير موجودة / Page Not Found
        </h1>
        <p className="text-xs text-slate-600 dark:text-slate-300">
          تأكد من صحة الرابط أو عد إلى البوابة الرئيسية.
        </p>
        <Link
          href="/"
          className="inline-block rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-700"
        >
          العودة للرئيسية / Return Home
        </Link>
      </div>
    </main>
  );
}
