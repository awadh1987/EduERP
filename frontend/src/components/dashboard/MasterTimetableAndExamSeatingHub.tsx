"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { normalizeInstitutionType } from "@/lib/institutionTerms";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  downloadBulkBinary,
} from "@/components/shared/CrudPrimitives";

type HubTab = "grid" | "free_rooms" | "exams" | "bell_periods";

interface BellPeriod {
  id: string;
  org_unit_id: string | null;
  period_code: string;
  name_ar: string;
  name_en: string;
  day_of_week: number;
  day_name_ar?: string;
  day_name_en?: string;
  start_time: string;
  end_time: string;
  is_break: boolean;
  sort_order: number;
  is_active: boolean;
}

interface ScheduleSlot {
  id: string;
  term_label: string;
  org_unit_id: string | null;
  room_id: string;
  instructor_user_id: string | null;
  course_code: string;
  course_name_ar: string;
  course_name_en: string;
  section_code: string;
  section_gender_policy: "COED" | "MALE_ONLY" | "FEMALE_ONLY";
  slot_type: "LECTURE" | "CLASS_PERIOD" | "LAB_SESSION" | "ACTIVITY" | "TRAINING_COHORT";
  day_of_week: number;
  day_name_ar?: string;
  day_name_en?: string;
  start_time: string;
  end_time: string;
  enrolled_count: number;
  status: "ACTIVE" | "CANCELLED";
  notes: string | null;
  room_code?: string;
  room_name_ar?: string;
  room_name_en?: string;
  room_type?: string;
  seating_capacity?: number;
  building_id?: string;
  building_code?: string;
  building_name_ar?: string;
  building_name_en?: string;
  instructor_name_ar?: string | null;
  instructor_name_en?: string | null;
}

interface LookupRoom {
  id: string;
  building_id: string;
  room_code: string;
  name_ar: string;
  name_en: string;
  room_type: string;
  floor_number: number;
  seating_capacity: number;
  exam_capacity: number;
  access_level: string;
  maintenance_status: "OPERATIONAL" | "MAINTENANCE" | "CLOSED";
  equipment_tags?: string[];
  building_code?: string;
  building_name_ar?: string;
  building_name_en?: string;
  gender_policy?: "COED" | "MALE_ONLY" | "FEMALE_ONLY";
}

interface ConflictItem {
  conflict_type: string;
  message_ar: string;
  message_en: string;
}

interface ExamSessionSummary {
  id: string;
  term_label: string;
  org_unit_id: string | null;
  exam_title_ar: string;
  exam_title_en: string;
  course_code: string;
  section_code: string | null;
  exam_date: string;
  start_time: string;
  end_time: string;
  status: "DRAFT" | "SEATED" | "PUBLISHED" | "COMPLETED";
  exclude_financially_held: boolean;
  exclude_deprived_dn: boolean;
  halls_count: number;
  allocated_capacity: number;
  seated_count: number;
  proctors_count: number;
}

interface ExamHallAllocation {
  id: string;
  room_id: string;
  allocated_capacity: number;
  seated_count: number;
  room_code: string;
  room_name_ar: string;
  room_name_en: string;
  seating_capacity: number;
  exam_capacity: number;
  building_name_ar: string;
  building_name_en: string;
}

interface ExamSeatAssignment {
  id: string;
  room_id: string;
  student_id: string;
  seat_number: string;
  seat_index: number;
  eligibility_flag: "CLEAR" | "FINANCIAL_HOLD_WARNING" | "DEPRIVED_DN_BLOCKED";
  access_pass_id: string | null;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  room_code: string;
  room_name_ar: string;
  room_name_en: string;
  pass_code?: string | null;
  signed_qr_token?: string | null;
}

interface ExamProctorAssignment {
  id: string;
  room_id: string;
  proctor_user_id: string;
  role: "CHIEF_INVIGILATOR" | "INVIGILATOR";
  proctor_name_ar: string;
  proctor_name_en: string;
  room_code: string;
  room_name_ar: string;
  room_name_en: string;
}

const WEEK_DAYS: Array<{ dow: number; ar: string; en: string }> = [
  { dow: 0, ar: "السبت", en: "Saturday" },
  { dow: 1, ar: "الأحد", en: "Sunday" },
  { dow: 2, ar: "الاثنين", en: "Monday" },
  { dow: 3, ar: "الثلاثاء", en: "Tuesday" },
  { dow: 4, ar: "الأربعاء", en: "Wednesday" },
  { dow: 5, ar: "الخميس", en: "Thursday" },
];

const SLOT_TYPE_META: Record<string, { ar: string; en: string; color: string }> = {
  LECTURE: { ar: "محاضرة", en: "Lecture", color: "bg-indigo-50 border-indigo-200 text-indigo-900 dark:bg-indigo-950/50 dark:border-indigo-700 dark:text-indigo-100" },
  CLASS_PERIOD: { ar: "حصة دراسية", en: "Class Period", color: "bg-sky-50 border-sky-200 text-sky-900 dark:bg-sky-950/50 dark:border-sky-700 dark:text-sky-100" },
  LAB_SESSION: { ar: "معمل / مختبر", en: "Lab Session", color: "bg-emerald-50 border-emerald-200 text-emerald-900 dark:bg-emerald-950/50 dark:border-emerald-700 dark:text-emerald-100" },
  ACTIVITY: { ar: "نشاط / روضة", en: "Activity", color: "bg-amber-50 border-amber-200 text-amber-900 dark:bg-amber-950/50 dark:border-amber-700 dark:text-amber-100" },
  TRAINING_COHORT: { ar: "جلسة تدريبية", en: "Training Cohort", color: "bg-violet-50 border-violet-200 text-violet-900 dark:bg-violet-950/50 dark:border-violet-700 dark:text-violet-100" },
};

const ROOM_TYPE_OPTIONS: Array<{ value: string; ar: string; en: string }> = [
  { value: "", ar: "جميع أنواع القاعات", en: "All Room Types" },
  { value: "LECTURE_HALL", ar: "مدرج محاضرات", en: "Lecture Hall" },
  { value: "CLASSROOM", ar: "فصل دراسي", en: "Classroom" },
  { value: "EXAM_HALL", ar: "قاعة اختبارات", en: "Exam Hall" },
  { value: "COMPUTER_LAB", ar: "معمل حاسوب", en: "Computer Lab" },
  { value: "SCIENCE_LAB", ar: "معمل علوم", en: "Science Lab" },
  { value: "NURSERY_ROOM", ar: "قاعة روضة", en: "Nursery Room" },
  { value: "LIBRARY", ar: "مكتبة", en: "Library" },
];

