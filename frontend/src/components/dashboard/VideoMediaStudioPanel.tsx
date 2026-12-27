"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
} from "@/components/shared/CrudPrimitives";

export interface VideoChapter {
  time_seconds: number;
  title_en: string;
  title_ar: string;
}

export interface MediaStudioVideo {
  id: string;
  campus_id: string | null;
  subject_id: string | null;
  subject_code?: string | null;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  subject_color_hex?: string | null;
  grade_id: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  teacher_id: string | null;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
  title_en: string;
  title_ar: string;
  description_en: string | null;
  description_ar: string | null;
  source_type: "UPLOAD_MP4" | "HLS_STREAM" | "YOUTUBE" | "VIMEO";
  storage_path: string | null;
  external_url: string | null;
  original_filename: string | null;
  mime_type: string | null;
  size_bytes: number;
  thumbnail_url: string | null;
  duration_seconds: number;
  chapters_json: VideoChapter[];
  subtitle_path: string | null;
  transcript_text: string | null;
  visibility: "ADMIN_ONLY" | "TEACHER_ONLY" | "STUDENT_PARENT" | "PUBLIC";
  view_count: number;
  total_watch_seconds: number;
  is_published: boolean;
  stream_url: string | null;
  subtitle_url: string | null;
  thumbnail_stream_url: string | null;
  created_at: string;
}

