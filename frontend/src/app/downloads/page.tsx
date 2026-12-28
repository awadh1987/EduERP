import React from "react";
import type { Metadata } from "next";
import DownloadsHubClient from "@/components/public/DownloadsHubClient";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "مركز التحميل والتشغيل المحلي | Downloads & Offline Edge Hub",
  description:
    "Install offline-first PWA, download verified Android (.apk) and Windows (.exe) clients, and deploy the Campus Edge Server Kit (.zip).",
};

export default function DownloadsPage() {
  return <DownloadsHubClient />;
}
