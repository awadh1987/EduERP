"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
} from "@/components/shared/CrudPrimitives";

export interface LiveSessionRow {
  id: string;
  campus_id: string | null;
  course_id: string | null;
  course_code?: string | null;
  course_title_en?: string | null;
  course_title_ar?: string | null;
  grade_id: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  section_id: string | null;
  section_name_en?: string | null;
  section_name_ar?: string | null;
  subject_id: string | null;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  subject_color_hex?: string | null;
  teacher_id: string | null;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
  title_en: string;
  title_ar: string;
  provider: string;
  room_code: string | null;
  meeting_url: string;
  join_url: string;
  host_controls_json: {
    lobby?: boolean;
    mute_on_entry?: boolean;
    allow_screen_share?: boolean;
    allow_chat?: boolean;
    record_session?: boolean;
  };
  scheduled_start: string;
  scheduled_end: string;
  started_at: string | null;
  ended_at: string | null;
  status: "SCHEDULED" | "LIVE" | "ENDED" | "CANCELLED";
  attendance_auto_sync: boolean;
  recording_video_id: string | null;
  recording_url: string | null;
  notes?: string | null;
  attendee_count?: number;
  online_count?: number;
}

interface LiveAttendee {
  id: string;
  student_id: string;
  admission_no: string;
  student_name_en: string;
  student_name_ar: string;
  joined_at: string;
  left_at: string | null;
  duration_seconds: number;
  is_online: boolean;
  last_heartbeat_at: string | null;
  heartbeat_count: number;
  synced_attendance_id: string | null;
}

interface JoinConfig {
  session_id: string;
  mode: "EMBED" | "EXTERNAL_LINK";
  provider: string;
  launch_url: string;
  embed_url?: string;
  external_open_url?: string;
  embed_config?: {
    domain: string;
    room_name: string;
    embed_url?: string;
    external_open_url?: string;
    iframe_allow?: string;
  } | null;
  host_controls?: Record<string, boolean>;
}

function resolveSafeHttpsEmbedUrl(url: string | undefined | null): string | null {
  const raw = (url || "").trim();
  if (!raw.startsWith("https://")) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol !== "https:" || !parsed.hostname) return null;
    if (typeof window !== "undefined" && parsed.hostname.toLowerCase() === window.location.hostname.toLowerCase()) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

const CONTROL_ITEMS: Array<{
  key: "lobby" | "mute_on_entry" | "allow_screen_share" | "allow_chat" | "record_session";
  en: string;
  ar: string;
}> = [
  { key: "lobby", en: "Waiting Lobby", ar: "غرفة الانتظار" },
  { key: "mute_on_entry", en: "Mute on Entry", ar: "كتم عند الدخول" },
  { key: "allow_screen_share", en: "Screen Share", ar: "مشاركة الشاشة" },
  { key: "allow_chat", en: "Class Chat", ar: "المحادثة النصية" },
  { key: "record_session", en: "Record Session", ar: "تسجيل الجلسة" },
];

