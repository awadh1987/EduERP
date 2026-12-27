"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
} from "@/components/shared/CrudPrimitives";
import BookDocumentPreviewModal, {
  type PreviewableDocument,
} from "@/components/shared/BookDocumentPreviewModal";
import SelfPacedChaptersStudioTab from "@/components/dashboard/SelfPacedChaptersStudioTab";

interface LmsCourseItem {
  id: string;
  campus_id: string | null;
  program_grade_id: string;
  grade_code?: string;
  grade_name_en?: string;
  grade_name_ar?: string;
  section_id: string | null;
  section_name_en?: string | null;
  section_name_ar?: string | null;
  subject_id: string;
  subject_code?: string;
  subject_name_en?: string;
  subject_name_ar?: string;
  subject_color_hex?: string;
  teacher_id: string;
  teacher_name_en?: string | null;
  teacher_name_ar?: string | null;
  academic_year_id?: string | null;
  academic_term_id?: string | null;
  code: string;
  title_en: string;
  title_ar: string;
  description_en?: string | null;
  description_ar?: string | null;
  cover_image_url?: string | null;
  is_published: boolean;
  completion_rule: string;
  delivery_mode?: "LIVE_COHORT" | "SELF_PACED_CHAPTERS" | "BLENDED_HYBRID";
  estimated_hours?: number;
  self_paced_retakes_unlimited?: boolean;
  mastery_pass_percent?: number;
  module_count?: number;
  lesson_count?: number;
  assignment_count?: number;
  chapter_count?: number;
  topic_count?: number;
}

interface LmsLessonItem {
  id: string;
  module_id: string;
  sequence_order: number;
  title_en: string;
  title_ar: string;
  lesson_type: string;
  media_video_id?: string | null;
  vault_doc_id?: string | null;
  curriculum_resource_id?: string | null;
  live_session_id?: string | null;
  assignment_id?: string | null;
  content_media_url?: string | null;
  external_url?: string | null;
  body_html_en?: string | null;
  body_html_ar?: string | null;
  duration_seconds: number;
  is_mandatory: boolean;
  is_published: boolean;
  video_title_en?: string | null;
  video_title_ar?: string | null;
  curriculum_resource_title_en?: string | null;
  curriculum_resource_title_ar?: string | null;
  vault_doc_title_en?: string | null;
  vault_doc_title_ar?: string | null;
  document_stream_url?: string | null;
  curriculum_resource_mime?: string | null;
  vault_doc_mime?: string | null;
}

interface LmsModuleItem {
  id: string;
  course_id: string;
  sequence_order: number;
  title_en: string;
  title_ar: string;
  summary_en?: string | null;
  summary_ar?: string | null;
  unlock_at?: string | null;
  prerequisite_module_id?: string | null;
  is_published: boolean;
  lessons: LmsLessonItem[];
}

interface LmsAssignmentItem {
  id: string;
  course_id: string;
  course_code?: string;
  course_title_en?: string;
  course_title_ar?: string;
  module_id?: string | null;
  title_en: string;
  title_ar: string;
  instructions_en?: string | null;
  instructions_ar?: string | null;
  max_score: number;
  due_at: string;
  late_policy: string;
  is_published: boolean;
  submission_count?: number;
  pending_grading_count?: number;
}

interface GradingQueueItem {
  id: string;
  assignment_id: string;
  course_code: string;
  course_title_en: string;
  course_title_ar: string;
  assignment_title_en: string;
  assignment_title_ar: string;
  max_score: number;
  student_name_en: string;
  student_name_ar: string;
  admission_no: string;
  version_number: number;
  status: string;
  submission_text: string | null;
  file_media_url: string | null;
  original_filename: string | null;
  is_late: boolean;
  raw_score: number | null;
  final_score: number | null;
  instructor_feedback: string | null;
  submitted_at: string | null;
}

interface LmsAnalyticsOverview {
  total_courses: number;
  published_courses: number;
  total_lessons: number;
  active_learners: number;
  completion_rate_pct: number;
  total_watch_seconds: number;
  video_studio_count: number;
  live_sessions_count: number;
  live_now_count: number;
  overdue_assignments_count: number;
  pending_grading_count: number;
  subject_heatmap: Array<{
    subject_id: string;
    subject_code: string;
    subject_en: string;
    subject_ar: string;
    color_hex: string;
    courses_count: number;
    lessons_count: number;
    active_students: number;
    watch_seconds: number;
    completion_pct: number;
  }>;
}

interface CourseAnalyticsDetail {
  course_id: string;
  course_code: string;
  title_en: string;
  title_ar: string;
  modules_count: number;
  lessons_count: number;
  active_students: number;
  total_watch_seconds: number;
  avg_lesson_completion_pct: number;
  overdue_assignments_count: number;
  pending_grading_count: number;
  lesson_heatmap: Array<{
    lesson_id: string;
    title_en: string;
    title_ar: string;
    lesson_type: string;
    learners_started: number;
    learners_completed: number;
    total_watch_seconds: number;
    avg_completion_pct: number;
  }>;
  student_progress: Array<{
    student_id: string;
    admission_no: string;
    full_name_en: string;
    full_name_ar: string;
    completed_lessons: number;
    watch_seconds: number;
    avg_completion_pct: number;
  }>;
}

type StudioTab = "catalog" | "builder" | "chapters" | "assignments" | "analytics";

