"use client";

import React, { useEffect, useRef, useState } from "react";

export interface PreviewableDocument {
  id: string;
  title_en: string;
  title_ar: string;
  resource_type?: string;
  original_filename?: string | null;
  mime_type?: string | null;
  page_count?: number | null;
  is_downloadable?: boolean;
  stream_url?: string | null;
  external_url?: string | null;
  cover_image_url?: string | null;
}

interface BookDocumentPreviewModalProps {
  open: boolean;
  doc: PreviewableDocument | null;
  isAr: boolean;
  allowDownloadOverride?: boolean;
  onClose: () => void;
}

export default function BookDocumentPreviewModal({
  open,
  doc,
  isAr,
  allowDownloadOverride = false,
  onClose,
}: BookDocumentPreviewModalProps) {
  const [zoom, setZoom] = useState(100);
  const [page, setPage] = useState(1);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (open) {
      setZoom(100);
      setPage(1);
    }
  }, [open, doc?.id]);

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || !doc) return null;

  const title = isAr ? doc.title_ar || doc.title_en : doc.title_en || doc.title_ar;
  const mime = (doc.mime_type || "").toLowerCase();
  const isPdf = mime === "application/pdf" || (doc.original_filename || "").toLowerCase().endsWith(".pdf");
  const isImage = mime.startsWith("image/");
  const isAudio = mime.startsWith("audio/");
  const totalPages = doc.page_count && doc.page_count > 0 ? doc.page_count : null;
  const canDownload = Boolean(allowDownloadOverride || doc.is_downloadable !== false);

  const streamUrl = doc.stream_url || "";
  const pdfToolbarParam = canDownload ? "" : "toolbar=0&";
  const pdfPreviewSrc = streamUrl
    ? `${streamUrl}#${pdfToolbarParam}page=${page}&zoom=${zoom}&view=FitH`
    : "";
  const downloadHref = streamUrl
    ? `${streamUrl}${streamUrl.includes("?") ? "&" : "?"}download=true`
    : doc.external_url || "#";

  async function toggleFullscreen() {
    if (!containerRef.current) return;
    try {
      if (!document.fullscreenElement) {
        await containerRef.current.requestFullscreen();
        setIsFullscreen(true);
      } else {
        await document.exitFullscreen();
        setIsFullscreen(false);
      }
    } catch {
      setIsFullscreen((prev) => !prev);
    }
  }

  return (
    <div
      dir={isAr ? "rtl" : "ltr"}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-3 backdrop-blur-sm sm:p-5"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={containerRef}
        className={`flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900 ${
          isFullscreen ? "h-screen w-screen rounded-none" : "h-[88vh] w-full max-w-6xl"
        }`}
      >
        {/* Top Interactive Reader Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3 dark:border-slate-700 dark:bg-slate-800/80">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-sm font-bold text-white">
              {isPdf ? "📖" : isImage ? "🖼️" : isAudio ? "🎧" : "📄"}
            </span>
            <div className="min-w-0">
              <h3 className="truncate text-sm font-extrabold text-slate-900 dark:text-white">{title}</h3>
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                {doc.resource_type && (
                  <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono font-semibold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                    {doc.resource_type}
                  </span>
                )}
                {doc.original_filename && <span className="truncate font-mono">{doc.original_filename}</span>}
                {totalPages && (
                  <span>
                    {isAr ? `${totalPages} صفحة` : `${totalPages} pages`}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            {/* Page Navigation (PDF) */}
            {isPdf && streamUrl && (
              <div className="flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2 py-1 dark:border-slate-700 dark:bg-slate-900">
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  disabled={page <= 1}
                  className="rounded px-1.5 py-0.5 font-bold hover:bg-slate-100 disabled:opacity-40 dark:hover:bg-slate-800"
                  title={isAr ? "الصفحة السابقة" : "Previous Page"}
                >
                  ◀
                </button>
                <span className="px-1 font-mono text-[11px] font-semibold">
                  {isAr ? `ص ${page}` : `P ${page}`}
                  {totalPages ? ` / ${totalPages}` : ""}
                </span>
                <button
                  type="button"
                  onClick={() => setPage((p) => (totalPages ? Math.min(totalPages, p + 1) : p + 1))}
                  disabled={Boolean(totalPages && page >= totalPages)}
                  className="rounded px-1.5 py-0.5 font-bold hover:bg-slate-100 disabled:opacity-40 dark:hover:bg-slate-800"
                  title={isAr ? "الصفحة التالية" : "Next Page"}
                >
                  ▶
                </button>
              </div>
            )}

            {/* Zoom Controls */}
            {(isPdf || isImage) && streamUrl && (
              <div className="flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2 py-1 dark:border-slate-700 dark:bg-slate-900">
                <button
                  type="button"
                  onClick={() => setZoom((z) => Math.max(50, z - 20))}
                  className="rounded px-1.5 py-0.5 font-bold hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  −
                </button>
                <span className="w-11 text-center font-mono text-[11px] font-semibold">{zoom}%</span>
                <button
                  type="button"
                  onClick={() => setZoom((z) => Math.min(220, z + 20))}
                  className="rounded px-1.5 py-0.5 font-bold hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  +
                </button>
              </div>
            )}

            {/* Fullscreen Toggle */}
            <button
              type="button"
              onClick={toggleFullscreen}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
            >
              {isFullscreen ? (isAr ? "تصغير" : "Exit Full") : isAr ? "ملء الشاشة" : "Fullscreen"}
            </button>

            {/* Download Toggle (strictly respects permissions) */}
            {canDownload && (streamUrl || doc.external_url) ? (
              <a
                href={downloadHref}
                download={Boolean(streamUrl)}
                target={doc.external_url ? "_blank" : undefined}
                rel="noreferrer"
                className="rounded-xl bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500"
              >
                {isAr ? "تحميل" : "Download"}
              </a>
            ) : (
              <span className="rounded-xl border border-amber-300 bg-amber-50 px-2.5 py-1.5 font-semibold text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200">
                {isAr ? "للقراءة فقط" : "Read-Only"}
              </span>
            )}

            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 font-bold text-slate-600 hover:bg-rose-50 hover:text-rose-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
            >
              ✕
            </button>
          </div>
        </div>

        {/* Interactive Content Canvas */}
        <div className="relative flex-1 overflow-auto bg-slate-100 dark:bg-slate-950">
          {doc.external_url && !streamUrl ? (
            <div className="flex h-full flex-col items-center justify-center gap-4 p-8 text-center">
              <div className="text-4xl">🌐</div>
              <div className="max-w-lg text-sm font-bold text-slate-800 dark:text-slate-100">{title}</div>
              <a
                href={doc.external_url}
                target="_blank"
                rel="noreferrer"
                className="rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-bold text-white hover:bg-indigo-500"
              >
                {isAr ? "فتح الرابط التعليمي الخارجي ↗" : "Open External Resource ↗"}
              </a>
            </div>
          ) : isPdf && streamUrl ? (
            <iframe
              key={`${doc.id}-${page}-${zoom}`}
              src={pdfPreviewSrc}
              title={title}
              className="h-full w-full border-0 bg-white"
            />
          ) : isImage && streamUrl ? (
            <div className="flex min-h-full items-center justify-center p-6">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={streamUrl}
                alt={title}
                style={{ width: `${zoom}%`, maxWidth: "none" }}
                className="rounded-xl border border-slate-200 bg-white shadow-lg"
              />
            </div>
          ) : isAudio && streamUrl ? (
            <div className="flex h-full flex-col items-center justify-center gap-5 p-8">
              <div className="text-5xl">🎧</div>
              <div className="text-base font-bold text-slate-800 dark:text-slate-100">{title}</div>
              <audio controls src={streamUrl} className="w-full max-w-md" />
            </div>
          ) : (
            <div className="flex h-full flex-col items-center justify-center gap-4 p-8 text-center">
              <div className="text-5xl">📑</div>
              <div className="text-sm font-bold text-slate-800 dark:text-slate-100">{title}</div>
              <p className="max-w-md text-xs text-slate-500 dark:text-slate-400">
                {isAr
                  ? "هذا التنسيق (DOCX / PPTX / EPUB) جاهز للفتح أو التحميل مباشرة عبر المتصفح."
                  : "This document format (DOCX / PPTX / EPUB) is ready to open or download directly."}
              </p>
              {canDownload && streamUrl && (
                <a
                  href={downloadHref}
                  download
                  className="rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-bold text-white hover:bg-indigo-500"
                >
                  {isAr ? "تحميل الملف" : "Download File"}
                </a>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
