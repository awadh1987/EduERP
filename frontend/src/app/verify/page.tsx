import React, { Suspense } from "react";
import PublicCredentialVerifier from "@/components/public/PublicCredentialVerifier";

export default function PublicVerifyCredentialsPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-slate-50 text-xs font-semibold text-slate-500 dark:bg-slate-950 dark:text-slate-400">
          Loading Credential Verification Portal...
        </div>
      }
    >
      <PublicCredentialVerifier />
    </Suspense>
  );
}
