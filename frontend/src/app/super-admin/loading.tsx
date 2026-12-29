import React from "react";

export default function SuperAdminLoading() {
  return (
    <main
      role="status"
      aria-live="polite"
      className="flex min-h-[60vh] flex-col items-center justify-center gap-3 px-4 py-16 text-slate-500"
    >
      <div className="h-8 w-8 animate-spin rounded-full border-2 border-indigo-200 border-t-indigo-600" />
      <p className="text-xs font-semibold">جاري تحميل لوحة إدارة المنصة... / Loading platform console...</p>
    </main>
  );
}
