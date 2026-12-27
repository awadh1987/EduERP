"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import type { PreviewableDocument } from "@/components/shared/BookDocumentPreviewModal";
import {
  buildExternalVideoEmbedUrl,
  formatVideoDuration,
  type VideoChapter,
} from "@/components/dashboard/VideoMediaStudioPanel";
import SelfPacedChapterPlayer from "@/components/portal/SelfPacedChapterPlayer";

interface PortalCourseSummary {
  id: string;
  code: string;
  title_en: string;
  title_ar: string;
  description_en?: string | null;
  description_ar?: string | null;
  cover_image_url?: string | null;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  subject_color_hex?: string | null;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
  lesson_count?: number;
  completed_lessons?: number;
  completion_pct?: number;
  delivery_mode?: string;
  estimated_hours?: number;
  chapter_count?: number;
  topic_count?: number;
  self_paced_progress_pct?: number | null;
  quiz_passed?: boolean;
  best_quiz_score?: number | null;
}

interface PortalLesson {
  id: string;
  module_id: string;
  sequence_order: number;
  title_en: string;
  title_ar: string;
  lesson_type: string;
  duration_seconds: number;
  is_mandatory: boolean;
  body_html_en?: string | null;
  body_html_ar?: string | null;
  media_video_id?: string | null;
  video_source_type?: string | null;
  video_external_url?: string | null;
  video_stream_url?: string | null;
  video_subtitle_url?: string | null;
  video_chapters_json?: VideoChapter[] | null;
  document_stream_url?: string | null;
  curriculum_resource_mime?: string | null;
  vault_doc_mime?: string | null;
  curriculum_resource_pages?: number | null;
  curriculum_resource_downloadable?: boolean | null;
  live_session_id?: string | null;
  live_title_en?: string | null;
  live_title_ar?: string | null;
  live_status?: string | null;
  progress?: {
    status: string;
    watched_seconds: number;
    last_position_seconds: number;
    completion_pct: number;
  } | null;
}

interface PortalAssignment {
  id: string;
  title_en: string;
  title_ar: string;
  instructions_en?: string | null;
  instructions_ar?: string | null;
  max_score: number;
  due_at: string;
  late_policy: string;
  my_submission?: {
    id: string;
    version_number: number;
    status: string;
    submission_text?: string | null;
    original_filename?: string | null;
    final_score?: number | null;
    instructor_feedback?: string | null;
    submitted_at?: string | null;
  } | null;
}

interface PortalDiscussion {
  id: string;
  lesson_id?: string | null;
  author_name_en?: string | null;
  author_name_ar?: string | null;
  title_en?: string | null;
  title_ar?: string | null;
  body: string;
  is_pinned: boolean;
  is_resolved: boolean;
  is_locked: boolean;
  created_at: string;
  replies?: Array<{
    id: string;
    author_name_en?: string | null;
    author_name_ar?: string | null;
    body: string;
    is_teacher_endorsed: boolean;
    created_at: string;
  }>;
}

interface PortalCourseDetail {
  id: string;
  code: string;
  title_en: string;
  title_ar: string;
  description_en?: string | null;
  description_ar?: string | null;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
  student_completion_pct: number;
  delivery_mode?: string;
  chapter_count?: number;
  modules: Array<{
    id: string;
    sequence_order: number;
    title_en: string;
    title_ar: string;
    lessons: PortalLesson[];
  }>;
  assignments: PortalAssignment[];
}

interface PortalLiveSessionSummary {
  id: string;
  title_en: string;
  title_ar: string;
  provider: string;
  join_url?: string | null;
  meeting_url?: string | null;
  scheduled_start: string;
  status: string;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
}

interface PortalLmsCoursePlayerProps {
  activeChildId?: string;
  isStudent: boolean;
  fallbackCourses: PortalCourseSummary[];
  liveSessions: PortalLiveSessionSummary[];
  onPreviewDocument: (doc: PreviewableDocument) => void;
  onJoinLiveSession: (session: PortalLiveSessionSummary) => void;
}