export default function LmsCourseStudioPanel({
  campusId,
  initialTab = "catalog",
}: {
  campusId?: string;
  initialTab?: StudioTab;
}) {
  const { locale, isAr, brand } = useLocale();
  const instTerms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [tab, setTab] = useState<StudioTab>(initialTab);
  const [courses, setCourses] = useState<LmsCourseItem[]>([]);
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [years, setYears] = useState<Array<Record<string, unknown>>>([]);
  const [terms, setTerms] = useState<Array<Record<string, unknown>>>([]);
  const [staff, setStaff] = useState<Array<Record<string, unknown>>>([]);
  const [studioVideos, setStudioVideos] = useState<Array<Record<string, unknown>>>([]);
  const [liveSessions, setLiveSessions] = useState<Array<Record<string, unknown>>>([]);
  const [vaultDocs, setVaultDocs] = useState<Array<Record<string, unknown>>>([]);

  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);
  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);

  // Course Create/Edit Modal
  const [courseModalOpen, setCourseModalOpen] = useState(false);
  const [editingCourse, setEditingCourse] = useState<LmsCourseItem | null>(null);
  const [coverFile, setCoverFile] = useState<File | null>(null);
  const [courseForm, setCourseForm] = useState({
    code: "",
    title_en: "",
    title_ar: "",
    description_en: "",
    description_ar: "",
    program_grade_id: "",
    section_id: "",
    subject_id: "",
    teacher_id: "",
    academic_year_id: "",
    academic_term_id: "",
    is_published: true,
    delivery_mode: "BLENDED_HYBRID" as "LIVE_COHORT" | "SELF_PACED_CHAPTERS" | "BLENDED_HYBRID",
    estimated_hours: 10,
    mastery_pass_percent: 70,
    self_paced_retakes_unlimited: true,
  });

  // Builder State
  const [selectedCourseId, setSelectedCourseId] = useState("");
  const [courseDetail, setCourseDetail] = useState<{
    modules: LmsModuleItem[];
    assignments: LmsAssignmentItem[];
  } | null>(null);

  // Module Modal
  const [moduleModalOpen, setModuleModalOpen] = useState(false);
  const [moduleForm, setModuleForm] = useState({
    title_en: "",
    title_ar: "",
    summary_en: "",
    unlock_at: "",
    prerequisite_module_id: "",
    is_published: true,
  });

  // Lesson Modal
  const [lessonModalModuleId, setLessonModalModuleId] = useState<string | null>(null);
  const [lessonForm, setLessonForm] = useState({
    title_en: "",
    title_ar: "",
    lesson_type: "VIDEO" as "VIDEO" | "DOCUMENT" | "RICH_TEXT" | "LIVE_SESSION" | "ASSIGNMENT" | "QUIZ",
    media_video_id: "",
    vault_doc_id: "",
    live_session_id: "",
    assignment_id: "",
    body_html_en: "",
    body_html_ar: "",
    duration_seconds: 600,
    is_mandatory: true,
    is_published: true,
  });

  // Assignments & Grading Queue State
  const [assignments, setAssignments] = useState<LmsAssignmentItem[]>([]);
  const [gradingQueue, setGradingQueue] = useState<GradingQueueItem[]>([]);
  const [queueFilter, setQueueFilter] = useState<"PENDING" | "GRADED" | "ALL">("PENDING");
  const [asgnModalOpen, setAsgnModalOpen] = useState(false);
  const [asgnForm, setAsgnForm] = useState({
    course_id: "",
    title_en: "",
    title_ar: "",
    instructions_en: "",
    instructions_ar: "",
    max_score: 100,
    due_at: "",
    late_policy: "PENALTY_PER_DAY" as "REJECT_LATE" | "ALLOW_NO_PENALTY" | "PENALTY_PER_DAY",
    is_published: true,
  });
  const [gradingSub, setGradingSub] = useState<GradingQueueItem | null>(null);
  const [gradeScore, setGradeScore] = useState<number>(85);
  const [gradeFeedback, setGradeFeedback] = useState("");

  // Analytics State
  const [analyticsOverview, setAnalyticsOverview] = useState<LmsAnalyticsOverview | null>(null);
  const [courseAnalytics, setCourseAnalytics] = useState<CourseAnalyticsDetail | null>(null);

  useEffect(() => {
    setTab(initialTab);
  }, [initialTab]);

  const loadBaseData = useCallback(async () => {
    setError(null);
    try {
      const qs = search.trim() ? `?search=${encodeURIComponent(search.trim())}` : "";
      const [c, p, sec, sub, ay, t, stf, vids, ls, vdocs] = await Promise.all([
        clientApiFetch<LmsCourseItem[]>(`/api/v1/lms/courses${qs}`, { locale }),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/years", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/terms", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/staff", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/videos", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/live-sessions", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>("/api/v1/documents/vault", { locale }).catch(() => []),
      ]);
      const cList = Array.isArray(c) ? c : [];
      setCourses(cList);
      setPrograms(Array.isArray(p) ? p : []);
      setSections(Array.isArray(sec) ? sec : []);
      setSubjects(Array.isArray(sub) ? sub : []);
      setYears(Array.isArray(ay) ? ay : []);
      setTerms(Array.isArray(t) ? t : []);
      setStaff(Array.isArray(stf) ? stf : []);
      setStudioVideos(Array.isArray(vids) ? vids : []);
      setLiveSessions(Array.isArray(ls) ? ls : []);
      setVaultDocs(Array.isArray(vdocs) ? vdocs : vdocs.items || []);
      if (cList[0]?.id && !selectedCourseId) {
        setSelectedCourseId(cList[0].id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load LMS Studio.");
    }
  }, [locale, search, selectedCourseId]);

  useEffect(() => {
    loadBaseData();
  }, [loadBaseData]);

  const loadCourseDetail = useCallback(async () => {
    if (!selectedCourseId) {
      setCourseDetail(null);
      return;
    }
    try {
      const detail = await clientApiFetch<{
        modules: LmsModuleItem[];
        assignments: LmsAssignmentItem[];
      }>(`/api/v1/lms/courses/${selectedCourseId}`, { locale });
      setCourseDetail(detail);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load course builder.");
    }
  }, [selectedCourseId, locale]);

  useEffect(() => {
    if (tab === "builder") loadCourseDetail();
  }, [tab, loadCourseDetail]);

  const loadAssignmentsAndQueue = useCallback(async () => {
    try {
      const [asgns, queue] = await Promise.all([
        clientApiFetch<LmsAssignmentItem[]>("/api/v1/lms/assignments", { locale }),
        clientApiFetch<GradingQueueItem[]>(`/api/v1/lms/grading-queue?status_filter=${queueFilter}`, { locale }),
      ]);
      setAssignments(Array.isArray(asgns) ? asgns : []);
      setGradingQueue(Array.isArray(queue) ? queue : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load assignments & grading queue.");
    }
  }, [locale, queueFilter]);

  useEffect(() => {
    if (tab === "assignments") loadAssignmentsAndQueue();
  }, [tab, loadAssignmentsAndQueue]);

  const loadAnalytics = useCallback(async () => {
    try {
      const ov = await clientApiFetch<LmsAnalyticsOverview>("/api/v1/lms/analytics/overview", { locale });
      setAnalyticsOverview(ov);
      if (selectedCourseId) {
        const ca = await clientApiFetch<CourseAnalyticsDetail>(
          `/api/v1/lms/courses/${selectedCourseId}/analytics`,
          { locale },
        );
        setCourseAnalytics(ca);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load LMS analytics.");
    }
  }, [locale, selectedCourseId]);

  useEffect(() => {
    if (tab === "analytics") loadAnalytics();
  }, [tab, loadAnalytics]);

  function openCourseModal(course: LmsCourseItem | null) {
    setEditingCourse(course);
    setCoverFile(null);
    setModalErr(null);
    if (course) {
      setCourseForm({
        code: course.code,
        title_en: course.title_en,
        title_ar: course.title_ar,
        description_en: course.description_en || "",
        description_ar: course.description_ar || "",
        program_grade_id: course.program_grade_id || "",
        section_id: course.section_id || "",
        subject_id: course.subject_id || "",
        teacher_id: course.teacher_id || "",
        academic_year_id: course.academic_year_id || "",
        academic_term_id: course.academic_term_id || "",
        is_published: course.is_published,
        delivery_mode: course.delivery_mode || "BLENDED_HYBRID",
        estimated_hours: course.estimated_hours ?? 10,
        mastery_pass_percent: course.mastery_pass_percent ?? 70,
        self_paced_retakes_unlimited: course.self_paced_retakes_unlimited ?? true,
      });
    } else {
      setCourseForm({
        code: "",
        title_en: "",
        title_ar: "",
        description_en: "",
        description_ar: "",
        program_grade_id: String(programs[0]?.id || ""),
        section_id: "",
        subject_id: String(subjects[0]?.id || ""),
        teacher_id: "",
        academic_year_id: String(years[0]?.id || ""),
        academic_term_id: String(terms[0]?.id || ""),
        is_published: true,
        delivery_mode: "BLENDED_HYBRID",
        estimated_hours: 10,
        mastery_pass_percent: 70,
        self_paced_retakes_unlimited: true,
      });
    }
    setCourseModalOpen(true);
  }

  async function handleSaveCourse() {
    setBusy(true);
    setModalErr(null);
    setNotice(null);
    try {
      let targetCourseId = editingCourse?.id || "";
      if (editingCourse) {
        await clientApiFetch(`/api/v1/lms/courses/${editingCourse.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            title_en: courseForm.title_en.trim(),
            title_ar: courseForm.title_ar.trim() || courseForm.title_en.trim(),
            description_en: courseForm.description_en.trim() || null,
            description_ar: courseForm.description_ar.trim() || null,
            program_grade_id: courseForm.program_grade_id || undefined,
            section_id: courseForm.section_id || null,
            subject_id: courseForm.subject_id || undefined,
            teacher_id: courseForm.teacher_id || undefined,
            academic_year_id: courseForm.academic_year_id || undefined,
            academic_term_id: courseForm.academic_term_id || undefined,
            is_published: courseForm.is_published,
            delivery_mode: courseForm.delivery_mode,
            estimated_hours: Number(courseForm.estimated_hours) || 10,
            mastery_pass_percent: Number(courseForm.mastery_pass_percent) || 70,
            self_paced_retakes_unlimited: courseForm.self_paced_retakes_unlimited,
          }),
        });
      } else {
        const created = await clientApiFetch<{ id: string }>("/api/v1/lms/courses", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: campusId || undefined,
            code: courseForm.code.trim().toUpperCase(),
            title_en: courseForm.title_en.trim(),
            title_ar: courseForm.title_ar.trim() || courseForm.title_en.trim(),
            description_en: courseForm.description_en.trim() || undefined,
            description_ar: courseForm.description_ar.trim() || undefined,
            program_grade_id: courseForm.program_grade_id,
            section_id: courseForm.section_id || undefined,
            subject_id: courseForm.subject_id,
            teacher_id: courseForm.teacher_id || undefined,
            academic_year_id: courseForm.academic_year_id || undefined,
            academic_term_id: courseForm.academic_term_id || undefined,
            is_published: courseForm.is_published,
            delivery_mode: courseForm.delivery_mode,
            estimated_hours: Number(courseForm.estimated_hours) || 10,
            mastery_pass_percent: Number(courseForm.mastery_pass_percent) || 70,
            self_paced_retakes_unlimited: courseForm.self_paced_retakes_unlimited,
          }),
        });
        targetCourseId = created.id;
      }

      if (coverFile && targetCourseId) {
        const fd = new FormData();
        fd.append("file", coverFile);
        await clientApiFetch(`/api/v1/lms/courses/${targetCourseId}/cover`, {
          method: "POST",
          locale,
          body: fd,
        });
      }
      setCourseModalOpen(false);
      setNotice(editingCourse ? (isAr ? "تم تحديث المقرر." : "Course updated.") : isAr ? "تم إنشاء المقرر بنجاح." : "Course created.");
      await loadBaseData();
      if (targetCourseId) setSelectedCourseId(targetCourseId);
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save course.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleCoursePublish(course: LmsCourseItem) {
    try {
      await clientApiFetch(`/api/v1/lms/courses/${course.id}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ is_published: !course.is_published }),
      });
      await loadBaseData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to toggle publish.");
    }
  }

  async function handleCreateModule() {
    if (!selectedCourseId) return;
    setBusy(true);
    setModalErr(null);
    try {
      const nextSeq = (courseDetail?.modules.length || 0) + 1;
      await clientApiFetch(`/api/v1/lms/courses/${selectedCourseId}/modules`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          sequence_order: nextSeq,
          title_en: moduleForm.title_en.trim(),
          title_ar: moduleForm.title_ar.trim() || moduleForm.title_en.trim(),
          summary_en: moduleForm.summary_en.trim() || undefined,
          unlock_at: moduleForm.unlock_at ? new Date(moduleForm.unlock_at).toISOString() : undefined,
          prerequisite_module_id: moduleForm.prerequisite_module_id || undefined,
          is_published: moduleForm.is_published,
        }),
      });
      setModuleModalOpen(false);
      setNotice(isAr ? "تمت إضافة الوحدة الدراسية." : "Module added.");
      await loadCourseDetail();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create module.");
    } finally {
      setBusy(false);
    }
  }

  async function moveModule(index: number, delta: -1 | 1) {
    if (!courseDetail || !selectedCourseId) return;
    const mods = [...courseDetail.modules];
    const target = index + delta;
    if (target < 0 || target >= mods.length) return;
    [mods[index], mods[target]] = [mods[target], mods[index]];
    try {
      await clientApiFetch(`/api/v1/lms/courses/${selectedCourseId}/modules/reorder`, {
        method: "POST",
        locale,
        body: JSON.stringify({ ordered_ids: mods.map((m) => m.id) }),
      });
      await loadCourseDetail();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Reorder failed.");
    }
  }

  async function handleCreateLesson() {
    if (!lessonModalModuleId) return;
    setBusy(true);
    setModalErr(null);
    try {
      const mod = courseDetail?.modules.find((m) => m.id === lessonModalModuleId);
      const nextSeq = (mod?.lessons.length || 0) + 1;
      await clientApiFetch(`/api/v1/lms/modules/${lessonModalModuleId}/lessons`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          sequence_order: nextSeq,
          title_en: lessonForm.title_en.trim(),
          title_ar: lessonForm.title_ar.trim() || lessonForm.title_en.trim(),
          lesson_type: lessonForm.lesson_type,
          media_video_id: lessonForm.media_video_id || undefined,
          vault_doc_id: lessonForm.vault_doc_id || undefined,
          live_session_id: lessonForm.live_session_id || undefined,
          assignment_id: lessonForm.assignment_id || undefined,
          body_html_en: lessonForm.body_html_en.trim() || undefined,
          body_html_ar: lessonForm.body_html_ar.trim() || undefined,
          duration_seconds: Math.max(0, Number(lessonForm.duration_seconds) || 0),
          is_mandatory: lessonForm.is_mandatory,
          is_published: lessonForm.is_published,
        }),
      });
      setLessonModalModuleId(null);
      setNotice(isAr ? "تمت إضافة الدرس." : "Lesson added.");
      await loadCourseDetail();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to add lesson.");
    } finally {
      setBusy(false);
    }
  }

  async function moveLesson(mod: LmsModuleItem, index: number, delta: -1 | 1) {
    const list = [...mod.lessons];
    const target = index + delta;
    if (target < 0 || target >= list.length) return;
    [list[index], list[target]] = [list[target], list[index]];
    try {
      await clientApiFetch(`/api/v1/lms/modules/${mod.id}/lessons/reorder`, {
        method: "POST",
        locale,
        body: JSON.stringify({ ordered_ids: list.map((l) => l.id) }),
      });
      await loadCourseDetail();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to reorder lessons.");
    }
  }

  async function handleCreateAssignment() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/lms/assignments", {
        method: "POST",
        locale,
        body: JSON.stringify({
          course_id: asgnForm.course_id || selectedCourseId,
          title_en: asgnForm.title_en.trim(),
          title_ar: asgnForm.title_ar.trim() || asgnForm.title_en.trim(),
          instructions_en: asgnForm.instructions_en.trim() || undefined,
          instructions_ar: asgnForm.instructions_ar.trim() || undefined,
          max_score: Number(asgnForm.max_score) || 100,
          due_at: new Date(asgnForm.due_at).toISOString(),
          late_policy: asgnForm.late_policy,
          is_published: asgnForm.is_published,
        }),
      });
      setAsgnModalOpen(false);
      setNotice(isAr ? "تم إنشاء الواجب." : "Assignment created.");
      await loadAssignmentsAndQueue();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create assignment.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmitGrade() {
    if (!gradingSub) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch(`/api/v1/lms/assignment-submissions/${gradingSub.id}/grade`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({
          raw_score: Number(gradeScore),
          instructor_feedback: gradeFeedback.trim() || undefined,
        }),
      });
      setGradingSub(null);
      setNotice(isAr ? "تم اعتماد درجة الطالب وإرسال التغذية الراجعة." : "Submission graded & feedback saved.");
      await loadAssignmentsAndQueue();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Grading failed.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(deleting.url, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم الحذف." : "Deleted.");
      await loadBaseData();
      if (tab === "builder") await loadCourseDetail();
      if (tab === "assignments") await loadAssignmentsAndQueue();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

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

      {/* Multi-Tab Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
            {isAr ? "استوديو المقررات والتعليم الإلكتروني (LMS)" : "LMS Course Studio"}
          </h2>
          <p className="text-xs text-slate-500">
            {isAr
              ? "كتالوج المقررات، منشئ الوحدات والدروس، الواجبات وطابور التصحيح، وتحليلات التفاعل."
              : "Courses Catalog, Drag/Reorder Course Builder, Assignments & Grading Queue, and LMS Analytics."}
          </p>
        </div>
        <div className="flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-slate-50 p-1 text-xs dark:border-white/10 dark:bg-slate-950">
          {(
            [
              { id: "catalog", en: "Courses Catalog", ar: "كتالوج المقررات" },
              { id: "builder", en: "Course Builder", ar: "منشئ المقرر" },
              { id: "chapters", en: "Self-Paced Chapters & Audio", ar: "الفصول والمحاور الصوتية" },
              { id: "assignments", en: "Assignments & Grading", ar: "الواجبات والتصحيح" },
              { id: "analytics", en: "LMS Analytics", ar: "تحليلات LMS" },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`rounded-lg px-3 py-1.5 font-bold transition ${
                tab === t.id
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "text-slate-600 hover:bg-white dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {isAr ? t.ar : t.en}
            </button>
          ))}
        </div>
      </div>

      {/* TAB 1: COURSES CATALOG */}
      {tab === "catalog" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "كتالوج المقررات الإلكترونية" : "Courses Catalog"}
            totalCount={courses.length}
            search={search}
            onSearchChange={setSearch}
            addLabelAr="إنشاء مقرر جديد"
            addLabelEn="Create Course"
            onAdd={() => openCourseModal(null)}
            onRefresh={loadBaseData}
          />
          {courses.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد مقررات بعد"
              titleEn="No LMS Courses Yet"
              descAr={`أنشئ أول مقرر واربطه بـ${instTerms.programSingular} و${instTerms.subjectSingular} و${instTerms.instructorSingular}.`}
              descEn="Create your first structured course mapped to Grade, Subject & Teacher."
            />
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {courses.map((c) => (
                <div
                  key={c.id}
                  className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-white/10 dark:bg-slate-900"
                >
                  <div
                    style={{ backgroundColor: c.subject_color_hex || "#4F46E5" }}
                    className="relative flex h-32 items-end overflow-hidden p-3 text-white"
                  >
                    {c.cover_image_url && (
                      /* eslint-disable-next-line @next/next/no-img-element */
                      <img
                        src={c.cover_image_url}
                        alt={isAr ? c.title_ar : c.title_en}
                        className="absolute inset-0 h-full w-full object-cover opacity-80"
                      />
                    )}
                    <div className="relative z-10 flex w-full items-center justify-between">
                      <span className="rounded-lg bg-black/55 px-2 py-0.5 font-mono text-[11px] font-bold">
                        {c.code}
                      </span>
                      <button
                        type="button"
                        onClick={() => toggleCoursePublish(c)}
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${
                          c.is_published ? "bg-emerald-500 text-white" : "bg-amber-400 text-slate-950"
                        }`}
                      >
                        {c.is_published ? (isAr ? "منشور" : "PUBLISHED") : isAr ? "مسودة" : "DRAFT"}
                      </button>
                    </div>
                  </div>
                  <div className="flex flex-1 flex-col p-4 text-xs">
                    <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                      {isAr ? c.title_ar : c.title_en}
                    </h3>
                    <div className="mt-1.5 flex flex-wrap gap-1.5 text-[11px] text-slate-600 dark:text-slate-400">
                      <span className="rounded bg-slate-100 px-2 py-0.5 dark:bg-slate-800">
                        {isAr ? c.grade_name_ar || c.grade_code : c.grade_name_en || c.grade_code}
                      </span>
                      {c.section_name_en && (
                        <span className="rounded bg-slate-100 px-2 py-0.5 dark:bg-slate-800">
                          {isAr ? c.section_name_ar : c.section_name_en}
                        </span>
                      )}
                      <span className="rounded bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-200">
                        {isAr ? c.subject_name_ar : c.subject_name_en}
                      </span>
                    </div>
                    <div className="mt-2 text-[11px] text-slate-500">
                      👤 {isAr ? c.teacher_name_ar || c.teacher_name_en || "—" : c.teacher_name_en || "—"}
                    </div>
                    <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-2.5 font-mono text-[11px] text-slate-500 dark:border-white/10">
                      <span>{c.chapter_count ?? 0} {isAr ? "فصول ذاتية" : "chapters"}</span>
                      <span>{c.lesson_count ?? 0} {isAr ? "دروس" : "lessons"}</span>
                      <span>{c.estimated_hours ?? 10}h</span>
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-200">
                        {c.delivery_mode || "BLENDED_HYBRID"}
                      </span>
                      <span className="rounded-full bg-emerald-50 px-2 py-0.5 font-mono text-[10px] font-bold text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-200">
                        {isAr ? `إتقان ${c.mastery_pass_percent ?? 70}%` : `Pass ${c.mastery_pass_percent ?? 70}%`}
                      </span>
                    </div>
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedCourseId(c.id);
                          setTab("chapters");
                        }}
                        className="flex-1 rounded-xl bg-emerald-600 px-2.5 py-1.5 font-bold text-white hover:bg-emerald-500"
                      >
                        {isAr ? "🎧 الفصول والصوت" : "🎧 Chapters & Audio"}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedCourseId(c.id);
                          setTab("builder");
                        }}
                        className="rounded-xl bg-indigo-600 px-2.5 py-1.5 font-bold text-white hover:bg-indigo-500"
                      >
                        {isAr ? "الوحدات" : "Modules"}
                      </button>
                      <button
                        type="button"
                        onClick={() => openCourseModal(c)}
                        className="rounded-xl border border-slate-200 px-2.5 py-1.5 font-semibold hover:bg-slate-50 dark:border-white/10"
                      >
                        {isAr ? "تعديل" : "Edit"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleting({ url: `/api/v1/lms/courses/${c.id}`, label: c.code })}
                        className="rounded-xl border border-rose-200 px-2.5 py-1.5 font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-500/30"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: COURSE BUILDER */}
      {tab === "builder" && (
        <div className="space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "المقرر المختار:" : "Active Course:"}
              </span>
              <select
                value={selectedCourseId}
                onChange={(e) => setSelectedCourseId(e.target.value)}
                className="min-w-[240px] rounded-xl border px-3 py-2 font-semibold dark:border-white/10 dark:bg-slate-950"
              >
                <option value="">{isAr ? "اختر مقرراً..." : "Select course..."}</option>
                {courses.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.code} — {isAr ? c.title_ar : c.title_en}
                  </option>
                ))}
              </select>
            </div>
            {selectedCourseId && (
              <button
                type="button"
                onClick={() => {
                  setModalErr(null);
                  setModuleForm({
                    title_en: "",
                    title_ar: "",
                    summary_en: "",
                    unlock_at: "",
                    prerequisite_module_id: "",
                    is_published: true,
                  });
                  setModuleModalOpen(true);
                }}
                className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-500"
              >
                {isAr ? "+ إضافة وحدة / فصل" : "+ Add Module / Chapter"}
              </button>
            )}
          </div>

          {!selectedCourseId || !courseDetail ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="اختر مقرراً للبدء"
              titleEn="Select a Course"
              descAr="اختر مقرراً من القائمة لبناء الوحدات والدروس."
              descEn="Select a course above to build its modules and lessons."
            />
          ) : courseDetail.modules.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا توجد وحدات في هذا المقرر"
              titleEn="No Modules Yet"
              descAr="أضف الوحدة الأولى لبناء الدروس."
              descEn="Add your first chapter/module above."
            />
          ) : (
            <div className="space-y-4">
              {courseDetail.modules.map((mod, mIdx) => (
                <div
                  key={mod.id}
                  className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 dark:border-white/10">
                    <div>
                      <span className="me-2 rounded bg-indigo-100 px-2 py-0.5 font-mono font-bold text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
                        M{mod.sequence_order}
                      </span>
                      <span className="text-sm font-extrabold text-slate-900 dark:text-white">
                        {isAr ? mod.title_ar : mod.title_en}
                      </span>
                      {mod.unlock_at && (
                        <span className="ms-2 font-mono text-[11px] text-amber-700">
                          🔒 {new Date(mod.unlock_at).toLocaleDateString()}
                        </span>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        disabled={mIdx === 0}
                        onClick={() => moveModule(mIdx, -1)}
                        className="rounded-lg border px-2 py-1 font-bold disabled:opacity-40"
                        title="Move Up"
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        disabled={mIdx === courseDetail.modules.length - 1}
                        onClick={() => moveModule(mIdx, 1)}
                        className="rounded-lg border px-2 py-1 font-bold disabled:opacity-40"
                        title="Move Down"
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setModalErr(null);
                          setLessonForm({
                            title_en: "",
                            title_ar: "",
                            lesson_type: "VIDEO",
                            media_video_id: "",
                            vault_doc_id: "",
                            live_session_id: "",
                            assignment_id: "",
                            body_html_en: "",
                            body_html_ar: "",
                            duration_seconds: 600,
                            is_mandatory: true,
                            is_published: true,
                          });
                          setLessonModalModuleId(mod.id);
                        }}
                        className="rounded-lg bg-emerald-600 px-3 py-1 font-bold text-white hover:bg-emerald-500"
                      >
                        {isAr ? "+ إضافة درس" : "+ Add Lesson"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleting({ url: `/api/v1/lms/modules/${mod.id}`, label: mod.title_en })}
                        className="rounded-lg border border-rose-200 px-2.5 py-1 font-semibold text-rose-700"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  </div>

                  {mod.lessons.length === 0 ? (
                    <div className="py-4 text-center text-slate-400">
                      {isAr ? "لا توجد دروس في هذه الوحدة." : "No lessons in this module yet."}
                    </div>
                  ) : (
                    <div className="mt-3 space-y-2">
                      {mod.lessons.map((les, lIdx) => (
                        <div
                          key={les.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-100 bg-slate-50 px-3 py-2.5 dark:border-white/10 dark:bg-slate-950"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-[11px] font-bold text-slate-400">#{les.sequence_order}</span>
                            <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                              {les.lesson_type}
                            </span>
                            <span className="font-bold text-slate-900 dark:text-white">
                              {isAr ? les.title_ar : les.title_en}
                            </span>
                            {les.video_title_en && (
                              <span className="text-[11px] text-emerald-700 dark:text-emerald-300">
                                🎬 {isAr ? les.video_title_ar || les.video_title_en : les.video_title_en}
                              </span>
                            )}
                            {les.document_stream_url && (
                              <button
                                type="button"
                                onClick={() =>
                                  setPreviewDoc({
                                    id: les.id,
                                    title_en: les.title_en,
                                    title_ar: les.title_ar,
                                    resource_type: "DOCUMENT",
                                    mime_type: les.curriculum_resource_mime || les.vault_doc_mime || "application/pdf",
                                    stream_url: les.document_stream_url,
                                    is_downloadable: true,
                                  })
                                }
                                className="text-[11px] font-bold text-indigo-600 hover:underline"
                              >
                                📖 {isAr ? "معاينة المستند" : "Preview Doc"}
                              </button>
                            )}
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono text-[10px] text-slate-500">
                              {Math.round((les.duration_seconds || 0) / 60)}m
                            </span>
                            <button
                              type="button"
                              disabled={lIdx === 0}
                              onClick={() => moveLesson(mod, lIdx, -1)}
                              className="rounded border px-1.5 py-0.5 disabled:opacity-40"
                            >
                              ↑
                            </button>
                            <button
                              type="button"
                              disabled={lIdx === mod.lessons.length - 1}
                              onClick={() => moveLesson(mod, lIdx, 1)}
                              className="rounded border px-1.5 py-0.5 disabled:opacity-40"
                            >
                              ↓
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeleting({ url: `/api/v1/lms/lessons/${les.id}`, label: les.title_en })}
                              className="rounded border border-rose-200 px-2 py-0.5 text-rose-700"
                            >
                              ✕
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 2B: SELF-PACED CHAPTERS, AUDIO & MASTERY QUIZ BUILDER */}
      {tab === "chapters" && (
        <SelfPacedChaptersStudioTab
          courses={courses}
          selectedCourseId={selectedCourseId}
          onSelectCourse={setSelectedCourseId}
          onChanged={loadBaseData}
        />
      )}

      {/* TAB 3: ASSIGNMENTS & GRADING QUEUE */}
      {tab === "assignments" && (
        <div className="grid gap-5 lg:grid-cols-2 text-xs">
          {/* Assignments List */}
          <div className="rounded-2xl border border-slate-200 bg-white p-4 space-y-3 dark:border-white/10 dark:bg-slate-900">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-extrabold">{isAr ? `الواجبات (${assignments.length})` : `Assignments (${assignments.length})`}</h3>
              <button
                type="button"
                onClick={() => {
                  setModalErr(null);
                  const nextWeek = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 16);
                  setAsgnForm({
                    course_id: selectedCourseId || courses[0]?.id || "",
                    title_en: "",
                    title_ar: "",
                    instructions_en: "",
                    instructions_ar: "",
                    max_score: 100,
                    due_at: nextWeek,
                    late_policy: "PENALTY_PER_DAY",
                    is_published: true,
                  });
                  setAsgnModalOpen(true);
                }}
                className="rounded-xl bg-indigo-600 px-3 py-1.5 font-bold text-white"
              >
                {isAr ? "+ واجب جديد" : "+ New Assignment"}
              </button>
            </div>
            {assignments.length === 0 ? (
              <div className="py-6 text-center text-slate-400">
                {isAr ? "لا توجد واجبات بعد." : "No assignments created yet."}
              </div>
            ) : (
              <div className="space-y-2">
                {assignments.map((a) => (
                  <div key={a.id} className="rounded-xl border border-slate-200 p-3 dark:border-white/10">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-mono text-[10px] text-indigo-600">{a.course_code}</div>
                        <div className="font-bold text-slate-900 dark:text-white">
                          {isAr ? a.title_ar : a.title_en}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setDeleting({ url: `/api/v1/lms/assignments/${a.id}`, label: a.title_en })}
                        className="text-rose-600 hover:underline"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-3 font-mono text-[11px] text-slate-500">
                      <span>Max: {a.max_score}</span>
                      <span>Due: {new Date(a.due_at).toLocaleDateString()}</span>
                      <span>Subs: {a.submission_count ?? 0}</span>
                      {(a.pending_grading_count ?? 0) > 0 && (
                        <span className="font-bold text-amber-600">
                          {a.pending_grading_count} {isAr ? "بانتظار التصحيح" : "pending"}
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Grading Queue */}
          <div className="rounded-2xl border border-slate-200 bg-white p-4 space-y-3 dark:border-white/10 dark:bg-slate-900">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-extrabold">{isAr ? "طابور التصحيح والتقييم" : "Grading Queue"}</h3>
              <select
                value={queueFilter}
                onChange={(e) => setQueueFilter(e.target.value as typeof queueFilter)}
                className="rounded-lg border px-2.5 py-1 dark:border-white/10 dark:bg-slate-950"
              >
                <option value="PENDING">{isAr ? "بانتظار التصحيح" : "Pending Grading"}</option>
                <option value="GRADED">{isAr ? "مصححة" : "Graded"}</option>
                <option value="ALL">{isAr ? "الكل" : "All"}</option>
              </select>
            </div>
            {gradingQueue.length === 0 ? (
              <div className="py-6 text-center text-slate-400">
                {isAr ? "لا توجد تسليمات في طابور التصحيح." : "No submissions in this queue."}
              </div>
            ) : (
              <div className="space-y-2.5">
                {gradingQueue.map((item) => (
                  <div key={item.id} className="rounded-xl border border-slate-200 p-3 dark:border-white/10">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-bold text-slate-900 dark:text-white">
                          {isAr ? item.student_name_ar : item.student_name_en}{" "}
                          <span className="font-mono text-[10px] text-slate-500">({item.admission_no})</span>
                        </div>
                        <div className="text-[11px] text-slate-600 dark:text-slate-400">
                          {item.course_code} · {isAr ? item.assignment_title_ar : item.assignment_title_en}
                        </div>
                      </div>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          item.status === "GRADED"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {item.status}
                      </span>
                    </div>
                    {item.submission_text && (
                      <p className="mt-2 rounded bg-slate-50 p-2 text-slate-700 dark:bg-slate-950 dark:text-slate-300">
                        {item.submission_text}
                      </p>
                    )}
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                      {item.file_media_url ? (
                        <a
                          href={`/api/v1/lms/assignment-submissions/${item.id}/download`}
                          target="_blank"
                          rel="noreferrer"
                          className="font-semibold text-indigo-600 hover:underline"
                        >
                          📎 {item.original_filename || (isAr ? "عرض ملف التسليم" : "View Attachment")}
                        </a>
                      ) : (
                        <span className="text-slate-400">{isAr ? "بدون مرفق" : "Text only"}</span>
                      )}
                      <div className="flex items-center gap-2">
                        {item.final_score !== null && (
                          <span className="font-mono font-bold text-emerald-700">
                            {item.final_score} / {item.max_score}
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setGradingSub(item);
                            setGradeScore(item.raw_score ?? Math.round(item.max_score * 0.9));
                            setGradeFeedback(item.instructor_feedback || "");
                            setModalErr(null);
                          }}
                          className="rounded-lg bg-indigo-600 px-3 py-1 font-bold text-white hover:bg-indigo-500"
                        >
                          {item.status === "GRADED" ? (isAr ? "تحديث الدرجة" : "Re-Grade") : isAr ? "تصحيح" : "Grade"}
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: LMS ANALYTICS */}
      {tab === "analytics" && (
        <div className="space-y-5 text-xs">
          <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {[
              { label: isAr ? "المقررات" : "Courses", value: `${analyticsOverview?.published_courses ?? 0}/${analyticsOverview?.total_courses ?? 0}` },
              { label: isAr ? "الدروس" : "Lessons", value: analyticsOverview?.total_lessons ?? 0 },
              { label: isAr ? "نسبة الإنجاز %" : "Avg Completion", value: `${analyticsOverview?.completion_rate_pct ?? 0}%` },
              { label: isAr ? "ساعات المشاهدة" : "Watch Hours", value: `${((analyticsOverview?.total_watch_seconds ?? 0) / 3600).toFixed(1)}h` },
              { label: isAr ? "واجبات متأخرة" : "Overdue Tasks", value: analyticsOverview?.overdue_assignments_count ?? 0 },
              { label: isAr ? "بانتظار التصحيح" : "Pending Grading", value: analyticsOverview?.pending_grading_count ?? 0 },
            ].map((k, idx) => (
              <div key={idx} className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{k.label}</div>
                <div className="mt-1 text-2xl font-extrabold tabular-nums">{k.value}</div>
              </div>
            ))}
          </div>

          {/* Subject Engagement Heatmap */}
          <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <h3 className="text-sm font-extrabold">{isAr ? "خريطة التفاعل حسب المادة" : "Subject Engagement Heatmap"}</h3>
            {!analyticsOverview || analyticsOverview.subject_heatmap.length === 0 ? (
              <div className="py-6 text-center text-slate-400">{isAr ? "لا توجد بيانات تفاعل بعد." : "No engagement data yet."}</div>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-start">
                  <thead>
                    <tr className="border-b text-slate-500 dark:border-white/10">
                      <th className="py-2">{isAr ? "المادة" : "Subject"}</th>
                      <th className="py-2">{isAr ? "المقررات" : "Courses"}</th>
                      <th className="py-2">{isAr ? "الدروس" : "Lessons"}</th>
                      <th className="py-2">{isAr ? "الطلاب النشطون" : "Learners"}</th>
                      <th className="py-2">{isAr ? "دقائق المشاهدة" : "Watch Mins"}</th>
                      <th className="py-2">{isAr ? "الإنجاز %" : "Completion"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {analyticsOverview.subject_heatmap.map((h) => (
                      <tr key={h.subject_id}>
                        <td className="py-2.5 font-bold">
                          <span style={{ backgroundColor: h.color_hex }} className="me-2 inline-block h-2.5 w-2.5 rounded-full" />
                          {isAr ? h.subject_ar : h.subject_en}
                        </td>
                        <td className="py-2.5 font-mono">{h.courses_count}</td>
                        <td className="py-2.5 font-mono">{h.lessons_count}</td>
                        <td className="py-2.5 font-mono">{h.active_students}</td>
                        <td className="py-2.5 font-mono">{Math.round(h.watch_seconds / 60)}</td>
                        <td className="py-2.5">
                          <div className="flex items-center gap-2">
                            <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                              <div style={{ width: `${h.completion_pct}%`, backgroundColor: h.color_hex }} className="h-full" />
                            </div>
                            <span className="font-mono font-bold">{h.completion_pct}%</span>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Per-Course Lesson Heatmap */}
          {courseAnalytics && (
            <div className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-extrabold">
                  {isAr ? "تفاعل دروس المقرر:" : "Lesson Engagement Heatmap:"}{" "}
                  {isAr ? courseAnalytics.title_ar : courseAnalytics.title_en}
                </h3>
                <select
                  value={selectedCourseId}
                  onChange={(e) => setSelectedCourseId(e.target.value)}
                  className="rounded-lg border px-2.5 py-1 dark:border-white/10 dark:bg-slate-950"
                >
                  {courses.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.code} — {isAr ? c.title_ar : c.title_en}
                    </option>
                  ))}
                </select>
              </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {courseAnalytics.lesson_heatmap.map((l) => (
                  <div key={l.lesson_id} className="rounded-xl border border-slate-100 bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-950">
                    <div className="font-bold">{isAr ? l.title_ar : l.title_en}</div>
                    <div className="mt-1 flex justify-between font-mono text-[11px] text-slate-500">
                      <span>{l.lesson_type}</span>
                      <span>{l.learners_completed}/{l.learners_started} done · {l.avg_completion_pct}%</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Course Create/Edit Modal */}
      <CrudModal
        open={courseModalOpen}
        isAr={isAr}
        title={editingCourse ? (isAr ? "تعديل المقرر" : "Edit Course") : isAr ? "إنشاء مقرر جديد" : "Create New Course"}
        onClose={() => setCourseModalOpen(false)}
        onSubmit={handleSaveCourse}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            disabled={Boolean(editingCourse)}
            value={courseForm.code}
            onChange={(e) => setCourseForm({ ...courseForm, code: e.target.value.toUpperCase() })}
            placeholder="MATH-G7"
            className="rounded-xl border px-3 py-2 font-mono disabled:opacity-60 dark:border-white/10 dark:bg-slate-950"
          />
          <label className="flex items-center gap-2 font-semibold">
            <input
              type="checkbox"
              checked={courseForm.is_published}
              onChange={(e) => setCourseForm({ ...courseForm, is_published: e.target.checked })}
            />
            <span>{isAr ? "منشور للطلاب" : "Published"}</span>
          </label>
          <input
            required
            value={courseForm.title_en}
            onChange={(e) => setCourseForm({ ...courseForm, title_en: e.target.value })}
            placeholder="Course Title (EN)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <input
            required
            dir="rtl"
            value={courseForm.title_ar}
            onChange={(e) => setCourseForm({ ...courseForm, title_ar: e.target.value })}
            placeholder="عنوان المقرر (عربي)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <select
            required
            value={courseForm.program_grade_id}
            onChange={(e) => setCourseForm({ ...courseForm, program_grade_id: e.target.value })}
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{instTerms.programSingular}...</option>
            {programs.map((p) => (
              <option key={String(p.id)} value={String(p.id)}>{String(isAr ? p.name_ar : p.name_en)}</option>
            ))}
          </select>
          <select
            value={courseForm.section_id}
            onChange={(e) => setCourseForm({ ...courseForm, section_id: e.target.value })}
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{instTerms.allSections} ({isAr ? "اختياري" : "Optional"})</option>
            {sections.map((s) => (
              <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.name_ar : s.name_en)}</option>
            ))}
          </select>
          <select
            required
            value={courseForm.subject_id}
            onChange={(e) => setCourseForm({ ...courseForm, subject_id: e.target.value })}
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{instTerms.subjectSingular}...</option>
            {subjects.map((s) => (
              <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.name_ar : s.name_en)}</option>
            ))}
          </select>
          <select
            value={courseForm.teacher_id}
            onChange={(e) => setCourseForm({ ...courseForm, teacher_id: e.target.value })}
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{isAr ? "المعلم (أنا افتراضياً)" : "Teacher (Default: Me)"}</option>
            {staff.map((st) => (
              <option key={String(st.user_id || st.id)} value={String(st.user_id || st.id)}>
                {String(isAr ? st.full_name_ar || st.full_name_en : st.full_name_en)}
              </option>
            ))}
          </select>
          <select
            value={courseForm.academic_year_id}
            onChange={(e) => setCourseForm({ ...courseForm, academic_year_id: e.target.value })}
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{isAr ? "العام الدراسي..." : "Academic Year..."}</option>
            {years.map((y) => (
              <option key={String(y.id)} value={String(y.id)}>{String(isAr ? y.name_ar : y.name_en)}</option>
            ))}
          </select>
          <select
            value={courseForm.academic_term_id}
            onChange={(e) => setCourseForm({ ...courseForm, academic_term_id: e.target.value })}
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{isAr ? "الفصل الدراسي (اختياري)" : "Academic Term (Optional)"}</option>
            {terms.map((t) => (
              <option key={String(t.id)} value={String(t.id)}>{String(isAr ? t.name_ar : t.name_en)}</option>
            ))}
          </select>
          <select
            value={courseForm.delivery_mode}
            onChange={(e) =>
              setCourseForm({
                ...courseForm,
                delivery_mode: e.target.value as "LIVE_COHORT" | "SELF_PACED_CHAPTERS" | "BLENDED_HYBRID",
              })
            }
            className="rounded-xl border px-3 py-2 font-semibold dark:border-white/10 dark:bg-slate-950"
          >
            <option value="BLENDED_HYBRID">
              {isAr ? "مدمج (فصول ذاتية + محاضرات مباشرة)" : "BLENDED_HYBRID (Self-Paced + Live)"}
            </option>
            <option value="SELF_PACED_CHAPTERS">
              {isAr ? "تعلم ذاتي بالفصول والصوت فقط" : "SELF_PACED_CHAPTERS (Self-Paced Only)"}
            </option>
            <option value="LIVE_COHORT">
              {isAr ? "دفعات محاضرات مباشرة" : "LIVE_COHORT (Live Classroom)"}
            </option>
          </select>
          <input
            type="number"
            min={0}
            step="0.5"
            value={courseForm.estimated_hours}
            onChange={(e) => setCourseForm({ ...courseForm, estimated_hours: Number(e.target.value) || 0 })}
            placeholder={isAr ? "الساعات التقديرية (مثال: 10)" : "Estimated Hours (e.g. 10)"}
            className="rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
          />
          <input
            type="number"
            min={0}
            max={100}
            value={courseForm.mastery_pass_percent}
            onChange={(e) => setCourseForm({ ...courseForm, mastery_pass_percent: Number(e.target.value) || 70 })}
            placeholder={isAr ? "نسبة النجاح في اختبار الإتقان %" : "Mastery Pass % (default 70)"}
            className="rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
          />
          <label className="flex items-center gap-2 font-semibold">
            <input
              type="checkbox"
              checked={courseForm.self_paced_retakes_unlimited}
              onChange={(e) =>
                setCourseForm({ ...courseForm, self_paced_retakes_unlimited: e.target.checked })
              }
            />
            <span>{isAr ? "إعادة مجانية غير محدودة لاختبار الإتقان" : "Unlimited Free Mastery Retakes"}</span>
          </label>
          <div className="sm:col-span-2">
            <label className="block text-[10px] font-semibold text-slate-500">
              {isAr ? "صورة غلاف المقرر (PNG/JPG/WebP)" : "Course Cover Image (PNG/JPG/WebP)"}
            </label>
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={(e) => setCoverFile(e.target.files?.[0] || null)}
              className="mt-1 w-full text-xs"
            />
          </div>
        </div>
      </CrudModal>

      {/* Module Modal */}
      <CrudModal
        open={moduleModalOpen}
        isAr={isAr}
        title={isAr ? "إضافة وحدة / فصل للمقرر" : "Add Course Module"}
        onClose={() => setModuleModalOpen(false)}
        onSubmit={handleCreateModule}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            value={moduleForm.title_en}
            onChange={(e) => setModuleForm({ ...moduleForm, title_en: e.target.value })}
            placeholder="Module Title (EN)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <input
            required
            dir="rtl"
            value={moduleForm.title_ar}
            onChange={(e) => setModuleForm({ ...moduleForm, title_ar: e.target.value })}
            placeholder="عنوان الوحدة (عربي)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <input
            type="datetime-local"
            value={moduleForm.unlock_at}
            onChange={(e) => setModuleForm({ ...moduleForm, unlock_at: e.target.value })}
            className="rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
          />
          <select
            value={moduleForm.prerequisite_module_id}
            onChange={(e) => setModuleForm({ ...moduleForm, prerequisite_module_id: e.target.value })}
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{isAr ? "بدون متطلب سابق" : "No Prerequisite Module"}</option>
            {(courseDetail?.modules || []).map((m) => (
              <option key={m.id} value={m.id}>
                M{m.sequence_order} — {isAr ? m.title_ar : m.title_en}
              </option>
            ))}
          </select>
        </div>
      </CrudModal>

      {/* Lesson Modal */}
      <CrudModal
        open={Boolean(lessonModalModuleId)}
        isAr={isAr}
        title={isAr ? "إضافة درس جديد" : "Add Lesson"}
        onClose={() => setLessonModalModuleId(null)}
        onSubmit={handleCreateLesson}
        busy={busy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              required
              value={lessonForm.title_en}
              onChange={(e) => setLessonForm({ ...lessonForm, title_en: e.target.value })}
              placeholder="Lesson Title (EN)"
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <input
              required
              dir="rtl"
              value={lessonForm.title_ar}
              onChange={(e) => setLessonForm({ ...lessonForm, title_ar: e.target.value })}
              placeholder="عنوان الدرس (عربي)"
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <select
              value={lessonForm.lesson_type}
              onChange={(e) => setLessonForm({ ...lessonForm, lesson_type: e.target.value as typeof lessonForm.lesson_type })}
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="VIDEO">VIDEO ({isAr ? "فيديو من الاستوديو" : "Media Studio Video"})</option>
              <option value="DOCUMENT">DOCUMENT ({isAr ? "ملف PDF / كتاب" : "Document / PDF"})</option>
              <option value="RICH_TEXT">RICH_TEXT ({isAr ? "محتوى نصي" : "Rich Text Lesson"})</option>
              <option value="LIVE_SESSION">LIVE_SESSION ({isAr ? "فصل مباشر" : "Live Classroom"})</option>
              <option value="ASSIGNMENT">ASSIGNMENT ({isAr ? "واجب" : "Assignment"})</option>
              <option value="QUIZ">QUIZ ({isAr ? "اختبار" : "Quiz"})</option>
            </select>
            <input
              type="number"
              min={0}
              value={lessonForm.duration_seconds}
              onChange={(e) => setLessonForm({ ...lessonForm, duration_seconds: Number(e.target.value) || 0 })}
              placeholder="Duration (sec)"
              className="rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
            />
          </div>

          {lessonForm.lesson_type === "VIDEO" && (
            <select
              value={lessonForm.media_video_id}
              onChange={(e) => setLessonForm({ ...lessonForm, media_video_id: e.target.value })}
              className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "اختر فيديو من استوديو الوسائط..." : "Select Video from Media Studio..."}</option>
              {studioVideos.map((v) => (
                <option key={String(v.id)} value={String(v.id)}>
                  {String(isAr ? v.title_ar : v.title_en)} ({String(v.source_type)})
                </option>
              ))}
            </select>
          )}
          {lessonForm.lesson_type === "DOCUMENT" && (
            <select
              value={lessonForm.vault_doc_id}
              onChange={(e) => setLessonForm({ ...lessonForm, vault_doc_id: e.target.value })}
              className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "اختر مستنداً من خزنة الوثائق..." : "Select Document from Vault..."}</option>
              {vaultDocs.map((d) => (
                <option key={String(d.id)} value={String(d.id)}>
                  {String(d.title || (isAr ? d.title_ar || d.title_en : d.title_en) || d.original_filename || "")}
                </option>
              ))}
            </select>
          )}
          {lessonForm.lesson_type === "LIVE_SESSION" && (
            <select
              value={lessonForm.live_session_id}
              onChange={(e) => setLessonForm({ ...lessonForm, live_session_id: e.target.value })}
              className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            >
              <option value="">{isAr ? "اختر فصلاً مباشراً..." : "Select Live Classroom..."}</option>
              {liveSessions.map((s) => (
                <option key={String(s.id)} value={String(s.id)}>
                  {String(isAr ? s.title_ar : s.title_en)} ({String(s.status)})
                </option>
              ))}
            </select>
          )}
          {lessonForm.lesson_type === "RICH_TEXT" && (
            <div className="grid gap-2 sm:grid-cols-2">
              <textarea
                rows={3}
                value={lessonForm.body_html_en}
                onChange={(e) => setLessonForm({ ...lessonForm, body_html_en: e.target.value })}
                placeholder="Lesson Content (EN)"
                className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              />
              <textarea
                rows={3}
                dir="rtl"
                value={lessonForm.body_html_ar}
                onChange={(e) => setLessonForm({ ...lessonForm, body_html_ar: e.target.value })}
                placeholder="محتوى الدرس (عربي)"
                className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              />
            </div>
          )}
          <label className="flex items-center gap-2 font-semibold">
            <input
              type="checkbox"
              checked={lessonForm.is_mandatory}
              onChange={(e) => setLessonForm({ ...lessonForm, is_mandatory: e.target.checked })}
            />
            <span>{isAr ? "درس إلزامي لإتمام المقرر" : "Mandatory for Course Completion"}</span>
          </label>
        </div>
      </CrudModal>

      {/* Assignment Modal */}
      <CrudModal
        open={asgnModalOpen}
        isAr={isAr}
        title={isAr ? "إنشاء واجب جديد" : "Create Assignment"}
        onClose={() => setAsgnModalOpen(false)}
        onSubmit={handleCreateAssignment}
        busy={busy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <select
            required
            value={asgnForm.course_id}
            onChange={(e) => setAsgnForm({ ...asgnForm, course_id: e.target.value })}
            className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{isAr ? "اختر المقرر..." : "Select Course..."}</option>
            {courses.map((c) => (
              <option key={c.id} value={c.id}>{c.code} — {isAr ? c.title_ar : c.title_en}</option>
            ))}
          </select>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              required
              value={asgnForm.title_en}
              onChange={(e) => setAsgnForm({ ...asgnForm, title_en: e.target.value })}
              placeholder="Assignment Title (EN)"
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <input
              required
              dir="rtl"
              value={asgnForm.title_ar}
              onChange={(e) => setAsgnForm({ ...asgnForm, title_ar: e.target.value })}
              placeholder="عنوان الواجب (عربي)"
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <input
              type="number"
              min={1}
              value={asgnForm.max_score}
              onChange={(e) => setAsgnForm({ ...asgnForm, max_score: Number(e.target.value) || 100 })}
              placeholder="Max Score"
              className="rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
            />
            <input
              type="datetime-local"
              required
              value={asgnForm.due_at}
              onChange={(e) => setAsgnForm({ ...asgnForm, due_at: e.target.value })}
              className="rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
            />
          </div>
          <textarea
            rows={2}
            value={asgnForm.instructions_en}
            onChange={(e) => setAsgnForm({ ...asgnForm, instructions_en: e.target.value })}
            placeholder="Instructions (EN)"
            className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <textarea
            rows={2}
            dir="rtl"
            value={asgnForm.instructions_ar}
            onChange={(e) => setAsgnForm({ ...asgnForm, instructions_ar: e.target.value })}
            placeholder="تعليمات الواجب (عربي)"
            className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
        </div>
      </CrudModal>

      {/* Grade Submission Modal */}
      <CrudModal
        open={Boolean(gradingSub)}
        isAr={isAr}
        title={isAr ? "تصحيح تسليم الطالب" : "Grade Student Submission"}
        onClose={() => setGradingSub(null)}
        onSubmit={handleSubmitGrade}
        busy={busy}
        error={modalErr}
      >
        {gradingSub && (
          <div className="space-y-3 text-xs">
            <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
              <div className="font-bold">
                {isAr ? gradingSub.student_name_ar : gradingSub.student_name_en} ({gradingSub.admission_no})
              </div>
              <div className="text-slate-500">
                {isAr ? gradingSub.assignment_title_ar : gradingSub.assignment_title_en} · Max: {gradingSub.max_score}
              </div>
            </div>
            <div>
              <label className="block font-semibold">{isAr ? "الدرجة المستحقة" : "Score Awarded"}</label>
              <input
                type="number"
                min={0}
                max={gradingSub.max_score}
                step="0.5"
                value={gradeScore}
                onChange={(e) => setGradeScore(Number(e.target.value))}
                className="mt-1 w-full rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
              />
            </div>
            <div>
              <label className="block font-semibold">{isAr ? "ملاحظات المعلم" : "Teacher Feedback"}</label>
              <textarea
                rows={3}
                value={gradeFeedback}
                onChange={(e) => setGradeFeedback(e.target.value)}
                placeholder={isAr ? "أضف ملاحظاتك البناءة للطالب..." : "Provide constructive feedback..."}
                className="mt-1 w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
              />
            </div>
          </div>
        )}
      </CrudModal>

      <BookDocumentPreviewModal
        open={Boolean(previewDoc)}
        doc={previewDoc}
        isAr={isAr}
        onClose={() => setPreviewDoc(null)}
      />

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting?.label || ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
