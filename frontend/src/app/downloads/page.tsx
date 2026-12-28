import React from "react";
import type { Metadata } from "next";
import DownloadsHubClient from "@/components/public/DownloadsHubClient";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "مركز تحميل التطبيقات | Client Downloads Hub",
  description:
    "Install the offline-ready EduCloud ERP PWA and verified Android (.apk) and Windows (.exe) client apps for active subscribed institutions.",
};

export default function DownloadsPage() {
  return <DownloadsHubClient />;
}
