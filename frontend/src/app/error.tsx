"use client";

import React from "react";
import Link from "next/link";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <main className="flex min-h-[60vh] flex-col items-center justify-center px-4 py-16 text-center">
      <div className="max-w-md space-y-4 rounded-2xl border border-rose-200 bg-white p-8 shadow-sm dark:border-rose-900/50 dark:bg-slate-900">
        <h1 className="text-lg font-extrabold text-slate-900 dark:text-slate-100">
          حدث خطأ غير متوقع / Unexpected Error
        </h1>
        <p className="text-xs text-slate-600 dark:text-slate-300">
          تعذر تحميل هذه الصفحة مؤقتاً. يمكنك إعادة المحاولة أو العودة إلى الصفحة الرئيسية.
        </p>
        {error?.digest && (
          <p className="font-mono text-[10px] text-slate-400">Ref: {error.digest}</p>
        )}
        <div className="flex items-center justify-center gap-3 pt-2">
          <button
            type="button"
            onClick={() => reset()}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-700"
          >
            إعادة المحاولة / Retry
          </button>
          <Link
            href="/"
            className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"
          >
            الرئيسية / Home
          </Link>
        </div>
      </div>
    </main>
  );
}