export default function LiveClassroomStudioPanel({ campusId }: { campusId?: string }) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [sessions, setSessions] = useState<LiveSessionRow[]>([]);
  const [grades, setGrades] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [courses, setCourses] = useState<Array<Record<string, unknown>>>([]);
  const [staff, setStaff] = useState<Array<Record<string, unknown>>>([]);
  const [videos, setVideos] = useState<Array<Record<string, unknown>>>([]);

  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [gradeFilter, setGradeFilter] = useState("");
  const [sectionFilter, setSectionFilter] = useState("");
  const [subjectFilter, setSubjectFilter] = useState("");
  const [teacherFilter, setTeacherFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  // Create Modal (Instant vs Scheduled)
  const [createOpen, setCreateOpen] = useState(false);
  const [instantMode, setInstantMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [form, setForm] = useState({
    title_en: "",
    title_ar: "",
    course_id: "",
    grade_id: "",
    section_id: "",
    subject_id: "",
    teacher_id: "",
    provider: "JITSI_EMBED" as "JITSI_EMBED" | "ZOOM" | "TEAMS" | "GOOGLE_MEET" | "CUSTOM_WEBRTC",
    join_url: "",
    scheduled_start: "",
    scheduled_end: "",
    attendance_auto_sync: true,
    lobby: false,
    mute_on_entry: true,
    allow_screen_share: true,
    allow_chat: true,
    record_session: false,
  });

  // Active Embedded Classroom Control Room
  const [activeSession, setActiveSession] = useState<LiveSessionRow | null>(null);
  const [activeJoinConfig, setActiveJoinConfig] = useState<JoinConfig | null>(null);
  const [attendees, setAttendees] = useState<LiveAttendee[]>([]);

  // Attach Recording Modal
  const [recModalSession, setRecModalSession] = useState<LiveSessionRow | null>(null);
  const [recForm, setRecForm] = useState({
    recording_video_id: "",
    source_type: "HLS_STREAM" as "HLS_STREAM" | "YOUTUBE" | "VIMEO",
    external_url: "",
    title_en: "",
    title_ar: "",
    duration_seconds: 1800,
    attach_to_course_id: "",
  });

  // Delete confirmation
  const [deleting, setDeleting] = useState<LiveSessionRow | null>(null);

  const loadSessions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (gradeFilter) qs.set("grade_id", gradeFilter);
      if (sectionFilter) qs.set("section_id", sectionFilter);
      if (subjectFilter) qs.set("subject_id", subjectFilter);
      if (teacherFilter) qs.set("teacher_id", teacherFilter);
      if (statusFilter) qs.set("status", statusFilter);

      const [ls, g, sec, sub, crs, stf, vids] = await Promise.all([
        clientApiFetch<LiveSessionRow[]>(
          `/api/v1/lms/live-sessions${qs.toString() ? `?${qs.toString()}` : ""}`,
          { locale },
        ),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/courses", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/staff", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/videos", { locale }).catch(() => []),
      ]);
      setSessions(Array.isArray(ls) ? ls : []);
      setGrades(Array.isArray(g) ? g : []);
      setSections(Array.isArray(sec) ? sec : []);
      setSubjects(Array.isArray(sub) ? sub : []);
      setCourses(Array.isArray(crs) ? crs : []);
      setStaff(Array.isArray(stf) ? stf : []);
      setVideos(Array.isArray(vids) ? vids : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load Live Classrooms.");
    } finally {
      setLoading(false);
    }
  }, [locale, gradeFilter, sectionFilter, subjectFilter, teacherFilter, statusFilter]);

  useEffect(() => {
    loadSessions();
  }, [loadSessions]);

  const refreshActiveSessionDetail = useCallback(
    async (sessionId: string) => {
      try {
        const detail = await clientApiFetch<LiveSessionRow & { attendees?: LiveAttendee[] }>(
          `/api/v1/lms/live-sessions/${sessionId}`,
          { locale },
        );
        setActiveSession(detail);
        setAttendees(Array.isArray(detail.attendees) ? detail.attendees : []);
      } catch {
        // ignore transient refresh errors
      }
    },
    [locale],
  );

  // Poll live attendee roster every 15s when a classroom is open
  useEffect(() => {
    if (!activeSession?.id) return;
    const timer = window.setInterval(() => {
      refreshActiveSessionDetail(activeSession.id);
    }, 15000);
    return () => window.clearInterval(timer);
  }, [activeSession?.id, refreshActiveSessionDetail]);

  function openCreateModal(instant: boolean) {
    setInstantMode(instant);
    setModalErr(null);
    const now = new Date();
    const startIso = new Date(now.getTime() + (instant ? 0 : 30 * 60000)).toISOString().slice(0, 16);
    const endIso = new Date(now.getTime() + (instant ? 60 : 90) * 60000).toISOString().slice(0, 16);
    setForm({
      title_en: "",
      title_ar: "",
      course_id: "",
      grade_id: gradeFilter || "",
      section_id: sectionFilter || "",
      subject_id: subjectFilter || "",
      teacher_id: "",
      provider: "JITSI_EMBED",
      join_url: "",
      scheduled_start: startIso,
      scheduled_end: endIso,
      attendance_auto_sync: true,
      lobby: false,
      mute_on_entry: true,
      allow_screen_share: true,
      allow_chat: true,
      record_session: false,
    });
    setCreateOpen(true);
  }

  async function openControlRoom(session: LiveSessionRow) {
    setError(null);
    try {
      const [joinCfg, detail] = await Promise.all([
        clientApiFetch<JoinConfig>(`/api/v1/lms/live-sessions/${session.id}/join`, {
          method: "POST",
          locale,
        }),
        clientApiFetch<LiveSessionRow & { attendees?: LiveAttendee[] }>(
          `/api/v1/lms/live-sessions/${session.id}`,
          { locale },
        ),
      ]);
      setActiveJoinConfig(joinCfg);
      setActiveSession(detail);
      setAttendees(Array.isArray(detail.attendees) ? detail.attendees : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to open classroom.");
    }
  }

  async function handleCreateSession() {
    setBusy(true);
    setModalErr(null);
    setNotice(null);
    try {
      const payload: Record<string, unknown> = {
        campus_id: campusId || undefined,
        course_id: form.course_id || undefined,
        grade_id: form.grade_id || undefined,
        section_id: form.section_id || undefined,
        subject_id: form.subject_id || undefined,
        teacher_id: form.teacher_id || undefined,
        title_en: form.title_en.trim(),
        title_ar: form.title_ar.trim() || form.title_en.trim(),
        provider: form.provider,
        join_url: form.provider === "JITSI_EMBED" ? undefined : form.join_url.trim(),
        start_now: instantMode,
        attendance_auto_sync: form.attendance_auto_sync,
        host_controls_json: {
          lobby: form.lobby,
          mute_on_entry: form.mute_on_entry,
          allow_screen_share: form.allow_screen_share,
          allow_chat: form.allow_chat,
          record_session: form.record_session,
        },
      };
      if (!instantMode && form.scheduled_start && form.scheduled_end) {
        payload.scheduled_start = new Date(form.scheduled_start).toISOString();
        payload.scheduled_end = new Date(form.scheduled_end).toISOString();
      }
      const created = await clientApiFetch<LiveSessionRow>("/api/v1/lms/live-sessions", {
        method: "POST",
        locale,
        body: JSON.stringify(payload),
      });
      setCreateOpen(false);
      setNotice(
        instantMode
          ? isAr
            ? "تم بدء الفصل المباشر فوراً!"
            : "Instant Live Classroom started!"
          : isAr
            ? "تمت جدولة الفصل المباشر."
            : "Live Classroom scheduled.",
      );
      await loadSessions();
      if (instantMode && created?.id) {
        await openControlRoom(created);
      }
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create live classroom.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStartSession(session: LiveSessionRow) {
    setError(null);
    try {
      await clientApiFetch(`/api/v1/lms/live-sessions/${session.id}/start`, { method: "POST", locale });
      setNotice(isAr ? "الفصل المباشر قيد البث الآن." : "Classroom is now LIVE.");
      await loadSessions();
      await openControlRoom({ ...session, status: "LIVE" });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to start class.");
    }
  }

  async function handleEndSession(session: LiveSessionRow) {
    setError(null);
    try {
      const res = await clientApiFetch<{ closed_attendees?: number; synced_daily_attendance?: number }>(
        `/api/v1/lms/live-sessions/${session.id}/end`,
        { method: "POST", locale },
      );
      setNotice(
        isAr
          ? `تم إنهاء الفصل ومزامنة حضور ${res.synced_daily_attendance ?? 0} طالب.`
          : `Class ended & synced daily attendance for ${res.synced_daily_attendance ?? 0} students.`,
      );
      await loadSessions();
      if (activeSession?.id === session.id) {
        await refreshActiveSessionDetail(session.id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to end class.");
    }
  }

  async function handleToggleControl(
    sessionId: string,
    control: "lobby" | "mute_on_entry" | "allow_screen_share" | "allow_chat" | "record_session",
  ) {
    try {
      const res = await clientApiFetch<{ host_controls_json: LiveSessionRow["host_controls_json"] }>(
        `/api/v1/lms/live-sessions/${sessionId}/toggle-control`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({ control }),
        },
      );
      setActiveSession((prev) =>
        prev && prev.id === sessionId ? { ...prev, host_controls_json: res.host_controls_json } : prev,
      );
      setSessions((prev) =>
        prev.map((s) => (s.id === sessionId ? { ...s, host_controls_json: res.host_controls_json } : s)),
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to toggle host control.");
    }
  }

  function openAttachRecording(session: LiveSessionRow) {
    setRecModalSession(session);
    setModalErr(null);
    setRecForm({
      recording_video_id: session.recording_video_id || "",
      source_type: "HLS_STREAM",
      external_url: "",
      title_en: `${session.title_en} (Recording)`,
      title_ar: `${session.title_ar} (${terms.recordLiveSession})`,
      duration_seconds: 2400,
      attach_to_course_id: session.course_id || "",
    });
  }

  async function handleAttachRecording() {
    if (!recModalSession) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ recording_video_id: string; created_lesson_id: string | null }>(
        `/api/v1/lms/live-sessions/${recModalSession.id}/attach-recording`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            recording_video_id: recForm.recording_video_id || undefined,
            source_type: recForm.source_type,
            external_url: recForm.recording_video_id ? undefined : recForm.external_url.trim(),
            title_en: recForm.title_en.trim() || undefined,
            title_ar: recForm.title_ar.trim() || undefined,
            duration_seconds: recForm.duration_seconds,
            attach_to_course_id: recForm.attach_to_course_id || undefined,
          }),
        },
      );
      setRecModalSession(null);
      setNotice(
        res.created_lesson_id
          ? isAr
            ? "تم حفظ التسجيل في استوديو الفيديو وإضافته تلقائياً كدرس في المقرر."
            : "Recording saved to Media Studio and attached as a Course Lesson."
          : isAr
            ? "تم ربط التسجيل باستوديو الفيديو بنجاح."
            : "Recording linked to Video Media Studio.",
      );
      await loadSessions();
      if (activeSession?.id === recModalSession.id) {
        await refreshActiveSessionDetail(recModalSession.id);
      }
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to attach recording.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/lms/live-sessions/${deleting.id}`, { method: "DELETE", locale });
      if (activeSession?.id === deleting.id) {
        setActiveSession(null);
        setActiveJoinConfig(null);
      }
      setDeleting(null);
      setNotice(isAr ? "تم حذف الجلسة." : "Live session deleted.");
      await loadSessions();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const liveNowCount = sessions.filter((s) => s.status === "LIVE").length;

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

      {/* Header + Quick Action Buttons */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="flex items-center gap-2 text-base font-extrabold text-slate-900 dark:text-white">
            <span>🎥</span>
            <span>{terms.liveSessionTitle}</span>
            {liveNowCount > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2.5 py-0.5 text-[11px] font-bold text-white">
                <span className="h-2 w-2 animate-pulse rounded-full bg-white" />
                {liveNowCount} LIVE
              </span>
            )}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            {isAr
              ? "إدارة فورية للفصول المباشرة (Jitsi المدمج / Zoom / Teams / Google Meet) مع سجل حضور تلقائي وربط التسجيلات."
              : "Schedule or start instant classrooms scoped by Grade, Section, Subject, or Teacher with live attendance & recording sync."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <button
            type="button"
            onClick={() => openCreateModal(true)}
            className="rounded-xl bg-rose-600 px-4 py-2 font-bold text-white shadow-xs hover:bg-rose-500"
          >
            🔴 {terms.startLiveSession}
          </button>
          <button
            type="button"
            onClick={() => openCreateModal(false)}
            className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white shadow-xs hover:bg-indigo-500"
          >
            {terms.scheduleLiveSession}
          </button>
          <button
            type="button"
            onClick={loadSessions}
            className="rounded-xl border border-slate-200 px-3 py-2 font-semibold hover:bg-slate-50 dark:border-white/10 dark:hover:bg-slate-800"
          >
            {isAr ? "تحديث" : "Refresh"}
          </button>
        </div>
      </div>

      {/* Embedded Live Classroom Control Room (when a session is open) */}
      {activeSession && activeJoinConfig && (
        <div className="overflow-hidden rounded-2xl border-2 border-indigo-500/40 bg-slate-950 text-white shadow-xl">
          {/* Host Control Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-900 px-4 py-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                  activeSession.status === "LIVE"
                    ? "bg-rose-600 text-white"
                    : activeSession.status === "ENDED"
                      ? "bg-slate-700 text-slate-200"
                      : "bg-amber-500 text-slate-950"
                }`}
              >
                {activeSession.status}
              </span>
              <span className="text-sm font-extrabold">
                {isAr ? activeSession.title_ar : activeSession.title_en}
              </span>
              {activeSession.room_code && (
                <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-indigo-300">
                  {activeSession.room_code}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {activeSession.status === "SCHEDULED" && (
                <button
                  type="button"
                  onClick={() => handleStartSession(activeSession)}
                  className="rounded-lg bg-emerald-600 px-3 py-1.5 font-bold text-white hover:bg-emerald-500"
                >
                  {isAr ? "▶ بدء البث" : "▶ Go Live"}
                </button>
              )}
              {activeSession.status === "LIVE" && (
                <button
                  type="button"
                  onClick={() => handleEndSession(activeSession)}
                  className="rounded-lg bg-rose-600 px-3 py-1.5 font-bold text-white hover:bg-rose-500"
                >
                  ⏹ {terms.endLiveSession}
                </button>
              )}
              {(() => {
                const popoutUrl = resolveSafeHttpsEmbedUrl(
                  activeJoinConfig.external_open_url ||
                    activeJoinConfig.embed_config?.external_open_url ||
                    activeJoinConfig.launch_url,
                );
                return popoutUrl ? (
                  <a
                    href={popoutUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg border border-sky-400/40 bg-sky-500/20 px-3 py-1.5 font-bold text-sky-200 hover:bg-sky-500/30"
                  >
                    {isAr ? "فتح القاعة في نافذة مستقلة ↗" : "Open Room in New Tab ↗"}
                  </a>
                ) : null;
              })()}
              <button
                type="button"
                onClick={() => openAttachRecording(activeSession)}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500"
              >
                {isAr ? "💾 حفظ التسجيل لاستوديو الفيديو" : "💾 Save Recording to Media Studio"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setActiveSession(null);
                  setActiveJoinConfig(null);
                }}
                className="rounded-lg bg-slate-800 px-2.5 py-1.5 font-bold hover:bg-slate-700"
              >
                ✕
              </button>
            </div>
          </div>

          {/* Host Toggles Strip */}
          <div className="flex flex-wrap items-center gap-2 border-b border-slate-800 bg-slate-900/70 px-4 py-2 text-[11px]">
            <span className="font-bold text-slate-400">{isAr ? "صلاحيات المضيف:" : "Host Controls:"}</span>
            {CONTROL_ITEMS.map((c) => {
              const active = Boolean(activeSession.host_controls_json?.[c.key]);
              return (
                <button
                  key={c.key}
                  type="button"
                  onClick={() => handleToggleControl(activeSession.id, c.key)}
                  className={`rounded-full border px-3 py-1 font-semibold transition ${
                    active
                      ? "border-emerald-500/60 bg-emerald-500/20 text-emerald-200"
                      : "border-slate-700 bg-slate-800 text-slate-400 hover:text-white"
                  }`}
                >
                  {active ? "✓ " : "○ "}
                  {c.key === "record_session" ? terms.recordLiveSession : isAr ? c.ar : c.en}
                </button>
              );
            })}
          </div>

          {/* Embedded Player + Live Attendee Roster */}
          <div className="grid gap-4 p-4 lg:grid-cols-3">
            <div className="lg:col-span-2">
              {(() => {
                const safeEmbedSrc = resolveSafeHttpsEmbedUrl(
                  activeJoinConfig.embed_url || activeJoinConfig.embed_config?.embed_url || activeJoinConfig.launch_url,
                );
                const safeExternalUrl = resolveSafeHttpsEmbedUrl(
                  activeJoinConfig.external_open_url ||
                    activeJoinConfig.embed_config?.external_open_url ||
                    activeJoinConfig.launch_url,
                );
                if (activeJoinConfig.mode === "EMBED" && safeEmbedSrc) {
                  return (
                    <div className="aspect-video overflow-hidden rounded-xl border border-slate-800 bg-black">
                      <iframe
                        src={safeEmbedSrc}
                        title={activeSession.title_en}
                        allow={
                          activeJoinConfig.embed_config?.iframe_allow ||
                          "camera; microphone; fullscreen; display-capture; autoplay; clipboard-write"
                        }
                        allowFullScreen
                        className="h-full w-full border-0"
                      />
                    </div>
                  );
                }
                return (
                  <div className="flex aspect-video flex-col items-center justify-center gap-4 rounded-xl border border-slate-800 bg-slate-900 p-8 text-center">
                    <div className="text-5xl">🌐</div>
                    <div className="text-sm font-bold">
                      {isAr
                        ? `مزود خارجي معتمد: ${activeJoinConfig.provider}`
                        : `External Provider: ${activeJoinConfig.provider}`}
                    </div>
                    <p className="max-w-md text-xs text-slate-400">
                      {isAr
                        ? "اضغط لفتح القاعة المباشرة في نافذة آمنة بينما يتم تتبع الحضور من لوحة التحكم."
                        : "Launch the verified HTTPS classroom link in a secure window while monitoring live attendance here."}
                    </p>
                    {safeExternalUrl && (
                      <a
                        href={safeExternalUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-xl bg-emerald-600 px-5 py-2.5 text-xs font-bold text-white hover:bg-emerald-500"
                      >
                        {isAr ? "فتح القاعة في نافذة مستقلة ↗" : "Open Room in New Tab ↗"}
                      </a>
                    )}
                  </div>
                );
              })()}
            </div>

            {/* Live Attendee Roster */}
            <div className="flex flex-col rounded-xl border border-slate-800 bg-slate-900 p-3 text-xs">
              <div className="flex items-center justify-between border-b border-slate-800 pb-2">
                <span className="font-bold">
                  {isAr ? `الحضور المباشر (${attendees.length})` : `Live Attendee Roster (${attendees.length})`}
                </span>
                <button
                  type="button"
                  onClick={() => refreshActiveSessionDetail(activeSession.id)}
                  className="text-[11px] font-semibold text-indigo-400 hover:underline"
                >
                  {isAr ? "تحديث" : "Sync"}
                </button>
              </div>
              <div className="mt-2 max-h-[340px] flex-1 space-y-2 overflow-y-auto">
                {attendees.length === 0 ? (
                  <div className="py-6 text-center text-slate-400">
                    {isAr ? "بانتظار انضمام الطلاب..." : "Waiting for students to join..."}
                  </div>
                ) : (
                  attendees.map((att) => (
                    <div
                      key={att.id}
                      className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-white">
                          <span
                            className={`me-1.5 inline-block h-2 w-2 rounded-full ${
                              att.is_online ? "bg-emerald-400" : "bg-slate-500"
                            }`}
                          />
                          {isAr ? att.student_name_ar : att.student_name_en}
                        </span>
                        <span className="font-mono text-[10px] text-slate-400">{att.admission_no}</span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center justify-between gap-1 font-mono text-[10px] text-slate-400">
                        <span>
                          {isAr ? "دخول:" : "In:"} {new Date(att.joined_at).toLocaleTimeString()}
                        </span>
                        <span>
                          {Math.round((att.duration_seconds || 0) / 60)}m · ♥ {att.heartbeat_count}
                        </span>
                      </div>
                      {att.synced_attendance_id && (
                        <div className="mt-1 text-[10px] font-semibold text-emerald-400">
                          ✓ {isAr ? "تمت المزامنة مع الحضور اليومي" : "Synced to Daily Attendance"}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Filter Bar */}
      <div className="grid gap-2.5 rounded-2xl border border-slate-200 bg-white p-3.5 text-xs dark:border-white/10 dark:bg-slate-900 sm:grid-cols-5">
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
          value={sectionFilter}
          onChange={(e) => setSectionFilter(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10 dark:bg-slate-950"
        >
          <option value="">{terms.allSections}</option>
          {sections.map((s) => (
            <option key={String(s.id)} value={String(s.id)}>
              {String(isAr ? s.name_ar : s.name_en)}
            </option>
          ))}
        </select>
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
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10 dark:bg-slate-950"
        >
          <option value="">{isAr ? "كل الحالات" : "All Statuses"}</option>
          <option value="LIVE">LIVE</option>
          <option value="SCHEDULED">SCHEDULED</option>
          <option value="ENDED">ENDED</option>
          <option value="CANCELLED">CANCELLED</option>
        </select>
      </div>

      {/* Sessions List */}
      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري تحميل الفصول المباشرة..." : "Loading live classrooms..."}
        </div>
      ) : sessions.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لا توجد فصول مباشرة مطابقة"
          titleEn="No Live Classrooms Found"
          descAr="ابدأ حصة فورية أو جدول حصة جديدة."
          descEn="Start an instant class or schedule one above."
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {sessions.map((s) => (
            <div
              key={s.id}
              className={`rounded-2xl border bg-white p-4 text-xs shadow-xs dark:bg-slate-900 ${
                s.status === "LIVE"
                  ? "border-rose-400 ring-1 ring-rose-400/40"
                  : "border-slate-200 dark:border-white/10"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${
                        s.status === "LIVE"
                          ? "bg-rose-600 text-white"
                          : s.status === "SCHEDULED"
                            ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200"
                            : s.status === "ENDED"
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                              : "bg-slate-200 text-slate-700"
                      }`}
                    >
                      {s.status === "LIVE" ? "● LIVE" : s.status}
                    </span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      {s.provider}
                    </span>
                    {s.room_code && (
                      <span className="font-mono text-[10px] text-slate-500">{s.room_code}</span>
                    )}
                  </div>
                  <h3 className="mt-2 text-sm font-bold text-slate-900 dark:text-white">
                    {isAr ? s.title_ar : s.title_en}
                  </h3>
                </div>
                <div className="text-end font-mono text-[11px] text-slate-500">
                  <div>👥 {s.attendee_count ?? 0}</div>
                  {s.status === "LIVE" && (
                    <div className="text-emerald-600 font-bold">{s.online_count ?? 0} online</div>
                  )}
                </div>
              </div>

              <div className="mt-2 flex flex-wrap gap-1.5 text-[11px] text-slate-600 dark:text-slate-400">
                {s.grade_name_en && (
                  <span className="rounded bg-slate-50 px-2 py-0.5 dark:bg-slate-800">
                    {isAr ? s.grade_name_ar : s.grade_name_en}
                  </span>
                )}
                {s.section_name_en && (
                  <span className="rounded bg-slate-50 px-2 py-0.5 dark:bg-slate-800">
                    {isAr ? s.section_name_ar : s.section_name_en}
                  </span>
                )}
                {s.subject_name_en && (
                  <span className="rounded bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-200">
                    {isAr ? s.subject_name_ar : s.subject_name_en}
                  </span>
                )}
                {s.teacher_name_en && (
                  <span>👤 {isAr ? s.teacher_name_ar || s.teacher_name_en : s.teacher_name_en}</span>
                )}
              </div>

              <div className="mt-2 font-mono text-[11px] text-slate-500">
                🕒 {new Date(s.scheduled_start).toLocaleString()} → {new Date(s.scheduled_end).toLocaleTimeString()}
              </div>

              {s.recording_video_id && (
                <div className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200">
                  🎬 {isAr ? "التسجيل محفوظ ومربوط باستوديو الفيديو" : "Recording saved in Video Media Studio"}
                </div>
              )}

              <div className="mt-3 flex flex-wrap gap-1.5 border-t border-slate-100 pt-3 dark:border-white/10">
                {s.status === "SCHEDULED" && (
                  <button
                    type="button"
                    onClick={() => handleStartSession(s)}
                    className="rounded-xl bg-emerald-600 px-3 py-1.5 font-bold text-white hover:bg-emerald-500"
                  >
                    {isAr ? "▶ بدء الآن" : "▶ Start Now"}
                  </button>
                )}
                {(s.status === "LIVE" || s.status === "SCHEDULED") && (
                  <button
                    type="button"
                    onClick={() => openControlRoom(s)}
                    className="rounded-xl bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-500"
                  >
                    {isAr ? "غرفة التحكم والبث" : "Open Classroom"}
                  </button>
                )}
                {s.status === "LIVE" && (
                  <button
                    type="button"
                    onClick={() => handleEndSession(s)}
                    className="rounded-xl bg-rose-600 px-3 py-1.5 font-bold text-white hover:bg-rose-500"
                  >
                    {isAr ? "إنهاء" : "End"}
                  </button>
                )}
                {s.status === "ENDED" && (
                  <button
                    type="button"
                    onClick={() => openControlRoom(s)}
                    className="rounded-xl border border-slate-200 px-3 py-1.5 font-semibold hover:bg-slate-50 dark:border-white/10"
                  >
                    {isAr ? "سجل الحضور" : "Attendance Log"}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => openAttachRecording(s)}
                  className="rounded-xl border border-indigo-200 px-2.5 py-1.5 font-semibold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/30 dark:text-indigo-200"
                >
                  {isAr ? "حفظ تسجيل" : "Attach Recording"}
                </button>
                <button
                  type="button"
                  onClick={() => setDeleting(s)}
                  className="rounded-xl border border-rose-200 px-2.5 py-1.5 font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-500/30 dark:text-rose-300"
                >
                  {isAr ? "حذف" : "Delete"}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Start Instant / Schedule Live Class Modal */}
      <CrudModal
        open={createOpen}
        isAr={isAr}
        title={
          instantMode
            ? isAr
              ? "بدء حصة افتراضية مباشرة الآن"
              : "Start Instant Live Classroom"
            : isAr
              ? "جدولة حصة افتراضية مباشرة"
              : "Schedule Live Classroom"
        }
        onClose={() => setCreateOpen(false)}
        onSubmit={handleCreateSession}
        busy={busy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              required
              value={form.title_en}
              onChange={(e) => setForm({ ...form, title_en: e.target.value })}
              placeholder={isAr ? "عنوان الحصة (إنجليزي)" : "Classroom Title (EN)"}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <input
              required
              dir="rtl"
              value={form.title_ar}
              onChange={(e) => setForm({ ...form, title_ar: e.target.value })}
              placeholder="عنوان الحصة (عربي)"
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <select
              value={form.provider}
              onChange={(e) => setForm({ ...form, provider: e.target.value as typeof form.provider })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="JITSI_EMBED">JITSI_EMBED ({isAr ? "فصل مدمج داخل المنصة" : "Built-in Embedded Classroom"})</option>
              <option value="ZOOM">ZOOM</option>
              <option value="TEAMS">TEAMS (Microsoft Teams)</option>
              <option value="GOOGLE_MEET">GOOGLE_MEET</option>
              <option value="CUSTOM_WEBRTC">CUSTOM_WEBRTC</option>
            </select>
            <select
              value={form.course_id}
              onChange={(e) => setForm({ ...form, course_id: e.target.value })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "ربط بمقرر (اختياري)" : "Link to Course (Optional)"}</option>
              {courses.map((c) => (
                <option key={String(c.id)} value={String(c.id)}>
                  {String(c.code)} — {String(isAr ? c.title_ar : c.title_en)}
                </option>
              ))}
            </select>
          </div>

          {form.provider !== "JITSI_EMBED" && (
            <input
              required
              dir="ltr"
              value={form.join_url}
              onChange={(e) => setForm({ ...form, join_url: e.target.value })}
              placeholder="https://us06web.zoom.us/j/... or https://meet.google.com/..."
              className="w-full rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
            />
          )}

          <div className="grid gap-3 sm:grid-cols-2">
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
              value={form.section_id}
              onChange={(e) => setForm({ ...form, section_id: e.target.value })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{terms.sectionSingular} ({isAr ? "للمزامنة التلقائية للحضور" : "for Auto-Attendance"})</option>
              {sections.map((s) => (
                <option key={String(s.id)} value={String(s.id)}>
                  {String(isAr ? s.name_ar : s.name_en)}
                </option>
              ))}
            </select>
            <select
              value={form.subject_id}
              onChange={(e) => setForm({ ...form, subject_id: e.target.value })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{terms.subjectSingular} ({isAr ? "اختياري" : "Optional"})</option>
              {subjects.map((s) => (
                <option key={String(s.id)} value={String(s.id)}>
                  {String(isAr ? s.name_ar : s.name_en)}
                </option>
              ))}
            </select>
            <select
              value={form.teacher_id}
              onChange={(e) => setForm({ ...form, teacher_id: e.target.value })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{terms.instructorSingular} ({isAr ? "أنا افتراضياً" : "Default: Me"})</option>
              {staff.map((st) => (
                <option key={String(st.user_id || st.id)} value={String(st.user_id || st.id)}>
                  {String(isAr ? st.full_name_ar || st.full_name_en : st.full_name_en)}
                </option>
              ))}
            </select>
          </div>

          {!instantMode && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-[10px] font-semibold text-slate-500">
                  {isAr ? "وقت البداية" : "Start Time"}
                </label>
                <input
                  type="datetime-local"
                  required
                  value={form.scheduled_start}
                  onChange={(e) => setForm({ ...form, scheduled_start: e.target.value })}
                  className="mt-1 w-full rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
                />
              </div>
              <div>
                <label className="block text-[10px] font-semibold text-slate-500">
                  {isAr ? "وقت النهاية" : "End Time"}
                </label>
                <input
                  type="datetime-local"
                  required
                  value={form.scheduled_end}
                  onChange={(e) => setForm({ ...form, scheduled_end: e.target.value })}
                  className="mt-1 w-full rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
                />
              </div>
            </div>
          )}

          <div className="grid gap-2 rounded-xl border border-slate-200 p-3 dark:border-white/10 sm:grid-cols-2">
            {CONTROL_ITEMS.map((c) => (
              <label key={c.key} className="flex items-center gap-2 font-semibold">
                <input
                  type="checkbox"
                  checked={Boolean(form[c.key])}
                  onChange={(e) => setForm({ ...form, [c.key]: e.target.checked })}
                />
                <span>{isAr ? c.ar : c.en}</span>
              </label>
            ))}
            <label className="flex items-center gap-2 font-semibold text-emerald-700 dark:text-emerald-300">
              <input
                type="checkbox"
                checked={form.attendance_auto_sync}
                onChange={(e) => setForm({ ...form, attendance_auto_sync: e.target.checked })}
              />
              <span>{isAr ? "مزامنة الحضور اليومي تلقائياً" : "Auto-Sync Daily Attendance"}</span>
            </label>
          </div>
        </div>
      </CrudModal>

      {/* Attach Recording Modal */}
      <CrudModal
        open={Boolean(recModalSession)}
        isAr={isAr}
        title={terms.saveRecordingTitle}
        onClose={() => setRecModalSession(null)}
        onSubmit={handleAttachRecording}
        busy={busy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <div>
            <label className="block font-semibold text-slate-600">
              {isAr ? "اختر فيديو موجود في استوديو الوسائط:" : "Pick Existing Video from Media Studio:"}
            </label>
            <select
              value={recForm.recording_video_id}
              onChange={(e) => setRecForm({ ...recForm, recording_video_id: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "— أو أدخل رابط تسجيل جديد بالأسفل —" : "— Or register a new recording URL below —"}</option>
              {videos.map((v) => (
                <option key={String(v.id)} value={String(v.id)}>
                  {String(isAr ? v.title_ar : v.title_en)} ({String(v.source_type)})
                </option>
              ))}
            </select>
          </div>

          {!recForm.recording_video_id && (
            <div className="space-y-2 rounded-xl border border-slate-200 p-3 dark:border-white/10">
              <div className="grid gap-2 sm:grid-cols-2">
                <input
                  value={recForm.title_en}
                  onChange={(e) => setRecForm({ ...recForm, title_en: e.target.value })}
                  placeholder="Recording Title (EN)"
                  className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                />
                <input
                  dir="rtl"
                  value={recForm.title_ar}
                  onChange={(e) => setRecForm({ ...recForm, title_ar: e.target.value })}
                  placeholder="عنوان التسجيل (عربي)"
                  className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                />
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                <select
                  value={recForm.source_type}
                  onChange={(e) => setRecForm({ ...recForm, source_type: e.target.value as typeof recForm.source_type })}
                  className="rounded-lg border px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
                >
                  <option value="HLS_STREAM">HLS_STREAM</option>
                  <option value="YOUTUBE">YOUTUBE</option>
                  <option value="VIMEO">VIMEO</option>
                </select>
                <input
                  dir="ltr"
                  value={recForm.external_url}
                  onChange={(e) => setRecForm({ ...recForm, external_url: e.target.value })}
                  placeholder="https://..."
                  className="sm:col-span-2 rounded-lg border px-2.5 py-1.5 font-mono dark:border-white/10 dark:bg-slate-950"
                />
              </div>
            </div>
          )}

          <div>
            <label className="block font-semibold text-slate-600">
              {isAr ? "إضافة التسجيل تلقائياً كدرس فيديو داخل مقرر (اختياري):" : "Auto-Attach as Course Video Lesson (Optional):"}
            </label>
            <select
              value={recForm.attach_to_course_id}
              onChange={(e) => setRecForm({ ...recForm, attach_to_course_id: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "لا تقم بإضافته لمقرر" : "Do not attach to a course"}</option>
              {courses.map((c) => (
                <option key={String(c.id)} value={String(c.id)}>
                  {String(c.code)} — {String(isAr ? c.title_ar : c.title_en)}
                </option>
              ))}
            </select>
          </div>
        </div>
      </CrudModal>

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
