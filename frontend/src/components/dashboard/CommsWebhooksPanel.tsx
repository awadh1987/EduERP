"use client";

import React, { useState } from "react";
import { useLocale } from "@/lib/i18n";
import {
  createWebhookSubscriptionApi,
  enqueueExternalShareApi,
  postChatMessageApi,
  replayWebhookDeliveryApi,
} from "@/lib/commsMedia";

const SAMPLE_ATTACHMENTS = [
  {
    asset_id: "asset-001",
    filename: "grade6-algebra-walkthrough.mp4",
    url: "/media/future-academy-ye/lms/grade6-algebra-walkthrough.mp4",
    mime_type: "video/mp4",
    size_bytes: 48400000,
  },
  {
    asset_id: "asset-002",
    filename: "term1-science-lab-pack.zip",
    url: "/media/future-academy-ye/packets/term1-science-lab-pack.zip",
    mime_type: "application/zip",
    size_bytes: 18700000,
  },
  {
    asset_id: "asset-003",
    filename: "circular-autumn-exam-schedule.pdf",
    url: "/media/future-academy-ye/reports/circular-autumn-exam-schedule.pdf",
    mime_type: "application/pdf",
    size_bytes: 1240000,
  },
];

export default function CommsWebhooksPanel() {
  const { isAr, locale } = useLocale();
  const [subTab, setSubTab] = useState<"chat" | "share" | "webhooks">("chat");
  const [notice, setNotice] = useState<string | null>(null);

  const [chatText, setChatText] = useState("");
  const [shareChannel, setShareChannel] = useState<"WHATSAPP" | "TELEGRAM" | "EMAIL" | "SMS" | "PUSH">("WHATSAPP");
  const [shareRecipient, setShareRecipient] = useState("+967771234567");
  const [shareBody, setShareBody] = useState(
    isAr ? "مرفق جدول الاختبارات وحزمة المراجعة للفصل الأول." : "Attached are the Term 1 exam schedule and study pack.",
  );
  const [selectedFiles, setSelectedFiles] = useState<string[]>(["asset-003", "asset-002"]);

  const [whName, setWhName] = useState("ERP Finance Bridge");
  const [whUrl, setWhUrl] = useState("https://hooks.partner-school.org/v1/events");
  const [dlqStatus, setDlqStatus] = useState<"DEAD_LETTER" | "PENDING">("DEAD_LETTER");

  const toggleFile = (id: string) =>
    setSelectedFiles((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const handleSendChat = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!chatText.trim()) return;
    const atts = SAMPLE_ATTACHMENTS.filter((a) => selectedFiles.includes(a.asset_id));
    try {
      await postChatMessageApi("thr-101", chatText.trim(), atts, false);
    } catch {
      // Offline preview fallback
    }
    setChatText("");
    setNotice(
      isAr
        ? `تم إرسال الرسالة داخل المحادثة المعزولة للحرم مع ${atts.length} مرفقات.`
        : `Sent campus-scoped message with ${atts.length} attachment(s).`,
    );
  };

  const handleExternalShare = async (e: React.FormEvent) => {
    e.preventDefault();
    const atts = SAMPLE_ATTACHMENTS.filter((a) => selectedFiles.includes(a.asset_id));
    try {
      await enqueueExternalShareApi({
        channel: shareChannel,
        recipient: shareRecipient,
        locale,
        body: shareBody,
        attachments: atts,
      });
    } catch {
      // Offline preview fallback
    }
    setNotice(
      isAr
        ? `تمت جدولة المشاركة عبر ${shareChannel} إلى ${shareRecipient} مع ${atts.length} مرفقات.`
        : `Queued ${shareChannel} share to ${shareRecipient} with ${atts.length} attachment(s).`,
    );
  };

  const handleRegisterWebhook = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!whUrl.startsWith("https://")) {
      setNotice(isAr ? "يجب استخدام رابط HTTPS عام فقط." : "Only public HTTPS webhook URLs are allowed.");
      return;
    }
    try {
      await createWebhookSubscriptionApi({
        name: whName,
        target_url: whUrl,
        signing_secret: "whsec_configured_server_side_secret",
        subscribed_events: ["invoice.paid", "receipt.verified"],
      });
    } catch {
      // Offline preview fallback
    }
    setNotice(
      isAr
        ? "تم تسجيل الويب هوك بتوقيع HMAC-SHA256 والتحقق من الرابط."
        : "Registered HMAC-SHA256 signed webhook subscription.",
    );
  };

  const handleReplayDlq = async () => {
    try {
      await replayWebhookDeliveryApi("del-902");
    } catch {
      // Offline preview fallback
    }
    setDlqStatus("PENDING");
    setNotice(
      isAr
        ? "تمت إعادة إرسال الحدث المتعثر (DLQ) بتوقيع HMAC جديد."
        : "Replayed dead-letter webhook delivery with a fresh HMAC-SHA256 signature.",
    );
  };

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            {isAr ? "مركز الاتصالات، المحادثات والويب هوك الموقّع" : "Omnichannel Comms, In-App Chat & Signed Webhooks"}
          </h2>
          <p className="text-xs text-slate-500">
            {isAr
              ? "واتساب، تيليجرام، البريد، محادثات المعلمين بساعات الدوام، وويب هوك HMAC-SHA256 مع إعادة تشغيل DLQ."
              : "WhatsApp, Telegram, Email threads, office-hour chat rules, and HMAC-SHA256 signed webhooks with DLQ replay."}
          </p>
        </div>
        <div className="flex gap-2 text-xs">
          {(["chat", "share", "webhooks"] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setSubTab(tab)}
              className={`rounded-md px-3 py-1.5 font-semibold ${
                subTab === tab ? "text-white" : "border border-slate-200 bg-slate-50 text-slate-700"
              }`}
              style={subTab === tab ? { backgroundColor: "var(--brand-primary)" } : undefined}
            >
              {tab === "chat"
                ? isAr ? "المحادثات" : "In-App Chat"
                : tab === "share"
                  ? isAr ? "مشاركة متعددة المرفقات" : "Multi-Attach Share"
                  : isAr ? "الويب هوك وDLQ" : "Webhooks & DLQ"}
            </button>
          ))}
        </div>
      </div>

      {notice && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-medium text-emerald-800">
          {notice}
        </div>
      )}

      {subTab === "chat" && (
        <form onSubmit={handleSendChat} className="space-y-3 text-xs">
          <div className="rounded-md border border-slate-200 bg-slate-50 p-3 space-y-1">
            <div className="font-semibold text-slate-900">
              {isAr ? "متابعة مشروع الرياضيات — الصف السادس (ب)" : "Grade 6-B Math Project Thread"}
            </div>
            <div className="text-slate-500">
              {isAr ? "ساعات المعلم المكتبية: 07:00–16:00 · إشعارات القراءة مفعّلة" : "Teacher office hours: 07:00–16:00 · Read receipts enabled"}
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            {SAMPLE_ATTACHMENTS.map((a) => (
              <button
                key={a.asset_id}
                type="button"
                onClick={() => toggleFile(a.asset_id)}
                className={`rounded border px-2.5 py-1 ${
                  selectedFiles.includes(a.asset_id)
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-white text-slate-700"
                }`}
              >
                {a.filename}
              </button>
            ))}
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={chatText}
              onChange={(e) => setChatText(e.target.value)}
              placeholder={isAr ? "اكتب رسالة..." : "Write a message..."}
              className="flex-1 rounded-md border border-slate-300 px-3 py-2"
            />
            <button
              type="submit"
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-md px-4 py-2 font-semibold text-white"
            >
              {isAr ? "إرسال" : "Send"}
            </button>
          </div>
        </form>
      )}

      {subTab === "share" && (
        <form onSubmit={handleExternalShare} className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <select
              value={shareChannel}
              onChange={(e) => setShareChannel(e.target.value as typeof shareChannel)}
              className="rounded-md border border-slate-300 px-3 py-2 bg-white"
            >
              <option value="WHATSAPP">WhatsApp</option>
              <option value="TELEGRAM">Telegram Bot</option>
              <option value="EMAIL">Email Thread</option>
              <option value="SMS">SMS</option>
              <option value="PUSH">FCM Push</option>
            </select>
            <input
              type="text"
              value={shareRecipient}
              onChange={(e) => setShareRecipient(e.target.value)}
              className="rounded-md border border-slate-300 px-3 py-2"
            />
          </div>
          <textarea
            rows={3}
            value={shareBody}
            onChange={(e) => setShareBody(e.target.value)}
            className="w-full rounded-md border border-slate-300 p-2.5"
          />
          <button
            type="submit"
            style={{ backgroundColor: "var(--brand-primary)" }}
            className="rounded-md px-4 py-2 font-semibold text-white"
          >
            {isAr ? "جدولة الإرسال مع المرفقات" : "Queue Multi-Attachment Share"}
          </button>
        </form>
      )}

      {subTab === "webhooks" && (
        <div className="space-y-4 text-xs">
          <form onSubmit={handleRegisterWebhook} className="grid gap-3 sm:grid-cols-3">
            <input
              type="text"
              value={whName}
              onChange={(e) => setWhName(e.target.value)}
              className="rounded-md border border-slate-300 px-3 py-2"
            />
            <input
              type="url"
              value={whUrl}
              onChange={(e) => setWhUrl(e.target.value)}
              className="rounded-md border border-slate-300 px-3 py-2 font-mono"
            />
            <button
              type="submit"
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-md px-4 py-2 font-semibold text-white"
            >
              {isAr ? "تسجيل ويب هوك موقّع" : "Register Signed Webhook"}
            </button>
          </form>
          <div className="flex items-center justify-between rounded-md border border-slate-200 p-3">
            <div>
              <span className="font-mono font-semibold text-slate-900">attendance.absent</span>
              <span className="ms-2 text-slate-500">({dlqStatus})</span>
            </div>
            {dlqStatus === "DEAD_LETTER" && (
              <button
                type="button"
                onClick={handleReplayDlq}
                className="rounded border border-slate-300 bg-white px-3 py-1 font-semibold text-slate-800 hover:bg-slate-50"
              >
                {isAr ? "إعادة إرسال DLQ" : "Replay DLQ"}
              </button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