export function MasterTimetableAndExamSeatingHub({
  campusId,
  yearId,
}: {
  campusId?: string;
  yearId?: string;
}) {
  const { isAr, brand } = useLocale();
  const inst = normalizeInstitutionType(brand.institution_type);
  const isUni = inst === "COLLEGE_UNIVERSITY";
  const isInst = inst === "TRAINING_INSTITUTE";
  const isKg = inst === "KINDERGARTEN_NURSERY";
  const showExamTab = !isKg;

  const defaultSlotType = isUni
    ? "LECTURE"
    : isKg
      ? "ACTIVITY"
      : isInst
        ? "TRAINING_COHORT"
        : "CLASS_PERIOD";

  const [tab, setTab] = useState<HubTab>("grid");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // KPIs
  const [kpis, setKpis] = useState({
    bell_periods_count: 0,
    active_slots_count: 0,
    used_rooms_count: 0,
    active_sections_count: 0,
    operational_rooms_count: 0,
    total_seating_capacity: 0,
    total_exam_capacity: 0,
    exam_sessions_count: 0,
    published_exam_sessions_count: 0,
    seated_students_count: 0,
    proctor_assignments_count: 0,
  });

  // Lookups
  const [buildings, setBuildings] = useState<Array<{ id: string; code: string; name_ar: string; name_en: string; gender_policy: string }>>([]);
  const [rooms, setRooms] = useState<LookupRoom[]>([]);
  const [instructors, setInstructors] = useState<Array<{ id: string; username: string; full_name_ar: string; full_name_en: string }>>([]);
  const [orgUnits, setOrgUnits] = useState<Array<{ id: string; code: string; name_ar: string; name_en: string }>>([]);
  const [terms, setTerms] = useState<string[]>(["2026-2027-T1"]);
  const [sections, setSections] = useState<string[]>([]);

  // Data
  const [slots, setSlots] = useState<ScheduleSlot[]>([]);
  const [bellPeriods, setBellPeriods] = useState<BellPeriod[]>([]);
  const [examSessions, setExamSessions] = useState<ExamSessionSummary[]>([]);

  // Grid Filters
  const [filterTerm, setFilterTerm] = useState("2026-2027-T1");
  const [filterBuildingId, setFilterBuildingId] = useState("");
  const [filterRoomId, setFilterRoomId] = useState("");
  const [filterInstructorId, setFilterInstructorId] = useState("");
  const [filterSection, setFilterSection] = useState("");

  // Slot Modal + Persisted Draft + Live Conflict Preview
  const [slotModalOpen, setSlotModalOpen] = useState(false);
  const [editingSlot, setEditingSlot] = useState<ScheduleSlot | null>(null);
  const initialSlotForm = useMemo(
    () => ({
      term_label: "2026-2027-T1",
      org_unit_id: "",
      room_id: "",
      instructor_user_id: "",
      course_code: "",
      course_name_ar: "",
      course_name_en: "",
      section_code: "",
      section_gender_policy: "COED" as "COED" | "MALE_ONLY" | "FEMALE_ONLY",
      slot_type: defaultSlotType as "LECTURE" | "CLASS_PERIOD" | "LAB_SESSION" | "ACTIVITY" | "TRAINING_COHORT",
      day_of_week: 0,
      start_time: "08:00",
      end_time: "09:30",
      enrolled_count: 30,
      notes: "",
    }),
    [defaultSlotType],
  );
  const slotDraft = usePersistedFormDraft("p11_timetable_slot", initialSlotForm, {
    enabled: true,
    tenantSlug: brand.slug,
  });
  const [liveConflicts, setLiveConflicts] = useState<ConflictItem[]>([]);
  const [checkingConflicts, setCheckingConflicts] = useState(false);
  const [savingSlot, setSavingSlot] = useState(false);
  const [deleteSlotTarget, setDeleteSlotTarget] = useState<ScheduleSlot | null>(null);

  // Tab 2: Free-Room Finder State
  const [finderDow, setFinderDow] = useState<number>(0);
  const [finderStart, setFinderStart] = useState("08:00");
  const [finderEnd, setFinderEnd] = useState("09:30");
  const [finderMinCap, setFinderMinCap] = useState(20);
  const [finderCapMode, setFinderCapMode] = useState<"SEATING" | "EXAM">("SEATING");
  const [finderRoomType, setFinderRoomType] = useState("");
  const [finderBuildingId, setFinderBuildingId] = useState("");
  const [finderLoading, setFinderLoading] = useState(false);
  const [freeRooms, setFreeRooms] = useState<LookupRoom[]>([]);
  const [finderRan, setFinderRan] = useState(false);

  // Tab 3: Exam Sessions & Auto-Seating State
  const [selectedExamId, setSelectedExamId] = useState<string>("");
  const [examDetail, setExamDetail] = useState<{
    session: ExamSessionSummary;
    hall_allocations: ExamHallAllocation[];
    seat_assignments: ExamSeatAssignment[];
    proctors: ExamProctorAssignment[];
  } | null>(null);
  const [examModalOpen, setExamModalOpen] = useState(false);
  const initialExamForm = useMemo(
    () => ({
      term_label: "2026-2027-T1",
      org_unit_id: "",
      exam_title_ar: "",
      exam_title_en: "",
      course_code: "",
      section_code: "",
      exam_date: new Date(Date.now() + 7 * 86400_000).toISOString().slice(0, 10),
      start_time: "09:00",
      end_time: "11:00",
      exclude_financially_held: false,
      exclude_deprived_dn: isUni,
    }),
    [isUni],
  );
  const examDraft = usePersistedFormDraft("p11_exam_session", initialExamForm, {
    enabled: true,
    tenantSlug: brand.slug,
  });
  const [autoSeatRoomIds, setAutoSeatRoomIds] = useState<string[]>([]);
  const [autoSeatPrefixMode, setAutoSeatPrefixMode] = useState<"ROOM_CODE" | "ALPHA">("ROOM_CODE");
  const [autoSeating, setAutoSeating] = useState(false);
  const [lastSkipped, setLastSkipped] = useState<Array<{ admission_no: string; full_name_ar: string; full_name_en: string; reason: string }>>([]);

  // Proctor assign form
  const [proctorRoomId, setProctorRoomId] = useState("");
  const [proctorUserId, setProctorUserId] = useState("");
  const [proctorRole, setProctorRole] = useState<"CHIEF_INVIGILATOR" | "INVIGILATOR">("INVIGILATOR");
  const [savingProctor, setSavingProctor] = useState(false);

  // Tab 4: Bell Period Modal
  const [bellModalOpen, setBellModalOpen] = useState(false);
  const [bellForm, setBellForm] = useState({
    period_code: "P7",
    name_ar: "الفترة الإضافية",
    name_en: "Extra Period",
    apply_days: [0, 1, 2, 3, 4, 5],
    start_time: "13:00",
    end_time: "13:45",
    is_break: false,
    sort_order: 70,
  });
  const [bellDayFilter, setBellDayFilter] = useState<number>(0);

  // ------------------------------------------------------------------
  // Data Loaders
  // ------------------------------------------------------------------
  const loadOverviewAndLookups = useCallback(async () => {
    try {
      const [ov, lk] = await Promise.all([
        clientApiFetch<{ kpis: typeof kpis }>("/api/v1/timetabling-exams/overview"),
        clientApiFetch<{
          buildings: typeof buildings;
          rooms: LookupRoom[];
          instructors: typeof instructors;
          org_units: typeof orgUnits;
          terms: string[];
          sections: string[];
        }>("/api/v1/timetabling-exams/lookups"),
      ]);
      if (ov?.kpis) setKpis(ov.kpis);
      setBuildings(lk.buildings || []);
      setRooms(lk.rooms || []);
      setInstructors(lk.instructors || []);
      setOrgUnits(lk.org_units || []);
      if (lk.terms?.length) {
        setTerms(lk.terms);
      }
      setSections(lk.sections || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  const loadSlots = useCallback(async () => {
    const qs = new URLSearchParams();
    if (filterTerm) qs.set("term_label", filterTerm);
    if (filterBuildingId) qs.set("building_id", filterBuildingId);
    if (filterRoomId) qs.set("room_id", filterRoomId);
    if (filterInstructorId) qs.set("instructor_user_id", filterInstructorId);
    if (filterSection) qs.set("section_code", filterSection);
    const data = await clientApiFetch<ScheduleSlot[]>(`/api/v1/timetabling-exams/slots?${qs.toString()}`);
    setSlots(Array.isArray(data) ? data : []);
  }, [filterTerm, filterBuildingId, filterRoomId, filterInstructorId, filterSection]);

  const loadBellPeriods = useCallback(async () => {
    const data = await clientApiFetch<BellPeriod[]>("/api/v1/timetabling-exams/bell-periods");
    setBellPeriods(Array.isArray(data) ? data : []);
  }, []);

  const loadExamSessions = useCallback(async () => {
    const data = await clientApiFetch<ExamSessionSummary[]>("/api/v1/timetabling-exams/exam-sessions");
    const list = Array.isArray(data) ? data : [];
    setExamSessions(list);
    if (list.length > 0 && !selectedExamId) {
      setSelectedExamId(list[0].id);
    }
  }, [selectedExamId]);

  const loadExamDetail = useCallback(async (eid: string) => {
    if (!eid) {
      setExamDetail(null);
      return;
    }
    try {
      const d = await clientApiFetch<NonNullable<typeof examDetail>>(
        `/api/v1/timetabling-exams/exam-sessions/${eid}`,
      );
      setExamDetail(d);
      if (d.hall_allocations?.length && !proctorRoomId) {
        setProctorRoomId(d.hall_allocations[0].room_id);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [proctorRoomId]);

  const refreshAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      await Promise.all([
        loadOverviewAndLookups(),
        loadSlots(),
        loadBellPeriods(),
        showExamTab ? loadExamSessions() : Promise.resolve(),
      ]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [loadOverviewAndLookups, loadSlots, loadBellPeriods, loadExamSessions, showExamTab]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll, campusId, yearId]);

  useEffect(() => {
    if (selectedExamId && showExamTab) {
      void loadExamDetail(selectedExamId);
    }
  }, [selectedExamId, showExamTab, loadExamDetail]);

  // ------------------------------------------------------------------
  // Live 4-Way Conflict Check inside Slot Modal
  // ------------------------------------------------------------------
  const runLiveConflictCheck = useCallback(async () => {
    const f = slotDraft.values;
    if (!f.room_id || !f.section_code.trim() || !f.start_time || !f.end_time) {
      setLiveConflicts([]);
      return;
    }
    setCheckingConflicts(true);
    try {
      const res = await clientApiFetch<{ has_conflicts: boolean; conflicts: ConflictItem[] }>(
        "/api/v1/timetabling-exams/slots/check-conflicts",
        {
          method: "POST",
          body: JSON.stringify({
            term_label: f.term_label || "2026-2027-T1",
            room_id: f.room_id,
            instructor_user_id: f.instructor_user_id || null,
            section_code: f.section_code.trim(),
            section_gender_policy: f.section_gender_policy !== "COED" ? f.section_gender_policy : null,
            day_of_week: Number(f.day_of_week),
            start_time: f.start_time,
            end_time: f.end_time,
            enrolled_count: Number(f.enrolled_count) || 0,
            exclude_slot_id: editingSlot?.id || null,
          }),
        },
      );
      setLiveConflicts(res.conflicts || []);
    } catch {
      setLiveConflicts([]);
    } finally {
      setCheckingConflicts(false);
    }
  }, [slotDraft.values, editingSlot]);

  useEffect(() => {
    if (!slotModalOpen) return;
    const t = window.setTimeout(() => {
      void runLiveConflictCheck();
    }, 300);
    return () => window.clearTimeout(t);
  }, [slotModalOpen, runLiveConflictCheck]);

  // ------------------------------------------------------------------
  // Actions
  // ------------------------------------------------------------------
  const openCreateSlotModal = (preset?: Partial<typeof initialSlotForm>) => {
    setEditingSlot(null);
    setLiveConflicts([]);
    if (preset) {
      slotDraft.setValues((prev) => ({ ...prev, ...preset }));
    }
    setSlotModalOpen(true);
  };

  const openEditSlotModal = (s: ScheduleSlot) => {
    setEditingSlot(s);
    setLiveConflicts([]);
    slotDraft.setValues({
      term_label: s.term_label,
      org_unit_id: s.org_unit_id || "",
      room_id: s.room_id,
      instructor_user_id: s.instructor_user_id || "",
      course_code: s.course_code,
      course_name_ar: s.course_name_ar,
      course_name_en: s.course_name_en,
      section_code: s.section_code,
      section_gender_policy: s.section_gender_policy || "COED",
      slot_type: s.slot_type,
      day_of_week: s.day_of_week,
      start_time: s.start_time,
      end_time: s.end_time,
      enrolled_count: s.enrolled_count,
      notes: s.notes || "",
    });
    setSlotModalOpen(true);
  };

  const handleSaveSlot = async () => {
    const f = slotDraft.values;
    if (!f.room_id || !f.course_code.trim() || !f.course_name_ar.trim() || !f.section_code.trim()) {
      setError(
        isAr
          ? "يرجى استكمال القاعة ورمز المادة واسمها والشعبة قبل الحفظ."
          : "Please select a room and fill course code, title, and section.",
      );
      return;
    }
    setSavingSlot(true);
    setError(null);
    setNotice(null);
    try {
      const body = {
        term_label: f.term_label.trim() || "2026-2027-T1",
        org_unit_id: f.org_unit_id || null,
        room_id: f.room_id,
        instructor_user_id: f.instructor_user_id || null,
        course_code: f.course_code.trim().toUpperCase(),
        course_name_ar: f.course_name_ar.trim(),
        course_name_en: (f.course_name_en || f.course_name_ar).trim(),
        section_code: f.section_code.trim().toUpperCase(),
        section_gender_policy: f.section_gender_policy !== "COED" ? f.section_gender_policy : null,
        slot_type: f.slot_type,
        day_of_week: Number(f.day_of_week),
        start_time: f.start_time,
        end_time: f.end_time,
        enrolled_count: Number(f.enrolled_count) || 0,
        notes: f.notes.trim() || null,
      };
      if (editingSlot) {
        await clientApiFetch(`/api/v1/timetabling-exams/slots/${editingSlot.id}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
      } else {
        await clientApiFetch("/api/v1/timetabling-exams/slots", {
          method: "POST",
          body: JSON.stringify(body),
        });
      }
      slotDraft.clearDraft();
      setSlotModalOpen(false);
      setEditingSlot(null);
      setNotice(
        isAr
          ? "تم حفظ الحصة في الجدول بنجاح بعد اجتياز فحص التعارض الرباعي."
          : "Schedule slot saved cleanly after passing 4-way conflict verification.",
      );
      await Promise.all([loadSlots(), loadOverviewAndLookups()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
      void runLiveConflictCheck();
    } finally {
      setSavingSlot(false);
    }
  };

  const handleDeleteSlot = async () => {
    if (!deleteSlotTarget) return;
    try {
      await clientApiFetch(`/api/v1/timetabling-exams/slots/${deleteSlotTarget.id}`, {
        method: "DELETE",
      });
      setDeleteSlotTarget(null);
      setNotice(isAr ? "تم حذف الحصة من الجدول." : "Schedule slot deleted.");
      await Promise.all([loadSlots(), loadOverviewAndLookups()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleFindFreeRooms = async () => {
    setFinderLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({
        day_of_week: String(finderDow),
        start_time: finderStart,
        end_time: finderEnd,
        min_capacity: String(finderMinCap || 0),
        capacity_mode: finderCapMode,
      });
      if (finderRoomType) qs.set("room_type", finderRoomType);
      if (finderBuildingId) qs.set("building_id", finderBuildingId);
      if (filterTerm) qs.set("term_label", filterTerm);
      const res = await clientApiFetch<{ rooms: LookupRoom[] }>(
        `/api/v1/timetabling-exams/free-rooms?${qs.toString()}`,
      );
      setFreeRooms(res.rooms || []);
      setFinderRan(true);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setFinderLoading(false);
    }
  };

  const handleCreateExamSession = async () => {
    const f = examDraft.values;
    if (!f.exam_title_ar.trim() || !f.course_code.trim() || !f.exam_date) {
      setError(isAr ? "يرجى إدخال عنوان الاختبار ورمز المقرر والتاريخ." : "Please fill exam title, course code, and date.");
      return;
    }
    setError(null);
    try {
      const created = await clientApiFetch<ExamSessionSummary>("/api/v1/timetabling-exams/exam-sessions", {
        method: "POST",
        body: JSON.stringify({
          term_label: f.term_label || "2026-2027-T1",
          org_unit_id: f.org_unit_id || null,
          exam_title_ar: f.exam_title_ar.trim(),
          exam_title_en: (f.exam_title_en || f.exam_title_ar).trim(),
          course_code: f.course_code.trim().toUpperCase(),
          section_code: f.section_code.trim() ? f.section_code.trim().toUpperCase() : null,
          exam_date: f.exam_date,
          start_time: f.start_time,
          end_time: f.end_time,
          exclude_financially_held: f.exclude_financially_held,
          exclude_deprived_dn: f.exclude_deprived_dn,
        }),
      });
      examDraft.clearDraft();
      setExamModalOpen(false);
      setSelectedExamId(created.id);
      setNotice(isAr ? "تم إنشاء جلسة الاختبار بنجاح." : "Exam session created.");
      await Promise.all([loadExamSessions(), loadOverviewAndLookups()]);
      await loadExamDetail(created.id);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleAutoSeat = async () => {
    if (!selectedExamId) return;
    setAutoSeating(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{
        seated_count: number;
        skipped_count: number;
        synced_passes_count: number;
        skipped_students: typeof lastSkipped;
        session: ExamSessionSummary;
        hall_allocations: ExamHallAllocation[];
        seat_assignments: ExamSeatAssignment[];
        proctors: ExamProctorAssignment[];
      }>(`/api/v1/timetabling-exams/exam-sessions/${selectedExamId}/auto-seat`, {
        method: "POST",
        body: JSON.stringify({
          room_ids: autoSeatRoomIds.length > 0 ? autoSeatRoomIds : null,
          seat_prefix_mode: autoSeatPrefixMode,
          publish_and_sync_passes: true,
        }),
      });
      setExamDetail({
        session: res.session,
        hall_allocations: res.hall_allocations,
        seat_assignments: res.seat_assignments,
        proctors: res.proctors,
      });
      setLastSkipped(res.skipped_students || []);
      setNotice(
        isAr
          ? `تم التوزيع الآلي المتباعد بنجاح: ${res.seated_count} طالب في ${res.hall_allocations.length} قاعة ومزامنة ${res.synced_passes_count} تصريح مع بوابات الاختبار P10.`
          : `Auto-seating complete: ${res.seated_count} students seated across ${res.hall_allocations.length} hall(s) and ${res.synced_passes_count} Phase-P10 gate passes synced.`,
      );
      await Promise.all([loadExamSessions(), loadOverviewAndLookups()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setAutoSeating(false);
    }
  };

  const handleAssignProctor = async () => {
    if (!selectedExamId || !proctorRoomId || !proctorUserId) {
      setError(isAr ? "يرجى اختيار القاعة والمراقب أولاً." : "Please select both exam hall and proctor.");
      return;
    }
    setSavingProctor(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/timetabling-exams/exam-sessions/${selectedExamId}/proctors`, {
        method: "POST",
        body: JSON.stringify({
          room_id: proctorRoomId,
          proctor_user_id: proctorUserId,
          role: proctorRole,
        }),
      });
      setNotice(isAr ? "تم تكليف المراقب بالقاعة بنجاح." : "Proctor assigned to exam hall.");
      await Promise.all([loadExamDetail(selectedExamId), loadExamSessions(), loadOverviewAndLookups()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSavingProctor(false);
    }
  };

  const handleRemoveProctor = async (proctorId: string) => {
    if (!selectedExamId) return;
    try {
      await clientApiFetch(`/api/v1/timetabling-exams/exam-sessions/${selectedExamId}/proctors/${proctorId}`, {
        method: "DELETE",
      });
      await Promise.all([loadExamDetail(selectedExamId), loadExamSessions(), loadOverviewAndLookups()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleCreateBellPeriod = async () => {
    setError(null);
    try {
      await clientApiFetch("/api/v1/timetabling-exams/bell-periods", {
        method: "POST",
        body: JSON.stringify({
          period_code: bellForm.period_code.trim().toUpperCase(),
          name_ar: bellForm.name_ar.trim(),
          name_en: bellForm.name_en.trim(),
          day_of_week: bellForm.apply_days[0] ?? 0,
          apply_days: bellForm.apply_days,
          start_time: bellForm.start_time,
          end_time: bellForm.end_time,
          is_break: bellForm.is_break,
          sort_order: Number(bellForm.sort_order) || 10,
        }),
      });
      setBellModalOpen(false);
      setNotice(isAr ? "تمت إضافة الفترة الزمنية لأيام الأسبوع المحددة." : "Bell period added across selected days.");
      await Promise.all([loadBellPeriods(), loadOverviewAndLookups()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleDeleteBellPeriod = async (id: string) => {
    try {
      await clientApiFetch(`/api/v1/timetabling-exams/bell-periods/${id}`, { method: "DELETE" });
      await Promise.all([loadBellPeriods(), loadOverviewAndLookups()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleDownloadSchedulePdf = async () => {
    const qs = new URLSearchParams({ locale: isAr ? "ar" : "en" });
    if (filterTerm) qs.set("term_label", filterTerm);
    if (filterBuildingId) qs.set("building_id", filterBuildingId);
    if (filterRoomId) qs.set("room_id", filterRoomId);
    if (filterInstructorId) qs.set("instructor_user_id", filterInstructorId);
    if (filterSection) qs.set("section_code", filterSection);
    try {
      await downloadBulkBinary(`/api/v1/timetabling-exams/schedule.pdf?${qs.toString()}`, {
        method: "GET",
        locale: isAr ? "ar" : "en",
        fallbackFilename: "master-timetable.pdf",
        openInTab: true,
      });
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  // Group slots by Yemen day_of_week (0=Sat..5=Thu)
  const slotsByDay = useMemo(() => {
    const map: Record<number, ScheduleSlot[]> = { 0: [], 1: [], 2: [], 3: [], 4: [], 5: [] };
    for (const s of slots) {
      if (map[s.day_of_week]) map[s.day_of_week].push(s);
    }
    return map;
  }, [slots]);

  // Distinct bell periods for quick-pick in Free-Room Finder
  const uniqueBellWindows = useMemo(() => {
    const seen = new Set<string>();
    const out: BellPeriod[] = [];
    for (const bp of bellPeriods) {
      if (bp.is_break) continue;
      const key = `${bp.start_time}-${bp.end_time}`;
      if (!seen.has(key)) {
        seen.add(key);
        out.push(bp);
      }
    }
    return out.slice(0, 8);
  }, [bellPeriods]);

  const hubTitle = isUni
    ? isAr
      ? "الجدول الدراسي للمحاضرات والمعامل ولجان الاختبارات"
      : "Master Lecture & Lab Timetable & Exam Hall Seating"
    : isKg
      ? isAr
        ? "جدول الأنشطة اليومية وتناوب القاعات وتوزيع المربيات"
        : "Daily Activity & Room Rotation Schedule"
      : isInst
        ? isAr
          ? "جدول الدورات وحجز المعامل التدريبية واختبارات الشهادات"
          : "Cohort & Lab Schedule & Certification Seating"
        : isAr
          ? "الحصص الأسبوعية وجرس المدرسة ولجان الاختبارات"
          : "Weekly Class Periods, Bell Schedule & Exam Committees";

  const instructorLabel = isUni
    ? isAr ? "المحاضر / عضو هيئة التدريس" : "Lecturer / Professor"
    : isKg
      ? isAr ? "المربية / المعلمة" : "Caregiver / Teacher"
      : isInst
        ? isAr ? "المدرب" : "Trainer"
        : isAr ? "المعلم" : "Teacher";

  const sectionLabel = isUni
    ? isAr ? "الشعبة الدراسية" : "Course Section"
    : isKg
      ? isAr ? "مجموعة الأطفال" : "Age Group"
      : isInst
        ? isAr ? "الدفعة التدريبية" : "Training Cohort"
        : isAr ? "الصف / الشعبة" : "Grade / Section";

  return (
    <div className="space-y-6" dir={isAr ? "rtl" : "ltr"}>
      {/* Header Banner */}
      <div className="rounded-3xl border border-indigo-200/70 bg-gradient-to-br from-indigo-950 via-indigo-900 to-slate-900 p-6 text-white shadow-xl">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full border border-indigo-400/30 bg-indigo-500/20 px-3 py-1 text-xs font-semibold text-indigo-100">
              <span>📅</span>
              <span>
                {isAr
                  ? "محرك الجداول الموحد ومنع التعارض الرباعي + بوابات الاختبار P10"
                  : "4-Way Conflict Prevention Engine + Phase-P10 Exam Gatekeeper Sync"}
              </span>
            </div>
            <h2 className="mt-2 text-2xl font-extrabold tracking-tight">{hubTitle}</h2>
            <p className="mt-1 text-sm text-indigo-200/90">
              {isAr
                ? "جدولة تفاعلية (السبت – الخميس) مرتبطة بسجل القاعات الفعلي مع التوزيع الآلي المتباعد للاختبارات وإصدار تصاريح QR."
                : "Interactive Saturday–Thursday scheduling linked to live Phase-P10 facilities, spaced exam-hall seating, and HMAC QR permits."}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => openCreateSlotModal()}
              className="rounded-xl bg-white px-4 py-2.5 text-sm font-bold text-indigo-950 shadow hover:bg-indigo-50"
            >
              {isAr ? "+ إضافة حصة / محاضرة" : "+ Add Schedule Slot"}
            </button>
            <button
              type="button"
              onClick={() => void handleDownloadSchedulePdf()}
              className="rounded-xl border border-white/25 bg-white/10 px-4 py-2.5 text-sm font-semibold text-white hover:bg-white/20"
            >
              {isAr ? "🖨️ طباعة الجدول PDF" : "🖨️ Export Timetable PDF"}
            </button>
            <button
              type="button"
              onClick={() => void refreshAll()}
              disabled={loading}
              className="rounded-xl border border-white/25 bg-white/10 px-3 py-2.5 text-sm font-semibold text-white hover:bg-white/20 disabled:opacity-50"
            >
              {loading ? "..." : isAr ? "تحديث" : "Refresh"}
            </button>
          </div>
        </div>

        {/* KPI Strip */}
        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {[
            { label: isAr ? "الحصص النشطة" : "Active Slots", value: kpis.active_slots_count },
            { label: isAr ? "القاعات التشغيلية" : "Operational Rooms", value: kpis.operational_rooms_count },
            { label: isAr ? "سعة التدريس" : "Seating Capacity", value: kpis.total_seating_capacity },
            { label: isAr ? "السعة الاختبارية المتباعدة" : "Spaced Exam Cap.", value: kpis.total_exam_capacity },
            ...(showExamTab
              ? [
                  { label: isAr ? "جلسات الاختبار" : "Exam Sessions", value: kpis.exam_sessions_count },
                  { label: isAr ? "الطلاب المسكنون" : "Seated Students", value: kpis.seated_students_count },
                ]
              : [
                  { label: isAr ? "المجموعات النشطة" : "Active Groups", value: kpis.active_sections_count },
                  { label: isAr ? "الفترات الزمنية" : "Bell Periods", value: kpis.bell_periods_count },
                ]),
          ].map((k, idx) => (
            <div key={idx} className="rounded-2xl border border-white/15 bg-white/10 px-3.5 py-2.5 backdrop-blur-sm">
              <div className="text-[11px] text-indigo-200">{k.label}</div>
              <div className="mt-0.5 text-xl font-extrabold">{k.value}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Alerts */}
      {notice && (
        <div className="flex items-center justify-between rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-100">
          <span>✅ {notice}</span>
          <button type="button" onClick={() => setNotice(null)} className="text-xs underline">
            {isAr ? "إغلاق" : "Dismiss"}
          </button>
        </div>
      )}
      {error && (
        <div className="flex items-center justify-between rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-900 dark:border-rose-800 dark:bg-rose-950/50 dark:text-rose-100">
          <span>⚠️ {error}</span>
          <button type="button" onClick={() => setError(null)} className="text-xs underline">
            {isAr ? "إغلاق" : "Dismiss"}
          </button>
        </div>
      )}

      {/* 4 Interactive Hub Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3 dark:border-slate-700">
        {[
          { id: "grid" as HubTab, ar: "🗓️ الشبكة الأسبوعية للجداول", en: "🗓️ Interactive Weekly Timetable Grid", visible: true },
          { id: "free_rooms" as HubTab, ar: "🔍 الباحث الفوري عن القاعات الشاغرة", en: "🔍 Smart Free-Room Finder & Slot Builder", visible: true },
          { id: "exams" as HubTab, ar: "🎓 لجان وتسكين قاعات الاختبارات", en: "🎓 Automated Exam Hall Seating & Proctors", visible: showExamTab },
          { id: "bell_periods" as HubTab, ar: "🔔 الفترات الزمنية وجرس الدوام", en: "🔔 Bell Periods & Academic Week", visible: true },
        ]
          .filter((t) => t.visible)
          .map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`rounded-xl px-4 py-2 text-sm font-bold transition ${
                tab === t.id
                  ? "bg-indigo-700 text-white shadow-md"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              }`}
            >
              {isAr ? t.ar : t.en}
            </button>
          ))}
      </div>

      {/* ================================================================ */}
      {/* TAB 1: Interactive Weekly Timetable Grid (Sat – Thu)             */}
      {/* ================================================================ */}
      {tab === "grid" && (
        <div className="space-y-4">
          {/* Filter Bar */}
          <div className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900 md:grid-cols-5">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">
                {isAr ? "الفصل الدراسي" : "Academic Term"}
              </label>
              <select
                value={filterTerm}
                onChange={(e) => setFilterTerm(e.target.value)}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                <option value="">{isAr ? "جميع الفصول" : "All Terms"}</option>
                {terms.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">
                {isAr ? "المبنى" : "Building"}
              </label>
              <select
                value={filterBuildingId}
                onChange={(e) => {
                  setFilterBuildingId(e.target.value);
                  setFilterRoomId("");
                }}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                <option value="">{isAr ? "جميع المباني" : "All Buildings"}</option>
                {buildings.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.code} — {isAr ? b.name_ar : b.name_en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">
                {isAr ? "القاعة / المعمل" : "Room / Hall"}
              </label>
              <select
                value={filterRoomId}
                onChange={(e) => setFilterRoomId(e.target.value)}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                <option value="">{isAr ? "جميع القاعات" : "All Rooms"}</option>
                {rooms
                  .filter((r) => !filterBuildingId || r.building_id === filterBuildingId)
                  .map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.room_code} — {isAr ? r.name_ar : r.name_en}
                    </option>
                  ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">
                {instructorLabel}
              </label>
              <select
                value={filterInstructorId}
                onChange={(e) => setFilterInstructorId(e.target.value)}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                <option value="">{isAr ? "الكل" : "All"}</option>
                {instructors.map((u) => (
                  <option key={u.id} value={u.id}>
                    {isAr ? u.full_name_ar : u.full_name_en}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">
                {sectionLabel}
              </label>
              <select
                value={filterSection}
                onChange={(e) => setFilterSection(e.target.value)}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                <option value="">{isAr ? "جميع الشعب" : "All Sections"}</option>
                {sections.map((sec) => (
                  <option key={sec} value={sec}>{sec}</option>
                ))}
              </select>
            </div>
          </div>

          {/* 6-Day Visual Matrix */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-6">
            {WEEK_DAYS.map((day) => {
              const daySlots = slotsByDay[day.dow] || [];
              return (
                <div
                  key={day.dow}
                  className="flex flex-col rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900"
                >
                  <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-3.5 py-2.5 rounded-t-2xl dark:border-slate-700 dark:bg-slate-800/80">
                    <div>
                      <div className="text-sm font-extrabold text-slate-900 dark:text-white">
                        {isAr ? day.ar : day.en}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {daySlots.length} {isAr ? "حصة" : "slot(s)"}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => openCreateSlotModal({ day_of_week: day.dow })}
                      title={isAr ? "إضافة حصة في هذا اليوم" : "Add slot on this day"}
                      className="rounded-lg bg-indigo-100 px-2 py-1 text-xs font-bold text-indigo-800 hover:bg-indigo-200 dark:bg-indigo-900/60 dark:text-indigo-200"
                    >
                      +
                    </button>
                  </div>
                  <div className="flex-1 space-y-2.5 p-3">
                    {daySlots.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-slate-200 py-8 text-center text-xs text-slate-400 dark:border-slate-700">
                        {isAr ? "لا توجد حصص" : "No slots"}
                      </div>
                    ) : (
                      daySlots.map((s) => {
                        const meta = SLOT_TYPE_META[s.slot_type] || SLOT_TYPE_META.LECTURE;
                        return (
                          <div
                            key={s.id}
                            className={`rounded-xl border p-2.5 text-xs transition hover:shadow-md ${meta.color}`}
                          >
                            <div className="flex items-center justify-between gap-1 font-mono text-[11px] font-bold">
                              <span>{s.start_time} – {s.end_time}</span>
                              <span className="rounded bg-white/70 px-1.5 py-0.5 text-[10px] dark:bg-black/25">
                                {s.room_code}
                              </span>
                            </div>
                            <div className="mt-1 font-extrabold text-sm leading-snug">
                              {s.course_code}: {isAr ? s.course_name_ar : s.course_name_en}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] opacity-90">
                              <span className="rounded-md bg-white/60 px-1.5 py-0.5 font-semibold dark:bg-black/20">
                                {s.section_code}
                              </span>
                              <span>
                                👥 {s.enrolled_count}/{s.seating_capacity ?? "—"}
                              </span>
                            </div>
                            {(s.instructor_name_ar || s.instructor_name_en) && (
                              <div className="mt-1 truncate text-[11px] opacity-85">
                                👤 {isAr ? s.instructor_name_ar : s.instructor_name_en}
                              </div>
                            )}
                            <div className="mt-2 flex items-center justify-end gap-1.5 border-t border-black/10 pt-1.5 dark:border-white/10">
                              <button
                                type="button"
                                onClick={() => openEditSlotModal(s)}
                                className="rounded px-2 py-0.5 text-[11px] font-semibold hover:bg-black/10"
                              >
                                {isAr ? "تعديل" : "Edit"}
                              </button>
                              <button
                                type="button"
                                onClick={() => setDeleteSlotTarget(s)}
                                className="rounded px-2 py-0.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-500/15 dark:text-rose-300"
                              >
                                {isAr ? "حذف" : "Delete"}
                              </button>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB 2: Smart Free-Room Finder & 1-Click Slot Builder             */}
      {/* ================================================================ */}
      {tab === "free_rooms" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700 dark:bg-slate-900">
            <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
              {isAr ? "🔍 البحث الذكي عن القاعات والمعامل الشاغرة" : "🔍 Smart Free Operational Room Finder"}
            </h3>
            <p className="mt-0.5 text-xs text-slate-500">
              {isAr
                ? "يفحص فوريّاً القاعات التشغيلية (OPERATIONAL) الخالية من أي محاضرات أو لجان اختبارات متداخلة."
                : "Checks live operational Phase-P10 rooms with zero overlapping classes or exam sessions."}
            </p>

            {/* Quick Bell Window Presets */}
            {uniqueBellWindows.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-1.5">
                <span className="text-xs font-semibold text-slate-500">
                  {isAr ? "فترات سريعة:" : "Quick windows:"}
                </span>
                {uniqueBellWindows.map((bp) => (
                  <button
                    key={bp.id}
                    type="button"
                    onClick={() => {
                      setFinderStart(bp.start_time);
                      setFinderEnd(bp.end_time);
                    }}
                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200"
                  >
                    {bp.period_code} ({bp.start_time}–{bp.end_time})
                  </button>
                ))}
              </div>
            )}

            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "اليوم" : "Day"}</label>
                <select
                  value={finderDow}
                  onChange={(e) => setFinderDow(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                >
                  {WEEK_DAYS.map((d) => (
                    <option key={d.dow} value={d.dow}>{isAr ? d.ar : d.en}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "من الساعة" : "Start Time"}</label>
                <input
                  type="time"
                  value={finderStart}
                  onChange={(e) => setFinderStart(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "إلى الساعة" : "End Time"}</label>
                <input
                  type="time"
                  value={finderEnd}
                  onChange={(e) => setFinderEnd(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "الحد الأدنى للمقاعد" : "Min Capacity"}</label>
                <input
                  type="number"
                  min={0}
                  value={finderMinCap}
                  onChange={(e) => setFinderMinCap(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "نوع القاعة" : "Room Type"}</label>
                <select
                  value={finderRoomType}
                  onChange={(e) => setFinderRoomType(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                >
                  {ROOM_TYPE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>{isAr ? o.ar : o.en}</option>
                  ))}
                </select>
              </div>
              <div className="flex items-end">
                <button
                  type="button"
                  onClick={() => void handleFindFreeRooms()}
                  disabled={finderLoading}
                  className="w-full rounded-xl bg-indigo-700 px-4 py-2 text-sm font-bold text-white shadow hover:bg-indigo-800 disabled:opacity-50"
                >
                  {finderLoading ? "..." : isAr ? "🔍 بحث عن الشاغر" : "🔍 Find Free Rooms"}
                </button>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-4 text-xs">
              <label className="inline-flex items-center gap-1.5 font-semibold">
                <input
                  type="radio"
                  checked={finderCapMode === "SEATING"}
                  onChange={() => setFinderCapMode("SEATING")}
                />
                {isAr ? "حسب سعة التدريس العادية" : "Standard Seating Capacity"}
              </label>
              <label className="inline-flex items-center gap-1.5 font-semibold">
                <input
                  type="radio"
                  checked={finderCapMode === "EXAM"}
                  onChange={() => setFinderCapMode("EXAM")}
                />
                {isAr ? "حسب السعة الاختبارية المتباعدة (exam_capacity)" : "Spaced Exam Capacity"}
              </label>
            </div>
          </div>

          {finderRan && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {freeRooms.length === 0 ? (
                <div className="col-span-full">
                  <CrudEmptyState
                    isAr={isAr}
                    titleAr="لا توجد قاعات شاغرة مطابقة"
                    titleEn="No free operational rooms match"
                    descAr="جرّب تغيير الوقت أو تقليل السعة المطلوبة."
                    descEn="Try adjusting the time window or lowering the minimum capacity."
                  />
                </div>
              ) : (
                freeRooms.map((r) => (
                  <div
                    key={r.id}
                    className="flex flex-col justify-between rounded-2xl border border-emerald-200 bg-white p-4 shadow-sm dark:border-emerald-800/70 dark:bg-slate-900"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="rounded-lg bg-emerald-100 px-2.5 py-0.5 font-mono text-xs font-extrabold text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-100">
                          {r.room_code}
                        </span>
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          {r.room_type}
                        </span>
                      </div>
                      <div className="mt-2 text-base font-extrabold text-slate-900 dark:text-white">
                        {isAr ? r.name_ar : r.name_en}
                      </div>
                      <div className="mt-0.5 text-xs text-slate-500">
                        🏢 {isAr ? r.building_name_ar : r.building_name_en} ({r.gender_policy})
                      </div>
                      <div className="mt-3 flex gap-3 text-xs font-semibold">
                        <span className="rounded-lg bg-indigo-50 px-2.5 py-1 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200">
                          🪑 {isAr ? "تدريس:" : "Seats:"} {r.seating_capacity}
                        </span>
                        <span className="rounded-lg bg-amber-50 px-2.5 py-1 text-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
                          📝 {isAr ? "اختبار:" : "Exam:"} {r.exam_capacity}
                        </span>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        openCreateSlotModal({
                          room_id: r.id,
                          day_of_week: finderDow,
                          start_time: finderStart,
                          end_time: finderEnd,
                          enrolled_count: Math.min(finderMinCap || 25, r.seating_capacity),
                        })
                      }
                      className="mt-4 w-full rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white hover:bg-emerald-700"
                    >
                      {isAr ? "⚡ حجز القاعة بنقرة واحدة" : "⚡ Book Room in 1 Click"}
                    </button>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB 3: Automated Exam Hall Seating, Proctors & P10 Permits       */}
      {/* ================================================================ */}
      {tab === "exams" && showExamTab && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Left Column: Exam Sessions List */}
          <div className="space-y-3 lg:col-span-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                {isAr ? "جلسات الاختبارات" : "Exam Sessions"} ({examSessions.length})
              </h3>
              <button
                type="button"
                onClick={() => setExamModalOpen(true)}
                className="rounded-xl bg-indigo-700 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-800"
              >
                {isAr ? "+ جلسة اختبار جديدة" : "+ New Exam Session"}
              </button>
            </div>
            <div className="space-y-2.5">
              {examSessions.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد جلسات اختبار بعد"
                  titleEn="No exam sessions yet"
                  descAr="أنشئ جلسة اختبار لبدء التوزيع الآلي على القاعات."
                  descEn="Create an exam session to run automated spaced seating."
                />
              ) : (
                examSessions.map((es) => (
                  <button
                    key={es.id}
                    type="button"
                    onClick={() => setSelectedExamId(es.id)}
                    className={`w-full rounded-2xl border p-3.5 text-start transition ${
                      selectedExamId === es.id
                        ? "border-indigo-600 bg-indigo-50/80 shadow dark:border-indigo-400 dark:bg-indigo-950/60"
                        : "border-slate-200 bg-white hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-indigo-700 dark:text-indigo-300">
                        {es.course_code}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          es.status === "PUBLISHED"
                            ? "bg-emerald-100 text-emerald-800"
                            : es.status === "SEATED"
                              ? "bg-amber-100 text-amber-800"
                              : "bg-slate-200 text-slate-700"
                        }`}
                      >
                        {es.status}
                      </span>
                    </div>
                    <div className="mt-1 text-sm font-extrabold text-slate-900 dark:text-white">
                      {isAr ? es.exam_title_ar : es.exam_title_en}
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-2 text-[11px] text-slate-600 dark:text-slate-300">
                      <span>📅 {es.exam_date}</span>
                      <span>⏰ {es.start_time}–{es.end_time}</span>
                      <span>🪑 {es.seated_count}/{es.allocated_capacity}</span>
                      <span>👮 {es.proctors_count}</span>
                    </div>
                  </button>
                ))
              )}
            </div>
          </div>

          {/* Right Column: Selected Exam Workbench */}
          <div className="space-y-4 lg:col-span-8">
            {!examDetail ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="اختر جلسة اختبار من القائمة"
                titleEn="Select an exam session"
                descAr="لإدارة التوزيع الآلي المتباعد على القاعات، المراقبين، وتصاريح دخول الاختبار."
                descEn="Manage spaced hall seating, invigilator rosters, and Phase-P10 QR entry permits."
              />
            ) : (
              <>
                {/* Auto-Seat Controls */}
                <div className="rounded-2xl border border-indigo-200 bg-white p-5 shadow-sm dark:border-indigo-800/60 dark:bg-slate-900">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="text-xs font-bold text-indigo-600 dark:text-indigo-300">
                        {examDetail.session.course_code} • {examDetail.session.exam_date} ({examDetail.session.start_time} – {examDetail.session.end_time})
                      </div>
                      <h3 className="text-lg font-extrabold text-slate-900 dark:text-white">
                        {isAr ? examDetail.session.exam_title_ar : examDetail.session.exam_title_en}
                      </h3>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          void downloadBulkBinary(
                            `/api/v1/timetabling-exams/exam-sessions/${examDetail.session.id}/door-roster.pdf?locale=${isAr ? "ar" : "en"}`,
                            {
                              method: "GET",
                              locale: isAr ? "ar" : "en",
                              fallbackFilename: `door-roster-${examDetail.session.course_code}.pdf`,
                              openInTab: true,
                            },
                          )
                        }
                        className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-800 hover:bg-slate-50 dark:border-slate-600 dark:bg-slate-800 dark:text-white"
                      >
                        {isAr ? "🖨️ كشف باب القاعة والمراقبين PDF" : "🖨️ Door Roster PDF"}
                      </button>
                    </div>
                  </div>

                  {/* Optional Room Picker for Spaced Auto-Seating */}
                  <div className="mt-4 rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/60">
                    <div className="text-xs font-bold text-slate-700 dark:text-slate-200">
                      {isAr
                        ? "اختيار قاعات الاختبار (اختياري — اتركه فارغاً للاختيار التلقائي حسب السعة الاختبارية المتباعدة exam_capacity):"
                        : "Target Exam Halls (optional — leave unchecked to auto-select operational halls by spaced exam_capacity):"}
                    </div>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {rooms
                        .filter((r) => r.maintenance_status === "OPERATIONAL" && r.exam_capacity > 0)
                        .map((r) => {
                          const checked = autoSeatRoomIds.includes(r.id);
                          return (
                            <label
                              key={r.id}
                              className={`cursor-pointer rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                                checked
                                  ? "border-indigo-600 bg-indigo-600 text-white"
                                  : "border-slate-300 bg-white text-slate-700 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200"
                              }`}
                            >
                              <input
                                type="checkbox"
                                className="sr-only"
                                checked={checked}
                                onChange={() =>
                                  setAutoSeatRoomIds((prev) =>
                                    prev.includes(r.id) ? prev.filter((x) => x !== r.id) : [...prev, r.id],
                                  )
                                }
                              />
                              {r.room_code} ({isAr ? "سعة اختبار:" : "Exam cap:"} {r.exam_capacity})
                            </label>
                          );
                        })}
                    </div>
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center gap-3 text-xs">
                        <label className="font-semibold">
                          {isAr ? "نمط أرقام الجلوس:" : "Seat Numbering:"}
                        </label>
                        <select
                          value={autoSeatPrefixMode}
                          onChange={(e) => setAutoSeatPrefixMode(e.target.value as "ROOM_CODE" | "ALPHA")}
                          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-600 dark:bg-slate-900"
                        >
                          <option value="ROOM_CODE">EXAM-101-001</option>
                          <option value="ALPHA">A-01, B-01</option>
                        </select>
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleAutoSeat()}
                        disabled={autoSeating}
                        className="rounded-xl bg-gradient-to-r from-indigo-700 to-violet-700 px-5 py-2.5 text-xs font-extrabold text-white shadow-md hover:opacity-95 disabled:opacity-50"
                      >
                        {autoSeating
                          ? isAr ? "جاري التوزيع والمزامنة..." : "Seating & Syncing..."
                          : isAr
                            ? "⚡ التوزيع الآلي المتباعد ومزامنة بوابات P10"
                            : "⚡ 1-Click Spaced Auto-Seat & Sync P10 Gate Passes"}
                      </button>
                    </div>
                  </div>

                  {lastSkipped.length > 0 && (
                    <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                      <strong>
                        {isAr ? `تم استبعاد ${lastSkipped.length} طالب وفق سياسة الجلسة:` : `Excluded ${lastSkipped.length} student(s) per session policy:`}
                      </strong>{" "}
                      {lastSkipped.map((sk) => `${sk.admission_no} (${sk.reason})`).join(", ")}
                    </div>
                  )}
                </div>

                {/* Allocated Halls Cards */}
                {examDetail.hall_allocations.length > 0 && (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {examDetail.hall_allocations.map((h) => {
                      const pct = h.allocated_capacity > 0 ? Math.min(100, Math.round((h.seated_count / h.allocated_capacity) * 100)) : 0;
                      return (
                        <div key={h.id} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900">
                          <div className="flex items-center justify-between">
                            <div>
                              <span className="font-mono text-xs font-extrabold text-indigo-700 dark:text-indigo-300">
                                {h.room_code}
                              </span>
                              <div className="text-sm font-bold">{isAr ? h.room_name_ar : h.room_name_en}</div>
                            </div>
                            <button
                              type="button"
                              onClick={() =>
                                void downloadBulkBinary(
                                  `/api/v1/timetabling-exams/exam-sessions/${examDetail.session.id}/door-roster.pdf?room_id=${h.room_id}&locale=${isAr ? "ar" : "en"}`,
                                  {
                                    method: "GET",
                                    locale: isAr ? "ar" : "en",
                                    fallbackFilename: `door-roster-${h.room_code}.pdf`,
                                    openInTab: true,
                                  },
                                )
                              }
                              className="rounded-lg bg-slate-100 px-2.5 py-1 text-[11px] font-bold hover:bg-slate-200 dark:bg-slate-800"
                            >
                              🖨️ PDF
                            </button>
                          </div>
                          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                            <div className="h-full bg-indigo-600" style={{ width: `${pct}%` }} />
                          </div>
                          <div className="mt-1.5 flex justify-between text-[11px] text-slate-600 dark:text-slate-300">
                            <span>{isAr ? "المسكنون:" : "Seated:"} <strong>{h.seated_count}</strong></span>
                            <span>{isAr ? "السعة المتباعدة:" : "Spaced Cap:"} <strong>{h.allocated_capacity}</strong></span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Proctors / Invigilators Panel */}
                <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900">
                  <h4 className="text-sm font-extrabold text-slate-900 dark:text-white">
                    {isAr ? "👮 كشف المراقبين والملاحظين (مع منع التعارض)" : "👮 Invigilator / Proctor Roster (Anti-Overlap Protected)"}
                  </h4>
                  <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-4">
                    <select
                      value={proctorRoomId}
                      onChange={(e) => setProctorRoomId(e.target.value)}
                      className="rounded-xl border border-slate-300 px-3 py-2 text-xs dark:border-slate-600 dark:bg-slate-800"
                    >
                      <option value="">{isAr ? "اختر القاعة..." : "Select Hall..."}</option>
                      {(examDetail.hall_allocations.length > 0 ? examDetail.hall_allocations.map((h) => ({ id: h.room_id, code: h.room_code, name: isAr ? h.room_name_ar : h.room_name_en })) : rooms.map((r) => ({ id: r.id, code: r.room_code, name: isAr ? r.name_ar : r.name_en }))).map((rm) => (
                        <option key={rm.id} value={rm.id}>{rm.code} — {rm.name}</option>
                      ))}
                    </select>
                    <select
                      value={proctorUserId}
                      onChange={(e) => setProctorUserId(e.target.value)}
                      className="rounded-xl border border-slate-300 px-3 py-2 text-xs dark:border-slate-600 dark:bg-slate-800"
                    >
                      <option value="">{isAr ? "اختر المراقب..." : "Select Proctor..."}</option>
                      {instructors.map((u) => (
                        <option key={u.id} value={u.id}>{isAr ? u.full_name_ar : u.full_name_en}</option>
                      ))}
                    </select>
                    <select
                      value={proctorRole}
                      onChange={(e) => setProctorRole(e.target.value as "CHIEF_INVIGILATOR" | "INVIGILATOR")}
                      className="rounded-xl border border-slate-300 px-3 py-2 text-xs dark:border-slate-600 dark:bg-slate-800"
                    >
                      <option value="CHIEF_INVIGILATOR">{isAr ? "رئيس اللجنة" : "Chief Invigilator"}</option>
                      <option value="INVIGILATOR">{isAr ? "مراقب / ملاحظ" : "Invigilator"}</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => void handleAssignProctor()}
                      disabled={savingProctor}
                      className="rounded-xl bg-slate-900 px-3 py-2 text-xs font-bold text-white hover:bg-slate-800 dark:bg-indigo-600"
                    >
                      {isAr ? "+ تكليف مراقب" : "+ Assign Proctor"}
                    </button>
                  </div>
                  {examDetail.proctors.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {examDetail.proctors.map((p) => (
                        <div
                          key={p.id}
                          className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
                        >
                          <span className="font-mono font-bold text-indigo-700 dark:text-indigo-300">{p.room_code}</span>
                          <span className="font-semibold">{isAr ? p.proctor_name_ar : p.proctor_name_en}</span>
                          <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-bold text-indigo-900">
                            {p.role === "CHIEF_INVIGILATOR" ? (isAr ? "رئيس لجنة" : "Chief") : (isAr ? "مراقب" : "Invigilator")}
                          </span>
                          <button
                            type="button"
                            onClick={() => void handleRemoveProctor(p.id)}
                            className="text-rose-600 hover:underline"
                          >
                            ×
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Seat Assignments Table */}
                <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900">
                  <div className="border-b border-slate-200 px-4 py-3 text-sm font-extrabold dark:border-slate-700">
                    {isAr ? "🪑 كشف أرقام الجلوس وتصاريح دخول الاختبار QR" : "🪑 Seated Students & Phase-P10 QR Exam Permits"} ({examDetail.seat_assignments.length})
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-start text-xs">
                      <thead className="bg-slate-50 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                        <tr>
                          <th className="px-3 py-2.5 text-start">{isAr ? "رقم الجلوس" : "Seat No."}</th>
                          <th className="px-3 py-2.5 text-start">{isAr ? "القاعة" : "Hall"}</th>
                          <th className="px-3 py-2.5 text-start">{isAr ? "الرقم الأكاديمي" : "Admission No."}</th>
                          <th className="px-3 py-2.5 text-start">{isAr ? "الطالب" : "Student"}</th>
                          <th className="px-3 py-2.5 text-start">{isAr ? "الأهلية" : "Eligibility"}</th>
                          <th className="px-3 py-2.5 text-start">{isAr ? "تصريح QR" : "QR Permit"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                        {examDetail.seat_assignments.length === 0 ? (
                          <tr>
                            <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                              {isAr ? "اضغط على (التوزيع الآلي المتباعد) لتوزيع الطلاب على القاعات." : "Click Auto-Seat to allocate students across exam halls."}
                            </td>
                          </tr>
                        ) : (
                          examDetail.seat_assignments.map((s) => (
                            <tr key={s.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                              <td className="px-3 py-2 font-mono font-extrabold text-indigo-700 dark:text-indigo-300">{s.seat_number}</td>
                              <td className="px-3 py-2 font-mono">{s.room_code}</td>
                              <td className="px-3 py-2 font-mono">{s.admission_no}</td>
                              <td className="px-3 py-2 font-semibold">{isAr ? s.student_name_ar : s.student_name_en}</td>
                              <td className="px-3 py-2">
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                    s.eligibility_flag === "CLEAR"
                                      ? "bg-emerald-100 text-emerald-800"
                                      : s.eligibility_flag === "FINANCIAL_HOLD_WARNING"
                                        ? "bg-amber-100 text-amber-800"
                                        : "bg-rose-100 text-rose-800"
                                  }`}
                                >
                                  {s.eligibility_flag}
                                </span>
                              </td>
                              <td className="px-3 py-2">
                                <button
                                  type="button"
                                  onClick={() =>
                                    void downloadBulkBinary(
                                      `/api/v1/timetabling-exams/exam-sessions/${examDetail.session.id}/students/${s.student_id}/exam-permit.pdf?locale=${isAr ? "ar" : "en"}`,
                                      {
                                        method: "GET",
                                        locale: isAr ? "ar" : "en",
                                        fallbackFilename: `exam-permit-${s.admission_no}-${s.seat_number}.pdf`,
                                        openInTab: true,
                                      },
                                    )
                                  }
                                  className="rounded-lg bg-indigo-50 px-2.5 py-1 text-[11px] font-bold text-indigo-800 hover:bg-indigo-100 dark:bg-indigo-900/50 dark:text-indigo-200"
                                >
                                  🎫 {isAr ? "بطاقة QR" : "QR Permit"}
                                </button>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB 4: Bell Periods & Saturday–Thursday Academic Week            */}
      {/* ================================================================ */}
      {tab === "bell_periods" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-700 dark:bg-slate-900">
            <div className="flex flex-wrap gap-1.5">
              {WEEK_DAYS.map((d) => (
                <button
                  key={d.dow}
                  type="button"
                  onClick={() => setBellDayFilter(d.dow)}
                  className={`rounded-xl px-3 py-1.5 text-xs font-bold ${
                    bellDayFilter === d.dow
                      ? "bg-indigo-700 text-white"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200"
                  }`}
                >
                  {isAr ? d.ar : d.en}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setBellModalOpen(true)}
              className="rounded-xl bg-indigo-700 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-800"
            >
              {isAr ? "+ إضافة فترة / استراحة" : "+ Add Bell Period / Break"}
            </button>
          </div>

          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900">
            <table className="w-full text-start text-sm">
              <thead className="bg-slate-50 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                <tr>
                  <th className="px-4 py-3 text-start">{isAr ? "الرمز" : "Code"}</th>
                  <th className="px-4 py-3 text-start">{isAr ? "اسم الفترة" : "Period Name"}</th>
                  <th className="px-4 py-3 text-start">{isAr ? "من – إلى" : "Time Window"}</th>
                  <th className="px-4 py-3 text-start">{isAr ? "النوع" : "Type"}</th>
                  <th className="px-4 py-3 text-end">{isAr ? "إجراء" : "Action"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {bellPeriods
                  .filter((bp) => bp.day_of_week === bellDayFilter)
                  .map((bp) => (
                    <tr key={bp.id}>
                      <td className="px-4 py-2.5 font-mono text-xs font-extrabold">{bp.period_code}</td>
                      <td className="px-4 py-2.5 font-semibold">{isAr ? bp.name_ar : bp.name_en}</td>
                      <td className="px-4 py-2.5 font-mono text-xs">{bp.start_time} – {bp.end_time}</td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                            bp.is_break ? "bg-amber-100 text-amber-800" : "bg-indigo-100 text-indigo-800"
                          }`}
                        >
                          {bp.is_break ? (isAr ? "استراحة / فسحة" : "Break") : (isAr ? "فترة دراسية" : "Period")}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-end">
                        <button
                          type="button"
                          onClick={() => void handleDeleteBellPeriod(bp.id)}
                          className="text-xs font-semibold text-rose-600 hover:underline"
                        >
                          {isAr ? "حذف" : "Delete"}
                        </button>
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* MODAL 1: Create / Edit Schedule Slot with Live Conflict Preview  */}
      {/* ================================================================ */}
      <CrudModal
        open={slotModalOpen}
        isAr={isAr}
        onClose={() => {
          setSlotModalOpen(false);
          setEditingSlot(null);
        }}
        title={
          editingSlot
            ? isAr ? "تعديل حصة في الجدول" : "Edit Schedule Slot"
            : isAr ? "إضافة حصة / محاضرة جديدة" : "Add New Schedule Slot"
        }
        onSubmit={(e) => {
          e.preventDefault();
          void handleSaveSlot();
        }}
        busy={savingSlot}
        hasUnsavedDraft={slotDraft.isDirty}
        submitLabelAr="حفظ في الجدول"
        submitLabelEn="Save Slot"
      >
        <div className="space-y-3" dir={isAr ? "rtl" : "ltr"}>
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={slotDraft.hasRestoredDraft}
            isDirty={slotDraft.isDirty}
            lastSavedAt={slotDraft.lastSavedAt}
            onReset={slotDraft.clearDraft}
          />

          {/* Live 4-Way Conflict Indicator */}
          {checkingConflicts ? (
            <div className="rounded-xl bg-slate-100 px-3 py-2 text-xs text-slate-600">
              {isAr ? "جاري فحص التعارض الرباعي..." : "Checking 4-way conflicts..."}
            </div>
          ) : liveConflicts.length > 0 ? (
            <div className="space-y-1.5 rounded-xl border border-rose-300 bg-rose-50 p-3 text-xs text-rose-900">
              <div className="font-extrabold">
                ⛔ {isAr ? "تم اكتشاف تعارض يمنع الحفظ:" : "Conflict detected (will be rejected with HTTP 409):"}
              </div>
              {liveConflicts.map((c, idx) => (
                <div key={idx}>
                  <span className="rounded bg-rose-200 px-1.5 py-0.5 font-mono text-[10px] font-bold">{c.conflict_type}</span>{" "}
                  {isAr ? c.message_ar : c.message_en}
                </div>
              ))}
            </div>
          ) : slotDraft.values.room_id && slotDraft.values.section_code ? (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
              ✅ {isAr ? "لا توجد تعارضات في القاعة أو المحاضر أو الشعبة أو السعة." : "Conflict-free across room, instructor, section, and capacity."}
            </div>
          ) : null}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "الفصل الدراسي" : "Term Label"}</label>
              <input
                value={slotDraft.values.term_label}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, term_label: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "القاعة / المعمل *" : "Room / Hall *"}</label>
              <select
                value={slotDraft.values.room_id}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, room_id: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                <option value="">{isAr ? "اختر القاعة..." : "Select Room..."}</option>
                {rooms.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.room_code} — {isAr ? r.name_ar : r.name_en} ({isAr ? "سعة" : "Cap"}: {r.seating_capacity}, {r.maintenance_status})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "رمز المقرر / المادة *" : "Course Code *"}</label>
              <input
                value={slotDraft.values.course_code}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, course_code: e.target.value }))}
                placeholder="CS-201"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{sectionLabel} *</label>
              <input
                value={slotDraft.values.section_code}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, section_code: e.target.value }))}
                placeholder="CS-L2-A"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "اسم المادة (عربي) *" : "Course Name (Arabic) *"}</label>
              <input
                value={slotDraft.values.course_name_ar}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, course_name_ar: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "اسم المادة (إنجليزي)" : "Course Name (English)"}</label>
              <input
                value={slotDraft.values.course_name_en}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, course_name_en: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{instructorLabel}</label>
              <select
                value={slotDraft.values.instructor_user_id}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, instructor_user_id: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                <option value="">{isAr ? "بدون تحديد" : "Unassigned"}</option>
                {instructors.map((u) => (
                  <option key={u.id} value={u.id}>{isAr ? u.full_name_ar : u.full_name_en}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "نوع الحصة" : "Slot Type"}</label>
              <select
                value={slotDraft.values.slot_type}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, slot_type: e.target.value as typeof p.slot_type }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                {Object.entries(SLOT_TYPE_META).map(([k, v]) => (
                  <option key={k} value={k}>{isAr ? v.ar : v.en}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "اليوم" : "Day of Week"}</label>
              <select
                value={slotDraft.values.day_of_week}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, day_of_week: Number(e.target.value) }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                {WEEK_DAYS.map((d) => (
                  <option key={d.dow} value={d.dow}>{isAr ? d.ar : d.en}</option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "البداية" : "Start"}</label>
                <input
                  type="time"
                  value={slotDraft.values.start_time}
                  onChange={(e) => slotDraft.setValues((p) => ({ ...p, start_time: e.target.value }))}
                  className="w-full rounded-xl border border-slate-300 px-2.5 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "النهاية" : "End"}</label>
                <input
                  type="time"
                  value={slotDraft.values.end_time}
                  onChange={(e) => slotDraft.setValues((p) => ({ ...p, end_time: e.target.value }))}
                  className="w-full rounded-xl border border-slate-300 px-2.5 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "عدد الطلاب المسجلين" : "Enrolled Count"}</label>
              <input
                type="number"
                min={0}
                value={slotDraft.values.enrolled_count}
                onChange={(e) => slotDraft.setValues((p) => ({ ...p, enrolled_count: Number(e.target.value) }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "سياسة الجنس للشعبة" : "Section Gender Policy"}</label>
              <select
                value={slotDraft.values.section_gender_policy}
                onChange={(e) =>
                  slotDraft.setValues((p) => ({
                    ...p,
                    section_gender_policy: e.target.value as "COED" | "MALE_ONLY" | "FEMALE_ONLY",
                  }))
                }
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              >
                <option value="COED">{isAr ? "عام / مختلط (COED)" : "COED / Unspecified"}</option>
                <option value="MALE_ONLY">{isAr ? "طلاب فقط (MALE_ONLY)" : "Male Only"}</option>
                <option value="FEMALE_ONLY">{isAr ? "طالبات فقط (FEMALE_ONLY)" : "Female Only"}</option>
              </select>
            </div>
          </div>
        </div>
      </CrudModal>

      {/* ================================================================ */}
      {/* MODAL 2: Create Exam Session                                     */}
      {/* ================================================================ */}
      <CrudModal
        open={examModalOpen}
        isAr={isAr}
        onClose={() => setExamModalOpen(false)}
        title={isAr ? "إنشاء جلسة اختبار جديدة" : "Create New Exam Session"}
        onSubmit={(e) => {
          e.preventDefault();
          void handleCreateExamSession();
        }}
        hasUnsavedDraft={examDraft.isDirty}
        submitLabelAr="إنشاء الجلسة"
        submitLabelEn="Create Session"
      >
        <div className="space-y-3" dir={isAr ? "rtl" : "ltr"}>
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={examDraft.hasRestoredDraft}
            isDirty={examDraft.isDirty}
            lastSavedAt={examDraft.lastSavedAt}
            onReset={examDraft.clearDraft}
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "عنوان الاختبار (عربي) *" : "Exam Title (Arabic) *"}</label>
              <input
                value={examDraft.values.exam_title_ar}
                onChange={(e) => examDraft.setValues((p) => ({ ...p, exam_title_ar: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "عنوان الاختبار (إنجليزي)" : "Exam Title (English)"}</label>
              <input
                value={examDraft.values.exam_title_en}
                onChange={(e) => examDraft.setValues((p) => ({ ...p, exam_title_en: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "رمز المقرر *" : "Course Code *"}</label>
              <input
                value={examDraft.values.course_code}
                onChange={(e) => examDraft.setValues((p) => ({ ...p, course_code: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{sectionLabel}</label>
              <input
                value={examDraft.values.section_code}
                onChange={(e) => examDraft.setValues((p) => ({ ...p, section_code: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "تاريخ الاختبار *" : "Exam Date *"}</label>
              <input
                type="date"
                value={examDraft.values.exam_date}
                onChange={(e) => examDraft.setValues((p) => ({ ...p, exam_date: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "البداية" : "Start"}</label>
                <input
                  type="time"
                  value={examDraft.values.start_time}
                  onChange={(e) => examDraft.setValues((p) => ({ ...p, start_time: e.target.value }))}
                  className="w-full rounded-xl border border-slate-300 px-2.5 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold">{isAr ? "النهاية" : "End"}</label>
                <input
                  type="time"
                  value={examDraft.values.end_time}
                  onChange={(e) => examDraft.setValues((p) => ({ ...p, end_time: e.target.value }))}
                  className="w-full rounded-xl border border-slate-300 px-2.5 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
                />
              </div>
            </div>
          </div>
          <div className="flex flex-col gap-2 pt-2 text-xs">
            <label className="inline-flex items-center gap-2 font-semibold">
              <input
                type="checkbox"
                checked={examDraft.values.exclude_deprived_dn}
                onChange={(e) => examDraft.setValues((p) => ({ ...p, exclude_deprived_dn: e.target.checked }))}
              />
              {isAr ? "استبعاد الطلاب المحرومين أكاديمياً (DN) من التسكين" : "Exclude academically deprived (DN) students from seating"}
            </label>
            <label className="inline-flex items-center gap-2 font-semibold">
              <input
                type="checkbox"
                checked={examDraft.values.exclude_financially_held}
                onChange={(e) => examDraft.setValues((p) => ({ ...p, exclude_financially_held: e.target.checked }))}
              />
              {isAr ? "استبعاد الطلاب الموقوفين مالياً (رسوم متأخرة) من التسكين" : "Exclude students with overdue financial holds from seating"}
            </label>
          </div>
        </div>
      </CrudModal>

      {/* ================================================================ */}
      {/* MODAL 3: Add Bell Period                                         */}
      {/* ================================================================ */}
      <CrudModal
        open={bellModalOpen}
        isAr={isAr}
        onClose={() => setBellModalOpen(false)}
        title={isAr ? "إضافة فترة زمنية / استراحة" : "Add Bell Period / Break"}
        onSubmit={(e) => {
          e.preventDefault();
          void handleCreateBellPeriod();
        }}
        submitLabelAr="حفظ الفترة"
        submitLabelEn="Save Period"
      >
        <div className="space-y-3" dir={isAr ? "rtl" : "ltr"}>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "الرمز *" : "Code *"}</label>
              <input
                value={bellForm.period_code}
                onChange={(e) => setBellForm((p) => ({ ...p, period_code: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "الترتيب" : "Sort Order"}</label>
              <input
                type="number"
                value={bellForm.sort_order}
                onChange={(e) => setBellForm((p) => ({ ...p, sort_order: Number(e.target.value) }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "الاسم (عربي) *" : "Name (Arabic) *"}</label>
              <input
                value={bellForm.name_ar}
                onChange={(e) => setBellForm((p) => ({ ...p, name_ar: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "الاسم (إنجليزي) *" : "Name (English) *"}</label>
              <input
                value={bellForm.name_en}
                onChange={(e) => setBellForm((p) => ({ ...p, name_en: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "من الساعة" : "Start Time"}</label>
              <input
                type="time"
                value={bellForm.start_time}
                onChange={(e) => setBellForm((p) => ({ ...p, start_time: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">{isAr ? "إلى الساعة" : "End Time"}</label>
              <input
                type="time"
                value={bellForm.end_time}
                onChange={(e) => setBellForm((p) => ({ ...p, end_time: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm dark:border-slate-600 dark:bg-slate-800"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">{isAr ? "أيام التطبيق:" : "Apply to Days:"}</label>
            <div className="flex flex-wrap gap-2">
              {WEEK_DAYS.map((d) => {
                const active = bellForm.apply_days.includes(d.dow);
                return (
                  <button
                    key={d.dow}
                    type="button"
                    onClick={() =>
                      setBellForm((p) => ({
                        ...p,
                        apply_days: active ? p.apply_days.filter((x) => x !== d.dow) : [...p.apply_days, d.dow].sort(),
                      }))
                    }
                    className={`rounded-lg px-2.5 py-1 text-xs font-bold ${
                      active ? "bg-indigo-700 text-white" : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {isAr ? d.ar : d.en}
                  </button>
                );
              })}
            </div>
          </div>
          <label className="inline-flex items-center gap-2 text-xs font-semibold">
            <input
              type="checkbox"
              checked={bellForm.is_break}
              onChange={(e) => setBellForm((p) => ({ ...p, is_break: e.target.checked }))}
            />
            {isAr ? "فترة استراحة / فسحة (لا تُحتسب كحصة)" : "Break / Recess period"}
          </label>
        </div>
      </CrudModal>

      {/* Confirm Delete Slot */}
      <ConfirmDeleteModal
        open={Boolean(deleteSlotTarget)}
        isAr={isAr}
        onCancel={() => setDeleteSlotTarget(null)}
        onConfirm={() => void handleDeleteSlot()}
        itemLabel={
          deleteSlotTarget
            ? `${deleteSlotTarget.course_code} — ${isAr ? deleteSlotTarget.course_name_ar : deleteSlotTarget.course_name_en} (${deleteSlotTarget.section_code})`
            : ""
        }
      />
    </div>
  );
}
export default MasterTimetableAndExamSeatingHub;