export function formatVideoDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds || 0));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function buildExternalVideoEmbedUrl(
  sourceType: string,
  externalUrl: string | null,
): string | null {
  if (!externalUrl || !/^https:\/\//i.test(externalUrl)) return null;
  if (sourceType === "YOUTUBE") {
    const match = externalUrl.match(
      /(?:youtube\.com\/(?:watch\?v=|embed\/|shorts\/)|youtu\.be\/)([A-Za-z0-9_-]{6,20})/,
    );
    if (match?.[1]) {
      return `https://www.youtube-nocookie.com/embed/${match[1]}?rel=0`;
    }
  }
  if (sourceType === "VIMEO") {
    const match = externalUrl.match(/vimeo\.com\/(?:video\/)?(\d{5,15})/);
    if (match?.[1]) {
      return `https://player.vimeo.com/video/${match[1]}`;
    }
  }
  return null;
}

interface VideoMediaStudioPanelProps {
  campusId?: string;
  onSelectVideoForCourse?: (video: MediaStudioVideo) => void;
}

export default function VideoMediaStudioPanel({
  campusId,
  onSelectVideoForCourse,
}: VideoMediaStudioPanelProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [videos, setVideos] = useState<MediaStudioVideo[]>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [grades, setGrades] = useState<Array<Record<string, unknown>>>([]);
  const [staff, setStaff] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [search, setSearch] = useState("");
  const [subjectFilter, setSubjectFilter] = useState("");
  const [gradeFilter, setGradeFilter] = useState("");
  const [teacherFilter, setTeacherFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");

  // Upload / Link Modal
  const [modalOpen, setModalOpen] = useState(false);
  const [modalMode, setModalMode] = useState<"upload" | "link" | "edit">("upload");
  const [editingVideo, setEditingVideo] = useState<MediaStudioVideo | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const [videoFile, setVideoFile] = useState<File | null>(null);
  const [thumbFile, setThumbFile] = useState<File | null>(null);
  const [subtitleFile, setSubtitleFile] = useState<File | null>(null);
  const [form, setForm] = useState({
    title_en: "",
    title_ar: "",
    description_en: "",
    description_ar: "",
    subject_id: "",
    grade_id: "",
    teacher_id: "",
    source_type: "YOUTUBE" as "HLS_STREAM" | "YOUTUBE" | "VIMEO",
    external_url: "",
    duration_seconds: 0,
    transcript_text: "",
    visibility: "STUDENT_PARENT" as "ADMIN_ONLY" | "TEACHER_ONLY" | "STUDENT_PARENT" | "PUBLIC",
    is_published: true,
  });
  const [chapters, setChapters] = useState<VideoChapter[]>([]);
  const [newChapter, setNewChapter] = useState({ time_seconds: 0, title_en: "", title_ar: "" });

  // Preview Player Modal
  const [playingVideo, setPlayingVideo] = useState<MediaStudioVideo | null>(null);
  const videoElRef = useRef<HTMLVideoElement | null>(null);

  // Delete confirmation
  const [deleting, setDeleting] = useState<MediaStudioVideo | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (subjectFilter) qs.set("subject_id", subjectFilter);
      if (gradeFilter) qs.set("grade_id", gradeFilter);
      if (teacherFilter) qs.set("teacher_id", teacherFilter);
      if (sourceFilter) qs.set("source_type", sourceFilter);
      if (search.trim()) qs.set("search", search.trim());

      const [vids, subs, progs, staffRows] = await Promise.all([
        clientApiFetch<MediaStudioVideo[]>(
          `/api/v1/lms/videos${qs.toString() ? `?${qs.toString()}` : ""}`,
          { locale },
        ),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/staff", { locale }).catch(() => []),
      ]);
      setVideos(Array.isArray(vids) ? vids : []);
      setSubjects(Array.isArray(subs) ? subs : []);
      setGrades(Array.isArray(progs) ? progs : []);
      setStaff(Array.isArray(staffRows) ? staffRows : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load Video Media Studio.");
    } finally {
      setLoading(false);
    }
  }, [locale, subjectFilter, gradeFilter, teacherFilter, sourceFilter, search]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  function openCreateModal(mode: "upload" | "link") {
    setEditingVideo(null);
    setModalMode(mode);
    setModalErr(null);
    setVideoFile(null);
    setThumbFile(null);
    setSubtitleFile(null);
    setChapters([]);
    setNewChapter({ time_seconds: 0, title_en: "", title_ar: "" });
    setForm({
      title_en: "",
      title_ar: "",
      description_en: "",
      description_ar: "",
      subject_id: subjectFilter || "",
      grade_id: gradeFilter || "",
      teacher_id: "",
      source_type: "YOUTUBE",
      external_url: "",
      duration_seconds: 0,
      transcript_text: "",
      visibility: "STUDENT_PARENT",
      is_published: true,
    });
    setModalOpen(true);
  }

  function openEditModal(v: MediaStudioVideo) {
    setEditingVideo(v);
    setModalMode("edit");
    setModalErr(null);
    setVideoFile(null);
    setThumbFile(null);
    setSubtitleFile(null);
    setChapters(Array.isArray(v.chapters_json) ? v.chapters_json : []);
    setNewChapter({ time_seconds: 0, title_en: "", title_ar: "" });
    setForm({
      title_en: v.title_en,
      title_ar: v.title_ar,
      description_en: v.description_en || "",
      description_ar: v.description_ar || "",
      subject_id: v.subject_id || "",
      grade_id: v.grade_id || "",
      teacher_id: v.teacher_id || "",
      source_type: v.source_type === "UPLOAD_MP4" ? "HLS_STREAM" : v.source_type,
      external_url: v.external_url || "",
      duration_seconds: v.duration_seconds || 0,
      transcript_text: v.transcript_text || "",
      visibility: v.visibility,
      is_published: v.is_published,
    });
    setModalOpen(true);
  }

  function addChapter() {
    if (!newChapter.title_en.trim() && !newChapter.title_ar.trim()) return;
    const item: VideoChapter = {
      time_seconds: Math.max(0, Number(newChapter.time_seconds) || 0),
      title_en: (newChapter.title_en.trim() || newChapter.title_ar.trim()),
      title_ar: (newChapter.title_ar.trim() || newChapter.title_en.trim()),
    };
    setChapters((prev) => [...prev, item].sort((a, b) => a.time_seconds - b.time_seconds));
    setNewChapter({ time_seconds: item.time_seconds + 60, title_en: "", title_ar: "" });
  }

  async function handleSaveVideo() {
    setBusy(true);
    setModalErr(null);
    setNotice(null);
    try {
      if (modalMode === "upload") {
        if (!videoFile) {
          setModalErr(isAr ? "يرجى اختيار ملف فيديو MP4 أو WebM." : "Please select an MP4 or WebM video file.");
          setBusy(false);
          return;
        }
        const fd = new FormData();
        fd.append("file", videoFile);
        fd.append("title_en", form.title_en.trim());
        fd.append("title_ar", (form.title_ar.trim() || form.title_en.trim()));
        if (form.description_en.trim()) fd.append("description_en", form.description_en.trim());
        if (form.description_ar.trim()) fd.append("description_ar", form.description_ar.trim());
        if (form.subject_id) fd.append("subject_id", form.subject_id);
        if (form.grade_id) fd.append("grade_id", form.grade_id);
        if (form.teacher_id) fd.append("teacher_id", form.teacher_id);
        if (campusId) fd.append("campus_id", campusId);
        fd.append("duration_seconds", String(Math.max(0, Number(form.duration_seconds) || 0)));
        fd.append("chapters_json", JSON.stringify(chapters));
        if (form.transcript_text.trim()) fd.append("transcript_text", form.transcript_text.trim());
        fd.append("visibility", form.visibility);
        fd.append("is_published", String(form.is_published));
        if (thumbFile) fd.append("thumbnail", thumbFile);
        if (subtitleFile) fd.append("subtitle", subtitleFile);

        await clientApiFetch("/api/v1/lms/videos/upload", {
          method: "POST",
          locale,
          body: fd,
        });
        setNotice(isAr ? "تم رفع الفيديو بنجاح إلى استوديو الوسائط." : "Video uploaded successfully to Media Studio.");
      } else if (modalMode === "link") {
        const created = await clientApiFetch<MediaStudioVideo>("/api/v1/lms/videos", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: campusId || undefined,
            subject_id: form.subject_id || undefined,
            grade_id: form.grade_id || undefined,
            teacher_id: form.teacher_id || undefined,
            title_en: form.title_en.trim(),
            title_ar: form.title_ar.trim() || form.title_en.trim(),
            description_en: form.description_en.trim() || undefined,
            description_ar: form.description_ar.trim() || undefined,
            source_type: form.source_type,
            external_url: form.external_url.trim(),
            duration_seconds: Math.max(0, Number(form.duration_seconds) || 0),
            chapters_json: chapters,
            transcript_text: form.transcript_text.trim() || undefined,
            visibility: form.visibility,
            is_published: form.is_published,
          }),
        });
        if ((thumbFile || subtitleFile) && created?.id) {
          const afd = new FormData();
          if (thumbFile) afd.append("thumbnail", thumbFile);
          if (subtitleFile) afd.append("subtitle", subtitleFile);
          await clientApiFetch(`/api/v1/lms/videos/${created.id}/assets`, {
            method: "POST",
            locale,
            body: afd,
          });
        }
        setNotice(isAr ? "تم ربط الفيديو الخارجي بنجاح." : "External video stream registered.");
      } else if (editingVideo) {
        await clientApiFetch(`/api/v1/lms/videos/${editingVideo.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            subject_id: form.subject_id || null,
            grade_id: form.grade_id || null,
            teacher_id: form.teacher_id || undefined,
            title_en: form.title_en.trim(),
            title_ar: form.title_ar.trim() || form.title_en.trim(),
            description_en: form.description_en.trim() || null,
            description_ar: form.description_ar.trim() || null,
            external_url: editingVideo.source_type !== "UPLOAD_MP4" ? form.external_url.trim() || undefined : undefined,
            duration_seconds: Math.max(0, Number(form.duration_seconds) || 0),
            chapters_json: chapters,
            transcript_text: form.transcript_text.trim() || null,
            visibility: form.visibility,
            is_published: form.is_published,
          }),
        });
        if (thumbFile || subtitleFile) {
          const afd = new FormData();
          if (thumbFile) afd.append("thumbnail", thumbFile);
          if (subtitleFile) afd.append("subtitle", subtitleFile);
          await clientApiFetch(`/api/v1/lms/videos/${editingVideo.id}/assets`, {
            method: "POST",
            locale,
            body: afd,
          });
        }
        setNotice(isAr ? "تم تحديث بيانات الفيديو والفصول." : "Video metadata & chapters updated.");
      }
      setModalOpen(false);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save video.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/lms/videos/${deleting.id}`, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم حذف الفيديو من الاستوديو." : "Video deleted from Media Studio.");
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete video.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  function jumpToChapter(timeSeconds: number) {
    if (videoElRef.current) {
      videoElRef.current.currentTime = timeSeconds;
      videoElRef.current.play().catch(() => {});
    }
  }

  const totalWatchMins = useMemo(
    () => Math.round(videos.reduce((acc, v) => acc + (v.total_watch_seconds || 0), 0) / 60),
    [videos],
  );
  const totalViews = useMemo(
    () => videos.reduce((acc, v) => acc + (v.view_count || 0), 0),
    [videos],
  );

  return (
    <div className="space-y-5">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* KPI Strip */}
      <div className="grid gap-3 sm:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] font-semibold text-slate-500">{isAr ? "إجمالي الفيديوهات" : "Total Videos"}</div>
          <div className="mt-1 text-2xl font-extrabold text-slate-900 dark:text-white tabular-nums">{videos.length}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] font-semibold text-slate-500">{isAr ? "مرفوعة محلياً (MP4/WebM)" : "Self-Hosted MP4/WebM"}</div>
          <div className="mt-1 text-2xl font-extrabold text-indigo-600 tabular-nums">
            {videos.filter((v) => v.source_type === "UPLOAD_MP4").length}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] font-semibold text-slate-500">{isAr ? "إجمالي المشاهدات" : "Total Views"}</div>
          <div className="mt-1 text-2xl font-extrabold text-emerald-600 tabular-nums">{totalViews}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] font-semibold text-slate-500">{isAr ? "دقائق المشاهدة" : "Watch Time (mins)"}</div>
          <div className="mt-1 text-2xl font-extrabold text-amber-600 tabular-nums">{totalWatchMins}</div>
        </div>
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex-1 min-w-[260px]">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "استوديو الوسائط والفيديو التعليمي" : "Video Media Studio"}
            totalCount={videos.length}
            search={search}
            onSearchChange={setSearch}
            addLabelAr="رفع فيديو MP4/WebM"
            addLabelEn="Upload Video (MP4/WebM)"
            onAdd={() => openCreateModal("upload")}
            onRefresh={loadData}
          />
        </div>
        <button
          type="button"
          onClick={() => openCreateModal("link")}
          className="rounded-xl border border-indigo-300 bg-indigo-50 px-3.5 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-200"
        >
          {isAr ? "+ ربط YouTube / Vimeo / HLS" : "+ Link YouTube / Vimeo / HLS"}
        </button>
      </div>

      {/* Filter Row */}
      <div className="grid gap-2.5 rounded-2xl border border-slate-200 bg-white p-3.5 text-xs dark:border-white/10 dark:bg-slate-900 sm:grid-cols-4">
        <select
          value={subjectFilter}
          onChange={(e) => setSubjectFilter(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10 dark:bg-slate-950"
        >
          <option value="">{terms.allSubjects}</option>
          {subjects.map((s) => (
            <option key={String(s.id)} value={String(s.id)}>
              {String(isAr ? s.name_ar : s.name_en)}
            </option>
          ))}
        </select>
        <select
          value={gradeFilter}
          onChange={(e) => setGradeFilter(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10 dark:bg-slate-950"
        >
          <option value="">{terms.allPrograms}</option>
          {grades.map((g) => (
            <option key={String(g.id)} value={String(g.id)}>
              {String(isAr ? g.name_ar : g.name_en)}
            </option>
          ))}
        </select>
        <select
          value={teacherFilter}
          onChange={(e) => setTeacherFilter(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10 dark:bg-slate-950"
        >
          <option value="">{terms.allInstructors}</option>
          {staff.map((st) => (
            <option key={String(st.user_id || st.id)} value={String(st.user_id || st.id)}>
              {String(isAr ? st.full_name_ar || st.full_name_en : st.full_name_en)}
            </option>
          ))}
        </select>
        <select
          value={sourceFilter}
          onChange={(e) => setSourceFilter(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10 dark:bg-slate-950"
        >
          <option value="">{isAr ? "كل المصادر" : "All Sources"}</option>
          <option value="UPLOAD_MP4">UPLOAD_MP4 (MP4/WebM)</option>
          <option value="YOUTUBE">YOUTUBE</option>
          <option value="VIMEO">VIMEO</option>
          <option value="HLS_STREAM">HLS_STREAM</option>
        </select>
      </div>

      {/* Video Cards Grid */}
      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري تحميل مكتبة الفيديو..." : "Loading Video Media Studio..."}
        </div>
      ) : videos.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لا توجد فيديوهات مسجلة بعد"
          titleEn="No Videos in Media Studio Yet"
          descAr="ارفع فيديو MP4/WebM أو اربط بث YouTube/Vimeo/HLS."
          descEn="Upload an MP4/WebM file or link a YouTube/Vimeo/HLS stream."
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {videos.map((v) => (
            <div
              key={v.id}
              className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs transition hover:shadow-md dark:border-white/10 dark:bg-slate-900"
            >
              {/* Thumbnail / Preview Banner */}
              <div
                onClick={() => setPlayingVideo(v)}
                className="relative flex h-40 cursor-pointer items-center justify-center overflow-hidden bg-slate-900"
              >
                {v.thumbnail_stream_url ? (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img
                    src={v.thumbnail_stream_url}
                    alt={isAr ? v.title_ar : v.title_en}
                    className="h-full w-full object-cover opacity-85 transition hover:scale-105"
                  />
                ) : (
                  <div className="flex flex-col items-center gap-1 text-slate-300">
                    <span className="text-4xl">🎬</span>
                    <span className="font-mono text-[10px] uppercase tracking-wider">{v.source_type}</span>
                  </div>
                )}
                <span className="absolute bottom-2 end-2 rounded-md bg-black/75 px-2 py-0.5 font-mono text-[11px] font-bold text-white">
                  {formatVideoDuration(v.duration_seconds)}
                </span>
                <span className="absolute top-2 start-2 rounded-full bg-indigo-600/90 px-2.5 py-0.5 text-[10px] font-bold text-white">
                  {v.source_type}
                </span>
                {v.chapters_json?.length > 0 && (
                  <span className="absolute top-2 end-2 rounded-full bg-emerald-600/90 px-2 py-0.5 text-[10px] font-bold text-white">
                    {v.chapters_json.length} {isAr ? "فصول" : "ch"}
                  </span>
                )}
              </div>

              {/* Card Body */}
              <div className="flex flex-1 flex-col p-4 text-xs">
                <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                  {v.subject_name_en && (
                    <span
                      style={{ backgroundColor: `${v.subject_color_hex || "#4F46E5"}20`, color: v.subject_color_hex || "#4F46E5" }}
                      className="rounded-full px-2 py-0.5 font-bold"
                    >
                      {isAr ? v.subject_name_ar || v.subject_name_en : v.subject_name_en}
                    </span>
                  )}
                  {v.grade_name_en && (
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      {isAr ? v.grade_name_ar || v.grade_name_en : v.grade_name_en}
                    </span>
                  )}
                  <span className="rounded-full bg-amber-50 px-2 py-0.5 font-mono text-[10px] text-amber-800 dark:bg-amber-500/15 dark:text-amber-200">
                    {v.visibility}
                  </span>
                </div>

                <h3 className="mt-2 line-clamp-2 text-sm font-bold text-slate-900 dark:text-white">
                  {isAr ? v.title_ar : v.title_en}
                </h3>
                {(v.description_en || v.description_ar) && (
                  <p className="mt-1 line-clamp-2 text-slate-500 dark:text-slate-400">
                    {isAr ? v.description_ar || v.description_en : v.description_en || v.description_ar}
                  </p>
                )}

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-[11px] text-slate-500 dark:border-white/10">
                  <span>{isAr ? v.teacher_name_ar || v.teacher_name_en || "—" : v.teacher_name_en || "—"}</span>
                  <span className="font-mono">
                    👁 {v.view_count} · {v.subtitle_url ? "CC" : ""}
                  </span>
                </div>

                <div className="mt-3 flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    onClick={() => setPlayingVideo(v)}
                    className="flex-1 rounded-xl bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500"
                  >
                    {isAr ? "▶ تشغيل ومعاينة" : "▶ Play"}
                  </button>
                  {onSelectVideoForCourse && (
                    <button
                      type="button"
                      onClick={() => onSelectVideoForCourse(v)}
                      className="rounded-xl bg-emerald-600 px-2.5 py-1.5 font-bold text-white hover:bg-emerald-500"
                    >
                      {isAr ? "إرفاق" : "Attach"}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => openEditModal(v)}
                    className="rounded-xl border border-slate-200 px-2.5 py-1.5 font-semibold hover:bg-slate-50 dark:border-white/10 dark:hover:bg-slate-800"
                  >
                    {isAr ? "تعديل" : "Edit"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleting(v)}
                    className="rounded-xl border border-rose-200 px-2.5 py-1.5 font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-500/30 dark:text-rose-300"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Upload / Link / Edit Modal */}
      <CrudModal
        open={modalOpen}
        isAr={isAr}
        title={
          modalMode === "upload"
            ? isAr
              ? "رفع فيديو تعليمي (MP4 / WebM)"
              : "Upload Video (MP4 / WebM)"
            : modalMode === "link"
              ? isAr
                ? "ربط فيديو خارجي (YouTube / Vimeo / HLS)"
                : "Register External Video Stream"
              : isAr
                ? "تعديل بيانات الفيديو والفصول والترجمة"
                : "Edit Video, Chapters & Subtitles"
        }
        onClose={() => setModalOpen(false)}
        onSubmit={handleSaveVideo}
        busy={busy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              required
              value={form.title_en}
              onChange={(e) => setForm({ ...form, title_en: e.target.value })}
              placeholder={isAr ? "عنوان الفيديو (إنجليزي)" : "Video Title (EN)"}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <input
              required
              dir="rtl"
              value={form.title_ar}
              onChange={(e) => setForm({ ...form, title_ar: e.target.value })}
              placeholder="عنوان الفيديو (عربي)"
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
          </div>

          {modalMode === "upload" && (
            <div className="rounded-xl border border-dashed border-indigo-300 bg-indigo-50/40 p-3 dark:border-indigo-500/40 dark:bg-indigo-500/5">
              <label className="block font-bold text-slate-800 dark:text-slate-200">
                {isAr ? "ملف الفيديو (MP4 أو WebM — فحص Magic Bytes تلقائي)" : "Video File (MP4 or WebM — Magic-Byte Validated)"}
              </label>
              <input
                type="file"
                accept="video/mp4,video/webm,.mp4,.webm"
                onChange={(e) => setVideoFile(e.target.files?.[0] || null)}
                className="mt-2 w-full text-xs"
              />
            </div>
          )}

          {(modalMode === "link" || (modalMode === "edit" && editingVideo?.source_type !== "UPLOAD_MP4")) && (
            <div className="grid gap-3 sm:grid-cols-3">
              <select
                value={form.source_type}
                disabled={modalMode === "edit"}
                onChange={(e) => setForm({ ...form, source_type: e.target.value as typeof form.source_type })}
                className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              >
                <option value="YOUTUBE">YOUTUBE</option>
                <option value="VIMEO">VIMEO</option>
                <option value="HLS_STREAM">HLS_STREAM (.m3u8)</option>
              </select>
              <input
                required
                dir="ltr"
                value={form.external_url}
                onChange={(e) => setForm({ ...form, external_url: e.target.value })}
                placeholder="https://www.youtube.com/watch?v=... or https://cdn.../playlist.m3u8"
                className="sm:col-span-2 rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
              />
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-3">
            <select
              value={form.subject_id}
              onChange={(e) => setForm({ ...form, subject_id: e.target.value })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "المادة (اختياري)" : "Subject (Optional)"}</option>
              {subjects.map((s) => (
                <option key={String(s.id)} value={String(s.id)}>
                  {String(isAr ? s.name_ar : s.name_en)}
                </option>
              ))}
            </select>
            <select
              value={form.grade_id}
              onChange={(e) => setForm({ ...form, grade_id: e.target.value })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{terms.programSingular} ({isAr ? "اختياري" : "Optional"})</option>
              {grades.map((g) => (
                <option key={String(g.id)} value={String(g.id)}>
                  {String(isAr ? g.name_ar : g.name_en)}
                </option>
              ))}
            </select>
            <select
              value={form.visibility}
              onChange={(e) => setForm({ ...form, visibility: e.target.value as typeof form.visibility })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="STUDENT_PARENT">STUDENT_PARENT</option>
              <option value="TEACHER_ONLY">TEACHER_ONLY</option>
              <option value="ADMIN_ONLY">ADMIN_ONLY</option>
              <option value="PUBLIC">PUBLIC</option>
            </select>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <input
              type="number"
              min={0}
              value={form.duration_seconds}
              onChange={(e) => setForm({ ...form, duration_seconds: Number(e.target.value) || 0 })}
              placeholder={isAr ? "المدة بالثواني" : "Duration (seconds)"}
              className="rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
            />
            <div>
              <label className="block text-[10px] font-semibold text-slate-500">
                {isAr ? "صورة مصغرة (PNG/JPG/WebP)" : "Thumbnail (PNG/JPG/WebP)"}
              </label>
              <input
                type="file"
                accept="image/png,image/jpeg,image/webp"
                onChange={(e) => setThumbFile(e.target.files?.[0] || null)}
                className="mt-1 w-full text-[11px]"
              />
            </div>
            <div>
              <label className="block text-[10px] font-semibold text-slate-500">
                {isAr ? "ملف ترجمة (.vtt / .srt)" : "Subtitles (.vtt / .srt)"}
              </label>
              <input
                type="file"
                accept=".vtt,.srt,text/vtt"
                onChange={(e) => setSubtitleFile(e.target.files?.[0] || null)}
                className="mt-1 w-full text-[11px]"
              />
            </div>
          </div>

          {/* Chapters Editor */}
          <div className="rounded-xl border border-slate-200 p-3 dark:border-white/10">
            <div className="font-bold text-slate-800 dark:text-slate-200">
              {isAr ? "فواصل الفصول (Chapter Timestamps)" : "Chapter Markers"}
            </div>
            <div className="mt-2 grid gap-2 sm:grid-cols-4">
              <input
                type="number"
                min={0}
                value={newChapter.time_seconds}
                onChange={(e) => setNewChapter({ ...newChapter, time_seconds: Number(e.target.value) || 0 })}
                placeholder="Sec (e.g. 90)"
                className="rounded-lg border px-2.5 py-1.5 font-mono dark:border-white/10 dark:bg-slate-950"
              />
              <input
                value={newChapter.title_en}
                onChange={(e) => setNewChapter({ ...newChapter, title_en: e.target.value })}
                placeholder="Chapter Title (EN)"
                className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
              <input
                dir="rtl"
                value={newChapter.title_ar}
                onChange={(e) => setNewChapter({ ...newChapter, title_ar: e.target.value })}
                placeholder="عنوان الفصل (عربي)"
                className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
              <button
                type="button"
                onClick={addChapter}
                className="rounded-lg bg-slate-800 px-3 py-1.5 font-bold text-white hover:bg-slate-700"
              >
                {isAr ? "+ إضافة فصل" : "+ Add Chapter"}
              </button>
            </div>
            {chapters.length > 0 && (
              <div className="mt-2 space-y-1">
                {chapters.map((ch, idx) => (
                  <div key={`${ch.time_seconds}-${idx}`} className="flex items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1 dark:bg-slate-800">
                    <span>
                      <strong className="font-mono text-indigo-600">{formatVideoDuration(ch.time_seconds)}</strong> —{" "}
                      {isAr ? ch.title_ar : ch.title_en}
                    </span>
                    <button
                      type="button"
                      onClick={() => setChapters((prev) => prev.filter((_, i) => i !== idx))}
                      className="text-rose-600 hover:underline"
                    >
                      ✕
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <textarea
            rows={2}
            value={form.transcript_text}
            onChange={(e) => setForm({ ...form, transcript_text: e.target.value })}
            placeholder={isAr ? "النص الكامل أو ملخص الفيديو (اختياري)..." : "Video transcript or notes (optional)..."}
            className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />

          <label className="flex items-center gap-2 font-semibold">
            <input
              type="checkbox"
              checked={form.is_published}
              onChange={(e) => setForm({ ...form, is_published: e.target.checked })}
            />
            <span>{isAr ? "نشر الفيديو فوراً للطلاب" : "Publish immediately"}</span>
          </label>
        </div>
      </CrudModal>

      {/* Built-in Video Player Modal with Byte-Range Scrubbing, Subtitles & Chapter Jumping */}
      {playingVideo && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
          onClick={(e) => {
            if (e.target === e.currentTarget) setPlayingVideo(null);
          }}
        >
          <div className="flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 text-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3">
              <div>
                <h3 className="text-sm font-extrabold">
                  {isAr ? playingVideo.title_ar : playingVideo.title_en}
                </h3>
                <div className="text-[11px] text-slate-400">
                  {playingVideo.source_type} · {formatVideoDuration(playingVideo.duration_seconds)} · 👁 {playingVideo.view_count}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPlayingVideo(null)}
                className="rounded-xl bg-slate-800 px-3 py-1.5 text-xs font-bold hover:bg-rose-600"
              >
                ✕
              </button>
            </div>

            <div className="grid flex-1 gap-4 overflow-y-auto p-4 lg:grid-cols-3">
              <div className="lg:col-span-2 space-y-3">
                <div className="aspect-video overflow-hidden rounded-xl bg-black">
                  {playingVideo.stream_url ? (
                    <video
                      ref={videoElRef}
                      controls
                      preload="metadata"
                      poster={playingVideo.thumbnail_stream_url || undefined}
                      src={playingVideo.stream_url}
                      className="h-full w-full"
                    >
                      {playingVideo.subtitle_url && (
                        <track
                          kind="subtitles"
                          src={playingVideo.subtitle_url}
                          srcLang={isAr ? "ar" : "en"}
                          label={isAr ? "الترجمة" : "Subtitles"}
                          default
                        />
                      )}
                    </video>
                  ) : (() => {
                    const embed = buildExternalVideoEmbedUrl(playingVideo.source_type, playingVideo.external_url);
                    if (embed) {
                      return (
                        <iframe
                          src={embed}
                          title={playingVideo.title_en}
                          allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; fullscreen"
                          allowFullScreen
                          className="h-full w-full border-0"
                        />
                      );
                    }
                    return (
                      <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center text-xs">
                        <div className="text-3xl">📡</div>
                        <div>{isAr ? "رابط البث المباشر / HLS" : "External / HLS Stream"}</div>
                        {playingVideo.external_url && (
                          <a
                            href={playingVideo.external_url}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white"
                          >
                            {isAr ? "فتح البث في نافذة جديدة ↗" : "Open Stream ↗"}
                          </a>
                        )}
                      </div>
                    );
                  })()}
                </div>

                {playingVideo.transcript_text && (
                  <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-300">
                    <div className="mb-1 font-bold text-slate-100">{isAr ? "النص المفرغ / الملاحظات" : "Transcript / Notes"}</div>
                    <p className="whitespace-pre-wrap leading-relaxed">{playingVideo.transcript_text}</p>
                  </div>
                )}
              </div>

              {/* Chapters Sidebar */}
              <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs">
                <div className="font-bold text-slate-100">
                  {isAr ? "فصول الفيديو (الانتقال السريع)" : "Video Chapters (Jump To)"}
                </div>
                {!playingVideo.chapters_json || playingVideo.chapters_json.length === 0 ? (
                  <div className="text-slate-400">
                    {isAr ? "لم يتم تعريف فواصل فصول لهذا الفيديو." : "No chapter markers defined yet."}
                  </div>
                ) : (
                  <div className="space-y-1.5">
                    {playingVideo.chapters_json.map((ch, idx) => (
                      <button
                        key={`${ch.time_seconds}-${idx}`}
                        type="button"
                        onClick={() => jumpToChapter(ch.time_seconds)}
                        className="flex w-full items-center justify-between rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-start hover:border-indigo-500 hover:bg-slate-800"
                      >
                        <span className="font-semibold text-slate-100">{isAr ? ch.title_ar : ch.title_en}</span>
                        <span className="font-mono text-[11px] font-bold text-indigo-400">
                          {formatVideoDuration(ch.time_seconds)}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting ? (isAr ? deleting.title_ar : deleting.title_en) : ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