export default function PortalLmsCoursePlayer({
  activeChildId,
  isStudent,
  fallbackCourses,
  liveSessions,
  onPreviewDocument,
  onJoinLiveSession,
}: PortalLmsCoursePlayerProps) {
  const { locale, isAr } = useLocale();
  const [courses, setCourses] = useState<PortalCourseSummary[]>(fallbackCourses);
  const [portalLive, setPortalLive] = useState<PortalLiveSessionSummary[]>(liveSessions);
  const [selectedCourseId, setSelectedCourseId] = useState<string | null>(null);
  const [courseDetail, setCourseDetail] = useState<PortalCourseDetail | null>(null);
  const [activeLesson, setActiveLesson] = useState<PortalLesson | null>(null);
  const [playerSubTab, setPlayerSubTab] = useState<"chapters" | "lesson" | "assignments" | "qa">("lesson");

  const [discussions, setDiscussions] = useState<PortalDiscussion[]>([]);
  const [newQTitle, setNewQTitle] = useState("");
  const [newQBody, setNewQBody] = useState("");
  const [replyTextByDisc, setReplyTextByDisc] = useState<Record<string, string>>({});

  // Assignment upload state
  const [subTextByAsgn, setSubTextByAsgn] = useState<Record<string, string>>({});
  const [subFileByAsgn, setSubFileByAsgn] = useState<Record<string, File | null>>({});

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const lastHeartbeatRef = useRef<number>(0);

  const loadMyCourses = useCallback(async () => {
    try {
      const qs = activeChildId ? `?student_id=${encodeURIComponent(activeChildId)}` : "";
      const res = await clientApiFetch<{
        courses?: PortalCourseSummary[];
        live_sessions?: PortalLiveSessionSummary[];
      }>(`/api/v1/lms/portal/my-courses${qs}`, { locale });
      if (Array.isArray(res.courses) && res.courses.length > 0) {
        setCourses(res.courses);
      } else {
        setCourses(fallbackCourses);
      }
      if (Array.isArray(res.live_sessions)) {
        setPortalLive(res.live_sessions);
      }
    } catch {
      setCourses(fallbackCourses);
      setPortalLive(liveSessions);
    }
  }, [activeChildId, locale, fallbackCourses, liveSessions]);

  useEffect(() => {
    loadMyCourses();
  }, [loadMyCourses]);

  const loadCourse = useCallback(
    async (courseId: string) => {
      setError(null);
      try {
        const [detail, discs] = await Promise.all([
          clientApiFetch<PortalCourseDetail>(`/api/v1/lms/courses/${courseId}`, { locale }),
          clientApiFetch<PortalDiscussion[]>(`/api/v1/lms/courses/${courseId}/discussions`, { locale }).catch(() => []),
        ]);
        setCourseDetail(detail);
        setDiscussions(Array.isArray(discs) ? discs : []);
        const firstLesson =
          detail.modules.flatMap((m) => m.lessons).find((l) => l.progress?.status !== "COMPLETED") ||
          detail.modules.flatMap((m) => m.lessons)[0] ||
          null;
        setActiveLesson((prev) => {
          if (prev) {
            const match = detail.modules.flatMap((m) => m.lessons).find((l) => l.id === prev.id);
            if (match) return match;
          }
          return firstLesson;
        });
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Failed to load course player.");
      }
    },
    [locale],
  );

  useEffect(() => {
    if (selectedCourseId) {
      loadCourse(selectedCourseId);
    }
  }, [selectedCourseId, loadCourse]);

  // Resume video at saved last_position_seconds
  function handleVideoLoadedMetadata() {
    if (!videoRef.current || !activeLesson?.progress?.last_position_seconds) return;
    const pos = activeLesson.progress.last_position_seconds;
    if (pos > 2 && (!videoRef.current.duration || pos < videoRef.current.duration - 3)) {
      videoRef.current.currentTime = pos;
    }
  }

  async function reportVideoHeartbeat(forceComplete = false) {
    if (!activeLesson || !videoRef.current) return;
    const now = Date.now();
    if (!forceComplete && now - lastHeartbeatRef.current < 10000) return;
    lastHeartbeatRef.current = now;
    const pos = Math.floor(videoRef.current.currentTime || 0);
    const dur = Math.floor(videoRef.current.duration || activeLesson.duration_seconds || 0);
    const completed = forceComplete || (dur > 0 && pos >= dur * 0.9);
    try {
      if (activeLesson.media_video_id) {
        await clientApiFetch(`/api/v1/lms/videos/${activeLesson.media_video_id}/heartbeat`, {
          method: "POST",
          locale,
          body: JSON.stringify({
            watched_seconds: pos,
            last_position_seconds: pos,
            duration_seconds: dur,
            completed,
            lesson_id: activeLesson.id,
          }),
        });
      } else if (isStudent) {
        await clientApiFetch(`/api/v1/lms/lessons/${activeLesson.id}/progress`, {
          method: "POST",
          locale,
          body: JSON.stringify({
            status: completed ? "COMPLETED" : "IN_PROGRESS",
            watched_seconds: pos,
            last_position_seconds: pos,
          }),
        });
      }
      if (completed && selectedCourseId) {
        await loadCourse(selectedCourseId);
      }
    } catch {
      // ignore transient heartbeat failure
    }
  }

  async function markLessonComplete(lesson: PortalLesson) {
    if (!isStudent) return;
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/lms/lessons/${lesson.id}/progress`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          status: "COMPLETED",
          watched_seconds: Math.max(lesson.duration_seconds || 60, lesson.progress?.watched_seconds || 0),
          last_position_seconds: lesson.duration_seconds || 0,
          completion_pct: 100,
        }),
      });
      setNotice(isAr ? "تم تسجيل إتمام الدرس بنجاح!" : "Lesson marked complete!");
      if (selectedCourseId) await loadCourse(selectedCourseId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save progress.");
    }
  }

  async function handleSubmitAssignment(assignmentId: string) {
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      const file = subFileByAsgn[assignmentId];
      const textVal = (subTextByAsgn[assignmentId] || "").trim();
      if (file) {
        const fd = new FormData();
        fd.append("file", file);
        if (textVal) fd.append("submission_text", textVal);
        await clientApiFetch(`/api/v1/lms/assignments/${assignmentId}/submissions/upload`, {
          method: "POST",
          locale,
          body: fd,
        });
      } else {
        await clientApiFetch(`/api/v1/lms/assignments/${assignmentId}/submissions`, {
          method: "POST",
          locale,
          body: JSON.stringify({
            status: "SUBMITTED",
            submission_text: textVal || "Submitted via Student Portal",
          }),
        });
      }
      setSubFileByAsgn((prev) => ({ ...prev, [assignmentId]: null }));
      setSubTextByAsgn((prev) => ({ ...prev, [assignmentId]: "" }));
      setNotice(isAr ? "تم تسليم الواجب بنجاح!" : "Assignment submitted successfully!");
      if (selectedCourseId) await loadCourse(selectedCourseId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Assignment submission failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePostQuestion(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedCourseId || !newQBody.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/lms/courses/${selectedCourseId}/discussions`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          lesson_id: activeLesson?.id || undefined,
          title_en: newQTitle.trim() || newQBody.trim().slice(0, 80),
          title_ar: newQTitle.trim() || newQBody.trim().slice(0, 80),
          body: newQBody.trim(),
        }),
      });
      setNewQTitle("");
      setNewQBody("");
      setNotice(isAr ? "تم نشر سؤالك في ساحة النقاش." : "Question posted to course Q&A.");
      await loadCourse(selectedCourseId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to post question.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePostReply(discussionId: string) {
    const body = (replyTextByDisc[discussionId] || "").trim();
    if (!body || !selectedCourseId) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/lms/discussions/${discussionId}/replies`, {
        method: "POST",
        locale,
        body: JSON.stringify({ body }),
      });
      setReplyTextByDisc((prev) => ({ ...prev, [discussionId]: "" }));
      await loadCourse(selectedCourseId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to post reply.");
    } finally {
      setBusy(false);
    }
  }

  // COURSE PLAYER VIEW
  if (selectedCourseId && courseDetail) {
    return (
      <div className="space-y-4 text-xs">
        {notice && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200">
            {notice}
          </div>
        )}
        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
            {error}
          </div>
        )}

        {/* Course Player Top Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => {
                setSelectedCourseId(null);
                setCourseDetail(null);
              }}
              className="rounded-xl border px-3 py-1.5 font-bold hover:bg-slate-50 dark:border-white/10"
            >
              {isAr ? "← كل المقررات" : "← All Courses"}
            </button>
            <div>
              <div className="font-mono text-[11px] text-indigo-600">{courseDetail.code}</div>
              <h2 className="text-base font-extrabold">{isAr ? courseDetail.title_ar : courseDetail.title_en}</h2>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div className="min-w-[140px]">
              <div className="flex justify-between text-[11px] font-bold">
                <span>{isAr ? "إنجازك" : "Progress"}</span>
                <span>{courseDetail.student_completion_pct}%</span>
              </div>
              <div className="mt-1 h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                <div
                  style={{ width: `${courseDetail.student_completion_pct}%` }}
                  className="h-full bg-emerald-500 transition-all"
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-1 rounded-xl border bg-slate-50 p-1 dark:border-white/10 dark:bg-slate-950">
              {(
                [
                  { id: "chapters", en: `🎧 Chapters & Audio${courseDetail.chapter_count ? ` (${courseDetail.chapter_count})` : ""}`, ar: `🎧 الفصول والصوت${courseDetail.chapter_count ? ` (${courseDetail.chapter_count})` : ""}` },
                  { id: "lesson", en: "Lesson Player", ar: "مشغل الدروس" },
                  { id: "assignments", en: `Assignments (${courseDetail.assignments.length})`, ar: `الواجبات (${courseDetail.assignments.length})` },
                  { id: "qa", en: `Q&A (${discussions.length})`, ar: `الأسئلة والنقاش (${discussions.length})` },
                ] as const
              ).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setPlayerSubTab(t.id)}
                  className={`rounded-lg px-3 py-1.5 font-bold ${
                    playerSubTab === t.id ? "bg-indigo-600 text-white" : "text-slate-600 dark:text-slate-300"
                  }`}
                >
                  {isAr ? t.ar : t.en}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* SUB-TAB 0: PHASE U2 DISTRACTION-FREE SELF-PACED CHAPTER + AUDIO + MASTERY PLAYER */}
        {playerSubTab === "chapters" && (
          <SelfPacedChapterPlayer
            courseId={selectedCourseId}
            onJoinLiveSession={(sess) => onJoinLiveSession(sess)}
            onProgressUpdated={() => loadMyCourses()}
          />
        )}

        {/* SUB-TAB 1: LESSON PLAYER */}
        {playerSubTab === "lesson" && (
          <div className="grid gap-5 lg:grid-cols-3">
            {/* Modules & Lessons Sidebar */}
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="font-extrabold text-slate-900 dark:text-white">
                {isAr ? "محتوى المقرر" : "Course Outline"}
              </div>
              {courseDetail.modules.length === 0 ? (
                <div className="text-slate-400">{isAr ? "لا توجد وحدات بعد." : "No modules yet."}</div>
              ) : (
                courseDetail.modules.map((mod) => (
                  <div key={mod.id} className="space-y-1.5">
                    <div className="text-[11px] font-extrabold text-indigo-700 dark:text-indigo-300">
                      M{mod.sequence_order}. {isAr ? mod.title_ar : mod.title_en}
                    </div>
                    {mod.lessons.map((les) => {
                      const done = les.progress?.status === "COMPLETED";
                      const isCur = activeLesson?.id === les.id;
                      return (
                        <button
                          key={les.id}
                          type="button"
                          onClick={() => setActiveLesson(les)}
                          className={`flex w-full items-center justify-between gap-2 rounded-xl border px-3 py-2 text-start transition ${
                            isCur
                              ? "border-indigo-500 bg-indigo-50 font-bold dark:bg-indigo-500/15"
                              : "border-slate-100 hover:bg-slate-50 dark:border-white/10 dark:hover:bg-slate-800"
                          }`}
                        >
                          <span className="truncate">
                            {done ? "✅ " : les.lesson_type === "VIDEO" ? "🎬 " : les.lesson_type === "DOCUMENT" ? "📖 " : "📄 "}
                            {isAr ? les.title_ar : les.title_en}
                          </span>
                          <span className="shrink-0 font-mono text-[10px] text-slate-500">
                            {formatVideoDuration(les.duration_seconds)}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                ))
              )}
            </div>

            {/* Active Lesson Stage */}
            <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900 lg:col-span-2">
              {!activeLesson ? (
                <div className="py-12 text-center text-slate-400">
                  {isAr ? "اختر درساً من القائمة للبدء." : "Select a lesson from the outline to begin."}
                </div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 dark:border-white/10">
                    <div>
                      <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                        {activeLesson.lesson_type}
                      </span>
                      <h3 className="mt-1 text-base font-extrabold">
                        {isAr ? activeLesson.title_ar : activeLesson.title_en}
                      </h3>
                    </div>
                    {isStudent && (
                      <button
                        type="button"
                        onClick={() => markLessonComplete(activeLesson)}
                        className={`rounded-xl px-4 py-2 font-bold text-white ${
                          activeLesson.progress?.status === "COMPLETED"
                            ? "bg-emerald-600"
                            : "bg-indigo-600 hover:bg-indigo-500"
                        }`}
                      >
                        {activeLesson.progress?.status === "COMPLETED"
                          ? isAr
                            ? "✓ مكتمل"
                            : "✓ Completed"
                          : isAr
                            ? "تحديد الدرس كمكتمل"
                            : "Mark Lesson Complete"}
                      </button>
                    )}
                  </div>

                  {/* Video Player with Resume + Subtitles + Chapters */}
                  {activeLesson.video_stream_url ? (
                    <div className="space-y-3">
                      <div className="aspect-video overflow-hidden rounded-xl bg-black">
                        <video
                          ref={videoRef}
                          key={activeLesson.id}
                          controls
                          preload="metadata"
                          src={activeLesson.video_stream_url}
                          onLoadedMetadata={handleVideoLoadedMetadata}
                          onTimeUpdate={() => reportVideoHeartbeat(false)}
                          onEnded={() => reportVideoHeartbeat(true)}
                          className="h-full w-full"
                        >
                          {activeLesson.video_subtitle_url && (
                            <track
                              kind="subtitles"
                              src={activeLesson.video_subtitle_url}
                              srcLang={isAr ? "ar" : "en"}
                              label={isAr ? "الترجمة" : "Subtitles"}
                              default
                            />
                          )}
                        </video>
                      </div>
                      {activeLesson.video_chapters_json && activeLesson.video_chapters_json.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {activeLesson.video_chapters_json.map((ch, idx) => (
                            <button
                              key={idx}
                              type="button"
                              onClick={() => {
                                if (videoRef.current) {
                                  videoRef.current.currentTime = ch.time_seconds;
                                  videoRef.current.play().catch(() => {});
                                }
                              }}
                              className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-semibold text-indigo-800 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-500/15 dark:text-indigo-200"
                            >
                              <span className="font-mono">{formatVideoDuration(ch.time_seconds)}</span> ·{" "}
                              {isAr ? ch.title_ar : ch.title_en}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : activeLesson.video_external_url ? (
                    (() => {
                      const embed = buildExternalVideoEmbedUrl(
                        activeLesson.video_source_type || "",
                        activeLesson.video_external_url,
                      );
                      return embed ? (
                        <div className="aspect-video overflow-hidden rounded-xl bg-black">
                          <iframe
                            src={embed}
                            title={activeLesson.title_en}
                            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; fullscreen"
                            allowFullScreen
                            className="h-full w-full border-0"
                          />
                        </div>
                      ) : (
                        <a
                          href={activeLesson.video_external_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-block rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white"
                        >
                          {isAr ? "فتح رابط الفيديو ↗" : "Open Video Stream ↗"}
                        </a>
                      );
                    })()
                  ) : null}

                  {/* Document Lesson via BookDocumentPreviewModal */}
                  {activeLesson.document_stream_url && (
                    <div className="flex items-center justify-between rounded-xl border border-indigo-200 bg-indigo-50/50 p-4 dark:border-indigo-500/30 dark:bg-indigo-500/10">
                      <div>
                        <div className="font-bold text-slate-900 dark:text-white">
                          📖 {isAr ? activeLesson.title_ar : activeLesson.title_en}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {isAr ? "اضغط للمعاينة داخل القارئ التفاعلي" : "Click to read inside the interactive book viewer"}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          onPreviewDocument({
                            id: activeLesson.id,
                            title_en: activeLesson.title_en,
                            title_ar: activeLesson.title_ar,
                            resource_type: "DOCUMENT",
                            mime_type: activeLesson.curriculum_resource_mime || activeLesson.vault_doc_mime || "application/pdf",
                            page_count: activeLesson.curriculum_resource_pages,
                            is_downloadable: activeLesson.curriculum_resource_downloadable !== false,
                            stream_url: activeLesson.document_stream_url,
                          })
                        }
                        className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-500"
                      >
                        {isAr ? "قراءة ومعاينة" : "Open Reader"}
                      </button>
                    </div>
                  )}

                  {/* Rich Text Content */}
                  {(activeLesson.body_html_en || activeLesson.body_html_ar) && (
                    <div className="rounded-xl border border-slate-100 bg-slate-50 p-4 leading-relaxed whitespace-pre-wrap text-slate-800 dark:border-white/10 dark:bg-slate-950 dark:text-slate-200">
                      {isAr
                        ? activeLesson.body_html_ar || activeLesson.body_html_en
                        : activeLesson.body_html_en || activeLesson.body_html_ar}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {/* SUB-TAB 2: ASSIGNMENTS & FILE UPLOAD */}
        {playerSubTab === "assignments" && (
          <div className="space-y-4">
            {courseDetail.assignments.length === 0 ? (
              <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-slate-400 dark:border-white/10 dark:bg-slate-900">
                {isAr ? "لا توجد واجبات في هذا المقرر حالياً." : "No assignments in this course yet."}
              </div>
            ) : (
              courseDetail.assignments.map((asgn) => (
                <div
                  key={asgn.id}
                  className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3 dark:border-white/10 dark:bg-slate-900"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-extrabold">{isAr ? asgn.title_ar : asgn.title_en}</h3>
                      <div className="mt-0.5 font-mono text-[11px] text-slate-500">
                        Max: {asgn.max_score} · Due: {new Date(asgn.due_at).toLocaleString()}
                      </div>
                    </div>
                    {asgn.my_submission && (
                      <span
                        className={`rounded-full px-3 py-1 text-[11px] font-bold ${
                          asgn.my_submission.status === "GRADED"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-indigo-100 text-indigo-800"
                        }`}
                      >
                        {asgn.my_submission.status}
                        {asgn.my_submission.final_score !== null &&
                          ` · ${asgn.my_submission.final_score}/${asgn.max_score}`}
                      </span>
                    )}
                  </div>
                  {(asgn.instructions_en || asgn.instructions_ar) && (
                    <p className="text-slate-600 dark:text-slate-300">
                      {isAr ? asgn.instructions_ar || asgn.instructions_en : asgn.instructions_en || asgn.instructions_ar}
                    </p>
                  )}
                  {asgn.my_submission?.instructor_feedback && (
                    <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200">
                      <strong>{isAr ? "ملاحظات المعلم:" : "Teacher Feedback:"}</strong>{" "}
                      {asgn.my_submission.instructor_feedback}
                    </div>
                  )}
                  {isStudent && (
                    <div className="space-y-2 border-t border-slate-100 pt-3 dark:border-white/10">
                      <textarea
                        rows={2}
                        value={subTextByAsgn[asgn.id] || ""}
                        onChange={(e) => setSubTextByAsgn((p) => ({ ...p, [asgn.id]: e.target.value }))}
                        placeholder={isAr ? "اكتب إجابتك أو ملاحظات التسليم..." : "Write your answer or notes..."}
                        className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
                      />
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <input
                          type="file"
                          accept=".pdf,.docx,.pptx,.xlsx,.png,.jpg,.jpeg,.webp,.txt,.zip"
                          onChange={(e) => setSubFileByAsgn((p) => ({ ...p, [asgn.id]: e.target.files?.[0] || null }))}
                          className="text-xs"
                        />
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleSubmitAssignment(asgn.id)}
                          className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-500 disabled:opacity-50"
                        >
                          {asgn.my_submission
                            ? isAr
                              ? "إعادة تسليم الواجب"
                              : "Resubmit Assignment"
                            : isAr
                              ? "تسليم الواجب"
                              : "Submit Assignment"}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        )}

        {/* SUB-TAB 3: Q&A DISCUSSIONS */}
        {playerSubTab === "qa" && (
          <div className="space-y-4">
            <form
              onSubmit={handlePostQuestion}
              className="rounded-2xl border border-slate-200 bg-white p-4 space-y-2.5 dark:border-white/10 dark:bg-slate-900"
            >
              <div className="font-bold">{isAr ? "اطرح سؤالاً حول المقرر أو الدرس" : "Ask a Question"}</div>
              <input
                value={newQTitle}
                onChange={(e) => setNewQTitle(e.target.value)}
                placeholder={isAr ? "عنوان السؤال..." : "Question title..."}
                className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              />
              <textarea
                required
                rows={2}
                value={newQBody}
                onChange={(e) => setNewQBody(e.target.value)}
                placeholder={isAr ? "اشرح سؤالك هنا..." : "Describe your question..."}
                className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              />
              <button
                type="submit"
                disabled={busy}
                className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-500"
              >
                {isAr ? "نشر السؤال" : "Post Question"}
              </button>
            </form>

            {discussions.length === 0 ? (
              <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center text-slate-400 dark:border-white/10 dark:bg-slate-900">
                {isAr ? "لا توجد أسئلة بعد. كن أول من يسأل!" : "No questions yet. Be the first to ask!"}
              </div>
            ) : (
              discussions.map((d) => (
                <div
                  key={d.id}
                  className="rounded-2xl border border-slate-200 bg-white p-4 space-y-2.5 dark:border-white/10 dark:bg-slate-900"
                >
                  <div className="flex items-center justify-between">
                    <div className="font-extrabold text-sm">{isAr ? d.title_ar || d.title_en : d.title_en || d.title_ar}</div>
                    <span className="text-[11px] text-slate-500">
                      {isAr ? d.author_name_ar || d.author_name_en : d.author_name_en}
                    </span>
                  </div>
                  <p className="text-slate-700 dark:text-slate-300">{d.body}</p>
                  {d.replies && d.replies.length > 0 && (
                    <div className="space-y-1.5 border-s-2 border-indigo-200 ps-3 dark:border-indigo-500/30">
                      {d.replies.map((r) => (
                        <div key={r.id} className="rounded-lg bg-slate-50 p-2 dark:bg-slate-950">
                          <div className="flex items-center gap-2 font-semibold">
                            <span>{isAr ? r.author_name_ar || r.author_name_en : r.author_name_en}</span>
                            {r.is_teacher_endorsed && (
                              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                                ✓ {isAr ? "إجابة معتمدة" : "Endorsed"}
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-slate-700 dark:text-slate-300">{r.body}</div>
                        </div>
                      ))}
                    </div>
                  )}
                  {!d.is_locked && (
                    <div className="flex gap-2 pt-1">
                      <input
                        value={replyTextByDisc[d.id] || ""}
                        onChange={(e) => setReplyTextByDisc((p) => ({ ...p, [d.id]: e.target.value }))}
                        placeholder={isAr ? "أضف رداً..." : "Write a reply..."}
                        className="flex-1 rounded-xl border px-3 py-1.5 dark:border-white/10 dark:bg-slate-950"
                      />
                      <button
                        type="button"
                        onClick={() => handlePostReply(d.id)}
                        className="rounded-xl bg-slate-800 px-3 py-1.5 font-bold text-white"
                      >
                        {isAr ? "رد" : "Reply"}
                      </button>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        )}
      </div>
    );
  }

  // COURSES CATALOG + LIVE CLASSES VIEW
  return (
    <div className="space-y-6 text-xs">
      {/* Live Classrooms Section */}
      {portalLive.length > 0 && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <h2 className="text-sm font-extrabold">
            {isAr ? "🎥 الفصول الافتراضية المباشرة" : "🎥 Live Video Classrooms"}
          </h2>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {portalLive.map((s) => (
              <div
                key={s.id}
                className={`flex items-center justify-between gap-3 rounded-xl border p-3.5 ${
                  s.status === "LIVE"
                    ? "border-rose-400 bg-rose-50/70 dark:border-rose-500/40 dark:bg-rose-500/10"
                    : "border-slate-200 dark:border-white/10"
                }`}
              >
                <div>
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                        s.status === "LIVE" ? "bg-rose-600 text-white" : "bg-indigo-100 text-indigo-800"
                      }`}
                    >
                      {s.status === "LIVE" ? "● LIVE NOW" : s.status}
                    </span>
                    <span className="font-mono text-[10px] text-slate-500">{s.provider}</span>
                  </div>
                  <div className="mt-1 font-bold text-slate-900 dark:text-white">
                    {isAr ? s.title_ar : s.title_en}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {new Date(s.scheduled_start).toLocaleString()}
                    {s.teacher_name_en ? ` · ${isAr ? s.teacher_name_ar || s.teacher_name_en : s.teacher_name_en}` : ""}
                  </div>
                </div>
                {s.status !== "CANCELLED" && (
                  <button
                    type="button"
                    onClick={() => onJoinLiveSession(s)}
                    className={`shrink-0 rounded-xl px-4 py-2 font-bold text-white ${
                      s.status === "LIVE"
                        ? "bg-rose-600 hover:bg-rose-500"
                        : "bg-indigo-600 hover:bg-indigo-500"
                    }`}
                  >
                    {s.status === "LIVE" ? (isAr ? "انضمام الآن" : "Join Live Class") : isAr ? "دخول" : "Enter"}
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Courses Grid */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <h2 className="text-sm font-extrabold">
          {isAr ? "📚 المقررات الإلكترونية المنشورة" : "📚 My Published LMS Courses"}
        </h2>
        {courses.length === 0 ? (
          <div className="mt-4 text-slate-500">
            {isAr ? "لا توجد مقررات إلكترونية منشورة بعد." : "No LMS courses published yet."}
          </div>
        ) : (
          <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {courses.map((c) => (
              <div
                key={c.id}
                className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-white/10 dark:bg-slate-950"
              >
                <div
                  style={{ backgroundColor: c.subject_color_hex || "#4F46E5" }}
                  className="relative flex h-24 items-end p-3 text-white"
                >
                  {c.cover_image_url && (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img
                      src={c.cover_image_url}
                      alt={isAr ? c.title_ar : c.title_en}
                      className="absolute inset-0 h-full w-full object-cover opacity-80"
                    />
                  )}
                  <span className="relative z-10 rounded bg-black/55 px-2 py-0.5 font-mono text-[10px] font-bold">
                    {c.code}
                  </span>
                </div>
                <div className="flex flex-1 flex-col p-4">
                  <div className="text-sm font-extrabold text-slate-900 dark:text-white">
                    {isAr ? c.title_ar : c.title_en}
                  </div>
                  <div className="mt-1 text-[11px] text-slate-500">
                    {c.subject_name_en ? (isAr ? c.subject_name_ar : c.subject_name_en) : ""}
                    {c.teacher_name_en ? ` · ${isAr ? c.teacher_name_ar || c.teacher_name_en : c.teacher_name_en}` : ""}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1.5 text-[10px]">
                    {c.delivery_mode && (
                      <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono font-bold text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-200">
                        {c.delivery_mode === "SELF_PACED_CHAPTERS"
                          ? isAr
                            ? "تعلم ذاتي"
                            : "Self-Paced"
                          : c.delivery_mode === "BLENDED_HYBRID"
                            ? isAr
                              ? "تعلم مدمج"
                              : "Blended Hybrid"
                            : isAr
                              ? "مباشر"
                              : "Live Cohort"}
                      </span>
                    )}
                    {(c.chapter_count ?? 0) > 0 && (
                      <span className="rounded-full bg-amber-50 px-2 py-0.5 font-bold text-amber-800 dark:bg-amber-500/15 dark:text-amber-200">
                        🎧 {c.chapter_count} {isAr ? "فصول" : "chapters"}
                      </span>
                    )}
                    {c.quiz_passed && (
                      <span className="rounded-full bg-emerald-100 px-2 py-0.5 font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">
                        ✓ {isAr ? `مجتاز (${c.best_quiz_score ?? 100}%)` : `Passed (${c.best_quiz_score ?? 100}%)`}
                      </span>
                    )}
                  </div>
                  {typeof c.completion_pct === "number" && (
                    <div className="mt-3">
                      <div className="flex justify-between text-[10px] font-bold text-slate-500">
                        <span>{isAr ? "نسبة الإنجاز" : "Completion"}</span>
                        <span>{c.completion_pct}%</span>
                      </div>
                      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                        <div style={{ width: `${c.completion_pct}%` }} className="h-full bg-emerald-500" />
                      </div>
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedCourseId(c.id);
                      setPlayerSubTab((c.chapter_count ?? 0) > 0 ? "chapters" : "lesson");
                    }}
                    className="mt-4 w-full rounded-xl bg-indigo-600 px-3 py-2 font-bold text-white hover:bg-indigo-500"
                  >
                    {(c.chapter_count ?? 0) > 0
                      ? isAr
                        ? "🎧 استئناف القراءة والاستماع"
                        : "🎧 Resume Chapters & Audio"
                      : isAr
                        ? "▶ دخول المقرر والمتابعة"
                        : "▶ Open Course Player"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
